"""프로그램 사이 복사해 붙이기(`win_paste_from`)의 원본 쪽 부품. 명세: doc/specs/tools.md

원본 창에서 복사하면 **사용자의 클립보드가 잠깐 우리 복사로 바뀐다.** 그래서 이 모듈은 항상 이 순서를 지킨다.
1. 복사 전에 사용자 클립보드를 떠서(`clipboard_snapshot`) 원본 워커 안(`ClipKeeper`)에만 보관한다. 글·서식 글이 아닌 것이
   들어 있어 뜰 수 없으면(그림·파일 등 사용자 것) 복사하지 않는다.
2. 복사 뒤 클립보드 순번(`GetClipboardSequenceNumber`)이 바뀌고 **클립보드 주인(`GetClipboardOwner`)이 원본 프로그램일 때만** 복사된 것이다.
   순번이 안 바뀌면 복사되지 않은 것(사용자 클립보드는 그대로). 주인이 다르면 다른 프로그램·사용자의 복사이므로 붙이지 않고, 되돌리지도 않는다.
   순번은 사용자 클립보드를 뜨기 **전에** 읽는다(뜨는 사이 바뀐 사용자 복사를 옛것으로 덮지 않게).
3. 붙인 뒤(또는 어디서 실패하든) `restore(seq)`가 **지금 순번이 우리 복사의 순번과 같을 때만** 보관한 것으로 되돌린다.
   그 사이 사용자가 다른 것을 복사했으면(순번이 다름) 그 새 복사를 덮어쓰지 않는다. 클립보드가 열리지 않으면(다른 프로그램이 쓰는 중)
   보관한 것을 버리지 않고 짧게 여러 번, 그래도 안 되면 60초 안에 계속 다시 시도한다.
4. 되돌리지 못한 채 실행층이 죽어도 60초 뒤에는 같은 규칙(순번이 같을 때만)으로 워커가 스스로 되돌리고 버린다.

복사한 **내용은 이 모듈 밖으로 나가지 않는다**(결과에는 형식의 종류 이름만).
"""
from __future__ import annotations

import threading
import time

from . import win32 as w

HOLD_SECONDS = 60.0  # 보관한 사용자 클립보드를 되돌리지 못하고 있을 때 스스로 되돌리고 버리는 시간
SEQ_WAIT = 2.0  # 복사 뒤 클립보드 순번이 바뀌기를 기다리는 시간(초)
SETTLE = 0.25  # 순번이 바뀐 뒤 더 바뀌지 않고 이만큼 조용하면 복사가 끝난 것(엑셀 등은 순번이 여러 번 오른다)
SETTLE_MAX = 1.0
RESTORE_TRIES = 6  # 되돌릴 때 클립보드가 열리지 않으면 이만큼(0.25초 간격) 곧바로 다시 시도한다
RESTORE_PAUSE = 0.25
RETRY_EVERY = 2.0  # 그래도 안 되면 보관한 채 60초 안에서 이 간격으로 다시 시도한다

# Ctrl+A(전체 선택)를 보내도 되는 프로그램: 문서·글 편집 프로그램으로 알아볼 수 있을 때만. 오래된 업무 프로그램은 Ctrl+A를
# '추가' 같은 다른 동작에 쓰기도 하므로(전체를 고르는 줄 알고 보냈다가 뜻밖의 동작이 일어난다) 이 밖에는 보내지 않는다.
CTRL_A_CLASSES = {"Notepad", "Notepad++", "WordPadClass", "OpusApp", "XLMAIN", "PPTFrameClass", "rctrl_renwnd32", "Framework::CFrame",
                  "MozillaWindowClass", "SALFRAME"}  # 메모장·워드패드·워드·엑셀·파워포인트·아웃룩·원노트(데스크톱)·파이어폭스·리브레오피스
CTRL_A_CLASS_PREFIX = ("Chrome_WidgetWin",)  # 크롬 엔진 앱(크롬·엣지·VS Code 같은 일렉트론)
CTRL_A_EXES = {"winword.exe", "excel.exe", "powerpnt.exe", "onenote.exe", "outlook.exe", "notepad.exe", "wordpad.exe", "hwp.exe",
               "chrome.exe", "msedge.exe", "firefox.exe", "code.exe", "soffice.bin"}
CTRL_A_TITLE_WORDS = ("onenote", "원노트")  # 스토어 앱은 창 종류가 ApplicationFrameWindow라 제목으로만 알아본다


def ctrl_a_allowed(root_class: str, exe: str = "", title: str = "") -> bool:
    """이 창에 Ctrl+A를 보내도 되는가(문서·글 편집 프로그램으로 알아볼 수 있을 때만). 표준 입력칸은 EM_SETSEL로 따로 처리하므로 여기 오지 않는다."""
    if root_class in CTRL_A_CLASSES or root_class.startswith(CTRL_A_CLASS_PREFIX):
        return True
    if (exe or "").lower() in CTRL_A_EXES:
        return True
    return root_class == "ApplicationFrameWindow" and any(x in (title or "").lower() for x in CTRL_A_TITLE_WORDS)


# 복사된 형식 이름 → 사람이 읽는 종류(내용은 읽지 않는다). 결과에는 이 종류 이름만 나간다
KIND_TEXT, KIND_HTML, KIND_RTF, KIND_PICTURE, KIND_OFFICE, KIND_FILES = "글", "서식 글(HTML)", "서식 글(RTF)", "그림", "오피스 개체", "파일"
KIND_ORDER = (KIND_TEXT, KIND_HTML, KIND_RTF, KIND_PICTURE, KIND_OFFICE, KIND_FILES)
_CF_TEXT, _CF_BITMAP, _CF_METAFILE, _CF_OEMTEXT, _CF_DIB, _CF_UNICODE, _CF_ENHMETA, _CF_HDROP, _CF_DIBV5 = 1, 2, 3, 7, 8, 13, 14, 15, 17
_PICTURE_IDS = {_CF_BITMAP, _CF_METAFILE, _CF_DIB, _CF_ENHMETA, _CF_DIBV5}
_PICTURE_NAMES = {"png", "jfif", "gif", "image/png", "image/jpeg", "image/gif"}
_VIRTUAL_FILE_NAMES = {"filegroupdescriptor", "filegroupdescriptorw", "filecontents", "shell idlist array"}
_OFFICE_PREFIX = ("biff", "embed", "object descriptor", "link source", "linksource", "ownerlink", "objectlink", "art::", "office",
                  "drawing format", "excel", "microsoft", "native", "gvml")


def format_kinds(entries: list[tuple[int, str]] | None) -> list[str]:
    """클립보드 형식 목록 [(번호, 이름)] → 종류 이름 목록(KIND_ORDER 순서, 중복 없음). 모르는 형식은 건너뛴다."""
    seen: set[str] = set()
    for fmt, name in entries or ():
        n = (name or "").strip().lower()
        if fmt in (_CF_TEXT, _CF_OEMTEXT, _CF_UNICODE):
            seen.add(KIND_TEXT)
        elif fmt in _PICTURE_IDS or n in _PICTURE_NAMES:
            seen.add(KIND_PICTURE)
        elif fmt == _CF_HDROP or n in _VIRTUAL_FILE_NAMES:  # 탐색기 파일, 아웃룩 메일·압축 파일 속 파일 같은 가상 파일
            seen.add(KIND_FILES)
        elif n in ("html format", "text/html"):
            seen.add(KIND_HTML)
        elif n == "rich text format":
            seen.add(KIND_RTF)
        elif n.startswith(_OFFICE_PREFIX):
            seen.add(KIND_OFFICE)
    return [k for k in KIND_ORDER if k in seen]


def _err(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


def wait_seq_change(before: int, timeout: float = SEQ_WAIT, settle: float = SETTLE, sleep=None, clock=None) -> int | None:
    """클립보드 순번이 before에서 바뀔 때까지 최대 timeout초 기다린다. 바뀌었으면 더 바뀌지 않고 settle초 조용해진 뒤의 순번, 안 바뀌면 None."""
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    end = clock() + timeout
    cur = w.GetClipboardSequenceNumber()
    while cur == before:
        if clock() >= end:
            return None
        sleep(0.05)
        cur = w.GetClipboardSequenceNumber()
    last, since, limit = cur, clock(), clock() + SETTLE_MAX
    while clock() - since < settle and clock() < limit:
        sleep(0.05)
        cur = w.GetClipboardSequenceNumber()
        if cur != last:
            last, since = cur, clock()
    return last


class ClipKeeper:
    """원본 워커 안에서 사용자의 클립보드를 맡아 두는 곳. 한 번에 하나만 맡는다."""

    def __init__(self, hold: float = HOLD_SECONDS, sleep=None, clock=None):
        self.hold = hold
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._snap: list | None = None  # 사용자 클립보드(맡은 것이 없으면 None. 비어 있던 클립보드는 [])
        self._seq: int | None = None  # 우리 복사로 클립보드가 바뀐 뒤의 순번(아직 복사 전이면 None)
        self._cleanup = None  # 되돌리기 전에 부를 정리(엑셀의 복사 점선 끄기)
        self._timer: threading.Timer | None = None
        self._deadline = 0.0

    @property
    def holding(self) -> bool:
        return self._snap is not None

    def begin(self, snapshot: list, cleanup=None) -> None:
        """사용자 클립보드를 맡는다. 앞의 것이 아직 남아 있으면(되돌리기를 못 부른 채 끝남) 먼저 같은 규칙으로 정리한다."""
        with self._lock:
            if self._snap is not None:
                self.restore(final=True)
            self._snap, self._seq, self._cleanup = list(snapshot), None, cleanup

    def arm(self, seq: int) -> None:
        """복사가 끝난 뒤의 순번을 적고 60초 시계를 건다."""
        with self._lock:
            if self._snap is None:
                return
            self._seq = int(seq)
            self._deadline = self._clock() + self.hold
            self._schedule(self.hold)

    def drop(self, clean: bool = True) -> None:
        """복사가 되지 않았다(클립보드는 그대로): 맡은 것을 버린다. 복사 점선 같은 정리는 한다(clean=False면 안 함: 클립보드가 남의 것일 때)."""
        with self._lock:
            if clean:
                self._clean()
            self._reset()

    def restore(self, seq: int | None = None, final: bool = False) -> dict:
        """지금 클립보드 순번이 우리 복사의 순번과 같을 때만 맡은 것으로 되돌린다(내용 없이 결과만 돌려준다).
        결과 `restore`: done(되돌림)·skipped(되돌릴 것이 없거나 사용자 복사를 그대로 둠)·pending(클립보드가 열리지 않아 보관한 채 계속 시도 중)·
        failed(끝내 못 하고 버림). pending이 아니면 맡은 것은 버린다. seq를 주면 그것이 우리 복사의 순번과 같은지도 본다(다르면 이 복사가 아니다).
        final=True(60초가 지났거나 새 복사가 시작됨)면 못 되돌려도 더 보관하지 않는다."""
        with self._lock:
            if self._snap is None:
                return {"restored": False, "why": "none", "restore": "skipped"}
            snap, mine = self._snap, self._seq
            if mine is None or (seq is not None and int(seq) != mine):
                self._reset()  # 이 복사의 것이 아니다: 정리(복사 점선 끄기)도 하지 않는다(그 사이 사용자가 엑셀에서 복사했을 수 있다)
                return {"restored": False, "why": "not_copied", "restore": "skipped"}
            if w.GetClipboardSequenceNumber() != mine:
                self._reset()  # 그 사이 사용자가 다른 것을 복사했다: 덮어쓰지 않는다(정리도 하지 않는다)
                return {"restored": False, "why": "user_copied", "restore": "skipped"}
            self._clean()  # 우리 복사가 그대로일 때만 정리. 정리가 클립보드를 건드릴 수 있어 이후 비교는 정리 뒤의 순번으로 한다
            base = w.GetClipboardSequenceNumber()
            for i in range(RESTORE_TRIES):
                if w.GetClipboardSequenceNumber() != base:
                    self._reset()
                    return {"restored": False, "why": "user_copied", "restore": "skipped"}
                if w.clipboard_put(snap):
                    self._reset()
                    return {"restored": True, "why": "", "restore": "done"}
                if i + 1 < RESTORE_TRIES:
                    self._sleep(RESTORE_PAUSE)
            if final or self._clock() >= self._deadline:
                self._reset()
                return {"restored": False, "why": "busy", "restore": "failed"}
            self._seq = base  # 보관한 채 계속 시도한다(클립보드를 연 프로그램이 닫을 때까지)
            self._schedule(min(RETRY_EVERY, max(0.05, self._deadline - self._clock())))
            return {"restored": False, "why": "busy", "restore": "pending"}

    def _schedule(self, delay: float) -> None:
        self._stop_timer()
        t = threading.Timer(delay, self._tick)
        t.daemon = True
        self._timer = t
        t.start()

    def _tick(self) -> None:
        try:
            with self._lock:
                self.restore(final=self._clock() >= self._deadline)
        except Exception:  # noqa: BLE001 - 시계 스레드는 조용히 끝낸다
            pass

    def _clean(self) -> None:
        fn, self._cleanup = self._cleanup, None
        if fn is not None:
            try:
                fn()
            except Exception:  # noqa: BLE001 - 정리가 안 돼도 되돌리기는 한다
                pass

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _reset(self) -> None:
        self._stop_timer()
        self._snap, self._seq, self._cleanup = None, None, None


def _owner_is(owner_pids) -> bool:
    """지금 클립보드 주인이 원본 프로그램인가. 주인 창이 없거나(0) 원본 프로세스가 아니면 False(복사한 것을 확인할 수 없다)."""
    pid = w.clipboard_owner_pid()
    return bool(pid) and pid in set(owner_pids() if callable(owner_pids) else owner_pids)


def run_copy(keeper: ClipKeeper, do_copy, owner_pids, cleanup=None, sleep=None, clock=None) -> dict:
    """사용자 클립보드를 맡아 두고 do_copy()로 원본에서 복사를 시킨 뒤 결과를 돌려준다. owner_pids: 원본 프로그램의 프로세스 번호 모음(또는 그것을
    돌려주는 함수). 복사가 됐다는 것은 순번이 바뀌고 클립보드 주인이 그 프로세스일 때만이다(다른 프로그램의 복사를 우리 복사로 착각하지 않게).
    성공이면 {"ok": True, "seq": 순번, "formats": [종류 이름]}이고 클립보드는 우리 복사로 바뀐 채(맡은 것은 keeper에, 되돌리는 것은 부른 쪽의 일),
    실패면 오류이고 클립보드는 사용자 것으로 돌아가 있다(복사가 안 됐으면 그대로, 됐는데 못 쓰는 것이면 되돌림. 주인이 다르면 남의 복사이므로
    그대로 둠). do_copy가 예외를 내도 같다."""
    before = snap = None
    for _ in range(3):  # 순번을 먼저 읽고 뜬다: 뜨는 사이 사용자가 복사했으면(순번이 달라짐) 그 새 것을 다시 뜬다
        before = w.GetClipboardSequenceNumber()
        snap = w.clipboard_snapshot()
        if snap is None:
            return _err("clipboard_in_use", "클립보드에 그림·파일 등 사용자 것이 있어 쓰지 않았습니다. 사용자에게 알려 주세요.")
        if w.GetClipboardSequenceNumber() == before:
            break
    else:
        return _err("clipboard_busy", "클립보드가 계속 바뀌고 있어 사용자 것을 안전하게 맡아 둘 수 없습니다. 잠시 뒤 다시 하세요.")
    keeper.begin(snap, cleanup)
    try:
        do_copy()
        seq = wait_seq_change(before, sleep=sleep, clock=clock)
    except BaseException:
        now = w.GetClipboardSequenceNumber()
        if now != before and _owner_is(owner_pids):  # 복사가 되다 말았다: 우리 복사로 바뀐 클립보드를 사용자 것으로 되돌린다
            keeper.arm(now)
            keeper.restore()
        elif now != before:
            keeper.drop(clean=False)  # 남의 복사다: 건드리지 않는다
        else:
            keeper.drop()
        raise
    if seq is None:
        keeper.drop()
        return _err("copy_failed", "복사되지 않았습니다(원본에서 고른 것이 없거나 그 프로그램이 복사를 받지 않았습니다). "
                                   "사용자 클립보드는 그대로입니다. 원본에서 범위를 고른 뒤 다시 하세요.")
    if not _owner_is(owner_pids):
        keeper.drop(clean=False)  # 지금 클립보드는 다른 프로그램이나 사용자가 복사한 것이다: 붙이지도 되돌리지도 않는다
        return _err("copy_failed", "원본에서 복사된 것이 아닙니다(복사하는 사이 다른 프로그램이나 사용자가 클립보드를 바꿨거나, 원본이 복사하지 못했습니다). "
                                   "아무것도 붙이지 않았고 지금 클립보드는 그 새 내용 그대로 둡니다. 원본에서 범위를 고른 뒤 다시 하세요.")
    keeper.arm(seq)
    kinds = None
    for _ in range(4):  # 형식 목록은 클립보드를 열어야 읽는다: 다른 프로그램이 쓰는 중이면 잠깐 기다려 다시
        kinds = w.clipboard_format_list()
        if kinds is not None:
            break
        (sleep or time.sleep)(0.25)
    if kinds is None:
        res = keeper.restore(seq)
        return _err("clipboard_busy", "복사한 뒤 클립보드를 열 수 없어 무엇이 복사됐는지 확인하지 못했습니다(다른 프로그램이 쓰는 중). 붙이지 않았습니다.",
                    restore=res.get("restore"))
    kinds = format_kinds(kinds)
    if not kinds:
        keeper.restore(seq)
        return _err("copy_failed", "복사했지만 클립보드에 붙일 수 있는 것이 없습니다(비어 있거나 알 수 없는 형식). 사용자 클립보드는 되돌렸습니다.")
    if KIND_FILES in kinds:
        keeper.restore(seq)
        return _err("copy_files", "파일을 복사했습니다. 파일은 이 도구로 붙이지 않습니다(파일 올리기는 사용자 확인이 필요한 동작). 사용자 클립보드는 되돌렸습니다.")
    return {"ok": True, "seq": seq, "formats": kinds}
