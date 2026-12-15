import QtQuick
import QtQuick.Controls.Basic

Switch {
    id: s
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    spacing: 8
    indicator: Rectangle {
        x: s.leftPadding; y: s.topPadding + (s.availableHeight - height) / 2
        implicitWidth: 40; implicitHeight: 22; radius: 11
        color: s.checked ? Theme.accent : Theme.line2
        Behavior on color { ColorAnimation { duration: 120 } }
        Rectangle {
            y: 3; width: 16; height: 16; radius: 8
            x: s.checked ? parent.width - width - 3 : 3
            color: s.checked ? Theme.accentInk : Theme.panel
            Behavior on x { NumberAnimation { duration: 120 } }
        }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        text: s.text; font: s.font; color: Theme.text; verticalAlignment: Text.AlignVCenter
        leftPadding: s.indicator.width + s.spacing
    }
}
