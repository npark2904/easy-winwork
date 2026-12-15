import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 화면 지도 편집기: 대상 창 캡처 위의 칸을 눌러 이름·종류·위험 표시를 정해 저장한다 (S6)
Dialog {
    id: dlg
    title: "화면 지도 편집"
    modal: true
    anchors.centerIn: parent
    property real userW: 0      // 모서리를 끌어 정한 크기(0이면 자동)
    property real userH: 0
    property bool maxed: false
    property real zoom: 1       // 1 = 그림 전체가 보이는 크기
    width: maxed ? parent.width - 12 : Math.min(userW > 0 ? userW : 1280, parent.width - 30)
    height: maxed ? parent.height - 12 : Math.min(userH > 0 ? userH : 860, parent.height - 30)
    function setZoom(z) {   // 화면 가운데가 그대로 보이게 확대·축소
        var old = zoom; zoom = Math.max(1, Math.min(6, z))
        var k = zoom / old
        fl.contentX = Math.max(0, Math.min((fl.contentX + fl.width / 2) * k - fl.width / 2, fl.contentWidth - fl.width))
        fl.contentY = Math.max(0, Math.min((fl.contentY + fl.height / 2) * k - fl.height / 2, fl.contentHeight - fl.height))
        fl.returnToBounds()
    }
    standardButtons: Dialog.NoButton
    property var data: ({})
    property string selId: ""
    property string message: ""
    readonly property var cands: data.candidates || []
    readonly property var shot: data.shot || null
    readonly property var sel: { for (var i = 0; i < cands.length; i++) if (cands[i].id === selId) return cands[i]; return null }
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: RowLayout {
        spacing: 6
        Text { textFormat: Text.PlainText; text: "화면 지도 편집 — " + (dlg.data.program || ""); padding: 16; font.bold: true; elide: Text.ElideRight
               Layout.fillWidth: true; font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }
        AppButton { objectName: "mapZoomOut"; iconName: "minus"; plain: true; enabled: dlg.zoom > 1; onClicked: dlg.setZoom(dlg.zoom / 1.25)
                    ToolTip.visible: hovered; ToolTip.text: "축소 (휠)" }
        Text { textFormat: Text.PlainText; text: Math.round(dlg.zoom * 100) + "%"; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
               Layout.preferredWidth: 44; horizontalAlignment: Text.AlignHCenter }
        AppButton { objectName: "mapZoomIn"; iconName: "plus"; plain: true; enabled: dlg.zoom < 6; onClicked: dlg.setZoom(dlg.zoom * 1.25)
                    ToolTip.visible: hovered; ToolTip.text: "확대 (휠)" }
        AppButton { text: "맞춤"; plain: true; onClicked: dlg.setZoom(1) }
        AppButton { objectName: "mapMax"; text: dlg.maxed ? "원래 크기" : "최대화"; plain: true; onClicked: dlg.maxed = !dlg.maxed
                    Layout.rightMargin: 10 }
    }

    Connections {
        target: learn
        function onEditorReady(d) { dlg.data = d; if (!dlg.visible) dlg.open() }
        function onEditorMessage(m) { dlg.message = m }
    }
    onClosed: { selId = ""; message = ""; zoom = 1 }
    function pick(c) { selId = c.id; nameF.text = c.mapped && !c.temp ? c.label : ""; dangerBox.checked = c.danger
                       var k = c.kind === "combo" ? 2 : c.kind === "date" ? 3 : c.kind === "check" ? 4 : c.kind === "button" ? 5 : 0
                       kindBox.currentIndex = k }

    MouseArea {   // 오른쪽 아래 모서리를 끌어 크기 조절
        objectName: "mapResize"
        parent: dlg.background; z: 1
        width: 18; height: 18; anchors { right: parent.right; bottom: parent.bottom }
        cursorShape: Qt.SizeFDiagCursor; visible: !dlg.maxed
        property point start
        property size size0
        onPressed: (m) => { start = mapToGlobal(m.x, m.y); size0 = Qt.size(dlg.width, dlg.height) }
        onPositionChanged: (m) => {
            var p = mapToGlobal(m.x, m.y)
            dlg.userW = Math.max(700, size0.width + 2 * (p.x - start.x))   // 가운데 정렬이라 양쪽으로 늘어난다
            dlg.userH = Math.max(480, size0.height + 2 * (p.y - start.y))
        }
        Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "◢"; color: Theme.sub; font.pixelSize: 11 }
    }

    contentItem: RowLayout {
        spacing: 12
        Item {
            id: area
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 300
            Flickable {
                id: fl; objectName: "mapFlick"
                anchors.fill: parent; clip: true
                contentWidth: Math.max(width, img.width); contentHeight: Math.max(height, img.height)
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { }
                ScrollBar.horizontal: ScrollBar { }
                Image {
                    id: img
                    readonly property real s: dlg.shot ? Math.min(area.width / dlg.shot.src_size[0], area.height / dlg.shot.src_size[1]) * dlg.zoom : 1
                    width: dlg.shot ? dlg.shot.src_size[0] * s : 0
                    height: dlg.shot ? dlg.shot.src_size[1] * s : 0
                    cache: false; smooth: true; mipmap: true
                    source: dlg.shot ? "image://eww/" + dlg.shot.id : ""
                    Repeater {
                        model: dlg.shot ? dlg.cands : []
                        Rectangle {
                            x: (modelData.rect[0] - dlg.shot.origin[0]) * img.s
                            y: (modelData.rect[1] - dlg.shot.origin[1]) * img.s
                            width: (modelData.rect[2] - modelData.rect[0]) * img.s
                            height: (modelData.rect[3] - modelData.rect[1]) * img.s
                            color: dlg.selId === modelData.id ? Qt.alpha(Theme.accent, 0.3) : (ma.containsMouse ? Qt.alpha(Theme.accent, 0.15) : "transparent")
                            border.color: modelData.mapped ? (modelData.temp ? Theme.accent : Theme.ok) : Theme.warn
                            border.width: dlg.selId === modelData.id ? 3 : 1
                            MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onClicked: dlg.pick(modelData) }
                            ToolTip.visible: ma.containsMouse; ToolTip.text: modelData.label || "(이름 없음)"
                        }
                    }
                }
                WheelHandler { onWheel: (e) => dlg.setZoom(e.angleDelta.y > 0 ? dlg.zoom * 1.15 : dlg.zoom / 1.15) }
            }
            Text { textFormat: Text.PlainText; visible: !dlg.shot; anchors.centerIn: parent; text: "캡처를 가져오지 못했습니다(설정에서 화면 캡처 허용 확인). 아래 목록에서 고르세요."
                   color: Theme.sub; font.family: Theme.fontFamily; wrapMode: Text.Wrap; width: parent.width - 40 }
        }
        ColumnLayout {
            Layout.preferredWidth: 300; Layout.minimumWidth: 300; Layout.maximumWidth: 300; Layout.fillHeight: true; spacing: 8
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                   text: "초록: 지도에 있는 칸 · 파랑: 저장한 칸 · 주황: 이름이 없는 칸. 칸을 눌러 이름을 붙이면 다음 대화에서도 AI가 그 이름으로 씁니다." }
            Text { textFormat: Text.PlainText; visible: dlg.sel !== null; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text; font.family: Theme.fontFamily
                   text: dlg.sel ? ("선택: " + (dlg.sel.label || "이름 없음") + " (" + dlg.sel.kind + ")" + (dlg.sel.value ? " = " + dlg.sel.value : "")) : "" }
            AppTextField { id: nameF; objectName: "editorName"; Layout.fillWidth: true; enabled: dlg.sel !== null
                        placeholderText: "이 칸을 부를 이름"; font.family: Theme.fontFamily }
            AppComboBox { id: kindBox; Layout.fillWidth: true; enabled: dlg.sel !== null; model: dlg.data.kinds || []; textRole: "label"
                       font.family: Theme.fontFamily }
            AppCheckBox { id: dangerBox; enabled: dlg.sel !== null; text: "위험 동작(누르면 사용자 승인 필요)"; font.family: Theme.fontFamily }
            AppButton { text: "이름 저장"; primary: true; enabled: dlg.sel !== null && nameF.text.trim().length > 0
                        onClicked: { dlg.message = ""; learn.editorSave(dlg.sel.id, nameF.text.trim(), (dlg.data.kinds || [])[kindBox.currentIndex].kind, dangerBox.checked) } }
            Text { textFormat: Text.PlainText; visible: dlg.message !== ""; text: dlg.message; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.accent
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
            Text { textFormat: Text.PlainText; text: "저장한 이름"; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
            ListView {
                id: lv
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 3
                model: dlg.data.learned || []
                delegate: Rectangle {
                    width: lv.width; height: 34; radius: Theme.radius - 2; color: Theme.toolBg
                    Text { textFormat: Text.PlainText; anchors { left: parent.left; leftMargin: 8; right: del.left; verticalCenter: parent.verticalCenter }
                           text: modelData.name + (modelData.saved ? "" : " (임시)") + (modelData.danger ? " (위험)" : ""); elide: Text.ElideRight
                           color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    AppButton { id: del; anchors { right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 4 }
                                text: "지우기"; plain: true; onClicked: learn.editorForget(modelData.name) }
                }
                Text { textFormat: Text.PlainText; visible: lv.count === 0; anchors.centerIn: parent; text: "아직 없음"; color: Theme.sub; font.family: Theme.fontFamily }
            }
            AppButton { text: "닫기"; Layout.alignment: Qt.AlignRight; onClicked: dlg.close() }
        }
    }
}
