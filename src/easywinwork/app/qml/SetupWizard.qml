import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 첫 실행 설정 마법사: AI 연결 → 대화 학습 끄기 권장 → 브라우저 연결 → 마침. 단계 목록은 app/wizard.py(STEPS)에 있고,
// 새 단계는 거기에 한 줄 + 이 파일에 그 단계의 화면 한 블록을 더하면 된다. 모든 단계에 '나중에'가 있고 닫아도 앱은 쓸 수 있다.
Dialog {
    id: dlg
    modal: true
    closePolicy: Popup.NoAutoClose
    anchors.centerIn: parent
    width: Math.min(680, parent.width - 40)
    height: Math.min(parent.height - 40, 640)
    standardButtons: Dialog.NoButton
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    readonly property string cur: wizard.current
    readonly property var stepList: wizard.steps
    readonly property bool curDone: stepList.length > wizard.index && stepList[wizard.index].state === "done"

    Connections {
        target: wizard
        function onOpenChanged() { if (wizard.isOpen) dlg.open(); else dlg.close() }
    }
    onClosed: if (wizard.isOpen) wizard.close()

    header: ColumnLayout {
        spacing: 8
        Text { textFormat: Text.PlainText; text: "처음 설정"; Layout.margins: 16; Layout.bottomMargin: 0; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }
        RowLayout {  // 단계 표시
            Layout.leftMargin: 16; Layout.rightMargin: 16; spacing: 6
            Repeater {
                model: dlg.stepList
                RowLayout {
                    spacing: 6
                    Rectangle {
                        width: 22; height: 22; radius: 11
                        color: modelData.current ? Theme.accent : (modelData.state === "done" ? Theme.accentWeak : Theme.toolBg)
                        Text { textFormat: Text.PlainText; anchors.centerIn: parent; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                               text: modelData.state === "done" ? "✓" : (modelData.state === "skipped" ? "–" : (index + 1))
                               color: modelData.current ? Theme.accentInk : Theme.text }
                    }
                    Text { textFormat: Text.PlainText; text: modelData.title; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                           color: modelData.current ? Theme.text : Theme.sub; font.bold: modelData.current }
                    Rectangle { visible: index < dlg.stepList.length - 1; width: 16; height: 1; color: Theme.border }
                }
            }
        }
    }

    contentItem: AppScroll {
        id: sv
        ColumnLayout {
            width: sv.availableWidth
            spacing: 12

            Text { textFormat: Text.PlainText; objectName: "wizStepTitle"; text: dlg.stepList.length > wizard.index ? dlg.stepList[wizard.index].title : ""
                   font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily; Layout.topMargin: 8 }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.family: Theme.fontFamily
                   text: dlg.stepList.length > wizard.index ? dlg.stepList[wizard.index].why : "" }

            // ---- 1. AI 연결
            ColumnLayout {
                visible: dlg.cur === "ai"; Layout.fillWidth: true; spacing: 10
                Repeater {
                    model: wizard.providers
                    Rectangle {
                        Layout.fillWidth: true; implicitHeight: pr.implicitHeight + 20; radius: Theme.radius
                        color: wizard.provider === modelData.id ? Theme.accentWeak : Theme.panel
                        border.color: wizard.provider === modelData.id ? Theme.accent : Theme.border
                        MouseArea { anchors.fill: parent; onClicked: wizard.chooseProvider(modelData.id)
                                    Accessible.role: Accessible.RadioButton; Accessible.name: "AI 선택: " + modelData.name
                                    Accessible.checked: wizard.provider === modelData.id
                                    Accessible.onPressAction: wizard.chooseProvider(modelData.id) }
                        ColumnLayout {
                            id: pr; anchors.fill: parent; anchors.margins: 10; spacing: 2
                            Text { textFormat: Text.PlainText; text: modelData.name; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
                            Text { textFormat: Text.PlainText; text: modelData.detail; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                                   Layout.fillWidth: true; wrapMode: Text.Wrap }
                        }
                    }
                }
                CliBox { prefix: "wiz"; Layout.fillWidth: true }   // 설치(없을 때만)·로그인
                Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                       text: "로그인을 누르면 브라우저가 열립니다. 로그인을 마치면 '다음' 단추가 켜집니다." }
            }

            // ---- 2. 대화 학습 사용 끄기 권장
            PrivacyBox { prefix: "wiz"; visible: dlg.cur === "privacy"; Layout.fillWidth: true }

            // ---- 3. 브라우저 연결(설정 안내 부품을 그대로 쓴다)
            BrowserGuide {
                objectName: "wizBrowser"
                visible: dlg.cur === "browser"; Layout.fillWidth: true
                showActions: false; active: dlg.visible && dlg.cur === "browser"
            }

            // ---- 4. 마침
            ColumnLayout {
                visible: dlg.cur === "finish"; Layout.fillWidth: true; spacing: 6
                Repeater {
                    model: wizard.settingsRows
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        Text { textFormat: Text.PlainText; text: modelData.title; Layout.preferredWidth: 180; color: Theme.text; font.family: Theme.fontFamily }
                        Text { textFormat: Text.PlainText; text: (modelData.state === "done" ? "✓ " : "") + modelData.text; font.family: Theme.fontFamily
                               color: modelData.state === "done" ? Theme.ok : Theme.warn }
                    }
                }
                Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.family: Theme.fontFamily; Layout.topMargin: 6
                       text: "건너뛴 설정은 왼쪽 아래 설정 → 처음 설정에서 언제든 다시 할 수 있습니다." }
            }
        }
    }

    footer: Item {
        implicitHeight: 62
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 16; anchors.topMargin: 10; anchors.bottomMargin: 14
            spacing: 8
            AppButton { objectName: "wizBack"; text: "이전"; visible: wizard.index > 0 && dlg.cur !== "finish"; onClicked: wizard.back() }
            Item { Layout.fillWidth: true }
            AppButton { objectName: "wizSkip"; text: "나중에"; visible: dlg.cur !== "finish"; onClicked: wizard.skip() }
            AppButton { objectName: "wizNext"; text: dlg.cur === "finish" ? "시작하기" : "다음"; primary: true
                        enabled: dlg.cur === "finish" || dlg.curDone || (dlg.cur === "privacy" && wizard.privacy.corporate); onClicked: wizard.next() }
        }
    }
}
