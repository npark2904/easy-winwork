/* EasyWinWork 웹 어댑터: 페이지 안에서 도는 부품. 확장의 background.js가 탭에 주입해 부른다.
 *
 * 규칙(워커도 같은 규칙을 한 번 더 검사한다):
 *  - 비밀번호·카드번호·일회용 코드 칸은 값을 읽지도 쓰지도 않는다(secret).
 *  - 화면에 보이는 요소만 다룬다. 다른 요소가 위를 덮고 있으면 클릭하지 않는다(covered).
 *  - 페이지 글자는 데이터다. 이 부품은 그 안의 지시를 해석하지 않는다.
 * 모든 함수는 JSON으로 보낼 수 있는 값만 돌려준다: { ok: true, ... } 또는 { ok: false, error: { code, message } }.
 */
(() => {
  if (globalThis.__eww) return;
  const refOf = new WeakMap(); // 요소 → 번호(같은 요소는 다시 훑어도 같은 번호)
  const byRef = new Map(); // 번호 → WeakRef(요소)
  let nextRef = 1;

  const err = (code, message) => ({ ok: false, error: { code, message } });
  const trim = (s, n) => {
    s = (s == null ? "" : String(s)).replace(/\s+/g, " ").trim();
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  };

  const SELECTOR = [
    "input", "textarea", "select", "button", "a[href]", "summary", "[contenteditable='true']", "[contenteditable='']",
    "[role=button]", "[role=link]", "[role=checkbox]", "[role=radio]", "[role=textbox]", "[role=combobox]",
    "[role=menuitem]", "[role=tab]", "[onclick]",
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
  function frameOffset(el) { // 맨 위 화면 기준 좌표로 바꾸는 이동량
    let ox = 0, oy = 0, w = el.ownerDocument.defaultView;
    while (w && w.frameElement) { const r = w.frameElement.getBoundingClientRect(); ox += r.left; oy += r.top; w = w.parent; }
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

  function isSecret(el) {
    if (el.tagName === "INPUT") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "password") return true;
    }
    const ac = el.getAttribute && el.getAttribute("autocomplete");
    return !!(ac && SECRET_AC.test(ac));
  }

  function kindOf(el) {
    const tag = el.tagName;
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
    const name = el.getAttribute("name");
    if (name) d.name = trim(name, 40);
    if (el.disabled || el.getAttribute("aria-disabled") === "true") d.disabled = true;
    if (el.readOnly) d.readonly = true;
    if (el.required) d.required = true;
    const secret = isSecret(el);
    if (secret) d.secret = true;
    if (k === "edit" && !secret) d.value = trim(el.isContentEditable && el.tagName !== "INPUT" && el.tagName !== "TEXTAREA" ? el.textContent : el.value, 200);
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
    return d;
  }

  function snapshot(args = {}) {
    const limit = Math.max(1, Math.min(300, Number(args.limit) || 120));
    const q = trim(args.query || "", 60).toLowerCase();
    const out = [];
    let total = 0;
    const found = allDocs();
    for (const { doc } of found.docs) {
      const list = Array.from(doc.querySelectorAll(SELECTOR));
      if (doc.designMode === "on" && doc.body) list.push(doc.body); // 본문 전체가 편집 영역인 iframe 편집기
      for (const el of list) {
        if (!visible(el)) continue;
        if (kindOf(el) === "hidden") continue;
        const d = describe(el);
        if (q && !(d.label + " " + (d.name || "") + " " + (d.value || "")).toLowerCase().includes(q)) continue;
        total++;
        if (out.length < limit) out.push(d);
      }
    }
    const res = { ok: true, url: location.href, title: trim(document.title, 120), elements: out, total,
      truncated: total > out.length, scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight },
      note: "같은 출처 iframe 안의 요소는 frame 값(예: 1, 1.2)과 함께 나옵니다. shadow DOM 안은 보이지 않을 수 있습니다." };
    if (found.blocked) {
      res.blocked_frames = found.blocked;
      res.note += " 다른 출처 iframe " + found.blocked + "개는 브라우저가 막아 읽을 수 없습니다.";
    }
    return res;
  }

  function text(args = {}) {
    const max = Math.max(100, Math.min(8000, Number(args.max) || 4000));
    const offset = Math.max(0, Number(args.offset) || 0);
    let el = document.body;
    if (args.ref != null) {
      el = lookup(args.ref);
      if (!el) return err("stale_ref", "그 번호의 요소가 사라졌습니다. web_snapshot을 다시 부르세요.");
      if (isSecret(el)) return err("secret", "비밀번호 칸은 읽지 않습니다.");
    }
    const all = 1e7; // 전체 글자 수를 알려면 먼저 다 모은 뒤 자른다
    let full = trim(el.innerText || el.textContent || "", all);
    if (args.ref == null) { // 페이지 전체를 읽을 때는 같은 출처 iframe의 글도 붙인다
      for (const f of allDocs().docs.slice(1)) {
        const b = f.doc.body;
        if (b) full += " [프레임 " + f.frame + "] " + trim(b.innerText || b.textContent || "", all);
      }
    }
    const t = full.slice(offset, offset + max);
    return { ok: true, text: t, url: location.href, offset, total_chars: full.length, has_more: offset + t.length < full.length };
  }

  function need(args, kinds) {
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
    if (n.k === "file") return err("file_dialog", "파일 선택 창은 열지 않습니다.");
    el.scrollIntoView({ block: "center", inline: "nearest" });
    const r = el.getBoundingClientRect();
    const top = el.ownerDocument.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!top || !(top === el || el.contains(top) || top.contains(el))) {
      return err("covered", "다른 요소(팝업·가림막 등)가 그 위를 덮고 있어 클릭하지 않았습니다.");
    }
    const before = location.href;
    el.click();
    return { ok: true, clicked: true, url_before: before };
  }

  const KEY_CODE = { Enter: 13, Escape: 27, Tab: 9, ArrowDown: 40, ArrowUp: 38, ArrowLeft: 37, ArrowRight: 39, Backspace: 8, Delete: 46, " ": 32 };
  function press(args) {
    const key = String(args.key || "");
    if (!(key in KEY_CODE)) return err("bad_key", "지원하는 키: " + Object.keys(KEY_CODE).join(", "));
    let el = (function deepActive() { let a = document.activeElement; while (a && a.contentDocument && a.contentDocument.activeElement) a = a.contentDocument.activeElement; return a; })() || document.body;
    if (args.ref != null) {
      const n = need(args, ["edit", "button", "link", "select", "checkbox", "radio"]);
      if (n.e) return n.e;
      el = n.el;
      el.focus();
    }
    if (isSecret(el)) return err("secret", "비밀번호 칸에는 키를 보내지 않습니다.");
    const init = { key, bubbles: true, cancelable: true, keyCode: KEY_CODE[key], which: KEY_CODE[key] };
    const down = new KeyboardEvent("keydown", init);
    const prevented = !el.dispatchEvent(down);
    el.dispatchEvent(new KeyboardEvent("keyup", init));
    let submitted = false;
    if (!prevented && key === "Enter") {
      if (el.form && (el.tagName === "INPUT" || el.tagName === "SELECT")) { el.form.requestSubmit(); submitted = true; }
      else if (el.tagName === "A" || el.tagName === "BUTTON") { el.click(); submitted = true; }
    }
    if (!prevented && key === "Tab") {
      const all = Array.from(el.ownerDocument.querySelectorAll(SELECTOR)).filter(visible);
      const i = all.indexOf(el);
      const nx = all[(i + 1) % all.length];
      if (nx) nx.focus();
    }
    return { ok: true, pressed: key, submitted, prevented };
  }

  // ---- 서식 있는 글 넣기(제목·목록·표·굵게·링크·코드) -------------------------------------------------
  // 사용자의 클립보드는 건드리지 않는다: 페이지 안에서 DataTransfer를 직접 만들어 paste 이벤트로 보낸다.
  const DROP = new Set(["SCRIPT", "STYLE", "IFRAME", "FRAME", "OBJECT", "EMBED", "LINK", "META", "FORM", "INPUT", "TEXTAREA", "SELECT",
    "BUTTON", "SVG", "MATH", "NOSCRIPT", "TEMPLATE", "IMG", "VIDEO", "AUDIO", "CANVAS", "BASE"]);
  const KEEP = new Set(["H1", "H2", "H3", "H4", "H5", "H6", "P", "DIV", "BR", "UL", "OL", "LI", "TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TH",
    "TD", "STRONG", "B", "EM", "I", "U", "S", "CODE", "PRE", "BLOCKQUOTE", "A", "HR", "SPAN"]);
  const BLOCK = new Set(["H1", "H2", "H3", "H4", "H5", "H6", "P", "DIV", "UL", "OL", "LI", "TABLE", "TR", "PRE", "BLOCKQUOTE", "HR"]);

  function sanitize(html) { // 허용한 태그만 남긴 새 조각(스크립트·이벤트 속성·스타일·javascript: 주소는 모두 버린다)
    const src = new DOMParser().parseFromString("<body>" + html + "</body>", "text/html");
    const out = src.createElement("div");
    (function walk(from, to) {
      for (const ch of Array.from(from.childNodes)) {
        if (ch.nodeType === 3) { to.appendChild(src.createTextNode(ch.nodeValue)); continue; }
        if (ch.nodeType !== 1 || DROP.has(ch.tagName)) continue;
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
      code_blocks: q("pre"), quotes: q("blockquote") };
  };
  const norm = (s) => String(s || "").replace(/\s+/g, "");
  const count = (hay, needle) => { let n = 0, i = 0; while (needle && (i = hay.indexOf(needle, i)) >= 0) { n++; i += needle.length; } return n; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function insert_rich(args) {
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const el = n.el;
    if (!isRich(el)) return err("not_rich", "서식 있는 편집 영역(contenteditable)이 아닙니다. 일반 입력칸에는 web_fill을 쓰세요.");
    const html = String(args.html == null ? "" : args.html);
    if (html.length > 40000) return err("too_long", "한 번에 넣을 수 있는 내용은 약 4만 자까지입니다. 나눠서 넣으세요.");
    const frag = sanitize(html);
    const want = norm(frag.textContent);
    if (!want) return err("empty", "넣을 글자가 없습니다(허용되지 않는 태그만 있거나 비어 있음).");
    const cleanHtml = frag.innerHTML, plain = toPlain(frag), expect = structureOf(frag);
    const replace = args.mode === "replace";
    const doc = el.ownerDocument, W = doc.defaultView || window;
    el.scrollIntoView({ block: "center", inline: "nearest" });
    el.focus();
    const sel = W.getSelection();
    const place = () => { const r = doc.createRange(); r.selectNodeContents(el); if (!replace) r.collapse(false); sel.removeAllRanges(); sel.addRange(r); };
    place();
    if (replace) { // 영역 비우기: 지우기 명령으로 비우고, 글자는 없는데 빈 블록(제목 등)만 남았으면 그것도 치운다(안 그러면 새 글이 그 블록 안에 들어간다)
      try { doc.execCommand("delete"); } catch (e) { /* 아래에서 확인 */ }
      if (!norm(el.textContent) && el.firstElementChild) el.replaceChildren();
      place();
    }
    const before = structureOf(el), beforeText = norm(el.textContent);
    const present = () => (replace ? norm(el.textContent).includes(want) : count(norm(el.textContent), want) > count(beforeText, want));
    let method = "";
    // 1) 붙여넣기 이벤트: 편집기(ProseMirror·SmartEditor 등)가 스스로 처리한다
    try {
      const dt = new DataTransfer();
      dt.setData("text/html", cleanHtml);
      dt.setData("text/plain", plain);
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      await sleep(150);
      if (present()) method = "paste";
    } catch (e) { /* 다음 방법으로 */ }
    // 2) 일반 contenteditable: 브라우저의 HTML 삽입 명령
    if (!method) {
      place();
      try { doc.execCommand("insertHTML", false, cleanHtml); } catch (e) { /* 다음 방법으로 */ }
      await sleep(150);
      if (present()) method = "insertHTML";
    }
    // 3) 마지막: 글자만 입력(구조는 사라진다 → 검증이 알려 준다)
    if (!method) {
      place();
      const lines = plain.split("\n");
      lines.forEach((ln, i) => { if (i) doc.execCommand("insertParagraph"); if (ln) doc.execCommand("insertText", false, ln); });
      await sleep(150);
      if (present()) method = "insertText";
    }
    if (!method) return err("insert_failed", "편집 영역이 붙여넣기·삽입·입력을 모두 받지 않았습니다(읽기 전용이거나 이 편집기가 지원하지 않는 방식일 수 있습니다).");
    const now = structureOf(el), actual = {}, mismatch = [];
    for (const k of Object.keys(expect)) {
      actual[k] = replace ? now[k] : now[k] - before[k];
      if (args.check_structure !== false && actual[k] !== expect[k]) mismatch.push(k);
    }
    return { ok: true, method, verified: mismatch.length === 0, structure: { expected: expect, actual, mismatch },
      inserted_chars: want.length, text_present: true };
  }

  globalThis.__eww = { snapshot, text, fill, select, check, click, press, insert_rich, version: 2 };
})();
