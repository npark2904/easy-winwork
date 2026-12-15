import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 입력창 위의 "사용 중인 창" 줄: AI가 지금 쓸 수 있는 창만 칩으로 보인다. 칩을 누르면 조작/참조 전환·사용 끝.
Rectangle {
    id: root
    color: Theme.bg
    implicitHeight: flow.implicitHeight + 14
    signal addRequested()
    signal leaveRequested()   // 칩 줄에서 Esc: 입력창으로 돌아간다
    // Ctrl+Shift+W: 첫 칩(없으면 '창 추가')으로 키보드 포커스를 옮긴다. ←→ 이동, Enter 메뉴(조작·참조·사용 끝), Delete 사용 끝, Esc 입력창
    function focusChips() {
        var it = chips.itemAt(0)
        if (it) it.forceActiveFocus(); else addChip.forceActiveFocus()
    }

    Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: Theme.border }

    Menu {
        id: menu
        property string who: ""
        property string access: "write"
        property string mode: ""
        property string kind: ""
        MenuItem { objectName: "menuConnectWeb"; text: "    웹 모드로 연결하기"; visible: menu.mode === "screen"; height: visible ? implicitHeight : 0
                   onTriggered: controller.connectWeb(menu.who) }
        MenuItem { text: (menu.access === "write" ? "✔ " : "    ") + "조작 (입력·클릭 가능, 위험 동작은 승인)"; onTriggered: controller.setAccess(menu.who, "write") }
        MenuItem { text: (menu.access === "read" ? "✔ " : "    ") + "참조만 (읽기만, 바꾸지 못함)"; onTriggered: controller.setAccess(menu.who, "read") }
        MenuSeparator {}
        MenuItem { objectName: "menuInfo"; text: "    프로그램 정보 (조작 방식)"; onTriggered: controller.windowInfo(menu.who) }
        MenuItem { objectName: "menuGuide"; text: "    이 프로그램 가이드…"; visible: menu.kind !== "mapped"; height: visible ? implicitHeight : 0
                   onTriggered: controller.openGuide(menu.who) }
        MenuItem { text: "    이 창이 어디 있는지 보기"; onTriggered: controller.showWindow(menu.who) }
        MenuItem { text: "    이 창 사용 끝"; onTriggered: controller.releaseWindow(menu.who) }
    }

    Flow {
        id: flow
        x: 20; y: 7; width: root.width - 40; spacing: 6

        Text {
            textFormat: Text.PlainText
            height: 30; verticalAlignment: Text.AlignVCenter
            visible: useModel.count > 0 || controller.attaching.length > 0
            text: "사용 중인 창"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
        }
        Repeater {
            id: chips
            model: useModel
            Rectangle {
                objectName: "winChip"
                id: chip
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: label + ", " + (access === "read" ? "참조" : "조작") + (mode === "web" ? ", 웹 모드" : mode === "screen" ? ", 일반 모드" : "") + ". Enter로 메뉴, Delete로 사용 끝"
                Keys.onPressed: (e) => {
                    if (e.key === Qt.Key_Right) { var n = chips.itemAt(index + 1); (n ? n : addChip).forceActiveFocus(); e.accepted = true }
                    else if (e.key === Qt.Key_Left) { var p = chips.itemAt(index - 1); if (p) p.forceActiveFocus(); e.accepted = true }
                    else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { chip.openMenu(); e.accepted = true }
                    else if (e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) {
                        var nx = chips.itemAt(index + 1) || chips.itemAt(index - 1)
                        controller.releaseWindow(name); (nx ? nx : addChip).forceActiveFocus(); e.accepted = true
                    }
                    else if (e.key === Qt.Key_Escape) { root.leaveRequested(); e.accepted = true }
                }
                function openMenu() { menu.who = name; menu.access = access; menu.mode = mode; menu.kind = kind; menu.popup(chip, 0, chip.height) }
                height: 30; width: chipRow.implicitWidth + 20; radius: 15
                color: access === "read" ? Theme.toolBg : Theme.accentWeak
                border.color: access === "read" ? Theme.border : Theme.accent
                border.width: activeFocus ? 3 : 1
                RowLayout {
                    id: chipRow; anchors.centerIn: parent; spacing: 5
                    Rectangle { width: 7; height: 7; radius: 3.5; color: alive ? Theme.ok : Theme.sub }
                    Text { textFormat: Text.PlainText; text: label; color: Theme.text; font.bold: true; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily
                           elide: Text.ElideRight; Layout.maximumWidth: 280 }
                    Icon { name: access === "read" ? "eye" : "pointer"; size: 14; color: access === "read" ? Theme.sub : Theme.accent }
                    Text { textFormat: Text.PlainText; text: access === "read" ? "참조" : "조작"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                    Rectangle {   // 브라우저 창: 웹 모드(페이지 직접 조작)인지 일반 모드(화면·마우스)인지
                        objectName: "chipMode"
                        visible: mode !== ""
                        radius: 8; height: 18; implicitWidth: modeText.implicitWidth + 12
                        color: mode === "web" ? Theme.accent : Theme.warnBg
                        border.color: mode === "web" ? Theme.accent : Theme.warn
                        Text { textFormat: Text.PlainText; id: modeText; anchors.centerIn: parent; text: mode === "web" ? "웹 모드" : "일반 모드"
                               color: mode === "web" ? Theme.accentInk : Theme.text; font.bold: true
                               font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                    }
                    Rectangle {   // 화면을 보고 좌표로만 다루는 창(F18): 정확도가 낮다는 작은 표시
                        objectName: "chipVision"
                        visible: !!vision
                        radius: 8; height: 18; implicitWidth: visText.implicitWidth + 12
                        color: Theme.warnBg; border.color: Theme.warn
                        Text { textFormat: Text.PlainText; id: visText; anchors.centerIn: parent; text: "비전"; color: Theme.text; font.bold: true
                               font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                    }
                    Icon { name: "down"; size: 12; color: Theme.sub }
                }
                MouseArea {
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor; hoverEnabled: true
                    onClicked: chip.openMenu()
                    ToolTip.visible: containsMouse; ToolTip.delay: 500
                    ToolTip.text: title + "\nAI가 부르는 이름: " + name + "\n" + (access === "read" ? "참조 전용: AI가 읽기만 합니다" : "조작 가능: 입력·클릭은 하되 위험 동작은 승인을 받습니다")
                                  + (mode === "web" ? "\n웹 모드: 페이지를 직접 읽고 입력합니다(마우스·키보드를 쓰지 않음)"
                                     : mode === "screen" ? "\n일반 모드: 화면을 보고 조작해 정확도가 낮습니다. 눌러서 '웹 모드로 연결하기'" : "")
                                  + (vision ? "\n비전: 읽을 수 있는 컨트롤이 없어 화면을 보고 좌표로 누릅니다. 이유는 '프로그램 정보'" : "")
                }
            }
        }
        Repeater {   // 연결 중인 창: 뼈대(스켈레톤) 칩. 연결이 끝나면 진짜 칩으로 바뀐다(F14)
            model: controller.attaching
            Rectangle {
                objectName: "winChipLoading"
                height: 30; width: loadRow.implicitWidth + 20; radius: 15
                color: Theme.toolBg; border.color: Theme.border
                Accessible.role: Accessible.StaticText
                Accessible.name: modelData.title + " 추가 중"
                SequentialAnimation on opacity {
                    loops: Animation.Infinite; running: true
                    NumberAnimation { from: 1.0; to: 0.55; duration: 650 }
                    NumberAnimation { from: 0.55; to: 1.0; duration: 650 }
                }
                RowLayout {
                    id: loadRow; anchors.centerIn: parent; spacing: 6
                    Icon { name: "spinner"; spin: true; size: 13; color: Theme.sub }
                    Rectangle { width: Math.min(140, Math.max(60, loadText.implicitWidth)); height: 10; radius: 5; color: Theme.border
                                visible: loadText.text === "" }
                    Text { textFormat: Text.PlainText; id: loadText; text: modelData.title; color: Theme.sub; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily
                           elide: Text.ElideRight; Layout.maximumWidth: 220 }
                    Text { textFormat: Text.PlainText; text: "추가 중…"; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                }
            }
        }
        Rectangle {
            id: addChip
            objectName: "winAdd"
            activeFocusOnTab: true
            border.width: activeFocus ? 3 : 1
            Accessible.role: Accessible.Button
            Accessible.name: "창 추가"
            Keys.onPressed: (e) => {
                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { root.addRequested(); e.accepted = true }
                else if (e.key === Qt.Key_Left) { var p = chips.itemAt(chips.count - 1); if (p) p.forceActiveFocus(); e.accepted = true }
                else if (e.key === Qt.Key_Escape) { root.leaveRequested(); e.accepted = true }
            }
            height: 30; width: addRow.implicitWidth + 20; radius: 15
            color: addMouse.containsMouse ? Theme.hover : "transparent"
            border.color: Theme.line2
            RowLayout {
                id: addRow; anchors.centerIn: parent; spacing: 5
                Icon { name: "plus"; size: 14; color: Theme.accent; weight: 2.4 }
                Text { textFormat: Text.PlainText; text: "창 추가"; color: Theme.accent; font.bold: true; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                Text { textFormat: Text.PlainText; visible: useModel.count === 0 && controller.attaching.length === 0; text: "AI가 쓸 창을 고르세요 (입력창에서 @로도 가능)"
                       color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            }
            MouseArea { id: addMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.addRequested() }
        }
    }
}
