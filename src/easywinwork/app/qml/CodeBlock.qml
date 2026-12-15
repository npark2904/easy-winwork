import QtQuick

Rectangle {
    id: root
    property string code: ""
    property string lang: ""
    implicitHeight: body.implicitHeight + 28 + 12
    radius: Theme.radius
    color: Theme.codeBg
    border.color: Theme.border
    Text {
        textFormat: Text.PlainText
        visible: root.lang.length > 0
        anchors { right: copyBtn.left; top: parent.top; margins: 8 }
        text: root.lang; color: Theme.sub; font.pixelSize: 11; font.family: Theme.fontFamily
    }
    AppButton {
        id: copyBtn
        objectName: "btnCopyCode"
        anchors { right: parent.right; top: parent.top; margins: 3 }
        text: "복사"; plain: true; iconName: "copy"; iconSize: 13; font.pixelSize: Theme.fsSmall
        topPadding: 2; bottomPadding: 2; leftPadding: 6; rightPadding: 6
        onClicked: controller.copyText(root.code)
    }
    TextEdit {
        id: body
        x: 12; y: 28; width: parent.width - 24
        text: root.code
        readOnly: true; selectByMouse: true
        wrapMode: TextEdit.WrapAnywhere
        color: Theme.text
        selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
        font.family: Theme.monoFamily; font.pixelSize: Theme.fs - 1
    }
}
