import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root
    property var rows: []
    readonly property int ncols: rows.length > 0 ? rows[0].length : 1
    implicitHeight: grid.implicitHeight + 2
    implicitWidth: grid.implicitWidth + 2
    color: "transparent"
    border.color: Theme.border; border.width: 1; radius: Theme.radius
    clip: true
    GridLayout {
        id: grid
        x: 1; y: 1
        width: root.width - 2
        columns: root.ncols
        rowSpacing: 0; columnSpacing: 0
        Repeater {
            model: root.rows.length * root.ncols
            Rectangle {
                readonly property int r: Math.floor(index / root.ncols)
                readonly property int c: index % root.ncols
                Layout.fillWidth: true
                Layout.preferredWidth: 100
                implicitHeight: cell.implicitHeight + 12
                color: r === 0 ? Theme.toolBg : "transparent"
                Rectangle { width: parent.width; height: 1; color: Theme.border; visible: r > 0 }
                Rectangle { width: 1; height: parent.height; color: Theme.border; visible: c > 0 }
                TextEdit {
                    id: cell
                    x: 8; y: 6; width: parent.width - 16
                    text: root.rows[r] ? (root.rows[r][c] || "") : ""
                    textFormat: TextEdit.MarkdownText
                    readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                    color: Theme.text
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1
                    font.bold: r === 0
                }
            }
        }
    }
}
