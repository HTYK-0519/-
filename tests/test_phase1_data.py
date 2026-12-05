"""Phase 1 표준 CSV 3종 및 ECharts world.json 매핑 무결성 자동 검증 테스트."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402


class TestPhase1DataIntegrity(unittest.TestCase):
    """Phase 1 데이터 스키마, 결측치, 지도 매핑, 직무 비중 및 외래키 무결성 검증."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.macro_df = pd.read_csv(config.OECD_PLUS_MACRO_CSV, encoding="utf-8")
        cls.jobs_macro_df = pd.read_csv(config.COUNTRY_JOBS_MACRO_CSV, encoding="utf-8")
        cls.jobs_detail_df = pd.read_csv(config.COUNTRY_JOBS_DETAIL_CSV, encoding="utf-8")
        cls.world_geo = json.loads(config.WORLD_GEOJSON_PATH.read_text(encoding="utf-8"))

    def test_01_oecd_plus_macro_43_countries_and_youth_age_range(self) -> None:
        """1) 43개국(OECD 38 + 비OECD 5), 결측치 0개, youth_age_range 비공백 검증."""
        expected_cols = [
            "iso_code", "country_kr", "echarts_name", "is_oecd", "region",
            "youth_age_range", "youth_employment_rate", "youth_unemployment_rate",
            "avg_wage_nominal_usd", "avg_wage_ppp_usd", "lat", "lon",
            "is_small_marker", "data_year", "source",
        ]
        self.assertEqual(list(self.macro_df.columns), expected_cols)
        self.assertEqual(len(self.macro_df), 43, "oecd_plus_macro.csv 행 수는 정확히 43행이어야 합니다.")
        self.assertEqual(self.macro_df["iso_code"].nunique(), 43)

        # 결측치(NaN) 0개 검증
        self.assertEqual(int(self.macro_df.isna().sum().sum()), 0, "결측치(NaN)가 존재합니다.")

        # OECD 38개국 + 비OECD 5개국 구성 일치 검증
        oecd_codes = set(self.macro_df.loc[self.macro_df["is_oecd"] == True, "iso_code"])  # noqa: E712
        non_oecd_codes = set(self.macro_df.loc[self.macro_df["is_oecd"] == False, "iso_code"])  # noqa: E712
        self.assertEqual(len(oecd_codes), 38)
        self.assertEqual(len(non_oecd_codes), 5)
        self.assertEqual(oecd_codes, set(config.OECD_38_ISO3))
        self.assertEqual(non_oecd_codes, set(config.NON_OECD_5_ISO3))

        # youth_age_range 비공백 검증
        age_ranges = self.macro_df["youth_age_range"].astype(str).str.strip()
        self.assertTrue((age_ranges != "").all(), "빈 youth_age_range 문자열이 존재합니다.")
        self.assertFalse((age_ranges.str.lower() == "nan").any())

        # 소형국·주요 관심국 11개국 is_small_marker=True 검증
        required_markers = {"KOR", "SGP", "LUX", "ISR", "NLD", "BEL", "CHE", "IRL", "ARE", "DNK", "AUT"}
        actual_markers = set(self.macro_df.loc[self.macro_df["is_small_marker"] == True, "iso_code"])  # noqa: E712
        self.assertTrue(required_markers.issubset(actual_markers))

    def test_02_echarts_world_geojson_100pct_alignment(self) -> None:
        """2) 43개국 echarts_name과 static/geo/world.json 매칭 및 소형국 좌표 유효성 검증."""
        self.assertEqual(self.world_geo.get("type"), "FeatureCollection")
        features = self.world_geo.get("features", [])
        self.assertGreater(len(features), 150)

        geo_names = {
            str(feat.get("properties", {}).get("name", "")).strip()
            for feat in features
        }

        unmatched_without_marker: list[tuple[str, str]] = []
        for _, row in self.macro_df.iterrows():
            iso = str(row["iso_code"])
            ename = str(row["echarts_name"])
            lat = float(row["lat"])
            lon = float(row["lon"])
            is_marker = bool(row["is_small_marker"])

            # 모든 국가는 유효한 위·경도를 보유해야 함
            self.assertTrue(-90.0 <= lat <= 90.0, f"{iso} 위도 범위 오류: {lat}")
            self.assertTrue(-180.0 <= lon <= 180.0, f"{iso} 경도 범위 오류: {lon}")

            if ename not in geo_names:
                # 폴리곤이 없는 초소형국인 경우 is_small_marker=True 필수
                if not is_marker:
                    unmatched_without_marker.append((iso, ename))

        self.assertEqual(
            unmatched_without_marker,
            [],
            f"world.json 폴리곤 미매칭이면서 is_small_marker=False인 국가 존재: {unmatched_without_marker}",
        )
        # 현행 world.json 기준 43개국 전원 폴리곤 100% 직접 매칭 확인
        direct_matched = self.macro_df["echarts_name"].isin(geo_names)
        self.assertTrue(
            direct_matched.all(),
            f"world.json 직접 매칭 누락: {self.macro_df.loc[~direct_matched, ['iso_code', 'echarts_name']].to_dict('records')}",
        )

    def test_03_country_jobs_macro_share_sum_95_to_105(self) -> None:
        """3) country_jobs_macro.csv 430행, 결측치 0개, 국가별 youth_share_pct 합계 95~105% 검증."""
        expected_cols = [
            "iso_code", "job_group_id", "job_group_kr", "isco_code",
            "youth_share_pct", "avg_wage_usd", "avg_wage_ppp_usd", "growth_outlook",
        ]
        self.assertEqual(list(self.jobs_macro_df.columns), expected_cols)
        self.assertEqual(len(self.jobs_macro_df), 430, "43개국 x 10개 직무군 = 430행이어야 합니다.")
        self.assertEqual(int(self.jobs_macro_df.isna().sum().sum()), 0)

        expected_groups_kr = {
            "IT·소프트웨어", "경영·금융·회계", "엔지니어링·제조", "보건·의료", "마케팅·영업",
            "디자인·미디어", "교육·연구", "물류·무역", "법률·행정", "관광·서비스",
        }
        self.assertEqual(set(self.jobs_macro_df["job_group_kr"].unique()), expected_groups_kr)

        share_sums = self.jobs_macro_df.groupby("iso_code")["youth_share_pct"].sum()
        self.assertEqual(len(share_sums), 43)
        for iso, total_pct in share_sums.items():
            self.assertTrue(
                95.0 <= float(total_pct) <= 105.0,
                f"{iso}의 youth_share_pct 합계가 95~105% 범위를 벗어남: {total_pct}",
            )

    def test_04_country_jobs_detail_foreign_keys_and_required_entries(self) -> None:
        """4) country_jobs_detail.csv 외래키 무결성 및 미국 BLS 금융 세부 직무 등 필수 데이터 검증."""
        expected_cols = [
            "iso_code", "job_group_id", "detail_code", "detail_job_kr",
            "detail_job_en", "avg_wage_usd", "entry_wage_usd", "demand_level", "note",
        ]
        self.assertEqual(list(self.jobs_detail_df.columns), expected_cols)
        self.assertEqual(int(self.jobs_detail_df.isna().sum().sum()), 0)

        # 한국 및 주요 15개국 이상 포함 검증
        detail_countries = set(self.jobs_detail_df["iso_code"].unique())
        self.assertGreaterEqual(len(detail_countries), 16)
        for must_have_iso in ("KOR", "USA", "DEU", "JPN", "SGP"):
            self.assertIn(must_have_iso, detail_countries)

        # 직무군별 2~3개 세부 직무 구성 검증
        counts_per_group = self.jobs_detail_df.groupby(["iso_code", "job_group_id"]).size()
        self.assertTrue(
            counts_per_group.between(2, 3).all(),
            f"직무군별 세부 직무 수가 2~3개 범위를 벗어난 항목 존재: {counts_per_group[~counts_per_group.between(2, 3)].to_dict()}",
        )

        # 외래키 무결성 검증: iso_code -> oecd_plus_macro, (iso_code, job_group_id) -> country_jobs_macro
        valid_isos = set(self.macro_df["iso_code"])
        valid_pairs = set(zip(self.jobs_macro_df["iso_code"], self.jobs_macro_df["job_group_id"]))

        detail_isos = set(self.jobs_detail_df["iso_code"])
        detail_pairs = set(zip(self.jobs_detail_df["iso_code"], self.jobs_detail_df["job_group_id"]))

        self.assertTrue(
            detail_isos.issubset(valid_isos),
            f"상위 oecd_plus_macro에 없는 iso_code 발견: {detail_isos - valid_isos}",
        )
        self.assertTrue(
            detail_pairs.issubset(valid_pairs),
            f"상위 country_jobs_macro에 없는 (iso_code, job_group_id) 조합 발견: {detail_pairs - valid_pairs}",
        )

        # 미국(USA) 경영·금융·회계 하위 필수 BLS SOC 세부 직무 존재 검증
        usa_fin = self.jobs_detail_df[
            (self.jobs_detail_df["iso_code"] == "USA")
            & (self.jobs_detail_df["job_group_id"] == "BIZ_FIN")
        ]
        en_titles = set(usa_fin["detail_job_en"])
        self.assertIn("Securities, Commodities, and Financial Services Sales Agents", en_titles)
        self.assertIn("Financial Analysts", en_titles)


if __name__ == "__main__":
    unittest.main(verbosity=2)
