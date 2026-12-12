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
    header: Text { text: "웹 열기 (전용 브라우저)"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle
                   color: Theme.text; font.family: Theme.fontFamily }
    onAboutToShow: urlField.text = controller.settingsMap.web_home_url
    function go() { controller.openWebBrowser(urlField.text); dlg.close() }

    contentItem: ColumnLayout {
        spacing: 10
        Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "AI가 웹 페이지를 읽고 입력·클릭하려면 이 버튼으로 연 전용 브라우저를 써야 합니다. 평소 쓰는 브라우저는 읽기만 가능합니다. "
                     + "전용 브라우저에서 사내 시스템에 한 번 로그인하면 다음에도 유지됩니다(평소 브라우저의 로그인과는 별개)." }
        Text { text: "열 주소 (비워도 됩니다)"; color: Theme.text; font.family: Theme.fontFamily }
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
