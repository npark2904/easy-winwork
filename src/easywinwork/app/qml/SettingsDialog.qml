import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Dialog {
    id: dlg
    title: "설정"
    modal: true
    anchors.centerIn: parent
    width: Math.min(560, parent.width - 40)
    standardButtons: Dialog.NoButton
    onAboutToShow: { syncModels(); controller.refreshAuth(); controller.refreshUsage(); controller.refreshBrowserStatus() }
    readonly property var s: controller.settingsMap
    readonly property var ai: controller.aiInfo
    property bool syncing: false  // 목록을 바꾸는 동안 상자의 글자 변화가 설정에 저장되지 않게
    function syncModels() {
        syncing = true
        modelBox.model = controller.aiInfo.models; modelBox.editText = controller.settingsMap.model
        preciseBox.model = controller.aiInfo.precise_models; preciseBox.editText = controller.settingsMap.model_precise
        syncing = false
    }
    Component.onCompleted: syncModels()
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { text: "설정"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }

    height: Math.min(parent.height - 40, implicitHeight)
    contentItem: ScrollView {
      id: sv
      clip: true; contentWidth: availableWidth
      ColumnLayout {
        width: sv.availableWidth
        spacing: 12
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text { text: "AI 연결"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
            Text { text: controller.authText; Layout.fillWidth: true; font.family: Theme.fontFamily
                   color: controller.authOk ? Theme.ok : Theme.warn }
            AppButton { text: controller.authOk ? "다시 로그인" : "로그인"; primary: !controller.authOk; onClicked: controller.login() }
        }
        Text { objectName: "aiLoginHint"; text: dlg.ai.login_hint
               wrapMode: Text.Wrap; Layout.fillWidth: true; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
        GridLayout {
            columns: 2; columnSpacing: 12; rowSpacing: 8; Layout.fillWidth: true
            Text { text: "모델"; color: Theme.text; font.family: Theme.fontFamily }
            AppComboBox {
                id: modelBox; objectName: "setModel"
                Layout.fillWidth: true; editable: true
                onEditTextChanged: if (!dlg.syncing) controller.setSetting("model", editText)
                font.family: Theme.fontFamily
            }
            Text { text: "생각 깊이(effort)"; visible: dlg.ai.has_effort; color: Theme.text; font.family: Theme.fontFamily }
            AppComboBox {
                Layout.fillWidth: true; visible: dlg.ai.has_effort
                model: ["low", "medium", "high", "xhigh", "max"]
                currentIndex: Math.max(0, model.indexOf(dlg.s.effort))
                onActivated: controller.setSetting("effort", currentText)
                font.family: Theme.fontFamily
            }
            Text { text: "정밀 모델"; color: Theme.text; font.family: Theme.fontFamily }
            AppComboBox {
                id: preciseBox; objectName: "setPreciseModel"
                Layout.fillWidth: true; editable: true
                onEditTextChanged: if (!dlg.syncing) controller.setSetting("model_precise", editText)
                font.family: Theme.fontFamily
                ToolTip.visible: hovered; ToolTip.text: "입력창의 '정밀' 단추나 실패 신호 때 요청 하나 동안 쓰는 모델(기본 모델보다 사용량이 훨씬 많음). 생각 깊이는 기본과 같습니다."
            }
            Text { text: "어려우면 자동으로 정밀"; visible: dlg.ai.auto_escalate; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { visible: dlg.ai.auto_escalate; checked: dlg.s.auto_escalate; onToggled: controller.setSetting("auto_escalate", checked)
                     text: checked ? "묻지 않고 전환" : "카드로 묻기"; font.family: Theme.fontFamily }
            Text { text: "대화 기록 저장"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.history_enabled; onToggled: controller.setSetting("history_enabled", checked)
                     text: checked ? "저장(암호화)" : "저장 안 함"; font.family: Theme.fontFamily }
            Text { text: "보관 기간(일)"; color: Theme.text; font.family: Theme.fontFamily }
            AppSpinBox { from: 1; to: 365; value: dlg.s.retention_days; editable: true
                      onValueModified: controller.setSetting("retention_days", value) }
            Text { text: "화면 캡처를 AI에 전송"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.allow_screenshots; onToggled: controller.setSetting("allow_screenshots", checked)
                     text: checked ? "허용" : "차단(글자 정보만)"; font.family: Theme.fontFamily }
            Text { text: "계획 승인 후 같은 버튼"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.preapprove_plan; onToggled: controller.setSetting("preapprove_plan", checked)
                     text: checked ? "다시 묻지 않음" : "매번 묻기"; font.family: Theme.fontFamily }
            Text { text: "첨부 파일 읽기(코드 실행)"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.allow_attachment_code; onToggled: controller.setSetting("allow_attachment_code", checked)
                     text: checked ? "허용(제한된 파이썬)" : "차단(첨부 내용을 못 읽음)"; font.family: Theme.fontFamily }
            Text { text: "엑셀에 코드 실행"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.allow_excel_code; onToggled: controller.setSetting("allow_excel_code", checked)
                     text: checked ? "허용(실행마다 승인)" : "차단(읽기·셀 쓰기만)"; font.family: Theme.fontFamily }
            Text { text: "조작 중인 칸 강조"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.highlight_active; onToggled: controller.setSetting("highlight_active", checked)
                     text: checked ? "대상 창 위에 표시" : "표시 안 함"; font.family: Theme.fontFamily }
            Text { text: "실제 키보드·마우스 입력"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.allow_real_input; onToggled: controller.setSetting("allow_real_input", checked)
                     text: checked ? "허용(창이 앞으로 나옴)" : "금지(창 메시지만)"; font.family: Theme.fontFamily }
            Text { text: "허용 앱(쉼표로 구분)"; color: Theme.text; font.family: Theme.fontFamily }
            AppTextField { Layout.fillWidth: true; text: dlg.s.allowed_apps; placeholderText: "비우면 화면 지도가 있는 모든 앱"
                        onEditingFinished: controller.setSetting("allowed_apps", text); font.family: Theme.fontFamily }
            Text { text: "창 닫기"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.hide_to_tray; onToggled: controller.setSetting("hide_to_tray", checked)
                     text: checked ? "트레이로 숨김" : "프로그램 종료"; font.family: Theme.fontFamily }
            Text { text: "화면 테마"; color: Theme.text; font.family: Theme.fontFamily }
            AppComboBox {
                Layout.fillWidth: true
                model: Theme.choices.map(function (n) { return Theme.labels[n] })
                currentIndex: Math.max(0, Theme.choices.indexOf(dlg.s.theme))
                onActivated: controller.setSetting("theme", Theme.choices[currentIndex])
                font.family: Theme.fontFamily
            }
            Text { text: "글자 크기(%)"; color: Theme.text; font.family: Theme.fontFamily }
            AppSpinBox { from: 70; to: 200; stepSize: 10; value: dlg.s.font_scale; editable: true
                      onValueModified: controller.quickSetting("font_scale", value)
                      ToolTip.visible: hovered; ToolTip.text: "Ctrl+휠 · Ctrl +/- · Ctrl+0(100%)로도 바꿉니다" }
            Text { text: "항상 위에 두기"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.always_on_top; onToggled: controller.quickSetting("always_on_top", checked)
                     text: checked ? "다른 창 위에 유지" : "일반 창"; font.family: Theme.fontFamily }
            Text { text: "완료·승인 알림"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.notify; onToggled: controller.setSetting("notify", checked)
                     text: checked ? "창이 뒤에 있을 때 알림" : "알리지 않음"; font.family: Theme.fontFamily }
            Text { text: "계획 먼저 보기"; color: Theme.text; font.family: Theme.fontFamily }
            AppSwitch { checked: dlg.s.plan_first; onToggled: controller.setSetting("plan_first", checked)
                     text: checked ? "바꾸는 작업은 계획 승인 후 시작" : "AI가 판단"; font.family: Theme.fontFamily }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text { text: "처음 설정"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
            Item { Layout.fillWidth: true }
            AppButton { objectName: "wizReopen"; text: "설정 마법사 다시 열기"; onClicked: { dlg.close(); wizard.reopen() } }
        }
        Repeater {
            model: wizard.settingsRows
            RowLayout {
                objectName: "setupRow_" + modelData.id
                Layout.fillWidth: true; spacing: 10
                Text { text: modelData.title; Layout.preferredWidth: 180; color: Theme.text; font.family: Theme.fontFamily }
                Text { text: (modelData.state === "done" ? "✓ " : "") + modelData.text; Layout.fillWidth: true; font.family: Theme.fontFamily
                       color: modelData.state === "done" ? Theme.ok : Theme.warn }
            }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
        Text { text: "브라우저 연결 (평소 브라우저를 로그인 그대로 조작)"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
        Repeater {
            model: controller.browserStatus
            RowLayout {
                objectName: "browserRow_" + modelData.kind
                Layout.fillWidth: true; spacing: 10
                Text { text: modelData.name; color: Theme.text; Layout.preferredWidth: 60; font.family: Theme.fontFamily }
                Text { text: modelData.text; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily
                       color: modelData.state === "ready" ? Theme.ok : Theme.sub }
                AppButton { text: modelData.state === "ready" ? "안내 보기" : "설정 안내 열기"
                            onClicked: { dlg.close(); controller.showBrowserGuide(modelData.kind, 0, "", "") } }
            }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text { text: "사용 통계"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
            Item { Layout.fillWidth: true }
            Text { text: "환율(원/달러)"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            AppSpinBox { objectName: "krwSpin"; from: 500; to: 3000; stepSize: 10; value: dlg.s.usd_krw; editable: true
                      onValueModified: { controller.setSetting("usd_krw", value); controller.refreshUsage() } }
            AppButton { text: "통계 지우기"; plain: true; onClicked: controller.clearUsage() }
        }
        Repeater {
            model: controller.usageRows
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                Text { text: modelData.label; color: Theme.sub; Layout.preferredWidth: 90; font.family: Theme.fontFamily }
                Text { text: modelData.text; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text; font.family: Theme.fontFamily }
            }
        }
        Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: dlg.ai.usage_note }
        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
        RowLayout {
            Layout.fillWidth: true
            AppButton { text: "저장된 대화 모두 삭제"; danger: true; onClicked: confirmAll.open() }
            Item { Layout.fillWidth: true }
            AppButton { text: "닫기"; onClicked: dlg.close() }
            AppButton { text: "저장"; primary: true; onClicked: { controller.applySettings(); dlg.close() } }
        }
      }
    }
    Dialog {
        id: confirmAll
        modal: true; anchors.centerIn: parent
        width: 400
        title: "모두 삭제할까요?"
        standardButtons: Dialog.Yes | Dialog.No
        onAccepted: controller.deleteAllHistory()
        contentItem: Text { text: "저장된 모든 대화가 지워지며 되돌릴 수 없습니다."; color: Theme.text; font.family: Theme.fontFamily; padding: 12 }
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    }
}
