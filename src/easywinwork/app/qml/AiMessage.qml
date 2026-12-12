import QtQuick
import QtQuick.Layouts
import QtQuick.Window

Item {
    id: root
    property var blocksModel: null
    property string fullText: ""
    property bool streaming: false
    implicitHeight: bubble.height
    Rectangle {
        id: bubble
        width: root.width
        height: col.implicitHeight + 24
        radius: 14
        color: Theme.aiBubble
        border.color: Theme.border
        ColumnLayout {
            id: col
            x: 16; y: 12
            width: bubble.width - 32
            spacing: 8
            Text {
                visible: root.streaming && (!root.blocksModel || root.blocksModel.rowCount() === 0)
                text: "생각하는 중…"
                color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fs
            }
            Repeater {
                model: root.blocksModel
                delegate: Loader {
                    Layout.fillWidth: true
                    sourceComponent: btype === "code" ? codeC : btype === "table" ? tableC
                                   : btype === "raw" ? rawC : btype === "hr" ? hrC : textC
                    property string bt: btext
                    property var brows: rows
                    property string blang: lang
                    property string kindName: btype
                }
            }
            RowLayout {
                visible: !root.streaming && root.fullText.length > 0
                Layout.alignment: Qt.AlignRight
                AppButton { text: "복사"; plain: true; font.pixelSize: Theme.fsSmall; padding: 4
                            onClicked: controller.copyText(root.fullText) }
            }
        }
    }
    Component {
        id: textC
        Item {
            implicitHeight: t.implicitHeight
            Rectangle { visible: kindName === "quote"; width: 3; height: parent.height; color: Theme.border }
            TextEdit {
                id: t
                x: kindName === "quote" ? 12 : 0
                width: parent.width - x
                text: bt
                textFormat: TextEdit.MarkdownText
                readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                color: kindName === "quote" ? Theme.sub : Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fs
                font.bold: kindName === "heading"
                onLinkActivated: (l) => Window.window.confirmLink(l)
                HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
            }
        }
    }
    Component { id: codeC; CodeBlock { code: bt; lang: blang } }
    Component { id: tableC; TableBlock { rows: brows } }
    Component {
        id: rawC
        TextEdit {
            text: bt
            readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
            color: Theme.sub
            font.family: Theme.monoFamily; font.pixelSize: Theme.fs - 1
        }
    }
    Component { id: hrC; Rectangle { height: 1; color: Theme.border } }
}
