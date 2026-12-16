"""가상 메모장(시험용, R1): 창 메시지로 보낸 Enter를 받지 않는 편집 창. 원노트처럼 글자는 창 메시지(WM_CHAR)로 들어가지만
줄바꿈은 실제 키 입력(SendInput·하드웨어)으로만 된다. 실제 원노트는 사용자 계정이라 시험에 쓰지 않는다. 모든 내용은 가상이다.

- 편집 영역은 표준 입력칸(EDIT)이 아닌 직접 그린 창(클래스 EwwNoteCanvas)이다. WM_SETTEXT·EM_REPLACESEL은 받지 않는다.
- 줄바꿈: WM_KEYDOWN(VK_RETURN)의 입력 출처가 실제 입력(GetCurrentInputMessageSource: 주입·하드웨어)일 때만. WM_CHAR '\\r'은 무시.
- Ctrl+A(문자 1) 전체 선택, 선택 중 Backspace·Delete로 지움, Ctrl+Z(문자 26) 한 단어씩 실행 취소(실행 취소 반복 함정 재현).
- WM_GETTEXT는 편집 내용을 돌려준다(접근성으로 읽을 수 있게). 상태는 명령줄의 JSON 파일에 바뀔 때마다 쓴다(시험 판정용).

실행: python tests/mock_note.py <상태.json> [처음 글]
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import sys

u32 = ctypes.WinDLL("user32", use_last_error=True)
g32 = ctypes.WinDLL("gdi32")
k32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT), ("fRestore", wt.BOOL), ("fIncUpdate", wt.BOOL),
                ("rgbReserved", ctypes.c_byte * 32)]


class INPUT_MESSAGE_SOURCE(ctypes.Structure):
    _fields_ = [("deviceType", ctypes.c_int), ("originId", ctypes.c_int)]


u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.CreateWindowExW.restype = wt.HWND
# 핸들을 받는 함수는 인자 형을 정한다: 정하지 않으면 64비트 핸들(특히 높은 비트가 선 HDC)이 c_int로 바뀌다 OverflowError가 나
# 그리기가 끊긴다(전체 시험의 평가 기록에서 DrawTextW로 실측)
u32.BeginPaint.argtypes = [wt.HWND, ctypes.c_void_p]
u32.BeginPaint.restype = wt.HDC
u32.EndPaint.argtypes = [wt.HWND, ctypes.c_void_p]
u32.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT]
u32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.SetFocus.argtypes = [wt.HWND]
u32.SetFocus.restype = wt.HWND
u32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
u32.InvalidateRect.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]
u32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPVOID]
u32.LoadCursorW.restype = wt.HANDLE

WM_DESTROY, WM_SIZE, WM_PAINT, WM_SETFOCUS, WM_KEYDOWN, WM_CHAR = 0x0002, 0x0005, 0x000F, 0x0007, 0x0100, 0x0102
WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, WM_LBUTTONDOWN, WM_ACTIVATE = 0x000C, 0x000D, 0x000E, 0x0201, 0x0006
VK_RETURN, VK_DELETE = 0x0D, 0x2E
IMO_INJECTED, IMO_HARDWARE = 0x02, 0x01

STATE = {"path": "", "lines": [""], "selall": False, "undo": [], "undo_count": 0, "enter_ignored": 0}
HWND = {"canvas": 0, "main": 0}


def _real_input() -> bool:
    src = INPUT_MESSAGE_SOURCE()
    if not u32.GetCurrentInputMessageSource(ctypes.byref(src)):
        return False
    return src.originId in (IMO_INJECTED, IMO_HARDWARE)


def text() -> str:
    return "\n".join(STATE["lines"])


def save() -> None:
    if STATE["path"]:
        with open(STATE["path"], "w", encoding="utf-8") as f:
            json.dump({"text": text(), "undo_count": STATE["undo_count"], "enter_ignored": STATE["enter_ignored"]}, f, ensure_ascii=False)
    if HWND["canvas"]:
        u32.InvalidateRect(HWND["canvas"], None, True)


def push_undo(ch: str) -> None:
    # 단어 경계(공백·줄바꿈)마다 실행 취소 지점을 하나 만든다
    if not STATE["undo"] or ch in " \n":
        STATE["undo"].append(list(STATE["lines"]))


def insert(ch: str) -> None:
    if STATE["selall"]:
        STATE["undo"].append(list(STATE["lines"]))
        STATE["lines"], STATE["selall"] = [""], False
    push_undo(ch)
    if ch == "\n":
        STATE["lines"].append("")
    else:
        STATE["lines"][-1] += ch
    save()


def erase() -> None:
    STATE["undo"].append(list(STATE["lines"]))
    if STATE["selall"]:
        STATE["lines"], STATE["selall"] = [""], False
    elif STATE["lines"][-1]:
        STATE["lines"][-1] = STATE["lines"][-1][:-1]
    elif len(STATE["lines"]) > 1:
        STATE["lines"].pop()
    save()


def canvas_proc(h, msg, wp, lp):
    if msg == WM_CHAR:
        ch = int(wp)
        if ch == 13:  # 줄바꿈은 WM_KEYDOWN에서만(실제 입력일 때) 처리한다
            return 0
        if ch == 1:  # Ctrl+A
            STATE["selall"] = True
        elif ch == 26:  # Ctrl+Z: 한 단어씩 되돌림
            if STATE["undo"]:
                STATE["lines"] = STATE["undo"].pop()
                STATE["undo_count"] += 1
                save()
        elif ch == 8:
            erase()
        elif ch >= 0x20:
            insert(chr(ch))
        return 0
    if msg == WM_KEYDOWN:
        if wp == VK_RETURN:
            if _real_input():
                insert("\n")
            else:
                STATE["enter_ignored"] += 1
                save()
            return 0
        if wp == VK_DELETE and STATE["selall"]:
            erase()
            return 0
        return 0
    if msg == WM_GETTEXTLENGTH:
        return len(text().replace("\n", "\r\n"))
    if msg == WM_GETTEXT:
        t = text().replace("\n", "\r\n")
        n = int(wp)
        if n <= 0:
            return 0
        t = t[: n - 1]
        ctypes.memmove(lp, ctypes.create_unicode_buffer(t), (len(t) + 1) * 2)
        return len(t)
    if msg == WM_SETTEXT:  # 원노트처럼 창 글자 바꾸기를 받지 않는다
        return 0
    if msg == WM_LBUTTONDOWN:
        u32.SetFocus(h)
        return 0
    if msg == WM_PAINT:
        ps = PAINTSTRUCT()
        dc = u32.BeginPaint(h, ctypes.byref(ps))
        rc = wt.RECT()
        u32.GetClientRect(h, ctypes.byref(rc))
        rc.left += 8
        rc.top += 6
        shown = text() + ("  [전체 선택됨]" if STATE["selall"] else "")
        u32.DrawTextW(dc, shown, -1, ctypes.byref(rc), 0x0010)  # DT_WORDBREAK
        u32.EndPaint(h, ctypes.byref(ps))
        return 0
    return u32.DefWindowProcW(h, msg, wp, lp)


def main_proc(h, msg, wp, lp):
    if msg == WM_SIZE and HWND["canvas"]:
        u32.MoveWindow(HWND["canvas"], 0, 0, lp & 0xFFFF, (lp >> 16) & 0xFFFF, True)
        return 0
    if msg in (WM_SETFOCUS, WM_ACTIVATE) and HWND["canvas"]:
        u32.SetFocus(HWND["canvas"])
        return 0 if msg == WM_SETFOCUS else u32.DefWindowProcW(h, msg, wp, lp)
    if msg == WM_DESTROY:
        u32.PostQuitMessage(0)
        return 0
    return u32.DefWindowProcW(h, msg, wp, lp)


def main() -> int:
    STATE["path"] = sys.argv[1] if len(sys.argv) > 1 else ""
    if len(sys.argv) > 2 and sys.argv[2]:
        STATE["lines"] = sys.argv[2].split("\n")
    inst = k32.GetModuleHandleW(None)
    procs = (WNDPROC(main_proc), WNDPROC(canvas_proc))  # 참조를 붙잡아 둔다
    for name, proc, bg in (("EwwMockNote", procs[0], 5), ("EwwNoteCanvas", procs[1], 6)):
        wc = WNDCLASSW()
        wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = proc, inst, name
        wc.hCursor = u32.LoadCursorW(None, ctypes.c_void_p(32513))  # IDC_IBEAM
        wc.hbrBackground = bg  # COLOR_WINDOW+1
        u32.RegisterClassW(ctypes.byref(wc))
    main_h = u32.CreateWindowExW(0, "EwwMockNote", "가상 메모장 - 노트", 0x10CF0000, 200, 200, 560, 360, None, None, inst, None)
    HWND["main"] = main_h
    HWND["canvas"] = u32.CreateWindowExW(0x200, "EwwNoteCanvas", "", 0x50000000, 0, 0, 540, 320, main_h, None, inst, None)
    rc = wt.RECT()
    u32.GetClientRect(main_h, ctypes.byref(rc))
    u32.MoveWindow(HWND["canvas"], 0, 0, rc.right, rc.bottom, True)
    u32.SetFocus(HWND["canvas"])
    save()
    msg = wt.MSG()
    while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(msg))
        u32.DispatchMessageW(ctypes.byref(msg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
