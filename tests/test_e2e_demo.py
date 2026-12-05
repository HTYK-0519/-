"""Phase 5 PR 시연 안정화 전수 E2E 통합 검증 테스트.

검증 범위:
1. 43개국 전체(OECD 38 + 비OECD 5) /api/country/<iso> 일괄 호출 -> 43건 전원 200 OK,
   youth_age_range 비공백·무결성('undefined'/'null' 없음), 10대 직무군 및 KPI 필드 완비 확인
2. .env API 키 누락 시 서버 시작 안내(get_env_readiness_warnings) 동작 확인
3. 시연 핵심 챗봇 멀티 시나리오(국가 컨텍스트 연동 + 공식 통계 RAG + 실시간 검색 통합) E2E 확인
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from app import app  # noqa: E402


class TestPhase5E2EDemo(unittest.TestCase):
    """발표·시연 직전 전체 43개국 API 및 하이브리드 챗봇 E2E 안정성 검증."""

    @classmethod
    def setUpClass(cls) -> None:
        app.config["TESTING"] = True
        cls.client = app.test_client()

    def test_01_all_43_countries_api_200_and_youth_age_range(self) -> None:
        """1) 43개국 전체 /api/country/<iso> 일괄 호출: 43건 모두 200 OK 및 youth_age_range 무결성 검증."""
        self.assertEqual(len(config.ALL_43_ISO3), 43)

        seen_isos: set[str] = set()
        for iso in config.ALL_43_ISO3:
            resp = self.client.get(f"/api/country/{iso}")
            self.assertEqual(resp.status_code, 200, f"{iso} 상세 API 응답 코드 오류: {resp.status_code}")
            payload = resp.get_json()
            self.assertIsNotNone(payload, f"{iso} JSON 파싱 실패")
            self.assertEqual(payload["iso_code"], iso)

            age_range = str(payload.get("youth_age_range") or "").strip()
            self.assertTrue(age_range != "", f"{iso} youth_age_range가 비어 있습니다.")
            self.assertNotIn("undefined", age_range.lower(), f"{iso} youth_age_range 내 undefined 포함")
            self.assertNotIn("null", age_range.lower(), f"{iso} youth_age_range 내 null 포함")
            self.assertNotIn("nan", age_range.lower(), f"{iso} youth_age_range 내 nan 포함")

            self.assertEqual(len(payload.get("job_groups", [])), 10, f"{iso} 공통 직무군 개수 불일치")
            self.assertIsNotNone(payload.get("data_year"))
            self.assertTrue(str(payload.get("source") or "").strip() != "")
            seen_isos.add(iso)

        self.assertEqual(len(seen_isos), 43)

    def test_02_startup_env_missing_key_warning_check(self) -> None:
        """2) .env API 키 누락 시 명확한 시작 안내 메시지가 생성되는지 검증."""
        # 현재 정상 환경에서는 경고 0건
        current_warnings = config.get_env_readiness_warnings()
        self.assertEqual(current_warnings, [])

        # 키 누락 시뮬레이션 시 안내 문구 정상 반환 확인
        with patch.object(config, "GEMINI_API_KEY", ""), patch.object(config, "SERPER_API_KEY", ""):
            simulated_warnings = config.get_env_readiness_warnings()
            self.assertGreaterEqual(len(simulated_warnings), 2)
            joined = "\n".join(simulated_warnings)
            self.assertIn("GEMINI_API_KEY", joined)
            self.assertIn("SERPER_API_KEY", joined)

    def test_03_e2e_demo_flow_overview_country_and_hybrid_chat(self) -> None:
        """3) 시연 통합 플로우: 지도 Overview -> 싱가포르(SGP) 전환 -> 멀티턴 하이브리드 챗봇 질의."""
        # Step A: 초기 화면 및 JS 리소스 로드 확인
        home_resp = self.client.get("/")
        self.assertEqual(home_resp.status_code, 200)
        html = home_resp.get_data(as_text=True)
        self.assertIn("chat.js", html)
        self.assertIn("dashboard.js", html)

        # Step B: 지도 Overview (PPP 기준) 조회
        ov_resp = self.client.get("/api/overview?metric=wage_ppp")
        self.assertEqual(ov_resp.status_code, 200)
        self.assertEqual(ov_resp.get_json()["count"], 43)

        # Step C: 비OECD 핵심 진출국 싱가포르(SGP) 클릭 전환 후 하이브리드 챗봇 질문
        sgp_resp = self.client.get("/api/country/SGP")
        self.assertEqual(sgp_resp.status_code, 200)
        sgp_data = sgp_resp.get_json()
        self.assertEqual(sgp_data["youth_age_range"], "만 15~24세")

        chat_resp = self.client.post(
            "/api/chat",
            json={
                "message": "이 나라 청년 기준 연령과 IT 직무 공식 연봉을 한국과 비교해 주고, EP 비자 최소 급여 조건도 알려줘",
                "active_country": "SGP",
                "history": [
                    {"role": "user", "content": "해외 IT 취업을 고민 중이야."},
                    {"role": "model", "content": "관심 있는 국가를 선택해 주시면 공식 통계와 비자 요건을 함께 비교해 드릴게요."},
                ],
            },
        )
        self.assertEqual(chat_resp.status_code, 200)
        chat_json = chat_resp.get_json()
        self.assertIsNotNone(chat_json)
        self.assertTrue(len(chat_json["reply"]) > 50)
        self.assertTrue(len(chat_json["used_tools"]) >= 1)
        # '이 나라' -> 싱가포르 해석 확인
        self.assertIn("싱가포르", chat_json["reply"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
