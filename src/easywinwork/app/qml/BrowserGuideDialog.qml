import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// '창 추가'에서 Chrome/Edge 창을 조작으로 골랐는데 내 브라우저 연결이 설정되지 않았을 때 뜨는 안내.
// 설정을 마치면 기다리던 창이 자동으로 연결된다. 내용은 BrowserGuide.qml(설정 마법사와 같은 부품).
Dialog {
    id: dlg
    property string kind: ""
    property int hwnd: 0
    property string cls: ""
    property string wtitle: ""
    modal: true
    anchors.centerIn: parent
    width: Math.min(620, parent.width - 40)
    height: Math.min(parent.height - 40, implicitHeight)
    standardButtons: Dialog.NoButton
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }

    function openFor(kind, hwnd, cls, title) {
        dlg.sawWaiting = false
        dlg.kind = kind; dlg.hwnd = hwnd; dlg.cls = cls; dlg.wtitle = title
        dlg.open()
    }
    // 허용 대기가 끝나고 연결에 성공하면(상태가 비워짐) 닫는다. 실패하면 안내 안에 이유가 보인다.
    property bool sawWaiting: false
    Connections {
        target: controller
        function onMyBrowserChanged() {
            if (controller.myBrowserState === "waiting") dlg.sawWaiting = true
            else if (controller.myBrowserState === "" && dlg.sawWaiting) { dlg.sawWaiting = false; if (dlg.visible) dlg.close() }
        }
    }

    contentItem: ScrollView {
        id: sv
        clip: true; contentWidth: availableWidth
        BrowserGuide {
            width: sv.availableWidth
            objectName: "browserGuide"
            kind: dlg.kind
            pendingHwnd: dlg.hwnd; pendingCls: dlg.cls; pendingTitle: dlg.wtitle
            active: dlg.visible
            onDedicatedRequested: { controller.openWebBrowser(controller.settingsMap.web_home_url); dlg.close() }
            onLaterRequested: { controller.browserGuideLater(dlg.kind, dlg.hwnd, dlg.cls, dlg.wtitle); dlg.close() }
        }
    }
}
