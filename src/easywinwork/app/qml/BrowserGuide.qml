import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 내 브라우저에 연결하기 — 설정 안내. 설정 마법사의 브라우저 단계와 '창 추가' 안내 대화상자가 같은 부품을 쓴다.
// 상태는 controller.browserStatus(1초마다 다시 읽음)를 따라 설정 필요 → 감지 → (연결 대기) → 연결로 넘어간다.
ColumnLayout {
    id: g
    property string kind: ""                // 보고 있는 브라우저("chrome" | "edge"). 비우면 첫 번째
    property int pendingHwnd: 0             // 안내가 끝나면 연결할 창(0이면 설정만)
    property string pendingCls: ""
    property string pendingTitle: ""
    property bool showActions: true         // 아래 '전용 브라우저로 열기'·'나중에' 단추(마법사는 자기 단추를 쓴다)
    property bool active: visible
    signal ready()                          // 선택한 브라우저가 연결할 수 있는 상태가 됐다
    signal dedicatedRequested()
    signal laterRequested()
    spacing: 10

    readonly property var rows: controller.browserStatus
    readonly property var row: {
        for (var i = 0; i < rows.length; i++) if (rows[i].kind === g.kind) return rows[i]
        return rows.length > 0 ? rows[0] : null
    }
    readonly property string bstate: row ? row.state : "not_installed"
    readonly property bool waiting: controller.myBrowserState === "waiting"
    property bool _connectedOnce: false

    function refresh() { controller.refreshBrowserStatus() }
    onActiveChanged: if (active) { _connectedOnce = false; refresh() }
    Component.onCompleted: refresh()
    onBstateChanged: {
        if (bstate === "ready" && active) {
            g.ready()
            if (pendingHwnd !== 0 && !_connectedOnce && !waiting) {
                _connectedOnce = true
                controller.connectMyBrowser(pendingHwnd, pendingCls, pendingTitle)
            }
        }
    }
    Timer { interval: 1000; repeat: true; running: g.active; onTriggered: g.refresh() }

    Text { textFormat: Text.PlainText; text: "내 브라우저에 연결하기 — 한 번만 설정"; font.bold: true; font.pixelSize: Theme.fsTitle; color: Theme.text
           font.family: Theme.fontFamily; Layout.fillWidth: true; wrapMode: Text.Wrap }
    Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
           text: "평소 쓰는 브라우저(로그인된 상태 그대로)를 AI가 조작하려면 브라우저 설정에서 허용 스위치를 한 번 켜야 합니다. "
                 + "이 스위치는 브라우저의 보안 장치라 앱이 대신 켜지 않습니다." }

    RowLayout {
        visible: g.rows.length > 1
        spacing: 8
        Repeater {
            model: g.rows
            AppButton { text: modelData.name; active: g.row !== null && g.row.kind === modelData.kind
                        onClicked: { g.kind = modelData.kind; g._connectedOnce = false } }
        }
    }

    Rectangle {
        Layout.fillWidth: true; radius: Theme.radius; implicitHeight: stateText.implicitHeight + 16
        color: g.bstate === "ready" ? Theme.accentWeak : (g.bstate === "need_setup" || g.bstate === "not_running") ? Theme.toolBg : Theme.warnBg
        Text { textFormat: Text.PlainText; id: stateText; objectName: "guideState"; anchors.fill: parent; anchors.margins: 8; wrapMode: Text.Wrap
               font.family: Theme.fontFamily; font.pixelSize: Theme.fs
               color: g.bstate === "ready" ? Theme.ok : (g.bstate === "need_setup" || g.bstate === "not_running") ? Theme.text : Theme.warn
               text: (g.bstate === "ready" ? "✓ " : "") + (g.row ? g.row.name + ": " + g.row.text : "Chrome 또는 Edge가 설치되어 있지 않습니다") }
    }

    // ① ② ③ 설정 순서
    ColumnLayout {
        visible: g.bstate === "need_setup" || g.bstate === "not_running"
        Layout.fillWidth: true; spacing: 8
        Text { textFormat: Text.PlainText; text: "① 브라우저를 열고 설정 페이지로 가세요"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            AppButton { objectName: "guideOpen"; text: "브라우저 열기"; onClicked: controller.launchBrowser(g.row.kind) }
            AppTextField { id: addr; objectName: "guideAddr"; Layout.fillWidth: true; readOnly: true; text: g.row ? g.row.address : ""
                           font.family: Theme.fontFamily }
            AppButton { objectName: "guideCopy"; text: "주소 복사"; onClicked: controller.copyText(addr.text) }
        }
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "브라우저의 주소창에 복사한 주소를 붙여넣고 Enter를 누르세요(보안 때문에 앱이 이 페이지를 대신 열 수 없습니다)." }

        Text { textFormat: Text.PlainText; text: "② 아래 항목의 체크 상자를 켜세요"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
        Rectangle {  // 브라우저에 보이는 화면 모양
            Layout.fillWidth: true; implicitHeight: shot.implicitHeight + 20; radius: Theme.radius; color: Theme.panel
            border.color: Theme.line2
            ColumnLayout {
                id: shot; anchors.fill: parent; anchors.margins: 10; spacing: 4
                Text { textFormat: Text.PlainText; text: "Remote debugging"; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
                RowLayout {
                    spacing: 8
                    Rectangle { width: 16; height: 16; radius: 3; color: Theme.accent
                                Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "✓"; color: Theme.accentInk; font.pixelSize: 12 } }
                    Text { textFormat: Text.PlainText; text: "Allow remote debugging for this browser instance"; color: Theme.text; font.family: Theme.fontFamily }
                }
                Text { textFormat: Text.PlainText; text: "(한국어 화면에서는 \"이 브라우저 인스턴스에 원격 디버깅 허용\")"; color: Theme.sub; font.pixelSize: Theme.fsSmall
                       font.family: Theme.fontFamily }
            }
        }
        Text { textFormat: Text.PlainText; text: "③ 이 창으로 돌아오면 자동으로 확인합니다"; color: Theme.text; font.bold: true; font.family: Theme.fontFamily }
        Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
               text: "켜면 이 화면이 저절로 다음 단계로 넘어갑니다(다시 누를 단추는 없습니다). 끄려면 같은 페이지에서 체크를 해제하세요." }
    }

    // ④ 연결 단계
    Rectangle {
        objectName: "guideAllow"
        visible: g.waiting
        Layout.fillWidth: true; radius: Theme.radius; implicitHeight: allowText.implicitHeight + 16; color: Theme.warnBg
        Text { textFormat: Text.PlainText; id: allowText; anchors.fill: parent; anchors.margins: 8; wrapMode: Text.Wrap; color: Theme.warn; font.family: Theme.fontFamily
               text: "④ 브라우저에 '원격 디버깅을 허용하시겠습니까?' 창이 뜹니다. 여기서 허용을 눌러 주세요. 연결되는 동안 브라우저 위쪽에 '자동화 소프트웨어가 제어 중' 띠가 보입니다.\n이 창은 브라우저의 보안 장치라 연결할 때마다(브라우저를 껐다 켠 뒤에도) 다시 뜨며, 앱이 대신 누를 수 없습니다." }
    }
    Text { textFormat: Text.PlainText; visible: controller.myBrowserState === "error"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.danger
           font.family: Theme.fontFamily; text: "연결하지 못했습니다: " + controller.myBrowserMessage }
    Text { textFormat: Text.PlainText; visible: g.bstate === "ready" && g.pendingHwnd === 0 && !g.waiting; Layout.fillWidth: true; wrapMode: Text.Wrap
           color: Theme.sub; font.family: Theme.fontFamily
           text: "이제 '창 추가'에서 이 브라우저의 창을 고르고 '조작으로 추가'를 누르면 연결합니다(그때 브라우저에 허용 창이 한 번 뜹니다)." }

    RowLayout {
        visible: g.showActions
        Layout.fillWidth: true; spacing: 8
        AppButton { objectName: "guideDedicated"; text: "이번에는 전용 브라우저로 열기"; onClicked: g.dedicatedRequested() }
        Item { Layout.fillWidth: true }
        AppButton { objectName: "guideLater"; text: "나중에"; onClicked: g.laterRequested() }
    }
}
