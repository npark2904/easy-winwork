"""QML에 보여 줄 목록 모델(PySide6). 항목은 dict이고, 항목마다 `blocks`(마크다운 블록 모델)를 가질 수 있다."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

from ..agent.markdown_blocks import Block, split_blocks


class DictModel(QAbstractListModel):
    """dict 목록을 QML에 보여 준다. roles의 각 이름이 QML의 role 이름이 된다.
    QML에서 개수로 보이기·숨기기를 할 때는 rowCount()가 아니라 count를 쓴다(함수 호출은 바뀌어도 다시 계산되지 않는다)."""

    countChanged = Signal()
    count = Property(int, lambda self: self.rowCount(), notify=countChanged)

    def __init__(self, roles: list[str], parent: QObject | None = None):
        super().__init__(parent)
        for changed in (self.rowsInserted, self.rowsRemoved, self.modelReset):
            changed.connect(lambda *_: self.countChanged.emit())
        self._roles = list(roles)
        self._role_ids = {Qt.ItemDataRole.UserRole + 1 + i: r for i, r in enumerate(self._roles)}
        self.items: list[dict[str, Any]] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {i: QByteArray(r.encode()) for i, r in self._role_ids.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.items):
            return None
        name = self._role_ids.get(role)
        return self.items[index.row()].get(name) if name else None

    # --- 조작
    def append(self, item: dict[str, Any]) -> int:
        row = len(self.items)
        self.beginInsertRows(QModelIndex(), row, row)
        self.items.append({r: item.get(r) for r in self._roles} | {k: v for k, v in item.items() if k in self._roles})
        self.endInsertRows()
        return row

    def update(self, row: int, **kv: Any) -> None:
        if not (0 <= row < len(self.items)):
            return
        self.items[row].update({k: v for k, v in kv.items() if k in self._roles})
        ix = self.index(row)
        ids = [i for i, r in self._role_ids.items() if r in kv]
        self.dataChanged.emit(ix, ix, ids)

    def clear(self) -> None:
        self.beginResetModel()
        self.items = []
        self.endResetModel()

    def remove(self, row: int) -> None:
        if 0 <= row < len(self.items):
            self.beginRemoveRows(QModelIndex(), row, row)
            del self.items[row]
            self.endRemoveRows()

    def find(self, role: str, value: Any) -> int:
        for i, it in enumerate(self.items):
            if it.get(role) == value:
                return i
        return -1


class BlockModel(QAbstractListModel):
    """AI 글 하나의 마크다운 블록 목록. 글자가 늘어날 때 바뀐 블록만 갱신해 깜빡이지 않게 한다."""

    ROLES = ["btype", "btext", "complete", "lang", "rows"]

    countChanged = Signal()
    count = Property(int, lambda self: self.rowCount(), notify=countChanged)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        for changed in (self.rowsInserted, self.rowsRemoved, self.modelReset):
            changed.connect(lambda *_: self.countChanged.emit())
        self._ids = {Qt.ItemDataRole.UserRole + 1 + i: r for i, r in enumerate(self.ROLES)}
        self._blocks: list[Block] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {i: QByteArray(r.encode()) for i, r in self._ids.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._blocks)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        b = self._blocks[index.row()]
        name = self._ids.get(role)
        return {"btype": b.type, "btext": b.text, "complete": b.complete, "lang": b.lang, "rows": b.rows}.get(name)

    def set_text(self, text: str, final: bool) -> None:
        self.set_blocks(split_blocks(text, final))

    def set_blocks(self, new: list[Block]) -> None:
        old = self._blocks
        common = min(len(old), len(new))
        self._blocks = new
        for i in range(common):
            if old[i].key() != new[i].key():
                ix = self.index(i)
                self.dataChanged.emit(ix, ix)
        if len(new) > len(old):
            self.beginInsertRows(QModelIndex(), len(old), len(new) - 1)
            self.endInsertRows()
        elif len(new) < len(old):
            self.beginRemoveRows(QModelIndex(), len(new), len(old) - 1)
            self.endRemoveRows()


CHAT_ROLES = ["kind", "text", "blocks", "cardId", "state", "summary", "payload", "steps", "attachments",
              "streaming", "level", "expanded", "msgId", "imageId", "action", "backups"]


class ImageStore(QQuickImageProvider):
    """QML의 `image://eww/<id>`로 보여 줄 이미지를 메모리에 보관한다(디스크에 쓰지 않음)."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._imgs: dict[str, QImage] = {}
        self._n = 0

    def put(self, image: QImage) -> str:
        self._n += 1
        key = "i%d" % self._n
        self._imgs[key] = image
        return key

    def put_png(self, data: bytes) -> str | None:
        img = QImage.fromData(data)
        return None if img.isNull() else self.put(img)

    def clear(self) -> None:
        self._imgs.clear()

    def requestImage(self, id: str, size, requestedSize):  # noqa: A002 - Qt 시그니처
        img = self._imgs.get(id.split("?")[0])
        if img is None:
            img = QImage(1, 1, QImage.Format.Format_ARGB32)
            img.fill(0)
        return img
