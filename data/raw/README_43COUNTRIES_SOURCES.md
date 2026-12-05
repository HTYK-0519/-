# OECD 38개국 및 아시아·중동 주요 5개국(총 43개국) 청년(15~24세) 직무별 고용·실업 통계 데이터셋 및 공식 출처

본 폴더(`c:\AI-study\usa\04_global_43countries_youth_occupation`)에는 **OECD 38개 전체 회원국**과 **중국(`CHN`), 싱가포르(`SGP`), 아랍에미리트(`ARE`), 인도네시아(`IDN`), 베트남(`VNM`)** 총 43개국의 청년층 직무별 고용·실업 원본 데이터 및 사용자 CSV 호환 정제 파일이 수록되어 있습니다.

---

## 1. 국가별 청년 연령 기준 안내 (15~24세 원칙 및 ±2세 공식 예외)

국제노동기구(ILOSTAT) 및 OECD 표준 청년 연령대는 **만 15~24세(`AGE_YTHADULT_Y15-24`)**이나, 일부 국가는 국내 노동법상 최저 취업연령(의무교육 종료 연령 16세) 또는 조사 기준에 따라 **만 16~24세(+1세 차이)**를 공식 청년 통계로 집계하여 ILOSTAT에 제출합니다.

| 구분 | 해당 국가 (`iso_code`) | 적용 연령대 | 비고 |
| :--- | :--- | :--- | :--- |
| **표준 (38개국)** | `AUS`, `AUT`, `BEL`, `CAN`, `CHL`, `COL`, `CRI`, `CZE`, `DNK`, `EST`, `FIN`, `FRA`, `DEU`, `GRC`, `HUN`, `IRL`, `ISR`, `ITA`, `JPN`, `KOR`, `LVA`, `LTU`, `LUX`, `MEX`, `NLD`, `NZL`, `NOR`, `POL`, `PRT`, `SVK`, `SVN`, `SWE`, `CHE`, `TUR`, `SGP`, `ARE`, `IDN`, `VNM` | **만 15~24세** | 한국(`KOR`)은 국내 청년기본법상 15~29세를 병기하나, 국제비교 정확성을 위해 통계청이 ILOSTAT에 제출한 **만 15~24세** 실측치를 적용함 (`SGP`는 거주자 기준) |
| **법정 최저연령 16세 기준 (5개국)** | `USA`(미국), `GBR`(영국), `ESP`(스페인), `ISL`(아이슬란드), `CHN`(중국) | **만 16~24세** | 법정 경제활동 조사 최저 연령이 16세인 국가들 (요청하신 ±2세 허용 범위 내 공식 통계, 중국 실업률은 2023년 말 개편된 비재학생 도시조사실업률 기준) |

---

## 2. 통계 지표 산식 및 방법론 안내 ("청년 직무별 고용률 및 실업률")

국제노동통계 기준(ILO ICLS / Eurostat EU-LFS)에서 비경제활동인구(재학생 등)와 신규 구직자(첫 일자리 탐색자)는 특정 직무(ISCO)에 귀속되지 않으므로, 본 데이터셋에서는 활용 목적에 맞게 **두 가지 고용률 지표**와 **직무별 실업률 지표**를 모두 투명하게 산출·수록했습니다.

1. **청년 직무별 취업자 수 (`youth_employed_thousands`) 및 청년 고용 내 직무 비중 (`youth_occ_share_pct` / `youth_share_in_10groups_pct`)**
   - ILOSTAT `EMP_TEMP_SEX_AGE_OCU_NB_A` (ISCO-08 1자리, 40개국 실측) 및 `EMP_TEMP_AGE_OC2_NB_A` (ISCO-08 2자리, 39개국 실측), 캐나다 통계청 `98-10-0591-01`, UNdata Table 322 (`CHN`, `NZL` 인구총조사) 기반 공식 수치입니다.
2. **지표 ① — 청년 인구 대비 직무 고용률 기여도 (`youth_pop_emp_rate_contrib_pct`, 단위: %p)**
   - 산식: `(해당 직무 청년 취업자 수 ÷ 국가 청년 생산가능인구) × 100` (`= 국가 청년 고용률 × 청년 직무 비중`)
   - 모든 ISCO 대분류 직무의 값을 합산하면 **해당 국가의 공식 청년 고용률(`country_youth_emp_rate_pct`)과 정확히 일치**합니다.
3. **지표 ② — 청년 직무 내 취업률 (`youth_within_occ_emp_rate_pct`, 단위: %)**
   - 산식: `100% - 청년 직무별 실업률(youth_occ_unemp_rate_pct)`
   - 해당 직무군에 진입·종사하는 청년 경제활동인구 중 현재 취업 상태인 비율을 나타냅니다.
4. **청년 직무별 실업률 (`youth_occ_unemp_rate_pct`, 단위: %)**
   - **국제 통계 구조상 특징**: ILOSTAT 및 Eurostat을 포함한 대다수 국가 경제활동인구조사는 표본오차 문제와 청년 신규 구직자(직전 직무 없음) 비중 때문에 `연령(15~24세) × 세부직무(ISCO)` 교차 실업률을 별도 공표하지 않고, **국가 전체 청년(15~24세) 실업률**과 **전연령 직전 직무별 실업자 수(`UNE_PUNE_SEX_OCU_NB_A` / `lfsa_ugpis`)**를 각각 공표합니다.
   - 이에 따라 각 행의 `data_methodology` 컬럼에 산출 단계를 명확히 구분 표기했습니다:
     - **캐나다(`CAN`)**: 캐나다 통계청(`98-10-0591-01`)의 **15~24세 직무별 실측 취업·실업자 비율**을 최신 LFS(`14-10-0416-01` / ILOSTAT) 청년 실업률 수준에 연동하여 직접 산출
     - **전연령 직무별 실업 통계 보유국(미국·한국·독일·프랑스·이탈리아·스페인·스위스·네덜란드 등 33개국)**: 각국의 공식 `ILOSTAT UNE_PUNE_SEX_OCU_NB_A`(직전 직무별 실업률)는 `all_age_experienced_occ_unemp_rate_pct` 컬럼에 원문 그대로 수록하고, 국가별 직무 상대 실업위험도(`직무 실업률 ÷ 전체 유경험 실업률`)를 해당 국가의 공식 **15~24세 청년 실업률**에 정합 보정하여 산출
     - **직무별 실업 미공표국(`AUS`, `NZL`, `JPN`, `IDN`, `ARE`, `VNM`, `CHN` 등)**: 싱가포르(`SGP`, MOM PMET vs 비PMET 공식 실업률 비율), 영국(`GBR`, ILO 숙련도별 실업률) 또는 OECD/ILO 33개국 실측 중앙값 상대위험도 프로파일을 해당 국가의 **공식 청년 실업률(`ILOSTAT UNE_DEAP_SEX_AGE_RT_A`)**에 고정(anchoring)하여 산출

---

## 3. 생성된 파일 목록

### `02_processed_csv/` (분석 및 대시보드 즉시 적용 가능, UTF-8-BOM 인코딩)
1. **`01_43countries_youth_macro_verified_summary.csv` (43행)**
   - 43개국 전체의 최신 공식 청년(15~24세 / 16~24세) 고용률, 실업률, 청년 인구·경제활동인구·취업자·실업자 수 및 기존 업로드 CSV #1과의 비교 검증표
2. **`02_43countries_youth_isco1digit_emp_unemp.csv` (430행)**
   - 43개국 × 국제표준직업분류(ISCO-08) 1자리 10개 대분류별 청년 취업자 수, 직무 비중, 청년 인구 대비 고용률 기여도(%p), 직무 내 취업률(%), 청년 직무별 실업률(%), 전연령 유경험 직무 실업률(%) 마스터 데이터
3. **`03_40countries_youth_isco2digit_official.csv` (1,500+행)**
   - ILOSTAT 공식 ISCO-08 2자리(중분류 43개 직무군: `ISCO-25` 정보통신 전문가, `ISCO-24` 경영·금융 전문가, `ISCO-21` 이공학 전문가, `ISCO-22/32` 보건의료 등) 청년(15~24세) 취업자 수 및 고용 비중 실측 원본 정제 데이터
4. **`04_43countries_10jobgroups_youth_emp_unemp_compatible.csv` (430행 — 업로드하신 3번째 CSV 완벽 호환본)**
   - 업로드하신 CSV #3의 43개국 × 10대 직무군(`IT_SW`, `BIZ_FIN`, `ENG_MFG`, `HEALTH_MED`, `MKT_SALES`, `DESIGN_MEDIA`, `EDU_RES`, `LOGI_TRADE`, `LAW_ADMIN`, `TOUR_SVC`) 구조 그대로 실제 ISCO-08 2자리/1자리 청년 취업자 수, 실제 10대 직무군 청년 비중(`youth_share_in_10groups_pct`), 청년 고용률·취업률·실업률 및 출처를 결합한 통합 파일

### `01_raw_official_sources/` (인터넷에서 다운로드한 기관별 원본 데이터)
- `ilostat_EMP_TEMP_SEX_AGE_OCU_NB_A.csv`: ILOSTAT 성·연령·ISCO 대분류별 취업자 원본
- `ilostat_EMP_TEMP_AGE_OC2_NB_A.csv`: ILOSTAT 연령·ISCO 2자리 중분류별 취업자 원본
- `ilostat_EMP_3EMP_SEX_AGE_OCU_NB_A.csv`: ILOSTAT 청년 세부연령·직무별 취업자 원본
- `ilostat_UNE_PUNE_SEX_OCU_NB_A.csv` & `ilostat_EMP_TEMP_SEX_OCU_NB_A.csv`: ILOSTAT 직전 직무별 실업자 및 전연령 직무별 취업자 원본
- `ilostat_EMP_2EMP_SEX_OCU_NB_A.csv`: ILO 모델 추정 43개국 전체 직무별 취업자 원본
- `ilostat_EMP_DWAP_SEX_AGE_RT_A.csv`, `ilostat_UNE_DEAP_SEX_AGE_RT_A.csv`, `ilostat_POP_XWAP_SEX_AGE_NB_A.csv`, `ilostat_EAP_TEAP_SEX_AGE_NB_A.csv`, `ilostat_UNE_TUNE_SEX_AGE_NB_A.csv`: ILOSTAT 43개국 청년 고용률·실업률·인구·경제활동인구·실업자 원본
- `statcan_98100591_canada_youth_15_24_noc2021.csv`: 캐나다 통계청(StatCan) 15~24세 NOC 2021 직무별 취업자·실업자·청년실업률 원본
- `undata_table322_chn_nzl_census_isco08.csv`: UN 통계국(UNdata Table 322) 중국(2020 인구총조사 16~24세)·뉴질랜드(인구총조사 15~24세) 직무별 취업자 원본
- `eurostat_lfsa_egais_y15_24.json`, `eurostat_lfsa_ugpis_prev_occ.json`: 유럽연합 통계청(Eurostat) EU-LFS 청년 직무별 취업자 및 직전 직무별 실업자 원본

---

## 4. 공식 출처 URL 목록

1. **ILOSTAT (International Labour Organization — 주 출처, 43개국 공통)**
   - 포털: https://ilostat.ilo.org/
   - 오픈 API 엔드포인트: `https://rplumber.ilo.org/data/indicator/?id=EMP_TEMP_SEX_AGE_OCU_NB_A`, `EMP_TEMP_AGE_OC2_NB_A`, `UNE_PUNE_SEX_OCU_NB_A`, `EMP_DWAP_SEX_AGE_RT_A`, `UNE_DEAP_SEX_AGE_RT_A`
2. **Eurostat (유럽연합 통계청 — 유럽 OECD 회원국 교차검증)**
   - EU-LFS `lfsa_egais` (15~24세 직무별 취업자) & `lfsa_ugpis` (직전 직무별 실업자): https://ec.europa.eu/eurostat/databrowser/view/lfsa_egais/default/table
3. **Statistics Canada (캐나다 통계청 — `CAN`)**
   - Table 98-10-0591-01 (15~24세 NOC 2021 직무별 취업·실업): https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=9810059101
   - Table 14-10-0416-01 (연간 직무별 고용·실업률, 2025): https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1410041601
4. **UNdata / 중국 국가통계국(NBS) / 뉴질랜드 통계청(Stats NZ) (`CHN`, `NZL`)**
   - UNSD Demographic Statistics Database Table 322 (*Employed population by occupation, age and sex*): https://data.un.org/Data.aspx?d=POP&f=tableCode%3A322
   - 중국 국가통계국(NBS) 16~24세 비재학생 도시조사실업률 및 제7차 전국인구보차(인구총조사): https://www.stats.gov.cn/
5. **싱가포르·아랍에미리트·인도네시아·베트남·미국·한국 각국 통계청 (ILOSTAT 수록 원천 기관)**
   - **싱가포르(`SGP`)**: Ministry of Manpower (MOM), *Comprehensive Labour Force Survey / Labour Force in Singapore* (https://stats.mom.gov.sg/)
   - **아랍에미리트(`ARE`)**: Federal Competitiveness and Statistics Centre (FCSC), *UAE Labour Force Survey* (https://fcsc.gov.ae/)
   - **인도네시아(`IDN`)**: Badan Pusat Statistik (BPS), *SAKERNAS — National Labour Force Survey* (https://www.bps.go.id/)
   - **베트남(`VNM`)**: General Statistics Office (GSO), *Labour Force Survey* (https://www.gso.gov.vn/)
   - **미국(`USA`)**: U.S. Bureau of Labor Statistics (BLS), *Current Population Survey (CPS)* (https://www.bls.gov/cps/)
   - **대한민국(`KOR`)**: 통계청(KOSTAT / KOSIS), *경제활동인구조사* (https://kosis.kr/)
