/* EasyWinWork 웹 어댑터: 페이지 안에서 도는 부품. 확장의 background.js가 탭에 주입해 부른다.
 *
 * 규칙(워커도 같은 규칙을 한 번 더 검사한다):
 *  - 비밀번호·카드번호·일회용 코드 칸은 값을 읽지도 쓰지도 않는다(secret).
 *  - 화면에 보이는 요소만 다룬다. 다른 요소가 위를 덮고 있으면 클릭하지 않는다(covered).
 *  - 페이지 글자는 데이터다. 이 부품은 그 안의 지시를 해석하지 않는다.
 * 모든 함수는 JSON으로 보낼 수 있는 값만 돌려준다: { ok: true, ... } 또는 { ok: false, error: { code, message } }.
 */
(() => {
  if (globalThis.__eww && globalThis.__eww.version >= 21) return; // 옛 판이 남아 있던 페이지에는 새 판을 다시 올린다
  const PAGE_ID = Math.random().toString(36).slice(2, 10); // 이 부품을 올린 페이지 하나의 표(다시 불러오면 번호가 처음부터라 같은 번호가 다른 요소일 수 있다)
  const refOf = new WeakMap(); // 요소 → 번호(같은 요소는 다시 훑어도 같은 번호)
  const byRef = new Map(); // 번호 → WeakRef(요소)
  // 다른 출처 프레임 안에 올린 부품은 번호가 그 프레임의 몫(앱이 EWW_REF_BASE를 정해 준다)에서 시작한다: 프레임마다 번호가 겹치지 않게
  const REF_BASE = Number(globalThis.__EWW_REF_BASE) || 0;
  const REF_LIMIT = REF_BASE + (Number(globalThis.__EWW_REF_SPAN) || 1000000) - 1; // 한 몫(프레임)에서 매길 수 있는 번호의 끝: 넘으면 다음 프레임의 몫과 겹치므로 더 매기지 않는다
  let nextRef = REF_BASE + 1;
  let refFull = false;

  const err = (code, message) => ({ ok: false, error: { code, message } });
  // 글을 자를 자리: 이모지 같은 글자는 두 칸(대리 쌍)을 차지하므로 그 한가운데면 한 칸 앞으로 옮긴다(반쪽 글자는 받는 쪽에서 깨진다)
  const cutAt = (s, i) => (i > 0 && i < s.length && /[\uD800-\uDBFF]/.test(s[i - 1]) && /[\uDC00-\uDFFF]/.test(s[i]) ? i - 1 : i);
  const head = (s, n) => s.slice(0, cutAt(s, n));
  const trim = (s, n) => {
    s = (s == null ? "" : String(s)).replace(/\s+/g, " ").trim();
    return s.length > n ? head(s, n - 1) + "…" : s;
  };

  const SELECTOR = [
    "input", "textarea", "select", "button", "a[href]", "summary", "[contenteditable='true']", "[contenteditable='']",
    "[role=button]", "[role=link]", "[role=checkbox]", "[role=radio]", "[role=textbox]", "[role=combobox]",
    "[role=menuitem]", "[role=tab]", "[role=option]", "[role=menuitemcheckbox]", "[role=menuitemradio]", "[role=treeitem]", "[onclick]",
    "[draggable='true']", // 끌어다 놓을 수 있는 카드·항목(web_drag의 출발점)
  ].join(",");
  const SECRET_AC = /password|cc-|one-time-code|credit/i;
  const TEXT_TYPES = new Set(["text", "search", "email", "tel", "url", "number", "date", "datetime-local", "month",
    "week", "time", "", "color", "range"]);

  function visible(el) {
    if (!el || el.nodeType !== 1 || !el.isConnected) return false; // iframe 안 요소는 다른 창의 Element라 instanceof를 쓰지 않는다
    const st = (el.ownerDocument.defaultView || window).getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  // 같은 출처(same-origin) iframe 안까지 훑는다. 다른 출처 iframe은 브라우저가 막아 못 본다(개수만 센다).
  function collectDocs(root, path, ox, oy, depth, acc) {
    acc.docs.push({ doc: root, frame: path, ox, oy });
    if (depth >= 3) return acc;
    let n = 0;
    for (const f of root.querySelectorAll("iframe,frame")) {
      n++;
      let d = null;
      try { d = f.contentDocument; } catch (e) { d = null; }
      if (!d || !d.documentElement) { acc.blocked++; continue; }
      if (!visible(f)) continue;
      const r = f.getBoundingClientRect();
      collectDocs(d, path ? path + "." + n : String(n), ox + r.left, oy + r.top, depth + 1, acc);
    }
    return acc;
  }
  function allDocs() { return collectDocs(document, "", 0, 0, 0, { docs: [], blocked: 0 }); }
  // 열린 shadow DOM 안까지 찾는다(웹 컴포넌트로 만든 화면). 닫힌 것은 브라우저가 막아 볼 수 없다
  function deepAll(root, sel) {
    const out = Array.from(root.querySelectorAll(sel));
    const dig = (r, depth) => {
      if (depth > 4) return;
      let seen = 0;
      for (const h of r.querySelectorAll("*")) {
        if (++seen > 20000) break;
        if (h.shadowRoot) { out.push(...h.shadowRoot.querySelectorAll(sel)); dig(h.shadowRoot, depth + 1); }
      }
    };
    dig(root, 0);
    return out;
  }
  function topAt(doc, x, y) { // 그 자리의 맨 위 요소(shadow DOM 안쪽까지)
    let el = doc.elementFromPoint(x, y);
    for (let i = 0; i < 5 && el && el.shadowRoot; i++) {
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  }
  function frameOffset(el) { // 맨 위 화면 기준 좌표로 바꾸는 이동량
    let ox = 0, oy = 0, w = el.ownerDocument.defaultView;
    while (w && w.frameElement) { // iframe의 테두리·안쪽 여백(clientLeft/Top)만큼 안쪽에서 문서가 시작한다
      const f = w.frameElement, r = f.getBoundingClientRect(); ox += r.left + f.clientLeft; oy += r.top + f.clientTop; w = w.parent;
    }
    return [ox, oy];
  }
  function frameOf(el) { // 몇 번째 iframe 안인지(맨 위 문서면 빈 글자)
    const path = [];
    let w = el.ownerDocument.defaultView;
    while (w && w.frameElement) {
      const sib = Array.from(w.frameElement.ownerDocument.querySelectorAll("iframe,frame"));
      path.unshift(sib.indexOf(w.frameElement) + 1);
      w = w.parent;
    }
    return path.join(".");
  }
  const isRich = (el) => !!el.isContentEditable && el.tagName !== "INPUT" && el.tagName !== "TEXTAREA";

  // 카드·결제 칸 판정(강한 신호만, 2026-12-19): ① autocomplete가 cc-*, ② 이름·id·안내 글·라벨·aria·title이 카드번호·CVC/CVV·보안코드를 뜻하는 말(card number·cardnumber·cc-number·cvc·cvv·
  // security code·카드번호·카드 비밀번호·카드 보안). ③ 카드 유효기간(expir·유효기간·MM/YY)은 **같은 문서에 위 칸이 있을 때만**. 전화번호 나눔 칸·생년·'결제 금액'·'법인카드 메모'·
  // 계약 만료일·메일의 맨 Cc 칸, 칸 길이·inputmode만으로는 판정하지 않는다(업무 양식을 막지 않게).
  const PAY_STRONG = /card[-_ ]?(number|num|no)(?![a-z])|cardnumber|(?<![a-z])cc[-_ ]?(number|num|no)(?![a-z])|cc-(number|num|csc|cvc|cvv)|cvc|cvv|security[-_ ]?code|카드\s*번호|카드\s*비밀번호|카드\s*보안|보안\s*코드/i;
  const PAY_EXP = /expir|exp[-_ ]?(date|month|year|mm|yy)|유효\s*기간|mm\s*\/\s*yy/i;
  const CARD_SHAPE = /^\s*([0-9•*xX]{4}[\s-]){3}[0-9•*xX]{4}\s*$/;
  const PAY_TYPES = new Set(["text", "search", "tel", "number", ""]);
  function payText(el) {
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/(^|\s)cc-/.test(ac)) return { ac: true, hay: "" };
    let lab = "";
    try { lab = el.labels && el.labels.length ? Array.from(el.labels).map((l) => l.textContent).join(" ") : ""; } catch (e) { /* 무시 */ }
    const lb = el.getAttribute("aria-labelledby");
    if (lb) lab += " " + lb.split(/\s+/).map((id) => { const n = el.ownerDocument.getElementById(id); return n ? n.textContent : ""; }).join(" ");
    // 같은 표 행의 머리칸(th) 글, camelCase 이름을 낱말로 쪼갠 것(billingCcNumber → billing Cc Number), 카드 식별자를 단 data-* 값(40자 이하)도 본다
    let th = "";
    try {
      const tr = el.closest("tr");
      if (tr) th = Array.from(tr.querySelectorAll("th")).slice(0, 4).map((h) => (h.textContent || "").trim().slice(0, 40)).join(" ");
    } catch (e) { /* 무시 */ }
    let dat = "";
    try { for (const a of el.attributes) if (a.name.indexOf("data-") === 0 && a.value.length <= 40) dat += " " + a.value; } catch (e) { /* 무시 */ }
    const split = (v) => String(v || "").replace(/([a-z0-9])([A-Z])/g, "$1 $2");
    const ph = el.getAttribute("placeholder") || "";
    const shape = CARD_SHAPE.test(ph) ? " card number" : ""; // '1234 5678 9012 3456' 모양의 안내 글(전화·사업자·주민번호 모양과 다르다)
    return { ac: false, hay: [split(el.getAttribute("name")), split(el.id), ph, el.getAttribute("aria-label"), el.getAttribute("title"), lab, th, split(dat), shape].join(" ") };
  }
  function payStrong(el) { // 강한 신호가 있는 카드 칸
    if (!el || el.tagName !== "INPUT") return false;
    if (!PAY_TYPES.has((el.getAttribute("type") || "text").toLowerCase())) return false;
    const p = payText(el);
    return p.ac || PAY_STRONG.test(p.hay);
  }
  const docPay = new WeakMap();
  function docHasCard(doc) { // 이 문서(열린 shadow 포함)에 강한 신호의 카드 칸이 있나(0.4초 캐시)
    const now = Date.now(), c = docPay.get(doc);
    if (c && now - c.t < 400) return c.v;
    let v = false;
    try { for (const x of deepAll(doc, "input")) if (payStrong(x)) { v = true; break; } } catch (e) { /* 무시 */ }
    docPay.set(doc, { t: now, v });
    return v;
  }
  function payHint(el) {
    if (!el || el.tagName !== "INPUT") return false;
    if (payStrong(el)) return true;
    if (!PAY_TYPES.has((el.getAttribute("type") || "text").toLowerCase())) return false;
    const p = payText(el);
    return PAY_EXP.test(p.hay) && docHasCard(el.ownerDocument);
  }
  // 다른 출처 프레임(앱이 EWW_ISLAND를 켜고 올린 부품)에서: 강한 신호의 카드 칸이 있는 프레임은 결제 프레임이다. 그 프레임의 **모든 하위 문서**(같은 출처 iframe·srcdoc·열린 shadow)를 본다.
  // 그 안의 모든 입력·누르기·끌기를 거절한다. (다른 출처 하위 프레임은 앱이 이 프레임의 결제 여부를 물려준다.)
  let payAt = 0, payVal = false;
  function payFrame() {
    if (!globalThis.__EWW_ISLAND) return false;
    const now = Date.now();
    if (now - payAt < 400) return payVal;
    payAt = now;
    payVal = false;
    try { for (const d of allDocs().docs) if (docHasCard(d.doc)) { payVal = true; break; } } catch (e) { /* 무시 */ }
    return payVal;
  }
  const PAY_MSG = "다른 사이트의 결제 화면(카드 정보 칸이 있는 프레임)이라 읽고 쓰지 않습니다. 사용자가 직접 입력하도록 안내하세요.";
  const payErr = () => err("payment_frame", PAY_MSG);

  function isSecret(el) {
    if (el.tagName === "INPUT") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "password") return true;
    }
    const ac = el.getAttribute && el.getAttribute("autocomplete");
    if (ac && SECRET_AC.test(ac)) return true;
    if (payHint(el)) return true; // 카드 칸(강한 신호: autocomplete cc-*, 카드번호·CVC 같은 이름·안내 글)
    // 글자를 ●처럼 가려 보이게 만든 칸(CSS -webkit-text-security): 브라우저가 확실히 알려 주는 것만 본다(이름으로 짐작하지 않음)
    try {
      const cs = getComputedStyle(el);
      const sec = cs.getPropertyValue("-webkit-text-security") || cs.webkitTextSecurity || "";
      if (sec && sec !== "none") return true;
    } catch (e) { /* 스타일을 못 읽으면 다른 판별에 맡긴다 */ }
    return false;
  }

  function kindOf(el) {
    const tag = el.tagName;
    if (edKind.has(el)) return "edit"; // 블록마다·숨은 입력칸 편집기의 보이는 영역(5차 G25)
    if (tag === "INPUT") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "password") return "password";
      if (t === "checkbox") return "checkbox";
      if (t === "radio") return "radio";
      if (t === "file") return "file";
      if (["submit", "button", "reset", "image"].includes(t)) return "button";
      if (t === "hidden") return "hidden";
      return "edit";
    }
    if (tag === "TEXTAREA") return "edit";
    if (tag === "SELECT") return "select";
    if (tag === "BUTTON" || el.getAttribute("role") === "button" || tag === "SUMMARY") return "button";
    if (tag === "A" || el.getAttribute("role") === "link") return "link";
    const role = el.getAttribute("role");
    if (role === "checkbox" || role === "radio") return role;
    if (role === "textbox" || role === "combobox" || el.isContentEditable) return "edit";
    return "button";
  }

  function labelOf(el) {
    const aria = el.getAttribute("aria-label");
    if (aria) return trim(aria, 80);
    const lb = el.getAttribute("aria-labelledby");
    if (lb) {
      const t = lb.split(/\s+/).map((id) => el.ownerDocument.getElementById(id)).filter(Boolean).map((n) => n.textContent).join(" ");
      if (t.trim()) return trim(t, 80);
    }
    if (el.labels && el.labels.length) return trim(el.labels[0].textContent, 80);
    const k = kindOf(el);
    if (k === "button" || k === "link") {
      const v = el.tagName === "INPUT" ? el.value : el.textContent;
      if (v && v.trim()) return trim(v, 80);
    }
    return trim(el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("alt") ||
      el.getAttribute("name") || el.id || "", 80);
  }

  function ensureRef(el) {
    let n = refOf.get(el);
    if (!n) {
      if (nextRef > REF_LIMIT) { refFull = true; return 0; }
      n = nextRef++;
      refOf.set(el, n);
      byRef.set(n, new WeakRef(el));
    }
    return n;
  }

  function lookup(ref) {
    const w = byRef.get(Number(ref));
    const el = w && w.deref();
    if (!el || !el.isConnected) return null;
    return el;
  }

  // 검색만 하는 폼인가: GET 방식이고, 검색 역할(role=search)이거나 검색 입력칸(type=search)이 있고, 비밀번호·파일 칸이 없는 것
  function isSearchForm(el) {
    const f = el.form;
    if (!f || (f.getAttribute("method") || "get").toLowerCase() !== "get") return false;
    if ((el.getAttribute("formmethod") || "get").toLowerCase() !== "get" || el.getAttribute("formaction")) return false;
    if (f.querySelector("input[type=password],input[type=file],textarea")) return false;
    return !!(f.closest("[role=search]") || f.querySelector("input[type=search]"));
  }

  function describe(el) {
    const k = kindOf(el);
    const r = el.getBoundingClientRect();
    const [ox, oy] = frameOffset(el);
    const d = { ref: ensureRef(el), kind: k, tag: el.tagName.toLowerCase(), label: labelOf(el),
      rect: [Math.round(r.left + ox), Math.round(r.top + oy), Math.round(r.width), Math.round(r.height)] };
    const fr = frameOf(el);
    if (fr) d.frame = fr;
    if (isRich(el)) d.rich = true;
    else if (edKind.has(el)) { // 보이는 영역과 입력을 받는 곳이 다른 편집기: 숨은 입력칸이면 넣어 봐야 아는 것이라 'maybe'
      const ek = edKind.get(el);
      d.rich = ek === "per-block" ? true : "maybe";
      d.editor = ek;
      if (!d.label) { const x = ek === "per-block" ? ceIn(el, false) : receiverIn(el); if (x) d.label = labelOf(x); }
    }
    const name = el.getAttribute("name");
    if (name) d.name = trim(name, 40);
    if (el.disabled || el.getAttribute("aria-disabled") === "true") d.disabled = true;
    if (el.draggable === true && el.getAttribute("draggable") === "true") d.draggable = true;
    if (el.readOnly) d.readonly = true;
    if (el.required) d.required = true;
    const secret = isSecret(el);
    if (secret) d.secret = true;
    if (k === "edit" && !secret) d.value = trim(edKind.has(el) ? visText(el) : el.isContentEditable && el.tagName !== "INPUT" && el.tagName !== "TEXTAREA" ? el.textContent : el.value, 200);
    if (k === "checkbox" || k === "radio") d.checked = !!(el.checked || el.getAttribute("aria-checked") === "true");
    if (k === "select") {
      const opts = Array.from(el.options || []);
      d.options = opts.slice(0, 40).map((o) => ({ value: trim(o.value, 40), label: trim(o.label || o.textContent, 60), selected: o.selected }));
      if (opts.length > 40) d.options_truncated = opts.length;
      const sel = el.selectedOptions && el.selectedOptions[0];
      d.value = sel ? trim(sel.label || sel.textContent, 60) : "";
    }
    if (k === "button" && el.tagName === "INPUT") d.submit = (el.getAttribute("type") || "").toLowerCase() === "submit";
    if (k === "button" && el.tagName === "BUTTON") d.submit = (el.getAttribute("type") || "submit").toLowerCase() === "submit" && !!el.form;
    if ((d.submit || k === "edit") && isSearchForm(el)) d.search = true;
    if (k === "link") {
      try { const u = new URL(el.href, el.ownerDocument.location.href); d.href = trim(u.origin + u.pathname, 120); } catch (e) { /* 무시 */ }
    }
    if (k === "file") {
      if (el.multiple) d.multiple = true;
      if (!visible(el)) d.hidden = true;
      d.value = Array.from(el.files || []).slice(0, 5).map((f) => f.name).join(", ");
    }
    return d;
  }

  function snapshot(args = {}) {
    const limit = Math.max(1, Math.min(300, Number(args.limit) || 120));
    const q = trim(args.query || "", 60).toLowerCase();
    const out = [];
    let total = 0;
    const found = allDocs();
    for (const { doc } of found.docs) {
      const list = deepAll(doc, SELECTOR);
      if (doc.designMode === "on" && doc.body) list.push(doc.body); // 본문 전체가 편집 영역인 iframe 편집기
      const swap = editorSwaps(list), shownEls = new Set(); // 숨은 입력칸·블록마다 글쓰기 칸 대신 편집기 하나로 보인다(5차 G25)
      for (const el0 of list) {
        const el = swap.get(el0) || el0;
        if (shownEls.has(el)) continue;
        shownEls.add(el);
        // 파일 칸은 숨겨 두고 꾸민 단추로 여는 사이트가 많다: 숨겨져 있어도 목록에 넣는다(web_upload의 대상)
        if (!visible(el) && !(el.tagName === "INPUT" && (el.type || "").toLowerCase() === "file" && !el.disabled)) continue;
        if (kindOf(el) === "hidden") continue;
        const d = describe(el);
        if (!d.ref) continue; // 번호가 다 찼다(refFull)
        if (q && !(d.label + " " + (d.name || "") + " " + (d.value || "")).toLowerCase().includes(q)) continue;
        total++;
        if (out.length < limit) out.push(d);
      }
    }
    // doc: 이 문서의 시작 시각(문서마다 다름). 번호는 문서마다 1부터 다시 매겨지므로 워커가 '다른 문서가 됐는지'를 이것으로 본다
    const res = { ok: true, url: location.href, doc: performance.timeOrigin, title: trim(document.title, 120), elements: out, total,
      truncated: total > out.length, scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight },
      note: "같은 출처 iframe 안의 요소는 frame 값(예: 1, 1.2)과 함께 나옵니다. 닫힌 shadow DOM 안은 보이지 않습니다." };
    if (found.blocked) {
      res.blocked_frames = found.blocked;
      res.note += " 다른 출처 iframe " + found.blocked + "개는 브라우저가 막아 읽을 수 없습니다.";
    }
    if (refFull) res.note += " 이 문서는 요소 번호가 다 찼습니다. 새로 생긴 요소는 번호를 받지 못했으니 탭을 다시 불러온 뒤 읽으세요.";
    if (payFrame()) { // 결제 프레임: 입력칸의 값은 싣지 않고 조작은 모두 거절한다
      res.pay_frame = true;
      res.note += " 이 프레임은 결제(카드 정보) 화면이라 읽고 쓰지 않습니다. 사용자가 직접 입력하도록 안내하세요.";
      for (const d of out) if (d.value !== undefined && d.kind !== "select") delete d.value;
    }
    const nt = notices(found.docs);
    res.notices = nt.map((x) => x[1]);
    res.notice_ids = nt.map((x) => x[0]); // 같은 글이라도 새로 생긴 요소면 새 알림으로 보게(5차 G17 검토)
    res.page = PAGE_ID; // 부품이 다시 올라가면(확장 다시 불러오기) 같은 문서에서도 번호가 1부터: 워커가 다른 목록으로 본다
    return res;
  }

  // 알림성 글(5차 G17): 대화상자·토스트·오류 문구처럼 동작 뒤에 떠서 결과를 알려 주는 짧은 글. 워커가 동작 전후를 견줘 새로 생긴 것만 알린다.
  // 빠르게: shadow DOM 안은 보지 않는다. 긴 글(큰 대화상자)은 앞부분만. 입력칸의 값은 innerText에 들지 않는다(비밀번호 칸 값도)
  const NOTICE_SEL = "[role=alert],[role=status],[role=alertdialog],[role=dialog],dialog[open],[aria-live=assertive],[aria-live=polite]," +
    "[class*=toast],[class*=Toast],[class*=snackbar],[class*=Snackbar],[class*=notification],[class*=alert],[class*=error-message],[class*=errorMessage]";
  const noticeOf = new WeakMap(); // 알림 요소 → 표(같은 요소는 다시 훑어도 같은 표)
  let nextNotice = 1;
  function notices(docs) { // [[표, 글], ...] 문서 순서로 16개까지
    const out = [];
    for (const { doc } of docs) {
      for (const el of doc.querySelectorAll(NOTICE_SEL)) {
        if (out.length >= 16) return out;
        if (el.parentElement && el.parentElement.closest(NOTICE_SEL)) continue; // 바깥 것만(안쪽 글은 바깥 글에 들어 있다)
        if (!visible(el)) continue;
        const t = trim(el.innerText || el.textContent || "", 120);
        if (!t) continue;
        if (!noticeOf.has(el)) noticeOf.set(el, nextNotice++);
        out.push([noticeOf.get(el), t]);
      }
    }
    return out;
  }

  function text(args = {}) {
    const max = Math.max(100, Math.min(8000, Number(args.max) || 4000));
    let offset = Math.max(0, Number(args.offset) || 0);
    let el = document.body;
    if (args.ref != null) {
      el = lookup(args.ref);
      if (!el) return err("stale_ref", "그 번호의 요소가 사라졌습니다. web_snapshot을 다시 부르세요.");
      if (isSecret(el)) return err("secret", "비밀번호 칸은 읽지 않습니다.");
    }
    let full = plainLines(el); // 전체 글자 수를 알려면 먼저 다 모은 뒤 자른다
    let blockedFrames = 0;
    if (args.ref == null) { // 페이지 전체를 읽을 때는 같은 출처 iframe의 글도 붙인다
      const found = allDocs();
      blockedFrames = found.blocked;
      for (const f of found.docs.slice(1)) {
        const t = f.doc.body ? plainLines(f.doc.body) : "";
        if (t) full += (full ? "\n" : "") + "[프레임 " + f.frame + "]\n" + t;
      }
    }
    if (args.raw) return { ok: true, raw: full.slice(0, 200000), total_chars: full.length }; // 다른 출처 프레임의 글을 앱이 모아 바깥 페이지 글에 붙일 때
    if (args.extra) full += (full ? "\n" : "") + String(args.extra); // 앱이 모아 온 다른 출처 프레임 글(앞에 [프레임 x1]이 붙어 있다)
    if (args.has != null) { // 이 글이 있는지만 본다(web_wait): 자르지 않은 페이지 전체에서, 줄바꿈·공백 차이는 보지 않고
      const flat = (x) => String(x).replace(/\s+/g, " ").trim();
      return { ok: true, url: location.href, total_chars: full.length, has: flat(full).includes(flat(args.has)) };
    }
    offset = cutAt(full, offset);
    const shadow = shadowSkipped(el);
    // 이어 읽기에 빠지는 곳이 없게: 줄(블록) 끝에서 끊고, 돌려준 글은 full의 offset~next_offset 그대로다(이어 붙이면 전체와 같다)
    let end = Math.min(full.length, offset + max);
    if (end < full.length) {
      if (full[end] === "\n") end += 1;
      else { const nl = full.lastIndexOf("\n", end - 1); end = nl > offset ? nl + 1 : cutAt(full, end); }
    }
    const res = { ok: true, text: full.slice(offset, end), url: location.href, offset, total_chars: full.length, has_more: end < full.length, next_offset: end };
    if (shadow) res.shadow_skipped = shadow;
    if (blockedFrames) res.blocked_frames = blockedFrames; // 앱이 다른 출처 프레임의 글을 모아 붙이는 데 쓴다
    return res;
  }
  // 블록 사이의 줄바꿈을 남긴 글: 줄 안의 공백은 한 칸으로 줄이고 빈 줄은 뺀다(표의 칸 사이 탭은 남긴다)
  function plainLines(el) {
    return String(hasShadow(el) ? flatText(el) : (el.innerText || el.textContent || "")).split(/\r?\n/)
      .map((ln) => ln.replace(/[  \f\v]+/g, " ").replace(/ ?\t ?/g, "\t").replace(/^[ \t]+|[ \t]+$/g, "")).filter(Boolean).join("\n");
  }

  function need(args, kinds) {
    if (payFrame()) return { e: payErr() };
    const el = lookup(args.ref);
    if (!el) return { e: err("stale_ref", "그 번호의 요소가 사라졌거나 번호가 틀렸습니다. web_snapshot을 다시 부르세요.") };
    if (!visible(el)) return { e: err("not_visible", "화면에 보이지 않는 요소입니다.") };
    const k = kindOf(el);
    if (isSecret(el)) return { e: err("secret", "비밀번호·카드번호 칸은 읽지도 쓰지도 않습니다.") };
    if (kinds && !kinds.includes(k)) return { e: err("wrong_kind", "이 요소는 '" + k + "' 종류라 이 동작을 할 수 없습니다(가능: " + kinds.join(", ") + ").") };
    if (el.disabled) return { e: err("disabled", "비활성 요소입니다.") };
    return { el, k };
  }

  function fire(el, type, extra) {
    el.dispatchEvent(new Event(type, Object.assign({ bubbles: true, cancelable: true }, extra || {})));
  }

  function fill(args) {
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const el = n.el;
    if (el.readOnly) return err("readonly", "읽기 전용 칸입니다.");
    // 글 편집기(블록이 여럿인 서식 편집기, 숨은 입력칸·블록마다 편집기)는 값 쓰기로 통째로 지우지 않는다(5차 G25 검토 3). 한 줄짜리 작은 편집 칸(채팅 입력 등)은 그대로
    if (edKind.has(el) || (isRich(el) && ((el.parentElement && el.parentElement.isContentEditable)
      || el.querySelector("h1,h2,h3,h4,h5,h6,ul,ol,table,pre,blockquote,img,figure,hr,iframe") || units(el).length >= 2)))
      return err("rich_editor", "글 편집기입니다. web_insert_rich를 쓰세요(값 쓰기는 편집기 내용을 통째로 지웁니다). 아무것도 바꾸지 않았습니다.");
    const t = String(args.text == null ? "" : args.text);
    if (/[\r\n]/.test(t) && el.tagName !== "TEXTAREA") return err("newline", "줄바꿈은 넣을 수 없습니다(web_press enter 사용).");
    el.scrollIntoView({ block: "center", inline: "nearest" });
    el.focus();
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
      const W = el.ownerDocument.defaultView || window;
      const proto = el.tagName === "INPUT" ? W.HTMLInputElement.prototype : W.HTMLTextAreaElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value").set; // 프레임워크(React 등)가 가로챈 값 설정을 피한다
      setter.call(el, t);
      el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: t }));
      fire(el, "change");
      return { ok: true, value: trim(el.value, 400), verified: el.value === t };
    }
    el.textContent = t; // contenteditable
    el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: t }));
    return { ok: true, value: trim(el.textContent, 400), verified: el.textContent === t };
  }

  function select(args) {
    const n = need(args, ["select"]);
    if (n.e) return n.e;
    const el = n.el;
    const want = String(args.option == null ? "" : args.option).trim();
    const opts = Array.from(el.options);
    let hit = opts.filter((o) => o.value === want || (o.label || o.textContent).trim() === want);
    if (hit.length === 0) {
      const lw = want.toLowerCase();
      hit = opts.filter((o) => (o.label || o.textContent).trim().toLowerCase().includes(lw));
    }
    if (hit.length !== 1) {
      return err(hit.length ? "ambiguous" : "no_option", (hit.length ? "여러 항목이 맞습니다: " : "그런 항목이 없습니다. 가능한 항목: ") +
        (hit.length ? hit : opts).slice(0, 12).map((o) => trim(o.label || o.textContent, 40)).join(" | "));
    }
    el.value = hit[0].value;
    fire(el, "input");
    fire(el, "change");
    const sel = el.selectedOptions[0];
    return { ok: true, value: trim(sel.label || sel.textContent, 60), verified: sel === hit[0] };
  }

  function check(args) {
    const n = need(args, ["checkbox", "radio"]);
    if (n.e) return n.e;
    const el = n.el;
    const want = args.checked !== false;
    const cur = () => !!(el.checked || el.getAttribute("aria-checked") === "true");
    if (cur() !== want) el.click();
    return { ok: true, checked: cur(), verified: cur() === want };
  }

  function click(args) {
    const n = need(args, ["button", "link", "checkbox", "radio", "edit", "select", "file"]);
    if (n.e) return n.e;
    const el = n.el;
    if (n.k === "file") return err("file_dialog", "파일 선택 창은 열지 않습니다. 파일은 web_upload로 고릅니다.");
    el.scrollIntoView({ block: "center", inline: "nearest" });
    const r = el.getBoundingClientRect();
    const top = topAt(el.ownerDocument, r.left + r.width / 2, r.top + r.height / 2);
    if (!top || !(top === el || el.contains(top) || top.contains(el))) {
      return err("covered", "다른 요소(팝업·가림막 등)가 그 위를 덮고 있어 클릭하지 않았습니다.");
    }
    const before = location.href;
    el.click();
    return { ok: true, clicked: true, url_before: before };
  }

  const KEY_CODE = { Enter: 13, Escape: 27, Tab: 9, ArrowDown: 40, ArrowUp: 38, ArrowLeft: 37, ArrowRight: 39, Backspace: 8, Delete: 46, " ": 32,
    Home: 36, End: 35, PageUp: 33, PageDown: 34, Insert: 45, Space: 32 };
  function parseKey(spec) { // "Ctrl+Shift+ArrowLeft" → { key, mods }
    const parts = String(spec || "").split("+").map((x) => x.trim()).filter(Boolean);
    const mods = { ctrlKey: false, shiftKey: false, altKey: false, metaKey: false };
    let key = "";
    for (const p of parts) {
      const l = p.toLowerCase();
      if (l === "ctrl" || l === "control") mods.ctrlKey = true;
      else if (l === "shift") mods.shiftKey = true;
      else if (l === "alt") mods.altKey = true;
      else if (l === "meta" || l === "win" || l === "cmd") mods.metaKey = true;
      else key = p === "Space" ? " " : p;
    }
    if (!key && String(spec).endsWith("+")) key = "+";
    let code = KEY_CODE[key];
    if (code == null && key.length === 1) code = key.toUpperCase().charCodeAt(0);
    if (code == null && /^F([1-9]|1[0-2])$/.test(key)) code = 111 + Number(key.slice(1));
    return { key, code, mods };
  }
  // 지금 글자를 받는 요소: 같은 출처 프레임과 열린 shadow 안까지 따라간다. 다른 출처 프레임이면 그 IFRAME과 cross=true(안이 보이지 않는다)
  function focusLeaf() {
    let a = document.activeElement;
    for (let i = 0; a && i < 16; i++) {
      if (a.shadowRoot && a.shadowRoot.activeElement) { a = a.shadowRoot.activeElement; continue; }
      if (a.tagName === "IFRAME" || a.tagName === "FRAME") {
        let d = null;
        try { d = a.contentDocument; } catch (e) { d = null; }
        if (!d) return { el: a, cross: true };
        a = d.activeElement || d.body;
        continue;
      }
      break;
    }
    return { el: a, cross: false };
  }
  function deepActive() { return focusLeaf().el; }
  function press(args) {
    const { key, code, mods } = parseKey(args.key);
    if (!key || code == null) return err("bad_key", "모르는 키입니다: " + args.key + " (예: Enter, Tab, ArrowDown, Ctrl+A, Shift+ArrowLeft, F2, a)");
    if (payFrame()) return payErr();
    let el = deepActive() || document.body;
    if (args.ref != null) {
      const n = need(args, ["edit", "button", "link", "select", "checkbox", "radio"]);
      if (n.e) return n.e;
      el = n.el;
      el.focus();
    }
    if (isSecret(el)) return err("secret", "비밀번호 칸에는 키를 보내지 않습니다.");
    const init = { key, bubbles: true, cancelable: true, keyCode: code, which: code, ...mods };
    const down = new KeyboardEvent("keydown", init);
    const prevented = !el.dispatchEvent(down);
    el.dispatchEvent(new KeyboardEvent("keyup", init));
    let submitted = false;
    const plain = !mods.ctrlKey && !mods.altKey && !mods.metaKey;
    if (!prevented && key === "Enter" && plain) {
      if (el.form && (el.tagName === "INPUT" || el.tagName === "SELECT")) { el.form.requestSubmit(); submitted = true; }
      else if (el.tagName === "A" || el.tagName === "BUTTON") { el.click(); submitted = true; }
      else if (isRich(el) || el.tagName === "TEXTAREA") { try { el.ownerDocument.execCommand(isRich(el) ? "insertParagraph" : "insertText", false, "\n"); } catch (e) { /* 무시 */ } }
    }
    if (!prevented && key === "Tab" && plain) {
      const all = Array.from(el.ownerDocument.querySelectorAll(SELECTOR)).filter(visible);
      const i = all.indexOf(el);
      const nx = all[(i + 1) % all.length];
      if (nx) nx.focus();
    }
    if (!prevented && mods.ctrlKey && !mods.altKey) { // 흉내 이벤트는 브라우저 기본 동작이 없어 편집 명령으로 대신한다
      const cmd = { a: "selectAll", z: "undo", y: "redo", b: "bold", i: "italic", u: "underline" }[key.toLowerCase()];
      if (cmd) { try { el.ownerDocument.execCommand(cmd); } catch (e) { /* 무시 */ } }
    }
    return { ok: true, pressed: String(args.key), submitted, prevented, simulated: true };
  }

  // 지금 키 입력을 받는 요소(워커가 Enter·Delete 승인 여부를 정한다)
  // ref를 주면 그 요소(숨은 입력칸 편집기면 받는 칸, 블록마다 편집기면 마지막 글쓰기 칸)에 포커스를 두고, **실제로 포커스를 받은 요소**로 답한다
  // (비밀번호 칸 검사가 글을 받는 요소에 대해 되게). in_ref = 그 포커스가 ref 요소 안(또는 그 편집기의 받는 칸)인가. 다른 출처 프레임이면 cross
  function focus_info(args = {}) {
    let want = null;
    if (args.ref != null) {
      const n = need(args, ["edit", "button", "link", "select", "checkbox", "radio"]);
      if (n.e) return n.e;
      const el = n.el, ek = edKind.get(el);
      el.scrollIntoView({ block: "center", inline: "nearest" });
      want = el;
      if (ek === "hidden-input") focusReceiver(el);
      else if (ek === "per-block") {
        const us = units(el);
        let ce = null;
        for (let i = us.length - 1; i >= 0 && !ce; i--) ce = ceIn(us[i], true);
        if (ce) { ce.focus(); const r = ce.ownerDocument.createRange(); r.selectNodeContents(ce); r.collapse(false); const sel = ce.ownerDocument.getSelection(); sel.removeAllRanges(); sel.addRange(r); }
      } else {
        el.focus();
        if (isRich(el) && !el.contains(el.ownerDocument.getSelection().anchorNode)) { // 글쓰기 영역은 끝에 글자 커서를 둔다
          const r = el.ownerDocument.createRange(); r.selectNodeContents(el); r.collapse(false);
          const sel = el.ownerDocument.getSelection(); sel.removeAllRanges(); sel.addRange(r);
        }
      }
    }
    const f = focusLeaf(), el = f.el;
    const inRef = !want ? {} : { in_ref: !f.cross && !!el && (want === el || want.contains(el)
      || (edKind.get(want) === "hidden-input" && isReceiver(el) && faint(el) && !!want.parentElement && want.parentElement.contains(el))) };
    if (f.cross) return { ok: true, tag: "iframe", cross: true, multiline: false, secret: false, ...inRef };
    if (!el || el === document.body) return { ok: true, tag: "body", multiline: false, secret: false, ...inRef };
    const host = isRich(el) ? (el.closest("[contenteditable='true'],[contenteditable='']") || el) : el;
    return { ok: true, tag: el.tagName.toLowerCase(), ref: ensureRef(host), secret: isSecret(el), rich: isRich(el),
      multiline: el.tagName === "TEXTAREA" || isRich(el), search: !!(el.form && isSearchForm(el)), form: !!el.form, ...inRef };
  }

  // 확장 방식의 글자 입력(흉내): 편집 명령으로 넣는다. CDP 방식은 워커가 Input.insertText로 진짜 입력처럼 넣는다
  async function type_sim(args) {
    const el = deepActive();
    if (!el || el === document.body) return err("no_focus", "글자를 받을 칸이 없습니다. ref를 주거나 먼저 칸을 클릭하세요.");
    if (isSecret(el)) return err("secret", "비밀번호 칸에는 입력하지 않습니다.");
    const doc = el.ownerDocument;
    String(args.text || "").split("\n").forEach((ln, i) => {
      if (i) {
        const init = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true };
        if (el.dispatchEvent(new KeyboardEvent("keydown", init))) doc.execCommand(isRich(el) ? "insertParagraph" : "insertText", false, "\n");
        el.dispatchEvent(new KeyboardEvent("keyup", init));
      }
      if (ln) doc.execCommand("insertText", false, ln);
    });
    await sleep(60);
    return { ok: true, typed: String(args.text || "").length, simulated: true };
  }

  // 좌표(화면 CSS 픽셀)의 요소를 흉내 마우스 이벤트로 누른다(확장 방식). CDP 방식은 워커가 Input.dispatchMouseEvent로 보낸다
  function mouse_sim(args) {
    const x = Number(args.x), y = Number(args.y);
    const el = topAt(document, x, y); // 열린 shadow DOM 안쪽까지(host에서 멈추면 안쪽 비밀번호 칸을 못 알아본다)
    if (!el) return err("nothing_there", "그 위치에 요소가 없습니다.");
    if (isSecret(el)) return err("secret", "비밀번호 칸은 다루지 않습니다.");
    const base = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, view: window }; // composed: shadow 밖의 듣는 곳까지 간다(진짜 클릭처럼)
    const act = String(args.action || "click");
    const fireM = (t, extra) => el.dispatchEvent(new MouseEvent(t, { ...base, ...(extra || {}) }));
    if (act === "hover") { fireM("mousemove"); fireM("mouseover"); }
    else if (act === "right") { fireM("mousedown", { button: 2 }); fireM("mouseup", { button: 2 }); fireM("contextmenu", { button: 2 }); }
    else {
      fireM("mousedown"); fireM("mouseup"); fireM("click", { detail: 1 });
      if (act === "double") { fireM("mousedown", { detail: 2 }); fireM("mouseup", { detail: 2 }); fireM("click", { detail: 2 }); fireM("dblclick", { detail: 2 }); }
    }
    return { ok: true, simulated: true, tag: el.tagName.toLowerCase() };
  }

  // 좌표 동작 앞뒤로 화면이 바뀌었는지 보는 값(주소·스크롤·창 크기)
  function view_info(args = {}) {
    const res = { ok: true, url: location.href, sx: Math.round(scrollX), sy: Math.round(scrollY), w: innerWidth, h: innerHeight, dpr: devicePixelRatio || 1 };
    if (args.x != null) { // 그 위치의 요소(승인 판단용 이름)
      const el = topAt(document, Number(args.x), Number(args.y)); // 열린 shadow DOM 안쪽까지
      if (el) {
        const c = el.closest(SELECTOR) || el;
        res.at = { tag: c.tagName.toLowerCase(), label: labelOf(c) || trim(c.textContent, 60), secret: isSecret(c) || payFrame(), ...(payFrame() ? { pay_frame: true } : {}),
          submit: (c.tagName === "BUTTON" && (c.getAttribute("type") || "submit") === "submit" && !!c.form) || (c.tagName === "INPUT" && (c.getAttribute("type") || "") === "submit") };
      }
    }
    return res;
  }

  // ---- 요소를 지정한 끌어다 놓기(web_drag)의 준비 -------------------------------------------------------
  // 끌 곳(from)과 놓을 곳(to)을 요소 번호(ref) 또는 화면 글자(text, 딱 한 곳일 때만)로 받아, 두 곳의 가운데 좌표(이 문서의 맨 위 화면 기준)와
  // 이름을 돌려준다. 실제 마우스 동작은 앱이 브라우저 입력으로 한다(여기서는 아무것도 누르지 않는다. 화면 스크롤만 한다).
  function textTarget(text) { // 화면에 보이는 글이 text인 요소(가장 안쪽). 정확히 하나일 때만
    const want = String(text == null ? "" : text).replace(/\s+/g, " ").trim().toLowerCase();
    if (!want) return { e: err("bad_args", "찾을 글자가 비었습니다.") };
    const exact = [], part = [];
    let seen = 0;
    for (const { doc } of allDocs().docs) {
      for (const el of deepAll(doc, "*")) {
        if (++seen > 20000) break;
        if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|HEAD|TITLE|META|LINK|HTML|BODY|OPTION)$/.test(el.tagName.toUpperCase())) continue;
        const t = String(el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
        if (!t || t.length > want.length * 3 + 24 || !t.includes(want)) continue;
        if (!visible(el)) continue;
        (t === want ? exact : part).push(el);
      }
    }
    const c0 = exact.length ? exact : part;
    const c = c0.filter((e) => !c0.some((o) => o !== e && e.contains(o))); // 가장 안쪽만
    if (!c.length) return { e: err("not_found", "화면에서 '" + trim(text, 40) + "' 글자가 든 요소를 찾지 못했습니다.") };
    if (c.length > 1) {
      return { e: err("ambiguous", "화면 글자 '" + trim(text, 40) + "'가 " + c.length + "곳에 있습니다(" + c.slice(0, 4).map((e) => e.tagName.toLowerCase() + ":" + trim(e.textContent, 20)).join(", ")
        + "). 요소 번호(ref)로 가리키세요.") };
    }
    return { el: c[0] };
  }
  function dragEnd(ref, text, what) {
    let el = null;
    if (ref != null) {
      el = lookup(ref);
      if (!el) return { e: err("stale_ref", "그 번호의 요소가 사라졌거나 번호가 틀렸습니다. web_snapshot을 다시 부르세요.") };
    } else {
      const r = textTarget(text);
      if (r.e) return r;
      el = r.el;
    }
    if (!visible(el)) return { e: err("not_visible", what + "이(가) 화면에 보이지 않는 요소입니다.") };
    if (hasSecret(el)) return { e: err("secret", "비밀번호·카드번호 칸이거나 그런 칸을 품은 곳이라 끌어다 놓지 않습니다.") };
    if (el.disabled) return { e: err("disabled", what + "이(가) 비활성 요소입니다.") };
    return { el };
  }
  function hasSecret(el) { // 요소 자신이나 안쪽(열린 shadow 포함)에 비밀 칸이 있나
    if (isSecret(el)) return true;
    try {
      let i = 0;
      for (const x of deepAll(el, "input,textarea")) { if (++i > 200) break; if (isSecret(x)) return true; }
    } catch (e) { /* 무시 */ }
    return false;
  }
  // 놓을 곳·끌 곳의 이름들: 위험 글자(삭제·휴지통 등)를 알아보는 재료. 요소 자신(글·이름표·alt·title·id/class 낱말·안쪽 그림의 alt/aria/title)과
  // **모든 조상**(이름표·title·id/class 낱말·자기 글·머리글·aria-labelledby)을 본다. 카드를 '휴지통 칸 안의 다른 카드' 위에 놓아도 칸 이름이 잡히게.
  const DROP_HEAD = "h1,h2,h3,h4,h5,h6,b,strong,legend,header,caption,summary,label,th,[role=heading]";
  const dropTokens = (n) => ((n.getAttribute("id") || "") + " " + (typeof n.className === "string" ? n.className : (n.getAttribute("class") || ""))).replace(/[-_.:]+/g, " ");
  const dropOwnText = (n) => { let t = ""; for (const c of n.childNodes) if (c.nodeType === 3) t += c.nodeValue + " "; return trim(t, 60); };
  const dropParent = (n) => n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
  function dropNames(el) { // {own: 요소 자신·안쪽 아이콘의 이름들, anc: 모든 조상의 이름들(칸·영역 이름: 휴지통 칸 안의 카드가 '휴지통' 위험을 알아보게)}
    const out = [trim(labelOf(el), 80), trim(el.textContent, 120), trim(el.getAttribute("title") || "", 60), trim(el.getAttribute("alt") || "", 60), trim(dropTokens(el), 60)];
    try {
      let i = 0;
      for (const d of el.querySelectorAll("img,svg,i,span,use,[aria-label],[title]")) {
        if (++i > 60) break;
        out.push(trim(d.getAttribute("alt") || "", 60), trim(d.getAttribute("aria-label") || "", 60), trim(d.getAttribute("title") || "", 60), trim(dropTokens(d), 60));
      }
    } catch (e) { /* 무시 */ }
    const anc = [];
    for (let n = dropParent(el), i = 0; n && i < 14; n = dropParent(n), i++) {
      if (n.nodeType !== 1 || n === document.body || n === document.documentElement) break;
      anc.push(trim(n.getAttribute("aria-label") || "", 60), trim(n.getAttribute("title") || "", 60), trim(dropTokens(n), 60), dropOwnText(n));
      for (const c of n.children) if (c.matches && c.matches(DROP_HEAD)) { anc.push(trim(c.textContent, 60)); break; }
      const lb = n.getAttribute("aria-labelledby");
      if (lb) anc.push(trim(lb.split(/\s+/).map((id) => { const x = n.ownerDocument.getElementById(id); return x ? x.textContent : ""; }).join(" "), 60));
    }
    return { own: out.filter(Boolean), anc: anc.filter(Boolean) };
  }
  function drag_points(args = {}) {
    if (payFrame()) return payErr();
    const a = dragEnd(args.from_ref, args.from_text, "끌 곳");
    if (a.e) return a.e;
    const b = dragEnd(args.to_ref, args.to_text, "놓을 곳");
    if (b.e) return b.e;
    if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) return err("same_element", "끌 곳과 놓을 곳이 같은 요소(또는 서로 포함)입니다.");
    const pt = (el) => {
      const r = el.getBoundingClientRect(), [ox, oy] = frameOffset(el);
      return { x: r.left + r.width / 2 + ox, y: r.top + r.height / 2 + oy, w: Math.round(r.width), h: Math.round(r.height) };
    };
    const on = (p) => p.x >= 0 && p.y >= 0 && p.x <= innerWidth && p.y <= innerHeight;
    let pa = pt(a.el), pb = pt(b.el);
    if (!on(pa)) { a.el.scrollIntoView({ block: "center", inline: "nearest" }); pa = pt(a.el); pb = pt(b.el); }
    if (!on(pb)) { b.el.scrollIntoView({ block: "nearest", inline: "nearest" }); pa = pt(a.el); pb = pt(b.el); }
    if (!on(pa) || !on(pb)) return err("too_far", "끌 곳과 놓을 곳이 한 화면에 들어오지 않습니다. 창을 키우거나 화면 배율을 줄인 뒤 다시 하세요.");
    for (const [n, p, what] of [[a.el, pa, "끌 곳"], [b.el, pb, "놓을 곳"]]) { // 다른 것이 위를 덮고 있으면 그 위에 놓게 된다
      const [ox, oy] = frameOffset(n);
      const top = topAt(n.ownerDocument, p.x - ox, p.y - oy);
      if (!top || !(top === n || n.contains(top) || top.contains(n))) return err("covered", what + " 위를 다른 요소(팝업·가림막 등)가 덮고 있어 끌어다 놓지 않았습니다.");
      if (hasSecret(top)) return err("secret", "그 자리의 요소가 비밀번호·카드번호 칸이거나 그런 칸을 품고 있어 끌어다 놓지 않았습니다.");
    }
    const info = (n, p) => ({ x: Math.round(p.x), y: Math.round(p.y), w: p.w, h: p.h, tag: n.el.tagName.toLowerCase(), label: trim(labelOf(n.el) || n.el.textContent, 80),
      draggable: !!n.el.closest("[draggable='true']"), ref: ensureRef(n.el) });
    const from = info(a, pa), to = info(b, pb);
    const na = dropNames(a.el), nb = dropNames(b.el);
    from.names = na.own; from.anc = na.anc;
    to.names = nb.own; to.anc = nb.anc;
    return { ok: true, from, to };
  }
  // 놓기 직전 확인(app이 부른다): 끌 곳·놓을 곳이 같은 요소(번호)로 아직 있고, 놓을 점(x, y: 이 문서 기준)의 맨 위가 아직 놓을 요소 쪽이며(args.top), 비밀 칸이 없는지.
  // 이름·class가 바뀐 것은 보지 않는다(끌 때 class·자리 표시가 바뀌는 흔한 화면). 새 이름은 돌려줘 app이 위험 글자가 새로 생겼는지 판단한다.
  function drop_check(args = {}) {
    if (payFrame()) return payErr();
    const a = dragEnd(args.from_ref, null, "끌 곳");
    if (a.e) return a.e;
    const b = dragEnd(args.to_ref, null, "놓을 곳");
    if (b.e) return b.e;
    if (args.top) {
      const [ox, oy] = frameOffset(b.el);
      const top = topAt(b.el.ownerDocument, Number(args.x) - ox, Number(args.y) - oy);
      if (!top || !(top === b.el || b.el.contains(top) || top.contains(b.el))) return err("covered", "놓을 곳 위를 다른 요소(팝업·가림막 등)가 덮고 있어");
      if (hasSecret(top)) return err("secret", "그 자리의 요소가 비밀번호·카드번호 칸이거나 그런 칸을 품고 있어");
    }
    const na = dropNames(a.el), nb = dropNames(b.el);
    return { ok: true, from: { label: trim(labelOf(a.el) || a.el.textContent, 80), names: na.own, anc: na.anc }, to: { label: trim(labelOf(b.el) || b.el.textContent, 80), names: nb.own, anc: nb.anc } };
  }
  function pay_info() { return { ok: true, pay: payFrame() }; }

  // ---- 서식 있는 글 넣기(제목·목록·표·굵게·링크·코드) -------------------------------------------------
  // 사용자의 클립보드는 건드리지 않는다: 페이지 안에서 DataTransfer를 직접 만들어 paste 이벤트로 보낸다.
  const DROP = new Set(["SCRIPT", "STYLE", "IFRAME", "FRAME", "OBJECT", "EMBED", "LINK", "META", "FORM", "INPUT", "TEXTAREA", "SELECT",
    "BUTTON", "MATH", "NOSCRIPT", "TEMPLATE", "VIDEO", "AUDIO", "CANVAS", "BASE"]);
  const KEEP = new Set(["H1", "H2", "H3", "H4", "H5", "H6", "P", "DIV", "BR", "UL", "OL", "LI", "TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TH",
    "TD", "STRONG", "B", "EM", "I", "U", "S", "CODE", "PRE", "BLOCKQUOTE", "A", "HR", "SPAN", "IMG", "FIGURE", "FIGCAPTION"]);
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SVG_KEEP = new Set(["svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "defs", "marker",
    "title", "desc", "lineargradient", "radialgradient", "stop", "clippath", "pattern"]);
  const SVG_ATTR = /^(x|y|x1|y1|x2|y2|cx|cy|r|rx|ry|d|points|width|height|viewbox|fill|stroke|stroke-width|stroke-dasharray|stroke-linecap|stroke-linejoin|opacity|fill-opacity|stroke-opacity|transform|font-size|font-family|font-weight|text-anchor|dominant-baseline|marker-end|marker-start|markerwidth|markerheight|refx|refy|orient|markerunits|offset|stop-color|stop-opacity|gradientunits|x1|id|class|preserveaspectratio|xmlns|dx|dy|rotate|clip-path|patternunits)$/i;
  function cleanSvg(src, doc) { // 허용한 그림 요소·속성만 새로 만든다(url(#id) 말고 다른 주소 참조는 버림)
    const tag = src.tagName.toLowerCase();
    if (!SVG_KEEP.has(tag)) return null;
    const el = doc.createElementNS(SVG_NS, src.tagName);
    for (const a of Array.from(src.attributes)) {
      if (!SVG_ATTR.test(a.name) || /^on/i.test(a.name)) continue;
      const v = a.value;
      if (/url\(\s*(?!#)/i.test(v) || /javascript:/i.test(v) || /expression\(/i.test(v)) continue;
      el.setAttribute(a.name, v);
    }
    for (const ch of Array.from(src.childNodes)) {
      if (ch.nodeType === 3) el.appendChild(doc.createTextNode(ch.nodeValue));
      else if (ch.nodeType === 1) { const c = cleanSvg(ch, doc); if (c) el.appendChild(c); }
    }
    return el;
  }
  const BLOCK = new Set(["H1", "H2", "H3", "H4", "H5", "H6", "P", "DIV", "UL", "OL", "LI", "TABLE", "TR", "PRE", "BLOCKQUOTE", "HR"]);

  // 허용한 태그만 남긴 새 조각(스크립트·이벤트 속성·스타일·javascript: 주소는 모두 버린다). 그림은 글 안에 든 것(data:image)만 남긴다:
  // 바깥 주소 그림은 넣는 순간 사용자 페이지가 그 주소로 요청을 보낸다(추적·주소에 실은 글, 5차 G25 검토 14). 뺀 수는 info.external에
  function sanitize(html, info) {
    const src = new DOMParser().parseFromString("<body>" + html + "</body>", "text/html");
    const out = src.createElement("div");
    (function walk(from, to) {
      for (const ch of Array.from(from.childNodes)) {
        if (ch.nodeType === 3) { to.appendChild(src.createTextNode(ch.nodeValue)); continue; }
        if (ch.nodeType !== 1 || DROP.has(ch.tagName)) continue;
        if (ch.tagName.toLowerCase() === "svg") { const g = cleanSvg(ch, src); if (g) to.appendChild(g); continue; }
        if (ch.namespaceURI === SVG_NS) continue;
        if (ch.tagName === "IMG") {
          const u = (ch.getAttribute("src") || "").trim();
          if (!/^data:image\/(png|jpeg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=\s]+$/i.test(u)) { if (info && u) info.external = (info.external || 0) + 1; continue; }
          const im = src.createElement("img"); im.setAttribute("src", u);
          for (const a of ["alt", "width", "height"]) if (ch.getAttribute(a)) im.setAttribute(a, head(ch.getAttribute(a), 200));
          to.appendChild(im); continue;
        }
        if (!KEEP.has(ch.tagName)) { walk(ch, to); continue; }
        const el = src.createElement(ch.tagName.toLowerCase());
        if (ch.tagName === "A") {
          const h = (ch.getAttribute("href") || "").trim();
          if (/^(https?:|mailto:)/i.test(h)) { el.setAttribute("href", h); el.setAttribute("rel", "noopener noreferrer"); }
        }
        if (ch.tagName === "TD" || ch.tagName === "TH") {
          for (const a of ["colspan", "rowspan"]) { const v = parseInt(ch.getAttribute(a), 10); if (v > 1 && v < 50) el.setAttribute(a, String(v)); }
        }
        walk(ch, el);
        to.appendChild(el);
      }
    })(src.body, out);
    return out;
  }
  function toPlain(root) {
    let s = "";
    (function w(n) {
      for (const c of Array.from(n.childNodes)) {
        if (c.nodeType === 3) s += c.nodeValue;
        else if (c.nodeType === 1) {
          if (c.tagName === "BR") { s += "\n"; continue; }
          if (c.tagName === "TD" || c.tagName === "TH") s += "\t";
          const b = BLOCK.has(c.tagName);
          if (b && s && !s.endsWith("\n")) s += "\n";
          w(c);
          if (b && !s.endsWith("\n")) s += "\n";
        }
      }
    })(root);
    return s.replace(/\n{3,}/g, "\n\n").trim();
  }
  const structureOf = (root) => {
    const q = (s) => root.querySelectorAll(s).length;
    return { headings: q("h1,h2,h3,h4,h5,h6"), list_items: q("li"), tables: q("table"), rows: q("tr"), links: q("a[href]"),
      code_blocks: q("pre"), quotes: q("blockquote"), images: q("img"), drawings: q("svg") };
  };
  const norm = (s) => String(s || "").replace(/\s+/g, "");
  const count = (hay, needle) => { let n = 0, i = 0; while (needle && (i = hay.indexOf(needle, i)) >= 0) { n++; i += needle.length; } return n; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function insert_rich(args) {
    const el0 = lookup(args.ref);
    if (el0) editorOf(el0); // 훑은 뒤 다시 그려진 편집기도 그 자리에서 알아본다
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const ed = editorOf(n.el);
    if (!ed) return err("not_rich", "서식 있는 편집 영역(contenteditable)이 아닙니다. 일반 입력칸에는 web_fill을 쓰세요." + blockedNote());
    const html = String(args.html == null ? "" : args.html);
    if (html.length > 40000) return err("too_long", "한 번에 넣을 수 있는 내용은 약 4만 자까지입니다. 나눠서 넣으세요.");
    if (args.once) { // 넣기마다 워커가 만든 일회용 번호: 같은 넣기를 두 번 실행하지 않는다(문맥 오류 뒤 다시 보냄 등, 검토 11)
      const id = String(args.once);
      if (onceSeen.includes(id)) return err("duplicate", "이 넣기는 이미 실행했습니다(같은 요청이 두 번 왔음). 다시 넣지 않았습니다. web_blocks로 들어간 것을 확인하세요.");
      onceSeen.push(id);
      if (onceSeen.length > 50) onceSeen.shift();
    }
    return richInsert(n.el, html, Object.assign({}, args, { editor: ed }));
  }
  // 사용자의 [자동 되돌리기]만 쓰는 가벼운 거르기(F9): 그 페이지에서 나온 내용을 그 페이지에 되돌리는 것이라 서식(style·class·data-*)은 남기고,
  // 스크립트·이벤트 속성·javascript: 주소·바깥을 불러오는 요소만 뺀다. AI가 넣는 글(web_insert_rich)은 여전히 sanitize로 세게 거른다.
  const LIGHT_DROP = new Set(["script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "link", "meta", "base", "noscript",
    "template", "portal", "animate", "set", "animatetransform", "animatemotion", "handler", "listener"]);
  const LIGHT_UNWRAP = new Set(["form", "button", "select", "textarea", "input", "option", "optgroup", "datalist"]);
  const LIGHT_URL = /^(href|src|srcset|action|formaction|xlink:href|poster|background|ping|cite|data|codebase|lowsrc|dynsrc)$/i;
  function sanitizeLight(html) {
    const src = new DOMParser().parseFromString("<body>" + html + "</body>", "text/html");
    (function walk(node) {
      for (const ch of Array.from(node.childNodes)) {
        if (ch.nodeType === 8) { ch.remove(); continue; }
        if (ch.nodeType !== 1) continue;
        const tag = (ch.localName || "").toLowerCase();
        if (LIGHT_DROP.has(tag) || tag === "foreignobject") { ch.remove(); continue; }
        if (LIGHT_UNWRAP.has(tag)) { walk(ch); ch.replaceWith(...Array.from(ch.childNodes)); continue; }
        for (const a of Array.from(ch.attributes)) {
          const n = a.name.toLowerCase(), v = String(a.value || "");
          const bad = n.startsWith("on") || n === "srcdoc" || n === "formaction" || n === "is"
            || (LIGHT_URL.test(n) && (/^\s*(javascript|vbscript|data:(?!image\/(png|jpeg|gif|webp);))/i.test(v.replace(/[\x00-\x20]+/g, ""))
              || (n === "src" && tag !== "img" && /^\s*data:/i.test(v))))
            || (n === "style" && /(expression\s*\(|javascript:|@import|behavior\s*:|-moz-binding)/i.test(v));
          if (bad) ch.removeAttribute(a.name);
        }
        walk(ch);
      }
    })(src.body);
    const out = src.createElement("div");
    out.append(...Array.from(src.body.childNodes));
    return out;
  }
  // ---- 넣기 사다리(5차 G25) ------------------------------------------------------------------------------
  // 붙여넣기 → 편집 명령(insertHTML, 안 되면 줄마다 글자) → (진짜 입력 연결이면) 사람처럼 치기 순서로 하나씩 해 보고 매번 다시 읽어 판단한다.
  // 다 들어감 → 구조를 확인하고 끝 / 아무것도 안 바뀜 → 다음 방법 / 일부만 들어감 → 거기서 멈춘다(다른 방법으로 다시 넣으면 두 번 들어간다).
  // 넣기 길은 하나다: AI의 web_insert_rich와 사용자의 [자동 되돌리기](edit_restore)가 같이 쓴다.
  // 그림 자리표는 실행층이 부를 때마다 만든 무작위 표를 품는다([[EWW-PIC-k3f9-2]]). 넣을 글에 든 다른 자리표 모양 글자는 넣기 전에 뺀다(검토 13)
  const PIC_SPLIT = /(\[\[EWW-PIC-(?:[a-z0-9]{1,12}-)?\d+\]\])/;
  const PIC_ONE = /^\[\[EWW-PIC-(?:[a-z0-9]{1,12}-)?\d+\]\]$/;
  const PIC_ALL = /\[\[EWW-PIC-(?:[a-z0-9]{1,12}-)?\d+\]\]/g;
  const PIC_LIKE = /\[\[\s*EWW-PIC[^\]]{0,40}\]\]/gi; // 자리표 모양 글자(가짜 포함)
  const B64 = /^[A-Za-z0-9+/]+={0,2}$/; // 그림 바이트(base64)는 이 글자만(html에 이어 붙이므로 한 번 더 본다, 검토 22)
  let pendingIns = null; // 사람처럼 치기(워커의 진짜 입력)를 기다리는 넣기 하나
  const onceSeen = []; // 이미 실행한 넣기의 일회용 번호(같은 넣기를 두 번 하지 않는다, 검토 11)
  function editorOf(el) { // 넣을 곳: {root, kind}. kind = contenteditable | frame | per-block | hidden-input. 아니면 null
    if (!el || el.nodeType !== 1) return null;
    if (isRich(el)) return { root: el, kind: el.ownerDocument !== document ? "frame" : "contenteditable" };
    let k = edKind.get(el);
    if (!k) {
      const ce = Array.from(el.querySelectorAll(EDIT_SEL)).find(isEditRootEl);
      if (ce && perBlockRoot(ce, null) === el) k = "per-block";
      else if (receiverIn(el)) k = "hidden-input";
      if (k) edKind.set(el, k);
    }
    return k ? { root: el, kind: k } : null;
  }
  function blockedNote() { // 넣을 곳을 못 찾았는데 다른 출처 프레임이 있으면: 편집기가 그 안에 있을 수 있다(결정 대리 조건 가)
    return allDocs().blocked ? " 편집기가 다른 출처 프레임 안에 있을 수 있어 이 도구로는 넣을 수 없습니다. 사용자에게 알리고 멈추세요." : "";
  }
  const inSink = (st, n) => !!st.sinks && st.sinks.some((k) => k.contains(n));
  function edText(st) { // 판단에 쓰는 글(공백 뺌). 블록마다 편집기는 글쓰기 칸의 글만, 숨은 입력칸 편집기는 **보이는 내용만**(받는 칸 안의 글은 빼고, 검토 9)
    // 스크립트·스타일 글은 뺀다(디자인 모드 프레임 본문 끝의 <script> 글을 '넣은 글 뒤에 남은 글'로 보지 않게)
    if ((st.kind === "contenteditable" || st.kind === "frame") && !st.root.querySelector("script,style,noscript,template")) return norm(st.root.textContent);
    let s = "";
    const w = st.root.ownerDocument.createTreeWalker(st.root, 4);
    for (let t = w.nextNode(); t; t = w.nextNode()) {
      const p = t.parentElement;
      if (!p || p.closest("textarea,script,style,input,noscript,template")) continue;
      if (st.kind === "per-block" && !p.isContentEditable) continue;
      if (inSink(st, p)) continue;
      s += t.nodeValue;
    }
    return norm(s);
  }
  function sinksOf(root, recv) { // 숨은 입력칸 편집기의 받는 칸들(보이지 않게 숨긴 textarea·글쓰기 칸): 판단 글·그림 수에서 뺀다
    const out = recv ? [recv] : [];
    for (const box of [root, root.parentElement]) {
      if (!box) continue;
      for (const x of box.querySelectorAll("textarea," + EDIT_SEL)) if (!out.includes(x) && !out.some((o) => o.contains(x)) && rendered(x) && faint(x)) out.push(x);
    }
    return out;
  }
  function edPicList(st) { // 편집기의 그림(img·svg). 블록마다·숨은 입력칸 편집기는 단추·아이콘(작은 svg)과 받는 칸 안의 그림을 빼고 센다
    const all = Array.from(st.root.querySelectorAll("img,svg"));
    if (st.kind === "contenteditable" || st.kind === "frame") return all;
    return all.filter((x) => !x.closest("button,[role=button],[aria-hidden=true]") && !inSink(st, x)
      && (x.tagName === "IMG" || (x.getBoundingClientRect().width >= 24 && x.getBoundingClientRect().height >= 24)));
  }
  const edPics = (st) => edPicList(st).length;
  function isStyledHead(x, base) { // 제목 태그가 아니어도 제목 구실을 하는 블록: 역할이 heading이거나, 글이 짧고 굵으며 본문보다 큰 글씨
    if (/^H[1-6]$/.test(x.tagName)) return false;
    if (x.getAttribute("role") === "heading") return true;
    const t = norm(x.textContent);
    if (!t || t.length > 200 || x.querySelector("div,p,h1,h2,h3,h4,h5,h6,ul,ol,table,pre,blockquote,li,img")) return false;
    const y = x.children.length === 1 && norm(x.children[0].textContent) === t ? x.children[0] : x;
    const st = styleOf(y);
    return parseFloat(st.fontSize) >= base * 1.2 && isBold(st);
  }
  const baseSize = (root) => parseFloat(styleOf(root).fontSize) || 16;
  function styledHeads(root) {
    const base = baseSize(root);
    let n = 0;
    for (const x of root.querySelectorAll("div,p,[role=heading]")) if (!x.closest("li,td,th,pre,blockquote,textarea") && isStyledHead(x, base)) n++;
    return n;
  }
  function liveStructure(st) { // 편집기 안의 구조(제목은 꾸민 제목까지)
    const s = structureOf(st.root);
    s.headings += styledHeads(st.root);
    if (st.kind === "per-block" || st.kind === "hidden-input") {
      const pics = edPicList(st);
      s.images = pics.filter((x) => x.tagName === "IMG").length;
      s.drawings = pics.length - s.images;
    }
    return s;
  }
  function boldChars(root, st) { // 굵은 글자 수(제목·표 머리칸 글은 뺀다). st가 없으면 넣을 조각(strong·b), 있으면 편집기(그려진 굵기)
    let n = 0, seen = 0;
    const base = st ? baseSize(root) : 16;
    const w = (root.ownerDocument || document).createTreeWalker(root, 4);
    for (let t = w.nextNode(); t && seen < 5000; t = w.nextNode(), seen++) {
      const p = t.parentElement, len = norm(String(t.nodeValue).replace(PIC_ALL, "")).length;
      if (!p || !len || p.closest("h1,h2,h3,h4,h5,h6,th,textarea,script,style,[role=heading]")) continue;
      if (!st) { if (p.closest("strong,b")) n += len; continue; }
      if (st.kind === "per-block" && !p.isContentEditable) continue;
      const blk = p.closest("div,p,li,td");
      if (blk && st.root.contains(blk) && isStyledHead(blk, base)) continue;
      if (isBold(styleOf(p))) n += len;
    }
    return n;
  }
  function levelsOf(root) { const c = [0, 0, 0, 0, 0, 0]; for (const h of root.querySelectorAll("h1,h2,h3,h4,h5,h6")) c[Number(h.tagName[1]) - 1]++; return c; }
  function streamOf(root, st) { // 그림 위치 확인용: 글(공백 뺌)과 그 사이의 그림 자리(자리표 글자 또는 img)
    let text = "";
    const pics = [];
    const w = (root.ownerDocument || document).createTreeWalker(root, 5);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (n.nodeType === 3) {
        const p = n.parentElement;
        if (!p || p.closest("textarea,script,style")) continue;
        if (st && st.kind === "per-block" && !p.isContentEditable) continue;
        for (const s of String(n.nodeValue).split(PIC_SPLIT)) {
          if (PIC_ONE.test(s)) pics.push({ at: text.length, marker: s }); else text += norm(s);
        }
      } else if (n.tagName === "IMG" && (!st || !n.closest("button,[role=button],[aria-hidden=true]"))) pics.push({ at: text.length, el: n });
    }
    return { text, pics };
  }
  const ctxAt = (s, at) => ({ before: s.text.slice(Math.max(0, at - 10), at), after: s.text.slice(at, at + 10) });
  const fits = (a, e) => (!e.before || a.before.endsWith(e.before)) && (!e.after || a.after.startsWith(e.after));
  function inlinePictures(frag, pictures) { // 글자 커서를 둘 수 없는 편집기: 자리표를 그림(data 주소 img)으로 바꿔 글과 함께 보낸다
    const done = [];
    for (const p of pictures) {
      const hit = findText(frag, p.marker);
      if (!hit) continue;
      const after = hit.node.splitText(hit.i);
      after.nodeValue = after.nodeValue.slice(p.marker.length);
      const im = frag.ownerDocument.createElement("img");
      const mime = /^image\/(png|jpeg|gif|webp)$/.test(String(p.mime || "")) ? p.mime : "image/png";
      im.setAttribute("src", "data:" + mime + ";base64," + p.png_base64);
      im.setAttribute("alt", "그림");
      after.parentNode.insertBefore(im, after);
      done.push(p.marker);
    }
    return done;
  }
  function ceIn(u, last) { // 블록 안의 글쓰기 칸(블록마다 편집기)
    if (isEditRootEl(u)) return u;
    const xs = Array.from(u.querySelectorAll(EDIT_SEL)).filter(isEditRootEl);
    return xs.length ? xs[last ? xs.length - 1 : 0] : null;
  }
  function judge(st) {
    const now = edText(st), pics = edPics(st);
    let has;
    // 바꾸기(replace)는 원래 글에 넣을 글이 이미 들어 있어도 바뀐 것이 없으면 들어간 것으로 보지 않는다(원래 글과 넣을 글이 같으면 그대로가 맞음)
    if (st.want) has = st.replace ? now.includes(st.want) && (now !== st.beforeText || st.beforeText === st.want) : count(now, st.want) > count(st.beforeText, st.want);
    else has = st.replace ? pics > 0 && (pics !== st.beforePics || now !== st.beforeText) : pics > st.beforePics;
    if (has) return "full";
    return now === st.beforeText && pics === st.beforePics ? "none" : "partial";
  }
  // 편집기가 늦게 처리해도(비동기) 다 그려질 때까지 기다린 뒤의 판단. '아무것도 안 들어감'은 약 1.6초를 다 기다린 뒤에만 정한다
  // (일찍 정하면 늦게 처리된 붙여넣기에 다음 방법이 한 번 더 넣는다, 검토 8). 다 들어감은 0.12초, 일부는 0.48초 동안 그대로면 정한다
  async function settleJudge(st) {
    await sleep(120);
    let how = judge(st), sig = edText(st) + "|" + edPics(st), quiet = 0;
    for (let t = 120; t < 3000; t += 60) {
      if ((how === "full" && quiet >= 120) || (how === "partial" && quiet >= 480) || (how === "none" && t >= 1600)) break;
      await sleep(60);
      const s = edText(st) + "|" + edPics(st);
      if (s === sig) quiet += 60; else { quiet = 0; sig = s; }
      how = judge(st);
    }
    return how;
  }
  function scrubMarkers(frag, keep) { // 넣을 조각의 자리표 모양 글자: 이번 그림의 자리표는 처음 하나만 두고, 겹친 것·가짜는 뺀다(검토 13)
    const seen = new Set(), nodes = [];
    let fake = 0, dup = 0;
    const w = frag.ownerDocument.createTreeWalker(frag, 4);
    for (let t = w.nextNode(); t; t = w.nextNode()) if (/EWW-PIC/i.test(t.nodeValue)) nodes.push(t);
    for (const t of nodes) {
      t.nodeValue = t.nodeValue.replace(PIC_LIKE, (m) => {
        if (keep.includes(m) && !seen.has(m)) { seen.add(m); return m; }
        if (keep.includes(m)) dup++; else fake++;
        return "";
      });
    }
    return { fake, dup };
  }
  async function richInsert(el, html, args) {
    const ed = args.editor || { root: el, kind: el.ownerDocument !== document ? "frame" : "contenteditable" };
    const root = ed.root, kind = ed.kind, doc = root.ownerDocument, W = doc.defaultView || window;
    const info = {};
    const frag = args.light ? sanitizeLight(html) : sanitize(html, info);
    const given = Array.isArray(args.pictures) ? args.pictures : [];
    if (given.length > 12) return err("too_many", "그림은 한 번에 12개까지입니다(도형 포함). 나눠서 넣으세요. 아무것도 바꾸지 않았습니다.");
    const pictures = given.filter((p) => p && PIC_ONE.test(String(p.marker || "")) && B64.test(String(p.png_base64 || "")));
    const marks = scrubMarkers(frag, pictures.map((p) => p.marker));
    const exp = streamOf(frag, null); // 자리표 위치(그림을 넣은 뒤 앞뒤 글로 자리를 확인한다)
    const inline = kind === "hidden-input" && pictures.length ? inlinePictures(frag, pictures) : [];
    const pics = frag.querySelectorAll("img,svg").length;
    const want = norm(frag.querySelectorAll("svg").length ? Array.from(frag.childNodes).filter((c) => !(c.tagName && c.tagName.toLowerCase() === "svg")).map((c) => c.textContent).join("") : frag.textContent);
    if (!want && !pics) return err("empty", "넣을 내용이 없습니다(허용되지 않는 태그만 있거나 비어 있음)." + (info.external ? " 바깥 주소 그림은 넣지 않습니다: 그림은 web_grab_image로 받아 pictures로 주세요." : ""));
    const mode = String(args.mode || "append"), replace = mode === "replace";
    if (kind === "hidden-input" && mode !== "append") return err("unsupported", "이 편집기(보이는 글 영역과 입력을 받는 칸이 따로)는 끝에 덧붙이기(append)만 됩니다. 아무것도 바꾸지 않았습니다.");
    if (kind === "per-block" && (replace || mode === "replace_block")) return err("unsupported", "블록마다 따로 쓰는 편집기에서는 " + mode + "를 하지 않습니다(아무것도 바꾸지 않음). before/after로 넣고 지울 블록은 사용자에게 물으세요.");
    const st = { root, kind, doc, mode, replace, want, frag, pictures, inline, exp, args, tried: [], fellBack: false, target: null,
      markers: pictures.map((p) => p.marker), marks, external: info.external || 0,
      sinks: kind === "hidden-input" ? sinksOf(root, null) : null,
      cleanHtml: frag.innerHTML, plain: toPlain(frag), expect: structureOf(frag), boldWant: boldChars(frag, null), wantLv: levelsOf(frag) };
    st.origText = edText(st); st.origPics = edPics(st); // 무엇이든 바꾸기 전(실패했을 때 바뀌었는지 견줄 기준)
    const at = parseBlock(args.block);
    if (at.item) {
      if (kind === "per-block" || kind === "hidden-input") return err("unsupported", "이 편집기에서는 목록 항목 번호로 넣지 않습니다. 블록 번호(정수)로 넣으세요.");
      if (mode === "before" || mode === "after") return insertAtItem(root, at, mode, frag, st.cleanHtml, st.plain, args);
      return err("bad_args", "목록 항목 번호(" + args.block + ")는 mode before/after에만 씁니다. 항목 글을 고치려면 web_replace_text를 쓰세요.");
    }
    let targetIndex = 0, targetPos = -1;
    if (["before", "after", "replace_block"].includes(mode)) {
      const bl = units(root);
      targetIndex = at.block;
      st.target = bl[targetIndex - 1];
      if (!st.target) return err("bad_block", "블록 번호 " + args.block + "이(가) 없습니다(1~" + bl.length + "). web_blocks로 다시 보세요.");
      targetPos = targetIndex - 1;
      if (mode === "replace_block") { // 블록을 먼저 지우는 방법이다: 지우기 전에 그 블록을 잡아 두고, 넣기가 모두 실패하면 되돌린다(검토 5)
        st.removedHtml = st.target.outerHTML; st.removedText = norm(st.target.textContent);
        const d = removeBlock(root, st.target);
        if (!d.ok) return d;
        st.target = units(root)[targetIndex - 2] || null; // 지운 자리의 앞 블록 뒤에 넣는다(맨 앞이면 첫 블록 앞)
        targetPos = targetIndex - 2;
      }
    }
    // 편집기가 다시 그리면 잡아 둔 블록이 문서에서 떨어진다: 같은 자리의 블록을 다시 찾는다
    const cur = () => (st.target && st.target.isConnected) ? st.target : (targetPos >= 0 ? (units(root)[targetPos] || null) : null);
    const sel = W.getSelection();
    const caret = (r) => { sel.removeAllRanges(); sel.addRange(r); };
    st.place = () => { // 넣을 자리에 글자 커서(또는 숨은 입력칸에 포커스)를 두고, 붙여넣기를 받을 요소를 돌려준다(못 두면 null)
      if (kind === "hidden-input") {
        st.recv = focusReceiver(root);
        if (st.recv && mode === "append") toDocEnd(st.recv); // 편집기 안의 글자 커서를 문서 끝으로(보이는 마지막 줄이 아니라, 검토 10)
        return st.recv;
      }
      const r = doc.createRange();
      if (kind === "per-block") {
        const us = units(root), t = cur();
        let ce = null, end = true;
        if (mode === "append") { for (let i = us.length - 1; i >= 0 && !ce; i--) ce = ceIn(us[i], true); }
        else if (mode === "after") { ce = t && ceIn(t, true); if (!ce && us[targetPos + 1]) { ce = ceIn(us[targetPos + 1], false); end = false; } }
        else { const pv = targetIndex > 1 ? us[targetIndex - 2] : null; ce = pv && ceIn(pv, true); if (!ce && t) { ce = ceIn(t, false); end = false; } }
        if (!ce) return null;
        ce.focus(); r.selectNodeContents(ce); r.collapse(!end); caret(r);
        return ce;
      }
      try {
        const t = cur();
        if (mode === "before" || (mode === "replace_block" && !t)) {
          const first = t || units(root)[0];
          const prev = mode === "before" && targetIndex > 1 ? units(root)[targetIndex - 2] : null;
          if (prev) caretAfter(r, prev);
          else if (first) { r.setStart(first, 0); r.collapse(true); }
          else { r.selectNodeContents(root); r.collapse(false); }
        } else if ((mode === "after" || mode === "replace_block") && t) caretAfter(r, t);
        else { r.selectNodeContents(root); if (!replace) r.collapse(false); } // 바꾸기: 전체를 고른 채로 둔다(넣기가 고른 것을 바꾼다, 먼저 지우지 않음)
      } catch (e) { // 자리를 잡지 못했다: 끝에 넣고 결과에 알린다
        st.fellBack = true;
        r.selectNodeContents(root); r.collapse(false);
      }
      caret(r);
      return root;
    };
    if (kind !== "hidden-input") {
      root.scrollIntoView({ block: "center", inline: "nearest" });
      if (kind !== "per-block") root.focus();
    }
    st.place();
    if (kind === "hidden-input") st.sinks = sinksOf(root, st.recv);
    st.before = liveStructure(st); st.beforeText = edText(st); st.beforePics = edPics(st);
    st.beforeBold = boldChars(root, st); st.beforeLv = levelsOf(root); st.beforeStyled = styledHeads(root);
    st.recvValue = st.recv && "value" in st.recv ? st.recv.value : null;
    st.recvHtml = st.recv && isRich(st.recv) ? st.recv.innerHTML : null;
    st.cleanup = () => { // 받지 않은 숨은 입력칸에 남은 글을 되돌린다(편집기가 쓰지 않은 글이 나중에 들어가지 않게)
      if (st.recv && st.recvValue != null && st.recv.value !== st.recvValue) st.recv.value = st.recvValue;
      if (st.recv && st.recvHtml != null && st.recv.innerHTML !== st.recvHtml) st.recv.innerHTML = st.recvHtml;
    };
    st.order = ["paste", "command"].concat(args.keys ? ["keys"] : []);
    const first = args.first && typeof args.first === "object" ? String(args.first[kind] || "") : "";
    if (first && st.order.includes(first)) { st.order.splice(st.order.indexOf(first), 1); st.order.unshift(first); }
    return runLadder(st);
  }
  function toDocEnd(el) { // 받는 칸에 Ctrl+End(흉내 키 이벤트: 편집기 코드가 받는다. 보내기·게시 키가 아니다)
    const init = { key: "End", code: "End", keyCode: 35, which: 35, ctrlKey: true, bubbles: true, cancelable: true, composed: true };
    try { el.dispatchEvent(new KeyboardEvent("keydown", init)); el.dispatchEvent(new KeyboardEvent("keyup", init)); } catch (e) { /* 무시 */ }
  }
  async function runStep(st, step) {
    const doc = st.doc;
    if (step === "paste") { // 페이지 안에서 만든 DataTransfer로(사용자 클립보드는 쓰지 않는다). 편집기(ProseMirror·SmartEditor 등)가 스스로 처리한다
      const host = st.place();
      if (!host) return { how: "none", method: "paste" };
      try {
        const dt = new DataTransfer();
        dt.setData("text/html", st.cleanHtml);
        dt.setData("text/plain", st.plain);
        host.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      } catch (e) { return { how: "none", method: "paste" }; }
      const how = await settleJudge(st);
      if (how === "none") st.cleanup();
      return { how, method: "paste" };
    }
    if (st.kind === "hidden-input") { // 숨은 입력칸: 글자 넣기 명령(구조는 사라진다 → 확인이 알려 준다)
      if (!st.place()) return { how: "none", method: "insertText" };
      try { doc.execCommand("insertText", false, st.plain); } catch (e) { /* 아래에서 확인 */ }
      const how = await settleJudge(st);
      if (how === "none") st.cleanup();
      return { how, method: "insertText" };
    }
    if (!st.place()) return { how: "none", method: "insertHTML" };
    try { doc.execCommand("insertHTML", false, st.cleanHtml); } catch (e) { /* 다음 방법으로 */ }
    let how = await settleJudge(st);
    if (how === "full" && st.replace && blockMismatch(st)) how = await replaceAgain(st);
    if (how !== "none") return { how, method: "insertHTML" };
    st.place(); // 마지막: 줄마다 글자(줄 나누기는 편집 명령 insertParagraph, Enter 키가 아니다. 구조는 사라진다 → 확인이 알려 준다)
    st.plain.split("\n").forEach((ln, i) => {
      try { if (i) doc.execCommand("insertParagraph"); if (ln) doc.execCommand("insertText", false, ln); } catch (e) { /* 아래에서 확인 */ }
    });
    return { how: await settleJudge(st), method: "insertText" };
  }
  const BLOCK_KEYS = ["headings", "list_items", "tables", "rows", "code_blocks", "quotes"];
  const blockMismatch = (st) => { const now = liveStructure(st); return BLOCK_KEYS.some((k) => k in st.expect && now[k] !== st.expect[k]); };
  // 바꾸기를 '전체를 고른 뒤 insertHTML'로 했더니 Chrome이 고른 첫 블록(제목 등)의 껍데기를 남기고 그 안에 넣었다(<h1><p>새 글</p></h1>, 실측).
  // 편집 명령으로 되돌린 뒤(undo, 원래 글로 돌아왔는지 확인) 지우기 → 남은 빈 블록을 문단으로(formatBlock) → 넣기로 한 번 더 한다.
  // 그 길이 실패하면 원래 글까지 되돌리고 처음 길로 다시 넣어 검증이 알리게 한다. 원래 글로 못 돌아오면 거기서 멈추고 지금 모습으로 판정한다(검토 5)
  async function replaceAgain(st) {
    const doc = st.doc, sig = () => edText(st) + "|" + edPics(st), base = st.beforeText + "|" + st.beforePics, first = sig();
    const undoTo = async (n) => {
      for (let i = 0; i < n && sig() !== base; i++) { try { doc.execCommand("undo"); } catch (e) { break; } await sleep(40); }
      return sig() === base;
    };
    if (!(await undoTo(1))) return sig() === first ? "full" : settleJudge(st); // 되돌리기를 받지 않는 편집기: 처음 결과 그대로(검증이 알림)
    const again = async () => { // 처음 길(전체 고른 채 넣기)로 다시
      if (!st.place()) return "none";
      try { doc.execCommand("insertHTML", false, st.cleanHtml); } catch (e) { /* 아래에서 확인 */ }
      return settleJudge(st);
    };
    if (!st.place()) return again();
    try {
      doc.execCommand("delete");
      if (!edText(st)) doc.execCommand("formatBlock", false, "p");
      doc.execCommand("insertHTML", false, st.cleanHtml);
    } catch (e) { /* 아래에서 확인 */ }
    const how = await settleJudge(st);
    if (how === "full") return how; // 구조가 여전히 다르면 편집기가 바꾼 것: 검증이 알린다
    if (!(await undoTo(4))) return settleJudge(st); // 원래 글로 못 돌아왔다: 지금 모습으로(실패면 '바뀜'으로 알린다)
    return again();
  }
  const stepOf = (method) => (method === "paste" ? "paste" : method === "keys" ? "keys" : "command");
  // ---- 사람처럼 치기(진짜 입력 연결에서만): 워커가 조각마다 insert_keys를 불러 확인을 받은 뒤 그 조각만 Input.insertText로 친다 ----
  // 조각마다 포커스가 이 편집기의 여러 줄 글쓰기 자리(비밀번호 칸 아님)인지 다시 본다. 줄 나누기는 Enter 키가 아니라 편집 명령으로 페이지가 한다(검토 1·2)
  const KEY_CHUNK = 300;
  function chunksOf(plain) { // 칠 조각: 줄마다(줄 앞의 nl은 편집 명령으로 나눈다), 긴 줄은 KEY_CHUNK 글자씩(글자 단위로 자른다)
    const out = [];
    String(plain).replace(/^\n+|\n+$/g, "").split("\n").forEach((ln, i) => {
      const cs = Array.from(ln);
      if (!cs.length) { out.push({ nl: i > 0, text: "" }); return; }
      for (let k = 0; k < cs.length; k += KEY_CHUNK) out.push({ nl: i > 0 && k === 0, text: cs.slice(k, k + KEY_CHUNK).join("") });
    });
    return out.filter((c) => c.nl || c.text);
  }
  function keysBlocked(st) { // 치기 직전(조각마다): 포커스가 이 편집기의 글쓰기 자리가 아니면 그 까닭
    const f = focusLeaf(), el = f.el;
    if (f.cross) return "포커스가 다른 출처 프레임 안(안을 볼 수 없음)";
    if (!el || el.nodeType !== 1) return "포커스 없음";
    if (isSecret(el)) return "포커스가 비밀번호 칸";
    if (!(el.tagName === "TEXTAREA" || isRich(el))) return "포커스가 여러 줄 글쓰기 칸이 아님(" + el.tagName.toLowerCase() + ")";
    if (!(el === st.recv || el === st.root || st.root.contains(el))) return "포커스가 편집기 밖";
    return "";
  }
  function lineSig(st) { // 줄 나누기를 받았는지 볼 표: 블록·줄바꿈 요소 수와 보이는 글의 줄 수(숨은 받는 칸 안의 것은 빼고)
    const r = st.root, nl = (x) => ((x.innerText || "").match(/\n/g) || []).length;
    const els = Array.from(r.querySelectorAll("p,div,li,h1,h2,h3,h4,h5,h6,pre,blockquote,tr,br")).filter((x) => !inSink(st, x)).length;
    return [els, nl(r) - (st.sinks || []).filter((s) => r.contains(s)).reduce((a, s) => a + nl(s), 0)];
  }
  async function newLine(st) { // 줄 나누기: 편집 명령(insertParagraph, 받는 칸이 textarea면 줄바꿈 글자 넣기). Enter 키 이벤트가 아니다
    const el = focusLeaf().el, doc = el.ownerDocument, b = lineSig(st);
    try { if (el.tagName === "TEXTAREA") doc.execCommand("insertText", false, "\n"); else doc.execCommand("insertParagraph"); } catch (e) { /* 아래에서 확인 */ }
    for (let t = 0; t <= 900; t += 60) {
      const a = lineSig(st);
      if (a[0] > b[0] || a[1] > b[1]) return true;
      await sleep(60);
    }
    return false;
  }
  async function insert_keys(args = {}) { // 다음 조각: 포커스를 다시 보고, 줄을 나눠야 하면 나눈 뒤 칠 글을 준다(done·stop이면 워커는 insert_check)
    const st = pendingIns;
    if (!st || st.token !== String(args.token || "")) return err("stale", "기다리던 넣기가 없습니다(페이지가 바뀌었을 수 있습니다). 같은 글을 다시 넣지 말고 web_blocks로 들어간 것을 확인하세요.");
    if (st.ci >= st.chunks.length) return { ok: true, done: true };
    const why = keysBlocked(st);
    if (why) return { ok: true, stop: why };
    const c = st.chunks[st.ci];
    if (c.nl && !(await newLine(st))) { st.stopKind = "newline"; return { ok: true, stop: "편집기가 줄 나누기(편집 명령)를 받지 않음" }; }
    st.ci++;
    st.sent++;
    return { ok: true, text: c.text, left: st.chunks.length - st.ci };
  }
  async function runLadder(st) {
    while (st.order.length) {
      const step = st.order.shift();
      if (step === "keys") {
        if (!st.place()) { st.tried.push("keys:none"); continue; }
        const why = keysBlocked(st);
        if (why) { st.tried.push("keys:unusable"); st.keysWhy = why; continue; } // 치지 않는다(아무것도 바뀌지 않음): 다음 방법
        st.chunks = chunksOf(st.plain); st.ci = 0; st.sent = 0;
        if (!st.chunks.length) { st.tried.push("keys:none"); continue; }
        st.token = Math.random().toString(36).slice(2, 10);
        pendingIns = st;
        return { ok: true, need_keys: true, token: st.token, chunks: st.chunks.length, tried: st.tried.slice(), editor: st.kind };
      }
      const r = await runStep(st, step);
      if (r.how === "none") { st.tried.push(step + ":none"); continue; }
      return finishInsert(st, r);
    }
    return failInsert(st);
  }
  async function failInsert(st) { // 모든 방법이 끝났다: 넣기 전과 지금을 견줘 사실대로 알린다(검토 5)
    let restored = null;
    if (st.removedHtml != null) { // 바꿀 블록을 먼저 지웠다: 잡아 둔 것을 그 자리에 되돌린다
      restored = false;
      try {
        if (st.place()) st.doc.execCommand("insertHTML", false, sanitizeLight(st.removedHtml).innerHTML);
        await sleep(200);
        restored = st.removedText ? edText(st).includes(st.removedText) : edPics(st) >= st.origPics;
      } catch (e) { restored = false; }
    }
    const now = edText(st), pics = edPics(st), same = now === st.origText && pics === st.origPics;
    const how = "편집 영역이 붙여넣기·편집 명령" + (st.tried.some((t) => t.startsWith("keys:") && t !== "keys:unusable") ? "·사람처럼 치기" : "") + "를 모두 받지 않았습니다";
    let msg;
    if (same) msg = how + "(아무것도 바뀌지 않음). 읽기 전용이거나 이 편집기가 지원하지 않는 방식일 수 있습니다." + blockedNote();
    else msg = how + ". 그런데 편집 영역은 넣기 전과 달라졌습니다" + (now.length < st.origText.length ? "(원래 글 " + st.origText.length + "자 → 지금 " + now.length + "자로 줄었음)" : "")
      + (restored === false ? ". 바꾸려고 지운 블록을 되돌리지 못했습니다(replaced_text가 그 글)" : "") + ". 같은 글을 다시 넣지 말고 web_blocks로 지금 내용을 확인해 사용자에게 알리세요.";
    if (st.keysWhy) msg += " 사람처럼 치기는 하지 않았습니다(" + st.keysWhy + ").";
    const out = Object.assign(err("insert_failed", msg), { tried: st.tried, editor: st.kind, changed: !same });
    if (restored !== null) out.restored_block = restored;
    return out;
  }
  async function insert_check(args = {}) { // 사람처럼 치기를 끝냈거나 멈춘 뒤: 판단하고, 하나도 치지 않았으면 남은 방법을 이어 한다
    const st = pendingIns;
    if (!st || st.token !== String(args.token || "")) return err("stale", "기다리던 넣기가 없습니다(페이지가 바뀌었을 수 있습니다). 같은 글을 다시 넣지 말고 web_blocks로 들어간 것을 확인하세요.");
    pendingIns = null;
    const stop = args.stopped ? trim(String(args.stopped), 100) : "", halt = !!args.halt;
    const how = await settleJudge(st);
    // 아무것도 안 들어갔다: 첫 조각 전에 멈췄거나, 다 쳤는데(또는 줄 나누기에서 멈췄는데) 편집기가 받지 않음 → 다음 방법.
    // 포커스가 옮겨져 멈췄으면 친 글이 다른 곳에 갔을 수 있어 잇지 않는다. 워커가 입력 오류로 멈췄으면(halt) 잇지 않는다
    if (how === "none" && !halt && (!st.sent || !stop || st.stopKind === "newline")) {
      st.cleanup(); st.tried.push(st.sent ? "keys:none" : "keys:unusable");
      if (stop) st.keysWhy = stop;
      return runLadder(st);
    }
    if (how === "none") { // 치다가 멈췄는데 편집기에는 아무것도 없다: 친 글이 다른 곳에 갔을 수 있다. 다른 방법으로 다시 넣지 않는다
      st.cleanup(); st.tried.push("keys:stopped");
      return Object.assign(err("insert_stopped", "사람처럼 치다가 멈췄습니다(" + stop + "). 편집기에는 들어가지 않았습니다. 친 글이 다른 칸에 들어갔을 수 있으니 "
        + "같은 글을 다시 넣지 말고 사용자에게 알리세요."), { tried: st.tried, editor: st.kind, changed: false });
    }
    return finishInsert(st, { how: stop ? "partial" : how, method: "keys", stopped: stop });
  }
  async function finishInsert(st, r) {
    const check = st.args.check_structure !== false;
    const res = { ok: true, method: r.method, editor: st.kind, inserted_chars: st.want.replace(PIC_ALL, "").length };
    if (st.external) res.external_images_removed = st.external;
    if (st.marks && (st.marks.fake || st.marks.dup)) res.markers_removed = st.marks;
    if (r.stopped) res.stopped = r.stopped;
    const delta = (now) => { const a = {}; for (const k of Object.keys(st.expect)) a[k] = st.replace ? now[k] : now[k] - st.before[k]; return a; };
    const leftMarks = () => st.markers.filter((m) => findText(st.root, m));
    if (r.how === "partial") { // 일부만 들어갔다: 다른 방법으로 다시 넣지 않는다(두 번 들어감). 그림도 놓지 않는다. 그대로 두고 알린다
      st.tried.push(stepOf(r.method) + (r.stopped ? ":stopped" : ":partial"));
      const actual = delta(liveStructure(st)), missing = missingOf(st.expect, actual, 0, 0, null), left = leftMarks();
      if (left.length) missing.push({ what: "marker_text", markers: left }); // 들어간 부분에 남은 그림 자리표 글자(검토 18)
      Object.assign(res, { verified: false, inserted: "partial", text_present: false, tried: st.tried,
        structure: { expected: st.expect, actual, mismatch: Object.keys(st.expect).filter((k) => actual[k] !== st.expect[k]) }, missing });
      if (st.markers.length) res.pictures = { placed: 0, missed: st.markers.slice() };
      return res;
    }
    // 끝에 덧붙이기는 넣은 글이 정말 끝에 있는지 본다: 뒤에 다른 글이 있으면 중간에 들어간 것이다(검토 10). 그림을 놓기 전(자리표 글자가 있을 때) 본다
    let where = null, leftover = null;
    if (st.mode === "append" && st.want) {
      const now = edText(st), i = now.lastIndexOf(st.want);
      if (i >= 0 && now.length > i + st.want.length)
        where = { what: "position", expected: "end", after: now.slice(i + st.want.length, i + st.want.length + 30).replace(PIC_ALL, ""), after_chars: now.length - i - st.want.length };
    }
    if (st.replace && st.want && st.beforeText) { // 바꾸기인데 원래 글이 남았다(편집기가 고른 것을 바꾸지 않고 덧붙임)
      const rest = edText(st).replace(st.want, ""), probe = rest.slice(0, Math.min(20, rest.length));
      if (probe.length && probe.length >= Math.min(8, st.beforeText.length) && st.beforeText.includes(probe)) leftover = { what: "old_text_left", chars: rest.length };
    }
    // 그림(자리표 → 그림 파일): 글자 커서를 둘 수 있는 편집기는 자리표를 골라 그림 파일을 붙여 넣는다(편집기가 그림 올리기로 처리)
    const placed = [], missed = [], misplaced = [];
    if (!st.inline.length) {
      for (const p of st.pictures) {
        const how = await placePicture(st.root, p);
        (how ? placed : missed).push(how ? { marker: p.marker, method: how } : p.marker);
      }
    }
    const live = streamOf(st.root, st);
    const ctxs = live.pics.filter((a) => a.el).map((a) => ctxAt(live, a.at));
    const fitsAny = (m) => { const e = st.exp.pics.find((x) => x.marker === m); return !e || ctxs.some((a) => fits(a, ctxAt(st.exp, e.at))); };
    if (st.inline.length) { // 글과 함께 보낸 그림: 새로 생긴 그림 수만큼 들어간 것으로 보고, 앞뒤 글로 자리를 본다
      let room = Math.min(Math.max(0, edPics(st) - (st.replace ? 0 : st.beforePics)), st.inline.length);
      const ok = st.inline.filter((m) => fitsAny(m));
      for (const m of st.inline) {
        if (room > 0 && (ok.includes(m) || ok.length < room)) { placed.push({ marker: m, method: r.method }); if (!ok.includes(m)) misplaced.push(m); room--; }
        else missed.push(m);
      }
    } else for (const p of placed) if (!fitsAny(p.marker)) misplaced.push(p.marker);
    const expect = Object.assign({}, st.expect);
    if (st.pictures.length && !st.inline.length) expect.images += placed.length;
    const actual = delta(liveStructure(st)), mismatch = [];
    if (check) for (const k of Object.keys(expect)) if (actual[k] !== expect[k]) mismatch.push(k);
    if (missed.length) mismatch.push("pictures");
    let missing = [];
    if (check) {
      const bold = boldChars(st.root, st) - (st.replace ? 0 : st.beforeBold);
      const lv = levelsOf(st.root).map((v, i) => v - (st.replace ? 0 : st.beforeLv[i]));
      const styled = styledHeads(st.root) - (st.replace ? 0 : st.beforeStyled);
      const lvBad = !styled && actual.headings === expect.headings && lv.some((v, i) => v !== st.wantLv[i]) ? { what: "heading_levels", expected: st.wantLv, actual: lv } : null;
      missing = missingOf(expect, actual, st.boldWant, bold, lvBad);
      if (misplaced.length) missing.push({ what: "picture_position", markers: misplaced });
    }
    if (missed.length) missing.push({ what: "pictures", markers: missed });
    const left = leftMarks().filter((m) => !missed.includes(m)); // 그림을 놓았다고 했는데 자리표 글자가 남았다: 성공이 아니다(검토 6)
    if (left.length) missing.push({ what: "marker_text", markers: left });
    if (where) missing.push(where);
    if (leftover) missing.push(leftover);
    const verified = mismatch.length === 0 && missing.length === 0;
    st.tried.push(stepOf(r.method) + (verified ? ":ok" : ":unverified"));
    Object.assign(res, { verified, structure: { expected: expect, actual, mismatch }, text_present: true, tried: st.tried });
    if (missing.length) res.missing = missing;
    if (st.pictures.length) res.pictures = { placed: placed.length, missed };
    if (misplaced.length) res.pictures.misplaced = misplaced;
    if (st.fellBack) res.placed_at_end = true;
    if (st.target || st.mode === "before") res.blocks = blockList(st.root).slice(0, 40);
    return res;
  }
  function missingOf(expect, actual, boldWant, boldGot, extra) { // 기대보다 모자란 것(넘치는 것은 structure.mismatch로만 알린다)
    const out = [];
    for (const k of ["headings", "list_items", "tables", "rows", "links", "code_blocks", "quotes", "images", "drawings"]) {
      if ((actual[k] || 0) < (expect[k] || 0)) out.push({ what: k, expected: expect[k], actual: actual[k] || 0 });
    }
    if (boldWant && boldGot < boldWant * 0.8) out.push({ what: "bold", expected: boldWant, actual: Math.max(0, boldGot) });
    if (extra) out.push(extra);
    return out;
  }

  function findText(root, needle) { // needle이 든 글자 노드와 위치
    const w = (root.ownerDocument || document).createTreeWalker(root, 4);
    for (let n = w.nextNode(); n; n = w.nextNode()) { const i = n.nodeValue.indexOf(needle); if (i >= 0) return { node: n, i }; }
    return null;
  }
  function b64file(b64, name, mime) {
    const bin = atob(b64), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new File([bytes], name, { type: mime });
  }
  async function placePicture(el, p) { // 자리표 → 그림. 붙인 방법('paste'|'insertHTML') 또는 ""(실패, 자리표는 남김)
    const doc = el.ownerDocument, sel = (doc.defaultView || window).getSelection();
    const hit = findText(el, String(p.marker || ""));
    if (!hit || !p.png_base64) return "";
    const host = editRoot(hit.node.parentElement) || el; // 블록마다 편집기면 그 블록의 글쓰기 칸이 붙여넣기를 받는다
    if (host !== el || !el.contains(doc.activeElement)) host.focus();
    const r = doc.createRange();
    r.setStart(hit.node, hit.i); r.setEnd(hit.node, hit.i + p.marker.length);
    sel.removeAllRanges(); sel.addRange(r);
    try { doc.execCommand("delete"); } catch (e) { /* 아래 확인 */ }
    const kept = findText(el, p.marker);
    if (kept) { // 지우기를 받지 않았다: 편집기 글을 직접 고치지 않고(문서 모델과 어긋남, 검토 13) 자리표를 고른 채로 붙여 넣는다(남으면 결과가 알린다)
      const r2 = doc.createRange(); r2.setStart(kept.node, kept.i); r2.setEnd(kept.node, kept.i + p.marker.length);
      sel.removeAllRanges(); sel.addRange(r2);
    }
    const caret = sel.rangeCount ? sel.getRangeAt(0).cloneRange() : null;
    const before = el.querySelectorAll("img").length;
    const mime = /^image\/(png|jpeg|gif|webp)$/.test(String(p.mime || "")) ? p.mime : "image/png";
    const target = (sel.anchorNode && editRoot(sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement)) || host;
    try {
      const dt = new DataTransfer();
      dt.items.add(b64file(p.png_base64, "그림." + (mime.split("/")[1] === "jpeg" ? "jpg" : mime.split("/")[1]), mime));
      (el.contains(target) ? target : el).dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      for (let i = 0; i < 25 && el.querySelectorAll("img").length <= before; i++) await sleep(100);
      if (el.querySelectorAll("img").length > before) return "paste";
    } catch (e) { /* 다음 방법 */ }
    if (caret && caret.startContainer.isConnected) { sel.removeAllRanges(); sel.addRange(caret); }
    try { doc.execCommand("insertHTML", false, '<img src="data:' + mime + ';base64,' + p.png_base64 + '" alt="그림">'); } catch (e) { /* 아래 확인 */ }
    await sleep(150);
    if (el.querySelectorAll("img").length > before) return "insertHTML";
    if (!kept && caret && caret.startContainer.isConnected) { // 넣지 못했으면 지운 자리표를 되돌려 둔다(어디에 그림이 빠졌는지 보이게)
      sel.removeAllRanges(); sel.addRange(caret);
      try { doc.execCommand("insertText", false, p.marker); } catch (e) { /* 무시 */ }
    }
    return "";
  }

  // ---- 편집기 알아보기(5차 G25): 보이는 영역과 입력을 받는 곳이 다른 편집기 -----------------------------------
  // 특정 사이트·이름 규칙은 없다. 모양으로만 본다: 숨은 입력칸(아주 작음·투명·문서 밖·잘린 textarea·contenteditable)과 그것을 품은
  // 보이는 글 영역(hidden-input), 블록마다 따로 글쓰기 가능한 칸들을 한 뿌리가 묶는 편집기(per-block). 훑기는 포커스·커서를 옮기지 않는다.
  const edKind = new WeakMap(); // 보이는 영역 → "hidden-input" | "per-block"
  const EDIT_SEL = "[contenteditable='true'],[contenteditable='']";
  const isEditRootEl = (x) => !!x && x.nodeType === 1 && x.isContentEditable && x.tagName !== "INPUT" && x.tagName !== "TEXTAREA"
    && !(x.parentElement && x.parentElement.isContentEditable);
  function rendered(el) { const st = styleOf(el); return el.isConnected && st.display !== "none" && st.visibility !== "hidden"; }
  function faint(el) { // 사람 눈에 안 보이게 숨긴 칸인가
    const W = el.ownerDocument.defaultView || window, r = el.getBoundingClientRect();
    if (r.width <= 4 || r.height <= 4) return true;
    if (r.right + W.scrollX <= 0 || r.bottom + W.scrollY <= 0) return true; // 문서 왼쪽·위 바깥으로 밀어 둠
    for (let p = el, i = 0; p && p.nodeType === 1 && i < 5; p = p.parentElement, i++) {
      const st = styleOf(p);
      if (parseFloat(st.opacity) < 0.05) return true;
      if (p !== el) { const pr = p.getBoundingClientRect(); if ((pr.width <= 4 || pr.height <= 4) && (st.overflowX !== "visible" || st.overflowY !== "visible")) return true; }
    }
    return false;
  }
  const isReceiver = (x) => !!x && x.nodeType === 1 && !isSecret(x) && !x.disabled && !x.readOnly && (x.tagName === "TEXTAREA" || isEditRootEl(x));
  function areaFor(recv) { // 숨은 입력칸을 품은 보이는 글 영역(편집 불가, 충분히 큼, 다른 입력칸 없음)
    for (let p = recv.parentElement, i = 0; p && i < 6; p = p.parentElement, i++) {
      if (/^(BODY|HTML|FORM)$/.test(p.tagName) || p.isContentEditable) return null;
      if (!visible(p) || faint(p)) continue;
      const r = p.getBoundingClientRect();
      if (r.width < 80 || r.height < 24) continue;
      if (Array.from(p.querySelectorAll("input,select,textarea")).some((x) => x !== recv && (x.type || "") !== "hidden" && visible(x) && !faint(x))) return null;
      return p;
    }
    return null;
  }
  function receiverIn(area) { // 영역 안(또는 곁)의 숨은 입력칸
    for (const box of [area, area.parentElement]) {
      if (!box) continue;
      for (const x of box.querySelectorAll("textarea," + EDIT_SEL)) if (isReceiver(x) && rendered(x) && faint(x) && areaFor(x) === area) return x;
    }
    return null;
  }
  function perBlockCheck(p) { // p가 블록마다 편집기의 뿌리인가: 블록이 모두 '글쓰기 칸 하나뿐인 블록' 또는 그림·구분선이고 글쓰기 칸이 둘 이상
    if (p.isContentEditable || /^(HTML|FORM)$/.test(p.tagName) || (p.tagName === "BODY" && p.ownerDocument === document)) return null;
    const us = units(p);
    if (us.length < 2 || us.length > 3000) return null;
    let eds = 0, common = null;
    const labels = new Set();
    for (const u of us) {
      const roots = isEditRootEl(u) ? [u] : Array.from(u.querySelectorAll(EDIT_SEL)).filter(isEditRootEl);
      if (roots.length === 1 && !isSecret(roots[0]) && norm(u.textContent) === norm(roots[0].textContent)) {
        eds++;
        const lb = roots[0].getAttribute("aria-label") || roots[0].getAttribute("aria-labelledby") || "";
        if (lb) labels.add(lb);
        const cls = new Set(Array.from(roots[0].classList));
        common = common === null ? cls : new Set(Array.from(common).filter((c) => cls.has(c)));
        continue;
      }
      if (!roots.length && !norm(u.textContent) && (/^(IMG|HR|FIGURE)$/.test(u.tagName) || u.querySelector("img,svg,canvas,video,hr"))) continue;
      return null;
    }
    // 이름이 서로 다른 칸(제목 칸·본문 칸)이나 공통 이름표(class)가 없는 칸들은 따로인 입력칸으로 본다
    if (eds < 2 || labels.size >= 2) return null;
    const anyCls = us.some((u) => { const c = ceIn(u, false); return c && c.classList.length; });
    if (anyCls && (!common || !common.size)) return null;
    return p;
  }
  function perBlockRoot(ce, memo) {
    for (let p = ce.parentElement, i = 0; p && i < 4; p = p.parentElement, i++) {
      if (/^(HTML|FORM)$/.test(p.tagName) || p.isContentEditable) return null;
      let v;
      if (memo && memo.has(p)) v = memo.get(p); else { v = perBlockCheck(p); if (memo) memo.set(p, v); }
      if (v) return v;
      if (p.tagName === "BODY") return null;
    }
    return null;
  }
  function editorSwaps(list) { // 훑기 목록에서 바꿔 보일 것: 숨은 입력칸 → 보이는 영역, 블록마다 글쓰기 칸 → 편집기 뿌리
    const m = new Map(), memo = new Map();
    for (const el of list) {
      if (!el || el.nodeType !== 1) continue;
      if ((el.tagName === "TEXTAREA" || isEditRootEl(el)) && !isSecret(el) && rendered(el) && faint(el)) {
        const a = areaFor(el);
        if (a) { m.set(el, a); edKind.set(a, "hidden-input"); }
        continue;
      }
      if (isEditRootEl(el) && el.hasAttribute("contenteditable") && visible(el)) {
        const r = perBlockRoot(el, memo);
        if (r) { m.set(el, r); edKind.set(r, "per-block"); }
      }
    }
    return m;
  }
  function visText(el) { // 보이는 영역의 글(입력칸 안 글은 빼고)
    let s = "";
    const w = el.ownerDocument.createTreeWalker(el, 4);
    for (let t = w.nextNode(); t && s.length < 400; t = w.nextNode()) if (t.parentElement && !t.parentElement.closest("textarea,script,style")) s += t.nodeValue + " ";
    return s;
  }
  // 열린 shadow DOM(웹 컴포넌트) 읽기: web_text·web_outline이 shadow 안의 보이는 글도 읽는다(닫힌 shadow는 브라우저가 막아 알아볼 수 없다).
  // 따라 들어가는 깊이 한도를 넘는 영역만 읽지 못한 것으로 센다(shadow_skipped)
  const SHADOW_MAX_DEPTH = 8;
  function shadowDepth(el) { // el이 몇 겹의 shadow 안에 있나
    let d = 0, r = el.getRootNode && el.getRootNode();
    while (r && r.nodeType === 11 && r.host && d < 64) { d++; r = r.host.getRootNode(); }
    return d;
  }
  function shadowHosts(root) { // root 안(열린 shadow 안까지)의 shadow 주인 요소들
    const out = [];
    let seen = 0;
    const walk = (r, d) => {
      for (const h of r.querySelectorAll("*")) {
        if (++seen > 20000) return;
        if (h.shadowRoot) { out.push(h); if (d < SHADOW_MAX_DEPTH) walk(h.shadowRoot, d + 1); }
      }
    };
    walk(root, 0);
    return out;
  }
  const hasShadow = (el) => !!el.shadowRoot || shadowHosts(el).length > 0;
  // shadow 안까지 이어 읽은 보이는 글. shadow가 없는 가지는 브라우저가 계산한 글(innerText) 그대로 쓰고, shadow 주인과 그 조상만 직접 따라간다
  function flatText(root) {
    const mark = new Set(), hosts = shadowHosts(root);
    if (root.shadowRoot) hosts.push(root);
    for (const h of hosts) {
      for (let n = h; n && !mark.has(n);) { mark.add(n); n = n.parentNode && n.parentNode.nodeType === 11 ? n.parentNode.host : n.parentNode; }
    }
    let out = "";
    const brk = () => { if (out && !out.endsWith("\n")) out += "\n"; };
    const walk = (n, depth, vis) => {
      if (depth > 400 || out.length > 400000) return;
      if (n.nodeType === 3) { if (vis) out += n.nodeValue.replace(/\s+/g, " "); return; }
      if (n.nodeType !== 1 || /^(script|style|template|noscript|head|iframe|frame)$/i.test(n.tagName)) return;
      const cs = styleOf(n);
      if (cs.display === "none") return;
      const v = cs.visibility !== "hidden" && cs.visibility !== "collapse";
      const inline = /^(inline|contents|ruby)/.test(cs.display), cell = /^table-cell/.test(cs.display);
      if (n.tagName === "BR") { out += "\n"; return; }
      if (!mark.has(n) && n.tagName !== "SLOT") { // 이 가지에는 shadow가 없다
        if (v) { if (!inline && !cell) brk(); else if (cell && out && !/[\n\t]$/.test(out)) out += "\t"; out += String(n.innerText == null ? n.textContent : n.innerText); if (!inline && !cell) brk(); }
        return;
      }
      if (cell && out && !/[\n\t]$/.test(out)) out += "\t"; else if (!inline && !cell) brk();
      let list;
      if (n.tagName === "SLOT") { const a = n.assignedNodes({ flatten: true }); list = a.length ? a : Array.from(n.childNodes); }
      else if (n.shadowRoot && shadowDepth(n) < SHADOW_MAX_DEPTH) list = Array.from(n.shadowRoot.childNodes);
      else list = Array.from(n.childNodes);
      for (const c of list) walk(c, depth + 1, v);
      if (!inline && !cell) brk();
    };
    walk(root, 0, true);
    return out;
  }
  function shadowSkipped(root) { // 글을 읽지 못하고 건너뛴 열린 shadow 영역(글이 든 것, 깊이 한도 밖) 수
    let n = 0, seen = 0;
    const hasText = (sr, k) => { // 그 shadow 영역(안쪽 영역까지)에 글이 있나
      const w = (sr.ownerDocument || document).createTreeWalker(sr, 4);
      for (let t = w.nextNode(); t; t = w.nextNode()) if (t.nodeValue.trim() && t.parentElement && !t.parentElement.closest("style,script,template")) return true;
      if (k < 40) for (const h of sr.querySelectorAll("*")) if (h.shadowRoot && hasText(h.shadowRoot, k + 1)) return true;
      return false;
    };
    const walk = (r, d) => {
      for (const h of r.querySelectorAll("*")) {
        if (++seen > 20000) return;
        if (!h.shadowRoot) continue;
        if (d >= SHADOW_MAX_DEPTH) { if (hasText(h.shadowRoot, 0)) n++; } else walk(h.shadowRoot, d + 1);
      }
    };
    walk(root, 0);
    return n;
  }
  function focusReceiver(area) { // 사람처럼 글 영역의 끝을 눌러 편집기가 숨은 입력칸에 포커스를 주게 한다(안 되면 그 칸에 직접)
    const doc = area.ownerDocument, W = doc.defaultView || window;
    area.scrollIntoView({ block: "center", inline: "nearest" });
    const r = area.getBoundingClientRect(), x = r.left + r.width / 2, y = Math.max(r.top + 2, r.bottom - 6);
    let hit = topAt(doc, x, y);
    if (!hit || !area.contains(hit) || hit.closest("a,button,input,select,label,summary,[role=button],[role=link]")) hit = area; // 링크·단추는 누르지 않는다
    const base = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, view: W, button: 0 };
    for (const t of ["mousedown", "mouseup", "click"]) {
      try { hit.dispatchEvent(new MouseEvent(t, t === "click" ? Object.assign({}, base, { detail: 1 }) : Object.assign({}, base, { buttons: t === "mousedown" ? 1 : 0 }))); } catch (e) { /* 무시 */ }
    }
    const near = (a) => !!a && isReceiver(a) && faint(a) && (area.contains(a) || (!!area.parentElement && area.parentElement.contains(a)));
    let a = deepActive();
    if (!near(a)) { const rv = receiverIn(area); if (rv) { rv.focus(); a = deepActive(); } }
    return near(a) ? a : null;
  }

  // ---- 편집기 블록(문단·제목·목록·표·그림·매크로 상자) -------------------------------------------------
  function blockNodes(el) { // 편집 영역의 바로 아래 자식 중 보이는 블록(빈 글자 노드 제외)
    return Array.from(el.children).filter((c) => !/^(BR|SCRIPT|STYLE)$/.test(c.tagName) && (visible(c) || c.offsetHeight > 0 || c.textContent.trim()));
  }
  const ownText = (x) => Array.from(x.childNodes).some((n) => n.nodeType === 3 && n.nodeValue.trim());
  function decor(x) { // 블록 상자 안의 손잡이·아이콘: 가려 둔 것(aria-hidden)이거나 글·그림 없이 작은 것
    if (x.getAttribute("aria-hidden") === "true") return true;
    if (norm(x.textContent) || x.querySelector("img,video,canvas,[contenteditable]") || /^(IMG|HR|FIGURE)$/.test(x.tagName)) return false;
    const r = x.getBoundingClientRect();
    return r.width <= 32 && r.height <= 32;
  }
  const inner = (c) => blockNodes(c).filter((x) => !decor(x));
  function isWrapper(c) { // 글 없이 블록만 품은 상자(div·section 등). 글쓰기 칸·매크로 상자는 아니다
    if (!/^(DIV|SECTION|ARTICLE|MAIN)$/.test(c.tagName) || c.hasAttribute("contenteditable") || ownText(c)) return false;
    if (c.getAttribute("data-macro") || c.getAttribute("data-macro-name") || c.getAttribute("data-type")) return false;
    const k = inner(c);
    return k.length > 0 && k.every((x) => BLOCK.has(x.tagName) || /^(FIGURE|SECTION|ARTICLE|IMG)$/.test(x.tagName)
      || /^(block|list-item|table|flex|grid|flow-root)$/.test(styleOf(x).display));
  }
  // 블록 번호의 단위(5차 G25): 바로 아래 자식. 자식이 모두 감싸는 상자뿐이면(블록이 여러 겹 안에 있는 편집기) 안으로 들어간다.
  // 자식에 문단·제목 같은 블록이 하나라도 있으면 들어가지 않으므로 지금까지의 편집기 번호는 그대로다
  function units(el) {
    const hid = edKind.get(el) === "hidden-input"; // 숨은 입력칸은 블록이 아니다
    let list = blockNodes(el).filter((x) => !((x.tagName === "TEXTAREA" || hid) && isReceiver(x) && faint(x)));
    for (let d = 0; d < 6 && list.length && list.every(isWrapper); d++) list = list.flatMap(inner);
    return list;
  }
  function caretAfter(r, node) { // 블록 끝에 글자 커서(편집 불가 블록이면 그 뒤)
    if (node.isContentEditable && node.lastChild !== null) { r.selectNodeContents(node); r.collapse(false); }
    else { r.setStartAfter(node); r.collapse(true); }
  }
  function coreOf(c) { // 글 없이 블록 하나만 감싼 상자는 안의 블록으로 종류를 본다(블록마다 편집기의 블록 상자 등)
    let x = c;
    for (let i = 0; i < 4 && /^(DIV|SECTION|ARTICLE)$/.test(x.tagName) && !ownText(x) && !x.getAttribute("data-macro"); i++) {
      const k = inner(x);
      if (k.length !== 1) break;
      x = k[0];
    }
    return x;
  }
  function blockInfo(c, i, base, soft) {
    const x = coreOf(c), t = x.tagName.toLowerCase();
    const macro = c.getAttribute("data-macro") || c.getAttribute("data-macro-name") || c.getAttribute("data-type") || "";
    const type = macro ? "macro:" + macro : /^h[1-6]$/.test(t) ? "heading" : (base && isStyledHead(x, base)) ? "heading" : t === "p" ? "paragraph" : /^(ul|ol)$/.test(t) ? "list"
      : t === "table" ? "table" : (t === "figure" || t === "img" || c.querySelector("img,svg,canvas")) && !c.textContent.trim() ? "image"
      : t === "pre" ? "code" : t === "hr" ? "divider" : (t === "div" && !x.querySelector("div,p,h1,h2,h3,h4,h5,h6,ul,ol,table,pre,blockquote")) ? "paragraph" : t;
    const d = { block: i + 1, type, text: trim(c.innerText || c.textContent || "", 80) };
    const pics = c.querySelectorAll("img,svg").length;
    if (pics) d.pictures = pics;
    if (type === "list") { // 목록은 항목까지 번호를 준다(3.2 = 3번 블록의 둘째 항목): 항목 단위로 넣고 고칠 때 쓴다
      const items = listItems(x);
      d.items = items.slice(0, 30).map((li, k) => ({ item: (i + 1) + "." + (k + 1), text: trim(li.innerText || li.textContent || "", 60) }));
      if (items.length > 30) d.more_items = items.length - 30;
    }
    if (!soft && (c.isContentEditable === false || c.getAttribute("contenteditable") === "false")) d.locked = true;
    return d;
  }
  function blockList(el) {
    const k = edKind.get(el), base = baseSize(el);
    return units(el).map((c, i) => blockInfo(c, i, base, !!k));
  }
  function listItems(list) { return Array.from(list.children).filter((x) => x.tagName === "LI"); }
  function parseBlock(v) { // 3 → {block:3}, "3.2" → {block:3, item:2}
    const m = String(v == null ? "" : v).trim().match(/^(\d+)(?:\.(\d+))?$/);
    return m ? { block: Number(m[1]), item: m[2] ? Number(m[2]) : 0 } : { block: NaN, item: 0 };
  }
  function itemTexts(el) { // 모든 목록 항목 글(항목이 사라졌는지 대조용)
    return units(el).filter((b) => /^(UL|OL)$/.test(b.tagName)).flatMap((b) => listItems(b).map((li) => norm(li.textContent)));
  }
  // 목록 항목 앞뒤에 넣기(F5): 항목을 더하면 같은 목록에, 문단·표 같은 블록이면 목록을 그 자리에서 나눈다. 다른 항목은 그대로인지 확인한다.
  async function insertAtItem(el, at, mode, frag, cleanHtml, plain, args) {
    const doc = el.ownerDocument, sel = (doc.defaultView || window).getSelection();
    const list = units(el)[at.block - 1];
    if (!list || !/^(UL|OL)$/.test(list.tagName)) return err("bad_block", "블록 " + at.block + "은(는) 목록이 아닙니다. web_blocks로 다시 보세요.");
    const items = listItems(list), li = items[at.item - 1];
    if (!li) return err("bad_block", "항목 " + args.block + "이(가) 없습니다(" + at.block + ".1~" + at.block + "." + items.length + ").");
    const beforeItems = itemTexts(el), beforeBlocks = units(el).length;
    const onlyItems = Array.from(frag.childNodes).every((c) => (c.nodeType === 3 && !c.nodeValue.trim()) || (c.tagName && /^(UL|OL|LI)$/.test(c.tagName)));
    const newLis = onlyItems ? Array.from(frag.querySelectorAll("li")).filter((x) => !x.parentElement.closest("li")) : [];
    el.focus();
    const caret = (node, end) => { const r = doc.createRange(); r.selectNodeContents(node); r.collapse(!end); sel.removeAllRanges(); sel.addRange(r); };
    let method = "";
    if (onlyItems && newLis.length) {
      let anchor = mode === "after" ? li : items[at.item - 2], rest = newLis;
      if (!anchor) { // 첫 항목 앞: 그 항목 맨 앞에서 새 줄을 만들면 위에 빈 항목이 생긴다
        caret(li, false);
        doc.execCommand("insertParagraph");
        anchor = listItems(list)[0];
        caret(anchor, false);
        try { doc.execCommand("insertHTML", false, newLis[0].innerHTML); } catch (e) { /* 아래 확인 */ }
        rest = newLis.slice(1);
      }
      for (const x of rest) {
        caret(anchor, true);
        doc.execCommand("insertParagraph");
        const now = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
        const nli = now && now.closest("li");
        if (!nli || nli === anchor) break;
        try { doc.execCommand("insertHTML", false, x.innerHTML); } catch (e) { /* 아래 확인 */ }
        anchor = nli;
      }
      method = "list_items";
    } else { // 블록 내용: 항목 끝에서 새 줄 → 빈 항목에서 한 번 더(목록 밖으로 나가며 목록이 나뉨) → 그 자리에 붙여 넣기
      const target = mode === "after" ? li : items[at.item - 2];
      if (mode === "before" && !target) { // 첫 항목 앞 = 목록 앞
        return err("bad_args", "첫 항목 앞에는 블록 " + at.block + " 앞(mode before, block=" + at.block + ")으로 넣으세요.");
      }
      caret(target, true);
      doc.execCommand("insertParagraph");
      doc.execCommand("insertParagraph");
      const host = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
      if (!host || host.closest("li")) {
        try { doc.execCommand("undo"); doc.execCommand("undo"); } catch (e) { /* 무시 */ }
        return err("unsupported", "이 편집기에서는 목록을 나눌 수 없었습니다(아무것도 바꾸지 않음). 목록 뒤(mode after, block=" + at.block + ")에 넣거나 사용자에게 물으세요.");
      }
      try {
        const dt = new DataTransfer(); dt.setData("text/html", cleanHtml); dt.setData("text/plain", plain);
        el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
        await sleep(150);
        method = "paste";
      } catch (e) { /* 다음 방법 */ }
      if (!norm(el.textContent).includes(norm(frag.textContent))) {
        try { doc.execCommand("insertHTML", false, cleanHtml); method = "insertHTML"; } catch (e) { /* 아래 확인 */ }
        await sleep(150);
      }
    }
    await sleep(100);
    const after = itemTexts(el);
    const lost = beforeItems.filter((t) => t && !after.includes(t));
    const text_present = norm(el.textContent).includes(norm(frag.textContent));
    if (lost.length || !text_present) {
      return err("verify_failed", (lost.length ? "다른 목록 항목 " + lost.length + "개가 사라졌습니다" : "넣은 글이 보이지 않습니다")
        + ". 실행 취소(web_press Ctrl+Z)로 되돌리고 사용자에게 알리세요.", { lost: lost.slice(0, 5) });
    }
    return { ok: true, method, verified: true, item: args.block, blocks: blockList(el).slice(0, 40), added_blocks: units(el).length - beforeBlocks };
  }
  // 블록 안 글자 찾아 바꾸기(F5): 블록(또는 목록 항목)을 통째로 바꾸지 않고 그 글자만
  function edNeed(args, kinds) { // 블록 도구가 쓰는 편집기(5차 G25: 블록마다·숨은 입력칸 편집기 포함). kinds: 이 동작을 할 수 있는 편집기 종류
    const el0 = lookup(args.ref);
    if (el0) editorOf(el0);
    const n = need(args, ["edit"]);
    if (n.e) return n;
    const ed = editorOf(n.el);
    if (!ed) return { e: err("not_rich", "서식 있는 편집 영역(rich=true)에서만 씁니다." + blockedNote()) };
    if (kinds && !kinds.includes(ed.kind)) return { e: err("unsupported", "이 편집기(" + ed.kind + ")에서는 이 동작을 하지 않습니다(아무것도 바꾸지 않음). web_insert_rich로 넣거나 사용자에게 물으세요.") };
    return { el: n.el, ed };
  }
  function replace_text(args) {
    const n = edNeed(args, ["contenteditable", "frame", "per-block"]);
    if (n.e) return n.e;
    const el = n.el;
    const at = parseBlock(args.block), find = String(args.find || ""), repl = String(args.replace == null ? "" : args.replace);
    if (!find) return err("bad_args", "find(찾을 글자)가 비었습니다.");
    let scope = units(el)[at.block - 1];
    if (!scope) return err("bad_block", "블록 " + args.block + "이(가) 없습니다.");
    if (at.item) { scope = listItems(scope)[at.item - 1]; if (!scope) return err("bad_block", "항목 " + args.block + "이(가) 없습니다."); }
    const doc = el.ownerDocument, sel = (doc.defaultView || window).getSelection();
    const w = doc.createTreeWalker(scope, 4);
    const hits = [];
    for (let t = w.nextNode(); t; t = w.nextNode()) { let i = -1; while ((i = t.nodeValue.indexOf(find, i + 1)) >= 0) hits.push([t, i]); }
    if (!hits.length) {
      return err(norm(scope.textContent).includes(norm(find)) ? "split_text" : "not_found", norm(scope.textContent).includes(norm(find))
        ? "찾는 글자가 여러 서식(굵게 등)에 걸쳐 있어 바꿀 수 없습니다. 더 짧게 찾거나 web_insert_rich로 그 블록만 바꾸세요." : "블록 " + args.block + "에서 '" + trim(find, 40) + "'를 찾지 못했습니다.");
    }
    if (hits.length > 1 && !args.all) return err("ambiguous", "블록 " + args.block + "에 '" + trim(find, 40) + "'가 " + hits.length + "곳 있습니다. 더 길게 찾거나 all=true로 모두 바꾸세요.");
    const otherKeys = units(el).filter((b) => !b.contains(scope) && b !== scope).map(blockKey);
    (editRoot(hits[0][0].parentElement) || el).focus(); // 블록마다 편집기면 그 블록의 글쓰기 칸
    for (const [t, i] of hits.reverse()) {
      const r = doc.createRange(); r.setStart(t, i); r.setEnd(t, i + find.length); sel.removeAllRanges(); sel.addRange(r);
      if (repl) doc.execCommand("insertText", false, repl); else doc.execCommand("delete");
    }
    const others = units(el).filter((b) => !b.contains(sel.anchorNode)).map(blockKey);
    const intact = otherKeys.every((k) => others.includes(k));
    const now = scope.isConnected ? norm(scope.textContent) : "";
    const ok = intact && (!repl || now.includes(norm(repl)));
    return ok ? { ok: true, replaced: hits.length, verified: true, text: trim(scope.textContent, 120) }
      : err("verify_failed", "바꾼 뒤 확인이 맞지 않습니다(다른 블록이 바뀌었거나 새 글자가 없음). 실행 취소로 되돌리고 사용자에게 알리세요.");
  }
  function blocks(args) {
    const n = edNeed(args, null);
    if (n.e) return n.e;
    const list = blockList(n.el);
    const res = { ok: true, blocks: list.slice(0, 120), total: list.length };
    if (n.ed.kind !== "contenteditable") res.editor = n.ed.kind;
    return res;
  }
  function blockKey(c) { // 블록 비교용(선택 표시 같은 겉모양 변화는 무시): 태그 + 글자 + 안의 입력칸 값
    const vals = Array.from(c.querySelectorAll("textarea,input")).map((x) => x.value).join("|");
    return c.tagName + ":" + norm(c.textContent) + ":" + norm(vals) + ":" + c.querySelectorAll("img,svg").length;
  }
  function removeBlock(el, node) {
    const doc = el.ownerDocument, sel = doc.getSelection();
    const sig = blockInfo(node, units(el).indexOf(node));
    const others = units(el).filter((c) => c !== node).map(blockKey);
    const intact = () => { const left = units(el).map(blockKey); return left.length === others.length && others.every((o, i) => left[i] === o); };
    el.focus();
    const r = doc.createRange(); r.selectNode(node); sel.removeAllRanges(); sel.addRange(r);
    try { doc.execCommand("delete"); } catch (e) { /* 아래 확인 */ }
    if (!node.isConnected && intact()) return { ok: true, deleted: sig, method: "delete" };
    if (!node.isConnected || !intact()) { // 지우기 명령이 옆 블록까지 건드렸으면 되돌린다
      try { doc.execCommand("undo"); } catch (e) { /* 무시 */ }
    }
    if (!node.isConnected) { // 되돌리기로 원래 노드가 돌아오지 않았으면 같은 글자의 블록을 찾는다
      const same = units(el).filter((c) => blockKey(c) === blockKey(node));
      if (same.length === 1) node = same[0];
    }
    if (node.isConnected) { // 블록을 직접 뗀다(편집기에 input 이벤트로 알림)
      node.remove();
      el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContent" }));
    }
    return intact() ? { ok: true, deleted: sig, method: "remove" }
      : err("verify_failed", "그 블록을 지우면서 다른 블록도 바뀌었습니다. 실행 취소(Ctrl+Z)로 되돌리고 사용자에게 알리세요.");
  }
  function delete_block(args) {
    const n = edNeed(args, ["contenteditable", "frame"]);
    if (n.e) return n.e;
    const bl = units(n.el), node = bl[Number(args.block) - 1];
    if (!node) return err("bad_block", "블록 번호 " + args.block + "이(가) 없습니다(1~" + bl.length + ").");
    const before = bl.length;
    const r = removeBlock(n.el, node);
    if (!r.ok) return r;
    return { ok: true, deleted: r.deleted, verified: units(n.el).length === before - 1, blocks: blockList(n.el).slice(0, 40) };
  }

  // 그림 붙이기: 페이지 안에서 만든 DataTransfer에 그림 파일을 담아 paste 이벤트로(사용자 클립보드는 쓰지 않음)
  async function paste_image(args) {
    const n = edNeed(args, ["contenteditable", "frame", "per-block"]);
    if (n.e) return n.e;
    const el = n.el;
    const b64 = String(args.png_base64 || "");
    if (!b64 || b64.length > 15000000 || !B64.test(b64)) return err("bad_image", "그림이 없거나 너무 크거나 그림 바이트(base64)가 아닙니다.");
    const doc = el.ownerDocument, W = doc.defaultView || window, sel = W.getSelection();
    const bl = units(el), at = args.block ? bl[Number(args.block) - 1] : null;
    const r = doc.createRange();
    let host = el;
    if (n.ed.kind === "per-block") { // 블록마다 편집기: 그 블록(없으면 마지막 글쓰기 블록)의 글쓰기 칸 끝
      let ce = at ? ceIn(at, true) : null;
      for (let i = bl.length - 1; !ce && !at && i >= 0; i--) ce = ceIn(bl[i], true);
      if (!ce) return err("unsupported", "그 블록에는 글자 커서를 둘 수 없습니다(그림 블록 등). 다른 블록 번호를 주세요.");
      host = ce; ce.focus(); r.selectNodeContents(ce); r.collapse(false);
    } else {
      el.focus();
      if (at) caretAfter(r, at); else { r.selectNodeContents(el); r.collapse(false); }
    }
    sel.removeAllRanges(); sel.addRange(r);
    const before = el.querySelectorAll("img").length;
    const bin = atob(b64), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const mime = /^image\/(png|jpeg|gif|webp)$/.test(String(args.mime || "")) ? String(args.mime) : "image/png";
    const file = new File([bytes], String(args.name || "image.png"), { type: mime });
    let method = "";
    try {
      const dt = new DataTransfer();
      dt.items.add(file);
      host.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      for (let i = 0; i < 20 && el.querySelectorAll("img").length <= before; i++) await sleep(100);
      if (el.querySelectorAll("img").length > before) method = "paste";
    } catch (e) { /* 다음 방법 */ }
    if (!method) {
      sel.removeAllRanges(); sel.addRange(r);
      try { doc.execCommand("insertHTML", false, '<img src="data:' + mime + ';base64,' + b64 + '" alt="' + trim(args.alt || "그림", 60).replace(/"/g, "") + '">'); } catch (e) { /* 아래 확인 */ }
      await sleep(150);
      if (el.querySelectorAll("img").length > before) method = "insertHTML";
    }
    if (!method) return err("insert_failed", "편집기가 그림 붙여넣기·삽입을 받지 않았습니다. 그 제품의 그림 넣기 기능(단추·메뉴)을 쓰세요.");
    return { ok: true, method, verified: true, images: el.querySelectorAll("img").length - before };
  }

  // ---- 원본 글을 구조로 읽기(G24: web_outline·web_read_blocks) ------------------------------------------
  // 페이지(또는 요소)를 블록(제목·문단·목록·표·인용·코드·그림)으로 나눠 문서 순서대로 번호를 붙인다. 읽기만 하고 페이지를 바꾸지 않는다.
  // 특정 사이트 규칙은 없다. 본문 밖(메뉴·광고·댓글·떠 있는 것)은 의미 태그·역할, 이름표와 id·class 낱말, 고정 위치,
  // 첫 제목 앞의 링크 덩어리로만 가린다. 페이지의 글·속성은 데이터로만 쓴다.
  const PIC_MIN = 32; // 이보다 작은 그림(아이콘·이모티콘)은 그림 블록으로 세지 않는다
  const O_DROP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "TITLE", "META", "LINK", "INPUT", "TEXTAREA", "SELECT", "BUTTON",
    "OPTION", "DATALIST", "AUDIO", "MAP", "AREA", "HR", "PROGRESS", "METER", "SOURCE", "TRACK"]);
  const O_BLOCKS = "p,div,h1,h2,h3,h4,h5,h6,ul,ol,dl,li,table,blockquote,pre,section,article,figure,figcaption,header,footer,nav,aside,main,"
    + "form,fieldset,details,address,iframe,video";
  const O_RICH = "h1,h2,h3,h4,h5,h6,table,pre,blockquote,figure,iframe,video"; // 이런 것이 든 목록·표·인용은 통로로 보고 안을 따로 나눈다
  const O_HEAD = "h1,h2,h3,h4,h5,h6,[role=heading]";
  const O_APART = /^(ad|fixed|popup)$/; // 앞뒤 글과 이어지지 않는 덩어리(제목 바로 뒤에 있어도 그 제목의 글이 아니다)
  const LINK_MAX = 2000; // 이보다 긴 주소는 잘라 주지 않고(잘린 주소는 틀린 주소다) 떼고 글만 적는다. 뗀 수는 omitted로 알린다
  // 제목 옆에 붙는 편집·복사 같은 도구 단추의 이름. 제목 안의 다른 단추 글은 제목의 글이다(눌러 펼치는 질문 목록 등)
  const O_TOOL = new RegExp("^[\\[(]?\\s*(?:(?:이|내용|원본|링크|주소|코드|제목|구역|문단)\\s*)*(?:편집|수정|삭제|복사|공유|링크|고정|접기|펼치기|더\\s*보기|닫기|열기|숨기기|보이기|인쇄|신고|위로)"
    + "(?:하기)?\\s*[\\])]?$|^[\\[(]?\\s*(?:edit|copy|share|link|permalink|delete|remove|pin|expand|collapse|toggle|show|hide|more|close|open|print|report|top)"
    + "(?: (?:this|source|section|link|code|more|less|all|to top))*\\s*[\\])]?$|^[#¶§+×✕✎⋮…−-]$", "i");
  const O_AD = new Set(["ad", "ads", "advert", "adverts", "advertisement", "advertising", "adsense", "adsbygoogle", "adbox", "adslot",
    "sponsor", "sponsored", "sponsors"]);
  const O_COMMENT = new Set(["comment", "comments", "reply", "replies"]);
  const O_NAV = new Set(["nav", "navbar", "navigation", "menu", "menubar", "gnb", "lnb", "snb", "breadcrumb", "breadcrumbs"]);
  const O_SIDE = new Set(["sidebar"]);
  const O_FOOT = new Set(["footer"]);
  // 'has-sidebar'·'menu-open'·'ad-free'처럼 상태를 적은 이름은 덩어리 이름이 아니다
  const O_STATE = new Set(["has", "with", "no", "without", "open", "opened", "close", "closed", "toggle", "active", "hidden", "show", "free",
    "enabled", "disabled", "is", "on", "off"]);
  const styleOf = (el) => (el.ownerDocument.defaultView || window).getComputedStyle(el);
  const isBold = (st) => parseInt(st.fontWeight, 10) >= 600;
  const keepsLines = (st) => /^(pre|break-spaces)/.test(st.whiteSpace);
  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); };
  const sigOf = (b) => hash(b.kind + "|" + (b.plain || "")); // 블록 하나의 지문(종류 + 글). 번호가 같은 블록인지 다시 볼 때 쓴다

  function shown(el, st) { // 그려지는 요소인가(display:none·visibility:hidden·접힌 details 안은 아니다)
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    if (st.display === "contents") return true;
    return el.getClientRects().length > 0 && (!el.checkVisibility || el.checkVisibility()); // 접힌 details 안은 크기가 있어도 그려지지 않는다
  }
  function kids(el, st) { // 그려지는 자식들: 접힌 details는 이름(summary)만, 그리기를 끈 상자(content-visibility:hidden)는 없음
    if (st.contentVisibility === "hidden") return [];
    // 열린 shadow(웹 컴포넌트): 화면에 그려지는 것은 shadow 안쪽이다. 자리(slot)에는 바깥(빛 DOM)에서 들어온 것이 그려진다
    if (el.tagName === "SLOT") { const a = el.assignedNodes({ flatten: true }); return a.length ? a : Array.from(el.childNodes); }
    if (el.shadowRoot && shadowDepth(el) < SHADOW_MAX_DEPTH) return Array.from(el.shadowRoot.childNodes);
    if (el.tagName !== "DETAILS" || el.open) return Array.from(el.childNodes);
    const name = el.querySelector(":scope > summary");
    return name ? [name] : [];
  }
  // 글로 싣지 않는 요소인가. 단추는 싣지 않지만, 제목·summary 안의 단추 글은 그 제목의 글이고(도구 단추만 뺀다), 제목을 품은 단추는 통로로 본다
  function dropped(el, tag) {
    if (tag !== "BUTTON") return O_DROP.has(tag);
    if (el.querySelector(O_HEAD)) return false;
    const host = el.closest(O_HEAD + ",summary");
    if (!host) return true;
    const t = trim(el.innerText, 200);
    return O_TOOL.test(t) && t !== trim(host.innerText, 200);
  }
  // 이 안에서 글로 싣지 못한 것의 수: 단추 글, 너무 길어 뗀 링크 주소, 소리. 빠진 것이 있으면 결과의 omitted로 알린다
  function losses(nodes, link) {
    const c = {}, SEL = "button,a[href],audio", add = (k) => { c[k] = (c[k] || 0) + 1; };
    const look = (x) => {
      const tag = x.tagName.toUpperCase();
      const k = tag === "BUTTON" ? dropped(x, tag) && "buttons" : tag === "AUDIO" ? "audio" : linkUrl(x).length > LINK_MAX && "links";
      if (k && shown(x, styleOf(x)) && (k === "audio" || String(x.innerText || "").trim() || Array.from(x.querySelectorAll("img,svg,canvas")).some(picInfo))) add(k);
    };
    for (const n of nodes) {
      if (n.nodeType !== 1) continue;
      if (n.matches(SEL)) look(n);
      n.querySelectorAll(SEL).forEach(look);
    }
    if (link && linkUrl(link).length > LINK_MAX) add("links");
    return c;
  }
  const sumUp = (to, c) => { for (const k of Object.keys(c || {})) to[k] = (to[k] || 0) + c[k]; return to; };
  function picInfo(el) { // 그림 블록으로 셀 요소면 {tag, w, h, alt, pending}, 아니면 null
    const tag = el.localName;
    if (tag !== "img" && tag !== "svg" && tag !== "canvas") return null;
    const r = el.getBoundingClientRect(), w = Math.round(r.width), h = Math.round(r.height);
    const svgTitle = tag === "svg" ? el.querySelector(":scope > title") : null;
    const alt = trim(tag === "img" ? el.getAttribute("alt") || el.getAttribute("title") || ""
      : el.getAttribute("aria-label") || (svgTitle ? svgTitle.textContent : ""), 60);
    if (w >= PIC_MIN && h >= PIC_MIN) return { tag, w, h, alt };
    if (tag !== "img" || !el.getClientRects().length) return null;
    // 늦게 불러오는 그림: 아직 주소를 받지 못해 자리가 작아도 그림으로 센다(속성에 적힌 크기가 아이콘만 하면 빼고)
    const later = ["data-src", "data-lazy-src", "data-original"].map((a) => el.getAttribute(a)).find(Boolean);
    const pending = (later && later !== el.getAttribute("src")) || (el.getAttribute("loading") === "lazy" && !el.complete);
    const aw = parseInt(el.getAttribute("width"), 10) || 0, ah = parseInt(el.getAttribute("height"), 10) || 0;
    if (!pending || (aw && aw < PIC_MIN) || (ah && ah < PIC_MIN)) return null;
    return { tag, w: aw, h: ah, alt, pending: true };
  }
  function linkUrl(el) { // 링크 주소(http·https·mailto만. 같은 글 안의 자리 링크는 뺀다)
    try {
      const u = new URL(el.href), here = el.ownerDocument.location;
      if (!/^(https?|mailto):$/.test(u.protocol)) return "";
      if (u.hash && u.origin + u.pathname + u.search === here.origin + here.pathname + here.search) return "";
      return u.href;
    } catch (e) { return ""; }
  }
  function linkOf(el) { const u = linkUrl(el); return u.length > LINK_MAX ? "" : u; } // 글에 적을 주소
  // 글 조각으로 푼다: {t, b(굵게), a(링크 주소), c(코드), l(링크 안)} 또는 {nl: 1}(줄바꿈). base는 블록 자체가 굵은 글인지
  function inlineSegs(nodes, pre, base, link) {
    const segs = [];
    (function walk(list, m) {
      for (const n of list) {
        if (n.nodeType === 3) {
          if (m.pre) n.nodeValue.split("\n").forEach((ln, k) => { if (k) segs.push({ nl: 1 }); if (ln) segs.push({ t: ln, b: m.b, a: m.a, c: m.c, l: m.l }); });
          else if (n.nodeValue) segs.push({ t: n.nodeValue.replace(/\s+/g, " "), b: m.b, a: m.a, c: m.c, l: m.l });
          continue;
        }
        if (n.nodeType !== 1) continue;
        const tag = n.tagName.toUpperCase();
        if (tag === "BR") { segs.push({ nl: 1 }); continue; }
        if (dropped(n, tag) || /^(IMG|SVG|CANVAS|IFRAME|FRAME|VIDEO|OBJECT|EMBED)$/.test(tag)) continue; // 글 속의 작은 그림은 싣지 않는다
        const st = styleOf(n);
        if (st.display === "none" || st.visibility === "hidden") continue;
        const blk = !/^(inline|contents|ruby)/.test(st.display), link = tag === "A" && n.hasAttribute("href");
        if (blk) segs.push({ nl: 1 });
        walk(kids(n, st), { pre: keepsLines(st), b: m.b || (!base && isBold(st)), a: m.a || (link ? linkOf(n) : ""), l: m.l || link,
          c: m.c || tag === "CODE" || tag === "KBD" || tag === "SAMP" });
        if (blk) segs.push({ nl: 1 });
      }
    })(nodes, { pre: !!pre, b: false, a: link ? linkOf(link) : "", c: false, l: !!link });
    return segs;
  }
  function segsText(segs, md) { // 조각을 글로. md면 굵게(**)·링크([글](주소))·코드(`) 표시를 넣는다
    let out = "";
    for (let i = 0; i < segs.length;) {
      const s = segs[i];
      if (s.nl) { out += "\n"; i++; continue; }
      let t = s.t, j = i + 1;
      while (j < segs.length && !segs[j].nl && segs[j].b === s.b && segs[j].a === s.a && segs[j].c === s.c) t += segs[j++].t;
      i = j;
      const core = t.trim();
      if (!md || !core || !(s.b || s.a || s.c)) { out += t; continue; }
      let w = s.c ? "`" + core + "`" : core;
      if (s.b) w = "**" + w + "**";
      if (s.a) w = "[" + w + "](" + s.a + ")";
      out += (/^\s/.test(t) ? " " : "") + w + (/\s$/.test(t) ? " " : "");
    }
    return out.split("\n").map((ln) => ln.replace(/[ \t ]+/g, " ").trim()).filter(Boolean).join("\n");
  }
  function linkStat(segs) { // 글 가운데 링크가 차지하는 양(메뉴처럼 링크뿐인 덩어리를 알아보는 데 쓴다)
    let n = 0, chars = 0, total = 0, prev = false;
    for (const s of segs) {
      if (s.nl) { prev = false; continue; }
      const k = s.t.replace(/\s+/g, "").length;
      total += k;
      if (s.l) { chars += k; if (!prev && k) n++; }
      if (k) prev = !!s.l;
    }
    return { n, chars, total };
  }
  const isList = (n) => /^(UL|OL)$/.test(n.tagName);
  function listLines(list, md, depth, keep) { // 목록의 줄들. md면 '- '·'1. ' 표시와 들여쓰기를 넣는다. 숨긴 항목·숨긴 안쪽 목록은 뺀다
    const lines = [], ordered = list.tagName === "OL", pad = "  ".repeat(depth);
    let k = parseInt(list.getAttribute("start"), 10) || 1;
    const put = (nodes, st, mark) => {
      const segs = inlineSegs(nodes, keepsLines(st), isBold(st));
      if (keep) { for (const s of segs) keep.push(s); keep.push({ nl: 1 }); }
      const t = segsText(segs, md);
      if (t) lines.push(md ? pad + mark + t.replace(/\n/g, "\n" + pad + (mark ? "  " : "")) : t);
    };
    const sub = (n) => { for (const ln of listLines(n, md, depth + 1, keep)) lines.push(ln); };
    for (const n of Array.from(list.childNodes)) {
      if (n.nodeType === 3 && n.nodeValue.trim()) put([n], styleOf(list), "");
      if (n.nodeType !== 1) continue;
      const st = styleOf(n);
      if (!shown(n, st)) continue;
      if (isList(n)) { sub(n); continue; } // 목록 바로 아래의 목록(편집기의 들여쓰기가 이렇게 만든다): 앞 항목의 안쪽 목록
      if (n.tagName !== "LI") { put([n], st, ""); continue; } // 항목 사이에 놓인 글
      put(Array.from(n.childNodes).filter((x) => !(x.nodeType === 1 && isList(x))), st, ordered ? k + ". " : "- ");
      k++;
      for (const x of Array.from(n.children)) if (isList(x) && shown(x, styleOf(x))) sub(x);
    }
    return lines;
  }
  function tableRows(tb) { // 표의 보이는 행과 칸. 안 보이지만 자리를 차지하는 칸은 null(빈 칸)
    const rows = [];
    for (const tr of Array.from(tb.rows)) {
      if (!shown(tr, styleOf(tr))) continue;
      rows.push(Array.from(tr.cells).map((c) => [c, styleOf(c)]).filter((x) => x[1].display !== "none").map((x) => (shown(x[0], x[1]) ? x[0] : null)));
    }
    return rows;
  }
  function tableLines(tb, md) { // 표의 줄들(한 줄 = 한 행). md면 '| 칸 | 칸 |'
    const lines = [];
    const put = (c) => { const st = styleOf(c); return segsText(inlineSegs(c.childNodes, keepsLines(st), isBold(st)), md).replace(/\n/g, " "); };
    const name = tb.caption && shown(tb.caption, styleOf(tb.caption)) ? put(tb.caption) : "";
    if (name) lines.push(name);
    for (const row of tableRows(tb)) {
      const cells = row.map((c) => (c ? put(c) : ""));
      if (cells.some(Boolean)) lines.push(md ? "| " + cells.join(" | ") + " |" : cells.join(" | "));
    }
    return lines;
  }
  function nameWords(el) { // id·class 이름의 낱말들(상태를 적은 이름은 뺀다)
    const out = [];
    for (const name of ((el.getAttribute("id") || "") + " " + (el.getAttribute("class") || "")).split(/\s+/)) {
      if (!name) continue;
      const w = name.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
      if (!w.some((x) => O_STATE.has(x))) for (const x of w) out.push(x);
    }
    return out;
  }

  // root 안을 블록으로 나눈다. 블록: {el, kind, level, plain, pic, nodes, out: {root, why}|null, scopes, ...}
  function scanBlocks(root) {
    const list = [];
    const frameBody = (f) => { try { return f.contentDocument && f.contentDocument.body; } catch (e) { return null; } };
    function textLen(el, d) { // 화면에 보이는 글자 수. 같은 출처 프레임 안의 글도 센다(본문이 통째로 프레임 안에 있는 페이지가 있다)
      if (/^(IFRAME|FRAME)$/i.test(el.tagName)) { const b = frameBody(el); return b && d < 3 ? textLen(b, d + 1) : 0; }
      let n = String((el.innerText == null ? el.textContent : el.innerText) || "").length;
      for (const f of el.querySelectorAll("iframe,frame")) if (f.getClientRects().length) n += textLen(f, d);
      return n;
    }
    const rootLen = textLen(root, 0), early = {};
    const add = (rec, ctx) => { rec.out = ctx.out; rec.scopes = ctx.scopes; rec.lost = rec.lost || {}; list.push(rec); };
    const lose = (c) => sumUp(list.length ? list[list.length - 1].lost : early, c); // 블록이 되지 못하고 빠진 것은 바로 앞 블록에 달아 센다
    const plainInside = (el, sel) => !el.querySelector(sel) && !Array.from(el.querySelectorAll("img,svg,canvas")).some(picInfo);
    const small = (el) => textLen(el, 0) <= rootLen / 2; // 페이지 글의 절반을 넘는 덩어리는 '본문 밖'일 수 없다(전체를 감싼 틀)

    function outsideWhy(el, st, tag) {
      const role = (el.getAttribute("role") || "").toLowerCase(), label = el.getAttribute("aria-label") || "";
      const words = nameWords(el), has = (set) => words.some((x) => set.has(x));
      if ((/광고|스폰서|advertisement|sponsored/i.test(label) || has(O_AD)) && small(el)) return "ad";
      if ((/댓글|덧글|comments?/i.test(label) || has(O_COMMENT)) && small(el)) return "comments";
      if (tag === "NAV" || /^(navigation|menu|menubar)$/.test(role) || (has(O_NAV) && small(el))) return "nav";
      const up = el.parentElement, inBody = !!up && !!up.closest("article,main,section,[role=main]");
      if (role === "banner" || (tag === "HEADER" && !inBody)) return "header";
      if (role === "contentinfo" || (tag === "FOOTER" && !inBody) || (has(O_FOOT) && small(el))) return "footer";
      if (role === "complementary" || (has(O_SIDE) && small(el))) return "aside";
      if (tag === "ASIDE" && !(up && up.closest("article,main,[role=main]"))) return "aside"; // 글 안의 aside(참고 상자 등)는 본문으로 둔다
      if (role === "dialog" || role === "alertdialog" || tag === "DIALOG") return "popup";
      if (st.position === "fixed") { // 화면에 떠 있는 띠·단추. 스크롤하면 붙는 것(sticky)은 글의 흐름 안에 자리가 있으므로 본문이다(붙는 소제목 등)
        const r = el.getBoundingClientRect(), W = el.ownerDocument.defaultView || window;
        if (r.width * r.height < 0.5 * W.innerWidth * W.innerHeight) return "fixed";
      }
      return "";
    }
    function textBlock(nodes, ctx, host, st) { // 블록 사이에 놓인 글(문단)
      const base = isBold(st), link = host.closest("a[href]"), segs = inlineSegs(nodes, keepsLines(st), base, link), plain = segsText(segs, false);
      const lost = losses(nodes, plain ? link : null);
      if (!plain) return void lose(lost);
      const rec = { el: host, kind: "p", plain, nodes, links: linkStat(segs), lost };
      if (plain.length <= 80 && (base || segs.every((s) => s.nl || s.b || !s.t.trim()))) rec.bold = true; // 굵은 글씨뿐인 짧은 줄(제목처럼 쓴 것일 수 있다)
      add(rec, ctx);
    }
    function isInline(n, cs) { // 글줄에 섞이는 요소인가(안에 블록이나 큰 그림이 있으면 아니다)
      if (n.shadowRoot || n.tagName === "SLOT") return false; // 웹 컴포넌트·자리: 안쪽을 따로 훑어야 한다(querySelector는 shadow 안을 보지 못한다)
      if (!/^(inline|contents|ruby)/.test(cs.display) || picInfo(n)) return false;
      return !/^(IFRAME|FRAME|VIDEO|OBJECT|EMBED)$/.test(n.tagName.toUpperCase()) && plainInside(n, O_BLOCKS);
    }
    function container(el, ctx, st) { // 통로: 자식 블록은 따로 나누고, 그 사이의 글은 문단으로 묶는다. 빈 줄(br 두 번)은 문단을 나눈다
      let run = [], br = false;
      const flush = () => { if (run.length) textBlock(run, ctx, el, st); run = []; br = false; };
      for (const n of kids(el, st)) {
        if (n.nodeType === 3) { if (n.nodeValue.trim()) { run.push(n); br = false; } else if (run.length) run.push(n); continue; }
        if (n.nodeType !== 1) continue;
        const tag = n.tagName.toUpperCase();
        if (tag === "BR") { if (br || !run.length) flush(); else { run.push(n); br = true; } continue; }
        if (dropped(n, tag)) { lose(losses([n])); continue; }
        const cs = styleOf(n);
        if (!shown(n, cs)) continue;
        if (isInline(n, cs)) { run.push(n); br = false; continue; }
        flush();
        element(n, ctx, cs, tag, false);
      }
      flush();
    }
    function embed(el, ctx, what) { // 글로 읽을 수 없는 삽입물(영상, 다른 출처 프레임 등): 자리만 알린다
      const r = el.getBoundingClientRect(), w = Math.round(r.width), h = Math.round(r.height);
      if (w < PIC_MIN || h < PIC_MIN) return;
      let name = el.getAttribute("title") || el.getAttribute("aria-label") || "";
      if (!name && what === "frame") { try { name = new URL(el.src).host; } catch (e) { name = ""; } }
      add({ el, kind: "embed", what, pic: { w, h }, plain: trim(name, 60) }, ctx);
    }
    function pictures(el, ctx) { // 제목·코드처럼 글자만 싣는 블록 안의 큰 그림·영상은 그 블록 바로 뒤에 따로 적는다
      for (const n of Array.from(el.querySelectorAll("img,svg,canvas,iframe,frame,video,object,embed"))) {
        const cs = styleOf(n), tag = n.tagName.toUpperCase(), b = n.closest("button");
        if (n.parentElement.closest("svg,object,video,canvas") || !shown(n, cs) || (b && el.contains(b) && dropped(b, "BUTTON"))) continue;
        if (picInfo(n) || !/^(IMG|SVG|CANVAS)$/.test(tag)) element(n, ctx, cs, tag, false);
      }
    }
    function element(el, ctx, st, tag, isRoot) {
      const lv = /^H[1-6]$/.test(tag) ? Number(tag[1])
        : el.getAttribute("role") === "heading" ? Math.min(6, Math.max(1, parseInt(el.getAttribute("aria-level"), 10) || 2)) : 0;
      if (!isRoot) {
        // 제목 자신의 이름(글에서 저절로 만든 id 등)으로는 본문 밖이라 하지 않는다. 감싼 상자만 본다
        if (!ctx.out && !lv) { const why = outsideWhy(el, st, tag); if (why) ctx = Object.assign({}, ctx, { out: { root: el, why } }); }
        if (tag === "ARTICLE" || tag === "SECTION") ctx = Object.assign({}, ctx, { scopes: ctx.scopes.concat([el]) });
      }
      const pic = picInfo(el);
      if (pic) return add({ el, kind: "img", pic, plain: pic.alt }, ctx);
      if (tag === "IMG" || tag === "SVG" || tag === "CANVAS") return;
      if (tag === "IFRAME" || tag === "FRAME") { // 같은 출처 프레임은 그 자리에서 안의 글을 잇는다
        let d = null;
        try { d = el.contentDocument; } catch (e) { d = null; }
        if (!d || !d.body) return embed(el, ctx, "frame");
        if (ctx.depth < 3) container(d.body, Object.assign({}, ctx, { depth: ctx.depth + 1 }), styleOf(d.body));
        return;
      }
      if (tag === "VIDEO" || tag === "OBJECT" || tag === "EMBED") return embed(el, ctx, tag === "VIDEO" ? "video" : "object");
      if (lv) {
        const plain = segsText(inlineSegs(el.childNodes, false, true), false).replace(/\n/g, " ");
        if (plain) { add({ el, kind: "h" + lv, level: lv, plain, lost: losses([el]) }, ctx); return pictures(el, ctx); }
      }
      if (tag === "PRE") {
        const t = String(el.innerText == null ? el.textContent : el.innerText).replace(/\r/g, "").replace(/^\n+|\s+$/g, "");
        if (t.trim()) add({ el, kind: "code", plain: t, lines: t.split("\n").length }, ctx);
        return pictures(el, ctx);
      }
      if ((tag === "UL" || tag === "OL") && listItems(el).length && plainInside(el, O_RICH)) {
        const keep = [], plain = listLines(el, false, 0, keep).join("\n");
        if (plain) return add({ el, kind: "list", plain, items: listItems(el).filter((x) => shown(x, styleOf(x))).length, links: linkStat(keep), lost: losses([el]) }, ctx);
      }
      if (tag === "TABLE" && !/^(presentation|none)$/.test(el.getAttribute("role") || "") && plainInside(el, O_RICH + ",ul,ol")
        && Array.from(el.rows).reduce((s, r) => s + r.cells.length, 0) > 1) { // 칸이 하나뿐인 표는 틀로 쓴 것
        const plain = tableLines(el, false).join("\n"), rows = tableRows(el);
        if (plain) return add({ el, kind: "table", plain, rows: rows.length, cols: rows.reduce((m, r) => Math.max(m, r.length), 0), lost: losses([el]) }, ctx);
      }
      if (tag === "BLOCKQUOTE" && plainInside(el, O_RICH + ",ul,ol")) {
        const plain = segsText(inlineSegs(el.childNodes, keepsLines(st), isBold(st)), false);
        if (plain) return add({ el, kind: "quote", plain, lost: losses([el]) }, ctx);
      }
      container(el, ctx, st);
    }
    element(root, { out: null, scopes: [], depth: 0 }, styleOf(root), root.tagName.toUpperCase(), true);
    if (list.length) sumUp(list[0].lost, early);

    // 제목만 들어 있는 상자(제목을 감싼 틀)는 이름으로 본문 밖이라 하지 않는다: 바로 뒤가 본문이면 본문의 제목, 같은 까닭의 본문 밖이면 그 덩어리의 제목이다
    for (let i = 0, j; i < list.length; i = j) {
      const o = list[i].out;
      for (j = i + 1; j < list.length && list[j].out === o;) j++;
      if (!o || O_APART.test(o.why) || /^(NAV|ASIDE|FOOTER)$/.test(o.root.tagName) || o.root.getAttribute("role")) continue;
      const nb = j < list.length ? list[j].out : o, part = list.slice(i, j);
      if (part.every((b) => b.level) && (!nb || nb.why === o.why)) for (const b of part) b.out = nb;
    }
    // 첫 제목보다 앞에 있는 링크 덩어리(이름표 없는 메뉴)는 본문 밖으로 본다. 제목 뒤의 링크 목록(참고 자료 등)은 본문일 수 있어 건드리지 않는다
    const first = list.findIndex((b) => !b.out && b.level);
    for (let i = 0; i < first; i++) {
      const b = list[i], k = b.links;
      if (!b.out && k && k.n >= 3 && k.chars >= 0.8 * k.total) b.out = { root: b.el, why: "nav" };
    }
    // 제목마다 구역의 끝: 같은 영역(본문끼리, 같은 본문 밖 덩어리끼리)에서 같거나 높은 단계의 다음 제목 앞까지.
    // 제목을 감싼 글(article)이 끝나면 구역도 끝난다(글 뒤의 덩어리가 마지막 구역에 딸려 오지 않게). section은 같거나 높은 단계의 다른 제목도
    // 품고 있을 때만 그런 울타리로 본다: 제목과 날짜만 든 section이나 한 구역을 여러 section으로 나눈 글에서 구역이 일찍 끝나지 않게
    const zone = (b) => (b.out ? b.out.root : null), heads = new Map(); // section → 그 안의 제목들
    for (const b of list) if (b.level) for (const x of b.scopes) if (heads.has(x)) heads.get(x).push(b); else heads.set(x, [b]);
    for (let i = 0; i < list.length; i++) {
      const h = list[i];
      if (!h.level) continue;
      const z = zone(h);
      let nx = i + 1, pv = i - 1, scope = null;
      while (nx < list.length && zone(list[nx]) !== z) nx++;
      while (pv >= 0 && zone(list[pv]) !== z) pv--;
      for (let k = h.scopes.length - 1; k >= 0; k--) { // 울타리가 아닌 틀은 건너 바깥을 본다
        const x = h.scopes[k];
        if (x.tagName === "ARTICLE" ? (nx < list.length && list[nx].scopes.includes(x)) || (pv >= 0 && list[pv].scopes.includes(x))
          : heads.get(x).some((b) => b !== h && b.level <= h.level && zone(b) === z)) { scope = x; break; }
      }
      const within = (b) => !scope || b.scopes.includes(scope);
      let texts = 0; // 제목이 아닌 블록 수
      const take = (j) => { h.end = j + 1; h.count++; if (!list[j].level) texts++; if (list[j].kind === "img") h.pics++; };
      h.end = i + 1; h.count = 1; h.pics = 0;
      for (let j = i + 1; j < list.length; j++) {
        const b = list[j];
        if (zone(b) !== z) continue;
        if (!within(b) || (b.level && b.level <= h.level)) break;
        take(j);
      }
      // 본문에는 제목뿐이고 바로 뒤가 본문 밖 덩어리면(예: '댓글' 제목 아래의 댓글 상자) 그 덩어리가 이 제목의 글이다
      if (!texts && !z) {
        let j = h.end;
        while (j < list.length && list[j].out && O_APART.test(list[j].out.why)) j++;
        const o = j < list.length ? list[j].out : null;
        for (; o && j < list.length && list[j].out === o && within(list[j]); j++) take(j);
      }
    }
    return list;
  }
  function outlineRoot(args) {
    if (args.ref == null) return document.body ? { el: document.body } : { e: err("no_page", "읽을 페이지가 아직 없습니다.") };
    const el = lookup(args.ref);
    if (!el) return { e: err("stale_ref", "그 번호의 요소가 사라졌습니다. web_snapshot을 다시 부르세요.") };
    if (isSecret(el)) return { e: err("secret", "비밀번호 칸은 읽지 않습니다.") };
    return { el };
  }
  function blockText(b, n) { // 블록 하나를 줄바꿈·표시가 살아 있는 글로
    if (b.kind === "img") return "[그림 " + n + ": " + (b.pic.pending ? "아직 불러오지 않음" : b.pic.w + "×" + b.pic.h) + (b.pic.alt ? ", " + b.pic.alt : "") + "]";
    if (b.kind === "embed") {
      return "[삽입물 " + n + ": " + ({ video: "영상", frame: "다른 출처 프레임(읽을 수 없음)", object: "삽입 개체" })[b.what] + " " + b.pic.w + "×" + b.pic.h
        + (b.plain ? ", " + b.plain : "") + "]";
    }
    if (b.level) return "#".repeat(b.level) + " " + b.plain;
    if (b.kind === "code") { // 울타리는 코드 안의 백틱 줄보다 길게: 코드 속 글이 울타리를 닫고 제목·그림 표시인 척하지 못한다
      const f = "`".repeat(Math.max(3, 1 + (b.plain.match(/`+/g) || []).reduce((m, x) => Math.max(m, x.length), 0)));
      return f + "\n" + b.plain + "\n" + f;
    }
    if (b.kind === "list") return listLines(b.el, true, 0).join("\n");
    if (b.kind === "table") return tableLines(b.el, true).join("\n");
    const st = styleOf(b.el), base = isBold(st);
    if (b.kind === "quote") return segsText(inlineSegs(b.el.childNodes, keepsLines(st), base), true).split("\n").map((ln) => "> " + ln).join("\n");
    const t = segsText(inlineSegs(b.nodes, keepsLines(st), base, b.el.closest("a[href]")), true);
    return base ? t.split("\n").map((ln) => "**" + ln + "**").join("\n") : t;
  }
  // 구조 읽기: 블록 목록(번호·종류·앞 글자·글자 수, 제목에는 구역의 끝). 본문 밖 덩어리는 한 줄로 묶는다(outside=true면 펼침)
  function outline(args = {}) {
    const r = outlineRoot(args);
    if (r.e) return r.e;
    const list = scanBlocks(r.el);
    const start = Math.max(1, Math.floor(Number(args.start) || 1)), limit = Math.max(1, Math.min(400, Number(args.limit) || 200));
    const isText = (b) => b.kind !== "img" && b.kind !== "embed";
    const preview = (b, n) => trim(b.kind === "list" || b.kind === "table" ? b.plain.replace(/\n/g, " / ") : b.plain, n);
    const entry = (b, n) => {
      const d = { n, kind: b.kind };
      if (b.kind === "img") {
        d.w = b.pic.w; d.h = b.pic.h;
        if (b.pic.alt) d.alt = b.pic.alt;
        if (b.pic.tag !== "img") d.tag = b.pic.tag;
        if (b.pic.pending) d.pending = true;
      } else if (b.kind === "embed") {
        d.what = b.what; d.w = b.pic.w; d.h = b.pic.h;
        if (b.plain) d.text = b.plain;
      } else {
        d.text = preview(b, b.level ? 80 : 40);
        if (!b.level || b.plain.length > 80) d.chars = b.plain.length;
        if (b.kind === "list") d.items = b.items;
        if (b.kind === "table") { d.rows = b.rows; d.cols = b.cols; }
        if (b.kind === "code") d.lines = b.lines;
        if (b.bold) d.bold = true;
      }
      if (b.level) { d.end = b.end; d.blocks = b.count; if (b.pics) d.images = b.pics; }
      if (b.out) d.outside = b.out.why;
      return d;
    };
    const entries = [];
    for (let i = 0; i < list.length;) {
      const b = list[i];
      let j = i;
      if (b.out && !args.outside) while (j + 1 < list.length && list[j + 1].out && list[j + 1].out.root === b.out.root) j++;
      if (j === i) { entries.push(entry(b, i + 1)); i++; continue; }
      const part = list.slice(i, j + 1), head = part.find((x) => isText(x) && x.plain), pics = part.filter((x) => x.kind === "img").length;
      const d = { n: i + 1, to: j + 1, outside: b.out.why, blocks: part.length, chars: part.reduce((s, x) => s + (isText(x) ? x.plain.length : 0), 0) };
      if (pics) d.images = pics;
      if (head) d.text = preview(head, 40);
      entries.push(d);
      i = j + 1;
    }
    const rest = entries.filter((e) => (e.to || e.n) >= start), page = rest.slice(0, limit);
    const res = { ok: true, url: location.href, title: trim(document.title, 80), total: list.length,
      images: list.filter((b) => b.kind === "img" && !b.out).length, outside_blocks: list.filter((b) => b.out).length,
      blocks: page, has_more: rest.length > page.length, omitted: list.reduce((c, b) => sumUp(c, b.lost), {}), sigs: list.map(sigOf), ends: list.map((b) => b.end || 0) };
    if (res.has_more) res.next_start = rest[page.length].n;
    const shadow = shadowSkipped(r.el);
    if (shadow) res.shadow_skipped = shadow;
    return res;
  }
  // 서식째 옮기기(5차 G15): 블록의 보이는 부분만 복제해 HTML로 준다. 허용할 태그만 남기는 일은 워커가 한다(richclip).
  // 숨긴 것·단추·비밀번호 칸은 빼고, 링크와 그림 주소는 절대 주소로 바꾼다(다른 페이지에 붙여도 통하게)
  function shownClone(el) {
    const copy = el.cloneNode(true), drop = [];
    (function walk(o, k) {
      const oc = o.childNodes, kc = k.childNodes;
      for (let i = 0; i < oc.length && i < kc.length; i++) {
        const a = oc[i], b = kc[i];
        if (a.nodeType !== 1) continue;
        const tag = a.tagName.toUpperCase();
        if (tag === "BR" || tag === "WBR") continue;
        if (isSecret(a) || dropped(a, tag) || !shown(a, styleOf(a))) { drop.push(b); continue; }
        if (tag === "A" && a.href) b.setAttribute("href", a.href);
        if (tag === "IMG" && (a.currentSrc || a.src)) b.setAttribute("src", a.currentSrc || a.src);
        walk(a, b);
      }
    })(el, copy);
    for (const n of drop) n.remove();
    if (el.tagName === "A" && el.href) copy.setAttribute("href", el.href);
    return copy;
  }
  function htmlOf(b) {
    if (b.kind === "img" || b.kind === "embed") return ""; // 그림은 web_grab_image로 따로 옮긴다
    const d = b.el.ownerDocument || document, tag = b.el.tagName.toUpperCase();
    const wrap = (name, nodes) => { const w = d.createElement(name); for (const n of nodes) w.appendChild(n); return w; };
    if (b.kind === "p") { // 블록 사이의 글: 그 마디들을 복제해 문단으로
      let inner = b.nodes.map((n) => (n.nodeType === 1 ? shownClone(n) : n.cloneNode(true)));
      const link = b.el.closest("a[href]");
      if (link) { const a = wrap("a", inner); a.setAttribute("href", link.href); inner = [a]; }
      if (isBold(styleOf(b.el))) inner = [wrap("strong", inner)];
      return wrap("p", inner).outerHTML;
    }
    const copy = shownClone(b.el);
    if (b.level && !/^H[1-6]$/.test(tag)) return wrap("h" + b.level, Array.from(copy.childNodes)).outerHTML; // 제목 구실만 하는 요소
    if (b.kind === "code" && tag !== "PRE") return wrap("pre", Array.from(copy.childNodes)).outerHTML;
    if (b.kind === "quote" && tag !== "BLOCKQUOTE") return wrap("blockquote", Array.from(copy.childNodes)).outerHTML;
    return copy.outerHTML;
  }
  // 범위로 읽기: 블록 start~end의 글. end가 없으면 제목은 그 구역 끝까지, 그 밖에는 그 블록만.
  // 본문과 본문 밖이 섞인 범위에서는 본문 밖 블록을 건너뛴다(outside=true면 함께 읽는다). 자르기(한 번에 줄 양)는 워커가 한다
  function read_blocks(args = {}) {
    const r = outlineRoot(args);
    if (r.e) return r.e;
    const list = scanBlocks(r.el), total = list.length, start = Math.floor(Number(args.start));
    if (!(start >= 1 && start <= total)) return err("bad_block", "블록 번호 " + args.start + "이(가) 없습니다(1~" + total + "). web_outline으로 다시 보세요.");
    let end = args.end == null ? (list[start - 1].level ? list[start - 1].end : start) : Math.floor(Number(args.end));
    if (!(end >= start)) return err("bad_args", "end는 start보다 작을 수 없습니다.");
    end = Math.min(end, total);
    const range = list.slice(start - 1, end);
    // 본문 밖을 어떻게 할지: all 모두 읽음, skip 모두 건너뜀, apart 본문에는 제목뿐이라 그 제목의 글인 본문 밖은 읽고 광고·떠 있는 것만 건너뜀.
    // 이어 읽을 때는 처음 정한 것을 워커가 그대로 준다(남은 범위만 보고 다시 정하면 한 번에 읽은 것과 달라진다)
    const mode = /^(all|skip|apart)$/.test(args.mode || "") ? args.mode : args.outside || !range.some((b) => !b.out) ? "all"
      : range.some((b) => !b.out && !b.level) ? "skip" : "apart";
    const skips = (b) => !!b.out && (mode === "skip" || (mode === "apart" && O_APART.test(b.out.why)));
    const cap = Math.max(200, Math.min(60000, Number(args.cap) || 8000)), offset = Math.max(0, Number(args.offset) || 0);
    const parts = [], skipped = [];
    let size = 0, next = 0;
    for (let i = start - 1; i < end; i++) {
      const b = list[i];
      if (skips(b)) {
        const last = skipped[skipped.length - 1];
        if (last && last.to === i && last.why === b.out.why) last.to = i + 1; else skipped.push({ n: i + 1, to: i + 1, why: b.out.why });
        continue;
      }
      if (size > cap) { next = i + 1; break; }
      const t = blockText(b, i + 1), part = { n: i + 1, kind: b.kind, text: t, lost: b.lost };
      if (args.html) part.html = htmlOf(b); // 서식째 옮기기: 한 번에 줄 양은 서식 길이로 센다
      parts.push(part);
      size += args.html ? part.html.length : Math.max(0, t.length - (parts.length === 1 ? offset : 0));
    }
    return { ok: true, url: location.href, total, start, end, mode, parts, next, skipped, sigs: list.map(sigOf), ends: list.map((b) => b.end || 0) };
  }

  // ---------------------------------------------------------------- 파일 올리기·내려받기 (5차 G13)
  // 파일 칸에 골라 둔 파일(이름·크기만). 파일을 고르는 일 자체는 브라우저 연결(CDP)이 한다: 페이지 코드로는 파일을 고를 수 없다
  function file_info(args) {
    if (payFrame()) return payErr();
    const el = node(args.ref);
    if (!el) return err("stale_ref", "그 번호의 파일 칸이 사라졌거나 번호가 틀렸습니다. web_snapshot을 다시 부르세요.");
    return { ok: true, url: location.href, multiple: !!el.multiple, accept: trim(el.getAttribute("accept") || "", 80),
      files: Array.from(el.files || []).slice(0, 20).map((f) => ({ name: f.name, size: f.size })) };
  }
  function node(ref) { // 요소 그대로(값이 아니라 손잡이로 받는다)
    const el = lookup(ref);
    return el && el.tagName === "INPUT" && (el.type || "").toLowerCase() === "file" && !el.disabled ? el : null;
  }
  // 응답을 조각으로 읽다가 상한을 넘는 순간 멈춘다(Content-Length가 없거나 틀려도 메모리가 불어나지 않게). 넘으면 null
  async function readCapped(r, max, ctl) {
    if (Number(r.headers.get("content-length") || 0) > max) { ctl.abort(); return null; }
    if (!r.body || !r.body.getReader) { const b = new Uint8Array(await r.arrayBuffer()); return b.length > max ? null : b; }
    const rd = r.body.getReader(), parts = [];
    let n = 0;
    for (;;) {
      const { done, value } = await rd.read();
      if (done) break;
      n += value.length;
      if (n > max) { try { rd.cancel(); } catch (e) { /* 이미 끝남 */ } ctl.abort(); return null; }
      parts.push(value);
    }
    const out = new Uint8Array(n);
    let at = 0;
    for (const p of parts) { out.set(p, at); at += p.length; }
    return out;
  }
  // 링크·그림의 파일을 이 페이지의 로그인 그대로 받아 온다(같은 사이트이거나 그 서버가 허락한 주소만 된다)
  async function fetch_file(args) {
    if (payFrame()) return payErr();
    let url = String(args.url || "");
    if (args.ref != null) {
      const el = lookup(args.ref);
      if (!el) return err("stale_ref", "그 번호의 요소가 사라졌거나 번호가 틀렸습니다. web_snapshot을 다시 부르세요.");
      url = el.href || el.currentSrc || el.src || "";
      if (!url) return err("no_link", "이 요소에는 받을 주소가 없습니다(링크나 그림이 아닙니다). 단추를 눌러야 내려받는 파일은 받을 수 없습니다.");
    }
    let u;
    try { u = new URL(url, location.href); } catch (e) { return err("bad_url", "주소가 올바르지 않습니다."); }
    if (!/^https?:$/.test(u.protocol)) return err("bad_url", "http·https 주소만 받을 수 있습니다.");
    if (args.peek) return { ok: true, url: location.href, href: u.href }; // 받기 전에 승인 카드에 보일 지금 주소만
    const max = Math.max(1000, Math.min(20000000, Number(args.max) || 10000000));
    const ctl = new AbortController(), stop = setTimeout(() => ctl.abort(), 100000); // 워커가 기다리기를 그만둔 뒤에도 계속 받지 않게
    let r, buf;
    try {
      try { r = await fetch(u.href, { credentials: "include", redirect: "follow", signal: ctl.signal }); }
      catch (e) { return err("fetch_blocked", "받지 못했습니다(다른 사이트의 주소라 브라우저가 막았거나 연결이 안 됩니다): " + trim(String(e && e.message || e), 80)); }
      if (!r.ok) { ctl.abort(); return err("http_error", "서버가 " + r.status + "로 답했습니다."); }
      try { buf = await readCapped(r, max, ctl); } catch (e) { return err("fetch_blocked", "받는 도중 끊겼습니다: " + trim(String(e && e.message || e), 80)); }
    } finally { clearTimeout(stop); }
    if (!buf) return err("too_big", "파일이 너무 큽니다(상한 " + max + "바이트를 넘어 받기를 멈췄습니다).");
    let name = "";
    const cd = r.headers.get("content-disposition") || "";
    const m1 = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/.exec(cd), m2 = /filename\s*=\s*"?([^";]+)"?/.exec(cd);
    try { name = m1 ? decodeURIComponent(m1[1]) : m2 ? m2[1] : ""; } catch (e) { name = ""; }
    if (!name) { try { name = decodeURIComponent(new URL(r.url || u.href).pathname.split("/").pop() || ""); } catch (e) { name = ""; } }
    let b64 = "";
    for (let i = 0; i < buf.length; i += 0x6000) b64 += btoa(String.fromCharCode.apply(null, buf.subarray(i, i + 0x6000)));
    return { ok: true, url: location.href, from: (r.url || u.href).slice(0, 300), name: trim(name, 120), size: buf.length,
      mime: trim((r.headers.get("content-type") || "").split(";")[0], 80), b64 };
  }

  // ---------------------------------------------------------------- 그림 가져오기 (5차 G14)
  // 화면을 찍어 좌표로 자르면 그 위에 떠 있는 광고 띠·단추가 같이 찍힌다. 그래서 ① 그림 요소면 원본을 그대로 가져오고
  // ② 못 가져오면 그 요소만 찍되, 찍기 전에 위를 덮은 것을 잠깐 안 보이게 했다가 곧바로 되돌린다.
  const PIC_MIME = /^image\/(png|jpeg|gif|webp)$/;
  const PIC_PROPS = [["opacity", "0"], ["transition", "none"]];
  const PIC_AUTO_MS = 8000; // 숨긴 것을 스스로 되돌리는 시간(워커 tools.py PIC_AUTO_RESTORE와 같게)
  let picHidden = [], picTimer = 0;
  const b64Of = (buf) => { let s = ""; for (let i = 0; i < buf.length; i += 0x6000) s += btoa(String.fromCharCode.apply(null, buf.subarray(i, i + 0x6000))); return s; };
  const settle = () => new Promise((ok) => { // 화면이 다시 그려질 때까지(숨은 탭에서는 그리기 알림이 오지 않아 시간으로도 끝낸다)
    let done = false;
    const go = () => { if (!done) { done = true; ok(); } };
    requestAnimationFrame(() => requestAnimationFrame(go));
    setTimeout(go, 300);
  });
  const nameOf = (n) => trim((n.tagName || "").toLowerCase() + (n.id ? "#" + n.id : "") + " " + (n.getAttribute("aria-label") || n.textContent || ""), 60);
  function picTarget(args) { // web_outline의 블록 번호로 가리킨 요소
    const r = outlineRoot(args);
    if (r.e) return r;
    const list = scanBlocks(r.el), b = list[Math.floor(Number(args.block)) - 1];
    if (!b) return { e: err("bad_block", "그 번호의 블록이 없습니다. web_outline을 다시 부르세요.") };
    return { el: b.el, b, sig: sigOf(b), total: list.length };
  }
  function blankCanvas(src, w, h) { // 거의 한 색뿐인 그림인가(작게 줄여서 본다). 볼 수 없으면 null
    try {
      const c = document.createElement("canvas");
      c.width = 24; c.height = 24;
      const g = c.getContext("2d");
      g.drawImage(src, 0, 0, w, h, 0, 0, 24, 24);
      const d = g.getImageData(0, 0, 24, 24).data;
      for (let i = 4; i < d.length; i += 4) {
        if (Math.abs(d[i] - d[0]) > 8 || Math.abs(d[i + 1] - d[1]) > 8 || Math.abs(d[i + 2] - d[2]) > 8 || Math.abs(d[i + 3] - d[3]) > 8) return false;
      }
      return true;
    } catch (e) { return null; }
  }
  async function pic_original(args) {
    const t = picTarget(args);
    if (t.e) return t.e;
    const el = t.el, tag = el.tagName.toUpperCase(), max = Math.max(1000, Math.min(20000000, Number(args.max) || 10000000));
    const base = { ok: true, url: location.href, sig: t.sig, total: t.total, kind: t.b.kind, tag: tag.toLowerCase(),
      alt: trim((t.b.pic && t.b.pic.alt) || "", 80) };
    const no = (why) => Object.assign(base, { original: false, why });
    const drawn = (c, how) => {
      const u = c.toDataURL("image/png"), b64 = u.slice(u.indexOf(",") + 1);
      if (b64.length > max * 1.4) return no("그림이 너무 큽니다");
      return Object.assign(base, { original: true, how, mime: "image/png", b64, w: c.width, h: c.height });
    };
    if (tag === "IMG") {
      if (!el.complete || !el.naturalWidth) { // 아직 불러오지 않은 그림: 화면에 들여 불러오게 한다
        el.scrollIntoView({ block: "center" });
        for (let i = 0; i < 30 && !(el.complete && el.naturalWidth); i++) await new Promise((ok) => setTimeout(ok, 100));
        if (!el.naturalWidth) return no("그림을 불러오지 못했습니다");
      }
      const src = el.currentSrc || el.src || "";
      let buf = null, mime = "";
      const ctl = new AbortController(), stop = setTimeout(() => ctl.abort(), 40000);
      try {
        const r = await fetch(src, { credentials: /^(data|blob):/.test(src) ? "same-origin" : "include", signal: ctl.signal });
        if (r.ok) { mime = (r.headers.get("content-type") || "").split(";")[0].trim().toLowerCase(); buf = await readCapped(r, max, ctl); }
        else ctl.abort();
      } catch (e) { buf = null; } finally { clearTimeout(stop); }
      if (buf && buf.length && buf.length <= max && PIC_MIME.test(mime)) {
        return Object.assign(base, { original: true, how: "file", mime, b64: b64Of(buf), w: el.naturalWidth, h: el.naturalHeight });
      }
      try { // 형식이 다르거나(svg·avif 파일) 직접 받지 못했으면 브라우저가 이미 받은 그림을 그대로 그려 낸다(다른 사이트 그림은 브라우저가 막는다)
        const c = document.createElement("canvas");
        c.width = el.naturalWidth; c.height = el.naturalHeight;
        c.getContext("2d").drawImage(el, 0, 0);
        return drawn(c, "drawn");
      } catch (e) { return no("다른 사이트의 그림이라 브라우저가 원본을 내주지 않습니다"); }
    }
    if (tag === "CANVAS") {
      if (!el.width || !el.height) return no("빈 캔버스입니다");
      if (blankCanvas(el, el.width, el.height) !== false) return no("캔버스가 빈 그림을 내줍니다(그리는 방식 때문일 수 있습니다)");
      try { return drawn(el, "canvas"); } catch (e) { return no("캔버스에 다른 사이트의 그림이 섞여 브라우저가 내주지 않습니다"); }
    }
    return no("그림 파일이 아닌 요소입니다");
  }
  function picRestoreNow() { // 숨기기 전의 style 속성 글자를 그대로 되돌린다(transition-duration 같은 긴 속성만 있던 요소도 원래대로)
    clearTimeout(picTimer);
    let failed = 0;
    for (const h of picHidden.splice(0)) {
      try { // 전환 효과만 끈 채로 먼저 되돌려 화면에 반영시킨 뒤 원래 글자로(천천히 다시 나타나지 않게)
        h.el.setAttribute("style", (h.style || "") + ";transition:none!important");
        void styleOf(h.el).opacity;
        if (h.style == null) h.el.removeAttribute("style"); else h.el.setAttribute("style", h.style);
        if (h.el.getAttribute("style") !== h.style) failed++;
      } catch (e) { failed++; }
    }
    return failed;
  }
  function pic_restore() { const n = picHidden.length, failed = picRestoreNow(); return { ok: true, restored: n, failed }; }
  function coversAt(node, r) { // 사각형 위 여러 점에서 맨 위에 그려진 것이 그 요소가 아니면 그것들(이미 안 보이게 한 것은 건너뛴다)
    const doc = node.ownerDocument, win = doc.defaultView, out = new Set();
    const x0 = Math.max(r.left, 0), x1 = Math.min(r.right, win.innerWidth), y0 = Math.max(r.top, 0), y1 = Math.min(r.bottom, win.innerHeight);
    if (x1 - x0 < 2 || y1 - y0 < 2) return out;
    for (let i = 0; i < 6; i++) {
      for (let j = 0; j < 6; j++) {
        const stack = doc.elementsFromPoint(x0 + (x1 - x0) * (i + 0.5) / 6, y0 + (y1 - y0) * (j + 0.5) / 6);
        const top = stack.find((n) => !picHidden.some((h) => h.el === n || h.el.contains(n)));
        if (top && top !== node && !node.contains(top) && !top.contains(node)) out.add(top);
      }
    }
    return out;
  }
  const upOf = (n) => n.parentElement || (n.parentNode && n.parentNode.host) || null; // 열린 shadow의 경계도 넘어 올라간다
  function clipIn(node, r) { // 같은 문서 안의 조상 스크롤 상자(overflow가 visible이 아닌 것)가 잘라 내고 남은 사각형
    const doc = node.ownerDocument;
    let { left, top, right, bottom } = r;
    for (let p = upOf(node); p && p.nodeType === 1 && p !== doc.body && p !== doc.documentElement; p = upOf(p)) {
      const st = styleOf(p);
      if ((st.overflowX === "visible" && st.overflowY === "visible") || st.display === "inline" || st.display === "contents") continue;
      const q = p.getBoundingClientRect(), x0 = q.left + p.clientLeft, y0 = q.top + p.clientTop;
      if (st.overflowX !== "visible") { left = Math.max(left, x0); right = Math.min(right, x0 + p.clientWidth); }
      if (st.overflowY !== "visible") { top = Math.max(top, y0); bottom = Math.min(bottom, y0 + p.clientHeight); }
    }
    return { left, top, right: Math.max(left, right), bottom: Math.max(top, bottom) };
  }
  function visibleBox(el) { // 스크롤 상자·iframe 화면에 잘리고 남은 부분을 문서마다(마지막이 맨 위 문서의 화면 좌표). 맨 위 화면 밖은 자르지 않는다(화면 밖까지 찍는다)
    const levels = [];
    let node = el, r = clipIn(el, el.getBoundingClientRect());
    for (let depth = 0; depth < 8; depth++) {
      levels.push({ node, r });
      const fe = node.ownerDocument.defaultView.frameElement;
      if (!fe) break;
      const fr = fe.getBoundingClientRect(), dx = fr.left + fe.clientLeft, dy = fr.top + fe.clientTop; // iframe 테두리 안쪽에서 문서가 시작한다
      r = clipIn(fe, { left: Math.max(r.left + dx, dx), top: Math.max(r.top + dy, dy),
        right: Math.max(Math.max(r.left + dx, dx), Math.min(r.right + dx, dx + fe.clientWidth)),
        bottom: Math.max(Math.max(r.top + dy, dy), Math.min(r.bottom + dy, dy + fe.clientHeight)) });
      node = fe;
    }
    return levels;
  }
  function allCovers(el) { // 그 요소의 문서에서, 그리고 iframe 안이면 바깥 문서에서도 본다(잘려 안 보이는 곳은 보지 않는다)
    const out = [];
    for (const { node, r } of visibleBox(el)) for (const top of coversAt(node, r)) out.push({ top, node });
    return out;
  }
  function layerOf(top, node) { // 덮고 있는 것의 '층' 뿌리: 그림을 품지 않는 조상 가운데 가장 바깥의 떠 있는 것(fixed·sticky·absolute)
    let layer = top, cur = top;
    while (cur && cur.nodeType === 1 && cur !== cur.ownerDocument.documentElement && !cur.contains(node)) {
      const p = styleOf(cur).position;
      if (p === "fixed" || p === "sticky" || p === "absolute") layer = cur;
      cur = cur.parentElement;
    }
    return layer;
  }
  async function pic_prepare(args) {
    picRestoreNow();
    const t = picTarget(args);
    if (t.e) return t.e;
    const el = t.el, hidden = [];
    clearTimeout(picTimer);
    picTimer = setTimeout(picRestoreNow, PIC_AUTO_MS); // 숨기기 전에 건다: 되돌리라는 말이 오지 않아도 스스로 되돌린다
    try {
      el.scrollIntoView({ block: "center", inline: "center" }); // 스크롤 상자·iframe 안이면 그 안에서도 화면 안으로
      await settle();
      for (let round = 0; round < 5; round++) {
        const covers = allCovers(el);
        if (!covers.length) break;
        for (const c of covers) {
          const layer = layerOf(c.top, c.node);
          if (picHidden.some((h) => h.el === layer)) continue;
          picHidden.push({ el: layer, style: layer.getAttribute("style") });
          for (const [p, v] of PIC_PROPS) layer.style.setProperty(p, v, "important");
          hidden.push(nameOf(layer));
        }
        await settle();
      }
      // 찍을 사각형: 스크롤 상자·iframe에 잘려 일부만 보이면 보이는 부분만(상자 밖의 다른 내용이 찍히지 않게)
      const levels = visibleBox(el), v = levels[levels.length - 1].r, r = el.getBoundingClientRect(), [ox, oy] = frameOffset(el);
      const clipped = v.left - (r.left + ox) > 1 || v.top - (r.top + oy) > 1 || (r.right + ox) - v.right > 1 || (r.bottom + oy) - v.bottom > 1;
      return { ok: true, url: location.href, sig: t.sig, total: t.total, dpr: devicePixelRatio || 1, vw: innerWidth, vh: innerHeight,
        rect: { x: v.left + scrollX, y: v.top + scrollY, w: v.right - v.left, h: v.bottom - v.top }, clipped,
        inside: v.left >= 0 && v.top >= 0 && v.right <= innerWidth && v.bottom <= innerHeight,
        hidden, covered: allCovers(el).map((c) => nameOf(c.top)) };
    } catch (e) {
      picRestoreNow(); // 숨긴 뒤 중간에 예외가 나도 숨긴 것이 남지 않게
      throw e;
    }
  }

  // ---- 편집 전 백업(F9): 실행층이 AI의 첫 쓰기 직전에 부르고, 사용자의 [자동 되돌리기]가 되돌린다 ----------------
  // AI 도구가 아니다(워커가 따로 부른다). 입력칸의 값은 담지 않는다(비밀번호 칸 포함): 구조만.
  const BACKUP_MAX = 1000000;
  function editRoot(el) { // 글쓰기 영역의 뿌리: 위로 올라가며 글쓰기 가능한 가장 바깥 요소(디자인 모드 문서면 본문)
    if (!el || el.nodeType !== 1 || !isRich(el)) return null;
    let r = el;
    while (r.parentElement && r.parentElement.isContentEditable) r = r.parentElement;
    if (r.tagName === "HTML") r = r.ownerDocument.body;
    return r;
  }
  function editRoots() { // 보이는 글쓰기 영역 뿌리들(같은 출처 iframe 안까지)
    const out = [];
    for (const { doc } of allDocs().docs) {
      const list = deepAll(doc, "[contenteditable='true'],[contenteditable='']");
      if (doc.designMode === "on" && doc.body) list.push(doc.body);
      for (const el of list) { const r = editRoot(el); if (r && visible(r) && !out.includes(r)) out.push(r); }
    }
    return out;
  }
  function edAreaOf(el) { // el이 든 블록마다·숨은 입력칸 편집기의 보이는 영역(훑기로 알아본 것). 아니면 null
    for (let p = el, i = 0; p && p.nodeType === 1 && i < 12; p = p.parentElement, i++) if (edKind.has(p)) return p;
    if (el && el.nodeType === 1 && el.parentElement && isReceiver(el) && faint(el)) { // 숨은 입력칸은 영역 곁에 있을 수 있다
      for (const c of el.parentElement.children) if (edKind.get(c) === "hidden-input") return c;
    }
    return null;
  }
  function pickEditRoot(args) {
    // 블록마다·숨은 입력칸 편집기는 보이는 영역 전체를 백업한다([보기]·[복사]용. 한 덩어리로 되돌릴 수 없어 [자동 되돌리기]는 하지 않는다, 5차 G25 검토 3)
    if (args.ref != null) {
      const el = lookup(args.ref);
      if (el && edKind.has(el)) return el;
      const r = editRoot(el);
      if (r || !args.any) return r;
    }
    const a = deepActive();
    const area = a && a.nodeType === 1 ? edAreaOf(a) : null;
    if (area) return area;
    const r = a && a.nodeType === 1 && isRich(a) ? editRoot(a) : null;
    if (r || !args.any) return r;
    let best = null, size = 0; // 첫 조작(누르기·코드 실행 등): 글자 커서가 편집기에 없으면 가장 큰 글쓰기 영역
    for (const c of editRoots()) { const b = c.getBoundingClientRect(), s = b.width * b.height; if (s > size) { best = c; size = s; } }
    return best;
  }
  const MARK_KEYS = ["id", "aria-label", "name", "data-testid"];
  function markOf(root) { // 다시 불러와도 남는 영역의 표식(태그·id·aria-label·name·data-testid·몇 번째 iframe). 되돌릴 대상을 알아보는 데 쓴다
    const m = { tag: root.tagName.toLowerCase(), frame: frameOf(root) };
    for (const k of MARK_KEYS) { const v = root.getAttribute(k); if (v) m[k] = trim(v, 200); }
    return m;
  }
  function sameMark(a, b) { // 둘 다 알아볼 표식이 하나라도 있고, 모두 같을 때만
    if (!a || !b || !MARK_KEYS.some((k) => b[k])) return false;
    return a.tag === b.tag && String(a.frame || "") === String(b.frame || "") && MARK_KEYS.every((k) => String(a[k] || "") === String(b[k] || ""));
  }
  function fmtOf(root) { // 서식 표식 수: style이 달린 요소, data-*가 달린 요소(글·구조가 같아도 색·정렬·매크로가 다를 수 있다)
    let styled = 0, data = 0;
    for (const el of root.querySelectorAll("*")) {
      if (el.hasAttribute("style")) styled++;
      if (Array.from(el.attributes).some((a) => a.name.startsWith("data-"))) data++;
    }
    return { styled, data };
  }
  function edit_backup(args = {}) {
    const root = pickEditRoot(args);
    if (!root) return { ok: true, none: true };
    const ref = ensureRef(root), key = PAGE_ID + ":" + ref;
    if ((args.known || []).map(String).includes(key)) return { ok: true, key, known: true };
    if (isSecret(root)) return { ok: false, key, error: { code: "secret", message: "비밀번호 칸은 백업하지 않습니다." } };
    // 살아 있는 문서가 아니라 화면 없는 빈 문서로 옮겨 복제한다: 그림을 내려받거나 사용자 정의 요소의 코드를 돌리지 않는다(부수 효과 없음)
    const inert = document.implementation.createHTMLDocument("");
    const copy = inert.importNode(root, true);
    const live = root.querySelectorAll("*"), dup = copy.querySelectorAll("*");
    if (live.length === dup.length) { // 영역 안의 가린 칸(글자를 점으로 가림·카드번호 칸 등)은 글을 비운다
      for (let i = 0; i < live.length; i++) {
        if (live[i].tagName !== "INPUT" && isSecret(live[i])) { dup[i].textContent = ""; for (const a of Array.from(dup[i].attributes)) if (a.name !== "class" && a.name !== "style") dup[i].removeAttribute(a.name); }
      }
    }
    for (const f of copy.querySelectorAll("input,textarea,select,option")) { // 입력칸의 값은 빼고 구조만(비밀번호 칸 포함)
      f.removeAttribute("value"); f.removeAttribute("checked"); f.removeAttribute("selected");
      if (f.tagName === "TEXTAREA") f.textContent = "";
    }
    const base = root.ownerDocument.baseURI;
    for (const [sel, at] of [["a[href]", "href"], ["img[src]", "src"]]) { // 상대 주소는 절대 주소로(빈 문서 안이라 그림을 불러오지 않는다)
      for (const x of copy.querySelectorAll(sel)) {
        try { const u = new URL(x.getAttribute(at), base); if (/^https?:$/.test(u.protocol)) x.setAttribute(at, u.href); } catch (e) { /* 그대로 */ }
      }
    }
    const html = copy.innerHTML;
    if (html.length > BACKUP_MAX) return { ok: false, key, error: { code: "too_big", message: "편집 영역이 너무 커서(" + html.length + "자) 백업하지 않았습니다." } };
    const out = { ok: true, key, ref, page_id: PAGE_ID, html, text: toPlain(copy), structure: structureOf(copy), fmt: fmtOf(copy), mark: markOf(root),
      url: location.href, title: trim(document.title, 120), frame: frameOf(root), label: labelOf(root) };
    if (edKind.has(root)) out.editor = edKind.get(root); // 이 두 종류는 [자동 되돌리기]를 하지 않는다(보기·복사만)
    return out;
  }
  async function edit_restore(args = {}) {
    const byRef = args.page_id === PAGE_ID && args.ref != null ? lookup(args.ref) : null;
    if (args.editor || (byRef && edKind.has(byRef))) return err("unsupported_editor", "이 편집기(블록마다 따로 쓰거나 입력을 받는 칸이 따로)는 한 덩어리로 되돌릴 수 없어 자동 되돌리기를 하지 않습니다. [복사]로 직접 붙여 넣으세요.");
    let root = byRef ? editRoot(byRef) : null;
    if (!root) { // 다시 불러왔거나 편집기가 다시 그려졌다: 글쓰기 영역이 하나뿐이고 그 표식이 백업 때와 같을 때만 그것으로
      const all = editRoots();
      if (all.length !== 1) return err("no_editor", all.length ? "편집 영역이 여럿이라 어느 것인지 확실하지 않아 되돌리지 않았습니다. [복사]로 직접 붙여 넣으세요." : "편집 영역을 찾지 못했습니다(편집을 닫았을 수 있습니다).");
      if (!sameMark(markOf(all[0]), args.mark)) return err("other_editor", "지금 편집 영역이 백업한 영역과 같은지 알아볼 수 없어 되돌리지 않았습니다. [복사]로 직접 붙여 넣으세요.");
      root = all[0];
    }
    if (!visible(root)) return err("not_visible", "편집 영역이 화면에 보이지 않습니다.");
    const html = String(args.html == null ? "" : args.html);
    const frag = sanitizeLight(html);
    const after = () => ({ text: toPlain(root), structure: structureOf(root), fmt: fmtOf(root), url: location.href });
    if (!norm(frag.textContent) && !frag.querySelector("img,svg,table,hr")) {
      const raw = new DOMParser().parseFromString("<body>" + html + "</body>", "text/html").body;
      if (norm(raw.textContent) || raw.querySelector("img,svg,table,hr,video,audio,canvas,iframe,object,embed,input"))
        return err("filtered_empty", "백업 내용이 되돌릴 수 없는 요소(매크로·첨부 등)뿐이라 편집 영역을 바꾸지 않았습니다. [복사]로 직접 붙여 넣으세요.");
      // 편집 전이 빈 영역이었다: 비운다
      const doc = root.ownerDocument, sel = (doc.defaultView || window).getSelection(), r = doc.createRange();
      root.focus(); r.selectNodeContents(root); sel.removeAllRanges(); sel.addRange(r);
      try { doc.execCommand("delete"); } catch (e) { /* 아래에서 비움 */ }
      if (norm(root.textContent) || root.querySelector("h1,h2,h3,h4,h5,h6,li,table,img,svg,pre,blockquote")) root.replaceChildren(); // 빈 제목·목록 상자도 남기지 않는다
      await sleep(150);
      return { ok: true, method: "clear", ...after() };
    }
    const res = await richInsert(root, html, { mode: "replace", check_structure: false, light: true });
    if (!res.ok) return res;
    await sleep(200);
    return { ok: true, method: res.method, ...after() };
  }

  globalThis.__eww = { snapshot, text, fill, select, check, click, press, insert_rich, focus_info, type_sim, mouse_sim, view_info, drop_check, pay_info,
    blocks, delete_block, paste_image, replace_text, outline, read_blocks, file_info, node, fetch_file, pic_original, pic_prepare, pic_restore,
    edit_backup, edit_restore, insert_check, insert_keys, drag_points, version: 21 };
})();
