"""프로젝트 전역 환경 설정 및 경로·상수 모듈 (Phase 0 확정 규격)."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

# 프로젝트 루트 절대 경로 및 .env 로드
BASE_DIR: Path = Path(__file__).resolve().parent
ENV_PATH: Path = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)

# ---------------------------------------------------------------------------
# 외부 API 키 및 모델 설정 (.env 로드 + 기본값 보장)
# ---------------------------------------------------------------------------
GEMINI_API_KEY: str = (os.getenv("GEMINI_API_KEY") or "").strip()
SERPER_API_KEY: str = (os.getenv("SERPER_API_KEY") or "").strip()
GEMINI_CHAT_MODEL: str = (os.getenv("GEMINI_CHAT_MODEL") or "gemini-2.5-flash").strip()
GEMINI_EMBED_MODEL: str = (os.getenv("GEMINI_EMBED_MODEL") or "gemini-embedding-001").strip()

# ---------------------------------------------------------------------------
# 표준 디렉터리 및 파일 경로 규격
# ---------------------------------------------------------------------------
DATA_DIR: Path = BASE_DIR / "data"
RAW_DATA_DIR: Path = DATA_DIR / "raw"
SCRIPTS_DIR: Path = BASE_DIR / "scripts"
SERVICES_DIR: Path = BASE_DIR / "services"
VECTOR_DB_DIR: Path = BASE_DIR / "vector_db"
STATIC_DIR: Path = BASE_DIR / "static"
GEO_DIR: Path = STATIC_DIR / "geo"
TEMPLATES_DIR: Path = BASE_DIR / "templates"
TESTS_DIR: Path = BASE_DIR / "tests"

# 표준 CSV 3종
OECD_PLUS_MACRO_CSV: Path = DATA_DIR / "oecd_plus_macro.csv"
COUNTRY_JOBS_MACRO_CSV: Path = DATA_DIR / "country_jobs_macro.csv"
COUNTRY_JOBS_DETAIL_CSV: Path = DATA_DIR / "country_jobs_detail.csv"

# Zero-Dependency 로컬 Vector DB 파일
VECTOR_EMBEDDINGS_NPZ: Path = VECTOR_DB_DIR / "embeddings.npz"
VECTOR_DOCUMENTS_JSON: Path = VECTOR_DB_DIR / "documents.json"

# 프론트엔드 로컬 세계 지도 GeoJSON
WORLD_GEOJSON_PATH: Path = GEO_DIR / "world.json"

# ---------------------------------------------------------------------------
# 분석 대상 국가 마스터 코드 (ISO-3 불변 규칙: OECD 38개국 + 비OECD 5개국 = 43개국)
# ---------------------------------------------------------------------------
OECD_38_ISO3: tuple[str, ...] = (
    "AUS", "AUT", "BEL", "CAN", "CHE", "CHL", "COL", "CRI", "CZE", "DEU",
    "DNK", "ESP", "EST", "FIN", "FRA", "GBR", "GRC", "HUN", "IRL", "ISL",
    "ISR", "ITA", "JPN", "KOR", "LTU", "LUX", "LVA", "MEX", "NLD", "NOR",
    "NZL", "POL", "PRT", "SVK", "SVN", "SWE", "TUR", "USA",
)
NON_OECD_5_ISO3: tuple[str, ...] = ("SGP", "VNM", "ARE", "CHN", "IDN")
ALL_43_ISO3: tuple[str, ...] = OECD_38_ISO3 + NON_OECD_5_ISO3


class Config:
    """Flask 애플리케이션 바인딩용 설정 클래스."""

    SECRET_KEY: str = (os.getenv("FLASK_SECRET_KEY") or "youth-jobs-ai-dashboard-dev").strip()
    JSON_AS_ASCII: bool = False

    GEMINI_API_KEY: str = GEMINI_API_KEY
    SERPER_API_KEY: str = SERPER_API_KEY
    GEMINI_CHAT_MODEL: str = GEMINI_CHAT_MODEL
    GEMINI_EMBED_MODEL: str = GEMINI_EMBED_MODEL

    BASE_DIR: Path = BASE_DIR
    DATA_DIR: Path = DATA_DIR
    RAW_DATA_DIR: Path = RAW_DATA_DIR
    VECTOR_DB_DIR: Path = VECTOR_DB_DIR
    WORLD_GEOJSON_PATH: Path = WORLD_GEOJSON_PATH

    OECD_PLUS_MACRO_CSV: Path = OECD_PLUS_MACRO_CSV
    COUNTRY_JOBS_MACRO_CSV: Path = COUNTRY_JOBS_MACRO_CSV
    COUNTRY_JOBS_DETAIL_CSV: Path = COUNTRY_JOBS_DETAIL_CSV


_PLACEHOLDER_KEYS: set[str] = {
    "",
    "your_gemini_api_key_here",
    "your_serper_api_key_here",
}


def get_env_readiness_warnings() -> list[str]:
    """시연 전 .env API 키 및 로컬 Vector DB 준비 상태를 점검해 안내 메시지 리스트를 반환한다."""
    warnings: list[str] = []
    if not ENV_PATH.exists():
        warnings.append(
            f"[환경설정 안내] 프로젝트 루트에 .env 파일이 없습니다 ({ENV_PATH}). "
            ".env.example을 복사해 .env를 생성하고 API 키를 입력해 주세요."
        )
    if GEMINI_API_KEY in _PLACEHOLDER_KEYS:
        warnings.append(
            "[API 키 누락] .env에 유효한 GEMINI_API_KEY가 설정되지 않았습니다. "
            "지도·통계 대시보드 조회는 가능하나 AI 챗봇 응답을 위해 키 설정이 필요합니다."
        )
    if SERPER_API_KEY in _PLACEHOLDER_KEYS:
        warnings.append(
            "[API 키 누락] .env에 유효한 SERPER_API_KEY가 설정되지 않았습니다. "
            "비자·현업 채용 동향 실시간 웹 검색 기능을 위해 키 설정이 필요합니다."
        )
    if not VECTOR_EMBEDDINGS_NPZ.exists() or not VECTOR_DOCUMENTS_JSON.exists():
        warnings.append(
            "[Vector DB 미생성] vector_db/ 인덱스가 없습니다. "
            "`python scripts/build_index.py`를 먼저 실행해 주세요."
        )
    return warnings

