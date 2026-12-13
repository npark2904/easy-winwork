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
        Text { text: "처음 설정"; Layout.margins: 16; Layout.bottomMargin: 0; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }
        RowLayout {  // 단계 표시
            Layout.leftMargin: 16; Layout.rightMargin: 16; spacing: 6
            Repeater {
                model: dlg.stepList
                RowLayout {
                    spacing: 6
                    Rectangle {
                        width: 22; height: 22; radius: 11
                        color: modelData.current ? Theme.accent : (modelData.state === "done" ? Theme.accentWeak : Theme.toolBg)
                        Text { anchors.centerIn: parent; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                               text: modelData.state === "done" ? "✓" : (modelData.state === "skipped" ? "–" : (index + 1))
                               color: modelData.current ? Theme.accentInk : Theme.text }
                    }
                    Text { text: modelData.title; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                           color: modelData.current ? Theme.text : Theme.sub; font.bold: modelData.current }
                    Rectangle { visible: index < dlg.stepList.length - 1; width: 16; height: 1; color: Theme.border }
                }
            }
        }
    }

    contentItem: ScrollView {
        id: sv
        clip: true; contentWidth: availableWidth
        ColumnLayout {
            width: sv.availableWidth
            spacing: 12

            Text { objectName: "wizStepTitle"; text: dlg.stepList.length > wizard.index ? dlg.stepList[wizard.index].title : ""
                   font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily; Layout.topMargin: 8 }
            Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.family: Theme.fontFamily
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
                        MouseArea { anchors.fill: parent; onClicked: wizard.chooseProvider(modelData.id) }
                        ColumnLayout {
                            id: pr; anchors.fill: parent; anchors.margins: 10; spacing: 2
                            Text { text: modelData.name; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
                            Text { text: modelData.detail; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                                   Layout.fillWidth: true; wrapMode: Text.Wrap }
                        }
                    }
                }
                // AI 연결 프로그램(CLI) 설치: 없을 때만 보인다(N7)
                ColumnLayout {
                    objectName: "wizCliBox"; visible: wizard.cliState !== "found" && wizard.cliState !== "checking"
                    Layout.fillWidth: true; spacing: 6
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        Text { objectName: "wizCliText"; text: wizard.cliText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily
                               color: wizard.cliState === "error" ? Theme.warn : Theme.text }
                        AppButton { objectName: "wizCliInstall"; visible: wizard.cliState !== "installing"
                                    text: wizard.cliState === "error" ? "다시 시도" : "설치"; primary: true
                                    onClicked: wizard.installCli() }
                        AppButton { objectName: "wizCliCancel"; visible: wizard.cliState === "installing"; text: "취소"
                                    onClicked: wizard.cancelInstall() }
                    }
                    Rectangle {
                        visible: wizard.cliState === "installing"; Layout.fillWidth: true; implicitHeight: 6; radius: 3; color: Theme.border
                        Rectangle { height: parent.height; radius: 3; color: Theme.accent
                                    width: wizard.cliProgress < 0 ? parent.width * 0.15 : parent.width * wizard.cliProgress }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true; spacing: 10
                    visible: wizard.cliState === "found" || wizard.cliState === "checking"
                    Text { objectName: "wizAuthText"; text: controller.authText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily
                           color: controller.authOk ? Theme.ok : Theme.warn }
                    AppButton { objectName: "wizLogin"; text: controller.authOk ? "다시 로그인" : "로그인"; primary: !controller.authOk
                                onClicked: controller.login() }
                }
                Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                       text: "로그인을 누르면 브라우저가 열립니다. 로그인을 마치면 이 화면이 저절로 다음으로 넘어갑니다." }
            }

            // ---- 2. 대화 학습 사용 끄기 권장
            ColumnLayout {
                visible: dlg.cur === "privacy"; Layout.fillWidth: true; spacing: 10
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: pv.implicitHeight + 20; radius: Theme.radius; color: Theme.toolBg
                    ColumnLayout {
                        id: pv; anchors.fill: parent; anchors.margins: 10; spacing: 6
                        Text { objectName: "wizPrivacyName"; text: wizard.privacy.provider; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
                        Text { text: wizard.privacy.text; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text; font.family: Theme.fontFamily }
                        Text { text: wizard.privacy.commercial; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall
                               font.family: Theme.fontFamily }
                        Text { text: wizard.privacy.note; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall
                               font.family: Theme.fontFamily }
                    }
                }
                RowLayout {
                    spacing: 8
                    AppButton { objectName: "wizPrivacyOpen"; text: wizard.privacy.button; primary: true; onClicked: wizard.openPrivacyLink() }
                    AppButton { visible: wizard.privacy.doc_url !== ""; text: "공식 도움말"; onClicked: wizard.openPrivacyDoc() }
                }
                Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                       text: "앱은 계정 설정을 대신 바꾸지 않고 링크만 엽니다. 설정을 마쳤으면 아래 단추를 눌러 주세요(앱이 직접 확인할 수는 없습니다)." }
                AppButton { objectName: "wizAck"; text: wizard.trainingAcked ? "✓ 확인했습니다" : "확인했습니다"; enabled: !wizard.trainingAcked
                            onClicked: wizard.ackTraining() }
            }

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
                        Text { text: modelData.title; Layout.preferredWidth: 180; color: Theme.text; font.family: Theme.fontFamily }
                        Text { text: (modelData.state === "done" ? "✓ " : "") + modelData.text; font.family: Theme.fontFamily
                               color: modelData.state === "done" ? Theme.ok : Theme.warn }
                    }
                }
                Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.family: Theme.fontFamily; Layout.topMargin: 6
                       text: "건너뛴 설정은 왼쪽 아래 설정 → 처음 설정에서 언제든 다시 할 수 있습니다." }
            }
        }
    }

    footer: RowLayout {
        spacing: 8
        Item { width: 8 }
        AppButton { objectName: "wizBack"; text: "이전"; visible: wizard.index > 0 && dlg.cur !== "finish"; onClicked: wizard.back() }
        Item { Layout.fillWidth: true }
        AppButton { objectName: "wizSkip"; text: "나중에"; visible: dlg.cur !== "finish"; onClicked: wizard.skip() }
        AppButton { objectName: "wizNext"; text: dlg.cur === "finish" ? "시작하기" : "다음"; primary: true
                    enabled: dlg.cur === "finish" || dlg.curDone; onClicked: wizard.next() }
        Item { width: 8 }
    }
}
