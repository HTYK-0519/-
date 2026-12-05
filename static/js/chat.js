/* ==========================================================================
   Phase 4: 3-Way 하이브리드 AI 챗봇 프론트엔드 모듈 (static/js/chat.js)
   기능:
   - Enter 전송 / Shift+Enter 줄바꿈
   - window.ACTIVE_COUNTRY_ISO 자동 동봉 + "현재 연동 국가: 미국(USA)" 실시간 배지
   - 대기 중 "공식 통계 분석 및 해외 채용 정보 검색 중..." 표시
   - 답변 하단 엔진 배지(공식통계 RAG / Pandas 계산 / 실시간 검색) 및 참고 링크 렌더링
   ========================================================================== */

(function () {
  "use strict";

  const TOOL_BADGE_META = {
    tool_search_official_stats: { label: "공식통계 RAG", cls: "rag" },
    tool_calculate_stats: { label: "Pandas 계산", cls: "pandas" },
    tool_search_realtime_web: { label: "실시간 검색", cls: "serper" },
  };

  // 최근 4턴(최대 8개 메시지: user/model 쌍) 유지
  const chatHistory = [];
  let isSending = false;

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeHttpUrl(rawUrl) {
    const cleaned = String(rawUrl || "")
      .replace(/&amp;/g, "&")
      .trim();
    if (!/^https?:\/\/[^\s"'<>]+$/i.test(cleaned)) {
      return "";
    }
    return escapeHtml(cleaned);
  }

  /**
   * XSS 차단 + 표(Table)·번호/불릿 리스트·인라인 코드·출처 링크 가독성 강화 마크다운 렌더러
   */
  function renderSafeMarkdown(rawText) {
    const escaped = escapeHtml(rawText || "");
    const lines = escaped.split(/\r?\n/);
    const htmlParts = [];
    let listTag = null; // 'ul' | 'ol' | null

    const closeList = () => {
      if (listTag) {
        htmlParts.push(`</${listTag}>`);
        listTag = null;
      }
    };

    const formatInline = (line) => {
      const mdLinked = line
        .replace(/`([^`]+)`/g, '<code class="chat-inline-code">$1</code>')
        .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label, urlPart) => {
          const safeHref = sanitizeHttpUrl(urlPart);
          if (!safeHref) return label;
          return `<a href="${safeHref}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
        })
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

      // 마크다운 [제목](URL) 없이 단독 노출된 일반 URL도 클릭 가능한 링크로 자동 변환
      return mdLinked.replace(/(^|[\s(])(https?:\/\/[^\s)<"']+)/g, (full, prefix, rawUrl) => {
        const safeHref = sanitizeHttpUrl(rawUrl);
        if (!safeHref) return full;
        return `${prefix}<a href="${safeHref}" target="_blank" rel="noopener noreferrer">${safeHref} ↗</a>`;
      });
    };

    const parseTableRow = (rowLine) =>
      rowLine
        .trim()
        .replace(/^\|/, "")
        .replace(/\|$/, "")
        .split("|")
        .map((cell) => formatInline(cell.trim()));

    for (let i = 0; i < lines.length; i += 1) {
      const trimmed = lines[i].trim();
      if (!trimmed) {
        closeList();
        continue;
      }

      // 마크다운 표(Table) 블록 감지 (헤더 행 + | --- | 구분 행)
      if (
        trimmed.startsWith("|") &&
        i + 1 < lines.length &&
        /^\|?\s*:?-{2,}:?(\s*\|\s*:?-{2,}:?)+\s*\|?$/.test(lines[i + 1].trim())
      ) {
        closeList();
        const headers = parseTableRow(trimmed);
        i += 2; // 구분선 건너뜀
        const bodyRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          bodyRows.push(parseTableRow(lines[i]));
          i += 1;
        }
        i -= 1;

        const theadHtml = `<thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`;
        const tbodyHtml = `<tbody>${bodyRows
          .map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`)
          .join("")}</tbody>`;
        htmlParts.push(`<div class="chat-table-wrap"><table class="chat-md-table">${theadHtml}${tbodyHtml}</table></div>`);
        continue;
      }

      if (/^---+$/.test(trimmed)) {
        closeList();
        htmlParts.push('<hr class="chat-divider" />');
        continue;
      }

      if (/^#{1,4}\s+/.test(trimmed)) {
        closeList();
        const headingText = formatInline(trimmed.replace(/^#{1,4}\s+/, ""));
        htmlParts.push(`<h4>${headingText}</h4>`);
        continue;
      }

      if (/^\d+\.\s+/.test(trimmed)) {
        if (listTag !== "ol") {
          closeList();
          htmlParts.push("<ol>");
          listTag = "ol";
        }
        const itemText = formatInline(trimmed.replace(/^\d+\.\s+/, ""));
        htmlParts.push(`<li>${itemText}</li>`);
        continue;
      }

      if (/^[-*•]\s+/.test(trimmed)) {
        if (listTag !== "ul") {
          closeList();
          htmlParts.push("<ul>");
          listTag = "ul";
        }
        const itemText = formatInline(trimmed.replace(/^[-*•]\s+/, ""));
        htmlParts.push(`<li>${itemText}</li>`);
        continue;
      }

      closeList();
      htmlParts.push(`<p>${formatInline(trimmed)}</p>`);
    }

    closeList();
    return htmlParts.join("");
  }

  function updateContextBadge(countryKr, isoCode) {
    const badgeEl = document.getElementById("chatbotContextBadge");
    if (!badgeEl) return;
    const iso = (isoCode || window.ACTIVE_COUNTRY_ISO || "KOR").toUpperCase();
    const kr = countryKr || window.ACTIVE_COUNTRY_KR || "대한민국";
    badgeEl.textContent = `현재 연동 국가: ${kr}(${iso})`;
  }

  function buildMetaFooterHtml(usedTools, sources) {
    const validTools = Array.isArray(usedTools) ? usedTools : [];
    const validSources = Array.isArray(sources) ? sources : [];
    if (validTools.length === 0 && validSources.length === 0) {
      return "";
    }

    const badgesHtml = validTools
      .map((toolKey) => {
        const meta = TOOL_BADGE_META[toolKey] || { label: toolKey, cls: "rag" };
        return `<span class="engine-badge ${meta.cls}">${escapeHtml(meta.label)}</span>`;
      })
      .join("");

    const sourcesHtml = validSources
      .slice(0, 5)
      .map((src, idx) => {
        const safeHref = sanitizeHttpUrl(src.link || "");
        if (!safeHref) return "";
        let domainLabel = "";
        try {
          domainLabel = new URL(src.link).hostname.replace(/^www\./, "");
        } catch (_e) {
          domainLabel = "출처";
        }
        return `<a class="chat-source-link" href="${safeHref}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(src.title)}">[출처 ${idx + 1} · ${escapeHtml(domainLabel)}] ${escapeHtml(src.title)} ↗</a>`;
      })
      .filter(Boolean)
      .join("");

    return `
      <div class="chat-meta-footer">
        ${badgesHtml ? `<div class="engine-badges-row">${badgesHtml}</div>` : ""}
        ${sourcesHtml ? `<div class="chat-sources-list">${sourcesHtml}</div>` : ""}
      </div>
    `;
  }

  async function sendChatMessage(messageText) {
    const cleanMsg = (messageText || "").trim();
    if (!cleanMsg || isSending) return;

    if (typeof window.setChatbotExpanded === "function") {
      window.setChatbotExpanded(true);
    } else {
      const dock = document.getElementById("aiChatbotDock");
      const rightCol = document.getElementById("rightDetailColumn");
      const toggleHeader = document.getElementById("chatbotToggleHeader");
      const toggleBtn = document.getElementById("chatbotToggleBtn");
      if (dock && dock.classList.contains("collapsed")) {
        dock.classList.remove("collapsed");
        if (rightCol) rightCol.classList.add("chat-expanded");
        if (toggleHeader) toggleHeader.setAttribute("aria-expanded", "true");
        if (toggleBtn) toggleBtn.textContent = "접기 ▼";
      }
    }

    const inputEl = document.getElementById("chatInput");
    const submitBtn = document.getElementById("chatSubmitBtn");
    const messagesEl = document.getElementById("chatMessages");

    isSending = true;
    inputEl.value = "";
    submitBtn.disabled = true;

    messagesEl.insertAdjacentHTML(
      "beforeend",
      `<div class="chat-bubble user">${escapeHtml(cleanMsg)}</div>`
    );

    const loadingEl = document.createElement("div");
    loadingEl.className = "chat-bubble assistant loading";
    loadingEl.textContent = "공식 통계 분석 및 해외 채용 정보 검색 중...";
    messagesEl.appendChild(loadingEl);
    messagesEl.scrollTop = messagesEl.scrollHeight;

    const activeIso = (window.ACTIVE_COUNTRY_ISO || "KOR").toUpperCase();
    const recentHistory = chatHistory.slice(-8);

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: cleanMsg,
          active_country: activeIso,
          history: recentHistory,
        }),
      });
      const data = await resp.json();
      const replyText = data.reply || data.error || "응답을 가져오지 못했습니다.";
      const usedTools = data.used_tools || [];
      const sources = data.sources || [];

      loadingEl.remove();

      const assistantHtml = `
        <div class="chat-bubble assistant">
          <div class="chat-reply-content">${renderSafeMarkdown(replyText)}</div>
          ${buildMetaFooterHtml(usedTools, sources)}
        </div>
      `;
      messagesEl.insertAdjacentHTML("beforeend", assistantHtml);

      // 최근 4턴(8메시지) 대화 기록 갱신
      chatHistory.push({ role: "user", content: cleanMsg });
      chatHistory.push({ role: "model", content: replyText });
      while (chatHistory.length > 8) {
        chatHistory.shift();
      }
    } catch (err) {
      loadingEl.remove();
      messagesEl.insertAdjacentHTML(
        "beforeend",
        `<div class="chat-bubble assistant"><div class="chat-reply-content">네트워크 통신 오류가 발생했습니다: ${escapeHtml(err.message)}</div></div>`
      );
    } finally {
      isSending = false;
      submitBtn.disabled = false;
      messagesEl.scrollTop = messagesEl.scrollHeight;
      inputEl.focus();
    }
  }

  function initChatModule() {
    const inputEl = document.getElementById("chatInput");
    const quickPromptsEl = document.getElementById("chatQuickPrompts");
    if (!inputEl) return;

    updateContextBadge(window.ACTIVE_COUNTRY_KR, window.ACTIVE_COUNTRY_ISO);

    // 대시보드 국가 변경 이벤트 수신 -> 실시간 배지 동기화
    window.addEventListener("dashboard:countryChanged", (ev) => {
      const d = (ev && ev.detail) || {};
      updateContextBadge(d.country_kr, d.iso_code);
    });

    // dashboard.js의 submit 훅 및 외부 원클릭 질문 전송 훅 연결
    window.handleDashboardChat = async (e) => {
      if (e) e.preventDefault();
      await sendChatMessage(inputEl.value);
    };
    window.sendDashboardChatPrompt = async (promptText) => {
      await sendChatMessage(promptText);
    };

    // Enter 전송 / Shift+Enter 줄바꿈 처리
    inputEl.addEventListener("keydown", async (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        await sendChatMessage(inputEl.value);
      }
    });

    // 원클릭 추천 질문 칩 연결
    if (quickPromptsEl) {
      quickPromptsEl.addEventListener("click", async (e) => {
        const chip = e.target.closest(".quick-prompt-chip");
        if (chip && chip.dataset.prompt) {
          await sendChatMessage(chip.dataset.prompt);
        }
      });
    }
  }

  document.addEventListener("DOMContentLoaded", initChatModule);
})();
