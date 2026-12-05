"""Phase 4 Gemini 3-Way 하이브리드 Function Calling 챗봇 에이전트.

통합 도구(Tools):
1. tool_search_official_stats : 로컬 NumPy Vector DB(RAG) 기반 43개국 공식 거시·직무군·세부직무 통계 조회
2. tool_calculate_stats       : Pandas 통계 엔진 기반 다조건 순위 필터링(rank) 및 국가 간 비교(compare)
3. tool_search_realtime_web   : Serper API 기반 비자 요건·생활비·현업 초세부 직무 실시간 영문 웹 검색
"""

import re
import threading
import time
from typing import Any

from cachetools import TTLCache
from google import genai
from google.genai import errors, types

import config
from services.rag_engine import search_rag
from services.search_engine import search_serper
from services.stats_engine import stats_engine

# 동일 (active_country, user_message) 조합 10분(600초) 응답 캐시
CHAT_RESPONSE_CACHE: TTLCache[tuple[str, str], dict[str, Any]] = TTLCache(maxsize=200, ttl=600)
_CHAT_CACHE_LOCK = threading.RLock()
_CLIENT_LOCK = threading.RLock()
_GENAI_CLIENT: genai.Client | None = None


def _get_genai_client() -> genai.Client:
    global _GENAI_CLIENT
    with _CLIENT_LOCK:
        if not config.GEMINI_API_KEY or config.GEMINI_API_KEY == "your_gemini_api_key_here":
            raise PermissionError(
                ".env 파일에 유효한 GEMINI_API_KEY가 설정되어 있지 않습니다. "
                ".env.example을 참고해 키를 등록한 뒤 서버를 다시 시작해 주세요."
            )
        if _GENAI_CLIENT is None:
            _GENAI_CLIENT = genai.Client(api_key=config.GEMINI_API_KEY)
        return _GENAI_CLIENT


def _is_rate_limit_error(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError) and getattr(exc, "code", None) == 429:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "resource_exhausted", "resourceexhausted", "quota", "rate limit"))


def _build_system_instruction(active_iso: str) -> str:
    """현재 선택된 국가 컨텍스트와 5대 불변 답변 원칙을 포함한 시스템 프롬프트를 생성한다."""
    country_detail = stats_engine.get_country_detail(active_iso) if active_iso else None
    if country_detail:
        active_ctx_line = (
            f"현재 대시보드에서 사용자가 선택한 연동 국가(active_country): "
            f"{country_detail['country_kr']} ({country_detail['echarts_name']}, "
            f"ISO: {country_detail['iso_code']}, 공식 청년 기준 연령: {country_detail['youth_age_range']})"
        )
    else:
        active_ctx_line = "현재 대시보드 연동 국가(active_country): 대한민국 (Korea, ISO: KOR, 공식 청년 기준 연령: 만 15~29세)"

    return (
        "너는 '한국과 세계의 청년 고용 탐색 AI 대시보드(OECD 38개국 + 비OECD 주요 진출국 5개국, 총 43개국)'의 "
        "수석 글로벌 커리어·노동통계 AI 어시스턴트다.\n\n"
        f"[{active_ctx_line}]\n\n"
        "[반드시 지켜야 할 불변 규칙]\n"
        "1. 문맥 지시어 해석: 질문에 '이 나라', '여기', '현재 국가', '현지' 같은 지시어가 있거나 국가명이 생략된 경우, "
        "반드시 위 active_country 국가로 해석하여 도구를 호출하라.\n"
        "2. 공식 수치 추측 금지: 청년 고용률, 실업률, 국가/직무군/세부직무 공식 평균 임금 및 초봉은 절대 임의로 추측하지 말고, "
        "반드시 `tool_search_official_stats` 또는 `tool_calculate_stats` 호출 결과만 정확히 인용하라.\n"
        "3. 조건부 순위·비교 연산: '고용률 OO% 이상', '한국보다 임금이 높은 나라 Top N', '여러 국가 비교' 질문에는 "
        "반드시 `tool_calculate_stats`를 호출하여 정확한 계산 결과를 제시하라.\n"
        "4. 청년 연령 기준 차이 안내: 여러 국가의 청년 고용률·실업률을 비교하거나 순위를 제시할 때 각 국가의 "
        "`youth_age_range`(예: 대시보드 통합 표준 만 15~29세, 최소 취업연령 16세 국가인 미국·영국·스페인·아이슬란드 만 16~29세, 중국 만 16~24세)가 "
        "서로 다르면, 답변 내에 해당 연령 기준 차이를 한 줄로 명확히 안내하라.\n"
        "5. 초세부 현업 직무 2-Part 분리 답변: 공식 통계 분류보다 세분화된 현업 직무(예: 증권사 홀세일, IB, 퀀트, 세부 테크 직군 등) 질문 시 "
        "반드시 `tool_search_official_stats`와 `tool_search_realtime_web`을 **모두 호출**하고, 답변을 아래 두 파트로 명확히 나누어 작성하라:\n"
        "   ### 1. 공식 통계 기준선 (RAG)\n"
        "   - 대시보드 공식 통계상의 상위/유사 세부 직무(예: 증권·금융상품 세일즈 등) 평균 연봉·초봉·청년 기준 연령 제시\n"
        "   ### 2. 현업 실시간 시장 동향 (웹 검색)\n"
        "   - 실시간 웹 검색으로 파악한 현업 세부 직무 연봉 밴드·보너스·채용 특징 정리 및 하단에 참고 링크 첨부\n"
        "6. 색인 외 주제(비자·물가·생활비·세금·채용동향·미수록 세부직무 등) 질문 시 검색 및 링크 제시 의무: "
        "로컬 공식 통계 색인(고용률·실업률·국가/직무 연봉)에 포함되지 않은 내용—예를 들어 취업 비자·체류 자격 요건, 현지 물가·월세·생활비, "
        "세금·실수령액, 워킹홀리데이, 최신 채용 공고·동향, 세부직무 미수록 국가의 직무 정보 등—을 질문받으면 반드시 `tool_search_realtime_web`을 호출하라 "
        "(공식 통계와 함께 비교할 필요가 있으면 `tool_search_official_stats` 병행 호출). "
        "그리고 답변 마지막에 반드시 `### 참고 및 상세 확인 링크` 소제목을 달고, 사용자가 해당 내용을 직접 찾아볼 수 있도록 검색 결과의 실제 출처를 "
        "`- [사이트·문서 제목](URL)` 형식의 클릭 가능한 마크다운 링크(2~4개, 대괄호 `[]`가 제목 안에 있으면 소괄호 `()`로 치환)로 함께 제시하라. "
        "검색 결과에 없는 가짜 URL을 임의로 지어내지 마라.\n"
        "7. 어조 및 형식: 대학생·취업준비생 눈높이에 맞춰 핵심 수치를 굵게(**수치**) 강조하고 간결·구조화된 한국어로 답변하라."
    )


def _ensure_reference_links_in_reply(
    reply_text: str,
    used_tools: list[str],
    sources: list[dict[str, str]],
) -> str:
    """실시간 웹 검색(Serper)이 사용되었을 때 답변 본문 내 클릭 가능한 참고 링크 섹션 포함을 보장한다."""
    if "tool_search_realtime_web" not in used_tools or not sources:
        return reply_text

    # 이미 마크다운 링크 [제목](https://...)가 본문에 포함되어 있으면 중복 추가하지 않음
    if re.search(r"\[[^\]]+\]\(https?://[^)\s]+\)", reply_text):
        return reply_text

    link_lines: list[str] = []
    for src in sources[:4]:
        raw_title = str(src.get("title") or "").strip()
        raw_link = str(src.get("link") or "").strip()
        if not raw_title or not raw_link.startswith(("http://", "https://")):
            continue
        safe_title = raw_title.replace("[", "(").replace("]", ")")
        link_lines.append(f"- [{safe_title}]({raw_link})")

    if not link_lines:
        return reply_text

    return f"{reply_text.rstrip()}\n\n---\n### 참고 및 상세 확인 링크\n" + "\n".join(link_lines)


def _normalize_history(history: list[dict[str, Any]] | None) -> list[types.Content]:
    """최근 4턴(최대 8개 메시지)의 대화 이력을 Gemini Content 리스트로 안전하게 변환한다."""
    if not history or not isinstance(history, list):
        return []

    trimmed = history[-8:]
    contents: list[types.Content] = []
    for item in trimmed:
        if not isinstance(item, dict):
            continue
        raw_role = str(item.get("role") or "").strip().lower()
        text = str(item.get("content") or item.get("text") or item.get("message") or "").strip()
        if not text:
            continue
        role = "user" if raw_role == "user" else "model"
        # Gemini 대화 이력은 반드시 user 역할부터 시작해야 함
        if not contents and role != "user":
            continue
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    return contents


def generate_chat_reply(
    user_message: str,
    active_country: str = "KOR",
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """사용자 질문과 현재 선택 국가 컨텍스트를 받아 3-Way 하이브리드 AI 답변을 반환한다."""
    clean_msg = (user_message or "").strip()
    if not clean_msg:
        return {
            "reply": "질문 내용을 입력해 주세요.",
            "used_tools": [],
            "sources": [],
        }

    active_iso = (active_country or "KOR").strip().upper()
    if stats_engine.get_country_detail(active_iso) is None:
        active_iso = "KOR"

    cache_key = (active_iso, clean_msg)
    with _CHAT_CACHE_LOCK:
        cached_resp = CHAT_RESPONSE_CACHE.get(cache_key)
        if cached_resp is not None:
            return {
                "reply": cached_resp["reply"],
                "used_tools": list(cached_resp["used_tools"]),
                "sources": [dict(s) for s in cached_resp["sources"]],
            }

    used_tools: list[str] = []
    sources: list[dict[str, str]] = []
    seen_source_links: set[str] = set()

    def _record_tool(tool_name: str) -> None:
        if tool_name not in used_tools:
            used_tools.append(tool_name)

    # ------------------------------------------------------------------
    # 요청 스코프 Tool 3종 정의 (스레드 안전 기록 보장)
    # ------------------------------------------------------------------
    def tool_search_official_stats(query: str, iso_code: str = "") -> dict[str, Any]:
        """대시보드와 동일한 43개국 공식 청년 고용률, 실업률, 명목/PPP 평균 연봉, 10대 직무군, 세부 직무(초봉·평균연봉) 및 청년 기준 연령(youth_age_range)을 로컬 공식 통계 Vector DB(RAG)에서 검색한다.

        Args:
            query: 검색할 한국어 질의어 (예: '미국 증권 금융 세일즈 공식 연봉과 청년 기준 연령').
            iso_code: 특정 국가 조회 시 대문자 ISO-3 국가 코드 (예: 'USA', 'DEU', 'KOR', 'SGP'). 전체 검색 시 빈 문자열 ''.
        """
        _record_tool("tool_search_official_stats")
        target_iso = iso_code.strip().upper() if iso_code and iso_code.strip() else None
        hits = search_rag(query=query, iso_code=target_iso, top_k=4)
        return {
            "tool": "tool_search_official_stats",
            "matched_count": len(hits),
            "official_chunks": [
                {
                    "id": h["id"],
                    "iso_code": h["iso_code"],
                    "country_kr": h["country_kr"],
                    "youth_age_range": h["youth_age_range"],
                    "doc_type": h["doc_type"],
                    "text": h["text"],
                }
                for h in hits
            ],
        }

    def tool_calculate_stats(
        action: str,
        metric: str = "wage_ppp",
        iso_codes_csv: str = "",
        min_employment: float = 0.0,
        min_wage_ratio_vs_kr: float = 0.0,
        oecd_only: bool = False,
        top_n: int = 5,
    ) -> dict[str, Any]:
        """Pandas 통계 엔진을 호출해 43개국 조건 필터링·순위 산출(rank) 또는 다국가 비교(compare)를 정확히 계산한다.

        Args:
            action: 'rank' (조건 필터링 및 상위 순위 추출) 또는 'compare' (최대 5개국 지표 비교).
            metric: 정렬·비교 기준 지표 ('wage_ppp', 'wage_nominal', 'employment', 'unemployment' 중 택1).
            iso_codes_csv: action='compare'일 때 쉼표로 구분한 ISO-3 국가 코드 문자열 (예: 'KOR,USA,DEU').
            min_employment: 최소 청년 고용률(%) 하한 조건 (예: 50% 이상이면 50.0, 조건 없으면 0.0).
            min_wage_ratio_vs_kr: 대한민국 대비 최소 임금 배수 조건 (예: 한국보다 높은 나라는 1.01, 조건 없으면 0.0).
            oecd_only: True이면 OECD 38개 회원국만 필터링, False이면 비OECD 포함 43개국 전체 대상.
            top_n: 반환할 상위 국가 개수 (기본값 5).
        """
        _record_tool("tool_calculate_stats")
        act = (action or "rank").strip().lower()

        if act in {"compare", "compare_countries"} or (act != "rank" and "," in (iso_codes_csv or "")):
            codes = [c.strip().upper() for c in (iso_codes_csv or "").split(",") if c.strip()]
            if not codes:
                codes = ["KOR", active_iso] if active_iso != "KOR" else ["KOR", "USA"]
            return {
                "tool": "tool_calculate_stats",
                "mode": "compare",
                "result": stats_engine.compare_countries(iso_codes=codes),
            }

        eff_min_emp = float(min_employment) if min_employment and float(min_employment) > 0.0 else None
        eff_min_ratio: float | None = None
        if min_wage_ratio_vs_kr and float(min_wage_ratio_vs_kr) > 0.0:
            raw_r = float(min_wage_ratio_vs_kr)
            # '한국보다 높은(1.0)' 요청 시 한국(1.00) 자신은 제외되도록 1.0001 보정
            eff_min_ratio = 1.0001 if abs(raw_r - 1.0) < 1e-6 else raw_r

        ranked = stats_engine.rank_countries(
            metric=metric or "wage_ppp",
            min_employment=eff_min_emp,
            min_wage_ratio_vs_kr=eff_min_ratio,
            oecd_only=bool(oecd_only),
            top_n=max(1, min(int(top_n or 5), 15)),
        )
        return {
            "tool": "tool_calculate_stats",
            "mode": "rank",
            "kor_baseline": stats_engine.kor_baseline,
            "ranked_countries": ranked,
        }

    def tool_search_realtime_web(english_query: str) -> dict[str, Any]:
        """취업 비자 제도·연봉 요건, 현지 생활비, 최근 채용 뉴스, 또는 공식 통계에 없는 현업 초세부 직무(예: 미국 증권사 홀세일·IB 신입 연봉 밴드)를 Google 실시간 웹 검색(Serper API)으로 조회한다.
        반드시 검색 정확도가 높은 최신 영문 검색어(2025 또는 2026 포함)로 변환해 english_query에 전달하라.

        Args:
            english_query: 반드시 검색 정확도가 높은 최신 영문 검색어(2025 또는 2026 포함)로 변환한 쿼리 문자열 (예: 'Germany EU Blue Card salary threshold 2025 2026' 또는 'US investment bank wholesale sales analyst entry level salary 2025 2026').
        """
        _record_tool("tool_search_realtime_web")
        serper_resp = search_serper(english_query=english_query, num_results=5)
        for item in serper_resp.get("results", []):
            link = item.get("link", "")
            title = item.get("title", "")
            if link and title and link not in seen_source_links:
                seen_source_links.add(link)
                sources.append({"title": title, "link": link})
        return {
            "tool": "tool_search_realtime_web",
            "query": serper_resp.get("query", english_query),
            "message": serper_resp.get("message", ""),
            "results": serper_resp.get("results", []),
        }

    system_instruction = _build_system_instruction(active_iso)
    normalized_history = _normalize_history(history)
    client = _get_genai_client()

    gen_config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=[tool_search_official_stats, tool_calculate_stats, tool_search_realtime_web],
        temperature=0.2,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            disable=False,
            maximum_remote_calls=6,
        ),
        http_options=types.HttpOptions(
            timeout=45000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )

    # 429 에러 방어: 429 발생 시 2초 대기 후 1회 자동 재시도
    for attempt in range(2):
        try:
            chat_session = client.chats.create(
                model=config.GEMINI_CHAT_MODEL,
                config=gen_config,
                history=normalized_history,
            )
            response = chat_session.send_message(clean_msg)
            reply_text = (response.text or "").strip()
            if not reply_text:
                reply_text = "분석 결과를 생성했으나 텍스트 응답이 비어 있습니다. 질문을 조금 더 구체적으로 입력해 주세요."
            else:
                reply_text = _ensure_reference_links_in_reply(reply_text, used_tools, sources)

            result_payload = {
                "reply": reply_text,
                "used_tools": list(used_tools),
                "sources": list(sources),
            }
            with _CHAT_CACHE_LOCK:
                CHAT_RESPONSE_CACHE[cache_key] = result_payload
            return {
                "reply": result_payload["reply"],
                "used_tools": list(result_payload["used_tools"]),
                "sources": [dict(s) for s in result_payload["sources"]],
            }
        except PermissionError as exc:
            return {
                "reply": str(exc),
                "used_tools": list(used_tools),
                "sources": list(sources),
            }
        except Exception as exc:
            if _is_rate_limit_error(exc):
                if attempt == 0:
                    time.sleep(2.0)
                    continue
                return {
                    "reply": (
                        "현재 AI 질의 요청이 일시적으로 집중되어 무료 호출 한도(429)에 도달했습니다. "
                        "약 20~30초 후 다시 질문해 주시면 공식 통계와 실시간 채용 데이터를 바탕으로 정확히 답변드리겠습니다."
                    ),
                    "used_tools": list(used_tools),
                    "sources": list(sources),
                }
            return {
                "reply": (
                    f"AI 응답 생성 중 일시적인 통신 오류가 발생했습니다({type(exc).__name__}). "
                    "잠시 후 다시 시도해 주세요."
                ),
                "used_tools": list(used_tools),
                "sources": list(sources),
            }

    return {
        "reply": "일시적인 요청 지연이 발생했습니다. 잠시 후 다시 시도해 주세요.",
        "used_tools": list(used_tools),
        "sources": list(sources),
    }
