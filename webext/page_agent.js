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
    if (!(el instanceof Element) || !el.isConnected) return false;
    const st = getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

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
      const t = lb.split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean).map((n) => n.textContent).join(" ");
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

  function describe(el) {
    const k = kindOf(el);
    const r = el.getBoundingClientRect();
    const d = { ref: ensureRef(el), kind: k, tag: el.tagName.toLowerCase(), label: labelOf(el),
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] };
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
    if (k === "link") {
      try { const u = new URL(el.href, location.href); d.href = trim(u.origin + u.pathname, 120); } catch (e) { /* 무시 */ }
    }
    return d;
  }

  function snapshot(args = {}) {
    const limit = Math.max(1, Math.min(300, Number(args.limit) || 120));
    const q = trim(args.query || "", 60).toLowerCase();
    const out = [];
    let total = 0;
    for (const el of document.querySelectorAll(SELECTOR)) {
      if (!visible(el)) continue;
      if (kindOf(el) === "hidden") continue;
      const d = describe(el);
      if (q && !(d.label + " " + (d.name || "") + " " + (d.value || "")).toLowerCase().includes(q)) continue;
      total++;
      if (out.length < limit) out.push(d);
    }
    return { ok: true, url: location.href, title: trim(document.title, 120), elements: out, total,
      truncated: total > out.length, scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight },
      note: "frames(iframe) 안과 shadow DOM 안은 보이지 않을 수 있습니다." };
  }

  function text(args = {}) {
    const max = Math.max(100, Math.min(8000, Number(args.max) || 4000));
    let el = document.body;
    if (args.ref != null) {
      el = lookup(args.ref);
      if (!el) return err("stale_ref", "그 번호의 요소가 사라졌습니다. web_snapshot을 다시 부르세요.");
      if (isSecret(el)) return err("secret", "비밀번호 칸은 읽지 않습니다.");
    }
    return { ok: true, text: trim(el.innerText || el.textContent || "", max), url: location.href };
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
      const proto = el.tagName === "INPUT" ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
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
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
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
    let el = document.activeElement || document.body;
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
      const all = Array.from(document.querySelectorAll(SELECTOR)).filter(visible);
      const i = all.indexOf(el);
      const nx = all[(i + 1) % all.length];
      if (nx) nx.focus();
    }
    return { ok: true, pressed: key, submitted, prevented };
  }

  globalThis.__eww = { snapshot, text, fill, select, check, click, press, version: 1 };
})();
