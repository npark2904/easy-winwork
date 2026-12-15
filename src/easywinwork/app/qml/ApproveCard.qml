import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root
    property string cardId: ""
    property string state: "active"
    property string summary: ""
    property var payload: ({})
    readonly property bool active: state === "active"
    property int remain: 0
    readonly property string kind: payload.reject || "action"   // 거절 선택지: action | plan | rule
    property bool fixing: false
    function focusReject() { (root.kind === "rule" ? reject : fix).forceActiveFocus() }   // Enter가 승인이 되지 않게
    readonly property string targetName: {   // "대상: X" 줄은 칩으로 보인다
        var ls = payload.lines || []
        for (var i = 0; i < ls.length; i++) if (ls[i].indexOf("대상: ") === 0) return ls[i].substring(4)
        return ""
    }
    readonly property var bodyLines: (payload.lines || []).filter(function (l) { return l.indexOf("대상: ") !== 0 })
    // 코드 줄(4칸 들여쓰기)은 따로 모아 높이를 제한한 안쪽 스크롤 상자에 보인다(F12). 앞뒤 설명 줄은 상자 밖.
    function isCode(l) { return l.indexOf("    ") === 0 }
    readonly property int codeFirst: { for (var i = 0; i < bodyLines.length; i++) if (isCode(bodyLines[i])) return i; return -1 }
    readonly property int codeLast: { for (var i = bodyLines.length - 1; i >= 0; i--) if (isCode(bodyLines[i])) return i; return -1 }
    // 코드 바로 앞의 소개 줄("코드:", "아래 코드를 실행합니다:")은 요약이 있으면 코드와 함께 접는다
    readonly property bool introAtCode: hasChanges && codeFirst > 0 && /[:：]\s*$/.test(bodyLines[codeFirst - 1])
    readonly property var linesBefore: codeFirst < 0 ? bodyLines : bodyLines.slice(0, introAtCode ? codeFirst - 1 : codeFirst)
    readonly property string codeIntro: introAtCode ? bodyLines[codeFirst - 1] : ""
    readonly property var linesAfter: codeFirst < 0 ? [] : bodyLines.slice(codeLast + 1)
    readonly property string codeText: codeFirst < 0 ? "" : bodyLines.slice(codeFirst, codeLast + 1).map(function (l) { return l.substring(4) }).join("\n")
    // F13: '바뀌는 것' 목록이 있으면 코드는 접어 둔다. 요약에 빠진 동작(warn)이 있으면 펼쳐 둔다
    readonly property bool hasChanges: !!(payload.changes && payload.changes.summary)
    property bool codeOpen: !hasChanges || ((payload.changes || {}).warn || []).length > 0
    implicitHeight: card.height
    onActiveChanged: if (active) { root.focusReject() }
    Component.onCompleted: if (active) root.focusReject()
    Timer {
        interval: 1000; repeat: true; running: root.active && !!root.payload.expires_at; triggeredOnStart: true
        onTriggered: root.remain = Math.max(0, Math.floor(root.payload.expires_at - Date.now() / 1000))
    }
    Card {
        id: card
        width: root.width
        height: col.implicitHeight + 28
        tint: Theme.panel
        edge: root.active ? Theme.accent : Theme.border
        edgeWidth: root.active ? 2 : 1
        ColumnLayout {
            id: col
            x: 16; y: 14; width: card.width - 32; spacing: 10
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                Icon { name: "shield"; size: 18; color: Theme.accent }
                Text { textFormat: Text.PlainText; text: "확인해 주세요"; color: Theme.accent; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
                Item { Layout.fillWidth: true }
                Text { textFormat: Text.PlainText; visible: root.active && root.remain > 0
                       text: "남은 시간 " + Math.floor(root.remain / 60) + ":" + ("0" + root.remain % 60).slice(-2)
                       color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            }
            Text { textFormat: Text.PlainText; objectName: "approveTitle"; Layout.fillWidth: true; text: root.payload.title || ""; wrapMode: Text.Wrap; font.bold: true
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsTitle }
            RowLayout {   // 어느 프로그램·창인지 칩으로
                visible: root.targetName !== ""; Layout.fillWidth: true; spacing: 8
                Rectangle {
                    objectName: "approveTarget"
                    radius: 13; height: 26; color: Theme.accentWeak; border.color: Theme.accent
                    Layout.preferredWidth: Math.min(chipRow.implicitWidth + 20, col.width - 90)
                    RowLayout { id: chipRow; anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 5
                        Icon { name: "window"; size: 13; color: Theme.accent }
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; elide: Text.ElideRight; text: root.targetName; color: Theme.text; font.bold: true
                               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 } }
                }
                AppButton { text: "창 보기"; plain: true; visible: root.active; font.pixelSize: Theme.fsSmall
                            topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                            onClicked: controller.showWindow(root.targetName) }
                Item { Layout.fillWidth: true }
            }
            Column {
                Layout.fillWidth: true; spacing: 3; visible: root.linesBefore.length > 0
                Repeater {
                    model: root.linesBefore
                    ApproveLine { width: col.width; line: modelData }
                }
            }
            ApproveChanges {
                objectName: "approveChanges"
                visible: root.hasChanges
                Layout.fillWidth: true
                changes: root.payload.changes || ({})
            }
            AppButton {
                objectName: "approveCodeToggle"
                visible: root.hasChanges && root.codeText !== ""
                plain: true; font.pixelSize: Theme.fsSmall
                topPadding: 3; bottomPadding: 3; leftPadding: 8; rightPadding: 8
                text: root.codeOpen ? "코드 접기" : "코드 보기 (" + root.codeText.split("\n").length + "줄)"
                onClicked: root.codeOpen = !root.codeOpen
            }
            ApproveLine { visible: root.codeIntro !== "" && root.codeOpen; Layout.fillWidth: true; line: root.codeIntro }
            Rectangle {   // 코드: 높이 제한 + 안쪽 스크롤(고정폭 글꼴)
                objectName: "approveCode"
                visible: root.codeText !== "" && root.codeOpen
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(codeBody.implicitHeight + 16, 220)
                radius: Theme.radius; color: Theme.codeBg; border.color: Theme.border; clip: true
                Flickable {
                    id: codeFlick
                    objectName: "approveCodeFlick"
                    anchors.fill: parent; anchors.margins: 8
                    contentWidth: width; contentHeight: codeBody.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds; clip: true
                    ScrollBar.vertical: ScrollBar { policy: codeFlick.contentHeight > codeFlick.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded }
                    TextEdit {
                        id: codeBody
                        width: codeFlick.width - 12
                        text: root.codeText
                        readOnly: true; selectByMouse: true
                        wrapMode: TextEdit.WrapAnywhere
                        color: Theme.text
                        selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
                        font.family: Theme.monoFamily; font.pixelSize: Theme.fsSmall
                    }
                }
            }
            Column {
                Layout.fillWidth: true; spacing: 3; visible: root.linesAfter.length > 0
                Repeater {
                    model: root.linesAfter
                    ApproveLine { width: col.width; line: modelData }
                }
            }
            RowLayout {   // '고쳐서 다시'를 고른 뒤에만: 무엇을 고칠지(선택)
                visible: root.active && root.fixing; spacing: 8; Layout.fillWidth: true
                AppTextField {
                    id: why; objectName: "approveWhy"
                    Layout.fillWidth: true
                    placeholderText: "무엇을 고칠까요? (비워 두면 AI가 물어봅니다)"
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                    onAccepted: controller.decide(root.cardId, false, why.text, "fix")
                }
                AppButton { objectName: "approveSendFix"; text: "보내기"; onClicked: controller.decide(root.cardId, false, why.text, "fix") }
            }
            Flow {
                visible: root.active; spacing: 8; Layout.fillWidth: true
                AppButton { id: reject; objectName: "approveNo"; visible: root.kind === "rule"; text: "안 함"
                            onClicked: controller.decide(root.cardId, false, "", "") }
                AppButton { id: fix; objectName: "approveFix"; visible: root.kind !== "rule"; text: "고쳐서 다시"
                            onClicked: { root.fixing = true; why.forceActiveFocus() } }
                AppButton { objectName: "approveSkip"; visible: root.kind === "action"; text: "이 동작만 건너뛰기"
                            onClicked: controller.decide(root.cardId, false, "", "skip") }
                AppButton { objectName: "approveStop"; visible: root.kind !== "rule"; text: "작업 중단"
                            onClicked: controller.decide(root.cardId, false, "", "stop") }
                AppButton { objectName: "approveYes"; text: "승인"; primary: true; iconName: "check"; onClicked: controller.decide(root.cardId, true, "") }
            }
            Text { textFormat: Text.PlainText; visible: root.active && !controller.settingsMap.allow_real_input; Layout.fillWidth: true; wrapMode: Text.Wrap
                   color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily
                   text: "기다리는 동안 마우스·키보드는 계속 쓰셔도 됩니다" }
            Text {
                textFormat: Text.PlainText
                visible: !root.active
                text: (root.state === "answered" ? "✓ " : "– ") + (root.summary || (root.state === "cancelled" ? "취소됨" : "시간이 지나 만료됨"))
                color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
            }
        }
    }
}
