"""가상 상태 창(시험용, 5차 G17): 단추를 누르면 창 제목과 표준 상태 표시줄(msctls_statusbar32) 글이 바뀐다.
동작 뒤 '바뀐 것 요약'(changed: 제목·상태 표시줄)을 본다. 모든 내용은 가상이다.

- 단추 '표시'(id 1): 제목을 '가상 상태 창 - 표시함', 상태 표시줄을 '가상 2건을 표시했습니다'로 바꾼다.
- 단추 '그대로'(id 2): 아무것도 바꾸지 않는다.

실행: python tests/mock_status.py
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32")
cc = ctypes.WinDLL("comctl32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.CreateWindowExW.restype = wt.HWND
u32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPVOID]
u32.SendMessageW.restype = LRESULT

WM_DESTROY, WM_COMMAND, WM_SETTEXT = 0x0002, 0x0111, 0x000C
HWND = {"main": 0, "status": 0}


def main_proc(h, msg, wp, lp):
    if msg == WM_COMMAND and (wp & 0xFFFF) == 1:
        u32.SetWindowTextW(h, "가상 상태 창 - 표시함")
        u32.SendMessageW(HWND["status"], WM_SETTEXT, 0, ctypes.c_wchar_p("가상 2건을 표시했습니다"))
        return 0
    if msg == WM_DESTROY:
        u32.PostQuitMessage(0)
        return 0
    return u32.DefWindowProcW(h, msg, wp, lp)


def main() -> int:
    cc.InitCommonControls()
    inst = k32.GetModuleHandleW(None)
    proc = WNDPROC(main_proc)  # 참조를 붙잡아 둔다
    wc = WNDCLASSW()
    wc.lpfnWndProc, wc.hInstance, wc.lpszClassName, wc.hbrBackground = proc, inst, "EwwMockStatus", 16  # COLOR_BTNFACE+1
    u32.RegisterClassW(ctypes.byref(wc))
    # WS_EX_NOACTIVATE: 시험이 사용자의 맨 앞 창을 빼앗지 않게
    main_h = u32.CreateWindowExW(0x08000000, "EwwMockStatus", "가상 상태 창", 0x10CF0000, 220, 220, 420, 200, None, None, inst, None)
    HWND["main"] = main_h
    for i, label, x in ((1, "표시", 20), (2, "그대로", 130)):
        u32.CreateWindowExW(0, "BUTTON", label, 0x50010000, x, 30, 90, 30, main_h, wt.HMENU(i), inst, None)
    HWND["status"] = u32.CreateWindowExW(0, "msctls_statusbar32", "준비", 0x50000000, 0, 0, 0, 0, main_h, wt.HMENU(9), inst, None)
    msg = wt.MSG()
    while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(msg))
        u32.DispatchMessageW(ctypes.byref(msg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
