import QtQuick
import QtQuick.Controls.Basic

CheckBox {
    id: c
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    spacing: 8
    indicator: Rectangle {
        x: c.leftPadding; y: c.topPadding + (c.availableHeight - height) / 2
        implicitWidth: 18; implicitHeight: 18; radius: 5
        color: c.checked ? Theme.accent : Theme.panel
        border.width: 1; border.color: c.checked ? Theme.accent : Theme.line2
        Icon { anchors.centerIn: parent; visible: c.checked; name: "check"; size: 14; color: Theme.accentInk; weight: 2.6 }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        text: c.text; font: c.font; color: Theme.text; verticalAlignment: Text.AlignVCenter
        leftPadding: c.indicator.width + c.spacing
    }
}
