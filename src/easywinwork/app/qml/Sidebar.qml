import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: root
    color: Theme.side
    signal openSettings()
    signal openRules()
    signal openMapEditor()
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 12; spacing: 10
        AppButton { Layout.fillWidth: true; text: "새 대화"; iconName: "plus"; primary: true; onClicked: controller.newChat()
                    ToolTip.visible: hovered; ToolTip.delay: 600
                    ToolTip.text: "화면의 대화를 비우고 AI의 기억도 비웁니다(입력창에 /clear를 쳐도 같음). 지금 대화는 아래 목록에 남습니다." }
        Text { textFormat: Text.PlainText; text: "이전 대화"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily; Layout.topMargin: 4; leftPadding: 4 }
        AppTextField { id: convSearch; objectName: "convSearch"; Layout.fillWidth: true; placeholderText: "대화 검색"; font.family: Theme.fontFamily
                       visible: controller.settingsMap.history_enabled
                       onTextChanged: controller.searchConversations(text)
                       Accessible.name: "이전 대화 검색" }
        ListView {
            id: lv
            Layout.fillWidth: true; Layout.fillHeight: true
            model: convModel; clip: true; spacing: 2; rightMargin: 8
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                width: lv.width - lv.rightMargin; height: 50; radius: Theme.radius
                Accessible.role: Accessible.ListItem
                Accessible.name: title + (pinned ? " (고정됨)" : "") + ", " + updated
                color: active ? Theme.hover : (m.containsMouse ? Theme.hover : "transparent")
                Rectangle { visible: active; width: 3; height: 22; radius: 1.5; color: Theme.accent; x: 0; anchors.verticalCenter: parent.verticalCenter }
                MouseArea { id: m; anchors.fill: parent; hoverEnabled: true; onClicked: controller.openConversation(id) }
                Column {
                    anchors { left: parent.left; right: acts.left; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 2 }
                    Text { textFormat: Text.PlainText; width: parent.width; text: title; elide: Text.ElideRight; maximumLineCount: 1; color: Theme.text
                           font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
                    Text { textFormat: Text.PlainText; text: updated; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                }
                Row {   // 핀·삭제: 같은 크기의 자리 두 개라 줄이 맞는다(안 보여도 자리는 남는다)
                    id: acts
                    anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter }
                    Item {
                        width: 26; height: 26
                        Icon { objectName: "pinIcon"; visible: pinned || m.containsMouse || delArea.containsMouse || pinArea.containsMouse
                               anchors.centerIn: parent; name: "pushpin"; size: 16; color: pinned ? Theme.accent : (pinArea.containsMouse ? Theme.text : Theme.sub) }
                        MouseArea { id: pinArea; anchors.fill: parent; hoverEnabled: true; enabled: pinned || m.containsMouse || delArea.containsMouse || containsMouse
                                    cursorShape: Qt.PointingHandCursor; onClicked: controller.togglePin(id)
                                    Accessible.role: Accessible.Button; Accessible.name: (pinned ? "고정 해제: " : "맨 위에 고정: ") + title
                                    Accessible.onPressAction: controller.togglePin(id) }
                    }
                    Item {
                        width: 26; height: 26
                        Icon { visible: m.containsMouse || delArea.containsMouse || pinArea.containsMouse
                               anchors.centerIn: parent; name: "trash"; size: 16; color: delArea.containsMouse ? Theme.danger : Theme.sub }
                        MouseArea { id: delArea; anchors.fill: parent; hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor; onClicked: controller.deleteConversation(id)
                                    Accessible.role: Accessible.Button; Accessible.name: "대화 삭제: " + title
                                    Accessible.onPressAction: controller.deleteConversation(id) }
                    }
                }
            }
            Text { textFormat: Text.PlainText; visible: lv.count === 0; anchors.centerIn: parent; width: parent.width - 20
                   horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                   text: !controller.settingsMap.history_enabled ? "대화 기록 저장이 꺼져 있습니다." : (convSearch.text !== "" ? "찾는 대화가 없습니다." : "저장된 대화가 없습니다.")
                   color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
        }
        AppButton { Layout.fillWidth: true; text: "화면 지도 편집"; alignLeft: true; iconName: "map"; plain: true; enabled: controller.targetTitle !== ""; onClicked: root.openMapEditor() }
        AppButton { Layout.fillWidth: true; text: "규칙 사전"; alignLeft: true; iconName: "book"; plain: true; onClicked: root.openRules() }
        AppButton { Layout.fillWidth: true; text: "설정"; alignLeft: true; iconName: "sliders"; plain: true; onClicked: root.openSettings() }
    }
}
