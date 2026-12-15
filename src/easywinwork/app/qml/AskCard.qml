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
    implicitHeight: card.height
    Card {
        id: card
        width: root.width
        height: col.implicitHeight + 28
        edge: root.active ? Theme.accent : Theme.border
        edgeWidth: root.active ? 2 : 1
        ColumnLayout {
            id: col
            x: 16; y: 14; width: card.width - 32; spacing: 10
            RowLayout { spacing: 6
                Icon { name: "help"; size: 16; color: Theme.accent }
                Text { textFormat: Text.PlainText; text: "질문"; color: Theme.accent; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fs } }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: root.payload.question || ""; wrapMode: Text.Wrap
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
            Flow {
                Layout.fillWidth: true; spacing: 8; visible: root.active
                Repeater {
                    model: root.payload.options || []
                    AppButton { text: modelData; onClicked: controller.answer(root.cardId, modelData) }
                }
            }
            RowLayout {
                Layout.fillWidth: true; visible: root.active; spacing: 8
                AppTextField {
                    id: free
                    Layout.fillWidth: true
                    placeholderText: (root.payload.options || []).length > 0 ? "목록에 없으면 직접 쓰기" : "답을 쓰세요"
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                    onAccepted: if (text.length > 0 && !inputMethodComposing) controller.answer(root.cardId, text)
                }
                AppButton { text: "보내기"; primary: true; enabled: free.text.length > 0
                            onClicked: controller.answer(root.cardId, free.text) }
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
