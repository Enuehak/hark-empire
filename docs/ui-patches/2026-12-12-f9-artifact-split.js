/* F9 아티팩트 스플릿 패널 — docs/ui-patches/2026-12-12-f9-artifact-split.js, 2026-12-12-f9-artifact-split.css와 함께 로드한다.
 * API: JakeArtifact.open({title, kind, html}) 또는 JakeArtifact.open({title, kind:'code', code, lang}); JakeArtifact.close()
 * Shiki: window.JakeShiki(code, lang) => HTML 문자열을 제공하면 사용, 없으면 이스케이프한 평문+줄번호로 폴백(가짜 하이라이트 금지). */
(function () {
  "use strict";
  var MIN_PCT = 20, MAX_PCT = 70, DEFAULT_PCT = 42, MIN_PX = 320;
  var panel = null, resizer = null, titleEl = null, kindEl = null, bodyEl = null, closeBtn = null;
  var lastFocus = null;

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function clampPct(pct, containerW) {
    var minByPx = containerW > 0 ? (MIN_PX / containerW) * 100 : MIN_PCT;
    return Math.min(MAX_PCT, Math.max(MIN_PCT, minByPx, pct));
  }
  function setPct(pct) {
    var app = document.querySelector(".jn-app");
    var w = app ? app.clientWidth : window.innerWidth;
    var v = clampPct(pct, w);
    panel.style.setProperty("--artifact-current", v.toFixed(2) + "%");
    resizer.setAttribute("aria-valuenow", String(Math.round(v)));
    resizer.setAttribute("aria-valuetext", "아티팩트 패널 너비 " + Math.round(v) + "%");
    return v;
  }
  function codeBlock(code, lang) {
    var highlighted = null;
    if (typeof window.JakeShiki === "function") {
      try { highlighted = window.JakeShiki(code, lang || "text"); } catch (e) { highlighted = null; }
    }
    var inner;
    if (highlighted) {
      inner = highlighted;
    } else {
      inner = "<pre><code>" + String(code).split("\n").map(function (line) {
        return '<span class="jn-line">' + (esc(line) || " ") + "</span>";
      }).join("") + "</code></pre>";
    }
    return '<div class="jn-code"><div class="jn-code-h"><span>' + esc(lang || "code") +
      '</span><button type="button" class="jn-code-copy" aria-label="코드 복사">복사</button></div>' +
      inner + "</div>";
  }
  function build() {
    panel = document.createElement("section");
    panel.className = "jn-artifact";
    panel.hidden = true;
    panel.setAttribute("role", "complementary");
    panel.setAttribute("aria-label", "아티팩트 패널");
    panel.innerHTML =
      '<button type="button" class="jn-artifact-resizer" role="separator" aria-orientation="vertical" ' +
      'aria-label="아티팩트 패널 너비 조절" aria-valuemin="' + MIN_PCT + '" aria-valuemax="' + MAX_PCT +
      '" aria-valuenow="' + DEFAULT_PCT + '"></button>' +
      '<div class="jn-artifact-head"><div class="jn-artifact-title" id="jnArtifactTitle"></div>' +
      '<span class="jn-artifact-kind"></span>' +
      '<button type="button" class="jn-artifact-close" aria-label="아티팩트 패널 닫기">' +
      '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>' +
      "</button></div>" +
      '<div class="jn-artifact-body" tabindex="0" aria-labelledby="jnArtifactTitle"></div>';
    var app = document.querySelector(".jn-app") || document.body;
    app.appendChild(panel);
    resizer = panel.querySelector(".jn-artifact-resizer");
    titleEl = panel.querySelector(".jn-artifact-title");
    kindEl = panel.querySelector(".jn-artifact-kind");
    bodyEl = panel.querySelector(".jn-artifact-body");
    closeBtn = panel.querySelector(".jn-artifact-close");
    closeBtn.addEventListener("click", close);
    bodyEl.addEventListener("click", function (e) {
      var btn = e.target.closest(".jn-code-copy");
      if (!btn) return;
      var code = btn.closest(".jn-code").querySelector("code");
      var text = code ? code.innerText : "";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          btn.textContent = "복사됨";
          setTimeout(function () { btn.textContent = "복사"; }, 1600);
        });
      }
    });
    resizer.addEventListener("keydown", function (e) {
      var cur = parseFloat(resizer.getAttribute("aria-valuenow")) || DEFAULT_PCT;
      var step = e.shiftKey ? 5 : 1, next = null;
      if (e.key === "ArrowLeft" || e.key === "ArrowDown") next = cur + step;   /* 왼쪽으로 끌면 패널이 넓어진다 */
      else if (e.key === "ArrowRight" || e.key === "ArrowUp") next = cur - step;
      else if (e.key === "Home") next = MAX_PCT;
      else if (e.key === "End") next = MIN_PCT;
      if (next !== null) { e.preventDefault(); setPct(next); }
    });
    resizer.addEventListener("pointerdown", function (e) {
      if (window.matchMedia("(max-width:767px)").matches) return;
      e.preventDefault();
      resizer.setPointerCapture(e.pointerId);
      var move = function (ev) {
        var app2 = document.querySelector(".jn-app");
        var w = app2 ? app2.clientWidth : window.innerWidth;
        setPct(((w - ev.clientX) / w) * 100);
      };
      var up = function () {
        resizer.removeEventListener("pointermove", move);
        resizer.removeEventListener("pointerup", up);
        resizer.removeEventListener("pointercancel", up);
      };
      resizer.addEventListener("pointermove", move);
      resizer.addEventListener("pointerup", up);
      resizer.addEventListener("pointercancel", up);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && panel && !panel.hidden) close();
    });
  }
  function open(opts) {
    opts = opts || {};
    if (!panel) build();
    lastFocus = document.activeElement;
    titleEl.textContent = opts.title || "아티팩트";
    kindEl.textContent = opts.kind || "";
    bodyEl.innerHTML = opts.code != null ? codeBlock(opts.code, opts.lang) : (opts.html || "");
    panel.hidden = false;
    setPct(parseFloat(resizer.getAttribute("aria-valuenow")) || DEFAULT_PCT);
    closeBtn.focus();
  }
  function close() {
    if (!panel) return;
    panel.hidden = true;
    if (lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
  }
  window.JakeArtifact = { open: open, close: close };
})();
