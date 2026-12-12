import QtQuick

Rectangle {
    id: root
    property string code: ""
    property string lang: ""
    implicitHeight: body.implicitHeight + 24
    radius: Theme.radius
    color: Theme.codeBg
    border.color: Theme.border
    Text {
        visible: root.lang.length > 0
        anchors { right: parent.right; top: parent.top; margins: 6 }
        text: root.lang; color: Theme.sub; font.pixelSize: 11; font.family: Theme.fontFamily
    }
    TextEdit {
        id: body
        x: 12; y: 12; width: parent.width - 24
        text: root.code
        readOnly: true; selectByMouse: true
        wrapMode: TextEdit.WrapAnywhere
        color: Theme.text
        selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
        font.family: Theme.monoFamily; font.pixelSize: Theme.fs - 1
    }
}
