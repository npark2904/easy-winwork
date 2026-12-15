import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root
    property string cardId: ""
    property string state: "active"
    property string summary: ""
    property var payload: ({})
    readonly property bool active: state === "active"
    readonly property var cands: payload.candidates || []
    readonly property var shot: payload.shot || null
    property string hoverId: ""
    implicitHeight: card.height

    function srcScale(imgItem) { return shot ? imgItem.width / shot.src_size[0] : 1 }

    Card {
        id: card
        width: root.width
        height: col.implicitHeight + 28
        edge: root.active ? Theme.accent : Theme.border
        edgeWidth: root.active ? 2 : 1
        ColumnLayout {
            id: col
            x: 16; y: 14; width: card.width - 32; spacing: 10
            RowLayout { spacing: 6
                Icon { name: "pin"; size: 16; color: Theme.accent }
                Text { textFormat: Text.PlainText; text: "어느 칸인가요?"; color: Theme.accent; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fs } }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: root.payload.question || ""; wrapMode: Text.Wrap
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }

            // 1) 후보 목록
            Flow {
                Layout.fillWidth: true; spacing: 8; visible: root.active && root.cands.length > 0
                Repeater {
                    model: root.cands
                    AppButton {
                        text: modelData.label + " (" + modelData.kind + ")" + (modelData.value ? " = " + modelData.value : "")
                        onHoveredChanged: root.hoverId = hovered ? modelData.id : ""
                        onClicked: controller.pickCandidate(root.cardId, modelData.id, nameField.text, remember.checked)
                    }
                }
            }
            // 2) 캡처 위에서 클릭
            Item {
                id: shotBox
                Layout.fillWidth: true
                visible: root.shot !== null && root.active
                Layout.preferredHeight: visible ? Math.min(width * root.shot.src_size[1] / root.shot.src_size[0], 360) : 0
                Image {
                    id: img
                    height: parent.height
                    width: root.shot ? height * root.shot.src_size[0] / root.shot.src_size[1] : 0
                    source: root.shot ? "image://eww/" + root.shot.id : ""
                    fillMode: Image.Stretch
                    cache: false
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.CrossCursor
                        onClicked: (m) => {
                            var s = root.srcScale(img)
                            controller.pickPoint(root.cardId, Math.round(root.shot.origin[0] + m.x / s),
                                                 Math.round(root.shot.origin[1] + m.y / s), nameField.text, remember.checked)
                        }
                    }
                    Repeater {
                        model: root.shot ? root.cands : []
                        Rectangle {
                            readonly property real s: root.srcScale(img)
                            x: (modelData.rect[0] - root.shot.origin[0]) * s
                            y: (modelData.rect[1] - root.shot.origin[1]) * s
                            width: (modelData.rect[2] - modelData.rect[0]) * s
                            height: (modelData.rect[3] - modelData.rect[1]) * s
                            color: root.hoverId === modelData.id || ma.containsMouse ? Qt.alpha(Theme.accent, 0.3) : "transparent"
                            border.color: modelData.mapped ? Theme.accent : Theme.warn
                            border.width: root.hoverId === modelData.id || ma.containsMouse ? 3 : 1
                            MouseArea {
                                id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: controller.pickCandidate(root.cardId, modelData.id, nameField.text, remember.checked)
                            }
                            ToolTip.visible: ma.containsMouse; ToolTip.text: modelData.label
                        }
                    }
                }
            }
            // 3) 실제 화면에서 찍기
            RowLayout {
                visible: root.active; spacing: 8
                AppButton { text: "화면에서 직접 찍기"; iconName: "target"; enabled: !controller.picking
                            onClicked: controller.startLivePick(root.cardId, root.payload.program || "") }
                Text { textFormat: Text.PlainText; text: controller.picking ? "대상 창에서 칸을 클릭하세요 (Esc 취소)" : ""
                       color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            }
            // 4) 글로 설명 / 이름 붙이기
            RowLayout {
                Layout.fillWidth: true; visible: root.active; spacing: 8
                AppTextField {
                    id: desc; Layout.fillWidth: true
                    placeholderText: "글로 설명하기 (예: 오른쪽 위 파란 칸)"
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                    onAccepted: if (text.length > 0 && !inputMethodComposing) controller.pickText(root.cardId, text)
                }
                AppButton { text: "설명 보내기"; enabled: desc.text.length > 0; onClicked: controller.pickText(root.cardId, desc.text) }
            }
            RowLayout {
                Layout.fillWidth: true; visible: root.active; spacing: 8
                AppTextField {
                    id: nameField; Layout.fillWidth: true
                    placeholderText: "이 칸을 부를 이름 (이름이 없던 칸이면 입력)"
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                }
                AppCheckBox { id: remember; checked: true; text: "다음에도 쓰게 저장"; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                AppButton { text: "해당 없음"; onClicked: controller.pickNone(root.cardId) }
            }
            Text {
                textFormat: Text.PlainText
                visible: !root.active
                text: (root.state === "answered" ? "✓ " : "– ") + (root.summary || (root.state === "cancelled" ? "취소됨" : "만료됨"))
                color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
            }
        }
    }
}
