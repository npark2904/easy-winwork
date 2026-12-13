"""창 추가 대화상자(P2.5의 winpick 부품을 감쌈): 열린 창 목록 + 실시간 미리보기 + 화면에서 직접 찍기.
고른 창을 '참조'(읽기만) 또는 '조작'으로 더한다. 웹 브라우저 열기도 여기서 고른다."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..winpick.picker import WindowPicker
from ..winpick.wininfo import WinInfo


class TargetDialog(QDialog):
    def __init__(self, parent=None, exclude_hwnds=()):
        super().__init__(parent)
        self.setWindowTitle("사용할 창 추가")
        self.resize(900, 580)
        self.access: str | None = None  # "read" | "write" | "web"
        self.picker = WindowPicker(self, exclude_pids={os.getpid()}, exclude_hwnds=set(exclude_hwnds))
        hint = QLabel("AI는 여기서 고른 창만 볼 수 있습니다. '참조'는 읽기만, '조작'은 입력·클릭까지 허용합니다(위험한 동작은 항상 승인을 받습니다).\n"
                      "목록에 없거나 찾기 어려우면 아래 '화면에서 클릭해서 고르기'를 누르고 그 창을 직접 클릭하세요.")
        hint.setWordWrap(True)
        self.btn_web = QPushButton("웹 브라우저 열기…")
        self.btn_cancel = QPushButton("취소")
        self.btn_read = QPushButton("참조로 추가 (읽기만)")
        self.btn_write = QPushButton("조작으로 추가")
        self.btn_write.setDefault(True)
        self.btn_web.clicked.connect(lambda: self._done("web"))
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_read.clicked.connect(lambda: self._done("read"))
        self.btn_write.clicked.connect(lambda: self._done("write"))
        self.picker.activated.connect(lambda _w: self._done("write"))  # 더블클릭 = 조작으로 추가
        self.picker.selectionChanged.connect(self._sync)
        row = QHBoxLayout()
        row.addWidget(self.btn_web)
        row.addStretch(1)
        for b in (self.btn_cancel, self.btn_read, self.btn_write):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addWidget(self.picker, 1)
        lay.addLayout(row)
        self._sync(self.picker.current())

    def _sync(self, info) -> None:
        ok = info is not None
        self.btn_read.setEnabled(ok)
        self.btn_write.setEnabled(ok)

    def _done(self, access: str) -> None:
        if access != "web" and self.picker.current() is None:
            return
        self.access = access
        self.accept()

    @staticmethod
    def choose(parent=None, exclude_hwnds=()) -> tuple[WinInfo | None, str] | None:
        """대화상자를 띄운다. 돌려주는 값: (창, "read"|"write") · (None, "web") · 취소면 None."""
        d = TargetDialog(parent, exclude_hwnds)
        ok = d.exec() == QDialog.DialogCode.Accepted
        win = d.picker.current() if ok else None
        d.picker.set_auto_refresh(False)
        if not ok or d.access is None:
            return None
        return (win, d.access)
