"""로컬 Zero-Dependency NumPy Vector DB 기반 인메모리 RAG 검색 서비스.

설계 원칙:
1. 서버(모듈) 시작 시 vector_db/embeddings.npz 및 vector_db/documents.json을 메모리에 단 1회 로드한다.
2. 쿼리 임베딩은 cachetools.TTLCache(maxsize=200, ttl=3600)에 캐싱하여 중복 API 호출을 차단한다.
3. L2 정규화된 벡터 행렬과 쿼리 벡터 간 NumPy 내적(코사인 유사도) 및 국가 코드 가중치(boost)로 상위 top_k 문서를 반환한다.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import numpy as np
from cachetools import TTLCache
from google import genai
from google.genai import errors, types

import config

# 쿼리 임베딩 TTL 캐시 (최대 200개 쿼리, 1시간 유지)
QUERY_EMBED_CACHE: TTLCache[str, np.ndarray] = TTLCache(maxsize=200, ttl=3600)

ISO_EXPLICIT_BOOST: float = 0.18
QUERY_COUNTRY_MENTION_BOOST: float = 0.06
RETRY_BACKOFF_SECONDS: tuple[int, ...] = (5, 15, 30)

# 한국어 구어체 국가명 -> ISO-3 보조 매핑
_EXTRA_KR_ALIASES: dict[str, str] = {
    "한국": "KOR",
    "대한민국": "KOR",
    "미합중국": "USA",
    "두바이": "ARE",
    "아부다비": "ARE",
    "uae": "ARE",
    "uk": "GBR",
}


def _is_rate_limit_error(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError) and getattr(exc, "code", None) == 429:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "resource_exhausted", "resourceexhausted", "quota", "rate limit"))


class RAGEngine:
    """인메모리 NumPy 벡터 스토어 및 Gemini 쿼리 임베딩 검색기."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache_lock = threading.RLock()
        self._loaded: bool = False
        self._load_count: int = 0
        self.embeddings: np.ndarray = np.empty((0, 0), dtype=np.float32)
        self.documents: list[dict[str, Any]] = []
        self._iso_array: np.ndarray = np.empty((0,), dtype="U8")
        self._country_kr_to_iso: dict[str, str] = dict(_EXTRA_KR_ALIASES)
        self._client: genai.Client | None = None

        # 서버 시작(모듈 임포트) 시 인덱스 파일이 준비되어 있으면 즉시 1회 메모리 로드
        if config.VECTOR_EMBEDDINGS_NPZ.exists() and config.VECTOR_DOCUMENTS_JSON.exists():
            self.load_once()

    @property
    def load_count(self) -> int:
        """인덱스 디스크 로드 횟수 (단일 로드 검증용)."""
        return self._load_count

    def _get_client(self) -> genai.Client:
        with self._lock:
            if self._client is None:
                if not config.GEMINI_API_KEY:
                    raise RuntimeError(".env 내 GEMINI_API_KEY가 설정되어 있지 않습니다.")
                self._client = genai.Client(api_key=config.GEMINI_API_KEY)
            return self._client

    def load_once(self, force_reload: bool = False) -> None:
        """vector_db/embeddings.npz와 documents.json을 메모리에 1회 로드한다."""
        with self._lock:
            if self._loaded and not force_reload:
                return

            if not config.VECTOR_EMBEDDINGS_NPZ.exists() or not config.VECTOR_DOCUMENTS_JSON.exists():
                raise FileNotFoundError(
                    "Vector DB 파일이 존재하지 않습니다. 먼저 `python scripts/build_index.py`를 실행하세요."
                )

            with np.load(config.VECTOR_EMBEDDINGS_NPZ) as npz_data:
                matrix = np.asarray(npz_data["embeddings"], dtype=np.float32)

            docs: list[dict[str, Any]] = json.loads(
                config.VECTOR_DOCUMENTS_JSON.read_text(encoding="utf-8")
            )
            if matrix.ndim != 2 or matrix.shape[0] != len(docs):
                raise ValueError(
                    f"Vector DB 정합성 오류: embeddings shape={matrix.shape}, documents count={len(docs)}"
                )

            # L2 정규화 재보장
            norms = np.linalg.norm(matrix, axis=1, keepdims=True)
            self.embeddings = (matrix / np.maximum(norms, 1e-12)).astype(np.float32)
            self.documents = docs
            self._iso_array = np.array(
                [str(d.get("metadata", {}).get("iso_code", "")).upper() for d in docs],
                dtype="U8",
            )

            kr_map = dict(_EXTRA_KR_ALIASES)
            for d in docs:
                meta = d.get("metadata", {})
                c_kr = str(meta.get("country_kr", "")).strip()
                c_iso = str(meta.get("iso_code", "")).strip().upper()
                if c_kr and c_iso:
                    kr_map[c_kr.lower()] = c_iso
            self._country_kr_to_iso = kr_map

            self._loaded = True
            self._load_count += 1

    def embed_query(self, query: str) -> np.ndarray:
        """쿼리 텍스트를 임베딩하고 L2 정규화 벡터(float32)를 TTLCache에 캐싱·반환한다."""
        clean_query = query.strip()
        if not clean_query:
            raise ValueError("검색 질의(query)가 비어 있습니다.")

        with self._cache_lock:
            cached = QUERY_EMBED_CACHE.get(clean_query)
            if cached is not None:
                return cached

        client = self._get_client()
        attempt = 0
        while True:
            try:
                resp = client.models.embed_content(
                    model=config.GEMINI_EMBED_MODEL,
                    contents=clean_query,
                    config=types.EmbedContentConfig(
                        task_type="RETRIEVAL_QUERY",
                        http_options=types.HttpOptions(
                            timeout=30000,
                            retry_options=types.HttpRetryOptions(attempts=1),
                        ),
                    ),
                )
                if not resp.embeddings or not resp.embeddings[0].values:
                    raise RuntimeError("쿼리 임베딩 응답이 비어 있습니다.")
                vec = np.asarray(resp.embeddings[0].values, dtype=np.float32)
                norm = float(np.linalg.norm(vec))
                vec_norm = (vec / max(norm, 1e-12)).astype(np.float32)
                break
            except Exception as exc:
                if _is_rate_limit_error(exc) and attempt < len(RETRY_BACKOFF_SECONDS):
                    wait_sec = RETRY_BACKOFF_SECONDS[attempt]
                    attempt += 1
                    time.sleep(wait_sec)
                    continue
                raise

        with self._cache_lock:
            QUERY_EMBED_CACHE[clean_query] = vec_norm
        return vec_norm

    def _detect_mentioned_isos(self, query: str) -> set[str]:
        q_lower = query.lower()
        matched: set[str] = set()
        for name_key, iso in self._country_kr_to_iso.items():
            if name_key in q_lower:
                matched.add(iso)
        return matched

    def search(
        self,
        query: str,
        iso_code: str | None = None,
        top_k: int = 4,
    ) -> list[dict[str, Any]]:
        """코사인 유사도(NumPy 내적) + 국가 가중치 기반 상위 top_k 청크 반환."""
        self.load_once()
        if top_k <= 0 or len(self.documents) == 0:
            return []

        query_vec = self.embed_query(query)
        # L2 정규화 행렬 @ 정규화 쿼리 벡터 = 코사인 유사도
        cosine_sims = np.dot(self.embeddings, query_vec)
        final_scores = cosine_sims.astype(np.float64).copy()

        if iso_code and iso_code.strip():
            target_iso = iso_code.strip().upper()
            final_scores[self._iso_array == target_iso] += ISO_EXPLICIT_BOOST
        else:
            mentioned_isos = self._detect_mentioned_isos(query)
            if mentioned_isos:
                mask = np.isin(self._iso_array, list(mentioned_isos))
                final_scores[mask] += QUERY_COUNTRY_MENTION_BOOST

        k = min(int(top_k), len(self.documents))
        top_indices = np.argsort(final_scores)[::-1][:k]

        results: list[dict[str, Any]] = []
        for idx in top_indices:
            doc = self.documents[int(idx)]
            meta = dict(doc.get("metadata", {}))
            results.append({
                "id": doc.get("id", f"doc_{idx}"),
                "score": round(float(final_scores[idx]), 6),
                "cosine_similarity": round(float(cosine_sims[idx]), 6),
                "text": doc.get("text", ""),
                "iso_code": meta.get("iso_code", ""),
                "doc_type": meta.get("doc_type", ""),
                "country_kr": meta.get("country_kr", ""),
                "youth_age_range": meta.get("youth_age_range", ""),
                "metadata": meta,
            })
        return results


# 서버 시작 시 싱글톤 인스턴스 생성 (파일 존재 시 즉시 1회 메모리 적재)
rag_engine = RAGEngine()


def search_rag(
    query: str,
    iso_code: str | None = None,
    top_k: int = 4,
) -> list[dict[str, Any]]:
    """외부 서비스·라우터용 표준 RAG 검색 함수."""
    return rag_engine.search(query=query, iso_code=iso_code, top_k=top_k)
