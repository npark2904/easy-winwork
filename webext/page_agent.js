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
    "[role=menuitem]", "[role=tab]", "[role=option]", "[role=menuitemcheckbox]", "[role=menuitemradio]", "[role=treeitem]", "[onclick]",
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
    if (ac && SECRET_AC.test(ac)) return true;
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
  function deepActive() { let a = document.activeElement; while (a && a.contentDocument && a.contentDocument.activeElement) a = a.contentDocument.activeElement; return a; }
  function press(args) {
    const { key, code, mods } = parseKey(args.key);
    if (!key || code == null) return err("bad_key", "모르는 키입니다: " + args.key + " (예: Enter, Tab, ArrowDown, Ctrl+A, Shift+ArrowLeft, F2, a)");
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
  function focus_info(args = {}) {
    let el = deepActive();
    if (args.ref != null) {
      const n = need(args, ["edit", "button", "link", "select", "checkbox", "radio"]);
      if (n.e) return n.e;
      el = n.el;
      el.scrollIntoView({ block: "center", inline: "nearest" });
      el.focus();
      if (isRich(el) && !el.contains(el.ownerDocument.getSelection().anchorNode)) { // 글쓰기 영역은 끝에 글자 커서를 둔다
        const r = el.ownerDocument.createRange(); r.selectNodeContents(el); r.collapse(false);
        const sel = el.ownerDocument.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      }
    }
    if (!el || el === document.body) return { ok: true, tag: "body", multiline: false, secret: false };
    const host = isRich(el) ? (el.closest("[contenteditable='true'],[contenteditable='']") || el) : el;
    return { ok: true, tag: el.tagName.toLowerCase(), ref: ensureRef(host), secret: isSecret(el), rich: isRich(el),
      multiline: el.tagName === "TEXTAREA" || isRich(el), search: !!(el.form && isSearchForm(el)), form: !!el.form };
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
    const el = document.elementFromPoint(x, y);
    if (!el) return err("nothing_there", "그 위치에 요소가 없습니다.");
    if (isSecret(el)) return err("secret", "비밀번호 칸은 다루지 않습니다.");
    const base = { bubbles: true, cancelable: true, clientX: x, clientY: y, view: window };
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
      const el = document.elementFromPoint(Number(args.x), Number(args.y));
      if (el) {
        const c = el.closest(SELECTOR) || el;
        res.at = { tag: c.tagName.toLowerCase(), label: labelOf(c) || trim(c.textContent, 60), secret: isSecret(c),
          submit: (c.tagName === "BUTTON" && (c.getAttribute("type") || "submit") === "submit" && !!c.form) || (c.tagName === "INPUT" && (c.getAttribute("type") || "") === "submit") };
      }
    }
    return res;
  }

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

  function sanitize(html) { // 허용한 태그만 남긴 새 조각(스크립트·이벤트 속성·스타일·javascript: 주소는 모두 버린다)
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
          if (!/^(https?:|data:image\/(png|jpeg|gif|webp|svg\+xml);)/i.test(u)) continue;
          const im = src.createElement("img"); im.setAttribute("src", u);
          for (const a of ["alt", "width", "height"]) if (ch.getAttribute(a)) im.setAttribute(a, ch.getAttribute(a).slice(0, 200));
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
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const el = n.el;
    if (!isRich(el)) return err("not_rich", "서식 있는 편집 영역(contenteditable)이 아닙니다. 일반 입력칸에는 web_fill을 쓰세요.");
    const html = String(args.html == null ? "" : args.html);
    if (html.length > 40000) return err("too_long", "한 번에 넣을 수 있는 내용은 약 4만 자까지입니다. 나눠서 넣으세요.");
    const frag = sanitize(html);
    const pics = frag.querySelectorAll("img,svg").length;
    const want = norm(frag.querySelectorAll("svg").length ? Array.from(frag.childNodes).filter((c) => !(c.tagName && c.tagName.toLowerCase() === "svg")).map((c) => c.textContent).join("") : frag.textContent);
    if (!want && !pics) return err("empty", "넣을 내용이 없습니다(허용되지 않는 태그만 있거나 비어 있음).");
    const cleanHtml = frag.innerHTML, plain = toPlain(frag), expect = structureOf(frag);
    const mode = String(args.mode || "append");
    const replace = mode === "replace";
    const doc = el.ownerDocument, W = doc.defaultView || window;
    let target = null, targetIndex = 0, targetPos = -1;
    const at = parseBlock(args.block);
    if (at.item && (mode === "before" || mode === "after")) return insertAtItem(el, at, mode, frag, cleanHtml, plain, args);
    if (at.item) return err("bad_args", "목록 항목 번호(" + args.block + ")는 mode before/after에만 씁니다. 항목 글을 고치려면 web_replace_text를 쓰세요.");
    if (["before", "after", "replace_block"].includes(mode)) {
      const bl = blockNodes(el);
      targetIndex = at.block;
      target = bl[targetIndex - 1];
      if (!target) return err("bad_block", "블록 번호 " + args.block + "이(가) 없습니다(1~" + bl.length + "). web_blocks로 다시 보세요.");
      targetPos = targetIndex - 1;
      if (mode === "replace_block") {
        const d = removeBlock(el, target);
        if (!d.ok) return d;
        const nb = blockNodes(el);
        target = nb[targetIndex - 2] || null; // 지운 자리의 앞 블록 뒤에 넣는다(맨 앞이면 첫 블록 앞)
        targetPos = targetIndex - 2;
      }
    }
    // 편집기가 붙여넣기를 거절하며 다시 그리면 잡아 둔 블록이 문서에서 떨어진다: 같은 자리의 블록을 다시 찾는다
    // (예전에는 떨어진 블록 뒤에 커서를 잡다 InvalidNodeTypeError로 멈췄다)
    const cur = () => (target && target.isConnected) ? target : (targetPos >= 0 ? (blockNodes(el)[targetPos] || null) : null);
    el.scrollIntoView({ block: "center", inline: "nearest" });
    el.focus();
    const sel = W.getSelection();
    let fellBack = false;
    const place = () => {
      const r = doc.createRange();
      try {
        const t = cur();
        if (mode === "before" || (mode === "replace_block" && !t)) {
          const first = t || blockNodes(el)[0];
          const prev = mode === "before" && targetIndex > 1 ? blockNodes(el)[targetIndex - 2] : null;
          if (prev) caretAfter(r, prev);
          else if (first) { r.setStart(first, 0); r.collapse(true); }
          else { r.selectNodeContents(el); r.collapse(false); }
        } else if ((mode === "after" || mode === "replace_block") && t) caretAfter(r, t);
        else { r.selectNodeContents(el); if (!replace) r.collapse(false); }
      } catch (e) { // 자리를 잡지 못했다: 끝에 넣고 결과에 알린다
        fellBack = true;
        r.selectNodeContents(el); r.collapse(false);
      }
      sel.removeAllRanges(); sel.addRange(r);
    };
    place();
    if (replace) { // 영역 비우기: 지우기 명령으로 비우고, 글자는 없는데 빈 블록(제목 등)만 남았으면 그것도 치운다(안 그러면 새 글이 그 블록 안에 들어간다)
      try { doc.execCommand("delete"); } catch (e) { /* 아래에서 확인 */ }
      if (!norm(el.textContent) && el.firstElementChild) el.replaceChildren();
      place();
    }
    const before = structureOf(el), beforeText = norm(el.textContent), beforePics = el.querySelectorAll("img,svg").length;
    const present = () => (want ? (replace ? norm(el.textContent).includes(want) : count(norm(el.textContent), want) > count(beforeText, want))
                                : el.querySelectorAll("img,svg").length > (replace ? 0 : beforePics));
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
    // svg를 앱이 그린 그림(F3): 글 속 자리표를 지우고 그 자리에 그림 파일을 붙여 넣는다(편집기가 그림 올리기로 처리)
    const pictures = Array.isArray(args.pictures) ? args.pictures : [];
    const placed = [], missed = [];
    for (const p of pictures) {
      const how = await placePicture(el, p);
      (how ? placed : missed).push(how ? { marker: p.marker, method: how } : p.marker);
    }
    if (pictures.length) expect.images += placed.length;
    const now = structureOf(el), actual = {}, mismatch = [];
    for (const k of Object.keys(expect)) {
      actual[k] = replace ? now[k] : now[k] - before[k];
      if (args.check_structure !== false && actual[k] !== expect[k]) mismatch.push(k);
    }
    if (missed.length) mismatch.push("pictures");
    const res = { ok: true, method, verified: mismatch.length === 0, structure: { expected: expect, actual, mismatch },
      inserted_chars: want.length, text_present: true };
    if (pictures.length) res.pictures = { placed: placed.length, missed };
    if (fellBack) res.placed_at_end = true;
    if (target || mode === "before") res.blocks = blockList(el).slice(0, 40);
    return res;
  }

  function findText(root, needle) { // needle이 든 글자 노드와 위치
    const w = root.ownerDocument.createTreeWalker(root, 4);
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
    const r = doc.createRange();
    r.setStart(hit.node, hit.i); r.setEnd(hit.node, hit.i + p.marker.length);
    sel.removeAllRanges(); sel.addRange(r);
    try { doc.execCommand("delete"); } catch (e) { /* 아래 확인 */ }
    if (findText(el, p.marker)) { const h2 = findText(el, p.marker); h2.node.nodeValue = h2.node.nodeValue.replace(p.marker, ""); }
    const caret = sel.rangeCount ? sel.getRangeAt(0).cloneRange() : null;
    const before = el.querySelectorAll("img").length;
    try {
      const dt = new DataTransfer();
      dt.items.add(b64file(p.png_base64, "그림.png", "image/png"));
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      for (let i = 0; i < 25 && el.querySelectorAll("img").length <= before; i++) await sleep(100);
      if (el.querySelectorAll("img").length > before) return "paste";
    } catch (e) { /* 다음 방법 */ }
    if (caret) { sel.removeAllRanges(); sel.addRange(caret); }
    try { doc.execCommand("insertHTML", false, '<img src="data:image/png;base64,' + p.png_base64 + '" alt="그림">'); } catch (e) { /* 아래 확인 */ }
    await sleep(150);
    if (el.querySelectorAll("img").length > before) return "insertHTML";
    if (caret && caret.startContainer.isConnected) { // 넣지 못했으면 자리표를 되돌려 둔다(어디에 그림이 빠졌는지 보이게)
      sel.removeAllRanges(); sel.addRange(caret);
      try { doc.execCommand("insertText", false, p.marker); } catch (e) { /* 무시 */ }
    }
    return "";
  }

  // ---- 편집기 블록(문단·제목·목록·표·그림·매크로 상자) -------------------------------------------------
  function blockNodes(el) { // 편집 영역의 바로 아래 자식 중 보이는 블록(빈 글자 노드 제외)
    return Array.from(el.children).filter((c) => !/^(BR|SCRIPT|STYLE)$/.test(c.tagName) && (visible(c) || c.offsetHeight > 0 || c.textContent.trim()));
  }
  function caretAfter(r, node) { // 블록 끝에 글자 커서(편집 불가 블록이면 그 뒤)
    if (node.isContentEditable && node.lastChild !== null) { r.selectNodeContents(node); r.collapse(false); }
    else { r.setStartAfter(node); r.collapse(true); }
  }
  function blockInfo(c, i) {
    const t = c.tagName.toLowerCase();
    const macro = c.getAttribute("data-macro") || c.getAttribute("data-macro-name") || c.getAttribute("data-type") || "";
    const type = macro ? "macro:" + macro : /^h[1-6]$/.test(t) ? "heading" : t === "p" ? "paragraph" : /^(ul|ol)$/.test(t) ? "list"
      : t === "table" ? "table" : (t === "figure" || t === "img" || c.querySelector("img,svg,canvas")) && !c.textContent.trim() ? "image"
      : t === "pre" ? "code" : t === "hr" ? "divider" : t;
    const d = { block: i + 1, type, text: trim(c.innerText || c.textContent || "", 80) };
    const pics = c.querySelectorAll("img,svg").length;
    if (pics) d.pictures = pics;
    if (type === "list") { // 목록은 항목까지 번호를 준다(3.2 = 3번 블록의 둘째 항목): 항목 단위로 넣고 고칠 때 쓴다
      const items = listItems(c);
      d.items = items.slice(0, 30).map((li, k) => ({ item: (i + 1) + "." + (k + 1), text: trim(li.innerText || li.textContent || "", 60) }));
      if (items.length > 30) d.more_items = items.length - 30;
    }
    if (c.isContentEditable === false || c.getAttribute("contenteditable") === "false") d.locked = true;
    return d;
  }
  function blockList(el) { return blockNodes(el).map(blockInfo); }
  function listItems(list) { return Array.from(list.children).filter((x) => x.tagName === "LI"); }
  function parseBlock(v) { // 3 → {block:3}, "3.2" → {block:3, item:2}
    const m = String(v == null ? "" : v).trim().match(/^(\d+)(?:\.(\d+))?$/);
    return m ? { block: Number(m[1]), item: m[2] ? Number(m[2]) : 0 } : { block: NaN, item: 0 };
  }
  function itemTexts(el) { // 모든 목록 항목 글(항목이 사라졌는지 대조용)
    return blockNodes(el).filter((b) => /^(UL|OL)$/.test(b.tagName)).flatMap((b) => listItems(b).map((li) => norm(li.textContent)));
  }
  // 목록 항목 앞뒤에 넣기(F5): 항목을 더하면 같은 목록에, 문단·표 같은 블록이면 목록을 그 자리에서 나눈다. 다른 항목은 그대로인지 확인한다.
  async function insertAtItem(el, at, mode, frag, cleanHtml, plain, args) {
    const doc = el.ownerDocument, sel = (doc.defaultView || window).getSelection();
    const list = blockNodes(el)[at.block - 1];
    if (!list || !/^(UL|OL)$/.test(list.tagName)) return err("bad_block", "블록 " + at.block + "은(는) 목록이 아닙니다. web_blocks로 다시 보세요.");
    const items = listItems(list), li = items[at.item - 1];
    if (!li) return err("bad_block", "항목 " + args.block + "이(가) 없습니다(" + at.block + ".1~" + at.block + "." + items.length + ").");
    const beforeItems = itemTexts(el), beforeBlocks = blockNodes(el).length;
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
    return { ok: true, method, verified: true, item: args.block, blocks: blockList(el).slice(0, 40), added_blocks: blockNodes(el).length - beforeBlocks };
  }
  // 블록 안 글자 찾아 바꾸기(F5): 블록(또는 목록 항목)을 통째로 바꾸지 않고 그 글자만
  function replace_text(args) {
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const el = n.el;
    if (!isRich(el)) return err("not_rich", "서식 있는 편집 영역(rich=true)에서만 씁니다.");
    const at = parseBlock(args.block), find = String(args.find || ""), repl = String(args.replace == null ? "" : args.replace);
    if (!find) return err("bad_args", "find(찾을 글자)가 비었습니다.");
    let scope = blockNodes(el)[at.block - 1];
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
    const otherKeys = blockNodes(el).filter((b) => !b.contains(scope) && b !== scope).map(blockKey);
    el.focus();
    for (const [t, i] of hits.reverse()) {
      const r = doc.createRange(); r.setStart(t, i); r.setEnd(t, i + find.length); sel.removeAllRanges(); sel.addRange(r);
      if (repl) doc.execCommand("insertText", false, repl); else doc.execCommand("delete");
    }
    const others = blockNodes(el).filter((b) => !b.contains(sel.anchorNode)).map(blockKey);
    const intact = otherKeys.every((k) => others.includes(k));
    const now = scope.isConnected ? norm(scope.textContent) : "";
    const ok = intact && (!repl || now.includes(norm(repl)));
    return ok ? { ok: true, replaced: hits.length, verified: true, text: trim(scope.textContent, 120) }
      : err("verify_failed", "바꾼 뒤 확인이 맞지 않습니다(다른 블록이 바뀌었거나 새 글자가 없음). 실행 취소로 되돌리고 사용자에게 알리세요.");
  }
  function blocks(args) {
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    if (!isRich(n.el)) return err("not_rich", "서식 있는 편집 영역(rich=true)에서만 블록을 볼 수 있습니다.");
    const list = blockList(n.el);
    return { ok: true, blocks: list.slice(0, 120), total: list.length };
  }
  function blockKey(c) { // 블록 비교용(선택 표시 같은 겉모양 변화는 무시): 태그 + 글자 + 안의 입력칸 값
    const vals = Array.from(c.querySelectorAll("textarea,input")).map((x) => x.value).join("|");
    return c.tagName + ":" + norm(c.textContent) + ":" + norm(vals) + ":" + c.querySelectorAll("img,svg").length;
  }
  function removeBlock(el, node) {
    const doc = el.ownerDocument, sel = doc.getSelection();
    const sig = blockInfo(node, blockNodes(el).indexOf(node));
    const others = blockNodes(el).filter((c) => c !== node).map(blockKey);
    const intact = () => { const left = blockNodes(el).map(blockKey); return left.length === others.length && others.every((o, i) => left[i] === o); };
    el.focus();
    const r = doc.createRange(); r.selectNode(node); sel.removeAllRanges(); sel.addRange(r);
    try { doc.execCommand("delete"); } catch (e) { /* 아래 확인 */ }
    if (!node.isConnected && intact()) return { ok: true, deleted: sig, method: "delete" };
    if (!node.isConnected || !intact()) { // 지우기 명령이 옆 블록까지 건드렸으면 되돌린다
      try { doc.execCommand("undo"); } catch (e) { /* 무시 */ }
    }
    if (!node.isConnected) { // 되돌리기로 원래 노드가 돌아오지 않았으면 같은 글자의 블록을 찾는다
      const same = blockNodes(el).filter((c) => blockKey(c) === blockKey(node));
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
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    if (!isRich(n.el)) return err("not_rich", "서식 있는 편집 영역(rich=true)에서만 블록을 지울 수 있습니다.");
    const bl = blockNodes(n.el), node = bl[Number(args.block) - 1];
    if (!node) return err("bad_block", "블록 번호 " + args.block + "이(가) 없습니다(1~" + bl.length + ").");
    const before = bl.length;
    const r = removeBlock(n.el, node);
    if (!r.ok) return r;
    return { ok: true, deleted: r.deleted, verified: blockNodes(n.el).length === before - 1, blocks: blockList(n.el).slice(0, 40) };
  }

  // 그림 붙이기: 페이지 안에서 만든 DataTransfer에 그림 파일을 담아 paste 이벤트로(사용자 클립보드는 쓰지 않음)
  async function paste_image(args) {
    const n = need(args, ["edit"]);
    if (n.e) return n.e;
    const el = n.el;
    if (!isRich(el)) return err("not_rich", "서식 있는 편집 영역(rich=true)에만 그림을 붙일 수 있습니다.");
    const b64 = String(args.png_base64 || "");
    if (!b64 || b64.length > 15000000) return err("bad_image", "그림이 없거나 너무 큽니다.");
    const doc = el.ownerDocument, W = doc.defaultView || window, sel = W.getSelection();
    el.focus();
    const bl = blockNodes(el), at = args.block ? bl[Number(args.block) - 1] : null;
    const r = doc.createRange();
    if (at) caretAfter(r, at); else { r.selectNodeContents(el); r.collapse(false); }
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
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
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

  globalThis.__eww = { snapshot, text, fill, select, check, click, press, insert_rich, focus_info, type_sim, mouse_sim, view_info,
    blocks, delete_block, paste_image, replace_text, version: 5 };
})();
