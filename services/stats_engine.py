"""Phase 3 Pandas 기반 청년 고용·임금 통계 연산 엔진.

설계 원칙:
1. 서버 시작 시 표준 CSV 3종을 메모리에 1회 캐싱한다.
2. 대한민국(KOR) 기준값과 OECD 38개국 평균값을 사전 계산(Pre-compute)한다.
3. 모든 반환 객체는 순수 Python 기본 타입(int, float, str, bool, list, dict)으로 변환하여
   Flask JSON 직렬화 및 향후 AI Tool Calling에서 타입 충돌이 없도록 보장한다.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

import config

METRIC_COLUMN_MAP: dict[str, str] = {
    "employment": "youth_employment_rate",
    "youth_employment_rate": "youth_employment_rate",
    "unemployment": "youth_unemployment_rate",
    "youth_unemployment_rate": "youth_unemployment_rate",
    "wage_nominal": "avg_wage_nominal_usd",
    "avg_wage_nominal_usd": "avg_wage_nominal_usd",
    "wage_ppp": "avg_wage_ppp_usd",
    "avg_wage_ppp_usd": "avg_wage_ppp_usd",
}


class StatsEngine:
    """표준 CSV 3종 인메모리 캐시 및 거시·직무 비교/랭킹 연산 엔진."""

    def __init__(self) -> None:
        self.macro_df: pd.DataFrame = pd.read_csv(config.OECD_PLUS_MACRO_CSV, encoding="utf-8")
        self.jobs_macro_df: pd.DataFrame = pd.read_csv(config.COUNTRY_JOBS_MACRO_CSV, encoding="utf-8")
        self.jobs_detail_df: pd.DataFrame = pd.read_csv(config.COUNTRY_JOBS_DETAIL_CSV, encoding="utf-8")

        self.macro_df["iso_code"] = self.macro_df["iso_code"].astype(str).str.strip().str.upper()
        self.jobs_macro_df["iso_code"] = self.jobs_macro_df["iso_code"].astype(str).str.strip().str.upper()
        self.jobs_detail_df["iso_code"] = self.jobs_detail_df["iso_code"].astype(str).str.strip().str.upper()

        # 대한민국(KOR) 기준값 사전 계산
        kor_series = self.macro_df.loc[self.macro_df["iso_code"] == "KOR"].iloc[0]
        self.kor_baseline: dict[str, Any] = {
            "iso_code": "KOR",
            "country_kr": str(kor_series["country_kr"]),
            "youth_age_range": str(kor_series["youth_age_range"]),
            "youth_employment_rate": round(float(kor_series["youth_employment_rate"]), 1),
            "youth_unemployment_rate": round(float(kor_series["youth_unemployment_rate"]), 1),
            "avg_wage_nominal_usd": int(kor_series["avg_wage_nominal_usd"]),
            "avg_wage_ppp_usd": int(kor_series["avg_wage_ppp_usd"]),
            "data_year": int(kor_series["data_year"]),
            "source": str(kor_series["source"]),
        }

        # OECD 38개국 평균값 사전 계산
        oecd_df = self.macro_df.loc[self.macro_df["is_oecd"] == True]  # noqa: E712
        self.oecd_average: dict[str, Any] = {
            "country_count": int(len(oecd_df)),
            "youth_employment_rate": round(float(oecd_df["youth_employment_rate"].mean()), 1),
            "youth_unemployment_rate": round(float(oecd_df["youth_unemployment_rate"].mean()), 1),
            "avg_wage_nominal_usd": int(round(float(oecd_df["avg_wage_nominal_usd"].mean()))),
            "avg_wage_ppp_usd": int(round(float(oecd_df["avg_wage_ppp_usd"].mean()))),
        }

        # 빠른 조회를 위한 국가별 세부 직무 인덱스 {(iso_code, job_group_id): [detail_dict, ...]}
        self._detail_by_country_group: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._detail_countries: set[str] = set()
        for _, d_row in self.jobs_detail_df.iterrows():
            iso = str(d_row["iso_code"])
            jg_id = str(d_row["job_group_id"])
            self._detail_countries.add(iso)
            key = (iso, jg_id)
            self._detail_by_country_group.setdefault(key, []).append({
                "detail_code": str(d_row["detail_code"]),
                "detail_job_kr": str(d_row["detail_job_kr"]),
                "detail_job_en": str(d_row["detail_job_en"]),
                "avg_wage_usd": int(d_row["avg_wage_usd"]),
                "entry_wage_usd": int(d_row["entry_wage_usd"]),
                "demand_level": str(d_row["demand_level"]),
                "note": str(d_row["note"]),
            })

        # 세부 직무 미수록 26개국 포함 공식 청년·주니어(Eurostat 30세 미만 / OECD·ILO 15~24세) 직무군 연봉 기준선 캐시
        self._youth_benchmarks: dict[tuple[str, str], dict[str, Any]] = self._build_youth_benchmarks()

    def _build_youth_benchmarks(self) -> dict[tuple[str, str], dict[str, Any]]:
        """data/raw/ 공식 청년 연령대 임금 원본(Eurostat 30세 미만 / OECD·ILO 15~24세)으로 직무군별 초년생 연봉 기준선을 구축한다."""
        benchmarks: dict[tuple[str, str], dict[str, Any]] = {}
        eu_path = config.RAW_DATA_DIR / "Eurostat_30세미만_직종별_연평균임금_2022.csv"
        oecd_yw_path = config.RAW_DATA_DIR / "OECD_청년고용_국가별_2022-2025_청년임금반영.csv"

        oc_label_kr: dict[str, str] = {
            "OC1": "관리자",
            "OC2": "전문가",
            "OC3": "기술자 및 준전문가",
            "OC4": "사무 종사자",
            "OC5": "서비스·판매 종사자",
            "OC7": "기능원 및 관련 기능 종사자",
            "OC8": "장치·기계 조작 및 조립 종사자",
            "OC9": "단순노무 종사자",
        }

        def _oc_codes_from_isco(job_group_id: str, isco_text: str) -> list[str]:
            """직무군별 대표 ISCO 대분류(1자리) 목록을 우선순위에 맞춰 추출한다."""
            # 마케팅·영업(ISCO-243/52)은 청년층 종사 비중이 높은 판매직(OC5)을 주 실측 대분류로 우선 연결하고 OC2를 병기
            if job_group_id == "MKT_SALES":
                return ["OC5", "OC2"]
            raw = str(isco_text).upper().replace("ISCO-", "").strip()
            codes: list[str] = []
            for part in raw.split("/"):
                part = part.strip()
                if part and part[0].isdigit():
                    oc = f"OC{part[0]}"
                    if oc not in codes:
                        codes.append(oc)
            return codes

        eu_piv: pd.DataFrame | None = None
        if eu_path.exists():
            eu_df = pd.read_csv(eu_path, encoding="utf-8-sig")
            eu_piv = eu_df.pivot(
                index="국가코드(ISO3)",
                columns="직종코드(ISCO-08)",
                values="30세미만_연평균총임금_상여금포함(2021 PPP 달러)",
            )

        oecd_yw_by_iso: dict[str, tuple[int, float, str]] = {}
        if oecd_yw_path.exists():
            oy_df = pd.read_csv(oecd_yw_path, encoding="utf-8-sig")
            valid_oy = oy_df[oy_df["청년(15-24세)_월평균임금(2021 PPP 달러)"].notna()].sort_values("연도")
            for iso_k, grp in valid_oy.groupby("국가코드"):
                r = grp.iloc[-1]
                oecd_yw_by_iso[str(iso_k).strip()] = (
                    int(r["연도"]),
                    float(r["청년(15-24세)_월평균임금(2021 PPP 달러)"]),
                    str(r["임금_출처"]).strip(),
                )

        macro_by_iso = self.macro_df.set_index("iso_code").to_dict("index")

        for _, g_row in self.jobs_macro_df.iterrows():
            iso = str(g_row["iso_code"])
            jg_id = str(g_row["job_group_id"])
            m_info = macro_by_iso.get(iso)
            if not m_info:
                continue

            macro_nom = float(m_info["avg_wage_nominal_usd"])
            macro_ppp = float(m_info["avg_wage_ppp_usd"])
            # PPP 실측치를 명목 USD로 보여줄 때 쓰는 국가별 명목/PPP 환산 비율 (참고용)
            nom_per_ppp = (macro_nom / macro_ppp) if macro_ppp > 0 else 1.0
            grp_nom = float(g_row["avg_wage_usd"])
            grp_ppp = float(g_row["avg_wage_ppp_usd"])

            # 1순위: 유럽 19개국 — Eurostat SES 30세 미만 대분류 실측 + 직무군 청년 환산 추정치 병기
            if eu_piv is not None and iso in eu_piv.index and pd.notna(eu_piv.loc[iso, "TOTAL"]):
                u30_tot = float(eu_piv.loc[iso, "TOTAL"])
                oc_codes = _oc_codes_from_isco(jg_id, str(g_row["isco_code"]))

                measured: list[tuple[str, float]] = [
                    (oc, float(eu_piv.loc[iso, oc]))
                    for oc in oc_codes
                    if oc in eu_piv.columns and pd.notna(eu_piv.loc[iso, oc])
                ]

                if measured:
                    main_oc, main_val = measured[0]
                    scope_label = f"{oc_label_kr.get(main_oc, main_oc)}({main_oc}) 30세 미만 공통 실측"
                    extra = [
                        f"{oc_label_kr.get(oc, oc)}({oc}) 연 ${int(round(v)):,} PPP"
                        for oc, v in measured[1:]
                    ]
                    ref_txt = (
                        f"Eurostat SES 2022 30세 미만 실측(상여금 포함): "
                        f"{oc_label_kr.get(main_oc, main_oc)}({main_oc}) 연 ${int(round(main_val)):,} PPP"
                    )
                    if extra:
                        ref_txt += f" · 함께 포함된 대분류 {', '.join(extra)}"
                    ref_txt += f" · 30세 미만 전직종 평균 연 ${int(round(u30_tot)):,} PPP"
                else:
                    main_val = u30_tot
                    scope_label = "30세 미만 전직종 평균 실측 (해당 대분류 비공개)"
                    ref_txt = (
                        f"Eurostat SES 2022 30세 미만 실측(상여금 포함): 해당 직종 대분류는 표본 부족으로 비공개 · "
                        f"30세 미만 전직종 평균 연 ${int(round(u30_tot)):,} PPP"
                    )

                youth_ratio = (u30_tot / macro_ppp) if macro_ppp > 0 else 0.80
                est_ppp = int(round((grp_ppp * youth_ratio) / 100.0) * 100)
                est_nom = int(round((grp_nom * youth_ratio) / 100.0) * 100)
                meas_ppp = int(round(main_val))
                meas_nom = int(round(main_val * nom_per_ppp))

                benchmarks[(iso, jg_id)] = {
                    "age_band_label": "만 30세 미만 (주니어·초년생)",
                    "is_measured": True,
                    "measure_scope": scope_label,
                    "measured_wage_ppp_usd": meas_ppp,
                    "measured_wage_usd": meas_nom,
                    "estimated_wage_ppp_usd": est_ppp,
                    "estimated_wage_usd": est_nom,
                    "youth_to_all_age_ratio_pct": round(youth_ratio * 100.0, 1),
                    # 하위 호환용 필드 유지
                    "youth_wage_ppp_usd": meas_ppp,
                    "youth_wage_usd": meas_nom,
                    "ratio_vs_all_age_pct": int(round(meas_ppp / grp_ppp * 100)) if grp_ppp > 0 else 0,
                    "official_ref_text": ref_txt,
                    "source_org": "Eurostat 임금구조조사(SES 2022, 30세 미만 직종 대분류 실측)",
                }
            # 2순위: 비유럽 7개국 — 15~24세 전직종 평균 실측 + 직무군 청년 환산 추정치 병기
            elif iso in oecd_yw_by_iso:
                yw_yr, mo_ppp, yw_src = oecd_yw_by_iso[iso]
                ann_ppp = mo_ppp * 12.0
                youth_ratio = (ann_ppp / macro_ppp) if macro_ppp > 0 else 0.58
                est_ppp = int(round((grp_ppp * youth_ratio) / 100.0) * 100)
                est_nom = int(round((grp_nom * youth_ratio) / 100.0) * 100)
                meas_ppp = int(round(ann_ppp))
                meas_nom = int(round(ann_ppp * nom_per_ppp))

                benchmarks[(iso, jg_id)] = {
                    "age_band_label": "만 15~24세 (청년 공식·추정)",
                    "is_measured": True,
                    "measure_scope": "15~24세 전직종 평균 실측 (직무군별 청년 임금 미공표)",
                    "measured_wage_ppp_usd": meas_ppp,
                    "measured_wage_usd": meas_nom,
                    "estimated_wage_ppp_usd": est_ppp,
                    "estimated_wage_usd": est_nom,
                    "youth_to_all_age_ratio_pct": round(youth_ratio * 100.0, 1),
                    "youth_wage_ppp_usd": meas_ppp,
                    "youth_wage_usd": meas_nom,
                    "ratio_vs_all_age_pct": int(round(meas_ppp / grp_ppp * 100)) if grp_ppp > 0 else 0,
                    "official_ref_text": (
                        f"공식 청년(15~24세) 전직종 월평균 ${int(round(mo_ppp)):,} PPP × 12개월 = "
                        f"연 ${meas_ppp:,} PPP ({yw_yr}년). 직무군별 청년 임금은 미공표되어 전직종 실측과 "
                        f"직무군 환산 추정치를 함께 제공합니다"
                    ),
                    "source_org": yw_src.split("(")[0].strip() or "OECD · ILOSTAT 공식 청년임금",
                }

        return benchmarks

    @staticmethod
    def resolve_metric_col(metric: str | None) -> tuple[str, str]:
        """외부 metric 파라미터를 정규화된 키와 실제 DataFrame 컬럼명으로 변환한다."""
        key = (metric or "employment").strip().lower()
        if key not in METRIC_COLUMN_MAP:
            raise ValueError(
                f"지원하지 않는 metric 값입니다: '{metric}'. "
                f"허용값: employment, wage_nominal, wage_ppp"
            )
        col = METRIC_COLUMN_MAP[key]
        canonical_map = {
            "youth_employment_rate": "employment",
            "youth_unemployment_rate": "unemployment",
            "avg_wage_nominal_usd": "wage_nominal",
            "avg_wage_ppp_usd": "wage_ppp",
        }
        return canonical_map[col], col

    def get_overview(self, metric: str = "employment") -> list[dict[str, Any]]:
        """지도 시각화용 43개국 전체 지표 리스트를 반환한다."""
        _, col = self.resolve_metric_col(metric)
        is_int_metric = col in {"avg_wage_nominal_usd", "avg_wage_ppp_usd"}

        records: list[dict[str, Any]] = []
        for _, row in self.macro_df.iterrows():
            raw_val = row[col]
            val: int | float = int(raw_val) if is_int_metric else round(float(raw_val), 1)
            records.append({
                "iso_code": str(row["iso_code"]),
                "country_kr": str(row["country_kr"]),
                "echarts_name": str(row["echarts_name"]),
                "value": val,
                "is_oecd": bool(row["is_oecd"]),
                "region": str(row["region"]),
                "youth_age_range": str(row["youth_age_range"]),
                "youth_employment_rate": round(float(row["youth_employment_rate"]), 1),
                "youth_unemployment_rate": round(float(row["youth_unemployment_rate"]), 1),
                "avg_wage_nominal_usd": int(row["avg_wage_nominal_usd"]),
                "avg_wage_ppp_usd": int(row["avg_wage_ppp_usd"]),
                "lat": round(float(row["lat"]), 4),
                "lon": round(float(row["lon"]), 4),
                "is_small_marker": bool(row["is_small_marker"]),
                "data_year": int(row["data_year"]),
                "source": str(row["source"]),
            })
        return records

    def _compute_comparisons(
        self,
        emp: float,
        unemp: float,
        nom_usd: int,
        ppp_usd: int,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """한국 대비 배수·격차 및 OECD 38개국 평균 대비 편차를 계산한다."""
        kor_emp = float(self.kor_baseline["youth_employment_rate"])
        kor_unemp = float(self.kor_baseline["youth_unemployment_rate"])
        kor_nom = float(self.kor_baseline["avg_wage_nominal_usd"])
        kor_ppp = float(self.kor_baseline["avg_wage_ppp_usd"])

        vs_korea = {
            "nominal_wage_multiple": round(nom_usd / kor_nom, 2) if kor_nom > 0 else 1.0,
            "ppp_wage_multiple": round(ppp_usd / kor_ppp, 2) if kor_ppp > 0 else 1.0,
            "nominal_wage_gap_pct": round((nom_usd - kor_nom) / kor_nom * 100.0, 1) if kor_nom > 0 else 0.0,
            "ppp_wage_gap_pct": round((ppp_usd - kor_ppp) / kor_ppp * 100.0, 1) if kor_ppp > 0 else 0.0,
            "employment_diff_pp": round(emp - kor_emp, 1),
            "unemployment_diff_pp": round(unemp - kor_unemp, 1),
            "kor_youth_age_range": self.kor_baseline["youth_age_range"],
        }

        oecd_emp = float(self.oecd_average["youth_employment_rate"])
        oecd_unemp = float(self.oecd_average["youth_unemployment_rate"])
        oecd_nom = float(self.oecd_average["avg_wage_nominal_usd"])
        oecd_ppp = float(self.oecd_average["avg_wage_ppp_usd"])

        vs_oecd = {
            "employment_diff_pp": round(emp - oecd_emp, 1),
            "unemployment_diff_pp": round(unemp - oecd_unemp, 1),
            "nominal_wage_diff_usd": int(round(nom_usd - oecd_nom)),
            "nominal_wage_gap_pct": round((nom_usd - oecd_nom) / oecd_nom * 100.0, 1) if oecd_nom > 0 else 0.0,
            "ppp_wage_diff_usd": int(round(ppp_usd - oecd_ppp)),
            "ppp_wage_gap_pct": round((ppp_usd - oecd_ppp) / oecd_ppp * 100.0, 1) if oecd_ppp > 0 else 0.0,
            "oecd_average": dict(self.oecd_average),
        }
        return vs_korea, vs_oecd

    def get_country_detail(self, iso_code: str) -> dict[str, Any] | None:
        """단일 국가 거시 요약, 한국/OECD 비교 지표, 10개 공통 직무군 및 하위 세부 직무 반환."""
        if not iso_code or not str(iso_code).strip():
            return None
        target_iso = str(iso_code).strip().upper()

        matched = self.macro_df.loc[self.macro_df["iso_code"] == target_iso]
        if matched.empty:
            return None

        row = matched.iloc[0]
        emp = round(float(row["youth_employment_rate"]), 1)
        unemp = round(float(row["youth_unemployment_rate"]), 1)
        nom_usd = int(row["avg_wage_nominal_usd"])
        ppp_usd = int(row["avg_wage_ppp_usd"])
        is_oecd = bool(row["is_oecd"])

        vs_korea, vs_oecd = self._compute_comparisons(emp, unemp, nom_usd, ppp_usd)

        country_groups_df = self.jobs_macro_df.loc[self.jobs_macro_df["iso_code"] == target_iso]
        job_groups: list[dict[str, Any]] = []
        for _, g_row in country_groups_df.iterrows():
            jg_id = str(g_row["job_group_id"])
            detail_list = self._detail_by_country_group.get((target_iso, jg_id), [])
            job_groups.append({
                "job_group_id": jg_id,
                "job_group_kr": str(g_row["job_group_kr"]),
                "isco_code": str(g_row["isco_code"]),
                "youth_share_pct": round(float(g_row["youth_share_pct"]), 1),
                "avg_wage_usd": int(g_row["avg_wage_usd"]),
                "avg_wage_ppp_usd": int(g_row["avg_wage_ppp_usd"]),
                "growth_outlook": str(g_row["growth_outlook"]),
                "detail_jobs": list(detail_list),
                "youth_benchmark": self._youth_benchmarks.get((target_iso, jg_id)),
            })

        has_details = target_iso in self._detail_countries

        return {
            "iso_code": target_iso,
            "country_kr": str(row["country_kr"]),
            "echarts_name": str(row["echarts_name"]),
            "is_oecd": is_oecd,
            "oecd_label": "OECD 회원국" if is_oecd else "비OECD 주요 진출국",
            "region": str(row["region"]),
            "youth_age_range": str(row["youth_age_range"]),
            "youth_employment_rate": emp,
            "youth_unemployment_rate": unemp,
            "avg_wage_nominal_usd": nom_usd,
            "avg_wage_ppp_usd": ppp_usd,
            "lat": round(float(row["lat"]), 4),
            "lon": round(float(row["lon"]), 4),
            "is_small_marker": bool(row["is_small_marker"]),
            "data_year": int(row["data_year"]),
            "source": str(row["source"]),
            "has_detail_jobs": has_details,
            "detail_fallback_notice": (
                ""
                if has_details
                else "공식 세부 직무 통계 미제공 국가입니다. AI 챗봇에서 최신 현지 채용 정보를 검색해 보세요."
            ),
            "vs_korea": vs_korea,
            "vs_oecd": vs_oecd,
            "kor_baseline": dict(self.kor_baseline),
            "job_groups": job_groups,
        }

    def rank_countries(
        self,
        metric: str = "wage_ppp",
        min_employment: float | None = None,
        min_wage_ratio_vs_kr: float | None = None,
        oecd_only: bool = False,
        top_n: int = 5,
    ) -> list[dict[str, Any]]:
        """조건 필터링 기반 상위 국가 순위 계산 (각 국가의 youth_age_range 필수 포함)."""
        canonical_metric, col = self.resolve_metric_col(metric)
        df = self.macro_df.copy()

        kor_nom = float(self.kor_baseline["avg_wage_nominal_usd"])
        kor_ppp = float(self.kor_baseline["avg_wage_ppp_usd"])
        df["nominal_ratio_vs_kr"] = df["avg_wage_nominal_usd"] / kor_nom
        df["ppp_ratio_vs_kr"] = df["avg_wage_ppp_usd"] / kor_ppp

        if oecd_only:
            df = df.loc[df["is_oecd"] == True]  # noqa: E712
        if min_employment is not None:
            df = df.loc[df["youth_employment_rate"] >= float(min_employment)]
        if min_wage_ratio_vs_kr is not None:
            ratio_col = "ppp_ratio_vs_kr" if canonical_metric == "wage_ppp" else "nominal_ratio_vs_kr"
            df = df.loc[df[ratio_col] >= float(min_wage_ratio_vs_kr)]

        ascending = canonical_metric == "unemployment"
        df = df.sort_values(by=col, ascending=ascending).head(max(1, int(top_n)))

        is_int_col = col in {"avg_wage_nominal_usd", "avg_wage_ppp_usd"}
        results: list[dict[str, Any]] = []
        for rank_idx, (_, row) in enumerate(df.iterrows(), start=1):
            val: int | float = int(row[col]) if is_int_col else round(float(row[col]), 1)
            results.append({
                "rank": rank_idx,
                "iso_code": str(row["iso_code"]),
                "country_kr": str(row["country_kr"]),
                "is_oecd": bool(row["is_oecd"]),
                "region": str(row["region"]),
                "youth_age_range": str(row["youth_age_range"]),
                "metric": canonical_metric,
                "value": val,
                "youth_employment_rate": round(float(row["youth_employment_rate"]), 1),
                "youth_unemployment_rate": round(float(row["youth_unemployment_rate"]), 1),
                "avg_wage_nominal_usd": int(row["avg_wage_nominal_usd"]),
                "avg_wage_ppp_usd": int(row["avg_wage_ppp_usd"]),
                "nominal_wage_multiple_vs_kr": round(float(row["nominal_ratio_vs_kr"]), 2),
                "ppp_wage_multiple_vs_kr": round(float(row["ppp_ratio_vs_kr"]), 2),
                "data_year": int(row["data_year"]),
                "source": str(row["source"]),
            })
        return results

    def _match_job_group_id(self, job_group_kr: str) -> str | None:
        """한글 직무군명(또는 부분 문자열/ID)으로부터 표준 job_group_id를 찾는다."""
        q = job_group_kr.strip()
        if not q:
            return None
        distinct = self.jobs_macro_df[["job_group_id", "job_group_kr"]].drop_duplicates()
        for _, r in distinct.iterrows():
            if q.upper() == str(r["job_group_id"]).upper() or q == str(r["job_group_kr"]):
                return str(r["job_group_id"])
        for _, r in distinct.iterrows():
            if q.lower() in str(r["job_group_kr"]).lower():
                return str(r["job_group_id"])
        return None

    def compare_countries(
        self,
        iso_codes: list[str],
        job_group_kr: str | None = None,
    ) -> dict[str, Any]:
        """최대 5개국의 거시·직무 지표 및 youth_age_range를 다각도로 비교 계산한다."""
        cleaned_codes: list[str] = []
        for code in iso_codes or []:
            c = str(code).strip().upper()
            if c and c not in cleaned_codes:
                cleaned_codes.append(c)
            if len(cleaned_codes) >= 5:
                break

        matched_jg_id = self._match_job_group_id(job_group_kr) if job_group_kr else None
        compared_items: list[dict[str, Any]] = []
        age_definitions: dict[str, str] = {}

        for iso in cleaned_codes:
            detail = self.get_country_detail(iso)
            if detail is None:
                continue
            age_definitions[iso] = detail["youth_age_range"]
            entry: dict[str, Any] = {
                "iso_code": detail["iso_code"],
                "country_kr": detail["country_kr"],
                "is_oecd": detail["is_oecd"],
                "youth_age_range": detail["youth_age_range"],
                "youth_employment_rate": detail["youth_employment_rate"],
                "youth_unemployment_rate": detail["youth_unemployment_rate"],
                "avg_wage_nominal_usd": detail["avg_wage_nominal_usd"],
                "avg_wage_ppp_usd": detail["avg_wage_ppp_usd"],
                "vs_korea": detail["vs_korea"],
                "data_year": detail["data_year"],
                "source": detail["source"],
            }
            if matched_jg_id:
                jg_match = next(
                    (jg for jg in detail["job_groups"] if jg["job_group_id"] == matched_jg_id),
                    None,
                )
                entry["selected_job_group"] = jg_match
            compared_items.append(entry)

        distinct_ages = set(age_definitions.values())
        return {
            "requested_iso_codes": cleaned_codes,
            "job_group_filter": job_group_kr,
            "matched_job_group_id": matched_jg_id,
            "has_different_age_criteria": len(distinct_ages) > 1,
            "youth_age_range_by_country": age_definitions,
            "countries": compared_items,
            "kor_baseline": dict(self.kor_baseline),
            "oecd_average": dict(self.oecd_average),
        }


# 서버 시작 시 싱글톤 캐시 초기화
stats_engine = StatsEngine()


def get_overview(metric: str = "employment") -> list[dict[str, Any]]:
    return stats_engine.get_overview(metric=metric)


def get_country_detail(iso_code: str) -> dict[str, Any] | None:
    return stats_engine.get_country_detail(iso_code=iso_code)


def rank_countries(
    metric: str = "wage_ppp",
    min_employment: float | None = None,
    min_wage_ratio_vs_kr: float | None = None,
    oecd_only: bool = False,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    return stats_engine.rank_countries(
        metric=metric,
        min_employment=min_employment,
        min_wage_ratio_vs_kr=min_wage_ratio_vs_kr,
        oecd_only=oecd_only,
        top_n=top_n,
    )


def compare_countries(
    iso_codes: list[str],
    job_group_kr: str | None = None,
) -> dict[str, Any]:
    return stats_engine.compare_countries(iso_codes=iso_codes, job_group_kr=job_group_kr)
