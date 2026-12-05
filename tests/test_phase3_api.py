"""Phase 3 Flask API, Pandas 통계 엔진 및 대시보드 템플릿 무결성 자동 검증 테스트."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import app  # noqa: E402
from services.stats_engine import stats_engine  # noqa: E402


class TestPhase3APIAndDashboard(unittest.TestCase):
    """Flask test_client 기반 엔드포인트·스키마·세부직무·통계엔진 검증."""

    @classmethod
    def setUpClass(cls) -> None:
        app.config["TESTING"] = True
        cls.client = app.test_client()

    def test_01_index_html_and_local_geo_assets(self) -> None:
        """1) GET / (200) 렌더링 및 로컬 GeoJSON/ECharts 정적 리소스 검증."""
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("worldMapChart", html)
        self.assertIn("jobGroupChart", html)
        self.assertIn("detailYouthAgeMeta", html)
        self.assertIn("aiChatbotDock", html)

        geo_resp = self.client.get("/static/geo/world.json")
        self.assertEqual(geo_resp.status_code, 200)
        geo_resp.close()

    def test_02_api_overview_wage_ppp_and_youth_age_range(self) -> None:
        """2) GET /api/overview?metric=wage_ppp (200) 및 43개국 youth_age_range 검증."""
        resp = self.client.get("/api/overview?metric=wage_ppp")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data)
        self.assertEqual(data["metric"], "wage_ppp")
        self.assertEqual(data["count"], 43)
        self.assertEqual(len(data["countries"]), 43)

        required_fields = {
            "iso_code", "country_kr", "echarts_name", "value", "is_oecd",
            "youth_age_range", "youth_employment_rate", "youth_unemployment_rate",
            "avg_wage_nominal_usd", "avg_wage_ppp_usd", "lat", "lon", "is_small_marker",
        }
        for country in data["countries"]:
            self.assertTrue(required_fields.issubset(country.keys()))
            self.assertTrue(str(country["youth_age_range"]).strip() != "")
            self.assertEqual(country["value"], country["avg_wage_ppp_usd"])

        # 기타 metric 및 잘못된 metric 방어 검증
        for valid_m in ("employment", "wage_nominal"):
            r_ok = self.client.get(f"/api/overview?metric={valid_m}")
            self.assertEqual(r_ok.status_code, 200)
        r_bad = self.client.get("/api/overview?metric=invalid_metric")
        self.assertEqual(r_bad.status_code, 400)

    def test_03_api_country_usa_sgp_kor_and_detail_jobs(self) -> None:
        """3) /api/country/USA, SGP, KOR 응답(200), youth_age_range, 미국 금융 detail_jobs 검증."""
        for iso in ("USA", "SGP", "KOR"):
            resp = self.client.get(f"/api/country/{iso}")
            self.assertEqual(resp.status_code, 200, f"/api/country/{iso} 응답 코드 오류")
            payload = resp.get_json()
            self.assertIsNotNone(payload)
            self.assertEqual(payload["iso_code"], iso)
            self.assertIn("youth_age_range", payload)
            self.assertTrue(str(payload["youth_age_range"]).strip() != "")
            self.assertEqual(len(payload["job_groups"]), 10)

            if iso == "USA":
                self.assertEqual(payload["youth_age_range"], "만 16~29세")
                biz_group = next(
                    (g for g in payload["job_groups"] if g["job_group_kr"] == "경영·금융·회계"),
                    None,
                )
                self.assertIsNotNone(biz_group, "USA 경영·금융·회계 직무군 누락")
                detail_jobs = biz_group["detail_jobs"]
                self.assertGreaterEqual(len(detail_jobs), 2, "USA 경영·금융·회계 detail_jobs 비어 있음")
                kr_names = {d["detail_job_kr"] for d in detail_jobs}
                en_names = {d["detail_job_en"] for d in detail_jobs}
                self.assertIn("증권·금융상품 세일즈", kr_names)
                self.assertIn("재무분석가", kr_names)
                self.assertIn("Securities, Commodities, and Financial Services Sales Agents", en_names)
                self.assertIn("Financial Analysts", en_names)

            if iso == "SGP":
                self.assertFalse(payload["is_oecd"])
                self.assertTrue(payload["has_detail_jobs"])

            if iso == "KOR":
                self.assertEqual(payload["youth_age_range"], "만 15~29세")
                self.assertEqual(payload["vs_korea"]["nominal_wage_multiple"], 1.0)

        # 미존재 국가 코드 404 JSON 검증
        not_found = self.client.get("/api/country/ZZZ")
        self.assertEqual(not_found.status_code, 404)
        self.assertIn("error", not_found.get_json())

    def test_04_stats_engine_rank_and_compare_methods(self) -> None:
        """4) stats_engine.rank_countries 및 compare_countries 연산 정합성 검증."""
        ranked = stats_engine.rank_countries(
            metric="wage_ppp",
            min_employment=50.0,
            min_wage_ratio_vs_kr=1.1,
            oecd_only=True,
            top_n=5,
        )
        self.assertEqual(len(ranked), 5)
        values = [r["value"] for r in ranked]
        self.assertEqual(values, sorted(values, reverse=True))
        for item in ranked:
            self.assertTrue(item["is_oecd"])
            self.assertGreaterEqual(item["youth_employment_rate"], 50.0)
            self.assertTrue(str(item["youth_age_range"]).strip() != "")

        compared = stats_engine.compare_countries(
            iso_codes=["KOR", "USA", "SGP", "DEU"],
            job_group_kr="경영·금융·회계",
        )
        self.assertEqual(len(compared["countries"]), 4)
        self.assertTrue(compared["has_different_age_criteria"])
        for c in compared["countries"]:
            self.assertTrue(str(c["youth_age_range"]).strip() != "")
            self.assertIsNotNone(c["selected_job_group"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
