"""Phase 4 Serper API 기반 실시간 글로벌 채용·비자·현업 동향 검색 서비스.

설계 원칙:
1. https://google.serper.dev/search 엔드포인트로 POST 요청을 수행한다.
2. cachetools.TTLCache(maxsize=300, ttl=3600)로 동일 검색어를 1시간 동안 인메모리 캐싱한다.
3. 검색 결과에서 title, link, snippet 3개 필드만 깔끔하게 정제하여 반환한다.
4. 네트워크 장애, 키 누락, 타임아웃 등 어떠한 예외 상황에서도 서버 크래시 없이
   빈 리스트([])와 안전한 한국어 안내 메시지를 반환한다.
"""

from __future__ import annotations

import threading
from typing import Any

import requests
from cachetools import TTLCache

import config

SERPER_ENDPOINT: str = "https://google.serper.dev/search"
SERPER_CACHE: TTLCache[tuple[str, int], list[dict[str, str]]] = TTLCache(maxsize=300, ttl=3600)
_CACHE_LOCK = threading.RLock()


def search_serper(english_query: str, num_results: int = 5) -> dict[str, Any]:
    """영문 검색어로 Google Serper API를 조회하여 정제된 검색 결과 리스트와 상태 메시지를 반환한다."""
    clean_query = (english_query or "").strip()
    safe_k = max(1, min(int(num_results or 5), 10))

    if not clean_query:
        return {
            "query": "",
            "results": [],
            "message": "검색어가 비어 있어 실시간 웹 검색을 생략했습니다.",
        }

    cache_key = (clean_query.lower(), safe_k)
    with _CACHE_LOCK:
        cached = SERPER_CACHE.get(cache_key)
        if cached is not None:
            return {
                "query": clean_query,
                "results": list(cached),
                "message": "캐시된 실시간 웹 검색 결과입니다.",
            }

    if not config.SERPER_API_KEY:
        return {
            "query": clean_query,
            "results": [],
            "message": "SERPER_API_KEY가 설정되지 않아 실시간 웹 검색을 사용할 수 없습니다. 공식 통계 기준으로 안내합니다.",
        }

    headers = {
        "X-API-KEY": config.SERPER_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "q": clean_query,
        "num": safe_k,
        "gl": "us",
        "hl": "en",
    }

    try:
        resp = requests.post(
            SERPER_ENDPOINT,
            headers=headers,
            json=payload,
            timeout=12,
        )
        resp.raise_for_status()
        body = resp.json()
    except Exception as exc:
        return {
            "query": clean_query,
            "results": [],
            "message": f"실시간 웹 검색 연결이 일시적으로 지연되었습니다({type(exc).__name__}). 공식 통계 데이터 기준으로 먼저 안내합니다.",
        }

    organic = body.get("organic", [])
    cleaned_results: list[dict[str, str]] = []
    seen_links: set[str] = set()

    for item in organic:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        link = str(item.get("link") or "").strip()
        snippet = str(item.get("snippet") or "").strip()
        if not title or not link or link in seen_links:
            continue
        seen_links.add(link)
        cleaned_results.append({
            "title": title,
            "link": link,
            "snippet": snippet,
        })
        if len(cleaned_results) >= safe_k:
            break

    with _CACHE_LOCK:
        SERPER_CACHE[cache_key] = cleaned_results

    return {
        "query": clean_query,
        "results": cleaned_results,
        "message": (
            f"실시간 웹 검색 결과 {len(cleaned_results)}건을 조회했습니다."
            if cleaned_results
            else "조건에 일치하는 실시간 웹 검색 결과가 없습니다."
        ),
    }
