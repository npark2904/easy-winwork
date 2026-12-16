import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: win
    visible: true
    width: 1200; height: 800
    minimumWidth: 800; minimumHeight: 520
    title: "EasyWinWork"
    color: Theme.bg
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs

    Binding { target: Theme; property: "name"
              value: { var t = controller.settingsMap.theme || "quiet"; return t === "system" ? (controller.systemDark ? "dark" : "quiet") : t } }
    Binding { target: Theme; property: "scale"; value: (controller.settingsMap.font_scale || 100) / 100 }
    // 항상 위 / 작게 보기(옆 패널을 접고 좁은 창으로)
    property bool compact: false
    property int _wBefore: 1200
    property int _hBefore: 800
    flags: Qt.Window | (controller.settingsMap.always_on_top ? Qt.WindowStaysOnTopHint : 0)
    function setCompact(on) {
        if (on === compact) return
        if (on) { _wBefore = width; _hBefore = height; compact = true; minimumWidth = 420; width = 460; height = Math.min(height, 760) }
        else { compact = false; minimumWidth = 800; width = Math.max(_wBefore, 800); height = _hBefore }
    }

    // 기본 부품(글상자·체크·콤보 등)이 밝게/어둡게를 따르도록 팔레트를 맞춘다
    palette.window: Theme.bg
    palette.windowText: Theme.text
    palette.base: Theme.panel
    palette.alternateBase: Theme.toolBg
    palette.text: Theme.text
    palette.button: Theme.panel
    palette.buttonText: Theme.text
    palette.highlight: Theme.accent
    palette.highlightedText: Theme.accentInk
    palette.link: Theme.accent
    palette.linkVisited: Theme.accent
    palette.placeholderText: Theme.sub
    palette.mid: Theme.border
    palette.midlight: Theme.border
    palette.dark: Theme.border
    palette.light: Theme.panel
    palette.toolTipBase: Theme.toolBg
    palette.toolTipText: Theme.text

    function openSettingsAt(id) { settings.openAt(id) }
    function confirmLink(url) { linkDlg.url = url; linkDlg.open() }
    function showPreview(m) { preview.show(m) }

    Connections {
        target: controller
        function onToast(msg) { toastText.text = msg; toast.opacity = 1; toastTimer.restart() }
        function onScrollToEnd() { chat.follow() }
        function onPreviewReady(m) { preview.show(m) }
    }

    Shortcut { sequence: "Ctrl+N"; onActivated: controller.newChat() }
    Shortcut { sequence: "Ctrl+Shift+W"; onActivated: winBar.focusChips() }
    Shortcut { sequence: "Ctrl+."; onActivated: if (controller.busy) controller.stop() }
    Shortcut { sequence: "Ctrl+,"; onActivated: settings.open() }
    Shortcut { sequences: ["Ctrl++", "Ctrl+="]; onActivated: controller.changeFontScale(1) }
    Shortcut { sequence: "Ctrl+-"; onActivated: controller.changeFontScale(-1) }
    Shortcut { sequence: "Ctrl+0"; onActivated: controller.changeFontScale(0) }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        Sidebar { visible: !win.compact; Layout.preferredWidth: 230; Layout.fillHeight: true; onOpenSettings: settings.open(); onOpenRules: rulesDlg.open(); onOpenMapEditor: learn.openEditor() }
        Rectangle { visible: !win.compact; Layout.preferredWidth: 1; Layout.fillHeight: true; color: Theme.border }

        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            spacing: 0

            // 위쪽 줄
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 52
                color: Theme.panel
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 12; spacing: 10
                    Text { textFormat: Text.PlainText; text: controller.conversationTitle; elide: Text.ElideRight; Layout.maximumWidth: 320; maximumLineCount: 1
                           color: Theme.text; font.bold: true; font.pixelSize: Theme.fsTitle; font.family: Theme.fontFamily }
                    Item { Layout.fillWidth: true }
                    AppButton { objectName: "btnOnTop"; iconName: "pushpin"; iconSize: 18; plain: true; active: !!controller.settingsMap.always_on_top
                                onClicked: controller.quickSetting("always_on_top", !controller.settingsMap.always_on_top)
                                ToolTip.visible: hovered; ToolTip.text: controller.settingsMap.always_on_top ? "항상 위: 켜짐 (누르면 끔)" : "항상 다른 창 위에 두기" }
                    AppButton { objectName: "btnCompact"; iconName: "minimize"; iconSize: 18; plain: true; active: win.compact
                                onClicked: win.setCompact(!win.compact)
                                ToolTip.visible: hovered; ToolTip.text: win.compact ? "원래 크기로" : "작게 보기(옆 패널을 접고 좁은 창으로)" }
                    AppButton { text: "웹 열기"; iconName: "globe"; plain: true; visible: !win.compact; onClicked: webDlg.open() }
                    AppButton { text: "중지"; iconName: "stop"; danger: true; visible: controller.busy; onClicked: controller.stop() }
                    AppButton { iconName: "panel"; iconSize: 18; plain: true; onClicked: controller.togglePanel()
                                ToolTip.visible: hovered; ToolTip.text: controller.panelOpen ? "오른쪽 패널 닫기" : "오른쪽 패널 열기" }
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
            }

            Rectangle {   // 진행 막대: 일괄 처리처럼 총 개수를 알면 길이가 정해지고, 모르면 일하는 동안 흐르는 막대
                id: progBar; objectName: "progressBar"
                Layout.fillWidth: true; Layout.preferredHeight: 3
                visible: controller.busy
                color: Theme.border
                readonly property bool known: controller.progressTotal > 0
                Rectangle {
                    id: fill
                    height: parent.height; color: Theme.accent
                    width: progBar.known ? parent.width * Math.min(1, controller.progressDone / controller.progressTotal) : parent.width * 0.25
                    x: 0
                    Behavior on width { enabled: progBar.known; NumberAnimation { duration: 200 } }
                    SequentialAnimation on x {
                        running: progBar.visible && !progBar.known; loops: Animation.Infinite
                        NumberAnimation { from: 0; to: progBar.width * 0.75; duration: 1100; easing.type: Easing.InOutQuad }
                        NumberAnimation { from: progBar.width * 0.75; to: 0; duration: 1100; easing.type: Easing.InOutQuad }
                    }
                }
                Text {
                    textFormat: Text.PlainText
                    visible: progBar.known; anchors { right: parent.right; top: parent.bottom; rightMargin: 12 }
                    text: controller.progressDone + " / " + controller.progressTotal + "건"
                    color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily
                }
            }

            ChatView { id: chat; Layout.fillWidth: true; Layout.fillHeight: true }

            // 지금 무엇을 기다리는지 한 줄(G2): AI가 생각하는 중 / 도구 실행 중(이름) / 승인을 기다리는 중 / AI 응답을 기다리는 중 · 1분 12초째
            Item {
                objectName: "activityLine"
                Layout.fillWidth: true; Layout.preferredHeight: visible ? 24 : 0
                visible: controller.busy && controller.activity.length > 0
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 24; anchors.rightMargin: 24; spacing: 8
                    Icon { name: "spinner"; spin: parent.visible; size: 14; weight: 2.2
                           color: controller.activity.indexOf("AI 응답을 기다리는 중") === 0 ? Theme.warn : Theme.accent }
                    Text { textFormat: Text.PlainText; objectName: "activityText"; Layout.fillWidth: true; elide: Text.ElideRight
                           text: controller.activity
                           color: controller.activity.indexOf("AI 응답을 기다리는 중") === 0 ? Theme.warn : Theme.sub
                           font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                }
            }

            WindowBar { id: winBar; objectName: "winBar"; Layout.fillWidth: true; onAddRequested: controller.addWindowDialog(); onLeaveRequested: inputBar.focusInput() }

            InputBar { id: inputBar; Layout.fillWidth: true }

            // 아래 상태 줄
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 26; color: Theme.side
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 20
                    Text { textFormat: Text.PlainText; text: controller.settingsMap.model + " · " + controller.settingsMap.effort
                                 + (controller.statusText.length > 0 ? "   |   " + controller.statusText : "")
                           color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                    Item { Layout.fillWidth: true }
                    Text { textFormat: Text.PlainText; text: controller.hotkeyText; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                }
            }
        }

        Rectangle { visible: controller.panelOpen && !win.compact; Layout.preferredWidth: 1; Layout.fillHeight: true; color: Theme.border }
        RightPanel { visible: controller.panelOpen && !win.compact; Layout.preferredWidth: 300; Layout.fillHeight: true; onAddWindow: controller.addWindowDialog() }
    }

    // 파일 끌어다 놓기
    DropArea {
        anchors.fill: parent
        onEntered: (d) => { d.accepted = d.hasUrls }
        onDropped: (d) => { if (d.hasUrls) controller.addFiles(d.urls) }
        Rectangle { visible: parent.containsDrag; anchors.fill: parent; color: Qt.alpha(Theme.accent, 0.12); border.color: Theme.accent; border.width: 3
                    Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "여기에 놓으면 첨부됩니다"; color: Theme.accent; font.pixelSize: 22; font.bold: true } }
    }

    SettingsDialog { id: settings; objectName: "settingsDlg" }
    WebOpenDialog { id: webDlg; objectName: "webDlg" }
    Connections { target: controller; function onWebOpenRequested() { webDlg.open() } }
    WindowPickerDialog { id: winPickDlg; objectName: "winPickDlg"; appWindow: win }
    Connections { target: controller; function onWindowPickerRequested() { winPickDlg.open() } }
    SetupWizard { id: wizDlg; objectName: "wizardDlg" }
    BrowserGuideDialog { id: guideDlg; objectName: "guideDlg" }
    Connections { target: controller; function onBrowserGuideRequested(kind, hwnd, cls, title) { webDlg.close(); guideDlg.openFor(kind, hwnd, cls, title) } }
    RulesDialog { id: rulesDlg; objectName: "rulesDlg"; onGuideRequested: { rulesDlg.close(); progGuideDlg.openFor("") } }
    GuideDialog { id: progGuideDlg; objectName: "progGuideDlg" }
    WindowInfoDialog { id: winInfoDlg; objectName: "winInfoDlg"; onGuideRequested: (app) => progGuideDlg.openFor(app) }
    Connections { target: controller
                  function onGuideRequested(app) { progGuideDlg.openFor(app) }
                  function onWindowInfoReady(info) { winInfoDlg.show(info) } }
    // 답변 아래 "규칙으로 저장": 규칙 사전을 열고 메모에 답변 앞부분을 미리 넣어 준다(사용자가 고쳐서 저장)
    function addRuleFromAnswer(text) {
        var t = (text || "").trim().replace(/\s+/g, " ")
        rulesDlg.prefillNote = t.length > 300 ? t.substring(0, 300) : t
        rulesDlg.open()
    }
    MapEditorDialog { id: mapEditor; objectName: "mapEditor" }
    PreviewPopup { id: preview }
    EditBackupDialog { id: backupDlg; objectName: "editBackupDlg" }   // 요청 끝 줄의 "편집 전 백업 [보기]"(4차 F9)
    Connections { target: controller; function onEditBackupReady(m) { backupDlg.show(m) } }

    Dialog {
        id: linkDlg
        property string url: ""
        modal: true; anchors.centerIn: parent
        width: 440
        title: "링크 열기"
        standardButtons: Dialog.Open | Dialog.Cancel
        onAccepted: controller.openLink(url)
        contentItem: Text { textFormat: Text.PlainText; text: "다음 주소를 기본 브라우저로 엽니다:\n" + linkDlg.url; wrapMode: Text.WrapAnywhere
                            color: Theme.text; padding: 12; font.family: Theme.fontFamily }
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    }

    // 알림(토스트)
    Rectangle {
        id: toast
        opacity: 0
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 90 }
        width: Math.min(parent.width - 80, toastText.implicitWidth + 36); height: toastText.implicitHeight + 20
        radius: Theme.radius + 2; color: Theme.toastBg
        Behavior on opacity { NumberAnimation { duration: 200 } }
        Text { textFormat: Text.PlainText; id: toastText; anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 36)
               wrapMode: Text.Wrap; color: "white"; font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
        Timer { id: toastTimer; interval: 3500; onTriggered: toast.opacity = 0 }
    }

    Component.onCompleted: {
        // 툴팁 글도 글자 그대로 그린다(창 제목·AI가 준 이름이 태그로 해석되지 않게, 5차 G1)
        var tip = inputBar.ToolTip.toolTip  // QML이 만든 항목으로 불러야 공용 툴팁이 만들어진다
        if (tip && tip.contentItem) tip.contentItem.textFormat = Text.PlainText
        inputBar.focusInput()
    }
}
