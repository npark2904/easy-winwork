"""도구 콘솔: AI 없이 의미 단위 도구를 한글 명령으로 직접 호출한다(dev/도구_콘솔.bat).

워커를 따로 띄워 IPC로 부른다(실제 구조와 같음). --mode admin이면 관리자 권한 워커(UAC 확인 창).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import shlex
import sys
from pathlib import Path

from .client import ROOT, WorkerClient, WorkerError, launch_worker

HELP = """명령 (칸 이름에 공백이 있어도 됩니다)
  상태 | 상태 전체            현재 화면 요약
  칸목록                     이 화면의 칸 이름
  열기 <화면>                화면 열기 (예: 열기 접수_IL_GENERAL)
  읽기 <칸>                  값 읽기
  입력 <칸> <값>             값 넣기(콤보·날짜·체크·검색 칸도 됨)
  선택 <칸> <항목>  | 목록 <칸>
  체크 <칸> 켜기|끄기
  날짜 <칸> 2026-12-31
  탭 <탭 이름>
  검색 <칸> <검색어> [번호]  돋보기 검색 팝업으로 선택
  클릭 <버튼>                위험 버튼(등록 등)은 승인(y/n)을 물어봄
  그리드 <표 이름>
  대화상자 | 응답 <버튼>      대화상자 읽기(팝업 칸 포함) / 버튼 누르기(저장 등 위험 버튼은 승인)
  팝업칸 <번호|이름> <값>    지도에 없는 팝업의 칸에 입력
  화면 [칸]                  캡처를 data/screens/에 저장
  기다리기 대화상자|대화상자없음 [초]
  정지 | 재개 | 상태정보 | 도움말 | 끝
비상정지: Ctrl+Alt+Q (어느 창에서나)"""


class Console:
    def __init__(self, client: WorkerClient, out=print, ask=input):
        self.c = client
        self.out = out
        self.ask = ask
        self.names: list[str] = []
        self.tabs: list[str] = []
        self.toolbar: list[str] = []

    def refresh_names(self):
        try:
            r = self.c.request("field_names")
            self.names = sorted([n for n, _ in r["fields"]] + r["aliases"], key=len, reverse=True)
            self.tabs = r["tabs"]
            self.toolbar = r["toolbar"]
        except WorkerError:
            self.names = []

    def split_field(self, rest: str) -> tuple[str, str]:
        """'Protocol / Standard MS 0850' → ('Protocol / Standard', 'MS 0850'). 가장 긴 칸 이름부터 맞춘다."""
        rest = rest.strip()
        for n in self.names + self.toolbar:
            if rest == n:
                return n, ""
            if rest.startswith(n + " "):
                return n, rest[len(n) + 1:].strip()
        parts = rest.split(" ", 1)
        return parts[0], (parts[1] if len(parts) > 1 else "")

    def tool(self, name, **args):
        r = self.c.call_tool(name, **args)
        if not r.get("ok") and r.get("error", {}).get("code") == "needs_approval":
            action = r["error"]["action"]
            yn = self.ask("⚠ 위험 동작 '%s'을 실행할까요? (y/n): " % action.split(":", 1)[-1]).strip().lower()
            if yn in ("y", "yes", "예", "ㅛ"):
                tok = self.c.request("issue_approval", action=action)["token"]
                r = self.c.call_tool(name, **args, approval=tok)
            else:
                self.out("취소했습니다.")
                return r
        self.show(r)
        return r

    def show(self, r: dict):
        if not r.get("ok"):
            e = r.get("error", {})
            self.out("✗ [%s] %s" % (e.get("code"), e.get("message")))
            for k in ("candidates", "notes"):
                if e.get(k):
                    self.out("  " + ("\n  ".join(map(str, e[k])) if isinstance(e[k], list) else str(e[k])))
            if e.get("dialogs"):
                self.out("  대화상자: %s" % json.dumps(e["dialogs"], ensure_ascii=False))
            if "failed" in r:
                self.out("  완료 %d / %d" % (r.get("done", 0), r.get("count", 0)))
            return
        if "text" in r:
            self.out(r["text"])
            return
        if "png_base64" in r and "bytes" in r:
            d = ROOT / "data" / "screens"
            d.mkdir(parents=True, exist_ok=True)
            p = d / ("화면-%s.png" % dt.datetime.now().strftime("%H%M%S"))
            p.write_bytes(base64.b64decode(r["png_base64"]))
            self.out("✓ 저장: %s (%dx%d, %d바이트)" % (p, r["w"], r["h"], r["bytes"]))
            return
        if "rows" in r:
            if r.get("columns"):
                self.out("  " + " | ".join(r["columns"]))
            for i, row in enumerate(r["rows"], 1):
                self.out("%3d. %s" % (i, " | ".join(row)))
            self.out("  (총 %d행)" % r["total"])
            return
        body = {k: v for k, v in r.items() if k != "ok"}
        self.out("✓ " + json.dumps(body, ensure_ascii=False))

    def run_line(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return True
        cmd, _, rest = line.partition(" ")
        rest = rest.strip()
        try:
            if cmd in ("끝", "종료", "exit", "quit"):
                return False
            if cmd in ("도움말", "help", "?"):
                self.out(HELP)
            elif cmd == "상태":
                self.tool("get_state", all_tabs=(rest == "전체"))
            elif cmd == "칸목록":
                self.refresh_names()
                r = self.c.request("field_names")
                self.out("[%s]" % r["screen"])
                self.out(", ".join("%s(%s)" % (n, k) for n, k in r["fields"]))
            elif cmd == "열기":
                self.tool("open_screen", screen=rest)
                self.refresh_names()
            elif cmd == "읽기":
                self.tool("read_field", field=self.split_field(rest)[0])
            elif cmd == "입력":
                f, v = self.split_field(rest)
                self.tool("set_field", field=f, value=v)
            elif cmd == "선택":
                f, v = self.split_field(rest)
                self.tool("select_option", field=f, option=v)
            elif cmd == "목록":
                self.tool("list_options", field=self.split_field(rest)[0])
            elif cmd == "체크":
                f, v = self.split_field(rest)
                self.tool("toggle", field=f, on=v.strip() not in ("끄기", "off", "false", "0", "해제"))
            elif cmd == "날짜":
                f, v = self.split_field(rest)
                self.tool("set_date", field=f, date=v)
            elif cmd == "탭":
                self.tool("switch_tab", tab=rest)
            elif cmd == "검색":
                f, v = self.split_field(rest)
                parts = shlex.split(v) if v else []
                choose = None
                if len(parts) >= 2 and parts[-1].isdigit():
                    choose = int(parts[-1])
                    v = " ".join(parts[:-1])
                self.tool("lookup", field=f, keyword=v, **({"choose": choose} if choose else {}))
            elif cmd == "클릭":
                self.tool("click", button=self.split_field(rest)[0])
            elif cmd == "그리드":
                self.tool("read_grid", grid=self.split_field(rest)[0])
            elif cmd == "대화상자":
                r = self.c.call_tool("read_dialog")
                ds = r.get("dialogs", [])
                if not ds:
                    self.out("떠 있는 대화상자가 없습니다.")
                for d in ds:
                    self.out("[%s] %s  버튼: %s" % (d["title"], d["text"], " / ".join(d["buttons"])))
                    for f in d.get("fields", []):
                        v = "(비밀번호 칸)" if f.get("password") else f.get("value")
                        self.out("   칸 %d %s%s = %r" % (f["no"], f["kind"], " " + f["label"] if f.get("label") else "", v))
                    if d.get("note"):
                        self.out("   ※ " + d["note"])
            elif cmd == "팝업칸":
                parts = rest.split(" ", 1)
                self.tool("set_dialog_field", field=parts[0], value=parts[1] if len(parts) > 1 else "")
            elif cmd == "응답":
                self.tool("answer_dialog", button=rest)
            elif cmd == "화면":
                self.tool("screenshot", target=self.split_field(rest)[0] if rest else "form")
            elif cmd == "기다리기":
                parts = rest.split()
                what = {"대화상자": "dialog", "대화상자없음": "no_dialog"}.get(parts[0] if parts else "", "dialog")
                self.tool("wait_for", what=what, timeout=float(parts[1]) if len(parts) > 1 else 5)
            elif cmd == "정지":
                self.out(str(self.c.request("stop")))
            elif cmd == "재개":
                self.out(str(self.c.request("resume")))
            elif cmd == "상태정보":
                self.out(json.dumps(self.c.request("status"), ensure_ascii=False))
            else:
                self.out("모르는 명령입니다. '도움말'을 입력하세요.")
        except WorkerError as e:
            self.out("✗ [%s] %s" % (e.code, e))
        return True


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    p = argparse.ArgumentParser(prog="easywinwork console")
    p.add_argument("--mode", choices=["normal", "admin", "x86"], default="normal")
    p.add_argument("--app", default="mockapp")
    p.add_argument("--title", default=None, help="대상 창 제목에 들어 있는 글자")
    p.add_argument("--script", default=None, help="명령 파일(한 줄에 하나)을 실행하고 끝냄")
    a = p.parse_args(argv)
    print("워커 시작 중... (%s)" % a.mode)
    c = launch_worker(a.mode, a.app)
    try:
        st = c.request("status")
        print("워커: %dbit, 관리자=%s, 비상정지 단축키=%s" % (st["bits"], st["admin"], "Ctrl+Alt+Q" if st["hotkey"] else "등록 실패"))
        try:
            r = c.request("attach", title_contains=a.title)
            print("연결됨: %s" % r["title"])
            if r.get("warning"):
                print("⚠ " + r["warning"])
        except WorkerError as e:
            print("✗ %s" % e)
            print("대상 프로그램을 먼저 실행한 뒤 이 콘솔을 다시 여세요.")
            return 2
        con = Console(c)
        con.refresh_names()
        if a.script:
            for line in Path(a.script).read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.startswith("#"):
                    print("> " + line)
                    if not con.run_line(line):
                        break
            return 0
        print(HELP)
        while True:
            try:
                line = input("\n명령> ")
            except (EOFError, KeyboardInterrupt):
                break
            if not con.run_line(line):
                break
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
