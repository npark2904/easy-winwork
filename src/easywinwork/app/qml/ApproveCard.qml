import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root
    property string cardId: ""
    property string state: "active"
    property string summary: ""
    property var payload: ({})
    readonly property bool active: state === "active"
    property int remain: 0
    implicitHeight: card.height
    onActiveChanged: if (active) { reject.forceActiveFocus() }
    Component.onCompleted: if (active) reject.forceActiveFocus()
    Timer {
        interval: 1000; repeat: true; running: root.active && !!root.payload.expires_at; triggeredOnStart: true
        onTriggered: root.remain = Math.max(0, Math.floor(root.payload.expires_at - Date.now() / 1000))
    }
    Card {
        id: card
        width: root.width
        height: col.implicitHeight + 28
        tint: Theme.warnBg
        edge: root.active ? Theme.warn : Theme.border
        ColumnLayout {
            id: col
            x: 16; y: 14; width: card.width - 32; spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Text { text: "🛡 승인 요청"; color: Theme.warn; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                Item { Layout.fillWidth: true }
                Text { visible: root.active && root.remain > 0
                       text: "남은 시간 " + Math.floor(root.remain / 60) + ":" + ("0" + root.remain % 60).slice(-2)
                       color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            }
            Text { Layout.fillWidth: true; text: root.payload.title || ""; wrapMode: Text.Wrap; font.bold: true
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
            Repeater {
                model: root.payload.lines || []
                Text {
                    Layout.fillWidth: true
                    readonly property bool diff: modelData.indexOf("화면 값이 다름") >= 0
                    text: (diff ? "⚠ " : "• ") + modelData
                    wrapMode: Text.Wrap
                    color: diff ? Theme.danger : Theme.text
                    font.bold: diff
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1
                }
            }
            TextField {
                id: why
                Layout.fillWidth: true; visible: root.active
                placeholderText: "거절 사유(선택) — AI가 읽고 고칩니다"
                font.family: Theme.fontFamily; font.pixelSize: Theme.fs
            }
            RowLayout {
                visible: root.active; spacing: 8
                AppButton { id: reject; text: "거절"; onClicked: controller.decide(root.cardId, false, why.text) }
                AppButton { text: "승인"; primary: true; onClicked: controller.decide(root.cardId, true, "") }
                Text { text: "기본 선택은 '거절'입니다"; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
            }
            Text {
                visible: !root.active
                text: (root.state === "answered" ? "✓ " : "⊘ ") + (root.summary || (root.state === "cancelled" ? "취소됨" : "시간이 지나 만료됨"))
                color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
            }
        }
    }
}
