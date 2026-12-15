import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// AI 연결 프로그램(CLI) 설치 상태와 설치 단추 + 로그인 줄. 처음 설정 마법사와 설정 창이 같이 쓴다.
ColumnLayout {
    id: box
    property string prefix: "wiz"   // 시험에서 화면마다 다른 objectName을 쓰려고
    spacing: 8
    ColumnLayout {
        objectName: box.prefix + "CliBox"; visible: wizard.cliState !== "found" && wizard.cliState !== "checking"
        Layout.fillWidth: true; spacing: 6
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text { textFormat: Text.PlainText; objectName: box.prefix + "CliText"; text: wizard.cliText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily
                   font.pixelSize: Theme.fs; color: wizard.cliState === "error" ? Theme.warn : Theme.text }
            AppButton { objectName: box.prefix + "CliInstall"; visible: wizard.cliState !== "installing"
                        text: wizard.cliState === "error" ? "다시 시도" : "설치"; primary: true
                        onClicked: wizard.installCli() }
            AppButton { objectName: box.prefix + "CliCancel"; visible: wizard.cliState === "installing"; text: "취소"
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
        Text { textFormat: Text.PlainText; objectName: box.prefix + "AuthText"; text: controller.authText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.fontFamily
               font.pixelSize: Theme.fs; color: controller.authOk ? Theme.ok : Theme.warn }
        AppButton { objectName: box.prefix + "Login"; text: controller.authOk ? "다시 로그인" : "로그인"; primary: !controller.authOk
                    onClicked: controller.login() }
    }
}
