import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 규칙 사전: 동의어·값 변환·예외 메모 목록/검색/추가/수정/삭제 (S6)
Dialog {
    id: dlg
    title: "규칙 사전"
    modal: true
    anchors.centerIn: parent
    width: Math.min(760, parent.width - 40)
    height: Math.min(640, parent.height - 40)
    standardButtons: Dialog.NoButton
    property string editId: ""
    property string error: ""
    property string prefillNote: ""
    signal guideRequested()   // 답변에서 "규칙으로 저장"을 눌러 열었을 때 메모에 미리 넣을 글
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { textFormat: Text.PlainText; text: "규칙 사전"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }
    onOpened: { learn.refreshRules(""); search.text = ""; clearForm()
                if (prefillNote !== "") { kindBox.currentIndex = kindIndex("note"); noteF.text = prefillNote; prefillNote = "" } }

    function clearForm() { editId = ""; error = ""; kindBox.currentIndex = 0; fieldF.text = ""; matchF.text = ""; toF.text = ""; noteF.text = "" }
    function kindIndex(k) { var ks = learn.ruleKinds(); for (var i = 0; i < ks.length; i++) if (ks[i].kind === k) return i; return 0 }

    contentItem: ColumnLayout {
        spacing: 10
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "AI가 같은 질문을 두 번 하지 않도록 가르쳐 둔 규칙입니다. 요청과 관련된 규칙만 AI에게 전달됩니다." }
        RowLayout {
            Layout.fillWidth: true
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                   text: "프로그램·사이트마다 쓰는 방법 메모(작업 요령)는 프로그램별로 모아 볼 수 있습니다." }
            AppButton { objectName: "openGuides"; text: "프로그램별 가이드…"; onClicked: dlg.guideRequested() }
        }
        AppTextField { id: search; Layout.fillWidth: true; placeholderText: "검색 (말, 값, 칸 이름)"; font.family: Theme.fontFamily
                    onTextChanged: learn.refreshRules(text) }
        ListView {
            id: lv
            objectName: "ruleList"
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 4
            model: learn.model
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                width: lv.width; height: col.implicitHeight + 14; radius: Theme.radius; color: Theme.toolBg
                Column {
                    id: col; x: 10; y: 7; width: parent.width - 150; spacing: 2
                    Text { textFormat: Text.PlainText; width: parent.width; wrapMode: Text.Wrap; text: "[" + kindLabel + "] " + summary
                           color: Theme.text; font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
                    Text { textFormat: Text.PlainText; width: parent.width; wrapMode: Text.Wrap; text: source; visible: source !== ""
                           color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                }
                Row {
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 8 }
                    spacing: 6
                    AppButton { text: "고치기"; plain: true
                                onClicked: { dlg.editId = id; kindBox.currentIndex = dlg.kindIndex(kind); fieldF.text = field
                                             matchF.text = matchText; toF.text = to; noteF.text = note; dlg.error = "" } }
                    AppButton { text: "지우기"; danger: true; onClicked: learn.deleteRule(id) }
                }
            }
            Text { textFormat: Text.PlainText; visible: lv.count === 0; anchors.centerIn: parent; text: "저장된 규칙이 없습니다."; color: Theme.sub
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
        Text { textFormat: Text.PlainText; text: dlg.editId ? "규칙 고치기" : "규칙 추가"; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
        GridLayout {
            columns: 4; columnSpacing: 8; rowSpacing: 6; Layout.fillWidth: true
            Text { textFormat: Text.PlainText; text: "종류"; color: Theme.text; font.family: Theme.fontFamily }
            AppComboBox { id: kindBox; Layout.fillWidth: true; model: learn.ruleKinds(); textRole: "label"; font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; text: "칸 이름"; color: Theme.text; font.family: Theme.fontFamily }
            AppTextField { id: fieldF; Layout.fillWidth: true; placeholderText: "(비우면 모든 칸)"; font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; text: "이런 말이 나오면"; color: Theme.text; font.family: Theme.fontFamily }
            AppTextField { id: matchF; Layout.columnSpan: 3; Layout.fillWidth: true; placeholderText: "쉼표로 구분: KS K 0850, KSK0850"; font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; text: "정식 값"; color: Theme.text; font.family: Theme.fontFamily }
            AppTextField { id: toF; Layout.fillWidth: true; placeholderText: "(동의어·값 변환)"; font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; text: "메모"; color: Theme.text; font.family: Theme.fontFamily }
            AppTextField { id: noteF; objectName: "ruleNote"; Layout.fillWidth: true; placeholderText: "(예외·설명. 작업 요령은 600자까지)"; font.family: Theme.fontFamily }
        }
        Text { textFormat: Text.PlainText; visible: dlg.error !== ""; text: dlg.error; color: Theme.danger; wrapMode: Text.Wrap; Layout.fillWidth: true
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        RowLayout {
            Layout.fillWidth: true
            AppButton { text: "새로 입력"; visible: dlg.editId !== ""; onClicked: dlg.clearForm() }
            Item { Layout.fillWidth: true }
            AppButton { text: "닫기"; onClicked: dlg.close() }
            AppButton {
                text: dlg.editId ? "수정 저장" : "추가"; primary: true
                onClicked: {
                    var k = learn.ruleKinds()[kindBox.currentIndex].kind
                    dlg.error = learn.saveRule(dlg.editId, k, fieldF.text, matchF.text, toF.text, noteF.text)
                    if (dlg.error === "") dlg.clearForm()
                }
            }
        }
    }
}
