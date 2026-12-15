import QtQuick
import QtQuick.Controls.Basic

// 탭: 선택된 탭은 글자가 진해지고 아래에 포인트 색 밑줄
TabButton {
    id: t
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    padding: 8
    contentItem: Text {
        textFormat: Text.PlainText
        text: t.text; font: t.font; elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        color: t.checked ? Theme.text : Theme.sub
    }
    background: Item {
        Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                    height: t.checked ? 2 : 1; color: t.checked ? Theme.accent : Theme.border }
    }
}
