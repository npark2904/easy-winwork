import QtQuick
import QtQuick.Layouts
import QtQuick.Window

// AI 답변: 말풍선 없이 본문 그대로(flat). 왼쪽에 작은 아바타.
Item {
    id: root
    property var blocksModel: null
    property string fullText: ""
    property bool streaming: false
    property bool isLast: false
    Accessible.role: Accessible.StaticText
    Accessible.name: "AI 답변: " + fullText
    implicitHeight: Math.max(col.implicitHeight + (Theme.aiCard ? 28 : 0), 28)
    readonly property int pad: Theme.aiCard ? 14 : 0
    Rectangle {   // 카드형 테마(Windows 풍)에서만 답변 뒤에 카드를 깐다
        visible: Theme.aiCard
        x: 40; width: root.width - 40; height: col.implicitHeight + 28
        radius: Theme.radiusBubble; color: Theme.panel; border.color: Theme.border
    }

    Rectangle {
        id: avatar
        x: 0; y: 1
        width: 26; height: 26; radius: 13
        color: Theme.avatarBg
        border.width: Theme.aiCard ? 1 : 0; border.color: Theme.border
        Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "E"; color: Theme.avatarFg; font.bold: true
               font.family: Theme.fontFamily; font.pixelSize: 13 }
    }
    HoverHandler { id: hov }
    ColumnLayout {
        id: col
        x: 40 + root.pad
        y: root.pad
        width: root.width - 40 - 2 * root.pad
        spacing: 8
        Text {
            textFormat: Text.PlainText
            visible: root.streaming && (!root.blocksModel || root.blocksModel.count === 0)
            text: "생각하는 중…"
            Layout.topMargin: 3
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
            opacity: hov.hovered ? 1 : 0.55
            spacing: 2
            Behavior on opacity { NumberAnimation { duration: 120 } }
            AppButton { objectName: "btnCopyAnswer"; text: "복사"; plain: true; iconName: "copy"; iconSize: 14; font.pixelSize: Theme.fsSmall
                        topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                        onClicked: controller.copyText(root.fullText) }
            AppButton { objectName: "btnQuoteAnswer"; text: "인용"; plain: true; iconName: "quote"; iconSize: 14; font.pixelSize: Theme.fsSmall
                        topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                        onClicked: controller.quote(root.fullText) }
            AppButton { objectName: "btnRuleFromAnswer"; text: "규칙으로 저장"; plain: true; iconName: "star"; iconSize: 14; font.pixelSize: Theme.fsSmall
                        topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                        onClicked: Window.window.addRuleFromAnswer(root.fullText) }
            AppButton { objectName: "btnRerun"; visible: root.isLast; text: "다시 실행"; plain: true; iconName: "refresh"; iconSize: 14; font.pixelSize: Theme.fsSmall
                        topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                        onClicked: controller.rerunLast() }
        }
    }
    Component {
        id: textC
        Item {
            implicitHeight: t.implicitHeight
            Rectangle { visible: kindName === "quote"; width: 3; height: parent.height; color: Theme.line2; radius: 1 }
            TextEdit {
                id: t
                x: kindName === "quote" ? 12 : 0
                width: parent.width - x
                text: bt
                textFormat: TextEdit.MarkdownText
                readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                color: kindName === "quote" ? Theme.sub : Theme.text
                selectionColor: Theme.accent
                selectedTextColor: Theme.accentInk
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fs
                font.bold: kindName === "heading"
                onLinkActivated: (l) => Window.window.confirmLink(l)
                function styleLinks() { if (typeof docStyler !== "undefined" && docStyler) docStyler.linkColor(textDocument, Theme.accent) }
                Component.onCompleted: Qt.callLater(styleLinks)
                onTextChanged: Qt.callLater(styleLinks)
                Connections { target: Theme; function onAccentChanged() { Qt.callLater(t.styleLinks) } }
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
