import QtQuick
import QtQuick.Controls.Basic

SpinBox {
    id: s
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    implicitHeight: 36
    contentItem: TextInput {
        text: s.displayText; font: s.font; color: Theme.text
        selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
        horizontalAlignment: Qt.AlignHCenter; verticalAlignment: Qt.AlignVCenter
        readOnly: !s.editable; validator: s.validator; inputMethodHints: Qt.ImhFormattedNumbersOnly
    }
    up.indicator: Item {
        x: s.width - width; height: s.height; implicitWidth: 34
        Icon { anchors.centerIn: parent; name: "plus"; size: 14; color: s.up.pressed ? Theme.accent : Theme.sub }
    }
    down.indicator: Item {
        height: s.height; implicitWidth: 34
        Icon { anchors.centerIn: parent; name: "minus"; size: 14; color: s.down.pressed ? Theme.accent : Theme.sub }
    }
    background: Rectangle {
        implicitWidth: 130; radius: Theme.radius; color: Theme.panel
        border.width: s.activeFocus ? 2 : 1; border.color: s.activeFocus ? Theme.accent : Theme.line2
    }
}
