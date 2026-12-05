# 한국과 세계의 청년 고용 탐색 AI 대시보드 (43개국)

**OECD 38개 회원국 전체 + 비OECD 주요 해외취업 진출국 5개국(싱가포르·베트남·UAE·중국·인도네시아), 총 43개국**의 청년 고용 지표와 직무별 연봉을 한눈에 탐색하고, **3-Way 하이브리드 AI 챗봇(공식통계 RAG + Pandas 계산 + Serper 실시간 검색)**으로 심층 비교할 수 있는 웹 애플리케이션입니다.

---

## 1. 주요 기능 요약

- **인터랙티브 세계 지도 (Apache ECharts 5 + 로컬 GeoJSON)**
  - `청년 고용률(%)` · `명목 평균 임금($)` · `물가보정(PPP) 실질 임금($)` 3종 지표 즉시 전환
  - 소형국·주요 관심국 11개국(`KOR, SGP, LUX, ISR, NLD, BEL, CHE, IRL, ARE, DNK, AUT`) 클릭 미스 방지 보조 핀(`effectScatter`) 제공
- **청년 연령 기준(`youth_age_range`) `~29세` 통합 정렬 및 투명 표기**
  - 대졸 주력 취업 연령대를 포함해 한국과 공정하게 비교할 수 있도록 **42개국 청년 고용·실업 지표를 `만 15~29세`(최소 취업연령 16세 국가인 미국·영국·스페인·아이슬란드는 `만 16~29세`)로 통일**하고, 통계 미공표 예외국(중국 `만 16~24세`) 및 국제기구 `15~24세` 참고치를 상세 패널·AI 답변에 투명하게 안내
- **2-Depth 직무 분석 패널**
  - 1-Depth: 10대 공통 직무군의 평균 임금(명목/PPP) 및 청년 종사 비중 가로 막대 차트 (43개국 전체)
  - 2-Depth: 막대 클릭 시 주요 17개국은 세부 직무(평균 연봉·신입 초봉·채용 수요·비자 요건) 카드 리스트가 펼쳐지며, 나머지 26개국도 **공식 실측치(Eurostat 30세 미만 대분류 / OECD·ILO 15~24세 전직종 평균)**와 **직무군 환산 추정치** 두 수치를 병기한 요약 카드 및 원클릭 AI 신입 초봉 실시간 검색을 제공
- **하단 전체 폭(100%) 43개국 심층 비교 2-탭 섹션**
  - **탭 1 (`전체 순위 비교표`)**: 43개국 전체·OECD(38)·비OECD(5) 필터, 검색, 다중 지표 정렬 및 한국(`KOR`) 대비 격차 비교표
  - **탭 2 (`고용률 × 임금 분포 점 그래프`)**: 세로축 청년 고용률(`%`) × 가로축 평균 임금(`PPP($)`/`명목($)` 전환) 산점도, **대한민국(`KOR`) 단독 강조 마커(`effectScatter`)** 및 OECD 38개국 평균 4분면 기준선 제공
- **3-Way 하이브리드 AI 챗봇**
  1. **공식통계 RAG (`tool_search_official_stats`)**: Zero-Dependency 로컬 NumPy Vector DB(`embeddings.npz` + `documents.json`, 120개 청크) 검색
  2. **Pandas 계산 (`tool_calculate_stats`)**: 다조건 필터링·순위 산출(`rank`) 및 최대 5개국 직접 비교(`compare`)
  3. **실시간 웹 검색 (`tool_search_realtime_web`)**: 색인 외 질문(비자·체류 요건·현지 물가·월세·세금·최신 채용 동향 등) 시 Serper API 자동 호출 및 클릭 가능한 참고 링크 섹션 함께 제시

---

## 2. 프로젝트 디렉터리 구조

```text
경영통계 기말 과제/
├── app.py                        # Flask 웹 서버 엔트리포인트 (/, /api/overview, /api/country/<iso>, /api/chat)
├── config.py                     # .env 환경변수 로더, 전역 경로·43개국 상수, 시작 시점 키 점검
├── requirements.txt              # C++ 컴파일 불필요 경량 패키지 목록
├── PROJECT_SPEC.md               # 아키텍처 단일 진실 공급원(7대 불변 규칙)
├── README.md                     # 실행 및 데이터 갱신 안내서 (본 문서)
├── .env                          # 실제 API 키 설정 파일 (Git 업로드 제외)
├── .env.example                  # .env 작성용 예시 템플릿
├── data/
│   ├── raw/                      # OECD·ILOSTAT·Eurostat·통계청·e-Stat·BPS 등 원본 데이터 폴더
│   ├── oecd_plus_macro.csv       # [표준 CSV 1] 43개국 거시·청년고용 지표 (youth_age_range 필수)
│   ├── country_jobs_macro.csv    # [표준 CSV 2] 43개국 × 10대 직무군(430행) 요약
│   └── country_jobs_detail.csv   # [표준 CSV 3] 주요 17개국 344개 세부 직무·초봉·비자 상세
├── scripts/
│   ├── etl_replace_real_data.py  # data/raw/ 공식 실데이터 전수 정제·병합 및 표준 CSV 3종 생성 ETL
│   ├── generate_datasets.py      # 추가 조사 파일 병합 및 표준 CSV 3종 생성 보조 스크립트
│   └── build_index.py            # CSV 3종 청킹 -> Gemini 임베딩 -> 로컬 Vector DB 생성 스크립트
├── services/
│   ├── stats_engine.py           # Pandas 인메모리 캐시 및 순위·비교 통계 연산 엔진
│   ├── rag_engine.py             # 로컬 NumPy 코사인 유사도 검색 엔진 + TTLCache
│   ├── search_engine.py          # Serper 실시간 영문 웹 검색 모듈 + TTLCache
│   └── chatbot_agent.py          # Gemini 3-Way Function Calling 하이브리드 에이전트
├── vector_db/
│   ├── embeddings.npz            # L2 정규화 float32 임베딩 행렬
│   └── documents.json            # 자연어 요약 청크 원문 및 메타데이터
├── static/
│   ├── geo/world.json            # 로컬 세계 지도 GeoJSON
│   ├── css/style.css             # 1920x1080 프로젝터 최적화 스타일시트
│   └── js/
│       ├── echarts.min.js        # 로컬 Apache ECharts 5 번들
│       ├── dashboard.js          # 세계 지도·상세 패널·2-Depth 차트 컨트롤러
│       └── chat.js               # 하이브리드 AI 챗봇 UI·안전 마크다운 렌더러
├── templates/
│   └── index.html                # 메인 대시보드 템플릿
└── tests/                        # Phase 1~4 및 43개국 전수 E2E 자동 검증 테스트
```

---

## 3. 빠른 시작 및 실행 방법 (초보자 기준)

### Step 1. 필수 패키지 설치
터미널(PowerShell 또는 명령 프롬프트)을 열고 프로젝트 폴더로 이동한 뒤 아래 명령어를 실행합니다.

```powershell
python -m pip install -r requirements.txt
```

### Step 2. `.env` API 키 확인
프로젝트 루트 폴더에 `.env` 파일이 있는지 확인합니다. 없다면 `.env.example`을 복사해 `.env` 파일을 만들고 키를 입력합니다.

```ini
GEMINI_API_KEY=발급받은_제미나이_API_키
SERPER_API_KEY=발급받은_서퍼_API_키
GEMINI_CHAT_MODEL=gemini-2.5-flash
GEMINI_EMBED_MODEL=gemini-embedding-001
```
> 서버 시작 시 API 키가 비어 있으면 콘솔에 `[STARTUP NOTICE]` 안내 문구가 자동으로 출력됩니다.

### Step 3. 웹 대시보드 서버 실행
```powershell
python app.py
```
콘솔에 `[STARTUP OK]`와 주소가 출력되면 웹 브라우저(Chrome/Edge 권장)에서 아래 주소로 접속합니다:
- **접속 주소**: `http://127.0.0.1:5000`

---

## 4. 새로운 조사 데이터(`data/raw/`) 추가 및 AI 색인 갱신 절차

향후 최신 연도 OECD·통계청 조사 파일(`.csv` 또는 `.xlsx`)을 반영하고 싶을 때는 아래 **3단계 순서**만 그대로 따라 하면 됩니다.

### 1단계: 원본 파일을 `data/raw/` 폴더에 넣기
새로 수집한 CSV 또는 엑셀(`.xlsx`) 파일을 `data/raw/` 폴더 안에 복사해 넣습니다.
- 국가 거시 파일 예시 컬럼: `iso_code`(예: `KOR`, `USA`), `youth_age_range`, `youth_employment_rate`, `youth_unemployment_rate`, `avg_wage_nominal_usd`, `avg_wage_ppp_usd`, `data_year`, `source`
- 직무군 파일 예시 컬럼: `iso_code`, `job_group_id`, `youth_share_pct`, `avg_wage_usd`, `avg_wage_ppp_usd`
- 세부 직무 파일 예시 컬럼: `iso_code`, `job_group_id`, `detail_code`, `detail_job_kr`, `detail_job_en`, `avg_wage_usd`, `entry_wage_usd`, `demand_level`, `note`

### 2단계: 표준 CSV 3종 재생성 (`etl_replace_real_data.py` / `generate_datasets.py`)
아래 명령어를 실행하면 `data/raw/`에 넣은 공식 실데이터 수치를 병합·정제하여 `data/` 폴더의 표준 CSV 3종을 자동으로 다시 생성합니다.

```powershell
python scripts/etl_replace_real_data.py
```

### 3단계: AI 챗봇용 로컬 Vector DB 재구축 (`build_index.py`)
대시보드 수치와 AI 챗봇(RAG)이 알고 있는 수치를 100% 일치시키기 위해 임베딩 색인 스크립트를 다시 실행합니다.

```powershell
python scripts/build_index.py
```
> 무료 티어 분당 토큰 한도(429) 방어 로직이 자동 작동하므로 약 3~5분 기다리면 `vector_db/embeddings.npz`와 `vector_db/documents.json`이 안전하게 갱신됩니다. 완료 후 `python app.py`로 서버를 다시 켜면 모든 변경 사항이 즉시 반영됩니다.

---

## 5. 전체 자동 검증 테스트 실행

데이터 무결성, RAG 검색 정확도, API 응답, 하이브리드 챗봇 및 43개국 전수 E2E 점검을 한 번에 실행하려면 아래 명령어를 입력합니다.

```powershell
python -m unittest discover -s tests -v
```
