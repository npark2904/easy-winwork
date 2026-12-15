import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 도구 실행 진행 표시: 접은 한 줄(요약) ↔ 펼친 단계 목록. 진행 중 회전 표시 / 완료 ✓ / 실패 ✕.
Item {
    id: root
    property var steps: []
    property bool expanded: false
    implicitHeight: box.height
    readonly property bool running: { for (var i = 0; i < steps.length; i++) if (!steps[i].done) return true; return false }
    readonly property bool failed: { for (var i = 0; i < steps.length; i++) if (steps[i].done && !steps[i].ok) return true; return false }
    function summary() {
        var out = [], last = ""
        for (var i = 0; i < steps.length; i++) {
            var l = steps[i].label
            if (l !== last) out.push(l)
            last = l
        }
        var s = out.length > 3 ? "… → " + out.slice(out.length - 3).join(" → ") : out.join(" → ")
        return s
    }
    Rectangle {
        id: box
        x: 40; width: root.width - 40
        height: col.implicitHeight + 16
        radius: Theme.radiusCard
        color: Theme.toolBg
        border.color: Theme.border
        ColumnLayout {
            id: col
            x: 12; y: 8; width: box.width - 24; spacing: 6
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                Item {
                    implicitWidth: 16; implicitHeight: 16
                    Icon { anchors.centerIn: parent; size: 16; weight: 2.2
                           name: root.running ? "spinner" : root.failed ? "alert" : "check"
                           spin: root.running
                           color: root.running ? Theme.accent : root.failed ? Theme.warn : Theme.ok }
                }
                Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: root.summary(); elide: Text.ElideRight
                       color: Theme.sub; font.family: Theme.stepFamily; font.pixelSize: Theme.fsSmall + 1 }
                Text { textFormat: Text.PlainText; visible: root.steps.length > 1; text: root.steps.length + "단계"; color: Theme.sub
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                Icon { name: root.expanded ? "up" : "down"; size: 14; color: Theme.sub }
            }
            Repeater {
                model: root.expanded ? root.steps : []
                RowLayout {
                    Layout.fillWidth: true; spacing: 8
                    Item {
                        implicitWidth: 16; implicitHeight: 16
                        Icon { anchors.centerIn: parent; size: 14
                               name: !modelData.done ? "spinner" : modelData.ok ? "check" : "x"
                               spin: !modelData.done
                               color: !modelData.done ? Theme.accent : modelData.ok ? Theme.ok : Theme.danger }
                    }
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true; elide: Text.ElideRight
                        text: modelData.label + (modelData.stopped ? "  (중단)" : modelData.done ? "  (" + modelData.elapsed + "초)" : "")
                        color: modelData.done && !modelData.ok ? Theme.danger : Theme.text
                        font.family: Theme.stepFamily; font.pixelSize: Theme.fsSmall
                    }
                }
            }
        }
        MouseArea { anchors.fill: parent; onClicked: root.expanded = !root.expanded; z: -1; cursorShape: Qt.PointingHandCursor
                    Accessible.role: Accessible.Button; Accessible.name: root.expanded ? "진행 내용 접기" : "진행 내용 펼치기"
                    Accessible.onPressAction: root.expanded = !root.expanded }
    }
}
