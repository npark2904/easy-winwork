"""대상 창 고르기 대화상자(P2.5의 winpick 부품을 감쌈): 목록·실시간 미리보기·화면에서 클릭."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout

from ..winpick.picker import WindowPicker
from ..winpick.wininfo import WinInfo


class TargetDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("조작할 프로그램 창 고르기")
        self.resize(900, 560)
        self.picker = WindowPicker(self, exclude_pids={os.getpid()})
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("이 창으로 선택")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.picker.activated.connect(lambda _w: self.accept())
        lay = QVBoxLayout(self)
        lay.addWidget(self.picker, 1)
        lay.addWidget(self.buttons)

    @staticmethod
    def choose(parent=None) -> WinInfo | None:
        d = TargetDialog(parent)
        ok = d.exec() == QDialog.DialogCode.Accepted
        win = d.picker.current() if ok else None
        d.picker.set_auto_refresh(False)
        return win
