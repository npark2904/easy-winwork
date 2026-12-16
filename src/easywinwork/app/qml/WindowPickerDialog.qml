import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window

// '＋ 창 추가': 열린 창 목록(입력창 '@' 목록과 같은 openWinModel: 같은 순서·같은 이름, 최소화된 창 포함)
// + 실시간 미리보기(DWM이 앱 창 위에 비춤, 캡처하지 않음) + 화면에서 클릭해서 고르기. 테마 토큰만 쓴다(테마를 바꾸면 바로 바뀜).
Popup {
    id: dlg
    property var appWindow: null          // 미리보기를 그릴 앱 창(Main.qml의 win)
    property int curHwnd: 0
    property string previewMsg: "왼쪽 목록에서 창을 고르세요"
    property string filter: ""
    modal: true
    anchors.centerIn: parent
    width: Math.min(900, parent.width - 40)
    height: Math.min(580, parent.height - 40)
    padding: 0
    closePolicy: Popup.CloseOnEscape
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }

    function matches(r) {
        var q = filter.trim().toLowerCase()
        return !q || r.title.toLowerCase().indexOf(q) >= 0 || r.exe.toLowerCase().indexOf(q) >= 0
               || r.name.toLowerCase().indexOf(q) >= 0 || r.mapped.toLowerCase().indexOf(q) >= 0
    }
    function current() {
        for (var i = 0; i < winList.count; i++) {
            var it = winList.itemAtIndex(i)
            if (it && it.hwnd === curHwnd) return it
        }
        return null
    }
    function choose(access) {
        if (access !== "web" && !curHwnd) return
        if (access !== "web" && controller.attachingHwnds.indexOf(curHwnd) >= 0) return   // 추가 중인 창은 다시 고를 수 없다(F14)
        var h = curHwnd
        stopPreview()
        dlg.close()
        if (access === "web") controller.webOpenRequested()
        else controller.useWindow(h, access)
    }
    function stopPreview() { controller.previewWindow(appWindow, 0, 0, 0, 0, 0) }
    function updatePreview() {
        if (!dlg.opened || !appWindow || !curHwnd) { previewMsg = curHwnd ? previewMsg : "왼쪽 목록에서 창을 고르세요"; return }
        var p = preview.mapToItem(null, 0, 0)
        var k = Screen.devicePixelRatio
        previewMsg = controller.previewWindow(appWindow, curHwnd, (p.x + 6) * k, (p.y + 6) * k,
                                              (preview.width - 12) * k, (preview.height - 12) * k)
    }
    // '숨은 창도 보기'는 열 때마다 꺼진 채로 시작한다(평소 목록의 규칙은 그대로, 켠 동안만 걸러진 창도 보인다)
    onOpened: { filter = ""; filterField.text = ""; curHwnd = 0; controller.setShowHiddenWindows(false); filterField.forceActiveFocus() }
    onClosed: { stopPreview(); controller.setShowHiddenWindows(false) }
    onCurHwndChanged: { if (!curHwnd) stopPreview(); updatePreview() }
    Timer { interval: 400; repeat: true; running: dlg.opened && dlg.curHwnd !== 0; onTriggered: dlg.updatePreview() }

    Connections {
        target: controller
        function onWindowClicked(hwnd) {
            if (dlg.appWindow) { dlg.appWindow.showNormal(); dlg.appWindow.raise(); dlg.appWindow.requestActivate() }
            if (hwnd) { dlg.filter = ""; filterField.text = ""; dlg.curHwnd = hwnd }
            dlg.open()
        }
    }

    contentItem: ColumnLayout {
        spacing: 12
        anchors.fill: parent
        anchors.margins: 16

        RowLayout {
            Layout.fillWidth: true
            Text { textFormat: Text.PlainText; text: "사용할 창 추가"; color: Theme.text; font.bold: true; font.pixelSize: Theme.fsTitle; font.family: Theme.fontFamily }
            Item { Layout.fillWidth: true }
            AppButton { iconName: "x"; plain: true; onClicked: dlg.close() }
        }
        Text {
            textFormat: Text.PlainText
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
            text: "AI는 여기서 고른 창만 볼 수 있습니다. '참조'는 읽기만, '조작'은 입력·클릭까지 허용합니다(위험한 동작은 항상 승인을 받습니다). "
                  + "목록에 없으면 '숨은 창도 보기'를 켜거나 '화면에서 클릭해서 고르기'로 그 창을 직접 누르세요."
        }

        RowLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            spacing: 12
            ColumnLayout {
                Layout.preferredWidth: 5; Layout.fillWidth: true; Layout.fillHeight: true
                spacing: 8
                AppTextField { id: filterField; objectName: "winPickFilter"; Layout.fillWidth: true
                               placeholderText: "창 이름이나 프로그램 이름으로 찾기"; onTextChanged: dlg.filter = text
                               Keys.onDownPressed: winList.forceActiveFocus() }
                Rectangle {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    radius: Theme.radius; color: "transparent"; border.color: Theme.border
                    ListView {
                        id: winList
                        objectName: "winPickList"
                        anchors.fill: parent; anchors.margins: 4
                        clip: true; spacing: 2
                        model: openWinModel
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                        Keys.onReturnPressed: dlg.choose("write")
                        Keys.onUpPressed: move(-1)
                        Keys.onDownPressed: move(1)
                        function move(d) {
                            var i = -1
                            for (var j = 0; j < count; j++) { var it = itemAtIndex(j); if (it && it.hwnd === dlg.curHwnd) i = j }
                            for (var n = i + d; n >= 0 && n < count; n += d) {
                                var t = itemAtIndex(n)
                                if (t && t.visible && !t.adding) { dlg.curHwnd = t.hwnd; positionViewAtIndex(n, ListView.Contain); return }
                            }
                        }
                        delegate: Rectangle {
                            id: row
                            readonly property int hwnd: model.hwnd
                            readonly property bool sel: dlg.curHwnd === model.hwnd
                            readonly property bool adding: controller.attachingHwnds.indexOf(model.hwnd) >= 0
                            opacity: adding ? 0.55 : 1.0
                            readonly property string info: model.title + "\n프로그램: " + model.exe
                                + (model.elevated ? "\n이 프로그램은 관리자 권한으로 실행 중입니다. 조작하려면 관리자 권한 확인이 필요합니다." : "")
                            objectName: "winPickRow_" + model.hwnd
                            visible: dlg.matches(model)
                            width: winList.width - 10; height: visible ? 48 : 0
                            radius: Theme.radius - 2
                            color: sel ? Theme.accentWeak : (rowMouse.containsMouse ? Theme.hover : "transparent")
                            border.color: sel ? Theme.accent : "transparent"
                            MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: !row.adding; enabled: !row.adding
                                        onClicked: { dlg.curHwnd = model.hwnd; winList.forceActiveFocus() }
                                        onDoubleClicked: { dlg.curHwnd = model.hwnd; dlg.choose("write") } }
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 8; spacing: 10
                                Icon { name: model.minimized ? "minimize" : (model.mapped ? "map" : "window"); size: 16
                                       color: row.sel ? Theme.accent : Theme.sub }
                                Column {
                                    Layout.fillWidth: true
                                    Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: model.name; color: Theme.text
                                           font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily; font.bold: row.sel }
                                    Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; color: Theme.sub
                                           font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily
                                           text: (row.adding ? ["추가 중…"] : []).concat(model.hidden ? ["숨은 창"] : []).concat([model.exe]).concat(model.mapped ? ["화면 지도: " + model.mapped] : [])
                                                 .concat(model.minimized ? ["최소화"] : []).concat(model.badges ? [model.badges] : []).join("  ·  ") }
                                }
                            }
                        }
                    }
                    Text { textFormat: Text.PlainText; anchors.centerIn: parent; visible: winList.count === 0; color: Theme.sub
                           font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                           text: "고를 수 있는 열린 창이 없습니다. 프로그램을 연 뒤 다시 보세요." }
                }
                AppCheckBox {
                    objectName: "winPickHidden"
                    text: "숨은 창도 보기"
                    font.pixelSize: Theme.fsSmall + 1
                    checked: controller.showHiddenWindows
                    onCheckedChanged: controller.setShowHiddenWindows(checked)
                    Accessible.name: "숨은 창도 보기: 평소 목록에 나오지 않는 창(대화상자, 도구 창, 다른 가상 데스크톱의 창 등)도 목록에 넣습니다"
                    ToolTip.visible: hovered; ToolTip.delay: 600
                    ToolTip.text: "평소 목록에 나오지 않는 창(대화상자·도구 창·다른 가상 데스크톱의 창 등)도 목록에 넣습니다. 이 화면을 닫으면 다시 꺼집니다."
                }
                RowLayout {
                    Layout.fillWidth: true
                    AppButton { objectName: "winPickClick"; Layout.fillWidth: true; iconName: "target"; text: "화면에서 클릭해서 고르기"
                                onClicked: { dlg.stopPreview(); dlg.close(); if (dlg.appWindow) dlg.appWindow.showMinimized(); controller.pickWindowByClick() } }
                    AppButton { iconName: "refresh"; text: "새로고침"; onClicked: controller.refreshWindows() }
                }
            }
            ColumnLayout {
                Layout.preferredWidth: 6; Layout.fillWidth: true; Layout.fillHeight: true
                spacing: 8
                Rectangle {
                    id: preview
                    objectName: "winPickPreview"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    radius: Theme.radius; color: Theme.side; border.color: Theme.border
                    Text { textFormat: Text.PlainText; anchors.fill: parent; anchors.margins: 16; visible: dlg.previewMsg !== ""
                           horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap
                           text: dlg.previewMsg; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                    onWidthChanged: dlg.updatePreview()
                    onHeightChanged: dlg.updatePreview()
                }
                Text {
                    textFormat: Text.PlainText
                    id: detail
                    objectName: "winPickDetail"
                    Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                    text: { dlg.curHwnd; winList.count; var c = dlg.current(); return c ? c.info : "" }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            AppButton { objectName: "winPickWeb"; iconName: "globe"; text: "웹 브라우저 열기…"; onClicked: dlg.choose("web") }
            Item { Layout.fillWidth: true }
            AppButton { text: "취소"; onClicked: dlg.close() }
            AppButton { objectName: "winPickRead"; iconName: "eye"; text: "참조로 추가 (읽기만)"; enabled: dlg.curHwnd !== 0; onClicked: dlg.choose("read") }
            AppButton { objectName: "winPickWrite"; iconName: "pointer"; text: "조작으로 추가"; primary: true; enabled: dlg.curHwnd !== 0
                        onClicked: dlg.choose("write") }
        }
    }
}
