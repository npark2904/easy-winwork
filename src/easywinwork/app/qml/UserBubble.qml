import QtQuick
import QtQuick.Layouts

Item {
    id: root
    property string text: ""
    property var attachments: []
    implicitHeight: bubble.height
    Rectangle {
        id: bubble
        width: Math.min(root.width * 0.78, col.implicitWidth + 28)
        height: col.implicitHeight + 20
        x: root.width - width
        radius: 14
        color: Theme.userBubble
        ColumnLayout {
            id: col
            x: 14; y: 10
            width: bubble.width - 28
            spacing: 6
            TextEdit {
                Layout.fillWidth: true
                text: root.text
                readOnly: true; selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: Theme.accentText
                selectionColor: "#1b4fb5"
                font.family: Theme.fontFamily; font.pixelSize: Theme.fs
            }
            Flow {
                Layout.fillWidth: true
                spacing: 6
                visible: root.attachments && root.attachments.length > 0
                Repeater {
                    model: root.attachments
                    Rectangle {
                        radius: 6; color: "#1b4fb5"
                        width: lbl.implicitWidth + 16; height: lbl.implicitHeight + 8
                        Text { id: lbl; anchors.centerIn: parent; text: "📎 " + modelData; color: "white"
                               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    }
                }
            }
        }
    }
}
