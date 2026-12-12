/* F10 헤더 액션 확장 — docs/ui-patches/2026-12-12-f10-header.js 로 제출, 2026-12-12-f10-header.css와 함께 로드한다.
 * 실측 근거: header.jn-top > #threadTitle + .jn-top-actions(#livePill, #scrollBtn, #exportBtn, #cmdBtn).
 * 통합 계약: 서버 저장이 필요하면 window.JakeThread.rename/delete/share 훅을 제공하거나 jake:thread-* 이벤트를 구독한다.
 * 훅이 없으면 이름변경은 화면 제목만 바꾸고, 삭제는 실행하지 않은 채 통합 필요를 알린다(가짜 성공 금지). */
(function () {
  "use strict";
  var ICONS = {
    rename: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
    share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/></svg>',
    artifact: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/></svg>',
    overflow: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 15h10l1-15M10 11v6M14 11v6"/></svg>'
  };
  var ACTIONS = [
    { id: "rename", label: "대화 이름변경", icon: "rename" },
    { id: "share", label: "대화 공유", icon: "share" },
    { id: "artifact", label: "아티팩트 패널 열기", icon: "artifact" },
    { id: "delete", label: "대화 삭제", icon: "trash" }
  ];
  var liveRegion = null;
  var artifactButton = null;
  var menuButton = null;
  var menu = null;

  function threadId() {
    var match = /\/workspace\/chats\/([^/?#]+)/.exec(window.location.pathname);
    return match && match[1] !== "new" ? decodeURIComponent(match[1]) : null;
  }
  function title() {
    var el = document.querySelector("#threadTitle");
    return el ? String(el.textContent || "").trim() : "새 대화";
  }
  function announce(message) {
    if (!liveRegion || !document.contains(liveRegion)) {
      liveRegion = document.createElement("div");
      liveRegion.className = "jn-header-live";
      liveRegion.setAttribute("role", "status");
      liveRegion.setAttribute("aria-live", "polite");
      liveRegion.setAttribute("aria-atomic", "true");
      document.body.appendChild(liveRegion);
    }
    liveRegion.textContent = "";
    window.setTimeout(function () { liveRegion.textContent = message; }, 30);
  }
  function emit(name, detail) {
    document.dispatchEvent(new CustomEvent(name, { bubbles: true, detail: detail }));
  }
  function callHook(name, detail) {
    var hook = window.JakeThread && window.JakeThread[name];
    if (typeof hook !== "function") return null;
    return hook(detail);
  }
  function rename() {
    var current = title();
    var next = window.prompt("대화 이름", current);
    if (next == null) return;
    next = String(next).trim();
    if (!next || next === current) return;
    var detail = { threadId: threadId(), title: next, previousTitle: current };
    var result = callHook("rename", detail);
    emit("jake:thread-rename", detail);
    Promise.resolve(result).then(function () {
      var el = document.querySelector("#threadTitle");
      if (el) el.textContent = next;
      document.title = next + " · Jake";
      announce(result == null ? "화면 제목을 바꿨어요. 서버 저장은 통합 훅이 필요해요." : "대화 이름을 바꿨어요.");
    }).catch(function () { announce("대화 이름을 바꾸지 못했어요."); });
  }
  function share() {
    var detail = { threadId: threadId(), title: title(), url: window.location.href };
    var result = callHook("share", detail);
    emit("jake:thread-share", detail);
    if (result != null) {
      Promise.resolve(result).then(function () { announce("공유를 준비했어요."); })
        .catch(function () { announce("공유하지 못했어요."); });
      return;
    }
    if (navigator.share) {
      navigator.share({ title: detail.title, url: detail.url }).catch(function () {});
      return;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(detail.url).then(function () { announce("대화 링크를 복사했어요."); })
        .catch(function () { announce("링크를 복사하지 못했어요."); });
    } else {
      announce("이 브라우저에서는 공유를 지원하지 않아요.");
    }
  }
  function remove() {
    var detail = { threadId: threadId(), title: title() };
    if (!window.confirm("이 대화를 삭제할까요?")) return;
    var result = callHook("delete", detail);
    emit("jake:thread-delete", detail);
    if (result == null) {
      announce("삭제는 아직 서버 통합 훅이 필요해 실행하지 않았어요.");
      return;
    }
    Promise.resolve(result).then(function () { announce("대화를 삭제했어요."); })
      .catch(function () { announce("대화를 삭제하지 못했어요."); });
  }
  function artifactPanel() { return document.querySelector(".jn-artifact"); }
  function syncArtifactButton() {
    if (!artifactButton) return;
    var panel = artifactPanel();
    var open = !!(panel && !panel.hidden);
    artifactButton.setAttribute("aria-pressed", open ? "true" : "false");
    artifactButton.setAttribute("aria-label", open ? "아티팩트 패널 닫기" : "아티팩트 패널 열기");
    artifactButton.title = open ? "아티팩트 패널 닫기" : "아티팩트 패널 열기";
  }
  function toggleArtifact() {
    if (!window.JakeArtifact || typeof window.JakeArtifact.open !== "function") {
      announce("아티팩트 패널 패치가 아직 로드되지 않았어요.");
      return;
    }
    var panel = artifactPanel();
    if (panel && !panel.hidden && typeof window.JakeArtifact.close === "function") {
      window.JakeArtifact.close();
    } else {
      var turns = document.querySelectorAll("[data-assistant-turn]");
      var last = turns.length ? turns[turns.length - 1] : null;
      window.JakeArtifact.open({
        title: title(),
        kind: "대화",
        html: last ? last.innerHTML : "<p>표시할 답변이 아직 없어요.</p>"
      });
    }
    window.setTimeout(syncArtifactButton, 0);
  }
  function runAction(id) {
    closeMenu(false);
    if (id === "rename") rename();
    else if (id === "share") share();
    else if (id === "artifact") toggleArtifact();
    else if (id === "delete") remove();
    else if (id === "export") { var e = document.querySelector("#exportBtn"); if (e) e.click(); }
    else if (id === "palette") { var c = document.querySelector("#cmdBtn"); if (c) c.click(); }
  }
  function makeButton(action) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "jn-header-action";
    button.setAttribute("data-jn-header-action", action.id);
    button.setAttribute("aria-label", action.label);
    button.title = action.label;
    if (action.id === "artifact") button.setAttribute("aria-pressed", "false");
    button.innerHTML = ICONS[action.icon];
    button.addEventListener("click", function () { runAction(action.id); });
    return button;
  }
  function menuItems() { return menu ? Array.prototype.slice.call(menu.querySelectorAll('[role="menuitem"]')) : []; }
  function openMenu() {
    if (!menu || !menuButton) return;
    menu.hidden = false;
    menuButton.setAttribute("aria-expanded", "true");
    var items = menuItems();
    if (items.length) items[0].focus();
  }
  function closeMenu(restoreFocus) {
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    if (menuButton) menuButton.setAttribute("aria-expanded", "false");
    if (restoreFocus && menuButton) menuButton.focus();
  }
  function buildMenu(actionsEl) {
    var wrap = document.createElement("div");
    wrap.className = "jn-header-menu-wrap";
    menuButton = document.createElement("button");
    menuButton.type = "button";
    menuButton.className = "jn-header-overflow";
    menuButton.setAttribute("aria-label", "대화 메뉴 열기");
    menuButton.setAttribute("aria-haspopup", "menu");
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.setAttribute("aria-controls", "jnHeaderMenu");
    menuButton.title = "대화 메뉴";
    menuButton.innerHTML = ICONS.overflow;
    menu = document.createElement("div");
    menu.id = "jnHeaderMenu";
    menu.className = "jn-header-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "대화 메뉴");
    menu.hidden = true;
    [
      { id: "rename", label: "이름변경" },
      { id: "share", label: "공유" },
      { id: "export", label: "Markdown 내보내기" },
      { id: "palette", label: "퀵액션 팔레트" },
      { id: "delete", label: "삭제" }
    ].forEach(function (item) {
      var button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "menuitem");
      button.setAttribute("data-jn-header-action", item.id);
      button.textContent = item.label;
      button.addEventListener("click", function () { runAction(item.id); });
      menu.appendChild(button);
    });
    menuButton.addEventListener("click", function () { menu.hidden ? openMenu() : closeMenu(true); });
    menu.addEventListener("keydown", function (event) {
      var items = menuItems();
      var index = items.indexOf(document.activeElement);
      if (event.key === "Escape") { event.preventDefault(); closeMenu(true); }
      else if (event.key === "ArrowDown") { event.preventDefault(); items[(index + 1) % items.length].focus(); }
      else if (event.key === "ArrowUp") { event.preventDefault(); items[(index - 1 + items.length) % items.length].focus(); }
      else if (event.key === "Home") { event.preventDefault(); items[0].focus(); }
      else if (event.key === "End") { event.preventDefault(); items[items.length - 1].focus(); }
      else if (event.key === "Tab") closeMenu(false);
    });
    document.addEventListener("pointerdown", function (event) {
      if (menu && !menu.hidden && !wrap.contains(event.target)) closeMenu(false);
    });
    wrap.appendChild(menuButton);
    wrap.appendChild(menu);
    actionsEl.appendChild(wrap);
  }
  function init() {
    var actionsEl = document.querySelector(".jn-top-actions");
    if (!actionsEl || actionsEl.querySelector("[data-jn-header-action]")) return;
    ACTIONS.forEach(function (action) {
      var button = makeButton(action);
      if (action.id === "artifact") artifactButton = button;
      actionsEl.appendChild(button);
    });
    buildMenu(actionsEl);
    syncArtifactButton();
    new MutationObserver(syncArtifactButton).observe(document.body, {
      attributes: true, attributeFilter: ["hidden"], subtree: true
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
  window.JakeHeaderActions = { init: init, syncArtifactButton: syncArtifactButton };
})();
