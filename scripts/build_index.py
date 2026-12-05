"""Phase 2 오프라인 임베딩 및 로컬 Zero-Dependency Vector DB 구축 스크립트.

기능 요약:
1. data/ 하위 표준 CSV 3종(oecd_plus_macro, country_jobs_macro, country_jobs_detail) 전체 로드
2. LLM 및 검색 친화적 자연어 요약 청크 생성:
   - country_macro (43개): 국가명(한/영), OECD 여부, 청년 기준 연령(youth_age_range),
     고용률/실업률, 명목/PPP 평균 연봉, 한국(KOR) 대비 임금 배수, 출처 연도·기관 포함
   - jobs_macro (43개): 국가별 10개 공통 직무군 수치 압축 표 + 요약 문장 (청년 기준 연령 명시)
   - jobs_detail (보유 18개국 국가별 묶음 36개: 핵심 기술·금융·엔지니어링 / 전문·상경·서비스):
     세부 직무 한·영 명칭, 평균·초봉, 수요 수준, 특이사항 포함 (2,048 토큰 임베딩 절단 방지)
3. 청크를 라운드로빈 교차 배치하여 각 batch_size=20 당 토큰량을 균등 분산(무료 티어 분당 30,000 토큰 한도 보호)
4. google-genai 공식 SDK(client.models.embed_content)로 GEMINI_EMBED_MODEL 임베딩 호출
   - batch_size=20, 배치 간 time.sleep(1.5)
   - 429 / ResourceExhausted 발생 시 지수 백오프(5초, 15초, 30초) 최대 3회 재시도
5. L2 정규화(float32) 벡터를 vector_db/embeddings.npz에, 원문·메타데이터를 vector_db/documents.json에 저장
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from itertools import zip_longest
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from google import genai
from google.genai import errors, types

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402

BATCH_SIZE: int = 20
INTER_BATCH_SLEEP_SEC: float = 1.5
RETRY_BACKOFF_SECONDS: tuple[int, ...] = (5, 15, 30)

COUNTRY_ALIAS_MAP: dict[str, str] = {
    "KOR": "대한민국(한국)",
    "USA": "미국(미합중국)",
    "GBR": "영국(UK)",
    "ARE": "아랍에미리트(UAE·두바이)",
}

CORE_DETAIL_GROUPS: set[str] = {"IT_SW", "BIZ_FIN", "ENG_MFG"}


def _country_label(iso_code: str, country_kr: str, echarts_name: str) -> str:
    display_kr = COUNTRY_ALIAS_MAP.get(iso_code, country_kr)
    return f"{display_kr} ({echarts_name}, {iso_code})"


def build_documents_from_csvs() -> list[dict[str, Any]]:
    """표준 CSV 3종을 읽어 메타데이터가 포함된 자연어 문서 청크 리스트를 생성한다."""
    macro_df = pd.read_csv(config.OECD_PLUS_MACRO_CSV, encoding="utf-8")
    jobs_macro_df = pd.read_csv(config.COUNTRY_JOBS_MACRO_CSV, encoding="utf-8")
    jobs_detail_df = pd.read_csv(config.COUNTRY_JOBS_DETAIL_CSV, encoding="utf-8")

    kor_row = macro_df.loc[macro_df["iso_code"] == "KOR"].iloc[0]
    kor_nom_usd = float(kor_row["avg_wage_nominal_usd"])
    kor_ppp_usd = float(kor_row["avg_wage_ppp_usd"])

    macro_by_iso: dict[str, dict[str, Any]] = {
        str(r["iso_code"]): r.to_dict() for _, r in macro_df.iterrows()
    }
    group_kr_by_id: dict[str, str] = (
        jobs_macro_df[["job_group_id", "job_group_kr"]]
        .drop_duplicates()
        .set_index("job_group_id")["job_group_kr"]
        .to_dict()
    )

    macro_docs: list[dict[str, Any]] = []
    jobs_macro_docs: list[dict[str, Any]] = []
    jobs_detail_docs: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1) 국가 거시 요약 청크 (43개)
    # ------------------------------------------------------------------
    for _, row in macro_df.iterrows():
        iso = str(row["iso_code"])
        country_kr = str(row["country_kr"])
        country_en = str(row["echarts_name"])
        is_oecd = bool(row["is_oecd"])
        region = str(row["region"])
        age_range = str(row["youth_age_range"])
        emp_rate = float(row["youth_employment_rate"])
        unemp_rate = float(row["youth_unemployment_rate"])
        nom_usd = int(row["avg_wage_nominal_usd"])
        ppp_usd = int(row["avg_wage_ppp_usd"])
        data_year = int(row["data_year"])
        source = str(row["source"])

        nom_mult = nom_usd / kor_nom_usd if kor_nom_usd > 0 else 1.0
        ppp_mult = ppp_usd / kor_ppp_usd if kor_ppp_usd > 0 else 1.0
        oecd_label = "OECD 회원국" if is_oecd else "비OECD 주요 진출국"
        label = _country_label(iso, country_kr, country_en)

        text = (
            f"[국가 거시 청년고용 요약] {label} | {oecd_label} ({region})\n"
            f"- 청년 기준 연령(youth_age_range): {age_range}\n"
            f"- 청년 고용률: {emp_rate:.1f}% | 청년 실업률: {unemp_rate:.1f}% (조사 연령: {age_range})\n"
            f"- 평균 연봉: 명목 ${nom_usd:,} USD (한국 대비 {nom_mult:.2f}배) / PPP ${ppp_usd:,} USD (한국 대비 {ppp_mult:.2f}배)\n"
            f"- 출처 연도·기관: {data_year}년, {source}"
        )

        macro_docs.append({
            "id": f"{iso}_country_macro",
            "text": text,
            "metadata": {
                "iso_code": iso,
                "doc_type": "country_macro",
                "country_kr": country_kr,
                "youth_age_range": age_range,
                "country_en": country_en,
                "data_year": data_year,
                "source": source,
            },
        })

    # ------------------------------------------------------------------
    # 2) 국가별 공통 직무군 청크 (43개: 국가당 10개 직무군 압축)
    # ------------------------------------------------------------------
    for iso, group_df in jobs_macro_df.groupby("iso_code", sort=False):
        iso_str = str(iso)
        m = macro_by_iso[iso_str]
        country_kr = str(m["country_kr"])
        country_en = str(m["echarts_name"])
        age_range = str(m["youth_age_range"])
        emp_rate = float(m["youth_employment_rate"])
        unemp_rate = float(m["youth_unemployment_rate"])
        data_year = int(m["data_year"])
        source = str(m["source"])
        label = _country_label(iso_str, country_kr, country_en)

        lines = [
            f"[국가별 10대 직무군 연봉·청년비중] {label} | 청년 기준 연령: {age_range} | 청년 고용률 {emp_rate:.1f}%, 실업률 {unemp_rate:.1f}%",
            "직무군(ISCO) | 청년비중 | 명목연봉 | PPP연봉 | 전망",
        ]
        for _, j_row in group_df.iterrows():
            lines.append(
                f"- {j_row['job_group_kr']}({j_row['isco_code']}): "
                f"비중 {float(j_row['youth_share_pct']):.1f}%, "
                f"명목 ${int(j_row['avg_wage_usd']):,}, "
                f"PPP ${int(j_row['avg_wage_ppp_usd']):,}, "
                f"전망 {j_row['growth_outlook']}"
            )

        jobs_macro_docs.append({
            "id": f"{iso_str}_jobs_macro",
            "text": "\n".join(lines),
            "metadata": {
                "iso_code": iso_str,
                "doc_type": "jobs_macro",
                "country_kr": country_kr,
                "youth_age_range": age_range,
                "country_en": country_en,
                "data_year": data_year,
                "source": source,
            },
        })

    # ------------------------------------------------------------------
    # 3) 국가별 세부 직무 청크 (보유 18개국 × 2개 섹터 묶음 = 36개)
    # ------------------------------------------------------------------
    for iso, det_df in jobs_detail_df.groupby("iso_code", sort=False):
        iso_str = str(iso)
        m = macro_by_iso[iso_str]
        country_kr = str(m["country_kr"])
        country_en = str(m["echarts_name"])
        age_range = str(m["youth_age_range"])
        emp_rate = float(m["youth_employment_rate"])
        data_year = int(m["data_year"])
        source = str(m["source"])
        label = _country_label(iso_str, country_kr, country_en)

        suffix_counter: Counter[str] = Counter()
        for raw_note in det_df["note"].astype(str):
            if "; " in raw_note:
                suffix_counter[raw_note.split("; ", 1)[1].strip()] += 1
        common_visa_note = ""
        if suffix_counter:
            top_suffix, freq = suffix_counter.most_common(1)[0]
            if freq >= 3:
                common_visa_note = top_suffix

        bundles = [
            (
                "core",
                "IT·소프트웨어 / 경영·금융·회계 / 엔지니어링·제조 세부 직무",
                det_df[det_df["job_group_id"].isin(CORE_DETAIL_GROUPS)],
            ),
            (
                "extended",
                "보건·의료 / 마케팅·영업 / 디자인·미디어 / 교육·연구 / 물류·무역 / 법률·행정 / 관광·서비스 세부 직무",
                det_df[~det_df["job_group_id"].isin(CORE_DETAIL_GROUPS)],
            ),
        ]

        for bundle_key, bundle_title, sub_df in bundles:
            if sub_df.empty:
                continue
            lines = [
                f"[국가별 세부 직무 공식 연봉·초봉·수요] {label} - {bundle_title}",
                f"- 청년 기준 연령(youth_age_range): {age_range} | 국가 청년 고용률: {emp_rate:.1f}% ({data_year}년, {source})",
            ]
            if common_visa_note:
                lines.append(f"- 공통 비자·채용 여건: {common_visa_note}")

            for _, d_row in sub_df.iterrows():
                jg_id = str(d_row["job_group_id"])
                jg_kr = group_kr_by_id.get(jg_id, jg_id)
                raw_note = str(d_row["note"]).strip()
                if common_visa_note and raw_note.endswith(f"; {common_visa_note}"):
                    concise_note = raw_note[: -len(f"; {common_visa_note}")].strip()
                else:
                    concise_note = raw_note

                lines.append(
                    f"- [{jg_kr}] {d_row['detail_job_kr']} ({d_row['detail_job_en']} | {d_row['detail_code']}): "
                    f"공식 평균 연봉 ${int(d_row['avg_wage_usd']):,}, 신입 초봉 ${int(d_row['entry_wage_usd']):,}, "
                    f"수요 {d_row['demand_level']} | {concise_note}"
                )

            jobs_detail_docs.append({
                "id": f"{iso_str}_jobs_detail_{bundle_key}",
                "text": "\n".join(lines),
                "metadata": {
                    "iso_code": iso_str,
                    "doc_type": "jobs_detail",
                    "country_kr": country_kr,
                    "youth_age_range": age_range,
                    "country_en": country_en,
                    "bundle": bundle_key,
                    "data_year": data_year,
                    "source": source,
                },
            })

    # 배치당 토큰 편중을 막기 위해 라운드로빈 교차 배치
    interleaved: list[dict[str, Any]] = []
    for trio in zip_longest(macro_docs, jobs_macro_docs, jobs_detail_docs):
        for item in trio:
            if item is not None:
                interleaved.append(item)

    return interleaved


def _is_rate_limit_error(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError) and getattr(exc, "code", None) == 429:
        return True
    msg = str(exc).lower()
    return any(token in msg for token in ("429", "resource_exhausted", "resourceexhausted", "quota", "rate limit"))


def _parse_server_retry_seconds(exc: Exception) -> float:
    match = re.search(r"retry in ([0-9]+(?:\.[0-9]+)?)s", str(exc), flags=re.IGNORECASE)
    if match:
        return float(match.group(1)) + 2.0
    return 0.0


def embed_batches_with_backoff(
    client: genai.Client,
    texts: list[str],
    model_name: str,
    batch_size: int = BATCH_SIZE,
) -> np.ndarray:
    """batch_size=20 단위 임베딩 호출, 분당 토큰(TPM) 슬라이딩 페이싱 및 429 지수 백오프(5, 15, 30초) 방어."""
    all_embeddings: list[list[float]] = []
    total_batches = (len(texts) + batch_size - 1) // batch_size
    # (완료 시각 monotonic, 추정 토큰 수) 기록 -> 무료 티어 30,000 TPM 초과 사전 예방
    sent_history: list[tuple[float, int]] = []
    tpm_soft_cap = 25000
    tpm_window_sec = 62.0

    for batch_idx in range(total_batches):
        start = batch_idx * batch_size
        end = min(start + batch_size, len(texts))
        batch_texts = texts[start:end]
        est_tokens = int(sum(len(t) for t in batch_texts) * 0.72) + len(batch_texts) * 10

        # 슬라이딩 62초 윈도우 내 누적 토큰이 한도에 근접하면 선제 대기
        now = time.monotonic()
        sent_history = [(ts, tok) for ts, tok in sent_history if now - ts < tpm_window_sec]
        used_tokens = sum(tok for _, tok in sent_history)
        if sent_history and (used_tokens + est_tokens > tpm_soft_cap):
            oldest_ts = sent_history[0][0]
            pace_wait = max(0.0, tpm_window_sec - (now - oldest_ts) + 1.0)
            if pace_wait > 0:
                print(
                    f"  [TPM Pacing] 분당 무료 토큰 한도(30k) 보호를 위해 {pace_wait:.1f}초 선제 대기...",
                    flush=True,
                )
                time.sleep(pace_wait)

        attempt = 0
        first_err_ts: float | None = None
        while True:
            try:
                resp = client.models.embed_content(
                    model=model_name,
                    contents=batch_texts,
                    config=types.EmbedContentConfig(
                        task_type="RETRIEVAL_DOCUMENT",
                        http_options=types.HttpOptions(
                            timeout=30000,
                            retry_options=types.HttpRetryOptions(attempts=1),
                        ),
                    ),
                )
                if not resp.embeddings or len(resp.embeddings) != len(batch_texts):
                    raise RuntimeError(
                        f"임베딩 응답 개수 불일치: 요청 {len(batch_texts)}개 != 응답 {len(resp.embeddings or [])}개"
                    )
                for emb in resp.embeddings:
                    if not emb.values:
                        raise RuntimeError("빈 임베딩 벡터가 반환되었습니다.")
                    all_embeddings.append(list(emb.values))
                sent_history.append((time.monotonic(), est_tokens))
                print(f"  [Batch {batch_idx + 1}/{total_batches}] {len(batch_texts)}개 청크 임베딩 완료", flush=True)
                break
            except Exception as exc:
                if _is_rate_limit_error(exc) and attempt < len(RETRY_BACKOFF_SECONDS):
                    if first_err_ts is None:
                        first_err_ts = time.monotonic()
                    base_wait = float(RETRY_BACKOFF_SECONDS[attempt])
                    if attempt == len(RETRY_BACKOFF_SECONDS) - 1:
                        elapsed_err = time.monotonic() - first_err_ts
                        window_clear_wait = max(0.0, 63.0 - elapsed_err)
                        server_wait = _parse_server_retry_seconds(exc)
                        wait_sec = max(base_wait, window_clear_wait, server_wait)
                    else:
                        wait_sec = base_wait
                    attempt += 1
                    print(
                        f"  [WARN] 429/ResourceExhausted 감지 (지수 백오프 재시도 {attempt}/{len(RETRY_BACKOFF_SECONDS)}) "
                        f"-> {wait_sec:.1f}초 대기 후 재호출합니다...",
                        flush=True,
                    )
                    time.sleep(wait_sec)
                    continue
                raise

        if batch_idx < total_batches - 1:
            time.sleep(INTER_BATCH_SLEEP_SEC)

    matrix = np.asarray(all_embeddings, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    normalized = (matrix / np.maximum(norms, 1e-12)).astype(np.float32)
    return normalized


def main() -> None:
    """오프라인 청킹 -> Gemini 임베딩 -> 로컬 .npz + documents.json 저장 실행."""
    if not config.GEMINI_API_KEY:
        raise RuntimeError(".env 내 GEMINI_API_KEY가 설정되어 있지 않습니다.")

    config.VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)

    documents = build_documents_from_csvs()
    counts_by_type: dict[str, int] = {}
    for d in documents:
        dt = d["metadata"]["doc_type"]
        counts_by_type[dt] = counts_by_type.get(dt, 0) + 1

    print(
        f"[INFO] 총 {len(documents)}개 자연어 청크 생성 완료: "
        f"country_macro={counts_by_type.get('country_macro', 0)}, "
        f"jobs_macro={counts_by_type.get('jobs_macro', 0)}, "
        f"jobs_detail={counts_by_type.get('jobs_detail', 0)}",
        flush=True,
    )

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    texts = [doc["text"] for doc in documents]
    embeddings = embed_batches_with_backoff(
        client=client,
        texts=texts,
        model_name=config.GEMINI_EMBED_MODEL,
        batch_size=BATCH_SIZE,
    )

    np.savez_compressed(config.VECTOR_EMBEDDINGS_NPZ, embeddings=embeddings)
    config.VECTOR_DOCUMENTS_JSON.write_text(
        json.dumps(documents, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(
        f"[OK] 로컬 Vector DB 저장 완료:\n"
        f"  - {config.VECTOR_EMBEDDINGS_NPZ}: shape={embeddings.shape}, dtype={embeddings.dtype}\n"
        f"  - {config.VECTOR_DOCUMENTS_JSON}: {len(documents)}개 문서",
        flush=True,
    )


if __name__ == "__main__":
    main()
