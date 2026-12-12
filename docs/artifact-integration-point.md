# JakeArtifact.open 통합 지점 — 라이브 렌더 경로 실측

- 대상 원본: `measurements/raw/index.html` (10,990B), `measurements/raw/dist_astra.min.js_v_202612120233` (53,955B), F9 패치 `patches/2026-12-12-f9-artifact-split.js`
- 방법: minified JS를 함수 단위로 역추적. 아래 오프셋은 minified 파일 내 바이트 위치(근거 추적용). 브라우저 렌더 실행은 하지 않음 — 코드 경로 실측 + 삽입안 제시.
- 용어: **실측** = 원본 코드에서 직접 확인, **제안** = 아직 적용 안 된 삽입 코드.

## 결론 1줄

> **통합 지점은 라이브 JS의 `ae(t)` 함수 마지막 줄이다: 기존 `O((a?"SVG":"HTML")+" 미리보기", i)`(모달 열기)를 `window.JakeArtifact ? JakeArtifact.open({title:(a?"SVG":"HTML")+" 미리보기", kind:n, html:i}) : O(...)`로 바꾸면, 이미 존재하는 코드블록 "미리보기" 버튼 클릭이 그대로 아티팩트 스플릿 패널을 연다.**

이유: 미리보기 버튼 생성·클릭 바인딩·원본 코드 보관(`Q` 레지스트리)·iframe srcdoc 조립이 라이브에 이미 전부 있고, 마지막 표시 단계만 모달(`O`)이다. 표시 단계 1곳만 교체하면 렌더 경로를 깨지 않는다.

## 실측: 메시지 렌더 경로 (minified 함수명 → 역할)

| 함수 | 오프셋 | 역할 (실측) |
|---|---|---|
| `R(t)` | 14401 | think/body 분리 |
| `J(t)` | ~12659 | 마크다운 진입: ``` 코드펜스를 분리해 코드블록은 `Ht`, 나머지는 `tt` |
| `tt(t)` | ~11000 | 블록 마크다운: 제목·인용·**표**·리스트·수식. 표는 `<table><thead>…` 맨몸 HTML로 방출(래퍼·버튼·레지스트리 없음) |
| `D(t)` | ~9900 | 인라인 마크다운: 링크·강조·인라인 코드·수식. 원본 HTML 태그는 제거 후 이스케이프 |
| `Ht(code, lang)` | ~9292 | 코드블록 렌더. `Q.push({code, lang})`로 원본 보관 후 인덱스를 버튼에 박음. lang이 `html/svg/xml/markup/chart`이거나 코드가 `<(!doctype\|html\|svg\|div\|section\|table\|canvas)`로 시작하면 `<button data-code-preview="인덱스" aria-label="아티팩트 미리보기">미리보기</button>` 생성, 복사 버튼은 항상 생성 |
| `Rt(code, lang)` | ~7700 | 자체 정규식 신택스 하이라이트(js/py/json/html/css/sh/sql) |
| `Zt(turn, i)` | ~21282 | 완료 턴 렌더: 유저 버블 + `J(body)` + 액션바 `$t()` + 토큰 메타 |
| `Kt(i)` / `rt()` | ~23500 / ~24707 | 라이브(스트리밍) 턴 렌더 / 갱신. 둘 다 `J(body)` 후 `it(root)` 바인딩 |
| `N()` | ~23200 | 스레드 전체 렌더: `turns.forEach(Zt)` → `#view.innerHTML` → `it(view)` |
| `$t()` | ~15436 | 답변 액션바 생성: `data-act=copy/retry/up/down` 4버튼 (아티팩트 버튼 없음) |
| `it(root)` | ~24682 | 이벤트 바인더: `[data-code-copy]`→`mt(Q[i].code)`, **`[data-code-preview]`→`ae(Q[i])`**, `[data-act]`→복사/재생성/피드백 |
| `ae(t)` | ~37200 | **미리보기 표시**: `{code, lang}`를 받아 SVG면 div에 원본 삽입, 아니면 `<iframe sandbox="allow-scripts allow-popups allow-forms" referrerpolicy="no-referrer" srcdoc="이스케이프된 코드">` 조립 후 `O(title, html)` 모달 오픈 |
| `O(title, html)` / `F()` | ~36924 | 모달 열기/닫기 (`#modalBody.innerHTML = html`) |
| `l(s)` | 4174 | HTML 이스케이퍼 (`&<>"'`) — srcdoc 속성 이스케이프에 사용 중 |
| `Q` | 7622 | 코드 레지스트리 배열 `Q=[]`. 렌더할 때마다 push만 하고 비우지 않음(스트리밍 재렌더 시 계속 누적 — 기존 동작, 이번 통합과 무관) |

정정 사항: 이전 재측정(F9 "아티팩트 0건")은 리터럴 grep 기준이었다. 실제로는 aria-label "아티팩트 미리보기"가 유니코드 이스케이프(`\uC544\uD2F0\uD329\uD2B8`)로 존재하고, **미리보기 기능 자체는 모달 방식으로 이미 동작 중**이다. 없는 것은 스플릿 패널 표시 방식뿐이다.

## F9 패치 API 시그니처 (실측)

```js
window.JakeArtifact = { open, close };
// open({title, kind, html})            → bodyEl.innerHTML = html
// open({title, kind:'code', code, lang}) → 줄번호+복사 코드블록 (window.JakeShiki 훅 있으면 사용)
```

- 패널은 첫 `open` 시 `.jn-app`에 append → `.jn-main`의 형제(aside·main 뒤 마지막 자식). 데스크톱 flex 행에서 42%(min 320px) 차지, 모바일(≤767px) fixed inset-0 z-50 풀시트 + safe-area 패딩.
- 주의: `html` 경로는 `innerHTML` 직접 삽입이라 **신뢰 안 된 HTML을 그대로 넘기면 안 된다**. 라이브 `ae`가 이미 iframe sandbox + srcdoc 이스케이프로 감싸므로, 그 문자열 `i`를 그대로 넘기는 것이 안전 조건이다.

## 후보 우선순위와 삽입 스니펫 (제안)

### 1순위 — 코드블록 미리보기: `ae(t)` 표시 단계 교체 (최소 패치, 즉시 동작)

기존 (minified 원문, 오프셋 ~37200):

```js
function ae(t){if(!!t){var e=t.code,n=t.lang,a=/^<svg/i.test(e.trim())||n==="svg",
i=a?'<div style="display:grid;place-items:center;padding:10px;background:#0b0e15;border-radius:10px;border:1px solid rgba(255,255,255,.07)">'+e+"</div>"
:'<iframe sandbox="allow-scripts allow-popups allow-forms" referrerpolicy="no-referrer" srcdoc="'+l(e)+'"></iframe>';
O((a?"SVG":"HTML")+" \uBBF8\uB9AC\uBCF4\uAE30",i)}}
```

교체안 (마지막 `O(...)` 한 곳만):

```js
function ae(t){if(!!t){var e=t.code,n=t.lang,a=/^<svg/i.test(e.trim())||n==="svg",
i=a?'<div style="display:grid;place-items:center;padding:10px;background:#0b0e15;border-radius:10px;border:1px solid rgba(255,255,255,.07)">'+e+"</div>"
:'<iframe sandbox="allow-scripts allow-popups allow-forms" referrerpolicy="no-referrer" srcdoc="'+l(e)+'"></iframe>';
var title=(a?"SVG":"HTML")+" \uBBF8\uB9AC\uBCF4\uAE30";
if(window.JakeArtifact&&JakeArtifact.open)JakeArtifact.open({title:title,kind:n,html:i});
else O(title,i)}}
```

- F9 JS 로드 순서 무관: 클릭 시점에 `window.JakeArtifact`를 확인하므로 astra보다 늦게 로드돼도 되고, 없으면 기존 모달로 폴백.
- iframe 높이: F9 `.jn-artifact-body` 안에서 iframe 기본 높이(150px)가 될 수 있다. 패널용 CSS 1줄 추가 권장(제안): `.jn-artifact-body iframe{width:100%;height:100%;min-height:60dvh;border:0}`.
- SVG 분기는 원본 SVG를 innerHTML로 넣는 기존 동작 그대로다. 더 안전하게 하려면 SVG도 iframe srcdoc 경로로 통일(제안, 동작 변경이라 별도 결정).
- `chart` lang은 현재도 iframe srcdoc에 코드 원문이 들어간다(차트 렌더러 없음). 통합해도 동일.

### 2순위 — 표·리포트: `tt` 표 방출부에 버튼+레지스트리 추가

현재 `tt`의 표 분기는 `<table>…</table>`만 push한다. `Ht`와 같은 패턴으로 감싸면 된다(제안, deminified 표기):

```js
// tt() 표 분기에서 tableHtml 조립 후:
var idx = Q.push({code: tableHtml, lang: "table"}) - 1;
n.push('<div class="jn-tablewrap"><div class="jn-code-h"><span class="jn-lang">표</span><span class="sp"></span>' +
  '<button class="jn-cbtn" type="button" data-table-artifact="' + idx + '" aria-label="표를 아티팩트 패널로 열기">패널로 보기</button></div>' +
  tableHtml + '</div>');
```

```js
// it(root) 바인더에 추가:
x("[data-table-artifact]", t).forEach(function (e) {
  e.onclick = function () {
    var item = Q[+e.getAttribute("data-table-artifact")];
    if (item && window.JakeArtifact) JakeArtifact.open({title: "표", kind: "table", html: item.code});
  };
});
```

- 표 HTML은 `D()`를 거친 셀만으로 조립돼 원본 태그가 제거된 상태라 innerHTML 삽입 위험이 코드 원문보다 낮다. 그래도 패널 CSS에 표 가로스크롤 래퍼(`.jn-artifact-body table{display:block;overflow-x:auto}`) 권장.
- 리포트(긴 답변 전체)는 표와 달리 원본 마크다운이 필요하므로 3순위 액션바에서 처리.

### 3순위 — 액션바 아티팩트 버튼: `$t()` + `it()` `data-act` 확장

`$t()`는 인자가 없어 턴 내용을 모른다. 버튼만 추가하고 클릭 시 DOM에서 찾는 방식이 최소 변경이다(제안):

```js
// $t() 반환 문자열에 버튼 1개 추가 (up/down 뒤):
'<button type="button" data-act="artifact" aria-label="아티팩트 패널로 열기" title="패널로 보기">' + u.eye + '</button>'
```

```js
// it()의 [data-act] 핸들러에 분기 추가:
if (n === "artifact") {
  var turn = e.closest("[data-assistant-turn]");
  var previewBtn = turn && turn.querySelector("[data-code-preview]");
  if (previewBtn) return previewBtn.click();          // 1순위 경로 재사용
  var table = turn && turn.querySelector("table");
  if (table && window.JakeArtifact)
    return JakeArtifact.open({title: "표", kind: "table", html: table.outerHTML});
  return m("패널로 열 내용이 없어요");
}
```

- `u.eye` 아이콘은 이미 존재. 액션바 버튼이 5개가 되므로 F3 대비·F11 44px 패치와 함께 적용할 것.
- 답변 전체를 패널에 여는 변형은 `open({title:"답변", kind:"report", html: turn.querySelector(".space-y-4").innerHTML})` 가능하나, 렌더된 DOM 복제라 코드 버튼 인덱스(`data-code-preview`)가 패널 안에서 동작하지 않는다. 표·코드 우선 방식을 권장.

## 적용 순서 제안

1. 1순위 `ae` 교체 + iframe 높이 CSS 1줄 → 기존 미리보기 버튼이 곧바로 스플릿 패널로 동작 (데스크톱 42%, 모바일 풀시트).
2. 2순위 표 버튼 → 표·리포트 요구 충족.
3. 3순위 액션바 버튼 → 진입점 노출. F10 헤더 액션 보강과 묶어도 됨.

## 미검증

- 실제 클릭 동작·패널 열림·iframe 높이·모바일 풀시트는 브라우저 렌더로 확인하지 않음(코드 경로 실측까지). 적용 후 1440x900·390x844에서 미리보기 버튼 클릭 1회로 검증 필요.
- `Q` 레지스트리 무한 누적은 기존 동작이라 이번 통합에서 건드리지 않음. 스트리밍 중 `rt()`가 재렌더할 때마다 코드블록이 다시 push되므로, 오래 스트리밍하면 인덱스만 늘어남(동작 오류 아님).
