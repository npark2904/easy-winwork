import QtQuick
import QtQuick.Controls.Basic

Button {
    id: b
    property bool primary: false
    property bool danger: false
    property bool plain: false
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    padding: 8
    leftPadding: 14
    rightPadding: 14
    activeFocusOnTab: true
    contentItem: Text {
        text: b.text
        font: b.font
        color: !b.enabled ? Theme.sub : (b.primary || b.danger) ? "white" : Theme.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        radius: 8
        color: !b.enabled ? Theme.toolBg
             : b.primary ? (b.down ? "#2458c4" : b.hovered ? "#3b7bff" : Theme.accent)
             : b.danger ? (b.down ? "#b02318" : b.hovered ? "#e5493d" : Theme.danger)
             : b.plain ? (b.hovered ? Theme.hover : "transparent")
             : (b.down ? Theme.hover : b.hovered ? Theme.hover : Theme.panel)
        border.width: (b.plain || b.primary || b.danger) ? 0 : 1
        border.color: Theme.border
        Rectangle {  // 키보드 초점 표시
            anchors.fill: parent; anchors.margins: -2; radius: 10
            color: "transparent"; border.width: b.visualFocus ? 2 : 0; border.color: Theme.accent
        }
    }
}
