import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 편집 전 백업 보기(4차 F9): AI가 웹 글 편집기를 고치기 전의 본문. 미리보기(걸러 낸 서식) + [복사] + [자동 되돌리기].
// 되돌리기는 사용자가 누르는 명령이라 AI를 거치지 않는다. 할 수 있는지(탭이 열려 있고 같은 주소인지)는 코어가 알려 준다.
Dialog {
    id: dlg
    property var info: ({})
    property bool checking: true    // 자동 되돌리기를 할 수 있는지 알아보는 중
    property bool ready: false
    property string why: ""
    property bool restoring: false
    property var outcome: null       // {ok, same, diffs[{before, after}], message}
    readonly property bool canRestore: ready && !checking && !restoring && !controller.busy
    modal: true
    anchors.centerIn: parent
    width: Math.min(760, parent.width - 60)
    height: Math.min(620, parent.height - 60)
    standardButtons: Dialog.NoButton
    title: "편집 전 백업"
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { textFormat: Text.PlainText; text: "편집 전 백업"; padding: Theme.gapL; font.bold: true; font.pixelSize: Theme.fsTitle
                   color: Theme.text; font.family: Theme.fontFamily }
    function show(m) { info = m || ({}); checking = true; ready = false; why = ""; restoring = false; outcome = null; open() }

    Connections {
        target: controller
        function onEditBackupState(id, ok, reason) { if (id !== dlg.info.id) return; dlg.checking = false; dlg.ready = ok; dlg.why = reason }
        function onEditBackupRestored(id, r) {
            if (id !== dlg.info.id) return
            dlg.restoring = false; dlg.outcome = r
            controller.checkEditBackup(id)   // 되돌린 뒤에도 단추 상태를 다시 본다(탭이 닫혔을 수 있음)
        }
        function onBusyChanged() { if (dlg.opened && !controller.busy && dlg.info.id) controller.checkEditBackup(dlg.info.id) }
    }

    contentItem: ColumnLayout {
        spacing: Theme.gapS
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.sub
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
               text: (dlg.info.title || "(제목 없음)") + (dlg.info.created ? " · " + dlg.info.created : "") }
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; elide: Text.ElideMiddle; color: Theme.sub; visible: text !== ""
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall; text: dlg.info.url || "" }
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; visible: !!dlg.info.cut; color: Theme.warn
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
               text: "길어서 앞부분만 미리 보입니다. [복사]와 [자동 되돌리기]는 전체를 씁니다." }
        Rectangle {
            Layout.fillWidth: true; Layout.fillHeight: true
            radius: Theme.radius; color: Theme.bg; border.color: Theme.border
            ScrollView {
                anchors.fill: parent; anchors.margins: Theme.gapXs; clip: true
                TextArea {
                    objectName: "editBackupPreview"
                    readOnly: true; selectByMouse: true; wrapMode: TextArea.Wrap
                    textFormat: TextEdit.PlainText   // 걸러 낸 HTML을 줄 글로 바꾼 것. 페이지에서 온 글이라 서식 글로 해석하지 않는다
                    text: dlg.info.text || "(편집 영역이 비어 있었습니다)"
                    color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs; background: null
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.gapS
            AppButton { objectName: "editBackupCopy"; text: "복사"; iconName: "copy"; onClicked: controller.copyEditBackup(dlg.info.id) }
            AppButton {
                objectName: "editBackupRestore"; text: dlg.restoring ? "되돌리는 중…" : "자동 되돌리기"
                enabled: dlg.canRestore
                onClicked: { dlg.restoring = true; dlg.outcome = null; controller.restoreEditBackup(dlg.info.id) }
            }
            Item { Layout.fillWidth: true }
            AppButton { objectName: "editBackupClose"; text: "닫기"; onClicked: dlg.close() }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.gapS
            Icon { name: "alert"; size: Theme.fsSmall + 2; color: Theme.warn; Layout.alignment: Qt.AlignTop }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                   text: "[자동 되돌리기]를 누르면 편집기 본문 전체가 편집 전 내용으로 바뀝니다(그 뒤에 직접 고친 것도 사라짐)." }
        }
        Text {
            objectName: "editBackupWhy"
            textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; visible: text !== ""
            color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
            text: dlg.restoring ? "" : dlg.checking ? "자동 되돌리기를 할 수 있는지 확인하는 중…"
                  : !dlg.ready ? "자동 되돌리기를 할 수 없습니다: " + dlg.why + " 보기·복사는 됩니다."
                  : controller.busy ? "AI가 작업 중이라 끝난 뒤에 누를 수 있습니다." : ""
        }
        Rectangle {
            objectName: "editBackupResult"
            visible: dlg.outcome !== null
            Layout.fillWidth: true; radius: Theme.radius
            color: dlg.outcome && dlg.outcome.ok && dlg.outcome.same ? Theme.accentWeak : (dlg.outcome && dlg.outcome.ok ? Theme.warnBg : Theme.errBg)
            implicitHeight: resCol.implicitHeight + Theme.gapS * 2
            Column {
                id: resCol
                x: Theme.gapS; y: Theme.gapS; width: parent.width - 2 * Theme.gapS
                spacing: Theme.gapXs
                Text { textFormat: Text.PlainText; width: parent.width; wrapMode: Text.Wrap; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                       font.bold: true
                       color: dlg.outcome && dlg.outcome.ok && dlg.outcome.same ? Theme.ok : (dlg.outcome && dlg.outcome.ok ? Theme.warn : Theme.danger)
                       text: !dlg.outcome ? "" : dlg.outcome.ok && dlg.outcome.same ? "✓ 되돌림 완료"
                             : dlg.outcome.ok ? (dlg.outcome.message || "되돌렸지만 백업과 다른 곳이 있습니다. [복사]로 직접 되돌리세요.")
                             : "되돌리지 못했습니다: " + (dlg.outcome.message || "") }
                Repeater {
                    model: dlg.outcome && dlg.outcome.ok && !dlg.outcome.same ? (dlg.outcome.diffs || []) : []
                    Text { textFormat: Text.PlainText; width: resCol.width; wrapMode: Text.Wrap; color: Theme.text
                           font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                           text: "· 원래: " + (modelData.before || "(없음)") + "  →  지금: " + (modelData.after || "(없음)") }
                }
            }
        }
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
               text: "이미 게시(저장)했다면 서비스의 '페이지 기록'(컨플루언스: ⋯ → 페이지 기록)에서 이전 판으로 되돌리는 것이 더 안전합니다." }
    }
}
