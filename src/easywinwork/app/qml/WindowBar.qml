import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 입력창 위의 "사용 중인 창" 줄: AI가 지금 쓸 수 있는 창만 칩으로 보인다. 칩을 누르면 조작/참조 전환·사용 끝.
Rectangle {
    id: root
    color: Theme.side
    implicitHeight: flow.implicitHeight + 14
    signal addRequested()

    Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: Theme.border }

    Menu {
        id: menu
        property string who: ""
        property string access: "write"
        MenuItem { text: (menu.access === "write" ? "✔ " : "    ") + "✋ 조작 (입력·클릭 가능, 위험 동작은 승인)"; onTriggered: controller.setAccess(menu.who, "write") }
        MenuItem { text: (menu.access === "read" ? "✔ " : "    ") + "📖 참조만 (읽기만, 바꾸지 못함)"; onTriggered: controller.setAccess(menu.who, "read") }
        MenuSeparator {}
        MenuItem { text: "✕ 이 창 사용 끝"; onTriggered: controller.releaseWindow(menu.who) }
    }

    Flow {
        id: flow
        x: 20; y: 7; width: root.width - 40; spacing: 6

        Text {
            height: 30; verticalAlignment: Text.AlignVCenter
            visible: useModel.rowCount() > 0
            text: "사용 중인 창"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
        }
        Repeater {
            model: useModel
            Rectangle {
                objectName: "winChip"
                height: 30; width: chipRow.implicitWidth + 20; radius: 15
                color: access === "read" ? Theme.toolBg : Qt.rgba(0.18, 0.44, 0.93, 0.14)
                border.color: access === "read" ? Theme.border : Theme.accent
                RowLayout {
                    id: chipRow; anchors.centerIn: parent; spacing: 5
                    Rectangle { width: 8; height: 8; radius: 4; color: alive ? Theme.ok : Theme.sub }
                    Text { text: name; color: Theme.text; font.bold: true; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily
                           elide: Text.ElideRight; Layout.maximumWidth: 180 }
                    Text { text: access === "read" ? "📖 참조" : "✋ 조작"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                    Text { text: "▾"; color: Theme.sub; font.pixelSize: Theme.fsSmall }
                }
                MouseArea {
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor; hoverEnabled: true
                    onClicked: { menu.who = name; menu.access = access; menu.popup() }
                    ToolTip.visible: containsMouse; ToolTip.delay: 500
                    ToolTip.text: title + "\n" + (access === "read" ? "참조 전용: AI가 읽기만 합니다" : "조작 가능: 입력·클릭은 하되 위험 동작은 승인을 받습니다")
                }
            }
        }
        Rectangle {
            objectName: "winAdd"
            height: 30; width: addRow.implicitWidth + 20; radius: 15
            color: addMouse.containsMouse ? Theme.hover : "transparent"
            border.color: Theme.accent
            RowLayout {
                id: addRow; anchors.centerIn: parent; spacing: 5
                Text { text: "＋ 창 추가"; color: Theme.accent; font.bold: true; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                Text { visible: useModel.rowCount() === 0; text: "AI가 쓸 창을 고르세요 (입력창에서 @ 로도 가능)"
                       color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            }
            MouseArea { id: addMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.addRequested() }
        }
    }
}
