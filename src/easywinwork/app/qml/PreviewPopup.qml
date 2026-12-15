import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Dialog {
    id: dlg
    property var info: ({})
    modal: true
    anchors.centerIn: parent
    width: Math.min(760, parent.width - 60)
    height: Math.min(520, parent.height - 60)
    standardButtons: Dialog.Close
    title: info.name || "미리보기"
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    function show(m) { info = m; open() }

    contentItem: ColumnLayout {
        spacing: 8
        Text { textFormat: Text.PlainText; visible: (dlg.info.notes || []).length > 0; text: (dlg.info.notes || []).join("\n"); color: Theme.warn
               wrapMode: Text.Wrap; Layout.fillWidth: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        Image {
            visible: !!dlg.info.imageId
            Layout.fillWidth: true; Layout.fillHeight: true
            source: dlg.info.imageId ? "image://eww/" + dlg.info.imageId : ""
            fillMode: Image.PreserveAspectFit; cache: false
        }
        ScrollView {
            visible: (dlg.info.rows || []).length > 0
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            Column {
                spacing: 0
                Repeater {
                    model: dlg.info.rows || []
                    Row {
                        property var rowData: modelData
                        Repeater {
                            model: rowData
                            Rectangle {
                                width: 120; height: 26; color: index % 2 === 0 ? "transparent" : Theme.toolBg
                                border.color: Theme.border; border.width: 1
                                Text { textFormat: Text.PlainText; anchors.fill: parent; anchors.margins: 4; text: modelData; elide: Text.ElideRight
                                       color: Theme.text; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                            }
                        }
                    }
                }
            }
        }
        ScrollView {
            visible: !dlg.info.imageId && (dlg.info.rows || []).length === 0
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            TextArea { readOnly: true; text: dlg.info.text || "(미리볼 내용이 없습니다)"; wrapMode: TextArea.Wrap
                       color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1; background: null }
        }
    }
}
