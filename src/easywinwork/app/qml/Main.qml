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

    Binding { target: Theme; property: "name"; value: controller.settingsMap.theme || "quiet" }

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

    function confirmLink(url) { linkDlg.url = url; linkDlg.open() }
    function showPreview(m) { preview.show(m) }

    Connections {
        target: controller
        function onToast(msg) { toastText.text = msg; toast.opacity = 1; toastTimer.restart() }
        function onScrollToEnd() { chat.follow() }
        function onPreviewReady(m) { preview.show(m) }
    }

    Shortcut { sequence: "Ctrl+N"; onActivated: controller.newChat() }
    Shortcut { sequence: "Ctrl+."; onActivated: if (controller.busy) controller.stop() }
    Shortcut { sequence: "Ctrl+,"; onActivated: settings.open() }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        Sidebar { Layout.preferredWidth: 230; Layout.fillHeight: true; onOpenSettings: settings.open(); onOpenRules: rulesDlg.open(); onOpenMapEditor: learn.openEditor() }
        Rectangle { Layout.preferredWidth: 1; Layout.fillHeight: true; color: Theme.border }

        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            spacing: 0

            // 위쪽 줄
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 52
                color: Theme.panel
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 12; spacing: 10
                    Text { text: controller.conversationTitle; elide: Text.ElideRight; Layout.maximumWidth: 320
                           color: Theme.text; font.bold: true; font.pixelSize: Theme.fsTitle; font.family: Theme.fontFamily }
                    Item { Layout.fillWidth: true }
                    AppButton { text: "웹 열기"; iconName: "globe"; plain: true; onClicked: webDlg.open() }
                    AppButton { text: "중지"; iconName: "stop"; danger: true; visible: controller.busy; onClicked: controller.stop() }
                    AppButton { iconName: "panel"; iconSize: 18; plain: true; onClicked: controller.togglePanel()
                                ToolTip.visible: hovered; ToolTip.text: controller.panelOpen ? "오른쪽 패널 닫기" : "오른쪽 패널 열기" }
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
            }

            ChatView { id: chat; Layout.fillWidth: true; Layout.fillHeight: true }

            WindowBar { id: winBar; objectName: "winBar"; Layout.fillWidth: true; onAddRequested: winPopup.open() }

            InputBar { id: inputBar; Layout.fillWidth: true }

            // 아래 상태 줄
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 26; color: Theme.side
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 20
                    Text { text: controller.settingsMap.model + " · " + controller.settingsMap.effort
                                 + (controller.statusText.length > 0 ? "   |   " + controller.statusText : "")
                           color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                    Item { Layout.fillWidth: true }
                    Text { text: controller.hotkeyText; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                }
            }
        }

        Rectangle { visible: controller.panelOpen; Layout.preferredWidth: 1; Layout.fillHeight: true; color: Theme.border }
        RightPanel { visible: controller.panelOpen; Layout.preferredWidth: 300; Layout.fillHeight: true; onAddWindow: winPopup.open() }
    }

    // 파일 끌어다 놓기
    DropArea {
        anchors.fill: parent
        onEntered: (d) => { d.accepted = d.hasUrls }
        onDropped: (d) => { if (d.hasUrls) controller.addFiles(d.urls) }
        Rectangle { visible: parent.containsDrag; anchors.fill: parent; color: Qt.alpha(Theme.accent, 0.12); border.color: Theme.accent; border.width: 3
                    Text { anchors.centerIn: parent; text: "여기에 놓으면 첨부됩니다"; color: Theme.accent; font.pixelSize: 22; font.bold: true } }
    }

    SettingsDialog { id: settings; objectName: "settingsDlg" }
    WebOpenDialog { id: webDlg; objectName: "webDlg" }
    WindowPopup { id: winPopup; objectName: "winPopup"; onOpenWeb: webDlg.open() }
    RulesDialog { id: rulesDlg; objectName: "rulesDlg" }
    MapEditorDialog { id: mapEditor; objectName: "mapEditor" }
    PreviewPopup { id: preview }

    Dialog {
        id: linkDlg
        property string url: ""
        modal: true; anchors.centerIn: parent
        width: 440
        title: "링크 열기"
        standardButtons: Dialog.Open | Dialog.Cancel
        onAccepted: controller.openLink(url)
        contentItem: Text { text: "다음 주소를 기본 브라우저로 엽니다:\n" + linkDlg.url; wrapMode: Text.WrapAnywhere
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
        Text { id: toastText; anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 36)
               wrapMode: Text.Wrap; color: "white"; font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
        Timer { id: toastTimer; interval: 3500; onTriggered: toast.opacity = 0 }
    }

    Component.onCompleted: inputBar.focusInput()
}
