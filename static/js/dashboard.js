/* ==========================================================================
   한국과 세계의 청년 고용 탐색 AI 대시보드 - 프론트엔드 컨트롤러 (Phase 3)
   엔진: Apache ECharts 5 + 로컬 GeoJSON (/static/geo/world.json)
   ========================================================================== */

(function () {
  "use strict";

  // 전역 활성 국가 상태 (Phase 4 AI 챗봇 컨텍스트 연동용 불변 규격)
  window.ACTIVE_COUNTRY_ISO = "KOR";

  const METRIC_META = {
    employment: {
      label: "청년 고용률 (%)",
      unit: "%",
      colors: ["#dbeafe", "#93c5fd", "#3b82f6", "#1d4ed8", "#1e3a8a"],
      format: (v) => `${Number(v).toFixed(1)}%`,
    },
    wage_nominal: {
      label: "명목 평균 연봉 (USD)",
      unit: "USD",
      colors: ["#e0f2fe", "#7dd3fc", "#0284c7", "#0369a1", "#0c4a6e"],
      format: (v) => `$${Math.round(Number(v)).toLocaleString()}`,
    },
    wage_ppp: {
      label: "물가보정(PPP) 실질 연봉 (USD)",
      unit: "USD PPP",
      colors: ["#ccfbf1", "#5eead4", "#0d9488", "#0f766e", "#134e4a"],
      format: (v) => `$${Math.round(Number(v)).toLocaleString()}`,
    },
  };

  const METRIC_TO_SORT_COL = {
    employment: "youth_employment_rate",
    wage_nominal: "avg_wage_nominal_usd",
    wage_ppp: "avg_wage_ppp_usd",
  };

  const SORT_COL_META = {
    youth_employment_rate: { label: "청년 고용률 (%)", defaultDir: "desc" },
    youth_unemployment_rate: { label: "청년 실업률 (%)", defaultDir: "asc" },
    avg_wage_nominal_usd: { label: "명목 평균 연봉 (USD)", defaultDir: "desc" },
    avg_wage_ppp_usd: { label: "PPP 실질 연봉 (USD PPP)", defaultDir: "desc" },
  };

  const DEFAULT_MAP_ZOOM = 1.18;
  const DEFAULT_MAP_CENTER = [16, 22];
  const LARGE_AREA_ISOS = new Set(["USA", "CAN", "AUS", "CHN"]);
  const MEDIUM_LARGE_ISOS = new Set([
    "MEX", "COL", "CHL", "TUR", "IDN", "FRA", "ESP", "SWE",
    "NOR", "FIN", "JPN", "NZL", "POL", "ITA", "GBR", "DEU",
  ]);
  const MICRO_STATE_ISOS = new Set(["SGP", "LUX"]);

  function getCountryTargetZoom(isoCode) {
    const iso = String(isoCode || "").toUpperCase();
    if (MICRO_STATE_ISOS.has(iso)) return 6.8;
    if (LARGE_AREA_ISOS.has(iso)) return 2.65;
    if (MEDIUM_LARGE_ISOS.has(iso)) return 3.7;
    if (iso === "KOR") return 5.0;
    return 4.6;
  }

  const state = {
    currentMetric: "employment",
    currentWageBasis: "nominal", // 'nominal' | 'ppp'
    overviewCountries: [],
    echartsNameToIso: {},
    activeDetail: null,
    selectedJobGroupId: null,
    worldMapReady: false,
    mapZoom: DEFAULT_MAP_ZOOM,
    mapCenter: [...DEFAULT_MAP_CENTER],
    rankSortCol: "youth_employment_rate",
    rankSortDir: "desc", // 'desc' | 'asc'
    rankScope: "all", // 'all' | 'oecd' | 'non_oecd'
    rankSearchKw: "",
    bottomView: "table", // 'table' | 'scatter'
    scatterWageBasis: "ppp", // 'ppp' | 'nominal'
  };

  let mapChart = null;
  let jobChart = null;
  let scatterChart = null;
  let resizeRafId = null;
  let countryRequestSeq = 0;

  function scheduleChartsResize() {
    if (resizeRafId !== null) {
      cancelAnimationFrame(resizeRafId);
    }
    resizeRafId = requestAnimationFrame(() => {
      resizeRafId = null;
      if (mapChart) mapChart.resize();
      if (jobChart) {
        jobChart.resize();
        if (state.activeDetail) {
          renderJobGroupsChart(state.activeDetail);
        }
      }
      if (scatterChart && state.bottomView === "scatter") {
        scatterChart.resize();
      }
    });
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatSignedPct(val, suffix = "%") {
    const num = Number(val);
    const sign = num > 0 ? "+" : "";
    return `${sign}${num.toFixed(1)}${suffix}`;
  }

  function setChatbotExpanded(expanded) {
    const dock = document.getElementById("aiChatbotDock");
    const rightCol = document.getElementById("rightDetailColumn");
    const toggleHeader = document.getElementById("chatbotToggleHeader");
    const toggleBtn = document.getElementById("chatbotToggleBtn");
    if (!dock) return;

    const isExpanded = Boolean(expanded);
    dock.classList.toggle("collapsed", !isExpanded);
    if (rightCol) {
      rightCol.classList.toggle("chat-expanded", isExpanded);
    }
    if (toggleHeader) {
      toggleHeader.setAttribute("aria-expanded", isExpanded ? "true" : "false");
    }
    if (toggleBtn) {
      toggleBtn.textContent = isExpanded ? "접기 ▼" : "열기 ▲";
    }
    scheduleChartsResize();
  }
  window.setChatbotExpanded = setChatbotExpanded;

  /* ---------------- 1. 초기화 및 로컬 GeoJSON 로드 ---------------- */
  async function initDashboard() {
    const mapDom = document.getElementById("worldMapChart");
    const jobDom = document.getElementById("jobGroupChart");
    mapChart = echarts.init(mapDom);
    jobChart = echarts.init(jobDom);

    bindUIEvents();

    try {
      const geoResp = await fetch("/static/geo/world.json");
      if (!geoResp.ok) {
        throw new Error(`GeoJSON 로드 실패 (${geoResp.status})`);
      }
      const worldGeoJson = await geoResp.json();
      echarts.registerMap("world", worldGeoJson);
      state.worldMapReady = true;

      await loadOverview(state.currentMetric);
      await selectCountry("KOR", { skipMapRefresh: false, zoomToCountry: false });
    } catch (err) {
      console.error("[Dashboard Init Error]", err);
      mapDom.innerHTML = `<div style="padding:24px;color:#b91c1c;font-weight:700;">세계 지도 데이터를 불러오지 못했습니다: ${escapeHtml(err.message)}</div>`;
    }

    window.addEventListener("resize", scheduleChartsResize);
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => scheduleChartsResize());
      ro.observe(mapDom);
      ro.observe(jobDom);
    }
  }

  /* ---------------- 2. /api/overview 로드 및 ECharts 지도 렌더링 ---------------- */
  async function loadOverview(metric) {
    const resp = await fetch(`/api/overview?metric=${encodeURIComponent(metric)}`);
    if (!resp.ok) {
      throw new Error(`Overview API 오류 (${resp.status})`);
    }
    const payload = await resp.json();
    state.currentMetric = payload.metric;
    state.overviewCountries = payload.countries || [];

    state.echartsNameToIso = {};
    state.overviewCountries.forEach((c) => {
      state.echartsNameToIso[c.echarts_name] = c.iso_code;
    });

    // 지도 지표 변경 시 하단 전체 순위표 정렬 기준 및 점 그래프 임금 축 자동 동기화
    state.rankSortCol = METRIC_TO_SORT_COL[state.currentMetric] || "youth_employment_rate";
    state.rankSortDir = "desc";
    if (state.currentMetric === "wage_nominal" || state.currentMetric === "wage_ppp") {
      state.scatterWageBasis = state.currentMetric === "wage_nominal" ? "nominal" : "ppp";
      document.querySelectorAll(".scatter-basis-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-scatter-basis") === state.scatterWageBasis);
      });
    }

    populateCountryDropdown(state.overviewCountries, document.getElementById("countryFilterInput").value);
    renderTopRankStrip(state.overviewCountries, state.currentMetric);
    renderFullRankingTable();
    if (state.bottomView === "scatter") {
      renderScatterPlot();
    }
    renderWorldMap();
  }

  function renderWorldMap() {
    if (!state.worldMapReady || !mapChart) return;

    const meta = METRIC_META[state.currentMetric] || METRIC_META.employment;
    const values = state.overviewCountries.map((c) => Number(c.value));
    const minVal = values.length ? Math.min(...values) : 0;
    const maxVal = values.length ? Math.max(...values) : 100;

    document.getElementById("activeMetricDesc").innerHTML =
      `현재 지도 지표: <strong>${escapeHtml(meta.label)}</strong> — 국가 폴리곤 또는 소형국 핀(●)을 클릭하면 우측 상세 패널이 갱신됩니다.`;

    // Series 1: 43개국 Choropleth Map 데이터
    const mapSeriesData = state.overviewCountries.map((c) => {
      const isSelected = c.iso_code === window.ACTIVE_COUNTRY_ISO;
      return {
        name: c.echarts_name,
        value: c.value,
        countryData: c,
        itemStyle: isSelected
          ? {
              borderColor: "#f59e0b",
              borderWidth: 2.3,
              shadowBlur: 8,
              shadowColor: "rgba(245, 158, 11, 0.55)",
            }
          : undefined,
      };
    });

    const isZoomedIn = state.mapZoom >= 2.05;
    const showMinorLabels = state.mapZoom >= 4.5;
    const pinnedEchartsNames = new Set(
      state.overviewCountries.filter((c) => c.is_small_marker).map((c) => c.echarts_name)
    );

    // Series 2: 소형국 및 핵심 관심국(is_small_marker=True) 좌표 핀
    const scatterData = state.overviewCountries
      .filter((c) => c.is_small_marker)
      .map((c) => ({
        name: c.country_kr,
        value: [c.lon, c.lat, c.value],
        countryData: c,
        itemStyle: {
          color: c.iso_code === window.ACTIVE_COUNTRY_ISO ? "#dc2626" : "#f59e0b",
          borderColor: "#ffffff",
          borderWidth: 1.5,
        },
      }));

    const tooltipFormatter = (params) => {
      const c = params.data && params.data.countryData;
      if (!c) {
        const koName =
          typeof window.getWorldCountryKoName === "function"
            ? window.getWorldCountryKoName(params.name)
            : params.name;
        return `<div style="font-family:Pretendard,sans-serif;font-size:12.5px;color:#334155;"><strong>${escapeHtml(koName)}</strong><br/><span style="font-size:11.5px;color:#64748b;">분석 대상 외 주변국</span></div>`;
      }
      const badgeBg = c.is_oecd ? "#dbeafe" : "#ccfbf1";
      const badgeFg = c.is_oecd ? "#1d4ed8" : "#0f766e";
      const badgeTxt = c.is_oecd ? "OECD 회원국" : "비OECD 주요 진출국";
      return `
        <div style="min-width:225px;font-family:Pretendard,sans-serif;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:5px;">
            <strong style="font-size:14px;color:#0f172a;">${escapeHtml(c.country_kr)} (${escapeHtml(c.iso_code)})</strong>
            <span style="font-size:11px;font-weight:700;padding:2px 7px;border-radius:999px;background:${badgeBg};color:${badgeFg};">${badgeTxt}</span>
          </div>
          <div style="font-size:11.5px;color:#64748b;margin-bottom:6px;border-bottom:1px solid #e2e8f0;padding-bottom:4px;">
            청년 기준 연령: <strong style="color:#334155;">${escapeHtml(c.youth_age_range)}</strong>
          </div>
          <div style="display:grid;grid-template-columns:1fr auto;row-gap:3px;font-size:12.5px;color:#334155;">
            <span>청년 고용률</span><strong>${Number(c.youth_employment_rate).toFixed(1)}%</strong>
            <span>청년 실업률</span><strong>${Number(c.youth_unemployment_rate).toFixed(1)}%</strong>
            <span>명목 평균 임금</span><strong>$${Math.round(c.avg_wage_nominal_usd).toLocaleString()}</strong>
            <span>물가보정(PPP) 임금</span><strong>$${Math.round(c.avg_wage_ppp_usd).toLocaleString()}</strong>
          </div>
        </div>
      `;
    };

    const option = {
      backgroundColor: "#f8fafc",
      tooltip: {
        trigger: "item",
        backgroundColor: "rgba(255, 255, 255, 0.98)",
        borderColor: "#cbd5e1",
        borderWidth: 1,
        padding: [10, 12],
        extraCssText: "box-shadow: 0 6px 18px rgba(15, 23, 42, 0.14); border-radius: 8px;",
        formatter: tooltipFormatter,
      },
      visualMap: {
        min: minVal,
        max: maxVal,
        left: 14,
        bottom: 14,
        orient: "horizontal",
        itemWidth: 14,
        itemHeight: 110,
        text: ["높음", "낮음"],
        calculable: true,
        seriesIndex: 0,
        inRange: {
          color: meta.colors,
        },
        textStyle: {
          color: "#334155",
          fontSize: 11.5,
          fontWeight: 600,
        },
        formatter: (val) => meta.format(val),
      },
      geo: {
        map: "world",
        roam: true,
        zoom: state.mapZoom,
        center: state.mapCenter,
        scaleLimit: { min: 1.0, max: 12.0 },
        label: {
          show: isZoomedIn,
          color: "#1e293b",
          fontSize: 11.5,
          fontWeight: 700,
          fontFamily: "Pretendard, sans-serif",
          textBorderColor: "rgba(255, 255, 255, 0.92)",
          textBorderWidth: 2.5,
          formatter: (params) => {
            const enName = params.name || "";
            if (!enName || pinnedEchartsNames.has(enName)) {
              return "";
            }
            if (
              !showMinorLabels &&
              window.WORLD_MINOR_TERRITORIES &&
              window.WORLD_MINOR_TERRITORIES.has(enName)
            ) {
              return "";
            }
            return typeof window.getWorldCountryKoName === "function"
              ? window.getWorldCountryKoName(enName)
              : enName;
          },
        },
        itemStyle: {
          areaColor: "#e2e8f0",
          borderColor: "#cbd5e1",
          borderWidth: 0.65,
        },
        emphasis: {
          label: {
            show: true,
            color: "#0f172a",
            fontSize: 12.5,
            fontWeight: 800,
            fontFamily: "Pretendard, sans-serif",
            textBorderColor: "rgba(255, 255, 255, 0.96)",
            textBorderWidth: 3,
            formatter: (params) => {
              const enName = params.name || "";
              if (!enName || (isZoomedIn && pinnedEchartsNames.has(enName))) {
                return "";
              }
              return typeof window.getWorldCountryKoName === "function"
                ? window.getWorldCountryKoName(enName)
                : enName;
            },
          },
          itemStyle: {
            areaColor: "#fde68a",
            borderColor: "#d97706",
            borderWidth: 1.4,
          },
        },
      },
      series: [
        {
          name: meta.label,
          type: "map",
          map: "world",
          geoIndex: 0,
          data: mapSeriesData,
        },
        {
          name: "소형국·주요 관심국 핀",
          type: "effectScatter",
          coordinateSystem: "geo",
          geoIndex: 0,
          zlevel: 2,
          symbolSize: (val, params) =>
            params.data && params.data.countryData.iso_code === window.ACTIVE_COUNTRY_ISO ? 13 : 9.5,
          showEffectOn: "render",
          rippleEffect: {
            brushType: "stroke",
            scale: 2.8,
            period: 4,
          },
          label: {
            show: true,
            position: "right",
            distance: 4,
            formatter: (p) => {
              const cd = p.data && p.data.countryData;
              if (!cd) return "";
              return isZoomedIn ? cd.country_kr : cd.iso_code;
            },
            fontSize: isZoomedIn ? 11.5 : 10.5,
            fontWeight: 800,
            color: "#0f172a",
            backgroundColor: "rgba(255,255,255,0.88)",
            padding: [1.5, 4.5],
            borderRadius: 3,
          },
          data: scatterData,
        },
      ],
    };

    mapChart.setOption(option, { notMerge: false });
  }

  function populateCountryDropdown(countries, filterKeyword = "") {
    const selectEl = document.getElementById("countryQuickSelect");
    const kw = (filterKeyword || "").trim().toLowerCase();

    const sorted = [...countries].sort((a, b) => {
      if (a.iso_code === "KOR") return -1;
      if (b.iso_code === "KOR") return 1;
      if (a.is_oecd !== b.is_oecd) return a.is_oecd ? 1 : -1; // 비OECD 주요 진출국 상단 노출 후 가나다순
      return a.country_kr.localeCompare(b.country_kr, "ko");
    });

    const filtered = sorted.filter((c) => {
      if (!kw) return true;
      return (
        c.country_kr.toLowerCase().includes(kw) ||
        c.iso_code.toLowerCase().includes(kw) ||
        c.echarts_name.toLowerCase().includes(kw)
      );
    });

    if (filtered.length === 0) {
      selectEl.innerHTML = `<option value="">일치하는 국가 없음</option>`;
      return;
    }

    selectEl.innerHTML = filtered
      .map((c) => {
        const tag = c.is_oecd ? "OECD" : "비OECD 진출국";
        const selectedAttr = c.iso_code === window.ACTIVE_COUNTRY_ISO ? "selected" : "";
        return `<option value="${escapeHtml(c.iso_code)}" ${selectedAttr}>${escapeHtml(c.country_kr)} (${escapeHtml(c.iso_code)}) · ${tag}</option>`;
      })
      .join("");
  }

  function renderTopRankStrip(countries, metric) {
    const meta = METRIC_META[metric] || METRIC_META.employment;
    document.getElementById("topRankLabel").textContent = `${meta.label} 상위 5개국`;

    const sortedAll = [...countries].sort((a, b) => Number(b.value) - Number(a.value));
    const top5 = sortedAll.slice(0, 5);
    const container = document.getElementById("topRankChips");
    container.innerHTML = top5
      .map((c, idx) => {
        const activeCls = c.iso_code === window.ACTIVE_COUNTRY_ISO ? "active" : "";
        return `
          <button type="button" class="rank-chip ${activeCls}" data-iso="${escapeHtml(c.iso_code)}">
            ${idx + 1}. ${escapeHtml(c.country_kr)} <strong>${meta.format(c.value)}</strong>
          </button>
        `;
      })
      .join("");

    const jumpBtn = document.getElementById("jumpToFullRankBtn");
    if (jumpBtn) {
      const korIdx = sortedAll.findIndex((c) => c.iso_code === "KOR");
      jumpBtn.textContent =
        korIdx >= 0
          ? `전체 43개국 순위 보기 (한국 ${korIdx + 1}위) ↓`
          : "전체 43개국 순위 보기 ↓";
    }
  }

  function buildVsKoreaCellHtml(country, korBaseline, sortCol) {
    if (!korBaseline || country.iso_code === "KOR") {
      return '<span class="kpi-delta neutral">한국 기준값</span>';
    }
    if (sortCol === "youth_employment_rate") {
      const diff = Number(country.youth_employment_rate) - Number(korBaseline.youth_employment_rate);
      const cls = diff > 0 ? "positive" : diff < 0 ? "negative" : "neutral";
      return `<span class="kpi-delta ${cls}">${formatSignedPct(diff, "%p")}</span>`;
    }
    if (sortCol === "youth_unemployment_rate") {
      const diff = Number(country.youth_unemployment_rate) - Number(korBaseline.youth_unemployment_rate);
      const cls = diff < 0 ? "positive" : diff > 0 ? "negative" : "neutral";
      return `<span class="kpi-delta ${cls}">${formatSignedPct(diff, "%p")}</span>`;
    }
    if (sortCol === "avg_wage_nominal_usd") {
      const korNom = Number(korBaseline.avg_wage_nominal_usd) || 1;
      const mult = Number(country.avg_wage_nominal_usd) / korNom;
      const gap = (mult - 1) * 100;
      const cls = gap > 0 ? "positive" : gap < 0 ? "negative" : "neutral";
      return `<span class="kpi-delta ${cls}">${mult.toFixed(2)}배 (${formatSignedPct(gap, "%")})</span>`;
    }
    const korPpp = Number(korBaseline.avg_wage_ppp_usd) || 1;
    const mult = Number(country.avg_wage_ppp_usd) / korPpp;
    const gap = (mult - 1) * 100;
    const cls = gap > 0 ? "positive" : gap < 0 ? "negative" : "neutral";
    return `<span class="kpi-delta ${cls}">${mult.toFixed(2)}배 (${formatSignedPct(gap, "%")})</span>`;
  }

  function renderFullRankingTable() {
    const tbody = document.getElementById("fullRankingTableBody");
    if (!tbody) return;

    const allCountries = state.overviewCountries || [];
    if (allCountries.length === 0) {
      tbody.innerHTML = '<tr><td colspan="9" class="ranking-empty-cell">데이터가 없습니다.</td></tr>';
      return;
    }

    const sortCol = state.rankSortCol || "youth_employment_rate";
    const isAsc = state.rankSortDir === "asc";
    const sortMeta = SORT_COL_META[sortCol] || SORT_COL_META.youth_employment_rate;
    const korObj = allCountries.find((c) => c.iso_code === "KOR") || null;

    const comparator = (a, b) => {
      const diff = Number(a[sortCol]) - Number(b[sortCol]);
      if (diff !== 0) {
        return isAsc ? diff : -diff;
      }
      return a.country_kr.localeCompare(b.country_kr, "ko");
    };

    // 전체 43개국 및 OECD 38개국 내 대한민국 현재 순위 계산
    const allSorted = [...allCountries].sort(comparator);
    const oecdSorted = allCountries.filter((c) => c.is_oecd).sort(comparator);
    const korAllRank = allSorted.findIndex((c) => c.iso_code === "KOR") + 1;
    const korOecdRank = oecdSorted.findIndex((c) => c.iso_code === "KOR") + 1;

    const korBadgeEl = document.getElementById("korRankSummaryBadge");
    if (korBadgeEl && korAllRank > 0) {
      korBadgeEl.textContent =
        `현재 정렬(${sortMeta.label}) 기준 대한민국: 전체 ${korAllRank}위/${allCountries.length}개국 · OECD ${korOecdRank}위/${oecdSorted.length}개국`;
    }

    const captionEl = document.getElementById("rankingSortCaption");
    if (captionEl && state.bottomView === "table") {
      const dirTxt = isAsc ? "낮은 순(오름차순 ▲)" : "높은 순(내림차순 ▼)";
      captionEl.innerHTML =
        `현재 정렬 기준: <strong>${escapeHtml(sortMeta.label)} · ${dirTxt}</strong> — 열 제목 클릭 시 정렬 전환, 국가 행 클릭 시 상단 상세 패널·지도와 연동됩니다.`;
    }

    // 테이블 헤더 활성 정렬 표시 및 화살표 동기화
    document.querySelectorAll("#fullRankingTable thead th.sortable").forEach((th) => {
      const col = th.getAttribute("data-sort-col");
      const active = col === sortCol;
      th.classList.toggle("active-sort", active);
      const arrowEl = th.querySelector(".sort-arrow");
      if (arrowEl) {
        arrowEl.textContent = active ? (isAsc ? "▲" : "▼") : "↕";
      }
    });

    // 1) 그룹 범위(전체 / OECD / 비OECD) 필터 후 순위 부여
    const scopedList = allCountries
      .filter((c) => {
        if (state.rankScope === "oecd") return Boolean(c.is_oecd);
        if (state.rankScope === "non_oecd") return !c.is_oecd;
        return true;
      })
      .sort(comparator)
      .map((c, idx) => ({ country: c, rank: idx + 1 }));

    // 2) 검색어 필터링 (원래 순위 번호는 그대로 보존)
    const kw = (state.rankSearchKw || "").trim().toLowerCase();
    const visibleRows = kw
      ? scopedList.filter(({ country: c }) =>
          c.country_kr.toLowerCase().includes(kw) ||
          c.iso_code.toLowerCase().includes(kw) ||
          c.echarts_name.toLowerCase().includes(kw) ||
          c.region.toLowerCase().includes(kw)
        )
      : scopedList;

    if (visibleRows.length === 0) {
      tbody.innerHTML = '<tr><td colspan="9" class="ranking-empty-cell">검색 조건에 일치하는 국가가 없습니다.</td></tr>';
      return;
    }

    tbody.innerHTML = visibleRows
      .map(({ country: c, rank }) => {
        const isKor = c.iso_code === "KOR";
        const isSelected = c.iso_code === window.ACTIVE_COUNTRY_ISO;
        const rowClasses = [
          isKor ? "is-kor-row" : "",
          isSelected ? "is-active-row" : "",
        ]
          .filter(Boolean)
          .join(" ");

        const rankCls = rank === 1 ? "top-1" : rank === 2 ? "top-2" : rank === 3 ? "top-3" : "";
        const groupCls = c.is_oecd ? "oecd" : "non-oecd";
        const groupTxt = c.is_oecd ? "OECD" : "비OECD 진출국";
        const ageIsDiff = c.youth_age_range !== "만 15~29세";

        const empCls = sortCol === "youth_employment_rate" ? "sorted-cell" : "";
        const unempCls = sortCol === "youth_unemployment_rate" ? "sorted-cell" : "";
        const nomCls = sortCol === "avg_wage_nominal_usd" ? "sorted-cell" : "";
        const pppCls = sortCol === "avg_wage_ppp_usd" ? "sorted-cell" : "";

        return `
          <tr class="${rowClasses}" data-iso="${escapeHtml(c.iso_code)}" title="${escapeHtml(c.country_kr)} 상세 보기">
            <td class="col-rank">
              <span class="rank-num-pill ${rankCls}">${rank}위</span>
            </td>
            <td>
              <div class="rank-country-cell">
                <span class="rank-country-kr">${escapeHtml(c.country_kr)}</span>
                <span class="rank-iso-code">(${escapeHtml(c.iso_code)})</span>
                ${isKor ? '<span class="row-tag-pill kor">기준국</span>' : ""}
                ${isSelected ? '<span class="row-tag-pill selected">선택됨</span>' : ""}
              </div>
            </td>
            <td>
              <div class="rank-group-cell">
                <span class="mini-group-badge ${groupCls}">${groupTxt}</span>
                <span class="rank-region-txt">${escapeHtml(c.region)}</span>
              </div>
            </td>
            <td>
              <span class="age-criteria-pill ${ageIsDiff ? "diff" : ""}">${escapeHtml(c.youth_age_range)}</span>
            </td>
            <td class="col-num ${empCls}">${Number(c.youth_employment_rate).toFixed(1)}%</td>
            <td class="col-num ${unempCls}">${Number(c.youth_unemployment_rate).toFixed(1)}%</td>
            <td class="col-num ${nomCls}">$${Math.round(c.avg_wage_nominal_usd).toLocaleString()}</td>
            <td class="col-num ${pppCls}">$${Math.round(c.avg_wage_ppp_usd).toLocaleString()}</td>
            <td class="col-vs-kr">${buildVsKoreaCellHtml(c, korObj, sortCol)}</td>
          </tr>
        `;
      })
      .join("");
  }

  function ensureScatterChart() {
    if (scatterChart) return scatterChart;
    const dom = document.getElementById("wageEmploymentScatterChart");
    if (!dom) return null;
    scatterChart = echarts.init(dom);
    scatterChart.on("click", (params) => {
      const c = params.data && params.data.countryData;
      if (c && c.iso_code) {
        selectCountry(c.iso_code);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });
    return scatterChart;
  }

  function switchBottomView(viewMode) {
    if (viewMode !== "table" && viewMode !== "scatter") return;
    state.bottomView = viewMode;

    document.querySelectorAll(".bottom-view-tab").forEach((btn) => {
      const active = btn.getAttribute("data-view") === viewMode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const tablePane = document.getElementById("bottomTablePane");
    const scatterPane = document.getElementById("bottomScatterPane");
    const extraControls = document.getElementById("scatterExtraControls");

    const isScatter = viewMode === "scatter";
    if (tablePane) tablePane.hidden = isScatter;
    if (scatterPane) scatterPane.hidden = !isScatter;
    if (extraControls) extraControls.hidden = !isScatter;

    if (isScatter) {
      const chart = ensureScatterChart();
      renderScatterPlot();
      requestAnimationFrame(() => {
        if (chart) chart.resize();
      });
    } else {
      renderFullRankingTable();
    }
  }

  function renderScatterPlot(resetZoom = false) {
    const chart = ensureScatterChart();
    if (!chart) return;

    const allCountries = state.overviewCountries || [];
    if (allCountries.length === 0) return;

    const useNominal = state.scatterWageBasis === "nominal";
    const wageCol = useNominal ? "avg_wage_nominal_usd" : "avg_wage_ppp_usd";
    const xAxisName = useNominal ? "명목 평균 연봉 (USD)" : "물가보정(PPP) 실질 연봉 (USD PPP)";

    const korObj = allCountries.find((c) => c.iso_code === "KOR") || null;
    const oecdCountries = allCountries.filter((c) => c.is_oecd);
    const oecdAvgWage = oecdCountries.length
      ? Math.round(oecdCountries.reduce((acc, c) => acc + Number(c[wageCol]), 0) / oecdCountries.length)
      : 50000;
    const oecdAvgEmp = oecdCountries.length
      ? Number(
          (
            oecdCountries.reduce((acc, c) => acc + Number(c.youth_employment_rate), 0) /
            oecdCountries.length
          ).toFixed(1)
        )
      : 45.0;

    const captionEl = document.getElementById("rankingSortCaption");
    if (captionEl && state.bottomView === "scatter") {
      captionEl.innerHTML =
        `현재 분포 기준: <strong>세로축 청년 고용률(%) × 가로축 ${escapeHtml(xAxisName)}</strong> — OECD 평균($${oecdAvgWage.toLocaleString()}, ${oecdAvgEmp}%) 기준 4분면 비교`;
    }

    const kw = (state.rankSearchKw || "").trim().toLowerCase();
    const matchesKeyword = (c) => {
      if (!kw) return true;
      return (
        c.country_kr.toLowerCase().includes(kw) ||
        c.iso_code.toLowerCase().includes(kw) ||
        c.echarts_name.toLowerCase().includes(kw) ||
        c.region.toLowerCase().includes(kw)
      );
    };

    const scoped = allCountries.filter((c) => {
      if (c.iso_code === "KOR") return true; // 한국 기준점은 모든 필터 범위에서 항상 유지
      if (state.rankScope === "oecd") return Boolean(c.is_oecd);
      if (state.rankScope === "non_oecd") return !c.is_oecd;
      return true;
    });

    // 일반 점 생성 (한국을 제외한 OECD / 비OECD 국가는 모두 균일한 크기의 일반 점으로 표현)
    const makeRegularPoint = (c, baseColor, labelColor) => {
      const matched = matchesKeyword(c);
      return {
        name: c.country_kr,
        value: [Number(c[wageCol]), Number(c.youth_employment_rate)],
        countryData: c,
        itemStyle: {
          color: baseColor,
          borderColor: "#ffffff",
          borderWidth: 1.5,
          opacity: matched ? 0.9 : 0.16,
        },
        label: {
          show: matched,
          color: labelColor,
        },
      };
    };

    const oecdPoints = scoped
      .filter((c) => c.is_oecd && c.iso_code !== "KOR")
      .map((c) => makeRegularPoint(c, "#2563eb", "#334155"));

    const nonOecdPoints = scoped
      .filter((c) => !c.is_oecd && c.iso_code !== "KOR")
      .map((c) => makeRegularPoint(c, "#0d9488", "#0f766e"));

    const korPoints = korObj
      ? [
          {
            name: korObj.country_kr,
            value: [Number(korObj[wageCol]), Number(korObj.youth_employment_rate)],
            countryData: korObj,
          },
        ]
      : [];

    const scatterTooltipFormatter = (params) => {
      const c = params.data && params.data.countryData;
      if (!c) return "";
      const badgeBg = c.is_oecd ? "#dbeafe" : "#ccfbf1";
      const badgeFg = c.is_oecd ? "#1d4ed8" : "#0f766e";
      const badgeTxt = c.is_oecd ? "OECD 회원국" : "비OECD 주요 진출국";

      let vsKorHtml = "";
      if (korObj && c.iso_code !== "KOR") {
        const empDiff = Number(c.youth_employment_rate) - Number(korObj.youth_employment_rate);
        const wageMult = Number(c[wageCol]) / (Number(korObj[wageCol]) || 1);
        vsKorHtml = `
          <div style="margin-top:6px;padding-top:5px;border-top:1px dashed #cbd5e1;font-size:11.5px;color:#475569;">
            한국 대비: 고용률 <strong>${formatSignedPct(empDiff, "%p")}</strong> · 임금 <strong>${wageMult.toFixed(2)}배</strong>
          </div>
        `;
      }

      return `
        <div style="min-width:235px;font-family:Pretendard,sans-serif;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:5px;">
            <strong style="font-size:14px;color:#0f172a;">${escapeHtml(c.country_kr)} (${escapeHtml(c.iso_code)})</strong>
            <span style="font-size:11px;font-weight:700;padding:2px 7px;border-radius:999px;background:${badgeBg};color:${badgeFg};">${badgeTxt}</span>
          </div>
          <div style="font-size:11.5px;color:#64748b;margin-bottom:6px;border-bottom:1px solid #e2e8f0;padding-bottom:4px;">
            청년 기준 연령: <strong style="color:#334155;">${escapeHtml(c.youth_age_range)}</strong>
          </div>
          <div style="display:grid;grid-template-columns:1fr auto;row-gap:3px;font-size:12.5px;color:#334155;">
            <span>청년 고용률 (세로축)</span><strong>${Number(c.youth_employment_rate).toFixed(1)}%</strong>
            <span>청년 실업률</span><strong>${Number(c.youth_unemployment_rate).toFixed(1)}%</strong>
            <span>명목 평균 연봉</span><strong>$${Math.round(c.avg_wage_nominal_usd).toLocaleString()}</strong>
            <span>PPP 실질 연봉</span><strong>$${Math.round(c.avg_wage_ppp_usd).toLocaleString()}</strong>
          </div>
          ${vsKorHtml}
        </div>
      `;
    };

    const option = {
      backgroundColor: "#ffffff",
      grid: {
        top: 38,
        left: 64,
        right: 48,
        bottom: 54,
      },
      tooltip: {
        trigger: "item",
        backgroundColor: "rgba(255, 255, 255, 0.98)",
        borderColor: "#cbd5e1",
        borderWidth: 1,
        padding: [10, 12],
        extraCssText: "box-shadow: 0 6px 18px rgba(15, 23, 42, 0.14); border-radius: 8px;",
        formatter: scatterTooltipFormatter,
      },
      dataZoom: [
        { type: "inside", xAxisIndex: 0, filterMode: "none" },
        { type: "inside", yAxisIndex: 0, filterMode: "none" },
      ],
      xAxis: {
        type: "value",
        name: xAxisName,
        nameLocation: "middle",
        nameGap: 34,
        nameTextStyle: {
          fontSize: 12.5,
          fontWeight: 800,
          color: "#1e293b",
        },
        scale: true,
        splitLine: { lineStyle: { color: "#e2e8f0", type: "dashed" } },
        axisLine: { lineStyle: { color: "#94a3b8" } },
        axisLabel: {
          fontSize: 11.5,
          color: "#475569",
          formatter: (val) => `$${Math.round(val).toLocaleString()}`,
        },
      },
      yAxis: {
        type: "value",
        name: "청년 고용률 (%)",
        nameLocation: "middle",
        nameGap: 44,
        nameTextStyle: {
          fontSize: 12.5,
          fontWeight: 800,
          color: "#1e293b",
        },
        scale: true,
        splitLine: { lineStyle: { color: "#e2e8f0", type: "dashed" } },
        axisLine: { lineStyle: { color: "#94a3b8" } },
        axisLabel: {
          fontSize: 11.5,
          color: "#475569",
          formatter: (val) => `${val}%`,
        },
      },
      series: [
        {
          name: "OECD 회원국",
          type: "scatter",
          symbolSize: 11,
          cursor: "pointer",
          data: oecdPoints,
          label: {
            show: true,
            position: "top",
            distance: 4,
            fontSize: 11,
            fontWeight: 600,
            formatter: (p) => (p.data && p.data.countryData ? p.data.countryData.country_kr : ""),
          },
          labelLayout: { hideOverlap: true },
          markLine: {
            silent: true,
            symbol: ["none", "none"],
            lineStyle: {
              color: "#64748b",
              type: "dashed",
              width: 1.4,
            },
            label: {
              fontSize: 11,
              fontWeight: 700,
              color: "#475569",
              backgroundColor: "rgba(248, 250, 252, 0.9)",
              padding: [2, 6],
              borderRadius: 3,
            },
            data: [
              {
                xAxis: oecdAvgWage,
                label: {
                  position: "end",
                  formatter: `OECD 평균 $${oecdAvgWage.toLocaleString()}`,
                },
              },
              {
                yAxis: oecdAvgEmp,
                label: {
                  position: "insideEndTop",
                  formatter: `OECD 평균 고용률 ${oecdAvgEmp}%`,
                },
              },
            ],
          },
        },
        {
          name: "비OECD 주요 진출국",
          type: "scatter",
          symbolSize: 11,
          cursor: "pointer",
          data: nonOecdPoints,
          label: {
            show: true,
            position: "top",
            distance: 4,
            fontSize: 11,
            fontWeight: 600,
            formatter: (p) => (p.data && p.data.countryData ? p.data.countryData.country_kr : ""),
          },
          labelLayout: { hideOverlap: true },
        },
        {
          // 오직 대한민국(KOR)만 단독으로 눈에 띄는 강조 마커 + 물결 이펙트 적용
          name: "대한민국 (KOR)",
          type: "effectScatter",
          zlevel: 4,
          symbolSize: 19,
          cursor: "pointer",
          showEffectOn: "render",
          rippleEffect: {
            brushType: "stroke",
            scale: 3.1,
            period: 3.4,
          },
          itemStyle: {
            color: "#dc2626",
            borderColor: "#ffffff",
            borderWidth: 2.5,
            shadowBlur: 10,
            shadowColor: "rgba(220, 38, 38, 0.45)",
          },
          label: {
            show: true,
            position: "right",
            distance: 7,
            formatter: "★ 대한민국 (KOR)",
            fontSize: 12,
            fontWeight: 800,
            color: "#991b1b",
            backgroundColor: "#fef2f2",
            borderColor: "#fca5a5",
            borderWidth: 1,
            padding: [3, 7],
            borderRadius: 4,
          },
          data: korPoints,
        },
      ],
    };

    chart.setOption(option, { notMerge: resetZoom });
  }

  /* ---------------- 3. 국가 선택 및 우측 상세 패널 갱신 ---------------- */
  function updateYouthAgeHeaderText(ageRange, dataYear, sourceText) {
    const safeAge = String(ageRange ?? "").trim() || "만 15~29세";
    const safeYear = Number.isFinite(Number(dataYear)) && Number(dataYear) > 1900 ? Number(dataYear) : 2024;
    const safeSource = String(sourceText ?? "").trim() || "OECD / ILOSTAT";
    document.getElementById("detailYouthAgeMeta").textContent =
      `청년 집계 기준: ${safeAge}  |  기준연도: ${safeYear}년  |  출처: ${safeSource}`;
  }

  async function selectCountry(isoCode, opts = {}) {
    if (!isoCode) return;
    const cleanIso = String(isoCode).trim().toUpperCase();
    const mySeq = ++countryRequestSeq;

    // Overview 캐시 기반 즉시(0ms) 상단 헤더·청년 집계 기준 선반영 (전환 지연·깜빡임 방지)
    const cachedOverview = state.overviewCountries.find((c) => c.iso_code === cleanIso);
    if (cachedOverview) {
      document.getElementById("detailCountryName").textContent = cachedOverview.country_kr;
      document.getElementById("detailIsoCode").textContent = cachedOverview.iso_code;
      updateYouthAgeHeaderText(cachedOverview.youth_age_range, cachedOverview.data_year, cachedOverview.source);
    }

    const resp = await fetch(`/api/country/${encodeURIComponent(cleanIso)}`);
    if (mySeq !== countryRequestSeq) {
      return; // 빠른 연속 클릭 시 이전 응답 폐기
    }
    if (!resp.ok) {
      console.warn(`국가 상세 로드 실패: ${cleanIso} (${resp.status})`);
      return;
    }
    const detail = await resp.json();
    if (mySeq !== countryRequestSeq) {
      return;
    }
    state.activeDetail = detail;
    window.ACTIVE_COUNTRY_ISO = detail.iso_code;
    window.ACTIVE_COUNTRY_KR = detail.country_kr;

    // 드롭다운 및 챗봇 컨텍스트 배지 실시간 동기화
    const selectEl = document.getElementById("countryQuickSelect");
    if (selectEl && [...selectEl.options].some((o) => o.value === detail.iso_code)) {
      selectEl.value = detail.iso_code;
    }
    const ctxBadge = document.getElementById("chatbotContextBadge");
    if (ctxBadge) {
      ctxBadge.textContent = `현재 연동 국가: ${detail.country_kr}(${detail.iso_code})`;
    }
    window.dispatchEvent(
      new CustomEvent("dashboard:countryChanged", {
        detail: { iso_code: detail.iso_code, country_kr: detail.country_kr },
      })
    );

    renderCountryDetail(detail);
    renderTopRankStrip(state.overviewCountries, state.currentMetric);
    renderFullRankingTable();

    if (opts.zoomToCountry !== false) {
      const lonVal = Number(detail.lon);
      const latVal = Number(detail.lat);
      if (Number.isFinite(lonVal) && Number.isFinite(latVal)) {
        state.mapCenter = [lonVal, latVal];
        state.mapZoom = getCountryTargetZoom(detail.iso_code);
      }
    }

    if (!opts.skipMapRefresh) {
      renderWorldMap();
    }
  }

  function setDeltaBadge(el, text, polarity) {
    el.textContent = text;
    el.className = `kpi-delta ${polarity}`;
  }

  function renderCountryDetail(d) {
    document.getElementById("detailCountryName").textContent = d.country_kr;
    document.getElementById("detailIsoCode").textContent = d.iso_code;

    const badgeEl = document.getElementById("detailOecdBadge");
    badgeEl.textContent = d.oecd_label;
    badgeEl.className = `membership-badge ${d.is_oecd ? "oecd" : "non-oecd"}`;

    document.getElementById("detailRegionTag").textContent = d.region;

    // 불변 규칙: 국가 상세 패널 상단 12px 보조 텍스트로 청년 집계 기준 표시 (빈칸·undefined 원천 차단)
    updateYouthAgeHeaderText(d.youth_age_range, d.data_year, d.source);

    // KPI 카드 4개 갱신
    document.getElementById("kpiEmploymentVal").textContent = `${Number(d.youth_employment_rate).toFixed(1)}%`;
    document.getElementById("kpiUnemploymentVal").textContent = `${Number(d.youth_unemployment_rate).toFixed(1)}%`;
    document.getElementById("kpiNominalWageVal").textContent = `$${Math.round(d.avg_wage_nominal_usd).toLocaleString()}`;
    document.getElementById("kpiPppWageVal").textContent = `$${Math.round(d.avg_wage_ppp_usd).toLocaleString()}`;

    const vk = d.vs_korea;
    const isKor = d.iso_code === "KOR";

    if (isKor) {
      setDeltaBadge(
        document.getElementById("kpiEmploymentGap"),
        `한국 기준 (OECD 대비 ${formatSignedPct(d.vs_oecd.employment_diff_pp, "%p")})`,
        "neutral"
      );
      setDeltaBadge(
        document.getElementById("kpiUnemploymentGap"),
        `한국 기준 (OECD 대비 ${formatSignedPct(d.vs_oecd.unemployment_diff_pp, "%p")})`,
        "neutral"
      );
      setDeltaBadge(
        document.getElementById("kpiNominalWageGap"),
        `한국 기준 (OECD 대비 ${formatSignedPct(d.vs_oecd.nominal_wage_gap_pct, "%")})`,
        "neutral"
      );
      setDeltaBadge(
        document.getElementById("kpiPppWageGap"),
        `한국 기준 (OECD 대비 ${formatSignedPct(d.vs_oecd.ppp_wage_gap_pct, "%")})`,
        "neutral"
      );
    } else {
      const empDiff = Number(vk.employment_diff_pp);
      setDeltaBadge(
        document.getElementById("kpiEmploymentGap"),
        `한국 대비 ${formatSignedPct(empDiff, "%p")}`,
        empDiff > 0 ? "positive" : empDiff < 0 ? "negative" : "neutral"
      );

      // 실업률은 한국보다 낮으면 긍정(positive), 높으면 주의(negative)
      const unempDiff = Number(vk.unemployment_diff_pp);
      setDeltaBadge(
        document.getElementById("kpiUnemploymentGap"),
        `한국 대비 ${formatSignedPct(unempDiff, "%p")}`,
        unempDiff < 0 ? "positive" : unempDiff > 0 ? "negative" : "neutral"
      );

      const nomGap = Number(vk.nominal_wage_gap_pct);
      setDeltaBadge(
        document.getElementById("kpiNominalWageGap"),
        `한국 대비 ${formatSignedPct(nomGap, "%")} (${Number(vk.nominal_wage_multiple).toFixed(2)}배)`,
        nomGap > 0 ? "positive" : nomGap < 0 ? "negative" : "neutral"
      );

      const pppGap = Number(vk.ppp_wage_gap_pct);
      setDeltaBadge(
        document.getElementById("kpiPppWageGap"),
        `한국 대비 ${formatSignedPct(pppGap, "%")} (${Number(vk.ppp_wage_multiple).toFixed(2)}배)`,
        pppGap > 0 ? "positive" : pppGap < 0 ? "negative" : "neutral"
      );
    }

    renderJobGroupsChart(d);
    renderDetailJobsArea(d, state.selectedJobGroupId);
  }

  /* ---------------- 4. 2-Depth 직무군 가로 막대 차트 및 세부 직무 카드 ---------------- */
  function renderJobGroupsChart(detail) {
    if (!jobChart || !detail || !Array.isArray(detail.job_groups)) return;

    const usePpp = state.currentWageBasis === "ppp";
    const wageField = usePpp ? "avg_wage_ppp_usd" : "avg_wage_usd";

    // 가로 막대 차트 상단에 고연봉 직무군이 오도록 오름차순 정렬
    const sortedGroups = [...detail.job_groups].sort((a, b) => Number(a[wageField]) - Number(b[wageField]));

    const yLabels = sortedGroups.map((g) => g.job_group_kr);
    const barData = sortedGroups.map((g) => {
      const isSelected = g.job_group_id === state.selectedJobGroupId;
      return {
        value: Number(g[wageField]),
        groupObj: g,
        itemStyle: {
          color: isSelected ? "#d97706" : usePpp ? "#0d9488" : "#1d4ed8",
          borderRadius: [0, 5, 5, 0],
        },
      };
    });

    const chartWidth = jobChart.getWidth() || 460;
    const rightMargin = chartWidth < 400 ? 96 : 118;
    const leftMargin = chartWidth < 400 ? 94 : 108;

    const option = {
      grid: {
        top: 8,
        left: leftMargin,
        right: rightMargin,
        bottom: 18,
      },
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        backgroundColor: "rgba(255, 255, 255, 0.98)",
        borderColor: "#cbd5e1",
        borderWidth: 1,
        formatter: (params) => {
          const item = params[0] && params[0].data && params[0].data.groupObj;
          if (!item) return "";
          const clickHint = detail.has_detail_jobs
            ? "클릭하여 하위 세부 직무 보기 ▼"
            : "클릭하여 청년 연봉(실측·추정) 및 AI 초봉 검색 보기 ▼";
          return `
            <div style="font-family:Pretendard,sans-serif;font-size:12.5px;color:#0f172a;">
              <strong>${escapeHtml(item.job_group_kr)}</strong> <span style="color:#64748b;">(${escapeHtml(item.isco_code)})</span><br/>
              명목 평균 연봉: <strong>$${Math.round(item.avg_wage_usd).toLocaleString()}</strong><br/>
              PPP 평균 연봉: <strong>$${Math.round(item.avg_wage_ppp_usd).toLocaleString()}</strong><br/>
              청년 취업 비중: <strong>${Number(item.youth_share_pct).toFixed(1)}%</strong> · 전망: <strong>${escapeHtml(item.growth_outlook)}</strong><br/>
              <span style="font-size:11px;color:#1d4ed8;">${clickHint}</span>
            </div>
          `;
        },
      },
      xAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "#e2e8f0", type: "dashed" } },
        axisLabel: {
          fontSize: 10.5,
          color: "#64748b",
          formatter: (v) => `$${Math.round(v / 1000)}k`,
        },
      },
      yAxis: {
        type: "category",
        data: yLabels,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
        axisLabel: {
          fontSize: 12,
          fontWeight: 700,
          color: "#1e293b",
        },
      },
      series: [
        {
          type: "bar",
          barWidth: 16,
          cursor: "pointer",
          data: barData,
          label: {
            show: true,
            position: "right",
            fontSize: 11,
            fontWeight: 700,
            color: "#334155",
            formatter: (p) => {
              const g = p.data.groupObj;
              return `$${Math.round(p.value).toLocaleString()} (${Number(g.youth_share_pct).toFixed(1)}%)`;
            },
          },
        },
      ],
    };

    jobChart.setOption(option, { notMerge: true });
  }

  function renderDetailJobsArea(detail, jobGroupId) {
    const container = document.getElementById("detailJobsContainer");
    if (!detail) return;

    if (!jobGroupId) {
      const guideText = detail.has_detail_jobs
        ? `위 차트에서 관심 직무군 막대를 클릭하면 <strong>${escapeHtml(detail.country_kr)}</strong>의 세부 직무(2-Depth) 평균 연봉·신입 초봉·채용 요건이 펼쳐집니다.`
        : `위 차트에서 관심 직무군 막대를 클릭하면 <strong>${escapeHtml(detail.country_kr)}</strong>의 <strong>공식 청년·주니어 실측 연봉 · 직무군 추정치</strong>와 <strong>원클릭 AI 초봉 검색</strong>이 펼쳐집니다.`;
      container.innerHTML = `<div class="detail-jobs-placeholder">${guideText}</div>`;
      return;
    }

    const groupObj = (detail.job_groups || []).find((g) => g.job_group_id === jobGroupId);
    if (!groupObj) return;

    // 공식 세부 직무 미수록 26개국: 공식 청년·주니어 직무군 연봉 기준선 요약 카드 + 원클릭 AI 초봉 검색 버튼 제공
    if (!detail.has_detail_jobs || !groupObj.detail_jobs || groupObj.detail_jobs.length === 0) {
      const bm = groupObj.youth_benchmark;
      const aiPrompt = `${detail.country_kr}(${detail.iso_code}) ${groupObj.job_group_kr} 분야의 주요 세부 직무별 현지 신입 초봉(Entry-level 연봉) 수준과 채용·비자 여건을 검색해서 참고 링크와 함께 알려줘`;

      const benchmarkCardHtml = bm
        ? `
          <article class="detail-job-card youth-benchmark-card">
            <div class="detail-job-top">
              <div>
                <h4 class="detail-job-kr">${escapeHtml(groupObj.job_group_kr)} 청년·주니어 연봉 (실측 + 직무군 추정)</h4>
                <p class="detail-job-en">${escapeHtml(bm.source_org)} · ${escapeHtml(groupObj.isco_code)}</p>
              </div>
              <span class="demand-pill high">${escapeHtml(bm.age_band_label)}</span>
            </div>
            <div class="benchmark-dual-grid">
              <div class="benchmark-subbox measured">
                <div class="benchmark-subbox-head">
                  <span class="bm-badge measured">공식 실측치</span>
                  <span class="bm-scope-text">${escapeHtml(bm.measure_scope)}</span>
                </div>
                <div class="bm-price-line">
                  <span>PPP 실측 <strong>$${Math.round(bm.measured_wage_ppp_usd).toLocaleString()}</strong></span>
                  <span class="bm-sub-nom">명목 환산 $${Math.round(bm.measured_wage_usd).toLocaleString()}</span>
                </div>
              </div>
              <div class="benchmark-subbox estimated">
                <div class="benchmark-subbox-head">
                  <span class="bm-badge estimated">직무군 환산 (추정)</span>
                  <span class="bm-scope-text">전 연령 직무군 × 청년 비율 ${Number(bm.youth_to_all_age_ratio_pct).toFixed(1)}%</span>
                </div>
                <div class="bm-price-line">
                  <span>PPP 추정 <strong>$${Math.round(bm.estimated_wage_ppp_usd).toLocaleString()}</strong></span>
                  <span class="bm-sub-nom">명목 추정 $${Math.round(bm.estimated_wage_usd).toLocaleString()}</span>
                </div>
              </div>
            </div>
            <p class="detail-job-note">
              ${escapeHtml(bm.official_ref_text)}. 같은 대분류 직무군은 좌측 공식 실측치가 공통 적용되며, 직무군 간 임금 격차는 우측 환산 추정치로 함께 확인하세요. 세부 소분류(4자리) 직업별 초봉은 아래 버튼으로 실시간 검색할 수 있습니다.
            </p>
            <button type="button" id="askAiEntryWageBtn" class="ai-entry-search-btn" data-ai-prompt="${escapeHtml(aiPrompt)}">
              🔍 AI 챗봇으로 '${escapeHtml(detail.country_kr)} ${escapeHtml(groupObj.job_group_kr)}' 세부 신입 초봉·채용 검색
            </button>
          </article>
        `
        : `
          <div class="detail-jobs-empty-notice">
            공식 세부 직무 통계 미제공 국가입니다.
            <button type="button" id="askAiEntryWageBtn" class="ai-entry-search-btn" data-ai-prompt="${escapeHtml(aiPrompt)}">
              🔍 AI 챗봇으로 '${escapeHtml(detail.country_kr)} ${escapeHtml(groupObj.job_group_kr)}' 신입 초봉 검색
            </button>
          </div>
        `;

      container.innerHTML = `
        <div class="detail-group-banner">
          <span class="detail-group-title">
            [${escapeHtml(detail.country_kr)}] ${escapeHtml(groupObj.job_group_kr)} 청년 연봉 (실측 + 추정)
          </span>
          <button type="button" id="closeDetailJobsBtn" class="btn-outline-sm" style="height:26px;font-size:11px;padding:0 8px;">
            접기
          </button>
        </div>
        <div class="detail-cards-list">${benchmarkCardHtml}</div>
      `;

      const closeBtn = document.getElementById("closeDetailJobsBtn");
      if (closeBtn) {
        closeBtn.addEventListener("click", () => {
          state.selectedJobGroupId = null;
          renderJobGroupsChart(state.activeDetail);
          renderDetailJobsArea(state.activeDetail, null);
        });
      }

      const aiBtn = document.getElementById("askAiEntryWageBtn");
      if (aiBtn) {
        aiBtn.addEventListener("click", () => {
          const promptText = aiBtn.getAttribute("data-ai-prompt");
          if (promptText && typeof window.sendDashboardChatPrompt === "function") {
            window.sendDashboardChatPrompt(promptText);
            const dockEl = document.getElementById("aiChatbotDock");
            if (dockEl) {
              dockEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
            }
          }
        });
      }
      return;
    }

    const cardsHtml = groupObj.detail_jobs
      .map((dj) => {
        const demandCls = dj.demand_level.includes("높음") ? "high" : "mid";
        return `
          <article class="detail-job-card">
            <div class="detail-job-top">
              <div>
                <h4 class="detail-job-kr">${escapeHtml(dj.detail_job_kr)}</h4>
                <p class="detail-job-en">${escapeHtml(dj.detail_job_en)}</p>
              </div>
              <span class="demand-pill ${demandCls}">수요: ${escapeHtml(dj.demand_level)}</span>
            </div>
            <div class="detail-wage-row">
              <span>평균 연봉 <strong>$${Math.round(dj.avg_wage_usd).toLocaleString()}</strong></span>
              <span>신입 초봉 <strong>$${Math.round(dj.entry_wage_usd).toLocaleString()}</strong></span>
              <span class="detail-code-tag">${escapeHtml(dj.detail_code)}</span>
            </div>
            <p class="detail-job-note">${escapeHtml(dj.note)}</p>
          </article>
        `;
      })
      .join("");

    container.innerHTML = `
      <div class="detail-group-banner">
        <span class="detail-group-title">
          [${escapeHtml(detail.country_kr)}] ${escapeHtml(groupObj.job_group_kr)} 세부 직무 (${groupObj.detail_jobs.length}개)
        </span>
        <button type="button" id="closeDetailJobsBtn" class="btn-outline-sm" style="height:26px;font-size:11px;padding:0 8px;">
          접기
        </button>
      </div>
      <div class="detail-cards-list">${cardsHtml}</div>
    `;

    const closeBtn = document.getElementById("closeDetailJobsBtn");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        state.selectedJobGroupId = null;
        renderJobGroupsChart(state.activeDetail);
        renderDetailJobsArea(state.activeDetail, null);
      });
    }
  }

  /* ---------------- 5. 이벤트 바인딩 ---------------- */
  function bindUIEvents() {
    // 상단 지도 지표 토글 버튼
    document.querySelectorAll(".metric-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const metric = btn.getAttribute("data-metric");
        if (!metric || metric === state.currentMetric) return;

        document.querySelectorAll(".metric-toggle-btn").forEach((b) => {
          const active = b === btn;
          b.classList.toggle("active", active);
          b.setAttribute("aria-selected", active ? "true" : "false");
        });
        await loadOverview(metric);
      });
    });

    // 국가 빠른 필터 입력 (정확한 국명·ISO 입력 시 자동 확대 이동 + Enter 시 상위 매칭 이동)
    const filterInput = document.getElementById("countryFilterInput");
    let filterAutoTimer = null;
    filterInput.addEventListener("input", (e) => {
      const rawVal = e.target.value || "";
      populateCountryDropdown(state.overviewCountries, rawVal);
      if (filterAutoTimer) {
        clearTimeout(filterAutoTimer);
        filterAutoTimer = null;
      }
      const trimmed = rawVal.trim().toLowerCase();
      if (!trimmed) return;
      const exactHit = state.overviewCountries.find(
        (c) =>
          c.country_kr.toLowerCase() === trimmed ||
          c.iso_code.toLowerCase() === trimmed ||
          c.echarts_name.toLowerCase() === trimmed
      );
      if (exactHit) {
        filterAutoTimer = setTimeout(() => {
          selectCountry(exactHit.iso_code, { zoomToCountry: true });
        }, 240);
      }
    });
    filterInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        if (filterAutoTimer) {
          clearTimeout(filterAutoTimer);
          filterAutoTimer = null;
        }
        const selectEl = document.getElementById("countryQuickSelect");
        if (selectEl && selectEl.value) {
          selectCountry(selectEl.value, { zoomToCountry: true });
        }
      }
    });

    // 국가 빠른 검색 드롭다운 변경 -> 해당 국가로 선택 및 지도 확대
    document.getElementById("countryQuickSelect").addEventListener("change", (e) => {
      if (e.target.value) {
        selectCountry(e.target.value, { zoomToCountry: true });
      }
    });

    // KOR 기준 복귀 버튼
    document.getElementById("resetKorBtn").addEventListener("click", () => {
      filterInput.value = "";
      populateCountryDropdown(state.overviewCountries, "");
      selectCountry("KOR", { zoomToCountry: true });
    });

    // 전체 지도 보기(배율·중심점 초기화) 버튼
    const resetWorldZoomBtn = document.getElementById("resetWorldZoomBtn");
    if (resetWorldZoomBtn) {
      resetWorldZoomBtn.addEventListener("click", () => {
        state.mapZoom = DEFAULT_MAP_ZOOM;
        state.mapCenter = [...DEFAULT_MAP_CENTER];
        renderWorldMap();
      });
    }

    // 하단 상위 5개국 칩 클릭 위임
    document.getElementById("topRankChips").addEventListener("click", (e) => {
      const chip = e.target.closest(".rank-chip");
      if (chip && chip.dataset.iso) {
        selectCountry(chip.dataset.iso);
      }
    });

    // 지도 하단 '전체 43개국 순위 보기 ↓' 바로가기 버튼
    const jumpRankBtn = document.getElementById("jumpToFullRankBtn");
    if (jumpRankBtn) {
      jumpRankBtn.addEventListener("click", () => {
        const sectionEl = document.getElementById("fullRankingSection");
        if (sectionEl) {
          sectionEl.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    }

    // 전체 순위표 우측 '지도·상세 패널 ↑' 복귀 버튼
    const scrollTopBtn = document.getElementById("scrollToTopMapBtn");
    if (scrollTopBtn) {
      scrollTopBtn.addEventListener("click", () => {
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    // 하단 섹션 뷰 전환 탭 (전체 순위 비교표 <-> 고용률 × 임금 점 그래프)
    document.querySelectorAll(".bottom-view-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const viewMode = btn.getAttribute("data-view");
        if (viewMode && viewMode !== state.bottomView) {
          switchBottomView(viewMode);
        }
      });
    });

    // 점 그래프 가로축 임금 기준 스위치 (PPP / 명목)
    document.querySelectorAll(".scatter-basis-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const basis = btn.getAttribute("data-scatter-basis");
        if (!basis || basis === state.scatterWageBasis) return;
        state.scatterWageBasis = basis;
        document.querySelectorAll(".scatter-basis-btn").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
        renderScatterPlot(true);
      });
    });

    // 점 그래프 확대·축소 초기화 버튼
    const resetZoomBtn = document.getElementById("resetScatterZoomBtn");
    if (resetZoomBtn) {
      resetZoomBtn.addEventListener("click", () => {
        renderScatterPlot(true);
      });
    }

    // 전체 순위표 & 점 그래프 공통 그룹 필터 탭 (전체 / OECD / 비OECD)
    document.querySelectorAll(".rank-scope-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const scope = btn.getAttribute("data-scope");
        if (!scope || scope === state.rankScope) return;
        state.rankScope = scope;
        document.querySelectorAll(".rank-scope-btn").forEach((b) => {
          const active = b === btn;
          b.classList.toggle("active", active);
          b.setAttribute("aria-selected", active ? "true" : "false");
        });
        renderFullRankingTable();
        if (state.bottomView === "scatter") {
          renderScatterPlot(true);
        }
      });
    });

    // 전체 순위표 & 점 그래프 공통 검색어 입력 필터
    const rankSearchEl = document.getElementById("rankTableSearchInput");
    if (rankSearchEl) {
      rankSearchEl.addEventListener("input", (e) => {
        state.rankSearchKw = e.target.value;
        renderFullRankingTable();
        if (state.bottomView === "scatter") {
          renderScatterPlot(false);
        }
      });
    }

    // 전체 순위표 컬럼 헤더 클릭 정렬 토글
    const rankTableThead = document.querySelector("#fullRankingTable thead");
    if (rankTableThead) {
      rankTableThead.addEventListener("click", (e) => {
        const th = e.target.closest("th.sortable");
        if (!th) return;
        const col = th.getAttribute("data-sort-col");
        if (!col) return;
        if (state.rankSortCol === col) {
          state.rankSortDir = state.rankSortDir === "desc" ? "asc" : "desc";
        } else {
          state.rankSortCol = col;
          state.rankSortDir = (SORT_COL_META[col] && SORT_COL_META[col].defaultDir) || "desc";
        }
        renderFullRankingTable();
      });
    }

    // 전체 순위표 국가 행 클릭 -> 상단 상세 패널·지도 전환 및 스크롤 이동
    const rankTableTbody = document.getElementById("fullRankingTableBody");
    if (rankTableTbody) {
      rankTableTbody.addEventListener("click", (e) => {
        const tr = e.target.closest("tr[data-iso]");
        if (tr && tr.dataset.iso) {
          selectCountry(tr.dataset.iso);
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
      });
    }

    // 세계 지도 클릭 (Choropleth 폴리곤 + effectScatter 핀 공통) -> 선택 및 해당 국가로 확대
    mapChart.on("click", (params) => {
      const c = params.data && params.data.countryData;
      const iso = c ? c.iso_code : state.echartsNameToIso[params.name];
      if (iso) {
        selectCountry(iso, { zoomToCountry: true });
      }
    });

    // 마우스 휠 확대·축소 및 드래그 이동(georoam) 시 뷰포트 상태 동기화 및 주변국 한글 라벨 자동 표시 전환
    mapChart.on("georoam", () => {
      const curOpt = mapChart.getOption();
      const geoState = curOpt && curOpt.geo && curOpt.geo[0];
      if (!geoState) return;

      const prevZoomed = state.mapZoom >= 2.05;
      const prevMinor = state.mapZoom >= 4.5;

      if (typeof geoState.zoom === "number" && Number.isFinite(geoState.zoom)) {
        state.mapZoom = geoState.zoom;
      }
      if (Array.isArray(geoState.center) && geoState.center.length === 2) {
        state.mapCenter = [geoState.center[0], geoState.center[1]];
      }

      const nowZoomed = state.mapZoom >= 2.05;
      const nowMinor = state.mapZoom >= 4.5;
      if (prevZoomed !== nowZoomed || prevMinor !== nowMinor) {
        renderWorldMap();
      }
    });

    // 직무 차트 명목/PPP 스위치
    document.querySelectorAll(".basis-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const basis = btn.getAttribute("data-basis");
        if (!basis || basis === state.currentWageBasis) return;
        state.currentWageBasis = basis;
        document.querySelectorAll(".basis-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderJobGroupsChart(state.activeDetail);
      });
    });

    // 2-Depth 직무군 막대 클릭 -> 세부 직무 펼침
    jobChart.on("click", (params) => {
      const g = params.data && params.data.groupObj;
      if (!g || !state.activeDetail) return;
      state.selectedJobGroupId = g.job_group_id;
      renderJobGroupsChart(state.activeDetail);
      renderDetailJobsArea(state.activeDetail, g.job_group_id);
    });

    // 우측 하단 AI 챗봇 컨테이너 열기/접기 토글 (열기 시 우측 전체 확장 / 접기 시 하단 바 유지)
    const dock = document.getElementById("aiChatbotDock");
    const toggleHeader = document.getElementById("chatbotToggleHeader");
    const toggleChat = () => {
      const willExpand = dock.classList.contains("collapsed");
      setChatbotExpanded(willExpand);
    };
    toggleHeader.addEventListener("click", toggleChat);
    toggleHeader.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggleChat();
      }
    });

    // Phase 4 연동 전 기본 폼 핸들러 (Phase 4에서 window.handleDashboardChat으로 확장 가능)
    document.getElementById("chatForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (typeof window.handleDashboardChat === "function") {
        await window.handleDashboardChat(e);
        return;
      }
      const inputEl = document.getElementById("chatInput");
      const msg = inputEl.value.trim();
      if (!msg) return;
      inputEl.value = "";
      const log = document.getElementById("chatMessages");
      log.insertAdjacentHTML("beforeend", `<div class="chat-bubble user">${escapeHtml(msg)}</div>`);
      log.insertAdjacentHTML(
        "beforeend",
        `<div class="chat-bubble assistant">[현재 컨텍스트: ${escapeHtml(window.ACTIVE_COUNTRY_ISO)}] AI RAG·실시간 검색 백엔드는 Phase 4에서 연결됩니다.</div>`
      );
      log.scrollTop = log.scrollHeight;
    });
  }

  document.addEventListener("DOMContentLoaded", initDashboard);
})();
