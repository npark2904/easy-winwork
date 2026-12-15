import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Button {
    id: b
    property bool primary: false
    property bool danger: false
    property bool plain: false
    property bool alignLeft: false
    property bool active: false           // 켜져 있는 토글(항상 위 등)을 옅은 포인트색 바탕으로 표시
    property string iconName: ""          // Icon.qml의 이름(글자 앞에 붙는 선 아이콘)
    property int iconSize: 16
    readonly property color fg: !b.enabled ? Theme.sub
        : b.primary ? Theme.accentInk : b.danger ? Theme.dangerInk : (b.active ? Theme.accent : Theme.text)
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    padding: 8
    topPadding: 7
    bottomPadding: 7
    leftPadding: 14
    rightPadding: 14
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: b.text.length > 0 ? b.text : (b.ToolTip.text.length > 0 ? b.ToolTip.text : b.iconName)
    contentItem: RowLayout {
        spacing: 6
        Icon { visible: b.iconName.length > 0; name: b.iconName; size: b.iconSize; color: b.fg; weight: 2
               Layout.alignment: Qt.AlignVCenter }
        Text {
            textFormat: Text.PlainText
            visible: b.text.length > 0
            Layout.fillWidth: true
            text: b.text
            font: b.font
            color: b.fg
            horizontalAlignment: b.alignLeft ? Text.AlignLeft : Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }
    background: Rectangle {
        implicitHeight: 34
        radius: Theme.radius
        color: !b.enabled ? Theme.toolBg
             : b.primary ? (b.down ? Theme.accentDown : b.hovered ? Theme.accentHover : Theme.accent)
             : b.danger ? (b.down ? Theme.dangerDown : b.hovered ? Theme.dangerHover : Theme.danger)
             : b.plain ? (b.down || b.hovered ? Theme.hover : (b.active ? Theme.accentWeak : Qt.alpha(Theme.hover, 0)))
             : (b.down || b.hovered ? Theme.hover : Theme.panel)
        border.width: (b.plain || b.primary || b.danger) ? 0 : 1
        border.color: b.hovered ? Theme.line2 : Theme.border
        Behavior on color { ColorAnimation { duration: 120 } }
        Rectangle {  // 키보드 초점 표시
            anchors.fill: parent; anchors.margins: -3; radius: Theme.radius + 2
            color: "transparent"; border.width: b.visualFocus ? 2 : 0; border.color: Theme.accent
        }
    }
}
