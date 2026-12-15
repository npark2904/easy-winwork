import QtQuick
import QtQuick.Layouts

// 내가 보낸 말: 옅은 바탕 말풍선(꼬리·그림자 없음)
Item {
    id: root
    property string text: ""
    property var attachments: []
    implicitHeight: bubble.height
    Rectangle {
        id: bubble
        width: Math.min(root.width * 0.78, col.implicitWidth + 32)
        height: col.implicitHeight + 20
        x: root.width - width
        radius: Theme.radiusBubble
        color: Theme.userBubble
        ColumnLayout {
            id: col
            x: 16; y: 10
            width: bubble.width - 32
            spacing: 6
            TextEdit {
                Layout.fillWidth: true
                text: root.text
                readOnly: true; selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: Theme.userText
                selectionColor: Theme.userText
                selectedTextColor: Theme.userBubble
                font.family: Theme.fontFamily; font.pixelSize: Theme.fs
            }
            Flow {
                Layout.fillWidth: true
                spacing: 6
                visible: root.attachments && root.attachments.length > 0
                Repeater {
                    model: root.attachments
                    Rectangle {
                        radius: 6; color: Theme.userChip
                        width: chipRow.implicitWidth + 14; height: 24
                        RowLayout {
                            id: chipRow; anchors.centerIn: parent; spacing: 4
                            Icon { name: "clip"; size: 12; color: Theme.userText }
                            Text { textFormat: Text.PlainText; text: modelData; color: Theme.userText; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                        }
                    }
                }
            }
        }
    }
}
