"""조작 방식(어댑터) 자동 판정. 명세: doc/specs/adapters.md

창을 연결할 때 "이 프로그램은 어떤 방식으로 읽고 쓸 수 있나"를 읽기 전용으로 조사한다.
메시지를 보내지 않거나(클래스 이름·크기만), 안전한 읽기 메시지(WM_GETTEXT)만 쓴다. 입력·클릭은 하지 않는다.

판정 결과는 사용자에게 "정확도"로 보여 주고, 일반 모드 도구가 어떤 방식을 섞어 쓸지의 근거가 된다.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import win32 as w

# 표준 컨트롤로 보는 창 클래스(앞부분 또는 포함 문자열)
STD_PREFIX = ("Edit", "Button", "ComboBox", "ListBox", "Static", "SysListView32", "SysTreeView32", "SysTabControl32",
              "msctls_", "RICHEDIT", "RichEdit", "ThunderRT6", "ThunderRT5", "WindowsForms10", "ScrollBar", "ToolbarWindow32",
              "ComboLBox", "ReBarWindow32", "SysHeader32", "SysDateTimePick32", "Afx:")
STD_HAS = ("TextBox", "ComboBox", "CommandButton", "CheckBox", "OptionButton", "ListBox", "Label")
BROWSER_EXE = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "whale.exe"}
OFFICE_EXE = {"excel.exe": "Excel.Application", "winword.exe": "Word.Application", "powerpnt.exe": "PowerPoint.Application"}


def is_std_class(cls: str) -> bool:
    return cls.startswith(STD_PREFIX) or any(s in cls for s in STD_HAS)


def exe_name(hwnd: int) -> str:
    try:
        from ..winpick import window_info  # 지연 import

        p = window_info(hwnd).exe_path or ""
        return Path(p).name.lower()
    except Exception:  # noqa: BLE001
        return ""


def count_controls(hwnd: int) -> dict:
    """자식 창을 세어 표준 컨트롤과 자체 그림 컨트롤의 비율을 본다(메시지는 안 보냄)."""
    std = custom = text_capable = 0
    classes: dict[str, int] = {}
    for c in w.children(hwnd):
        if not w.IsWindowVisible(c):
            continue
        cls = w.class_name(c)
        classes[cls] = classes.get(cls, 0) + 1
        if is_std_class(cls):
            std += 1
            if "Edit" in cls or "RICHEDIT" in cls.upper() or "TextBox" in cls:
                text_capable += 1
        else:
            custom += 1
    top = sorted(classes.items(), key=lambda kv: -kv[1])[:6]
    return {"std": std, "custom": custom, "edits": text_capable, "top_classes": top}


def uia_stats(hwnd: int, limit: int = 300, budget: float = 3.0) -> dict:
    """UI Automation 트리를 앞에서부터 limit개까지 훑어 요소 수와 이름이 있는 비율을 센다."""
    try:
        import comtypes  # noqa: F401
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U

        ui = comtypes.CoCreateInstance(U.CUIAutomation._reg_clsid_, interface=U.IUIAutomation,
                                       clsctx=comtypes.CLSCTX_INPROC_SERVER)
        root = ui.ElementFromHandle(hwnd)
        walker = ui.RawViewWalker
        t0, n, named = time.time(), 0, 0
        queue = [root]
        while queue and n < limit and time.time() - t0 < budget:
            e = queue.pop(0)
            n += 1
            try:
                if e.CurrentName:
                    named += 1
                c = walker.GetFirstChildElement(e)
                while c and len(queue) < limit * 2:
                    queue.append(c)
                    c = walker.GetNextSiblingElement(c)
            except Exception:  # noqa: BLE001
                continue
        return {"ok": True, "elements": n, "named": named, "capped": n >= limit or bool(queue)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


def _office_com(prog_id: str) -> tuple[bool, str]:
    try:
        import win32com.client  # type: ignore

        win32com.client.GetActiveObject(prog_id)
        return True, "실행 중인 %s에 COM으로 연결할 수 있습니다." % prog_id
    except Exception as e:  # noqa: BLE001
        return False, "COM 연결 실패(%s)" % type(e).__name__


def detect_adapter(hwnd: int, with_uia: bool = True) -> dict:
    """창 하나를 조사해 어댑터별 사용 가능 여부와 정확도를 돌려준다."""
    exe = exe_name(hwnd)
    cls = w.class_name(hwnd)
    ctl = count_controls(hwnd)
    cands: list[dict] = []

    def add(adapter, status, accuracy, reason):
        cands.append({"adapter": adapter, "status": status, "accuracy": accuracy, "reason": reason})

    # 1. Office COM
    if exe in OFFICE_EXE:
        ok, why = _office_com(OFFICE_EXE[exe])
        add("office_com", "ready" if ok else "unavailable", "높음" if ok else "-", why)
    elif exe in ("xlview.exe", "wordview.exe", "pptview.exe"):
        add("office_com", "unavailable", "-", "Office 뷰어는 COM(자동화)을 제공하지 않습니다.")
    else:
        add("office_com", "n/a", "-", "Office 프로그램이 아닙니다.")

    # 2. 웹(확장)
    if exe in BROWSER_EXE or cls.startswith("Chrome_WidgetWin"):
        add("web_extension", "unavailable", "-", "브라우저 확장 연동이 아직 구현되지 않았습니다(A2).")
    else:
        add("web_extension", "n/a", "-", "브라우저·Electron 창이 아닙니다.")

    # 3. Win32 컨트롤
    if ctl["std"] >= 3 and ctl["std"] >= ctl["custom"]:
        add("win32", "ready", "높음", "표준 컨트롤 %d개, 자체 그림 컨트롤 %d개" % (ctl["std"], ctl["custom"]))
    elif ctl["std"] >= 1:
        add("win32", "partial", "보통", "표준 컨트롤 %d개(입력칸 %d개)만 읽고 씁니다. 나머지 %d개는 화면으로 봐야 합니다."
            % (ctl["std"], ctl["edits"], ctl["custom"]))
    else:
        add("win32", "unavailable", "-", "읽고 쓸 수 있는 표준 컨트롤이 없습니다(자식 창 %d개)." % ctl["custom"])

    # 4. UI Automation
    if with_uia:
        u = uia_stats(hwnd)
        if not u["ok"]:
            add("uia", "unavailable", "-", "UI Automation 조사 실패: %s" % u["error"])
        else:
            n, named = u["elements"], u["named"]
            if n >= 30 and named / max(n, 1) >= 0.5:
                add("uia", "ready", "보통", "접근성 요소 %d개%s, 이름 있는 것 %d개" % (n, "+" if u["capped"] else "", named))
            elif n >= 5:
                add("uia", "partial", "낮음", "접근성 요소 %d개(이름 있는 것 %d개). 일부만 읽힙니다(툴바·메뉴 정도일 수 있음)." % (n, named))
            else:
                add("uia", "unavailable", "-", "접근성 요소가 거의 없습니다(%d개)." % n)
    else:
        add("uia", "unknown", "-", "조사하지 않았습니다.")

    # 5. 비전
    add("vision", "ready", "낮음", "화면 캡처를 AI가 읽고 좌표로 조작합니다(항상 가능, 느리고 부정확).")

    order = ["office_com", "web_extension", "win32", "uia", "vision"]
    st = {c["adapter"]: c["status"] for c in cands}
    use = [a for a in order if st[a] == "ready" and a != "vision"]
    partial = [a for a in order if st[a] == "partial"]
    if use:
        recommended = use[:1] + partial
    else:
        recommended = partial
    recommended = recommended + ["vision"]
    names = {"office_com": "Office(COM)", "web_extension": "웹 확장", "win32": "Win32 컨트롤", "uia": "UI Automation",
             "vision": "화면(비전)"}
    main = recommended[0]
    acc = next(c["accuracy"] for c in cands if c["adapter"] == main)
    summary = " + ".join(names[a] for a in recommended) + " (주 방식 정확도: %s)" % acc
    return {"exe": exe, "class": cls, "title": w.caption(hwnd), "controls": ctl, "candidates": cands,
            "recommended": recommended, "summary": summary}
