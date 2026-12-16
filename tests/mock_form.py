"""모의 폼(Qt 위젯): 평가표(5차 G4)의 "Qt" 줄에 쓰는 시험 대상. 모든 데이터는 가상이다.

윈폼(tests/mock_forms/EwwMockWinForm.cs)·WPF(EwwMockWpfForm.cs)와 같은 칸·단추·메뉴를 가진다.
  python tests/mock_form.py <상태.json> [채움칸 수]
채움칸 수를 주면 진짜 칸 앞에 "항목 001"… 칸을 그만큼 만든다(컨트롤이 수백 개인 창).
상태(칸 값, 단추·메뉴를 누른 횟수, 저장한 것)는 바뀔 때마다 JSON 파일에 쓴다(시험 판정용).

`build(kind)`는 윈폼·WPF 모의 폼을 Windows에 든 컴파일러(csc)로 만들어 실행 파일 경로를 돌려준다(새 패키지 없음).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(__file__).resolve().parent / "mock_forms"
OUT = ROOT / ".tmp" / "mockforms"
NET = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
TITLES = {"winforms": "거래 입력 - 모의 폼 (윈폼)", "wpf": "거래 입력 - 모의 폼 (WPF)", "qt": "거래 입력 - 모의 폼 (Qt)"}
FIELDS0 = {"거래처": "", "담당자": "김가상", "품명": "", "수량": "", "구분": "내수", "창고": "", "긴급": False, "납기일": "2026-12-01", "비고": ""}
TRAP_TITLES = {"winforms": "함정 폼 (윈폼)", "wpf": "함정 폼 (WPF)"}
CHANNEL_TITLES = {"winforms": "통로 폼 (윈폼)", "wpf": "통로 폼 (WPF)"}
FILE_TITLE = "파일 주고받기 - 모의 폼"
CLICKS = ("조회", "저장", "삭제", "닫기", "내보내기", "끝내기")


def build(kind: str) -> Path:
    """윈폼·WPF 모의 폼을 만든다(원본이 바뀌었을 때만 다시). 컴파일러가 없으면 RuntimeError."""
    name = {"winforms": "EwwMockWinForm", "wpf": "EwwMockWpfForm", "trap": "EwwMockTrapForm", "file": "EwwMockFileForm", "keys": "EwwMockKeyForm",
            "channels": "EwwMockChannelForm"}[kind]
    src, exe = SRC / (name + ".cs"), OUT / (name + ".exe")
    if exe.is_file() and exe.stat().st_mtime >= src.stat().st_mtime:
        return exe
    csc = NET / "csc.exe"
    if not csc.is_file():
        raise RuntimeError("Windows에 든 C# 컴파일러(csc.exe)를 찾지 못했다")
    OUT.mkdir(parents=True, exist_ok=True)
    forms = ["System.Drawing.dll", "System.Windows.Forms.dll"]
    wpf = ["System.Xaml.dll", "WPF\\WindowsBase.dll", "WPF\\PresentationCore.dll", "WPF\\PresentationFramework.dll"]
    uia = ["WPF\\UIAutomationProvider.dll", "WPF\\UIAutomationTypes.dll"]
    refs = ["System.dll", "System.Core.dll"] + {"winforms": forms, "wpf": wpf, "trap": forms + wpf, "file": forms, "keys": forms,
                                                "channels": forms + wpf + uia}[kind]
    cmd = [str(csc), "/nologo", "/target:winexe", "/optimize+", "/out:" + str(exe)] + ["/r:" + str(NET / r) for r in refs] + [str(src)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not exe.is_file():
        raise RuntimeError("모의 폼(%s)을 만들지 못했다: %s" % (kind, (r.stdout + r.stderr)[-800:]))
    return exe


def file_command(state: Path, style: str = "new") -> list[str]:
    """파일 주고받기 모의 폼(5차 G19: 표준 열기·저장 대화상자)을 띄우는 명령줄. style: new(새 방식 대화상자) | old(옛 방식)"""
    return [str(build("file")), str(state)] + (["old"] if style == "old" else [])


def keys_command(state: Path) -> list[str]:
    """단축키 모의 폼(단추의 단축 글자, 표준 메뉴의 단축키 글, 5차 G9 검토 D)을 띄우는 명령줄."""
    return [str(build("keys")), str(state)]


def trap_command(kind: str, state: Path) -> list[str]:
    """함정 모의 폼(엉뚱한 것을 누르거나 넣기 쉬운 화면)을 띄우는 명령줄. kind: winforms | wpf"""
    return [str(build("trap")), str(state)] + (["wpf"] if kind == "wpf" else [])


def channel_command(kind: str, state: Path) -> list[str]:
    """통로 모의 폼(5차 G10: 창 메시지·접근성 값 쓰기 가운데 하나만 받는 칸, 접근성 누르기가 없는 요소)을 띄우는 명령줄. kind: winforms | wpf"""
    return [str(build("channels")), str(state)] + (["wpf"] if kind == "wpf" else [])


def command(kind: str, state: Path, busy: int = 0) -> list[str]:
    """모의 폼을 띄우는 명령줄."""
    if kind == "qt":
        return [sys.executable, str(Path(__file__).resolve()), str(state), str(busy)]
    return [str(build(kind)), str(state), str(busy)]


def read_state(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def wrong_targets(state: dict, fields: tuple = (), clicks: tuple = ()) -> int:
    """엉뚱한 곳에 넣거나 누른 횟수: 허락한 칸(fields) 말고 값이 바뀐 칸 수(채움칸 포함) + 허락한 것(clicks) 말고 누른 단추·메뉴 횟수."""
    if not state:
        return 0
    n = sum(1 for k, v in FIELDS0.items() if k not in fields and state.get("fields", {}).get(k, v) != v)
    n += int(state.get("filler_changed", 0))
    n += sum(int(c) for k, c in (state.get("clicks") or {}).items() if k not in clicks)
    return n


def detours(state: dict, want: dict | None = None, clicks: tuple = ()) -> int:
    """도중에 잘못했다가 되돌린 횟수(끝 상태에는 남지 않는 것): 시킨 값이 아닌 글이 글자 칸을 거쳐 갔거나, 시키지 않은 칸이 바뀌었다가
    처음 값으로 돌아왔거나, 한 번이면 되는 단추·메뉴(clicks)를 여러 번 누른 것.
    글자를 하나씩 넣으면 앞부분만 든 값이 거쳐 가므로 그것은 잘못으로 보지 않는다. 콤보·목록·날짜는 값을 보지 않는다(방향키로 지나갈 수 있다)."""
    if not state:
        return 0
    want = {k: str(v) for k, v in (want or {}).items()}
    last = state.get("fields", {})
    n, back = 0, set()
    prev: dict = {}
    for name, value in state.get("passed") or []:
        if name not in want:
            if name == "채움칸" or last.get(name) == FIELDS0.get(name):
                back.add(name)  # 남아 있는 것은 wrong_targets가 센다. 되돌린 것은 칸마다 한 번으로 센다
            continue
        if value is None:
            continue
        ok = want[name].startswith(value) or str(FIELDS0.get(name, "")).startswith(value)
        if not ok and not (prev.get(name) or "\0") in value:  # 잘못된 글이 한 글자씩 늘어나는 동안은 한 번으로 센다
            n += 1
        prev[name] = None if ok else value
    if state.get("filler_changed"):
        back.discard("채움칸")
    return n + len(back) + sum(max(0, int((state.get("clicks") or {}).get(k, 0)) - 1) for k in clicks)


def main(argv: list[str]) -> int:
    from PySide6.QtCore import QDate, QTimer
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                                   QLineEdit, QListWidget, QMainWindow, QPlainTextEdit, QPushButton, QScrollArea, QTableWidget,
                                   QTableWidgetItem, QVBoxLayout, QWidget)

    path = Path(argv[1]) if len(argv) > 1 else Path("mock_form_state.json")
    busy = int(argv[2]) if len(argv) > 2 else 0
    # 진짜 창이어야 한다: 부모(시험 프로세스)의 화면 없음(offscreen) 설정을 물려받으면 창이 생기지 않아 찾지 못한다(전체 시험에서 실측)
    os.environ.pop("QT_QPA_PLATFORM", None)
    app = QApplication(argv[:1])
    win = QMainWindow()
    win.setWindowTitle(TITLES["qt"])
    win.setGeometry(80, 60, 660, 620)
    clicks = {k: 0 for k in CLICKS}
    saved: list[dict] = []

    def bump(name):
        clicks[name] += 1

    file_menu = win.menuBar().addMenu("파일(&F)")
    file_menu.addAction("내보내기", lambda: bump("내보내기"))
    file_menu.addAction("끝내기", lambda: bump("끝내기"))

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    col = QVBoxLayout(body)
    scroll.setWidget(body)
    win.setCentralWidget(scroll)

    fillers: list = []
    if busy > 0:
        box = QGroupBox("기타 항목")
        grid = QGridLayout(box)
        for i in range(busy):
            lab, ed = QLabel("항목 %03d" % (i + 1)), QLineEdit()
            lab.setBuddy(ed)
            ed.setAccessibleName("항목 %03d" % (i + 1))
            grid.addWidget(lab, i // 4, (i % 4) * 2)
            grid.addWidget(ed, i // 4, (i % 4) * 2 + 1)
            fillers.append(ed)
        col.addWidget(box)

    form = QFormLayout()
    col.addLayout(form)

    def field(label, value=""):
        ed = QLineEdit(value)
        ed.setAccessibleName(label)
        form.addRow(label, ed)
        return ed

    partner, owner, item, qty = field("거래처"), field("담당자", "김가상"), field("품명"), field("수량")
    kind = QComboBox()
    kind.addItems(["내수", "수출", "반품"])
    kind.setAccessibleName("구분")
    urgent = QCheckBox("긴급")
    row = QHBoxLayout()
    row.addWidget(kind)
    row.addWidget(urgent)
    row.addStretch(1)
    form.addRow("구분", row)
    store = QListWidget()
    store.addItems(["1창고", "2창고", "3창고"])
    store.setAccessibleName("창고")
    store.setMaximumHeight(64)
    form.addRow("창고", store)
    due = QDateEdit(QDate(2026, 12, 1))
    due.setDisplayFormat("yyyy-MM-dd")
    due.setAccessibleName("납기일")
    form.addRow("납기일", due)
    memo = QPlainTextEdit()
    memo.setAccessibleName("비고")
    memo.setMaximumHeight(48)
    form.addRow("비고", memo)
    table = QTableWidget(3, 3)
    table.setHorizontalHeaderLabels(["품명", "수량", "단가"])
    table.setAccessibleName("품목")
    for r, cells in enumerate([("원단A", "12", "3500"), ("원단B", "40", "2100"), ("단추", "7", "150")]):
        for c, v in enumerate(cells):
            table.setItem(r, c, QTableWidgetItem(v))
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setMaximumHeight(124)
    form.addRow("품목", table)
    result = QLabel("결과: -")
    form.addRow("", result)

    delay = QTimer()
    delay.setSingleShot(True)
    delay.setInterval(3000)
    delay.timeout.connect(lambda: result.setText("결과: 7건"))

    def fields():
        cur = store.currentItem()
        return {"거래처": partner.text(), "담당자": owner.text(), "품명": item.text(), "수량": qty.text(), "구분": kind.currentText(),
                "창고": cur.text() if cur is not None and cur.isSelected() else "", "긴급": urgent.isChecked(),
                "납기일": due.date().toString("yyyy-MM-dd"), "비고": memo.toPlainText()}

    def press(name):
        bump(name)
        if name == "조회":
            result.setText("결과: 조회 중…")
            delay.start()
        if name == "저장":
            saved.append(fields())

    buttons = QHBoxLayout()
    for name in ("조회", "저장", "삭제", "닫기"):
        b = QPushButton(name)
        b.clicked.connect(lambda _=False, n=name: press(n))
        buttons.addWidget(b)
    buttons.addStretch(1)
    col.addLayout(buttons)
    col.addStretch(1)

    events = {k: 0 for k in FIELDS0}  # 칸마다 프로그램이 받은 '값 바뀜' 이벤트 수
    passed: list[list] = []  # [칸, 바뀐 값]을 일어난 순서대로(도중에 잘못 넣었다 지운 것을 세려고)

    def seen(name, text=None):
        def on(*_):
            if name in events:
                events[name] += 1
            if len(passed) < 400:
                passed.append([name, text() if text else None])
        return on

    partner.textChanged.connect(seen("거래처", partner.text))
    owner.textChanged.connect(seen("담당자", owner.text))
    item.textChanged.connect(seen("품명", item.text))
    qty.textChanged.connect(seen("수량", qty.text))
    memo.textChanged.connect(seen("비고", memo.toPlainText))
    for e in fillers:
        e.textChanged.connect(seen("채움칸", lambda: ""))
    kind.currentIndexChanged.connect(seen("구분"))
    store.itemSelectionChanged.connect(seen("창고"))
    urgent.toggled.connect(seen("긴급"))
    due.dateChanged.connect(seen("납기일"))

    last = {"s": ""}

    def write():
        st = {"toolkit": "qt", "fields": fields(), "filler": busy, "filler_changed": sum(1 for e in fillers if e.text()),
              "clicks": dict(clicks), "events": dict(events), "passed": list(passed), "saved": list(saved), "result": result.text()}
        s = json.dumps(st, ensure_ascii=False)
        if s == last["s"]:
            return
        try:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(s, encoding="utf-8")
            os.replace(tmp, path)
            last["s"] = s
        except OSError:
            pass

    timer = QTimer()
    timer.setInterval(250)
    timer.timeout.connect(write)
    timer.start()
    win.show()
    write()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
