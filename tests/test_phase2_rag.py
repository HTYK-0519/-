"""Phase 2 로컬 NumPy Vector DB 및 RAG 검색 정확도 자동 검증 테스트."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from services.rag_engine import QUERY_EMBED_CACHE, rag_engine, search_rag  # noqa: E402


class TestPhase2RAG(unittest.TestCase):
    """오프라인 벡터 인덱스 무결성 및 핵심 질의 Top 3 검색 정확도 검증."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.macro_df = pd.read_csv(config.OECD_PLUS_MACRO_CSV, encoding="utf-8")
        cls.jobs_macro_df = pd.read_csv(config.COUNTRY_JOBS_MACRO_CSV, encoding="utf-8")
        cls.jobs_detail_df = pd.read_csv(config.COUNTRY_JOBS_DETAIL_CSV, encoding="utf-8")
        rag_engine.load_once()

    def test_01_vector_db_files_l2_norm_and_metadata(self) -> None:
        """1) embeddings.npz 및 documents.json 생성, L2 정규화, 필수 metadata 검증."""
        self.assertTrue(config.VECTOR_EMBEDDINGS_NPZ.exists(), "embeddings.npz가 존재하지 않습니다.")
        self.assertTrue(config.VECTOR_DOCUMENTS_JSON.exists(), "documents.json이 존재하지 않습니다.")

        with np.load(config.VECTOR_EMBEDDINGS_NPZ) as data:
            emb = data["embeddings"]
        docs = json.loads(config.VECTOR_DOCUMENTS_JSON.read_text(encoding="utf-8"))

        self.assertEqual(emb.ndim, 2)
        self.assertEqual(emb.dtype, np.float32)
        self.assertEqual(emb.shape[0], len(docs))
        # 43(거시) + 43(직무군) + 18개국 이상 세부직무 묶음
        self.assertGreaterEqual(len(docs), 104)

        norms = np.linalg.norm(emb, axis=1)
        self.assertTrue(np.allclose(norms, 1.0, atol=1e-4), "임베딩 벡터 L2 정규화 불일치")

        required_meta_keys = {"iso_code", "doc_type", "country_kr", "youth_age_range"}
        for doc in docs:
            meta = doc.get("metadata", {})
            self.assertTrue(required_meta_keys.issubset(meta.keys()))
            for k in required_meta_keys:
                self.assertTrue(str(meta[k]).strip() != "", f"빈 메타데이터 발견: {k}")

        # 단일 인메모리 로드 확인
        rag_engine.load_once()
        self.assertEqual(rag_engine.load_count, 1)

    def test_02_usa_youth_age_and_securities_sales_wage_top3(self) -> None:
        """2) '미국 청년 기준 연령과 증권 금융 세일즈 공식 연봉' 검색 시 Top 3 내 수치·연령 기준 검증."""
        usa_macro = self.macro_df.loc[self.macro_df["iso_code"] == "USA"].iloc[0]
        expected_age = str(usa_macro["youth_age_range"])  # 만 16~24세

        sec_row = self.jobs_detail_df[
            (self.jobs_detail_df["iso_code"] == "USA")
            & (self.jobs_detail_df["detail_job_en"] == "Securities, Commodities, and Financial Services Sales Agents")
        ].iloc[0]
        expected_wage_str = f"${int(sec_row['avg_wage_usd']):,}"  # $108,500

        query = "미국 청년 기준 연령과 증권 금융 세일즈 공식 연봉"
        top3 = search_rag(query, top_k=3)
        self.assertEqual(len(top3), 3)

        combined_text = "\n".join(r["text"] for r in top3)
        top3_ages = {r["metadata"]["youth_age_range"] for r in top3 if r["iso_code"] == "USA"}

        print("\n[검증 질의 1]", query)
        for rank, item in enumerate(top3, start=1):
            print(
                f"  Top {rank}: id={item['id']} | score={item['score']:.4f} "
                f"| age={item['youth_age_range']}"
            )

        self.assertIn(expected_age, top3_ages, f"Top 3 USA 메타데이터 내 {expected_age} 누락")
        self.assertIn(expected_age, combined_text, f"Top 3 본문 내 {expected_age} 누락")
        self.assertIn("증권·금융상품 세일즈", combined_text, "Top 3 본문 내 '증권·금융상품 세일즈' 누락")
        self.assertIn(expected_wage_str, combined_text, f"Top 3 본문 내 공식 연봉 {expected_wage_str} 누락")

    def test_03_germany_youth_employment_and_it_wage_top3(self) -> None:
        """3) '독일 청년 고용률과 IT 직무 연봉' 검색 시 Top 3 내 정확한 수치·연령 기준 검증."""
        deu_macro = self.macro_df.loc[self.macro_df["iso_code"] == "DEU"].iloc[0]
        expected_age = str(deu_macro["youth_age_range"])  # 만 15~24세
        expected_emp_str = f"{float(deu_macro['youth_employment_rate']):.1f}%"  # 51.4%

        deu_it_macro = self.jobs_macro_df[
            (self.jobs_macro_df["iso_code"] == "DEU")
            & (self.jobs_macro_df["job_group_id"] == "IT_SW")
        ].iloc[0]
        expected_it_group_wage = f"${int(deu_it_macro['avg_wage_usd']):,}"

        deu_it_detail_wages = [
            f"${int(w):,}"
            for w in self.jobs_detail_df[
                (self.jobs_detail_df["iso_code"] == "DEU")
                & (self.jobs_detail_df["job_group_id"] == "IT_SW")
            ]["avg_wage_usd"].tolist()
        ]

        query = "독일 청년 고용률과 IT 직무 연봉"
        top3 = search_rag(query, top_k=3)
        self.assertEqual(len(top3), 3)

        combined_text = "\n".join(r["text"] for r in top3)
        top3_ages = {r["metadata"]["youth_age_range"] for r in top3 if r["iso_code"] == "DEU"}

        print("\n[검증 질의 2]", query)
        for rank, item in enumerate(top3, start=1):
            print(
                f"  Top {rank}: id={item['id']} | score={item['score']:.4f} "
                f"| age={item['youth_age_range']}"
            )

        self.assertIn(expected_age, top3_ages, f"Top 3 DEU 메타데이터 내 {expected_age} 누락")
        self.assertIn(expected_age, combined_text, f"Top 3 본문 내 {expected_age} 누락")
        self.assertIn(expected_emp_str, combined_text, f"Top 3 본문 내 독일 청년 고용률 {expected_emp_str} 누락")

        has_it_wage = (expected_it_group_wage in combined_text) or any(
            dw in combined_text for dw in deu_it_detail_wages
        )
        self.assertTrue(
            has_it_wage,
            f"Top 3 본문 내 독일 IT 연봉 수치({expected_it_group_wage} 또는 {deu_it_detail_wages}) 누락",
        )

    def test_04_iso_code_boost_and_ttl_cache(self) -> None:
        """4) iso_code 가중치(boost) 동작 및 TTLCache(maxsize=200, ttl=3600) 캐싱 검증."""
        self.assertEqual(QUERY_EMBED_CACHE.maxsize, 200)
        self.assertEqual(QUERY_EMBED_CACHE.ttl, 3600)

        generic_query = "청년 평균 연봉과 유망 IT 직무 전망"
        boosted = search_rag(generic_query, iso_code="SGP", top_k=4)
        self.assertEqual(boosted[0]["iso_code"], "SGP")
        self.assertIn(generic_query, QUERY_EMBED_CACHE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
