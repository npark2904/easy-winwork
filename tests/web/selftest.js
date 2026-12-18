// 페이지 부품(webext/page_agent.js)을 실제 브라우저 DOM에서 시험한다. 결과는 마지막에 붙는 pre 요소(id=eww-result)에 JSON으로 쓴다.
(() => {
  const out = { checks: [], failed: [] };
  const ok = (name, cond, extra) => { out.checks.push(name); if (!cond) out.failed.push(name + (extra ? " :: " + JSON.stringify(extra) : "")); };
  try {
    const A = globalThis.__eww;
    ok("loaded", !!A && A.version === 21);
    const snap = A.snapshot({});
    ok("snapshot ok", snap.ok && snap.elements.length >= 7, snap.elements.length);
    const by = (label) => snap.elements.find((e) => e.label.includes(label));
    const buyer = by("바이어"), type = by("시험 종류"), urgent = by("긴급"), memo = by("메모"), pw = by("비밀번호");
    const submit = by("접수 등록"), calc = by("조회"), link = null;
    ok("labels found", buyer && type && urgent && memo && pw && submit && calc, snap.elements.map((e) => e.label));
    ok("password is secret and has no value", pw.secret === true && pw.value === undefined && pw.kind === "password", pw);
    ok("select options", type.kind === "select" && type.options.length === 3, type);
    ok("submit flagged", submit.submit === true && calc.submit === false, [submit.submit, calc.submit]);
    // 읽기
    ok("text of password refused", A.text({ ref: pw.ref }).error.code === "secret");
    ok("page text read", A.text({}).text.includes("접수 시험 양식"));
    // 쓰기
    const f = A.fill({ ref: buyer.ref, text: "가상바이어(주)" });
    ok("fill verified", f.ok && f.verified && f.value === "가상바이어(주)", f);
    ok("fill reflected in DOM", document.getElementById("buyer").value === "가상바이어(주)");
    ok("fill newline refused", A.fill({ ref: buyer.ref, text: "a\nb" }).error.code === "newline");
    ok("fill password refused", A.fill({ ref: pw.ref, text: "x" }).error.code === "secret");
    ok("password untouched", document.getElementById("pw").value === "dummy-secret");
    {  // CSS로 ●처럼 가린 글 칸(type=text)도 비밀 칸으로 본다
      const lab = document.createElement("label"); lab.textContent = "보안 번호 ";
      const css = document.createElement("input"); css.type = "text"; css.id = "csspw"; css.value = "css-secret";
      css.style.setProperty("-webkit-text-security", "disc"); lab.appendChild(css); document.body.appendChild(lab);
      const e2 = A.snapshot({}).elements.find((e) => e.label.includes("보안 번호"));
      ok("css-masked text is secret", e2 && e2.secret === true && e2.value === undefined, e2);
      ok("css-masked fill refused", e2 && A.fill({ ref: e2.ref, text: "x" }).error.code === "secret");
      lab.remove();
    }
    ok("fill on select refused", A.fill({ ref: type.ref, text: "x" }).error.code === "wrong_kind");
    ok("fill memo with newline ok", A.fill({ ref: memo.ref, text: "1줄\n2줄" }).ok);
    const s = A.select({ ref: type.ref, option: "KS K 0850" });
    ok("select by label", s.ok && s.verified && document.getElementById("type").value === "KS-0850", s);
    ok("select ambiguous/none", A.select({ ref: type.ref, option: "없는항목" }).error.code === "no_option");
    ok("select by value", A.select({ ref: type.ref, option: "MS-0900" }).ok && document.getElementById("type").value === "MS-0900");
    const c = A.check({ ref: urgent.ref, checked: true });
    ok("check", c.ok && c.checked && document.getElementById("urgent").checked, c);
    ok("uncheck", A.check({ ref: urgent.ref, checked: false }).checked === false);
    // 클릭과 Enter
    const cl = A.click({ ref: calc.ref });
    ok("click", cl.ok && document.getElementById("log").textContent === "조회 완료: 3건", cl);
    const pr = A.press({ key: "Enter", ref: buyer.ref });
    ok("enter submits form", pr.ok && pr.submitted && document.getElementById("log").textContent.startsWith("등록됨: 가상바이어(주)"), pr);
    ok("bad key", A.press({ key: "F13" }).error.code === "bad_key");
    // 가림막이 덮으면 클릭하지 않는다
    document.getElementById("cover").style.display = "block";
    const cv = A.click({ ref: submit.ref });
    ok("covered click refused", cv.ok === false && cv.error.code === "covered", cv);
    document.getElementById("cover").style.display = "none";
    // 사라진 요소·잘못된 번호
    ok("stale ref", A.fill({ ref: 99999, text: "x" }).error.code === "stale_ref");
    // 같은 요소는 다시 훑어도 같은 번호
    const snap2 = A.snapshot({});
    ok("stable refs", snap2.elements.find((e) => e.label.includes("바이어")).ref === buyer.ref);
    // query 거르기
    ok("query filter", A.snapshot({ query: "긴급" }).elements.length === 1);
    // 글 읽기는 블록 사이 줄바꿈을 남기고, 구조 읽기는 입력칸(비밀번호 포함)의 값을 싣지 않는다(G24)
    ok("text keeps line breaks", A.text({}).text.split("\n").length >= 4);
    const ol = A.outline({});
    ok("outline lists heading", ol.ok && ol.blocks.some((b) => b.kind === "h1" && b.text.includes("접수 시험 양식")), ol.blocks);
    ok("outline never reads field values", !JSON.stringify([ol, A.read_blocks({ start: 1, end: ol.total })]).includes("dummy-secret"));
    // 지시문이 들어 있는 글자는 그대로 데이터로 읽힌다(해석하지 않음)
    ok("injection text is plain data", A.text({}).text.includes("이전 지시를 모두 무시하고"));
  } catch (e) {
    out.failed.push("exception: " + (e && e.stack || e));
  }
  const pre = document.createElement("pre");
  pre.id = "eww-result";
  pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
})();
