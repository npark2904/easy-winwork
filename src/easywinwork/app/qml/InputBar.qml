import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs

Item {
    id: root
    implicitHeight: col.implicitHeight + 24
    function submit() {
        if (controller.busy || controller.readOnly) return
        var t = input.text.trim()
        if (t.length === 0 && attachModel.rowCount() === 0) return
        controller.send(t)
        input.clear()
    }
    function focusInput() { input.forceActiveFocus() }

    FileDialog {
        id: fileDlg
        title: "첨부할 파일 고르기"
        fileMode: FileDialog.OpenFiles
        nameFilters: ["지원 파일 (*.xlsx *.csv *.tsv *.pdf *.txt *.md *.png *.jpg *.jpeg *.gif *.webp *.bmp)", "모든 파일 (*)"]
        onAccepted: controller.addFiles(selectedFiles)
    }

    ColumnLayout {
        id: col
        x: 20; y: 12; width: root.width - 40; spacing: 8

        Flow {
            Layout.fillWidth: true; spacing: 6; visible: attachModel.rowCount() > 0
            Repeater {
                model: attachModel
                Rectangle {
                    radius: 8; color: Theme.toolBg; border.color: Theme.border
                    width: chip.implicitWidth + 16; height: 30
                    RowLayout {
                        id: chip; anchors.centerIn: parent; spacing: 6
                        Text { text: "📎 " + name + "  · " + kind + (state === "읽는 중" ? " (읽는 중…)" : "")
                               color: Theme.text; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                        Text { text: "✕"; color: Theme.sub; font.pixelSize: 12
                               MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.PointingHandCursor
                                           onClicked: controller.removeAttachment(index) } }
                    }
                    MouseArea { anchors.fill: parent; z: -1; cursorShape: Qt.PointingHandCursor
                                onClicked: controller.previewAttachment(index) }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true; spacing: 8
            AppButton { text: "📎"; plain: true; enabled: !controller.readOnly; onClicked: fileDlg.open()
                        ToolTip.visible: hovered; ToolTip.text: "파일 첨부 (끌어다 놓기·붙여넣기도 됩니다)" }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: Math.min(Math.max(scroll.contentHeight + 16, 44), 150)
                radius: 12; color: Theme.panel
                border.color: input.activeFocus ? Theme.accent : Theme.border
                ScrollView {
                    id: scroll
                    anchors.fill: parent; anchors.margins: 8
                    TextArea {
                        id: input
                        enabled: !controller.readOnly
                        placeholderText: controller.readOnly ? "이전 대화는 읽기만 가능합니다. '새 대화'로 이어가세요."
                                         : "요청을 입력하세요  (Enter 전송 · Shift+Enter 줄바꿈)"
                        wrapMode: TextArea.Wrap
                        color: Theme.text; placeholderTextColor: Theme.sub
                        font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                        background: null
                        Keys.onPressed: (e) => {
                            if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !(e.modifiers & Qt.ShiftModifier)) {
                                if (input.inputMethodComposing) { e.accepted = false; return }  // 한글 조합 확정 중이면 전송하지 않음
                                e.accepted = true
                                root.submit()
                            } else if (e.matches(StandardKey.Paste) && controller.clipboardHasAttachable()) {
                                e.accepted = true
                                controller.pasteFromClipboard()
                            }
                        }
                    }
                }
            }
            AppButton {
                text: controller.busy ? "■ 중지" : "보내기"
                primary: !controller.busy; danger: controller.busy
                enabled: controller.busy || (!controller.readOnly && (input.text.trim().length > 0 || attachModel.rowCount() > 0))
                onClicked: controller.busy ? controller.stop() : root.submit()
            }
        }
    }
}
