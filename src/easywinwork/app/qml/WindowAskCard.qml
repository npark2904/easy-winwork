import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 창 고르기 카드(AI의 request_window). 문구는 실행층이 정해진 틀로 만들고(agent/toolexec._ask_window_card),
// 보기는 한 줄에 한 창씩 세로로: 쉬운 프로그램 이름 + 창 제목. 명세: doc/specs/chat-ui.md, doc/specs/multi-window.md
Item {
    id: root
    property string cardId: ""
    property string state: "active"
    property string summary: ""
    property var payload: ({})
    readonly property bool active: state === "active"
    readonly property var rows: payload.rows || []
    property bool showAll: false
    readonly property int shown: showAll ? rows.length : Math.min(rows.length, 5)
    implicitHeight: card.height

    function pick(r) { controller.answerWindow(root.cardId, String(r.id), r.program + " — " + r.title) }

    Card {
        id: card
        width: root.width
        height: col.implicitHeight + 28
        edge: root.active ? Theme.accent : Theme.border
        edgeWidth: root.active ? 2 : 1
        ColumnLayout {
            id: col
            x: 16; y: 14; width: card.width - 32; spacing: 8
            RowLayout { spacing: 6
                Icon { name: "window"; size: 16; color: Theme.accent }
                Text { textFormat: Text.PlainText; text: "창 고르기"; color: Theme.accent; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fs } }
            Text { textFormat: Text.PlainText; objectName: "winAskQuestion"; Layout.fillWidth: true; text: root.payload.question || ""; wrapMode: Text.Wrap
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs; font.bold: true }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; visible: (root.payload.reason || "") !== "" && root.active; wrapMode: Text.Wrap
                   text: "할 일: " + (root.payload.reason || ""); color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; visible: (root.payload.access || "") !== "" && root.active; wrapMode: Text.Wrap
                   text: root.payload.access || ""; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }

            Column {
                Layout.fillWidth: true; spacing: 4; visible: root.active
                Repeater {
                    model: root.shown
                    delegate: Rectangle {
                        id: row
                        readonly property var r: root.rows[index]
                        objectName: "winAskRow_" + index
                        width: col.width; height: 46; radius: Theme.radius - 2
                        color: rowMouse.containsMouse ? Theme.hover : "transparent"
                        border.color: r.hit ? Theme.accent : Theme.border
                        MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    onClicked: root.pick(row.r) }
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 10
                            Icon { name: "window"; size: 16; color: row.r.hit ? Theme.accent : Theme.sub }
                            Column {
                                Layout.fillWidth: true
                                Row {
                                    spacing: 8
                                    Text { textFormat: Text.PlainText; text: row.r.program; color: Theme.text; font.bold: true
                                           font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
                                    Rectangle { visible: !!row.r.hit; radius: 8; color: Theme.accentWeak
                                                width: tag.implicitWidth + 12; height: tag.implicitHeight + 2; anchors.verticalCenter: parent.verticalCenter
                                                Text { textFormat: Text.PlainText; id: tag; anchors.centerIn: parent; text: "추천"; color: Theme.accent
                                                       font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall - 1 } }
                                }
                                Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideMiddle; color: Theme.sub
                                       font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                                       text: row.r.title + (row.r.badges ? "   ·  " + row.r.badges : "") }
                            }
                        }
                    }
                }
                AppButton { visible: !root.showAll && root.rows.length > 5; plain: true
                            text: "더 보기 (" + (root.rows.length - 5) + "개)"; onClicked: root.showAll = true }
            }
            Flow {
                Layout.fillWidth: true; spacing: 8; visible: root.active
                AppButton { objectName: "winAskPreview"; iconName: "eye"; text: "미리 보며 고르기…"; onClicked: controller.pickWindowForCard() }
                AppButton { objectName: "winAskRefresh"; iconName: "refresh"; text: "목록 새로 고침"
                            onClicked: controller.answerWindow(root.cardId, "__refresh__", "") }
                AppButton { objectName: "winAskNone"; text: "목록에 없음 (작업 멈춤)"; onClicked: controller.answerWindow(root.cardId, "__none__", "") }
            }
            Text {
                textFormat: Text.PlainText
                visible: !root.active
                text: (root.state === "answered" ? "✓ " : "– ") + (root.summary || (root.state === "cancelled" ? "취소됨" : "만료됨"))
                color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
            }
        }
    }
}
