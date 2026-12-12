import QtQuick
import QtQuick.Controls.Basic

// 한 줄 글상자: 둥근 모서리, 초점이 오면 포인트 색 테두리
TextField {
    id: f
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    color: Theme.text
    placeholderTextColor: Theme.sub
    selectionColor: Theme.accent
    selectedTextColor: Theme.accentInk
    leftPadding: 10; rightPadding: 10; topPadding: 8; bottomPadding: 8
    background: Rectangle {
        implicitHeight: 36; implicitWidth: 120
        radius: Theme.radius
        color: f.enabled ? Theme.panel : Theme.toolBg
        border.width: f.activeFocus ? 2 : 1
        border.color: f.activeFocus ? Theme.accent : Theme.line2
    }
}
