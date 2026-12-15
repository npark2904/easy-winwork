import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 프로그램별 가이드(4차 F17): 써 본 프로그램·사이트 목록에서 하나를 골라 가이드(작업 요령)를 쓰고 고친다.
// 창이 연결돼 있지 않아도 된다. 창 칩 우클릭 '이 프로그램 가이드…'와 규칙 사전의 '프로그램별 가이드'가 같은 화면을 연다.
Dialog {
    id: dlg
    title: "프로그램별 가이드"
    modal: true
    anchors.centerIn: parent
    width: Math.min(860, parent.width - 40)
    height: Math.min(640, parent.height - 40)
    standardButtons: Dialog.NoButton
    property string app: ""        // 고른 프로그램(규칙 사전의 app 이름: 실행 파일 이름, 웹은 '웹:주소')
    property string editId: ""
    property string error: ""
    property var programs: []
    property var guides: []
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { textFormat: Text.PlainText; text: "프로그램별 가이드"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }

    function openFor(a) { app = a || ""; open() }
    function reload() {
        programs = learn.programList()
        if (app === "" && programs.length > 0) app = programs[0].app
        guides = app !== "" ? learn.guideRules(app) : []
    }
    function clearForm() { editId = ""; error = ""; noteF.text = "" }
    onOpened: { clearForm(); reload() }
    onAppChanged: { clearForm(); guides = app !== "" ? learn.guideRules(app) : [] }

    contentItem: RowLayout {
        spacing: 14
        ColumnLayout {   // 왼쪽: 써 본 프로그램·사이트
            Layout.preferredWidth: 230; Layout.fillHeight: true; spacing: 6
            Text { textFormat: Text.PlainText; text: "써 본 프로그램·사이트"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            ListView {
                id: plist
                objectName: "guidePrograms"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 2
                model: dlg.programs
                ScrollBar.vertical: ScrollBar { }
                delegate: Rectangle {
                    width: plist.width; height: pcol.implicitHeight + 12; radius: Theme.radius
                    color: modelData.app === dlg.app ? Theme.accentWeak : (pma.containsMouse ? Theme.toolBg : "transparent")
                    border.color: modelData.app === dlg.app ? Theme.accent : "transparent"
                    Accessible.role: Accessible.Button
                    Accessible.name: modelData.app + ", " + modelData.kindLabel + ", 가이드 " + modelData.guides + "건"
                    Column {
                        id: pcol; x: 10; y: 6; width: parent.width - 20; spacing: 1
                        Text { textFormat: Text.PlainText; width: parent.width; text: modelData.app; elide: Text.ElideRight; color: Theme.text; font.bold: modelData.app === dlg.app
                               font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
                        Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily
                               text: modelData.kindLabel + " · 가이드 " + modelData.guides + "건" + (modelData.last ? " · " + modelData.last : "") }
                    }
                    MouseArea { id: pma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: dlg.app = modelData.app }
                }
                Text { textFormat: Text.PlainText; visible: plist.count === 0; anchors.centerIn: parent; width: plist.width - 20; wrapMode: Text.Wrap
                       horizontalAlignment: Text.AlignHCenter; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                       text: "아직 써 본 프로그램이 없습니다.\n창을 추가해 요청하면 여기에 생깁니다." }
            }
        }
        Rectangle { Layout.fillHeight: true; width: 1; color: Theme.border }
        ColumnLayout {   // 오른쪽: 고른 프로그램의 가이드
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: dlg.app !== "" ? dlg.app : "프로그램을 고르세요"; elide: Text.ElideRight
                   font.bold: true; color: Theme.text; font.pixelSize: Theme.fs + 1; font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                   text: "이 프로그램 창을 쓸 때 AI가 요청 앞에서 먼저 보는 메모입니다(화면은 매번 다시 읽음). 되는 방법을 한 줄에 하나씩 쓰세요. 예: - 모두 바꾸기: Ctrl+H 창에서 … → 확인 방법" }
            ListView {
                id: glist
                objectName: "guideList"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 4
                model: dlg.guides
                ScrollBar.vertical: ScrollBar { }
                delegate: Rectangle {
                    width: glist.width; height: gcol.implicitHeight + 14; radius: Theme.radius; color: Theme.toolBg
                    Column {
                        id: gcol; x: 10; y: 7; width: parent.width - 150; spacing: 3
                        Text { textFormat: Text.PlainText; width: parent.width; wrapMode: Text.Wrap; text: modelData.note; color: Theme.text
                               font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
                        Text { textFormat: Text.PlainText; width: parent.width; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily
                               text: (modelData.version ? "버전 " + modelData.version + " · " : "") + modelData.source }
                    }
                    Row {
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 8 }
                        spacing: 6
                        AppButton { text: "고치기"; plain: true; onClicked: { dlg.editId = modelData.id; noteF.text = modelData.note; dlg.error = "" } }
                        AppButton { text: "지우기"; danger: true; onClicked: { learn.deleteRule(modelData.id); dlg.reload() } }
                    }
                }
                Text { textFormat: Text.PlainText; visible: glist.count === 0 && dlg.app !== ""; anchors.centerIn: parent; text: "이 프로그램의 가이드가 아직 없습니다."
                       color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
            Text { textFormat: Text.PlainText; text: dlg.editId ? "가이드 고치기" : "가이드 추가"; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
            ScrollView {
                Layout.fillWidth: true; Layout.preferredHeight: 110
                TextArea {
                    id: noteF
                    objectName: "guideNote"
                    enabled: dlg.app !== ""
                    wrapMode: TextArea.Wrap
                    placeholderText: "- (작업 이름): 되는 방법 → 확인 방법   (600자까지)"
                    color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1
                    background: Rectangle { radius: Theme.radius; color: Theme.bg; border.color: noteF.activeFocus ? Theme.accent : Theme.border }
                }
            }
            Text { textFormat: Text.PlainText; visible: dlg.error !== ""; text: dlg.error; color: Theme.danger; wrapMode: Text.Wrap; Layout.fillWidth: true
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            RowLayout {
                Layout.fillWidth: true
                Text { textFormat: Text.PlainText; text: noteF.text.length + " / 600자"; color: noteF.text.length > 600 ? Theme.danger : Theme.sub
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                AppButton { text: "새로 쓰기"; visible: dlg.editId !== ""; onClicked: dlg.clearForm() }
                Item { Layout.fillWidth: true }
                AppButton { text: "닫기"; onClicked: dlg.close() }
                AppButton {
                    objectName: "guideSave"
                    text: dlg.editId ? "수정 저장" : "추가"; primary: true; enabled: dlg.app !== "" && noteF.text.trim() !== ""
                    onClicked: {
                        dlg.error = learn.saveGuide(dlg.editId, dlg.app, noteF.text)
                        if (dlg.error === "") { dlg.clearForm(); dlg.reload() }
                    }
                }
            }
        }
    }
}
