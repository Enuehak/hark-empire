/* F2 사이드바 정리 — docs/ui-patches/2026-12-12-f2-sidebar.js, 2026-12-12-f2-sidebar.css와 함께 로드한다.
 * 권장: dist/astra.min.js보다 먼저 로드해 /api/threads/search 응답의 updated_at을 복제본으로 읽는다(추가 요청 없음).
 * 늦게 로드돼도 동작한다: 날짜 라벨(.d) 기준 그룹핑으로 폴백하고, 다음 목록 갱신부터 정확한 날짜를 쓴다.
 * 실측 렌더: #threads > li > a.jn-titem[data-thread] > span.t + span.d, API limit:60. */
(function () {
  "use strict";
  var MAX_ITEMS = 60;
  var PAGE_ITEMS = 30;
  var list = null;
  var empty = null;
  var search = null;
  var metaById = Object.create(null);
  var visibleLimit = PAGE_ITEMS;
  var applying = false;
  var scheduled = false;
  var sawData = false;
  var loadFailed = false;
  var lastDeduped = [];

  function normalizeTitle(value) {
    return String(value || "새 대화").replace(/\s+/g, " ").trim().toLocaleLowerCase("ko-KR");
  }
  function parseDate(value) {
    if (!value) return null;
    var text = String(value);
    var date = new Date(text.replace(" ", "T") + (/Z|[+-]\d\d:?\d\d$/.test(text) ? "" : "Z"));
    return isNaN(date.getTime()) ? null : date;
  }
  function localDay(date) {
    return date.getFullYear() + "-" + String(date.getMonth() + 1).padStart(2, "0") + "-" +
      String(date.getDate()).padStart(2, "0");
  }
  function groupFor(date, label) {
    if (date) {
      var now = new Date();
      var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      var day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
      var diff = Math.round((today - day) / 86400000);
      if (diff <= 0) return "오늘";
      if (diff === 1) return "어제";
      if (diff <= 6) return "이번 주";
      return "이전";
    }
    label = String(label || "").trim();
    if (label === "방금" || /^\d+(분|시간)$/.test(label)) return "오늘";
    if (label === "1일") return "어제";
    if (/^[2-6]일$/.test(label)) return "이번 주";
    return "이전";
  }
  function remember(rows) {
    if (!Array.isArray(rows)) return;
    sawData = true;
    rows.forEach(function (row) {
      if (!row || !row.thread_id) return;
      metaById[row.thread_id] = {
        title: row.values && row.values.title ? row.values.title : "",
        updatedAt: row.updated_at || row.created_at || ""
      };
    });
    schedule();
  }
  function installFetchCapture() {
    if (!window.fetch || window.__jakeF2FetchCapture) return;
    var originalFetch = window.fetch;
    window.__jakeF2FetchCapture = true;
    window.fetch = function (input, init) {
      var url = typeof input === "string" ? input : input && input.url;
      var method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
      var result = originalFetch.apply(this, arguments);
      if (url && url.indexOf("/api/threads/search") !== -1 && method === "POST") {
        result.then(function (response) {
          if (response && response.ok && response.clone) {
            response.clone().json().then(remember).catch(function () {});
          } else {
            loadFailed = true;
            schedule();
          }
        }).catch(function () { loadFailed = true; schedule(); });
      }
      return result;
    };
  }
  function makeLoading() {
    if (!list || list.children.length || sawData) return;
    list.setAttribute("aria-busy", "true");
    list.innerHTML = '<li class="jn-thread-loading" role="status" aria-label="대화 목록을 불러오는 중">' +
      '<span class="jn-thread-skeleton" aria-hidden="true"></span>' +
      '<span class="jn-thread-skeleton" aria-hidden="true"></span>' +
      '<span class="jn-thread-skeleton" aria-hidden="true"></span></li>';
    if (empty) empty.hidden = true;
  }
  function collect() {
    return Array.prototype.slice.call(list.querySelectorAll(":scope > li > a.jn-titem[data-thread]")).map(function (link) {
      var id = link.getAttribute("data-thread");
      var meta = metaById[id] || {};
      var titleEl = link.querySelector(".t");
      var dateEl = link.querySelector(".d");
      var title = titleEl ? titleEl.textContent : meta.title;
      var date = parseDate(meta.updatedAt);
      var label = dateEl ? dateEl.textContent : "";
      return {
        li: link.parentElement,
        link: link,
        id: id,
        title: title,
        date: date,
        label: label,
        group: groupFor(date, label),
        key: normalizeTitle(title) + "|" + (date ? localDay(date) : "label:" + label.trim()),
        active: link.classList.contains("on")
      };
    });
  }
  function dedupe(items) {
    var byKey = Object.create(null);
    var result = [];
    items.forEach(function (item) {
      var kept = byKey[item.key];
      if (!kept) {
        item.count = 1;
        item.ids = [item.id];
        byKey[item.key] = item;
        result.push(item);
        return;
      }
      kept.count += 1;
      kept.ids.push(item.id);
      if (item.active && !kept.active) {
        /* 기존 onclick은 data-thread를 클릭 시점에 읽으므로 대표 링크를 활성 대화로 교체할 수 있다. */
        kept.link.setAttribute("href", item.link.getAttribute("href"));
        kept.link.setAttribute("data-thread", item.id);
        kept.link.classList.add("on");
        kept.id = item.id;
        kept.active = true;
      }
    });
    return result;
  }
  function decorate(item) {
    var old = item.link.querySelector(".jn-thread-count");
    if (old) old.remove();
    if (item.count > 1) {
      var badge = document.createElement("span");
      badge.className = "jn-thread-count";
      badge.textContent = String(item.count);
      badge.setAttribute("aria-hidden", "true");
      var dateEl = item.link.querySelector(".d");
      item.link.insertBefore(badge, dateEl || null);
    }
    item.link.setAttribute(
      "aria-label",
      item.title + ", " + item.group + (item.count > 1 ? ", 같은 제목 대화 " + item.count + "개 중 대표" : "")
    );
    if (item.active) item.link.setAttribute("aria-current", "page");
    else item.link.removeAttribute("aria-current");
  }
  function groupHeading(name) {
    var li = document.createElement("li");
    li.className = "jn-thread-group";
    li.setAttribute("role", "presentation");
    li.textContent = name;
    return li;
  }
  function moreButton(total, shown) {
    var li = document.createElement("li");
    li.className = "jn-thread-more-wrap";
    var button = document.createElement("button");
    button.type = "button";
    button.className = "jn-thread-more";
    button.textContent = "더 보기 (" + shown + "/" + total + ")";
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", "threads");
    button.addEventListener("click", function () {
      visibleLimit = Math.min(MAX_ITEMS, visibleLimit + PAGE_ITEMS);
      render(lastDeduped, null);
      var firstNew = list.querySelectorAll(":scope > li > a.jn-titem")[shown];
      if (firstNew) firstNew.focus();
    });
    li.appendChild(button);
    return li;
  }
  function updateEmpty(total) {
    if (!empty) return;
    if (total > 0) {
      empty.hidden = true;
      return;
    }
    empty.hidden = false;
    empty.setAttribute("role", "status");
    empty.textContent = search && search.value.trim() ? "검색 결과가 없어요." : "아직 대화가 없어요.";
  }
  function render(deduped, focusedId) {
    var shown = deduped.slice(0, visibleLimit);
    var fragment = document.createDocumentFragment();
    var currentGroup = "";
    shown.forEach(function (item) {
      decorate(item);
      if (item.group !== currentGroup) {
        currentGroup = item.group;
        fragment.appendChild(groupHeading(currentGroup));
      }
      fragment.appendChild(item.li);
    });
    if (deduped.length > shown.length) fragment.appendChild(moreButton(deduped.length, shown.length));
    applying = true;
    list.innerHTML = "";
    list.appendChild(fragment);
    list.removeAttribute("aria-busy");
    updateEmpty(deduped.length);
    applying = false;
    if (focusedId && !list.contains(document.activeElement)) {
      var representative = deduped.filter(function (item) { return item.ids.indexOf(focusedId) !== -1; })[0];
      if (representative && shown.indexOf(representative) !== -1) representative.link.focus();
    }
  }
  function enhance(keepLimit) {
    if (!list || applying) return;
    /* 자체 렌더 결과(그룹 제목 포함)를 다시 수집하면 숨긴 항목이 사라지므로 건너뛴다.
       앱이 목록을 다시 그리면 그룹 제목도 함께 교체되어 아래 수집이 다시 실행된다. */
    if (lastDeduped.length && list.querySelector(":scope > .jn-thread-group")) return;
    var items = collect();
    if (!items.length) {
      if (sawData || loadFailed) {
        applying = true;
        list.innerHTML = "";
        list.removeAttribute("aria-busy");
        updateEmpty(0);
        if (loadFailed && empty) empty.textContent = "대화 목록을 불러오지 못했어요.";
        applying = false;
      }
      return;
    }
    sawData = true;
    loadFailed = false;
    if (!keepLimit && search && document.activeElement === search) visibleLimit = PAGE_ITEMS;
    var focusedId = document.activeElement && document.activeElement.getAttribute
      ? document.activeElement.getAttribute("data-thread") : null;
    lastDeduped = dedupe(items).slice(0, MAX_ITEMS);
    render(lastDeduped, focusedId);
  }
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    window.requestAnimationFrame(function () {
      scheduled = false;
      enhance(false);
    });
  }
  function init() {
    list = document.getElementById("threads");
    empty = document.getElementById("threadsEmpty");
    search = document.getElementById("search");
    if (!list) return;
    list.setAttribute("aria-label", "최근 대화");
    makeLoading();
    new MutationObserver(function () {
      if (!applying) schedule();
    }).observe(list, { childList: true });
    if (search) search.addEventListener("input", function () { visibleLimit = PAGE_ITEMS; });
    window.setTimeout(function () {
      if (!sawData && list.querySelector(".jn-thread-loading")) {
        loadFailed = true;
        schedule();
      }
    }, 15000);
    schedule();
  }
  installFetchCapture();
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  window.JakeSidebar = { enhance: function () { enhance(false); }, remember: remember };
})();
