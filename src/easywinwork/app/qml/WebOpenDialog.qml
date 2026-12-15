import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// '웹 열기': 앱이 전용 브라우저(Edge/Chrome)를 띄워 사내 웹 시스템을 AI가 직접 조작할 수 있게 한다
Dialog {
    id: dlg
    title: "웹 열기"
    modal: true
    anchors.centerIn: parent
    width: Math.min(560, parent.width - 40)
    standardButtons: Dialog.NoButton
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { textFormat: Text.PlainText; text: "웹 열기 (전용 브라우저)"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle
                   color: Theme.text; font.family: Theme.fontFamily }
    onAboutToShow: urlField.text = controller.settingsMap.web_home_url
    function go() { controller.openWebBrowser(urlField.text); dlg.close() }

    contentItem: ColumnLayout {
        spacing: 10
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "두 가지 방법이 있습니다. ① 내 브라우저에 연결: 평소 쓰는 브라우저(로그인된 그대로)를 조작합니다. 브라우저 설정을 한 번 켜야 하고, "
                     + "설정 뒤에는 '창 추가'에서 그 브라우저 창을 고르면 됩니다. ② 전용 브라우저: 아래 [열기]로 새 창을 띄웁니다. "
                     + "여기서 사내 시스템에 한 번 로그인하면 다음에도 유지됩니다(평소 브라우저의 로그인과는 별개)." }
        AppButton { objectName: "webMine"; text: "① 내 브라우저에 연결하는 방법 보기…"; Layout.fillWidth: true
                    onClicked: controller.showBrowserGuide("", 0, "", "") }
        Text { textFormat: Text.PlainText; text: "② 전용 브라우저로 열기"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
        Text { textFormat: Text.PlainText; text: "열 주소 (비워도 됩니다)"; color: Theme.text; font.family: Theme.fontFamily }
        AppTextField { id: urlField; Layout.fillWidth: true; placeholderText: "예: https://사내시스템주소"; font.family: Theme.fontFamily
                    onAccepted: dlg.go() }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton { text: "취소"; onClicked: dlg.close() }
            AppButton { text: "열기"; primary: true; onClicked: dlg.go() }
        }
    }
}
