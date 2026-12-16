import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 설정 창: 왼쪽 메뉴에서 분류를 고른다. 값은 '저장'을 눌러야 저장되고, '닫기'·Esc는 바꾼 값을 버린다
// (AI 바꾸기·로그인·설치·삭제처럼 단추로 하는 일은 누르는 즉시 적용).
Dialog {
    id: dlg
    title: "설정"
    modal: true
    anchors.centerIn: parent
    width: Math.min(780, parent.width - 24)
    height: Math.min(640, parent.height - 24)
    standardButtons: Dialog.NoButton
    closePolicy: Popup.CloseOnEscape
    padding: 0
    property int tab: 0
    readonly property bool narrow: width < 560
    readonly property var tabs: [
        { id: "ai", title: "AI 연결" }, { id: "work", title: "작업 방식" }, { id: "screen", title: "화면·알림" },
        { id: "browser", title: "브라우저" }, { id: "usage", title: "사용량" }, { id: "data", title: "대화 기록" },
        { id: "first", title: "처음 설정" }]
    function openAt(id) {
        for (var i = 0; i < tabs.length; i++) if (tabs[i].id === id) tab = i
        open()
    }
    onAboutToShow: {
        controller.beginSettingsEdit(); syncModels(); wizard.refreshCli()
        controller.refreshAuth(); controller.refreshUsage(); controller.refreshBrowserStatus()
    }
    onClosed: controller.cancelSettingsEdit()
    onTabChanged: if (visible && tabs[tab].id === "usage") { controller.refreshRate(); controller.refreshUsage(); controller.refreshQuota() }
    onOpened: if (tabs[tab].id === "usage") { controller.refreshRate(); controller.refreshQuota() }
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
    Connections {
        target: wizard
        function onStepsChanged() { if (dlg.visible) dlg.syncModels() }
    }
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Item {
        implicitHeight: 52
        Text { textFormat: Text.PlainText; x: 20; anchors.verticalCenter: parent.verticalCenter; text: "설정"; font.bold: true; font.pixelSize: Theme.fsTitle
               color: Theme.text; font.family: Theme.fontFamily }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
    }
    footer: Item {
        implicitHeight: 60
        Rectangle { width: parent.width; height: 1; color: Theme.border }
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 16; spacing: 8
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.warn; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                   text: controller.settingsDirty ? "저장하지 않은 변경이 있습니다" : "" }
            AppButton { objectName: "btnSettingsClose"; text: "닫기"; onClicked: dlg.close() }
            AppButton { objectName: "btnSettingsSave"; text: "저장"; primary: true; onClicked: { controller.applySettings(); dlg.close() } }
        }
    }

    component Label: Text { textFormat: Text.PlainText; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                            Layout.fillWidth: false; Layout.maximumWidth: dlg.narrow ? 110 : 190; wrapMode: Text.Wrap }
    component Head: Text { textFormat: Text.PlainText; color: Theme.text; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fs; Layout.topMargin: 4 }
    component Note: Text { textFormat: Text.PlainText; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                           Layout.fillWidth: true; wrapMode: Text.Wrap }
    component Line: Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
    component Grid2: GridLayout { columns: 2; columnSpacing: 14; rowSpacing: 10; Layout.fillWidth: true }
    component Page: AppScroll {
        id: pg
        default property alias content: inner.data
        topPadding: 16; bottomPadding: 16; leftPadding: 18
        ColumnLayout { id: inner; width: pg.availableWidth; spacing: 12 }
    }

    contentItem: RowLayout {
        spacing: 0
        Rectangle {
            Layout.preferredWidth: dlg.narrow ? 104 : 150; Layout.fillHeight: true; color: Theme.side
            Column {
                x: 8; y: 10; width: parent.width - 16; spacing: 2
                Repeater {
                    model: dlg.tabs
                    AppButton {
                        objectName: "settingsTab_" + modelData.id
                        width: parent.width; text: modelData.title; plain: true; alignLeft: true; active: dlg.tab === index
                        leftPadding: 10; rightPadding: 6
                        onClicked: dlg.tab = index
                    }
                }
            }
        }
        StackLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            currentIndex: dlg.tab

            Page {   // AI 연결
                Head { text: "사용할 AI" }
                Repeater {
                    model: wizard.providers
                    Rectangle {
                        readonly property bool cur: wizard.provider === modelData.id
                        Layout.fillWidth: true; implicitHeight: prow.implicitHeight + 20; radius: Theme.radius
                        color: cur ? Theme.accentWeak : Theme.panel; border.color: cur ? Theme.accent : Theme.border
                        RowLayout {
                            id: prow; x: 12; y: 10; width: parent.width - 24; spacing: 10
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 2
                                Text { textFormat: Text.PlainText; text: modelData.name; font.bold: true; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
                                Note { text: modelData.detail }
                            }
                            Text { textFormat: Text.PlainText; visible: cur; text: "✓ 사용 중"; color: Theme.ok; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                            AppButton { objectName: "setProvider_" + modelData.id; visible: !cur; text: "이 AI로 바꾸기"
                                        enabled: !controller.busy; onClicked: wizard.chooseProvider(modelData.id) }
                        }
                    }
                }
                CliBox { prefix: "set"; Layout.fillWidth: true }
                Note { objectName: "aiLoginHint"; text: dlg.ai.login_hint }
                Line {}
                Head { text: "모델" }
                Grid2 {
                    Label { textFormat: Text.PlainText; text: "기본 모델" }
                    AppComboBox {
                        id: modelBox; objectName: "setModel"
                        Layout.fillWidth: true; editable: true
                        onEditTextChanged: if (!dlg.syncing) controller.setSetting("model", editText)
                        font.family: Theme.fontFamily
                    }
                    Label { textFormat: Text.PlainText; text: "생각 깊이(effort)"; visible: dlg.ai.has_effort }
                    AppComboBox {
                        Layout.fillWidth: true; visible: dlg.ai.has_effort
                        model: ["low", "medium", "high", "xhigh", "max"]
                        currentIndex: Math.max(0, model.indexOf(dlg.s.effort))
                        onActivated: controller.setSetting("effort", currentText)
                        font.family: Theme.fontFamily
                    }
                    Label { textFormat: Text.PlainText; text: "더 똑똑한 모델" }
                    AppComboBox {
                        id: preciseBox; objectName: "setPreciseModel"
                        Layout.fillWidth: true; editable: true
                        onEditTextChanged: if (!dlg.syncing) controller.setSetting("model_precise", editText)
                        font.family: Theme.fontFamily
                        ToolTip.visible: hovered; ToolTip.text: "입력창의 '더 똑똑하게' 단추를 켠 요청이나 어려움 신호가 난 요청 하나 동안 쓰는 모델(사용량이 훨씬 많음)."
                    }
                    Label { textFormat: Text.PlainText; text: "어려우면 자동 전환"; visible: dlg.ai.auto_escalate }
                    AppSwitch { visible: dlg.ai.auto_escalate; checked: dlg.s.auto_escalate; onToggled: controller.setSetting("auto_escalate", checked)
                             text: checked ? "묻지 않고 전환" : "카드로 묻기" }
                }
                Line {}
                Head { text: wizard.privacy.corporate ? "데이터 보안" : "대화 학습 사용 끄기" }
                PrivacyBox { prefix: "set"; Layout.fillWidth: true }
            }

            Page {   // 작업 방식
                Head { text: "승인과 확인" }
                Grid2 {
                    Label { textFormat: Text.PlainText; text: "계획 먼저 보기" }
                    AppSwitch { checked: dlg.s.plan_first; onToggled: controller.setSetting("plan_first", checked)
                             text: checked ? "바꾸는 작업은 계획 승인 후" : "AI가 판단" }
                    Label { textFormat: Text.PlainText; text: "계획 승인 후 같은 버튼" }
                    AppSwitch { checked: dlg.s.preapprove_plan; onToggled: controller.setSetting("preapprove_plan", checked)
                             text: checked ? "다시 묻지 않음" : "매번 묻기" }
                    Label { textFormat: Text.PlainText; text: "자동 모드" }
                    AppSwitch { objectName: "autoModeSwitch"; checked: dlg.s.approval_level === "auto"
                             onToggled: controller.setSetting("approval_level", checked ? "auto" : "normal")
                             text: checked ? "AI가 판단해 진행(일부는 늘 묻기)" : "보통(지금처럼 묻기)" }
                }
                Text {
                    textFormat: Text.PlainText
                    visible: dlg.s.approval_level === "auto"; Layout.fillWidth: true; wrapMode: Text.Wrap
                    color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                    text: "자동 모드: 첫 조작·계획 확인은 묻지 않고, 저장·제출·코드 실행처럼 위험할 수 있는 동작은 별도의 AI가 '요청한 결과인지'를 판단해 "
                          + "괜찮을 때만 진행합니다(대화에 한 줄씩 남김). 메일 보내기, 보기만 → 조작 바꾸기, 화면 지도의 위험 단추, "
                          + "메일·첨부·웹을 읽은 뒤의 전송·게시는 언제나 묻습니다."
                }
                Line {}
                Head { text: "AI가 쓸 수 있는 것" }
                Grid2 {
                    Label { textFormat: Text.PlainText; text: "화면 캡처 전송" }
                    AppSwitch { checked: dlg.s.allow_screenshots; onToggled: controller.setSetting("allow_screenshots", checked)
                             text: checked ? "허용" : "차단(글자 정보만)" }
                    Label { textFormat: Text.PlainText; text: "첨부 파일 읽기(코드 실행)" }
                    AppSwitch { checked: dlg.s.allow_attachment_code; onToggled: controller.setSetting("allow_attachment_code", checked)
                             text: checked ? "허용(제한된 파이썬)" : "차단(첨부 내용을 못 읽음)" }
                    Label { textFormat: Text.PlainText; text: "엑셀에 코드 실행" }
                    AppSwitch { checked: dlg.s.allow_excel_code; onToggled: controller.setSetting("allow_excel_code", checked)
                             text: checked ? "허용(실행마다 승인)" : "차단(읽기·셀 쓰기만)" }
                    Label { textFormat: Text.PlainText; text: "웹 페이지에 코드 실행" }
                    AppSwitch { objectName: "setWebCode"; checked: dlg.s.allow_web_code; onToggled: controller.setSetting("allow_web_code", checked)
                             text: checked ? "허용(실행마다 승인)" : "차단(웹 도구만)" }
                    Label { textFormat: Text.PlainText; text: "워드·파워포인트·원노트에 코드 실행" }
                    AppSwitch { objectName: "setComCode"; checked: dlg.s.allow_com_code; onToggled: controller.setSetting("allow_com_code", checked)
                             text: checked ? "허용(실행마다 승인)" : "차단" }
                    Label { textFormat: Text.PlainText; text: "곁일 맡기기" }
                    AppSwitch { objectName: "setSideAgents"; checked: dlg.s.side_agents; onToggled: controller.setSetting("side_agents", checked)
                             text: checked ? "켬(여러 단계 곁일을 따로 맡겨 토큰을 줄임, Claude 연결에서만)" : "끔(AI가 모두 직접)" }
                    Label { textFormat: Text.PlainText; text: "실제 키보드·마우스 입력" }
                    AppSwitch { objectName: "setRealInput"; checked: dlg.s.allow_real_input; onToggled: controller.setSetting("allow_real_input", checked)
                             text: checked ? "허용(창이 앞으로 나옴)" : "금지(창 메시지만)" }
                    Label { textFormat: Text.PlainText; text: "긴 글은 붙여넣기" }
                    AppSwitch { objectName: "setClipboardPaste"; checked: dlg.s.allow_clipboard_paste; onToggled: controller.setSetting("allow_clipboard_paste", checked)
                             text: checked ? "사용(클립보드를 잠깐 쓰고 되돌림)" : "사용 안 함(한 글자씩 입력)" }
                    Label { textFormat: Text.PlainText; text: "일반 모드 브라우저" }
                    AppSwitch { objectName: "setGeneralBrowser"; checked: dlg.s.allow_general_browser; onToggled: controller.setSetting("allow_general_browser", checked)
                             text: checked ? "조작 허용(정확도 낮음)" : "읽기만(권장)" }
                    Label { textFormat: Text.PlainText; text: "허용 앱(쉼표로 구분)" }
                    AppTextField { objectName: "setAllowedApps"; Layout.fillWidth: true; text: dlg.s.allowed_apps; placeholderText: "비우면 모든 앱. 적으면 그 앱만(엑셀은 excel, 웹 모드는 web)"
                                onTextEdited: controller.setSetting("allowed_apps", text); font.family: Theme.fontFamily }
                    Label { textFormat: Text.PlainText; text: "조작 중인 칸 강조" }
                    AppSwitch { checked: dlg.s.highlight_active; onToggled: controller.setSetting("highlight_active", checked)
                             text: checked ? "대상 창 위에 표시" : "표시 안 함" }
                }
            }

            Page {   // 화면·알림
                Grid2 {
                    Label { textFormat: Text.PlainText; text: "화면 테마" }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: Theme.choices.map(function (n) { return Theme.labels[n] })
                        currentIndex: Math.max(0, Theme.choices.indexOf(dlg.s.theme))
                        onActivated: controller.setSetting("theme", Theme.choices[currentIndex])
                        font.family: Theme.fontFamily
                    }
                    Label { textFormat: Text.PlainText; text: "글자 크기(%)" }
                    AppSpinBox { from: 70; to: 200; stepSize: 10; value: dlg.s.font_scale; editable: true
                              onValueModified: controller.setSetting("font_scale", value)
                              ToolTip.visible: hovered; ToolTip.text: "Ctrl+휠 · Ctrl +/- · Ctrl+0(100%)로도 바꿉니다" }
                    Label { textFormat: Text.PlainText; text: "항상 위에 두기" }
                    AppSwitch { checked: dlg.s.always_on_top; onToggled: controller.setSetting("always_on_top", checked)
                             text: checked ? "다른 창 위에 유지" : "일반 창" }
                    Label { textFormat: Text.PlainText; text: "완료·승인 알림" }
                    AppSwitch { checked: dlg.s.notify; onToggled: controller.setSetting("notify", checked)
                             text: checked ? "창이 뒤에 있을 때 알림" : "알리지 않음" }
                    Label { textFormat: Text.PlainText; text: "창 닫기(X)" }
                    AppSwitch { checked: dlg.s.hide_to_tray; onToggled: controller.setSetting("hide_to_tray", checked)
                             text: checked ? "트레이로 숨김" : "프로그램 종료" }
                }
            }

            Page {   // 브라우저
                Head { text: "평소 쓰는 브라우저를 로그인 그대로 조작" }
                Repeater {
                    model: controller.browserStatus
                    RowLayout {
                        objectName: "browserRow_" + modelData.kind
                        Layout.fillWidth: true; spacing: 10
                        Text { textFormat: Text.PlainText; text: modelData.name; color: Theme.text; Layout.preferredWidth: 60; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
                        Text { textFormat: Text.PlainText; text: modelData.text; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                               color: modelData.state === "ready" ? Theme.ok : Theme.sub }
                        AppButton { text: modelData.state === "ready" ? "안내 보기" : "설정 안내"
                                    onClicked: { dlg.close(); controller.showBrowserGuide(modelData.kind, 0, "", "") } }
                    }
                }
                Note { text: "설정한 뒤 '창 추가'에서 그 브라우저 창을 '조작'으로 고르면 브라우저에 허용 창이 뜹니다. 브라우저를 껐다 켜면 한 번 더 뜹니다(브라우저의 보안 장치)." }
            }

            Page {   // 사용량
                Head { text: "남은 구독 사용량" }
                Note { objectName: "quotaNote"; visible: text !== ""; text: controller.quotaNote }
                Repeater {
                    model: controller.quotaRows
                    RowLayout {
                        objectName: "quotaRow"
                        Layout.fillWidth: true; spacing: 10
                        Text { textFormat: Text.PlainText; text: modelData.label; color: Theme.text; Layout.preferredWidth: dlg.narrow ? 100 : 170; wrapMode: Text.Wrap
                               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                        Rectangle {
                            Layout.fillWidth: true; implicitHeight: 6; radius: 3; color: Theme.border
                            Rectangle { height: parent.height; radius: 3; color: modelData.remaining < 0.2 ? Theme.danger : Theme.accent
                                        width: parent.width * Math.max(0, Math.min(1, modelData.remaining)) }
                        }
                        Text { textFormat: Text.PlainText; text: modelData.text; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                               Layout.preferredWidth: dlg.narrow ? 80 : 190; wrapMode: Text.Wrap }
                    }
                }
                AppButton { text: "다시 확인"; onClicked: controller.refreshQuota() }
                Line {}
                RowLayout {
                    Layout.fillWidth: true
                    Head { text: "이 프로그램에서 쓴 양"; Layout.fillWidth: true }
                    AppButton { objectName: "btnUsageRefresh"; text: "새로 고침"; iconName: "refresh"; plain: true
                                onClicked: controller.refreshUsage() }
                }
                Repeater {
                    model: controller.usageRows
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        Text { textFormat: Text.PlainText; text: modelData.label; color: Theme.sub; Layout.preferredWidth: 100; font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                               Layout.alignment: Qt.AlignTop }
                        Text { textFormat: Text.PlainText; text: modelData.text; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text; font.family: Theme.fontFamily
                               font.pixelSize: Theme.fs }
                    }
                }
                Note { text: dlg.ai.usage_note }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Text { textFormat: Text.PlainText; text: "환율(원/달러)"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs; height: 36
                           verticalAlignment: Text.AlignVCenter }
                    AppSpinBox { objectName: "krwSpin"; from: 500; to: 3000; stepSize: 10; value: dlg.s.usd_krw; editable: true
                              onValueModified: { controller.setSetting("usd_krw", value); controller.refreshUsage() } }
                    AppButton { objectName: "btnRateAuto"; text: "자동 환율로 되돌리기"; visible: dlg.s.usd_krw_manual
                                onClicked: { controller.setSetting("usd_krw_manual", false); controller.refreshRate(); controller.refreshUsage() } }
                    Text { textFormat: Text.PlainText; height: 36; verticalAlignment: Text.AlignVCenter; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                           text: dlg.s.usd_krw_manual ? "직접 정한 값" : (dlg.s.usd_krw_auto > 0 ? "자동 (" + dlg.s.usd_krw_date + " 유럽중앙은행 고시)" : "자동 값을 아직 못 가져와 기본값") }
                }
                AppButton { text: "통계 지우기"; onClicked: controller.clearUsage() }
            }

            Page {   // 대화 기록
                Grid2 {
                    Label { textFormat: Text.PlainText; text: "대화 기록 저장" }
                    AppSwitch { checked: dlg.s.history_enabled; onToggled: controller.setSetting("history_enabled", checked)
                             text: checked ? "저장(암호화)" : "저장 안 함" }
                    Label { textFormat: Text.PlainText; text: "보관 기간(일)" }
                    AppSpinBox { from: 1; to: 365; value: dlg.s.retention_days; editable: true
                              onValueModified: controller.setSetting("retention_days", value) }
                }
                Line {}
                AppButton { text: "저장된 대화 모두 삭제"; danger: true; onClicked: confirmAll.open() }
            }

            Page {   // 처음 설정
                Repeater {
                    model: wizard.settingsRows
                    RowLayout {
                        objectName: "setupRow_" + modelData.id
                        Layout.fillWidth: true; spacing: 10
                        Text { textFormat: Text.PlainText; text: modelData.title; Layout.preferredWidth: 180; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
                        Text { textFormat: Text.PlainText; text: (modelData.state === "done" ? "✓ " : "") + modelData.text; Layout.fillWidth: true; font.family: Theme.fontFamily
                               font.pixelSize: Theme.fs; color: modelData.state === "done" ? Theme.ok : Theme.warn }
                    }
                }
                Note { text: "각 항목은 왼쪽의 'AI 연결'·'브라우저'에서도 바꿀 수 있습니다." }
                AppButton { objectName: "wizReopen"; text: "설정 마법사 다시 열기"; onClicked: { dlg.close(); wizard.reopen() } }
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
        contentItem: Text { textFormat: Text.PlainText; text: "저장된 모든 대화가 지워지며 되돌릴 수 없습니다."; color: Theme.text; font.family: Theme.fontFamily; padding: 12 }
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    }
}
