import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs

Rectangle {
    id: root
    color: Theme.side
    signal addWindow()
    property string filterText: ""
    property int filterMode: 0   // 0 전체, 1 실패만, 2 데이터를 바꾼 동작만

    FileDialog {
        id: saveDlg
        title: "실행 기록 저장"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "csv"
        nameFilters: ["CSV 파일 (*.csv)"]
        onAccepted: controller.exportRunLog(selectedFile.toString(), maskBox.checked)
    }

    ColumnLayout {
        anchors.fill: parent; anchors.margins: 12; spacing: 10
        TabBar {
            id: tabs; Layout.fillWidth: true
            background: null
            AppTabButton { text: "사용 창"; font.family: Theme.fontFamily }
            AppTabButton { text: "실행 기록"; font.family: Theme.fontFamily }
        }
        StackLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            currentIndex: tabs.currentIndex

            // 사용 중인 창
            ColumnLayout {
                spacing: 10
                Text { textFormat: Text.PlainText; text: useModel.count > 0 ? "AI가 쓰는 창" : "사용 중인 창이 없습니다."
                       wrapMode: Text.Wrap; Layout.fillWidth: true; font.bold: true
                       color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
                Repeater {
                    model: useModel
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 0
                        RowLayout { spacing: 6
                            Icon { name: access === "read" ? "eye" : "pointer"; size: 14; color: access === "read" ? Theme.sub : Theme.accent }
                            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily; font.pixelSize: Theme.fs; color: Theme.text
                                   text: name + "  —  " + (access === "read" ? "참조 전용" : "조작 가능") } }
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                               text: note }
                    }
                }
                Text { textFormat: Text.PlainText; text: controller.statusText; visible: text.length > 0; wrapMode: Text.Wrap; Layout.fillWidth: true
                       color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                AppButton { text: "창 추가"; iconName: "plus"; onClicked: root.addWindow() }
                Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap
                       text: "승인 없이 등록·저장·삭제하지 않습니다. 비밀번호 칸은 읽지 않습니다.\n" + controller.hotkeyText
                       color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                Item { Layout.fillHeight: true }
            }

            // 실행 기록
            ColumnLayout {
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true; spacing: 6
                    AppTextField { Layout.fillWidth: true; placeholderText: "찾기"; onTextChanged: root.filterText = text
                                font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
                    AppComboBox { model: ["전체", "실패만", "바꾼 동작만"]; onCurrentIndexChanged: root.filterMode = currentIndex
                               font.family: Theme.fontFamily; implicitWidth: 110 }
                }
                ListView {
                    id: logList
                    Layout.fillWidth: true; Layout.fillHeight: true
                    model: runLogModel; clip: true; spacing: 2
                    ScrollBar.vertical: ScrollBar { }
                    delegate: Item {
                        readonly property bool shown: (root.filterMode !== 1 || !model.ok) && (root.filterMode !== 2 || model.write)
                                                      && (root.filterText.length === 0 || (model.label + model.name + model.args).indexOf(root.filterText) >= 0)
                        width: logList.width
                        height: shown ? it.implicitHeight + 8 : 0
                        visible: shown
                        Column {
                            id: it; width: parent.width - 4; x: 2; y: 4; spacing: 1
                            Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight
                                   text: model.ts + "  " + (model.done ? (model.ok ? "✓ " : "✕ ") : "… ") + model.label
                                         + (model.done ? "  " + model.elapsed + "초" : "")
                                   color: model.done && !model.ok ? Theme.danger : Theme.text
                                   font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                            Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: model.args; visible: text.length > 2
                                   color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.monoFamily }
                        }
                    }
                }
                RowLayout {
                    AppCheckBox { id: maskBox; checked: true; text: "내보낼 때 값 가리기"; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    Item { Layout.fillWidth: true }
                    AppButton { text: "내보내기"; enabled: logList.count > 0; onClicked: saveDlg.open() }
                }
            }
        }
    }
}
