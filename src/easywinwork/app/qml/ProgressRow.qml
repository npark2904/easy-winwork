import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root
    property var steps: []
    property bool expanded: false
    implicitHeight: box.height
    readonly property bool running: steps.length > 0 && !steps[steps.length - 1].done
    readonly property bool failed: { for (var i = 0; i < steps.length; i++) if (steps[i].done && !steps[i].ok) return true; return false }
    function summary() {
        var out = [], last = ""
        for (var i = 0; i < steps.length; i++) {
            var l = steps[i].label
            if (l !== last) out.push(l)
            last = l
        }
        var s = out.length > 4 ? "… → " + out.slice(out.length - 4).join(" → ") : out.join(" → ")
        return s + (running ? " …" : "")
    }
    Rectangle {
        id: box
        width: root.width
        height: col.implicitHeight + 16
        radius: 10
        color: Theme.toolBg
        ColumnLayout {
            id: col
            x: 12; y: 8; width: box.width - 24; spacing: 4
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                BusyIndicator { visible: root.running; running: root.running; implicitWidth: 16; implicitHeight: 16 }
                Text { visible: !root.running; text: root.failed ? "⚠" : "✓"
                       color: root.failed ? Theme.warn : Theme.ok; font.pixelSize: Theme.fs }
                Text { Layout.fillWidth: true; text: root.summary(); elide: Text.ElideRight
                       color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
                Text { text: root.expanded ? "▲" : "▼"; color: Theme.sub; font.pixelSize: 10 }
            }
            Repeater {
                model: root.expanded ? root.steps : []
                Text {
                    Layout.fillWidth: true
                    text: (modelData.done ? (modelData.ok ? "✓ " : "✗ ") : "… ") + modelData.label
                          + (modelData.done ? "  (" + modelData.elapsed + "초)" : "")
                    color: modelData.done && !modelData.ok ? Theme.danger : Theme.sub
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                }
            }
        }
        MouseArea { anchors.fill: parent; onClicked: root.expanded = !root.expanded; z: -1 }
    }
}
