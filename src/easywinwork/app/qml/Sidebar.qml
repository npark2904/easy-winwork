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
        AppButton { Layout.fillWidth: true; text: "새 대화"; iconName: "plus"; primary: true; onClicked: controller.newChat() }
        Text { text: "이전 대화"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily; Layout.topMargin: 4; leftPadding: 4 }
        AppTextField { id: convSearch; objectName: "convSearch"; Layout.fillWidth: true; placeholderText: "대화 검색"; font.family: Theme.fontFamily
                       visible: controller.settingsMap.history_enabled
                       onTextChanged: controller.searchConversations(text)
                       Accessible.name: "이전 대화 검색" }
        ListView {
            id: lv
            Layout.fillWidth: true; Layout.fillHeight: true
            model: convModel; clip: true; spacing: 2
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                width: lv.width; height: 50; radius: Theme.radius
                Accessible.role: Accessible.ListItem
                Accessible.name: title + (pinned ? " (고정됨)" : "") + ", " + updated
                color: active ? Theme.hover : (m.containsMouse ? Theme.hover : "transparent")
                Rectangle { visible: active; width: 3; height: 22; radius: 1.5; color: Theme.accent; x: 0; anchors.verticalCenter: parent.verticalCenter }
                MouseArea { id: m; anchors.fill: parent; hoverEnabled: true; onClicked: controller.openConversation(id) }
                Column {
                    anchors { left: parent.left; right: pin.left; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 4 }
                    Text { width: parent.width; text: title; elide: Text.ElideRight; color: Theme.text
                           font.pixelSize: Theme.fs - 1; font.family: Theme.fontFamily }
                    Text { text: updated; color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                }
                Icon {
                    id: pin; objectName: "pinIcon"; visible: pinned || m.containsMouse || delArea.containsMouse || pinArea.containsMouse
                    anchors { right: del.left; verticalCenter: parent.verticalCenter; rightMargin: 8 }
                    name: "pushpin"; size: 15; color: pinned ? Theme.accent : (pinArea.containsMouse ? Theme.text : Theme.sub)
                    MouseArea { id: pinArea; anchors.fill: parent; anchors.margins: -5; hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor; onClicked: controller.togglePin(id) }
                }
                Icon {
                    id: del; visible: m.containsMouse || delArea.containsMouse
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 10 }
                    name: "trash"; size: 16; color: delArea.containsMouse ? Theme.danger : Theme.sub
                    MouseArea { id: delArea; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor; onClicked: controller.deleteConversation(id) }
                }
            }
            Text { visible: lv.count === 0; anchors.centerIn: parent; width: parent.width - 20
                   horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                   text: !controller.settingsMap.history_enabled ? "대화 기록 저장이 꺼져 있습니다." : (convSearch.text !== "" ? "찾는 대화가 없습니다." : "저장된 대화가 없습니다.")
                   color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
        }
        AppButton { Layout.fillWidth: true; text: "화면 지도 편집"; alignLeft: true; iconName: "map"; plain: true; enabled: controller.targetTitle !== ""; onClicked: root.openMapEditor() }
        AppButton { Layout.fillWidth: true; text: "규칙 사전"; alignLeft: true; iconName: "book"; plain: true; onClicked: root.openRules() }
        AppButton { Layout.fillWidth: true; text: "설정"; alignLeft: true; iconName: "sliders"; plain: true; onClicked: root.openSettings() }
    }
}
