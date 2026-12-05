# PROJECT SPEC: 한국과 세계의 청년 고용 탐색 AI 대시보드

본 문서는 **한국과 세계의 청년 고용 탐색 AI 대시보드 (OECD 38개국 + 비OECD 주요 진출국 5개국, 총 43개국)** 웹 애플리케이션의 전 개발 단계(Phase 0 ~ 최종 배포)에서 모든 모듈·스크립트·프론트엔드·AI 파이프라인이 반드시 준수해야 하는 **아키텍처 단일 진실 공급원(Single Source of Truth)** 및 **불변 규칙(Invariant Rules)**을 정의한다.

---

## 1. 불변 아키텍처 규칙 (7대 핵심 원칙)

### 규칙 1. 국가 공통 식별자 통일 (`ISO-3`)
- 시스템 내 모든 데이터 테이블, REST API 경로/쿼리 파라미터, 프론트엔드 지도/차트 이벤트, Vector DB 메타데이터의 **국가 공통 기본 키(Primary/Join Key)는 대문자 3자리 `ISO-3` 코드**(예: `KOR`, `USA`, `SGP`)로 완벽히 통일한다.
- 한글 국가명이나 영문 국가명은 표시용 속성(`country_ko`, `country_en`)으로만 사용하며 조인 키로 절대 사용하지 않는다.

### 규칙 2. 분석 대상 국가 구성 (총 43개국 고정)
- 분석 대상 국가는 **OECD 38개 회원국 전체**와 한국 청년의 해외 취업 수요가 높은 **비OECD 주요 진출국 5개국**을 합산한 **총 43개국**으로 구성한다.
  - **OECD 38개국**: `AUS`, `AUT`, `BEL`, `CAN`, `CHE`, `CHL`, `COL`, `CRI`, `CZE`, `DEU`, `DNK`, `ESP`, `EST`, `FIN`, `FRA`, `GBR`, `GRC`, `HUN`, `IRL`, `ISL`, `ISR`, `ITA`, `JPN`, `KOR`, `LTU`, `LUX`, `LVA`, `MEX`, `NLD`, `NOR`, `NZL`, `POL`, `PRT`, `SVK`, `SVN`, `SWE`, `TUR`, `USA`
  - **비OECD 5개국**: `SGP` (싱가포르), `VNM` (베트남), `ARE` (아랍에미리트), `CHN` (중국), `IDN` (인도네시아)

### 규칙 3. 표준 정제 데이터 관리 (CSV 3종 단일화)
- 원천 데이터는 `data/raw/`에 보관하되, 웹 애플리케이션(`services/`)과 RAG 인덱서(`scripts/`)가 참조하는 표준 데이터는 반드시 아래 **정제 CSV 3종(UTF-8 인코딩)**으로 일원화한다.
  1. `data/oecd_plus_macro.csv` (43행): `iso_code, country_kr, echarts_name, is_oecd, region, youth_age_range, youth_employment_rate, youth_unemployment_rate, avg_wage_nominal_usd, avg_wage_ppp_usd, lat, lon, is_small_marker, data_year, source`
  2. `data/country_jobs_macro.csv` (430행 = 43개국 × 10개 공통 직무군): `iso_code, job_group_id, job_group_kr, isco_code, youth_share_pct, avg_wage_usd, avg_wage_ppp_usd, growth_outlook`
  3. `data/country_jobs_detail.csv` (한국 및 주요국 직무군별 2~3개 세부 직무): `iso_code, job_group_id, detail_code, detail_job_kr, detail_job_en, avg_wage_usd, entry_wage_usd, demand_level, note`

### 규칙 4. 국가별 상이한 청년 연령 기준(`youth_age_range`) 필수 관리·표시·색인
- 국가별 통계청 및 국제기구 원천 통계마다 상이한 청년 연령 정의(예: `15~24세`, `16~24세`, `15~29세`, `19~29세` 등)를 **`data/oecd_plus_macro.csv`의 `youth_age_range` 필수(NOT NULL) 컬럼**으로 엄격히 관리한다.
- **프론트엔드 UI 의무**: 대시보드에서 특정 국가를 선택했을 때 열리는 **국가 상세 패널 상단에 작은 글씨(보조 캡션/메타 텍스트)**로 해당 국가 통계의 청년 연령 기준(`youth_age_range`)을 반드시 노출하여 통계 비교 시 착오를 방지한다.
- **챗봇 RAG 색인 의무**: Vector DB용 문서 생성 및 임베딩 색인 시 해당 국가의 `youth_age_range` 값을 문서 본문 텍스트와 메타데이터 필드에 **반드시 포함**하여, AI 챗봇이 수치 인용 및 국가 간 비교 답변 시 연령 기준 차이를 함께 설명하도록 강제한다.

### 규칙 5. Zero-Dependency 로컬 Vector DB 아키텍처
- Windows/최신 Python 환경에서 C++ 빌드 도구 충돌을 유발하는 `chromadb`, `faiss` 등의 외부 벡터 엔진은 **절대 사용하지 않는다**.
- 오직 **`numpy(.npz)` + `documents.json`** 기반의 순수 로컬 저장소(`vector_db/`)만 사용한다:
  - `vector_db/embeddings.npz`: L2 정규화된 `float32` 임베딩 행렬 저장
  - `vector_db/documents.json`: 각 벡터 인덱스와 1:1 매핑되는 문서 원문(`text`) 및 메타데이터(`id`, `iso3`, `country_ko`, `youth_age_range`, `doc_type`, `source` 등) 저장
  - 유사도 검색은 `numpy` 행렬 내적(Cosine Similarity)으로 인메모리 고속 연산한다.

### 규칙 6. 프론트엔드 차트 및 로컬 지도 규격
- 대시보드의 세계 지도 및 인터랙티브 통계 차트는 **Apache ECharts 5**를 표준 시각화 엔진으로 사용한다.
- 세계 지도 GeoJSON 데이터는 외부 CDN 의존성을 제거하고 반드시 로컬 정적 경로인 **`/static/geo/world.json`**(`static/geo/world.json`)에서 로드하여 렌더링하며, GeoJSON 피처와 표준 데이터의 매핑 기준 역시 `ISO-3` 코드를 따른다.

### 규칙 7. Gemini 공식 최신 SDK 단일 사용 및 환경 설정 분리
- 레거시 패키지(`google-generativeai`) 사용을 금지하며, 모든 생성형 응답 및 텍스트 임베딩 호출은 최신 공식 SDK인 **`google-genai` (`from google import genai`)**만 사용한다.
- API 키 및 모델 설정은 코드 내 하드코딩을 절대 금지하고 `config.py`를 통해 `.env`에서 로드한다:
  - `GEMINI_API_KEY`: Google Gemini API 인증 키
  - `SERPER_API_KEY`: 실시간 최신 채용/정책 보완 검색용 Serper API 키
  - `GEMINI_CHAT_MODEL`: 기본값 `gemini-2.5-flash`
  - `GEMINI_EMBED_MODEL`: 기본값 `gemini-embedding-001`

---

## 2. 표준 디렉터리 구조 및 역할

```text
project_root/
├── PROJECT_SPEC.md          # 프로젝트 아키텍처 및 불변 규칙 규격서 (본 문서)
├── requirements.txt         # 경량·순수 Python 휠 중심 필수 의존성 목록
├── config.py                # .env 환경변수 로더 및 전역 경로/국가 상수 정의
├── .env                     # 실제 API 키 및 모델 오버라이드 설정 (Git 제외)
├── .env.example             # 환경변수 템플릿
├── data/
│   ├── raw/                 # OECD, World Bank, ILO, 각국 통계청 등 원천 데이터 보관
│   ├── oecd_plus_macro.csv  # [표준 CSV 1] 43개국 거시·청년고용 지표 (youth_age_range 필수)
│   ├── country_jobs_macro.csv   # [표준 CSV 2] 국가별 산업/직군 거시 일자리 데이터
│   └── country_jobs_detail.csv  # [표준 CSV 3] 국가별 세부 유망 직무·비자·채용 상세 데이터
├── scripts/                 # 데이터 전처리(ETL), GeoJSON 검증, Vector DB 임베딩 빌드 스크립트
├── services/                # 비즈니스 로직 계층 (데이터 로더, 로컬 Vector 검색, Gemini RAG, Serper 검색, 캐시)
├── vector_db/               # Zero-Dependency 로컬 벡터 저장소 (embeddings.npz + documents.json)
├── static/
│   ├── geo/
│   │   └── world.json       # Apache ECharts 5 전용 로컬 세계 지도 GeoJSON
│   ├── css/                 # 대시보드 스타일시트
│   └── js/                  # ECharts 지도/차트 제어, 국가 상세 패널, AI 챗봇 클라이언트 스크립트
├── templates/               # Flask Jinja2 HTML 템플릿
└── tests/                   # 데이터 정합성(43개국 ISO-3, youth_age_range), Vector 검색, API 엔드포인트 테스트
```

---

## 3. 43개국 마스터 레퍼런스 테이블 (`ISO-3`)

### 3.1 OECD 회원국 (38개국)

| ISO-3 | 국문명 | 영문명 | 그룹 | ISO-3 | 국문명 | 영문명 | 그룹 |
| :---: | :--- | :--- | :---: | :---: | :--- | :--- | :---: |
| `AUS` | 호주 | Australia | OECD | `ISL` | 아이슬란드 | Iceland | OECD |
| `AUT` | 오스트리아 | Austria | OECD | `ISR` | 이스라엘 | Israel | OECD |
| `BEL` | 벨기에 | Belgium | OECD | `ITA` | 이탈리아 | Italy | OECD |
| `CAN` | 캐나다 | Canada | OECD | `JPN` | 일본 | Japan | OECD |
| `CHE` | 스위스 | Switzerland | OECD | `KOR` | 대한민국 | South Korea | OECD |
| `CHL` | 칠레 | Chile | OECD | `LTU` | 리투아니아 | Lithuania | OECD |
| `COL` | 콜롬비아 | Colombia | OECD | `LUX` | 룩셈부르크 | Luxembourg | OECD |
| `CRI` | 코스타리카 | Costa Rica | OECD | `LVA` | 라트비아 | Latvia | OECD |
| `CZE` | 체코 | Czechia | OECD | `MEX` | 멕시코 | Mexico | OECD |
| `DEU` | 독일 | Germany | OECD | `NLD` | 네덜란드 | Netherlands | OECD |
| `DNK` | 덴마크 | Denmark | OECD | `NOR` | 노르웨이 | Norway | OECD |
| `ESP` | 스페인 | Spain | OECD | `NZL` | 뉴질랜드 | New Zealand | OECD |
| `EST` | 에스토니아 | Estonia | OECD | `POL` | 폴란드 | Poland | OECD |
| `FIN` | 핀란드 | Finland | OECD | `PRT` | 포르투갈 | Portugal | OECD |
| `FRA` | 프랑스 | France | OECD | `SVK` | 슬로바키아 | Slovak Republic | OECD |
| `GBR` | 영국 | United Kingdom | OECD | `SVN` | 슬로베니아 | Slovenia | OECD |
| `GRC` | 그리스 | Greece | OECD | `SWE` | 스웨덴 | Sweden | OECD |
| `HUN` | 헝가리 | Hungary | OECD | `TUR` | 튀르키예 | Türkiye | OECD |
| `IRL` | 아일랜드 | Ireland | OECD | `USA` | 미국 | United States | OECD |

### 3.2 비OECD 주요 진출국 (5개국)

| ISO-3 | 국문명 | 영문명 | 그룹 | 비고 |
| :---: | :--- | :--- | :---: | :--- |
| `SGP` | 싱가포르 | Singapore | NON_OECD | 아태 금융·IT·글로벌 본부 허브 |
| `VNM` | 베트남 | Vietnam | NON_OECD | 제조·IT·현지 진출 한국계 기업 핵심 거점 |
| `ARE` | 아랍에미리트 | United Arab Emirates | NON_OECD | 중동 인프라·에너지·항공·서비스 진출 거점 |
| `CHN` | 중국 | China | NON_OECD | 동아시아 교역·제조·플랫폼 대형 시장 |
| `IDN` | 인도네시아 | Indonesia | NON_OECD | 아세안 최대 인구·모빌리티·자원 신흥 거점 |

---

## 4. 기술 스택 및 의존성 원칙

- **Backend**: Python 3 + `flask`, `python-dotenv`, `cachetools`
- **Data & Vector Engine**: `pandas`, `numpy`, `openpyxl` (`vector_db/embeddings.npz` + `vector_db/documents.json`)
- **AI & Search**: `google-genai` (`from google import genai`), `requests` (Serper API 연동)
- **Frontend**: HTML5, CSS3, Vanilla JS, **Apache ECharts 5**, 로컬 GeoJSON (`/static/geo/world.json`)
- **금지 패키지**: `chromadb`, `faiss`, `faiss-cpu`, `google-generativeai` 등 C++ 빌드 충돌 우려 패키지 및 지원 종료(Deprecated) SDK 일체
