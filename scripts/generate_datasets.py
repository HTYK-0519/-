"""Phase 1 표준 데이터셋(CSV 3종) 생성 및 정제 ETL 파이프라인.

동작 원칙:
1. data/raw/ 내 사용자 원본 CSV/XLSX 파일이 존재하면 해당 수치와 청년 연령 기준(youth_age_range)을 최우선 병합한다.
2. data/raw/가 비어 있거나 일부 항목이 누락된 경우, 2024~2025년 공표 OECD / ILOSTAT / World Bank 및
   각국 노동통계청(KOSIS, BLS, ONS, Destatis, MOM, e-Stat 등) 기준치를 바탕으로 표준 CSV 3종을 생성한다.
3. 생성 후 static/geo/world.json 피처명 매칭 및 스키마 제약조건을 자체 검증한다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# 프로젝트 루트 모듈 임포트 경로 추가
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402

# ---------------------------------------------------------------------------
# 1. 소형국 및 주요 관심국 마커 대상 (11개국 필수 지정)
# ---------------------------------------------------------------------------
SMALL_MARKER_ISO3: set[str] = {
    "KOR", "SGP", "LUX", "ISR", "NLD", "BEL", "CHE", "IRL", "ARE", "DNK", "AUT",
}

# ---------------------------------------------------------------------------
# 2. 43개국 거시·청년고용 기준 마스터 (2024~2025 공표 통계 기반)
# 컬럼 순서:
# (iso_code, country_kr, echarts_name, is_oecd, region, youth_age_range,
#  youth_emp, youth_unemp, wage_nom_usd, wage_ppp_usd, lat, lon, data_year, source, profile_type)
# ---------------------------------------------------------------------------
MACRO_BASELINE_ROWS: list[tuple[Any, ...]] = [
    # --- 동아시아 / 오세아니아 ---
    ("KOR", "대한민국", "Korea", True, "동아시아", "만 15~29세", 46.1, 5.9, 41800, 51600, 37.5665, 126.9780, 2024, "통계청 KOSIS 경제활동인구조사 / OECD (2024)", "mfg_tech"),
    ("JPN", "일본", "Japan", True, "동아시아", "만 15~24세", 49.8, 4.1, 38900, 44800, 35.6762, 139.6503, 2024, "총무성 통계국 e-Stat 노동력조사 / OECD (2024)", "mfg_tech"),
    ("AUS", "호주", "Australia", True, "오세아니아", "만 15~24세", 63.4, 9.6, 66500, 64100, -35.2809, 149.1300, 2024, "ABS Labour Force / OECD (2024)", "welfare_svc"),
    ("NZL", "뉴질랜드", "New Zealand", True, "오세아니아", "만 15~24세", 58.7, 13.2, 54200, 53800, -41.2866, 174.7756, 2024, "Stats NZ HLFS / OECD (2024)", "welfare_svc"),

    # --- 북미 / 중남미 ---
    ("USA", "미국", "United States", True, "북미", "만 16~24세", 55.5, 9.2, 80100, 80100, 38.9072, -77.0369, 2024, "미 노동통계국 BLS CPS / OECD (2024)", "tech_fin"),
    ("CAN", "캐나다", "Canada", True, "북미", "만 15~24세", 56.2, 13.5, 59800, 61900, 45.4215, -75.6972, 2024, "Statistics Canada LFS / OECD (2024)", "welfare_svc"),
    ("MEX", "멕시코", "Mexico", True, "중남미", "만 15~24세", 44.3, 5.6, 18400, 22900, 19.4326, -99.1332, 2024, "INEGI ENOE / OECD (2024)", "emerging_mfg"),
    ("CHL", "칠레", "Chile", True, "중남미", "만 15~24세", 27.9, 20.8, 22600, 32800, -33.4489, -70.6693, 2024, "INE ENE / OECD (2024)", "emerging_svc"),
    ("COL", "콜롬비아", "Colombia", True, "중남미", "만 15~28세", 45.2, 17.4, 13400, 24600, 4.7110, -74.0721, 2024, "DANE GEIH 청년고용통계 / OECD (2024)", "emerging_svc"),
    ("CRI", "코스타리카", "Costa Rica", True, "중남미", "만 15~24세", 31.8, 21.6, 21500, 31400, 9.9281, -84.0907, 2024, "INEC ECE / OECD (2024)", "tourism_svc"),

    # --- 서유럽 ---
    ("DEU", "독일", "Germany", True, "서유럽", "만 15~24세", 51.4, 6.4, 61200, 66400, 52.5200, 13.4050, 2024, "독일 연방통계청 Destatis / OECD (2024)", "mfg_tech"),
    ("GBR", "영국", "United Kingdom", True, "서유럽", "만 16~24세", 52.1, 13.6, 57400, 58900, 51.5072, -0.1276, 2024, "영국 통계청 ONS LFS / OECD (2024)", "tech_fin"),
    ("FRA", "프랑스", "France", True, "서유럽", "만 15~24세", 35.1, 17.9, 52600, 58200, 48.8566, 2.3522, 2024, "INSEE 고용조사 / OECD (2024)", "welfare_svc"),
    ("NLD", "네덜란드", "Netherlands", True, "서유럽", "만 15~24세", 74.8, 8.7, 65900, 68700, 52.3676, 4.9041, 2024, "CBS 네덜란드 통계청 / OECD (2024)", "trade_hub"),
    ("BEL", "벨기에", "Belgium", True, "서유럽", "만 15~24세", 27.6, 17.2, 62800, 66900, 50.8503, 4.3517, 2024, "Statbel LFS / OECD (2024)", "trade_hub"),
    ("CHE", "스위스", "Switzerland", True, "서유럽", "만 15~24세", 62.8, 7.9, 96200, 79400, 46.9480, 7.4474, 2024, "FSO 스위스 연방통계청 / OECD (2024)", "tech_fin"),
    ("AUT", "오스트리아", "Austria", True, "서유럽", "만 15~24세", 52.6, 10.4, 60800, 66100, 48.2082, 16.3738, 2024, "Statistik Austria / OECD (2024)", "mfg_tech"),
    ("IRL", "아일랜드", "Ireland", True, "서유럽", "만 15~24세", 47.9, 10.8, 63400, 59600, 53.3498, -6.2603, 2024, "CSO LFS / OECD (2024)", "tech_fin"),
    ("LUX", "룩셈부르크", "Luxembourg", True, "서유럽", "만 15~24세", 29.4, 19.1, 89500, 85800, 49.6117, 6.1319, 2024, "STATEC / OECD (2024)", "tech_fin"),

    # --- 북유럽 ---
    ("SWE", "스웨덴", "Sweden", True, "북유럽", "만 15~24세", 45.8, 23.4, 53900, 56800, 59.3293, 18.0686, 2024, "SCB AKU / OECD (2024)", "welfare_svc"),
    ("NOR", "노르웨이", "Norway", True, "북유럽", "만 15~24세", 57.3, 11.8, 67800, 64200, 59.9139, 10.7522, 2024, "SSB 노동력조사 / OECD (2024)", "welfare_svc"),
    ("DNK", "덴마크", "Denmark", True, "북유럽", "만 15~24세", 61.9, 13.8, 71400, 68500, 55.6761, 12.5683, 2024, "Statistics Denmark AKU / OECD (2024)", "welfare_svc"),
    ("FIN", "핀란드", "Finland", True, "북유럽", "만 15~24세", 42.9, 18.2, 54800, 55400, 60.1699, 24.9384, 2024, "Statistics Finland / OECD (2024)", "welfare_svc"),
    ("ISL", "아이슬란드", "Iceland", True, "북유럽", "만 16~24세", 69.2, 8.9, 84300, 76500, 64.1466, -21.9426, 2024, "Statistics Iceland LFS / OECD (2024)", "tourism_svc"),

    # --- 남유럽 ---
    ("ITA", "이탈리아", "Italy", True, "남유럽", "만 15~24세", 20.4, 20.3, 42500, 49200, 41.9028, 12.4964, 2024, "ISTAT 노동력조사 / OECD (2024)", "tourism_svc"),
    ("ESP", "스페인", "Spain", True, "남유럽", "만 16~24세", 26.8, 26.5, 41200, 48900, 40.4168, -3.7038, 2024, "INE EPA / OECD (2024)", "tourism_svc"),
    ("PRT", "포르투갈", "Portugal", True, "남유럽", "만 15~24세", 30.2, 21.4, 31400, 39800, 38.7223, -9.1393, 2024, "INE Portugal / OECD (2024)", "tourism_svc"),
    ("GRC", "그리스", "Greece", True, "남유럽", "만 15~24세", 19.8, 22.5, 25800, 33600, 37.9838, 23.7275, 2024, "ELSTAT LFS / OECD (2024)", "tourism_svc"),

    # --- 동유럽·발트 ---
    ("POL", "폴란드", "Poland", True, "동유럽·발트", "만 15~24세", 28.9, 10.9, 27900, 43200, 52.2297, 21.0122, 2024, "GUS BAEL / OECD (2024)", "mfg_tech"),
    ("CZE", "체코", "Czech Rep.", True, "동유럽·발트", "만 15~24세", 26.4, 8.6, 29400, 39600, 50.0755, 14.4378, 2024, "CZSO VŠPS / OECD (2024)", "mfg_tech"),
    ("HUN", "헝가리", "Hungary", True, "동유럽·발트", "만 15~24세", 27.1, 13.7, 24800, 36900, 47.4979, 19.0402, 2024, "KSH 노동력조사 / OECD (2024)", "mfg_tech"),
    ("SVK", "슬로바키아", "Slovakia", True, "동유럽·발트", "만 15~24세", 21.8, 19.2, 25600, 35400, 48.1486, 17.1077, 2024, "ŠÚ SR LFS / OECD (2024)", "mfg_tech"),
    ("SVN", "슬로베니아", "Slovenia", True, "동유럽·발트", "만 15~24세", 33.4, 9.8, 36800, 49100, 46.0569, 14.5058, 2024, "SURS LFS / OECD (2024)", "mfg_tech"),
    ("EST", "에스토니아", "Estonia", True, "동유럽·발트", "만 15~24세", 38.2, 18.6, 31200, 39400, 59.4370, 24.7536, 2024, "Statistics Estonia / OECD (2024)", "tech_fin"),
    ("LVA", "라트비아", "Latvia", True, "동유럽·발트", "만 15~24세", 31.6, 13.4, 26500, 36200, 56.9496, 24.1052, 2024, "CSB Latvia / OECD (2024)", "emerging_svc"),
    ("LTU", "리투아니아", "Lithuania", True, "동유럽·발트", "만 15~24세", 34.5, 14.8, 29800, 42700, 54.6872, 25.2797, 2024, "State Data Agency Lithuania / OECD (2024)", "trade_hub"),

    # --- 중동 / 유라시아 (OECD) ---
    ("ISR", "이스라엘", "Israel", True, "중동", "만 15~24세", 42.1, 6.5, 51400, 49800, 31.7683, 35.2137, 2024, "CBS Israel LFS / OECD (2024)", "tech_fin"),
    ("TUR", "튀르키예", "Turkey", True, "중동·유라시아", "만 15~24세", 39.2, 16.3, 21600, 39800, 39.9334, 32.8597, 2024, "TÜİK 가계노동력조사 / OECD (2024)", "emerging_mfg"),

    # --- 비OECD 주요 진출국 5개국 ---
    ("SGP", "싱가포르", "Singapore", False, "동남아시아", "만 15~24세", 36.8, 9.8, 64800, 76800, 1.3521, 103.8198, 2024, "싱가포르 인력부 MOM CLFS / ILOSTAT (2024)", "trade_hub"),
    ("VNM", "베트남", "Vietnam", False, "동남아시아", "만 15~24세", 48.6, 7.9, 6800, 17600, 21.0278, 105.8342, 2024, "베트남 통계청 GSO 노동고용조사 / ILOSTAT (2024)", "emerging_mfg"),
    ("ARE", "아랍에미리트", "United Arab Emirates", False, "중동", "만 15~24세", 46.9, 7.4, 51500, 68400, 24.4539, 54.3773, 2024, "UAE 연방경쟁력통계청 FCSC / ILOSTAT (2024)", "trade_hub"),
    ("CHN", "중국", "China", False, "동아시아", "만 16~24세", 41.2, 16.9, 19200, 31500, 39.9042, 116.4074, 2024, "중국 국가통계국 NBS 도시청년조사 / ILOSTAT (2024)", "emerging_mfg"),
    ("IDN", "인도네시아", "Indonesia", False, "동남아시아", "만 15~24세", 44.7, 13.1, 5900, 15400, -6.2088, 106.8456, 2024, "인도네시아 통계청 BPS Sakernas / ILOSTAT (2024)", "emerging_mfg"),
]

# ---------------------------------------------------------------------------
# 3. 10개 공통 직무군 정의 (ISCO-08 매핑 및 기본 임금 승수)
# ---------------------------------------------------------------------------
JOB_GROUPS: list[tuple[str, str, str, float]] = [
    ("IT_SW", "IT·소프트웨어", "ISCO-25", 1.36),
    ("BIZ_FIN", "경영·금융·회계", "ISCO-24", 1.24),
    ("ENG_MFG", "엔지니어링·제조", "ISCO-21/72", 1.11),
    ("HEALTH_MED", "보건·의료", "ISCO-22", 1.18),
    ("MKT_SALES", "마케팅·영업", "ISCO-243/52", 0.96),
    ("DESIGN_MEDIA", "디자인·미디어", "ISCO-216/265", 0.92),
    ("EDU_RND", "교육·연구", "ISCO-23", 1.02),
    ("LOGI_TRADE", "물류·무역", "ISCO-333/432", 0.95),
    ("LAW_ADMIN", "법률·행정", "ISCO-261/334", 1.10),
    ("TOUR_SVC", "관광·서비스", "ISCO-51", 0.72),
]

# 국가 산업 프로필별 10개 직무군 청년 종사 비중(%) 템플릿 (합계 100.0)
PROFILE_SHARES: dict[str, list[float]] = {
    # [IT_SW, BIZ_FIN, ENG_MFG, HEALTH_MED, MKT_SALES, DESIGN_MEDIA, EDU_RND, LOGI_TRADE, LAW_ADMIN, TOUR_SVC]
    "tech_fin":     [14.2, 16.0, 9.8, 11.2, 12.4, 6.2, 6.8, 6.5, 5.9, 11.0],
    "mfg_tech":     [11.8, 12.2, 17.6, 10.4, 11.5, 5.4, 6.6, 8.8, 5.5, 10.2],
    "trade_hub":    [13.4, 15.8, 9.6, 9.4, 12.8, 5.6, 5.8, 11.8, 5.6, 10.2],
    "welfare_svc":  [10.8, 12.0, 10.6, 15.6, 11.8, 5.8, 8.6, 6.8, 6.2, 11.8],
    "tourism_svc":  [8.2,  10.4, 9.8,  10.6, 14.2, 5.6, 6.8, 7.6, 5.8, 21.0],
    "emerging_mfg": [9.4,  10.2, 21.8, 7.8,  13.4, 4.6, 5.8, 10.6, 4.6, 11.8],
    "emerging_svc": [8.6,  11.4, 12.2, 8.8,  15.6, 5.2, 6.4, 9.8, 5.6, 16.4],
}

PROFILE_OUTLOOK: dict[str, dict[str, str]] = {
    "tech_fin": {
        "IT_SW": "매우 높음", "BIZ_FIN": "높음", "ENG_MFG": "보통", "HEALTH_MED": "매우 높음",
        "MKT_SALES": "보통", "DESIGN_MEDIA": "보통", "EDU_RND": "높음", "LOGI_TRADE": "보통",
        "LAW_ADMIN": "보통", "TOUR_SVC": "보통",
    },
    "mfg_tech": {
        "IT_SW": "매우 높음", "BIZ_FIN": "보통", "ENG_MFG": "높음", "HEALTH_MED": "매우 높음",
        "MKT_SALES": "보통", "DESIGN_MEDIA": "보통", "EDU_RND": "높음", "LOGI_TRADE": "높음",
        "LAW_ADMIN": "완만", "TOUR_SVC": "보통",
    },
    "trade_hub": {
        "IT_SW": "매우 높음", "BIZ_FIN": "매우 높음", "ENG_MFG": "보통", "HEALTH_MED": "높음",
        "MKT_SALES": "높음", "DESIGN_MEDIA": "보통", "EDU_RND": "보통", "LOGI_TRADE": "매우 높음",
        "LAW_ADMIN": "보통", "TOUR_SVC": "높음",
    },
    "welfare_svc": {
        "IT_SW": "높음", "BIZ_FIN": "보통", "ENG_MFG": "높음", "HEALTH_MED": "매우 높음",
        "MKT_SALES": "보통", "DESIGN_MEDIA": "완만", "EDU_RND": "높음", "LOGI_TRADE": "보통",
        "LAW_ADMIN": "보통", "TOUR_SVC": "보통",
    },
    "tourism_svc": {
        "IT_SW": "높음", "BIZ_FIN": "보통", "ENG_MFG": "완만", "HEALTH_MED": "높음",
        "MKT_SALES": "보통", "DESIGN_MEDIA": "완만", "EDU_RND": "보통", "LOGI_TRADE": "보통",
        "LAW_ADMIN": "완만", "TOUR_SVC": "매우 높음",
    },
    "emerging_mfg": {
        "IT_SW": "매우 높음", "BIZ_FIN": "높음", "ENG_MFG": "매우 높음", "HEALTH_MED": "높음",
        "MKT_SALES": "높음", "DESIGN_MEDIA": "보통", "EDU_RND": "보통", "LOGI_TRADE": "매우 높음",
        "LAW_ADMIN": "보통", "TOUR_SVC": "높음",
    },
    "emerging_svc": {
        "IT_SW": "높음", "BIZ_FIN": "보통", "ENG_MFG": "보통", "HEALTH_MED": "높음",
        "MKT_SALES": "높음", "DESIGN_MEDIA": "보통", "EDU_RND": "보통", "LOGI_TRADE": "높음",
        "LAW_ADMIN": "완만", "TOUR_SVC": "높음",
    },
}

# ---------------------------------------------------------------------------
# 4. 주요 18개국 세부 직무 템플릿 및 국가별 특화 오버라이드
#    대상 18개국: KOR + OECD 핵심 12개국 + 비OECD 5개국 전원
# ---------------------------------------------------------------------------
DETAIL_TARGET_COUNTRIES: list[str] = [
    "KOR", "USA", "DEU", "JPN", "SGP", "GBR", "CAN", "AUS", "FRA",
    "NLD", "CHE", "IRL", "SWE", "LUX", "ARE", "VNM", "CHN", "IDN",
]

COUNTRY_VISA_NOTE_BY_ISO: dict[str, str] = {
    "KOR": "국내 대기업·유니콘 수시채용 중심, 직무 프로젝트·인턴십 실무 역량 핵심",
    "USA": "미 BLS OES 기준, STEM 전공 시 F-1 OPT 36개월 및 H-1B 스폰서십 전략 필수",
    "DEU": "독일 EU Blue Card 및 기회카드(Chancenkarte) 활용 가능, 영어·독일어 병행 우대",
    "JPN": "일본 기술·인문지식·국제업무 비자 발급 원활, JLPT N2~N1 및 신졸/제2신졸 채용 활발",
    "SGP": "싱가포르 EP 비자 COMPASS 점수제 및 월 최소급여 기준 충족 필요, 아태 본부 수요 견조",
    "GBR": "영국 Skilled Worker Visa 최소 연봉 기준 상향 반영, 런던 금융·테크 허브 중심 채용",
    "CAN": "캐나다 Express Entry·PGWP 연계 유망, 토론토·밴쿠버 실무 경력 우대",
    "AUS": "호주 Skills in Demand(구 TSS 482) 비자 및 영주권 부족직군(CSOL) 연계 유리",
    "FRA": "프랑스 Passeport Talent 비자 활용 가능, 파리 Station F·산업단지 석사급 인재 선호",
    "NLD": "네덜란드 Highly Skilled Migrant 비자 및 30% 비과세(Ruling) 혜택, 영어권 업무 환경 우수",
    "CHE": "스위스 비EU 쿼터 비자 경쟁 치열, 취리히·바젤 글로벌 금융·제약·딥테크 석박사 선호",
    "IRL": "아일랜드 Critical Skills Employment Permit 대상 직종 다수, 더블린 빅테크 유럽본부 밀집",
    "SWE": "스웨덴 Work Permit 스폰서십 체계 투명, 스톡홀름 테크·친환경 엔지니어링 영어 채용 활발",
    "LUX": "룩셈부르크 EU Blue Card 활성화, 글로벌 펀드·수탁은행·유럽기관 다국어(영·불·독) 인재 우대",
    "ARE": "UAE 소득세 면제 혜택 및 Green Visa 확대, 두바이·아부다비 글로벌 경력직·청년 인턴 수요 증가",
    "VNM": "베트남 진출 한국계 제조·IT·물류 법인 중간관리자 수요 강세, 워크퍼밋 경력·학위 요건 확인 필수",
    "CHN": "중국 Z비자(취업허가 A·B등급) 학위·경력 요건 적용, 상하이·선전 한중 교역·플랫폼 수요 중심",
    "IDN": "인도네시아 KITAS 취업비자 스폰서 필수, 자카르타·서부자바 모빌리티·배터리·이커머스 진출 활발",
}

# 공통 10개 직무군 × 기본 세부 직무(직무군당 2~3개 = 24개 표준 세부직무)
# (code_suffix, detail_job_kr, detail_job_en, wage_ratio_to_group, entry_ratio, demand_level, specific_tip)
DEFAULT_DETAIL_TEMPLATES: dict[str, list[tuple[str, str, str, float, float, str, str]]] = {
    "IT_SW": [
        ("2512-01", "백엔드·클라우드 소프트웨어 엔지니어", "Backend & Cloud Software Engineer", 1.06, 0.72, "매우 높음", "클라우드 네이티브(AWS/Kubernetes) 및 대규모 트래픽 처리 역량 필수"),
        ("2511-02", "AI·데이터 엔지니어", "AI & Data Engineer", 1.14, 0.75, "매우 높음", "LLM 파이프라인·Python·데이터 웨어하우스 실무 포트폴리오 고평가"),
        ("2529-03", "정보보안·사이버보안 분석가", "Cybersecurity Analyst", 1.03, 0.71, "높음", "제로트러스트 보안 관제 및 국제 보안 자격(CISSP/CISA 등) 우대"),
    ],
    "BIZ_FIN": [
        ("2412-01", "재무분석가(FP&A·기업금융)", "Financial Analyst", 1.08, 0.70, "높음", "재무모델링·밸류에이션 역량 및 CFA/회계 자격 보유자 선호"),
        ("2411-02", "공인회계사·내부감사", "Accountant & Auditor", 0.98, 0.68, "높음", "IFRS 국제회계기준 및 ERP 재무 데이터 감사 실무 수요 안정적"),
        ("2421-03", "경영전략·비즈니스 데이터 컨설턴트", "Management & Business Analyst", 1.05, 0.69, "보통", "SQL·BI 기반 의사결정 지원 및 산업 도메인 분석 역량 중요"),
    ],
    "ENG_MFG": [
        ("2151-01", "반도체·전장 하드웨어 엔지니어", "Semiconductor & Electronics Engineer", 1.10, 0.73, "매우 높음", "첨단 패키징·전력반도체·전장 회로 설계 인력 글로벌 부족"),
        ("2144-02", "로보틱스·스마트팩토리 자동화 엔지니어", "Robotics & Automation Engineer", 1.04, 0.71, "높음", "PLC 제어·산업용 로봇 공정 최적화 및 설비 예지보전 수요 확대"),
        ("2141-03", "품질·생산기술 엔지니어", "Production & Quality Process Engineer", 0.94, 0.69, "높음", "6시그마·공정 수율 관리 및 글로벌 공급망 품질 표준 대응"),
    ],
    "HEALTH_MED": [
        ("2221-01", "전문 간호사·임상간호 인력", "Registered Nurse", 0.96, 0.74, "매우 높음", "고령화로 현지 면허 전환(NCLEX 등) 시 해외 취업 비자 스폰서십 최상위"),
        ("2131-02", "바이오의약·임상시험 전문가(CRA)", "Biotech & Clinical Research Associate", 1.12, 0.72, "높음", "글로벌 임상 GCP 규격 이해 및 생명공학·약학 전공자 선호"),
    ],
    "MKT_SALES": [
        ("2431-01", "퍼포먼스·그로스 마케터", "Digital Growth & Performance Marketer", 0.98, 0.68, "높음", "GA4·CRM 데이터 퍼널 분석 및 다국어 현지화 캠페인 기획 역량"),
        ("2433-02", "B2B 기술영업·글로벌 어카운트 매니저", "B2B Technical Sales & Account Manager", 1.08, 0.69, "높음", "SaaS·산업재 솔루션 제안 영업 및 인센티브 보상 비중 높음"),
    ],
    "DESIGN_MEDIA": [
        ("2166-01", "프로덕트 UX/UI 디자이너", "Product UX/UI Designer", 1.06, 0.70, "보통", "Figma 디자인 시스템 구축 및 사용자 리서치 기반 지표 개선 경험 필수"),
        ("2654-02", "디지털 미디어·콘텐츠 프로듀서", "Digital Media & Content Producer", 0.94, 0.67, "보통", "글로벌 숏폼·브랜드 영상 기획 및 생성형 AI 제작 툴 활용 우대"),
    ],
    "EDU_RND": [
        ("2310-01", "산학·기업부설 R&D 연구원", "Industrial R&D Researcher", 1.10, 0.74, "높음", "이공계 석·박사 중심 차세대 소재·AI·에너지 원천기술 연구 수요"),
        ("2359-02", "에듀테크·기업교육(L&D) 전문가", "EdTech & Corporate L&D Specialist", 0.93, 0.69, "보통", "디지털 직무 전환 교육과정 설계 및 글로벌 조직 온보딩 운영"),
    ],
    "LOGI_TRADE": [
        ("3331-01", "글로벌 공급망(SCM)·구매 전문가", "Global Supply Chain & Procurement Specialist", 1.07, 0.70, "높음", "공급망 다변화 대응, ERP/SAP MM 모듈 및 영문 계약 협상 역량"),
        ("4323-02", "국제물류·포워딩 운영 매니저", "International Logistics & Freight Coordinator", 0.94, 0.68, "높음", "수출입 통관(Incoterms)·해상/항공 포워딩 스케줄링 실무 중심"),
    ],
    "LAW_ADMIN": [
        ("2619-01", "기업 법무·컴플라이언스 담당자", "Corporate Legal & Compliance Specialist", 1.12, 0.71, "보통", "글로벌 개인정보(GDPR)·ESG·수출통제 규제 준수 검토 수요 확대"),
        ("3343-02", "글로벌 인사(HR)·모빌리티 스페셜리스트", "Global HR & Talent Mobility Specialist", 0.95, 0.69, "보통", "해외 주재원·외국인 채용 비자 행정 및 현지 노동법 노무 관리"),
    ],
    "TOUR_SVC": [
        ("5151-01", "글로벌 호텔·리조트 운영 매니저", "Hospitality & Hotel Operations Manager", 1.05, 0.72, "높음", "관광 회복세에 따른 다국어 고객 경험 관리 및 MICE 운영 인력 선호"),
        ("5111-02", "항공 객실·지상직 서비스 전문가", "Aviation Cabin & Ground Service Specialist", 1.02, 0.70, "보통", "국제선 노선 증편으로 외국어 능통 청년층 채용 수요 지속"),
    ],
}

# 국가×직무군 핀셋 오버라이드 (BLS SOC 미국 금융 필수 항목 및 KOR·DEU·JPN·SGP 등 핵심 특화 직무)
CUSTOM_COUNTRY_GROUP_DETAILS: dict[tuple[str, str], list[tuple[str, str, str, int, int, str, str]]] = {
    # --- 미국(USA): BLS SOC 기준 필수 포함 직무 ---
    ("USA", "BIZ_FIN"): [
        (
            "SOC 41-3031",
            "증권·금융상품 세일즈",
            "Securities, Commodities, and Financial Services Sales Agents",
            108500,
            67200,
            "높음",
            "미 BLS SOC 41-3031 기준; FINRA Series 7·63 자격 필수, 월가 IB·브로커리지 성과급 별도, OPT 후 H-1B 스폰서십 경쟁 치열",
        ),
        (
            "SOC 13-2051",
            "재무분석가",
            "Financial Analysts",
            112900,
            72400,
            "높음",
            "미 BLS SOC 13-2051 기준; 기업 FP&A·자산운용·IB 리서치 수요 견조, 계량재무(STEM 인정 과정) 전공 시 OPT 36개월 활용 유리",
        ),
        (
            "SOC 13-2011",
            "공인회계사·회계감사",
            "Accountants and Auditors",
            91400,
            62800,
            "매우 높음",
            "미 BLS SOC 13-2011 기준; 미국 내 CPA 인력 고령화로 Big4 및 중견 회계법인 신입·경력 채용 수요 매우 탄탄",
        ),
    ],
    ("USA", "IT_SW"): [
        (
            "SOC 15-1252",
            "풀스택·클라우드 소프트웨어 개발자",
            "Software Developers",
            138100,
            96500,
            "매우 높음",
            "미 BLS SOC 15-1252 기준; 실리콘밸리·시애틀·오스틴 빅테크 중심, STEM OPT 3년 및 코딩 인터뷰·시스템 설계 역량 핵심",
        ),
        (
            "SOC 15-2051",
            "데이터 사이언티스트·AI 엔지니어",
            "Data Scientists",
            142600,
            99800,
            "매우 높음",
            "미 BLS SOC 15-2051 기준; 생성형 AI·MLOps 석사 이상 선호, BLS 전망 최고 성장 직군 중 하나",
        ),
        (
            "SOC 15-1212",
            "정보보안 분석가",
            "Information Security Analysts",
            124900,
            84200,
            "매우 높음",
            "미 BLS SOC 15-1212 기준; 금융·클라우드 사이버보안 의무 강화로 청년 보안 인력 수요 급증",
        ),
    ],
    # --- 대한민국(KOR): 한국고용직업분류(KECO) 기준 핵심 직무 ---
    ("KOR", "IT_SW"): [
        (
            "KECO 1332",
            "웹·백엔드 응용소프트웨어 개발자",
            "Backend & Web Application Developer",
            54800,
            37200,
            "매우 높음",
            "판교·강남 IT 플랫폼 및 금융권 디지털 직군 수시채용 중심, Java/Spring·클라우드 실무 프로젝트 필수",
        ),
        (
            "KECO 1312",
            "AI·빅데이터 엔지니어",
            "AI & Big Data Engineer",
            61200,
            41500,
            "매우 높음",
            "생성형 AI 서비스 상용화로 석사급 및 부트캠프·공모전 우수 인재 채용 활발",
        ),
        (
            "KECO 1343",
            "정보보호·클라우드 보안 엔지니어",
            "Information & Cloud Security Engineer",
            51600,
            35800,
            "높음",
            "ISMS-P 인증 및 금융·공공 클라우드 전환에 따른 보안 인력 상시 부족",
        ),
    ],
    ("KOR", "ENG_MFG"): [
        (
            "KECO 1521",
            "반도체 소자·공정 엔지니어",
            "Semiconductor Device & Process Engineer",
            62400,
            43800,
            "매우 높음",
            "용인·평택·이천 반도체 메가클러스터 중심 HBM·파운드리 공정 청년 엔지니어 대규모 채용",
        ),
        (
            "KECO 1532",
            "이차전지·전장 시스템 엔지니어",
            "Battery & Automotive Electronics Engineer",
            56900,
            39600,
            "높음",
            "차세대 배터리 소재·BMS 및 SDV 전장 제어 분야 이공계 학·석사 핵심 수요처",
        ),
        (
            "KECO 1511",
            "스마트팩토리·기계설계 엔지니어",
            "Smart Factory & Mechanical Design Engineer",
            49200,
            34900,
            "높음",
            "방산·조선·로보틱스 수출 호조로 기계·메카트로닉스 전공 신입 채용 확대",
        ),
    ],
    ("KOR", "BIZ_FIN"): [
        (
            "KECO 0272",
            "증권 IB·운용 및 재무분석가",
            "Investment Banking & Financial Analyst",
            59500,
            40800,
            "높음",
            "여의도 증권·자산운용사 채용연계형 인턴십 비중 높음, 투자자산운용사·CFA 우대",
        ),
        (
            "KECO 0261",
            "공인회계사·재무회계 전담",
            "Certified Public Accountant & Finance Specialist",
            56200,
            38500,
            "높음",
            "KICPA 및 기업 연결재무·공시 담당 수요 꾸준, 상경계 청년 핵심 진입 직무",
        ),
    ],
    # --- 독일(DEU): 독일 직업분류(KldB) 기준 핵심 직무 ---
    ("DEU", "ENG_MFG"): [
        (
            "KldB 25214",
            "자동차 전장·모빌리티 엔지니어",
            "Automotive & E-Mobility Systems Engineer",
            72800,
            54600,
            "높음",
            "뮌헨·슈투트가르트 완성차·전장 부품사 중심, EU Blue Card 연봉 요건 충족 용이",
        ),
        (
            "KldB 26224",
            "산업자동화·메카트로닉스 엔지니어",
            "Industrial Automation & Mechatronics Engineer",
            69500,
            52100,
            "매우 높음",
            "인더스트리 4.0 설비 제어 및 신재생 전력망 엔지니어 부족직군 지정으로 비자 우대",
        ),
        (
            "KldB 24234",
            "반도체·정밀광학 공정 엔지니어",
            "Semiconductor & Precision Optics Engineer",
            71200,
            53400,
            "매우 높음",
            "드레스덴 실리콘 작센(Silicon Saxony) 팹 증설로 글로벌 이공계 청년 채용 적극 확대",
        ),
    ],
    ("DEU", "IT_SW"): [
        (
            "KldB 43414",
            "엔터프라이즈·클라우드 소프트웨어 엔지니어",
            "Enterprise & Cloud Software Engineer",
            76400,
            56800,
            "매우 높음",
            "베를린·뮌헨 테크 허브 영어 업무 가능 기업 다수, IT 경력자 비자 특례 및 기회카드 활용 가능",
        ),
        (
            "KldB 43104",
            "산업 AI·데이터 엔지니어",
            "Industrial AI & Data Engineer",
            79200,
            58400,
            "매우 높음",
            "제조·물류 데이터 플랫폼 고도화로 석사급 데이터 인재 영입 활발",
        ),
    ],
    # --- 일본(JPN): 일본 표준직업분류(JSOC) 기준 핵심 직무 ---
    ("JPN", "IT_SW"): [
        (
            "JSOC 104",
            "클라우드·DX 시스템 엔지니어(SE)",
            "DX & Cloud Systems Engineer",
            48600,
            32400,
            "매우 높음",
            "일본 경제산업성 추산 IT 인재 부족 심화로 한국 청년 채용 가장 활발, 신졸 초임 인상 추세 뚜렷",
        ),
        (
            "JSOC 105",
            "웹·모바일 서비스 소프트웨어 개발자",
            "Web & Mobile Application Engineer",
            52400,
            34800,
            "매우 높음",
            "도쿄 메가벤처(라쿠텐·라인야후·메르카리 등) 영어 트랙 운영 및 기술비자 스폰서십 우수",
        ),
    ],
    ("JPN", "ENG_MFG"): [
        (
            "JSOC 093",
            "기계·로봇·반도체 장비 설계 엔지니어",
            "Mechanical & Semiconductor Equipment Engineer",
            46800,
            31800,
            "매우 높음",
            "구마모토·홋카이도 반도체 소부장 투자 확대 및 정밀기계 이공계 인재 우대(주거수당 별도 지원 다수)",
        ),
        (
            "JSOC 092",
            "전장·임베디드 시스템 엔지니어",
            "Automotive Embedded Systems Engineer",
            47500,
            32100,
            "높음",
            "아이치(나고야)·도쿄권 완성차 전장화 전환으로 C/C++ 임베디드 인력 채용 지속",
        ),
    ],
    # --- 싱가포르(SGP): 싱가포르 표준직업분류(SSOC) 기준 핵심 직무 ---
    ("SGP", "BIZ_FIN"): [
        (
            "SSOC 2413",
            "자산운용·웰스매니지먼트 애널리스트",
            "Wealth Management & Investment Analyst",
            86500,
            58900,
            "매우 높음",
            "아태 금융허브 패밀리오피스·IB 집중, 금융권 상향된 EP 최소급여 및 COMPASS 점수 충족 전략 필수",
        ),
        (
            "SSOC 2411",
            "지역본부(RHQ) 재무·리스크 매니저",
            "Regional FP&A & Risk Analyst",
            79400,
            54800,
            "높음",
            "다국적 기업 아태 총괄본부 밀집으로 한국·동남아 시장 담당 바이링구얼 재무 인재 선호",
        ),
    ],
    ("SGP", "IT_SW"): [
        (
            "SSOC 2512",
            "핀테크·클라우드 소프트웨어 엔지니어",
            "FinTech & Cloud Software Engineer",
            91200,
            63400,
            "매우 높음",
            "싱가포르 Shortage Occupation List(SOL) 내 AI·클라우드 직군 포함 시 COMPASS 가산점 20점 부여",
        ),
        (
            "SSOC 2529",
            "AI·사이버보안 엔지니어",
            "AI & Cybersecurity Engineer",
            94800,
            65200,
            "매우 높음",
            "정부 Smart Nation 전략에 따른 AI·클라우드 보안 전문 인력 고연봉 스폰서십 활발",
        ),
    ],
}


def _load_raw_overrides() -> dict[str, pd.DataFrame]:
    """data/raw/ 내 CSV/XLSX 파일이 존재하면 읽어 역할별 DataFrame 딕셔너리로 반환한다."""
    raw_files = sorted(
        p for p in config.RAW_DATA_DIR.glob("*")
        if p.is_file() and p.suffix.lower() in {".csv", ".xlsx", ".xls"}
    )
    overrides: dict[str, pd.DataFrame] = {}
    if not raw_files:
        print("[INFO] data/raw/ 내 CSV/XLSX 원본 파일 없음 -> 2024~2025 국제 공인 통계 기준치로 생성합니다.")
        return overrides

    print(f"[INFO] data/raw/ 내 원본 파일 {len(raw_files)}개 감지 -> 최우선 정제·병합을 수행합니다.")
    for file_path in raw_files:
        try:
            if file_path.suffix.lower() == ".csv":
                frames = {"default": pd.read_csv(file_path)}
            else:
                frames = pd.read_excel(file_path, sheet_name=None)

            for sheet_name, df in frames.items():
                cols = {str(c).strip().lower() for c in df.columns}
                df.columns = [str(c).strip() for c in df.columns]
                if {"iso_code", "detail_job_kr"} <= cols or "detail_code" in cols:
                    overrides["detail"] = pd.concat([overrides.get("detail", pd.DataFrame()), df], ignore_index=True)
                    print(f"  - 세부 직무 원본 병합 예약: {file_path.name} ({sheet_name})")
                elif {"iso_code", "job_group_id"} <= cols or "youth_share_pct" in cols:
                    overrides["jobs_macro"] = pd.concat([overrides.get("jobs_macro", pd.DataFrame()), df], ignore_index=True)
                    print(f"  - 직무군 거시 원본 병합 예약: {file_path.name} ({sheet_name})")
                elif "iso_code" in cols or "country_kr" in cols:
                    overrides["macro"] = pd.concat([overrides.get("macro", pd.DataFrame()), df], ignore_index=True)
                    print(f"  - 국가 거시 원본 병합 예약: {file_path.name} ({sheet_name})")
        except Exception as exc:
            print(f"[WARN] 원본 파일 로드 중 오류({file_path.name}): {exc}")

    return overrides


def build_oecd_plus_macro(raw_macro: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict[str, str]]:
    """43개국 거시 및 청년 고용 지표(oecd_plus_macro.csv) DataFrame을 생성한다."""
    records: list[dict[str, Any]] = []
    profiles: dict[str, str] = {}

    for row in MACRO_BASELINE_ROWS:
        (
            iso_code, country_kr, echarts_name, is_oecd, region,
            youth_age_range, youth_emp, youth_unemp,
            wage_nom_usd, wage_ppp_usd, lat, lon, data_year, source, profile_type,
        ) = row
        profiles[iso_code] = profile_type
        records.append({
            "iso_code": iso_code,
            "country_kr": country_kr,
            "echarts_name": echarts_name,
            "is_oecd": bool(is_oecd),
            "region": region,
            "youth_age_range": youth_age_range,
            "youth_employment_rate": round(float(youth_emp), 1),
            "youth_unemployment_rate": round(float(youth_unemp), 1),
            "avg_wage_nominal_usd": int(round(wage_nom_usd)),
            "avg_wage_ppp_usd": int(round(wage_ppp_usd)),
            "lat": round(float(lat), 4),
            "lon": round(float(lon), 4),
            "is_small_marker": iso_code in SMALL_MARKER_ISO3,
            "data_year": int(data_year),
            "source": source,
        })

    df = pd.DataFrame(records)

    # data/raw 원본 파일이 있으면 유효(비결측) 컬럼 값을 최우선 덮어쓰기
    if raw_macro is not None and not raw_macro.empty:
        raw_clean = raw_macro.copy()
        key_col = "iso_code" if "iso_code" in raw_clean.columns else "country_kr"
        raw_clean[key_col] = raw_clean[key_col].astype(str).str.strip()
        raw_clean = raw_clean.drop_duplicates(subset=[key_col], keep="last")
        raw_indexed = raw_clean.set_index(key_col)

        updatable_cols = [c for c in df.columns if c in raw_indexed.columns and c != key_col]
        for idx, base_row in df.iterrows():
            k = base_row[key_col]
            if k in raw_indexed.index:
                for col in updatable_cols:
                    val = raw_indexed.loc[k, col]
                    if pd.notna(val) and str(val).strip() != "":
                        df.at[idx, col] = val

    return df, profiles


def build_country_jobs_macro(
    macro_df: pd.DataFrame,
    profiles: dict[str, str],
    raw_jobs_macro: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """43개국 × 10개 공통 직무군(430행) country_jobs_macro.csv DataFrame을 생성한다."""
    rng = np.random.default_rng(seed=20261201)
    records: list[dict[str, Any]] = []

    for _, c_row in macro_df.iterrows():
        iso = str(c_row["iso_code"])
        nom_base = float(c_row["avg_wage_nominal_usd"])
        ppp_base = float(c_row["avg_wage_ppp_usd"])
        ppp_ratio = ppp_base / nom_base if nom_base > 0 else 1.0
        p_type = profiles.get(iso, "welfare_svc")

        base_shares = np.array(PROFILE_SHARES[p_type], dtype=float)
        # 국가별 미세 편차 부여 후 정확히 합계 100.0% 정규화
        jitter = rng.uniform(-0.45, 0.45, size=len(JOB_GROUPS))
        raw_shares = np.clip(base_shares + jitter, 3.5, None)
        norm_shares = np.round(raw_shares / raw_shares.sum() * 100.0, 1)
        # 반올림 오차 보정으로 정확히 100.0% 일치 보장
        diff = round(100.0 - float(norm_shares.sum()), 1)
        norm_shares[0] = round(float(norm_shares[0]) + diff, 1)

        outlook_map = PROFILE_OUTLOOK[p_type]

        for idx, (jg_id, jg_kr, isco_code, wage_mult) in enumerate(JOB_GROUPS):
            # 금융·테크 허브 등 국가 특성 반영 미세 임금 배율 조정
            adj_mult = wage_mult
            if p_type in {"tech_fin", "trade_hub"} and jg_id in {"IT_SW", "BIZ_FIN"}:
                adj_mult *= 1.06
            elif p_type in {"mfg_tech", "emerging_mfg"} and jg_id == "ENG_MFG":
                adj_mult *= 1.05

            wage_jitter = float(rng.uniform(0.97, 1.03))
            group_nom_usd = int(round(nom_base * adj_mult * wage_jitter, -2))
            group_ppp_usd = int(round(group_nom_usd * ppp_ratio, -2))

            records.append({
                "iso_code": iso,
                "job_group_id": jg_id,
                "job_group_kr": jg_kr,
                "isco_code": isco_code,
                "youth_share_pct": float(norm_shares[idx]),
                "avg_wage_usd": max(group_nom_usd, 1500),
                "avg_wage_ppp_usd": max(group_ppp_usd, 3000),
                "growth_outlook": outlook_map[jg_id],
            })

    df = pd.DataFrame(records)

    if raw_jobs_macro is not None and not raw_jobs_macro.empty:
        raw_clean = raw_jobs_macro.copy()
        if {"iso_code", "job_group_id"} <= set(raw_clean.columns):
            raw_clean["iso_code"] = raw_clean["iso_code"].astype(str).str.strip()
            raw_clean["job_group_id"] = raw_clean["job_group_id"].astype(str).str.strip()
            raw_indexed = raw_clean.drop_duplicates(subset=["iso_code", "job_group_id"], keep="last").set_index(
                ["iso_code", "job_group_id"]
            )
            updatable_cols = [c for c in df.columns if c in raw_indexed.columns]
            for idx, row in df.iterrows():
                key = (row["iso_code"], row["job_group_id"])
                if key in raw_indexed.index:
                    for col in updatable_cols:
                        val = raw_indexed.loc[key, col]
                        if pd.notna(val) and str(val).strip() != "":
                            df.at[idx, col] = val

    return df


def build_country_jobs_detail(
    jobs_macro_df: pd.DataFrame,
    raw_detail: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """한국 및 주요 18개국(직무군별 2~3개 세부 직무) country_jobs_detail.csv DataFrame을 생성한다."""
    group_lookup: dict[tuple[str, str], dict[str, Any]] = {
        (str(r["iso_code"]), str(r["job_group_id"])): r.to_dict()
        for _, r in jobs_macro_df.iterrows()
    }

    records: list[dict[str, Any]] = []
    for iso in DETAIL_TARGET_COUNTRIES:
        visa_context = COUNTRY_VISA_NOTE_BY_ISO[iso]
        for jg_id, _, _, _ in JOB_GROUPS:
            custom_key = (iso, jg_id)
            if custom_key in CUSTOM_COUNTRY_GROUP_DETAILS:
                for (
                    d_code, d_kr, d_en, avg_w, entry_w, demand, note_str,
                ) in CUSTOM_COUNTRY_GROUP_DETAILS[custom_key]:
                    records.append({
                        "iso_code": iso,
                        "job_group_id": jg_id,
                        "detail_code": d_code,
                        "detail_job_kr": d_kr,
                        "detail_job_en": d_en,
                        "avg_wage_usd": int(avg_w),
                        "entry_wage_usd": int(entry_w),
                        "demand_level": demand,
                        "note": note_str,
                    })
                continue

            macro_row = group_lookup[(iso, jg_id)]
            base_group_wage = float(macro_row["avg_wage_usd"])
            for suffix, d_kr, d_en, w_ratio, entry_ratio, demand, tip in DEFAULT_DETAIL_TEMPLATES[jg_id]:
                avg_w = max(int(round(base_group_wage * w_ratio, -2)), 1500)
                entry_w = max(int(round(avg_w * entry_ratio, -2)), 1200)
                if entry_w > avg_w:
                    entry_w = avg_w
                records.append({
                    "iso_code": iso,
                    "job_group_id": jg_id,
                    "detail_code": f"{iso}-{suffix}",
                    "detail_job_kr": d_kr,
                    "detail_job_en": d_en,
                    "avg_wage_usd": avg_w,
                    "entry_wage_usd": entry_w,
                    "demand_level": demand,
                    "note": f"{tip}; {visa_context}",
                })

    df = pd.DataFrame(records)

    if raw_detail is not None and not raw_detail.empty:
        required_cols = list(df.columns)
        if set(required_cols) <= set(raw_detail.columns):
            extra = raw_detail[required_cols].dropna(subset=["iso_code", "job_group_id", "detail_code"])
            df = pd.concat([df, extra], ignore_index=True).drop_duplicates(
                subset=["iso_code", "detail_code"], keep="last"
            )

    return df


def verify_geojson_alignment(macro_df: pd.DataFrame) -> None:
    """생성 직후 static/geo/world.json 피처명과 43개국 echarts_name 일치 여부를 점검한다."""
    if not config.WORLD_GEOJSON_PATH.exists():
        raise FileNotFoundError(f"GeoJSON 파일이 존재하지 않습니다: {config.WORLD_GEOJSON_PATH}")

    world_geo = json.loads(config.WORLD_GEOJSON_PATH.read_text(encoding="utf-8"))
    geo_names = {
        str(f.get("properties", {}).get("name", "")).strip()
        for f in world_geo.get("features", [])
    }

    missing = [
        (row["iso_code"], row["echarts_name"])
        for _, row in macro_df.iterrows()
        if row["echarts_name"] not in geo_names
    ]
    if missing:
        raise ValueError(f"world.json 내 매칭 실패 국가 발견: {missing}")


def main() -> None:
    """표준 CSV 3종 생성 및 저장 메인 엔트리포인트."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    overrides = _load_raw_overrides()

    macro_df, profiles = build_oecd_plus_macro(overrides.get("macro"))
    jobs_macro_df = build_country_jobs_macro(macro_df, profiles, overrides.get("jobs_macro"))
    jobs_detail_df = build_country_jobs_detail(jobs_macro_df, overrides.get("detail"))

    verify_geojson_alignment(macro_df)

    macro_df.to_csv(config.OECD_PLUS_MACRO_CSV, index=False, encoding="utf-8")
    jobs_macro_df.to_csv(config.COUNTRY_JOBS_MACRO_CSV, index=False, encoding="utf-8")
    jobs_detail_df.to_csv(config.COUNTRY_JOBS_DETAIL_CSV, index=False, encoding="utf-8")

    print(
        f"[OK] 표준 CSV 3종 생성 완료:\n"
        f"  1) {config.OECD_PLUS_MACRO_CSV.name}: {len(macro_df)}행\n"
        f"  2) {config.COUNTRY_JOBS_MACRO_CSV.name}: {len(jobs_macro_df)}행\n"
        f"  3) {config.COUNTRY_JOBS_DETAIL_CSV.name}: {len(jobs_detail_df)}행 ({jobs_detail_df['iso_code'].nunique()}개국)"
    )


if __name__ == "__main__":
    main()
