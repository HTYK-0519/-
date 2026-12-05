"""Phase 4 3-Way 하이브리드 AI 챗봇(RAG + Pandas + Serper) 실전 시나리오 검증 테스트."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import app  # noqa: E402


class TestPhase4HybridChat(unittest.TestCase):
    """POST /api/chat 엔드포인트 실전 3대 시나리오 및 캐시·예외 검증."""

    @classmethod
    def setUpClass(cls) -> None:
        app.config["TESTING"] = True
        cls.client = app.test_client()

    def test_01_calculation_question_uses_pandas_tool(self) -> None:
        """시나리오 1: 조건부 필터링·순위 질문 -> tool_calculate_stats 호출 검증."""
        payload = {
            "message": "OECD 회원국 중 청년 고용률이 50% 이상이면서 PPP 임금이 한국보다 높은 나라 Top 5 뽑아줘",
            "active_country": "KOR",
            "history": [],
        }
        resp = self.client.post("/api/chat", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data)

        print("\n[시나리오 1 응답 요약]")
        print("  used_tools:", data["used_tools"])
        print("  reply preview:", data["reply"][:240].replace("\n", " "))

        self.assertIn("tool_calculate_stats", data["used_tools"])
        self.assertTrue(len(data["reply"]) > 40)
        # 실제 상위권 국가(미국·스위스·아이슬란드 등) 언급 확인
        self.assertTrue(
            any(country_name in data["reply"] for country_name in ("미국", "스위스", "아이슬란드", "네덜란드", "덴마크")),
            "상위 조건 충족 국가명이 답변에 포함되지 않았습니다.",
        )

    def test_02_context_visa_question_germany_uses_serper(self) -> None:
        """시나리오 2: active_country='DEU' 지시어+비자 질문 -> tool_search_realtime_web 및 sources 반환 검증."""
        time.sleep(1.5)
        payload = {
            "message": "이 나라 취업 비자 받으려면 연봉 조건이 어떻게 돼?",
            "active_country": "DEU",
            "history": [],
        }
        resp = self.client.post("/api/chat", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data)

        print("\n[시나리오 2 응답 요약]")
        print("  used_tools:", data["used_tools"])
        print("  sources count:", len(data["sources"]))
        print("  reply preview:", data["reply"][:240].replace("\n", " "))

        self.assertIn("tool_search_realtime_web", data["used_tools"])
        self.assertGreaterEqual(len(data["sources"]), 1, "실시간 검색 출처(sources)가 비어 있습니다.")
        self.assertTrue(all("title" in s and "link" in s for s in data["sources"]))
        # '이 나라' 지시어가 독일(DEU)로 정확히 해석되었는지 확인
        self.assertTrue(
            any(kw in data["reply"] for kw in ("독일", "Blue Card", "블루카드", "유로", "EUR", "€")),
            "active_country='DEU' 문맥 해석 결과가 답변에 반영되지 않았습니다.",
        )

    def test_03_hyper_specific_job_usa_uses_both_rag_and_serper(self) -> None:
        """시나리오 3: 미국 증권사 홀세일 vs 공식 금융 세일즈 -> RAG + Serper 동시 작동 및 2-Part 분리 답변 검증."""
        time.sleep(1.5)
        payload = {
            "message": "미국 증권사 홀세일 신입 연봉이랑 공식 금융 세일즈 통계랑 비교해서 알려줘",
            "active_country": "USA",
            "history": [],
        }
        resp = self.client.post("/api/chat", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data)

        print("\n[시나리오 3 응답 요약]")
        print("  used_tools:", data["used_tools"])
        print("  sources count:", len(data["sources"]))
        print("  reply preview:", data["reply"][:300].replace("\n", " "))

        self.assertIn("tool_search_official_stats", data["used_tools"], "공식 통계 RAG 도구가 호출되지 않았습니다.")
        self.assertIn("tool_search_realtime_web", data["used_tools"], "실시간 웹 검색 도구가 호출되지 않았습니다.")
        self.assertGreaterEqual(len(data["sources"]), 1)

        reply = data["reply"]
        # 1) 공식 통계 기준선 파트와 2) 현업 시장 동향 파트가 모두 존재하는지 확인
        self.assertTrue(
            ("공식 통계" in reply) and any(k in reply for k in ("현업", "시장 동향", "웹 검색")),
            "공식 통계 기준선과 현업 실시간 시장 동향 분리 구조가 확인되지 않습니다.",
        )
        # 미국 증권·금융상품 세일즈 공식 통계 수치($108,500 또는 $67,200) 인용 확인
        self.assertTrue(
            ("108,500" in reply) or ("67,200" in reply),
            "RAG 공식 통계 기준선 수치($108,500 또는 $67,200)가 인용되지 않았습니다.",
        )

    def test_04_ttl_cache_hit_and_bad_request(self) -> None:
        """시나리오 4: 동일 (active_country + message) 10분 TTLCache 즉시 히트 및 빈 질문 400 처리 검증."""
        t0 = time.perf_counter()
        resp = self.client.post(
            "/api/chat",
            json={
                "message": "OECD 회원국 중 청년 고용률이 50% 이상이면서 PPP 임금이 한국보다 높은 나라 Top 5 뽑아줘",
                "active_country": "KOR",
                "history": [],
            },
        )
        elapsed = time.perf_counter() - t0
        self.assertEqual(resp.status_code, 200)
        self.assertLess(elapsed, 0.25, f"TTLCache 응답 캐시가 동작하지 않았습니다: {elapsed:.3f}s")

        bad_resp = self.client.post("/api/chat", json={"message": "   "})
        self.assertEqual(bad_resp.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
