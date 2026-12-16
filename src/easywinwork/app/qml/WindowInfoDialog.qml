import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 창 칩 우클릭 '프로그램 정보'(4차 F18): 어떤 구조의 프로그램이고 이 앱이 어떻게 다루는지, 왜 그 방식인지.
Dialog {
    id: dlg
    title: "프로그램 정보"
    modal: true
    anchors.centerIn: parent
    width: Math.min(620, parent.width - 40)
    standardButtons: Dialog.NoButton
    property var info: ({})
    signal guideRequested(string app)
    function show(i) { info = i || ({}); open() }
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { textFormat: Text.PlainText; text: "프로그램 정보"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }

    contentItem: ColumnLayout {
        spacing: 10
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: dlg.info.title || ""; elide: Text.ElideRight; visible: text !== ""
               color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
        GridLayout {
            objectName: "infoRows"
            Layout.fillWidth: true; columns: 2; columnSpacing: 14; rowSpacing: 6
            Repeater {
                model: dlg.info.rows || []
                delegate: Text {
                    textFormat: Text.PlainText
                    Layout.row: index; Layout.column: 0
                    text: modelData[0]; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1
                }
            }
            Repeater {
                model: dlg.info.rows || []
                delegate: Text {
                    textFormat: Text.PlainText
                    objectName: "infoValue"
                    Layout.row: index; Layout.column: 1; Layout.fillWidth: true; wrapMode: Text.Wrap
                    text: modelData[1]; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs - 1
                    font.bold: modelData[0] === "조작 방식"
                }
            }
        }
        Rectangle {   // 비전으로만 다루는 창: 왜 그런지 먼저 보이게
            visible: !!dlg.info.visionOnly
            Layout.fillWidth: true; radius: Theme.radius; color: Theme.warnBg; border.color: Theme.warn
            implicitHeight: warnText.implicitHeight + 16
            Text { textFormat: Text.PlainText; id: warnText; x: 10; y: 8; width: parent.width - 20; wrapMode: Text.Wrap; color: Theme.text
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
                   text: "이 창은 읽을 수 있는 컨트롤이 없어 화면을 보고 좌표로 누릅니다. 느리고 틀릴 수 있습니다. 비슷해 보이는 다른 프로그램과 방식이 다르면 아래 이유(창 클래스·컨트롤 수)를 적어 알려 주세요." }
        }
        Text { textFormat: Text.PlainText; text: "이유"; visible: (dlg.info.reasons || []).length > 0; color: Theme.sub
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        Repeater {
            model: dlg.info.reasons || []
            delegate: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; text: "· " + modelData; color: Theme.text
                             font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        }
        Text { textFormat: Text.PlainText; visible: !!dlg.info.error; Layout.fillWidth: true; wrapMode: Text.Wrap; text: dlg.info.error || ""; color: Theme.danger
               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton { objectName: "infoForgetChannels"; text: "통로 기억 지우기"; visible: !!dlg.info.channels
                        onClicked: { controller.forgetChannels(dlg.info.channels); dlg.close() } }
            AppButton { objectName: "infoGuide"; text: "이 프로그램 가이드…"; visible: !!dlg.info.app
                        onClicked: { dlg.close(); dlg.guideRequested(dlg.info.app) } }
            AppButton { text: "닫기"; primary: true; onClicked: dlg.close() }
        }
    }
}
