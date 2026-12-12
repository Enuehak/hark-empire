/* F5 상태 라벨 단일화 — docs/ui-patches/2026-12-12-f5-status-label.js 로 제출, 2026-12-12-f5-status-label.css와 함께 로드한다.
 * 실측 근거: dist/astra.min.js에 '완료' 리터럴 7곳. duration이 없으면 [data-testid="run-duration"] pill과 .tc-state가 동시에 '완료'를 표시하고,
 * 도구 카드 헤더 .st='완료'와 각 행 '실행 · 완료', usage 없을 때 .jn-meta='답변 완료' 폴백이 겹친다.
 * 원칙: 상태 문구는 카드당 한 곳만 남긴다. pill은 실제 소요 시간(숫자/초/분)일 때만 표시한다. */
(function () {
  "use strict";
  var LABELS = { done: "완료", running: "실행 중", waiting: "대기", failed: "실패" };
  var liveRegion = null;
  var observer = null;
  var scheduled = false;
  var initialScan = true;

  function text(el) { return el ? String(el.textContent || "").trim() : ""; }
  function isDuration(value) {
    return /(?:\d+(?:\.\d+)?\s*(?:초|분|시간|ms|s)\b|\d+:\d{2})/i.test(String(value || ""));
  }
  function inferStatus(card, stateEl) {
    var raw = [
      card && card.getAttribute("data-jn-status"),
      card && card.getAttribute("data-status"),
      card && card.className,
      text(stateEl)
    ].join(" ").toLowerCase();
    if (/failed|failure|error|실패|오류/.test(raw)) return "failed";
    if (/waiting|queued|pending|대기/.test(raw)) return "waiting";
    if (/running|live|실행 중|진행 중/.test(raw)) return "running";
    return "done";
  }
  function ensureLiveRegion() {
    if (liveRegion && document.contains(liveRegion)) return liveRegion;
    liveRegion = document.createElement("div");
    liveRegion.className = "jn-status-live";
    liveRegion.setAttribute("role", "status");
    liveRegion.setAttribute("aria-live", "polite");
    liveRegion.setAttribute("aria-atomic", "true");
    document.body.appendChild(liveRegion);
    return liveRegion;
  }
  function announce(message) {
    if (initialScan || !message) return;
    var region = ensureLiveRegion();
    region.textContent = "";
    window.setTimeout(function () { region.textContent = message; }, 30);
  }
  function normalizeTask(card) {
    var stateEl = card.querySelector(".tc-state");
    var pill = card.querySelector('[data-testid="run-duration"]');
    var previous = card.getAttribute("data-jn-status");
    var status = inferStatus(card, stateEl);
    card.setAttribute("data-jn-status", status);
    if (stateEl) {
      stateEl.textContent = LABELS[status];
      stateEl.setAttribute("aria-label", "상태: " + LABELS[status]);
    }
    if (pill) {
      var value = text(pill);
      var empty = !isDuration(value);
      pill.setAttribute("data-jn-duration-empty", empty ? "true" : "false");
      if (empty) pill.setAttribute("aria-hidden", "true");
      else pill.removeAttribute("aria-hidden");
    }
    if (previous && previous !== status) {
      var title = text(card.querySelector(".tc-title")) || "작업";
      announce(title + " 상태가 " + LABELS[status] + "로 바뀌었어요.");
    }
  }
  function normalizeToolCard(card) {
    var headerState = card.querySelector(".jn-trigger .st");
    var status = inferStatus(card, headerState);
    card.setAttribute("data-jn-status", status);
    if (headerState) {
      headerState.textContent = LABELS[status];
      headerState.setAttribute("aria-label", "도구 상태: " + LABELS[status]);
    }
    card.querySelectorAll(".jn-toolbody .flex-1 > div, .jn-toolbody div").forEach(function (row) {
      if (row.children.length && !row.querySelector("b")) return;
      var value = text(row);
      if (/실행\s*·\s*완료$/.test(value)) {
        row.childNodes.forEach(function (node) {
          if (node.nodeType === 3) node.nodeValue = node.nodeValue.replace(/\s*실행\s*·\s*완료\s*$/, "");
        });
      }
    });
  }
  function normalizeMeta(meta) {
    var value = text(meta).replace(/\s+/g, " ");
    if (value !== "답변 완료") {
      meta.removeAttribute("data-jn-meta-duplicate");
      return;
    }
    var turn = meta.closest("[data-message-group-index], .jn-turn") || meta.parentElement;
    var hasStatusCard = !!(turn && turn.querySelector(".jn-task, .jn-toolcard"));
    meta.setAttribute("data-jn-meta-duplicate", hasStatusCard ? "true" : "false");
    if (hasStatusCard) meta.setAttribute("aria-hidden", "true");
    else meta.removeAttribute("aria-hidden");
  }
  function normalizeTimeline(root) {
    root.querySelectorAll(".tl-stats > span:first-child").forEach(function (span) {
      if (text(span) === "완료") span.textContent = "소요 시간 기록 없음";
    });
  }
  function normalize(root) {
    var scope = root && root.querySelectorAll ? root : document;
    if (scope.matches && scope.matches(".jn-task")) normalizeTask(scope);
    if (scope.matches && scope.matches(".jn-toolcard")) normalizeToolCard(scope);
    if (scope.matches && scope.matches(".jn-meta")) normalizeMeta(scope);
    scope.querySelectorAll(".jn-task").forEach(normalizeTask);
    scope.querySelectorAll(".jn-toolcard").forEach(normalizeToolCard);
    scope.querySelectorAll(".jn-meta").forEach(normalizeMeta);
    normalizeTimeline(scope);
  }
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    window.requestAnimationFrame(function () {
      scheduled = false;
      if (observer) observer.disconnect();
      normalize(document);
      if (observer) observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    });
  }
  function init() {
    ensureLiveRegion();
    normalize(document);
    initialScan = false;
    observer = new MutationObserver(schedule);
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
  window.JakeStatusLabel = { normalize: function () { normalize(document); }, labels: LABELS };
})();
