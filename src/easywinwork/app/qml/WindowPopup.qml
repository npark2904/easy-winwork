import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 열린 창 목록: 지금 PC에 열려 있는 창을 모두 보여 주고, 사용할 창을 '참조'(읽기만) 또는 '조작'으로 추가한다.
Dialog {
    id: dlg
    title: "사용할 창 추가"
    modal: true
    anchors.centerIn: parent
    width: Math.min(640, parent.width - 40)
    height: Math.min(560, parent.height - 40)
    standardButtons: Dialog.NoButton
    signal openWeb()
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { text: "사용할 창 추가"; padding: 16; font.bold: true; font.pixelSize: Theme.fsTitle
                   color: Theme.text; font.family: Theme.fontFamily }
    onAboutToShow: { search.text = ""; controller.refreshWindows() }
    onOpened: search.forceActiveFocus()

    function matches(t, e, m) {
        var q = search.text.trim().toLowerCase()
        return q.length === 0 || t.toLowerCase().indexOf(q) >= 0 || e.toLowerCase().indexOf(q) >= 0 || m.toLowerCase().indexOf(q) >= 0
    }

    contentItem: ColumnLayout {
        spacing: 8
        Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "지금 열려 있는 창입니다. AI는 여기서 고른 창만 볼 수 있습니다. '참조'는 읽기만, '조작'은 입력·클릭까지 허용합니다(위험 동작은 항상 승인)." }
        AppTextField { id: search; Layout.fillWidth: true; placeholderText: "창 이름·프로그램 찾기"; font.family: Theme.fontFamily }
        ListView {
            id: list
            objectName: "winList"
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 4
            model: openWinModel
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                id: row
                readonly property bool shown: dlg.matches(title, exe, mapped)
                visible: shown
                width: list.width - 10; height: shown ? 54 : 0; radius: Theme.radius
                color: rowMouse.containsMouse ? Theme.hover : Theme.toolBg
                MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: true
                            onDoubleClicked: { controller.useWindow(hwnd, "write"); dlg.close() } }
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 8
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 1
                        Text { Layout.fillWidth: true; text: title; elide: Text.ElideRight; color: Theme.text; font.bold: true
                               font.pixelSize: Theme.fs; font.family: Theme.fontFamily }
                        Text { Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                               text: exe + (mapped.length > 0 ? "  ·  화면 지도: " + mapped : "") + (badges.length > 0 ? "  ·  " + badges : "") }
                    }
                    AppButton { text: "참조"; iconName: "eye"; onClicked: { controller.useWindow(hwnd, "read"); dlg.close() } }
                    AppButton { text: "조작"; iconName: "pointer"; primary: true; onClicked: { controller.useWindow(hwnd, "write"); dlg.close() } }
                }
            }
            Text { anchors.centerIn: parent; visible: list.count === 0; color: Theme.sub; font.family: Theme.fontFamily
                   text: "추가할 수 있는 열린 창이 없습니다. 프로그램을 연 뒤 다시 보세요." }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            AppButton { text: "웹 브라우저 열기…"; iconName: "globe"; onClicked: { dlg.close(); dlg.openWeb() } }
            AppButton { text: "화면에서 직접 찍기…"; iconName: "target"; onClicked: { dlg.close(); controller.chooseTarget() } }
            Item { Layout.fillWidth: true }
            AppButton { text: "닫기"; onClicked: dlg.close() }
        }
    }
}
