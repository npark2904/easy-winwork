import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 대화 학습 사용 끄기 안내(고른 AI의 것). 처음 설정 마법사와 설정 창이 같이 쓴다. 문구·주소는 app/wizard.py PRIVACY.
ColumnLayout {
    id: box
    property string prefix: "wiz"
    spacing: 8
    Rectangle {
        Layout.fillWidth: true; implicitHeight: pv.implicitHeight + 24; radius: Theme.radius; color: Theme.toolBg
        ColumnLayout {
            id: pv; x: 12; y: 12; width: parent.width - 24; spacing: 6
            Text { textFormat: Text.PlainText; objectName: box.prefix + "PrivacyName"; text: wizard.privacy.provider; font.bold: true; color: Theme.text
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
            Text { textFormat: Text.PlainText; text: wizard.privacy.text; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
            Text { textFormat: Text.PlainText; visible: wizard.privacy.steps !== ""; text: wizard.privacy.steps; Layout.fillWidth: true; wrapMode: Text.Wrap
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fs }
            Text { textFormat: Text.PlainText; visible: wizard.privacy.note !== ""; text: wizard.privacy.note; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall
                   font.family: Theme.fontFamily }
            Text { textFormat: Text.PlainText; visible: wizard.privacy.commercial !== ""; text: wizard.privacy.commercial; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall
                   font.family: Theme.fontFamily }
        }
    }
    Flow {
        visible: !wizard.privacy.corporate
        Layout.fillWidth: true; spacing: 8
        AppButton { objectName: box.prefix + "PrivacyOpen"; text: wizard.privacy.button; primary: !wizard.trainingAcked
                    onClicked: wizard.openPrivacyLink() }
        AppButton { visible: wizard.privacy.doc_url !== ""; text: wizard.privacy.doc_button; onClicked: wizard.openPrivacyDoc() }
        AppButton { objectName: box.prefix + "Ack"; text: wizard.trainingAcked ? "✓ 확인했습니다" : "확인했습니다"; enabled: !wizard.trainingAcked
                    onClicked: wizard.ackTraining() }
    }
    Text { textFormat: Text.PlainText; visible: !wizard.privacy.corporate
           Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
           text: "앱은 계정 설정을 대신 바꾸지 않습니다. 설정을 마쳤으면 '확인했습니다'를 눌러 주세요(앱이 직접 확인할 수는 없습니다)." }
}
