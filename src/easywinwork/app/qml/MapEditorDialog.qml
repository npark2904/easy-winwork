import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// 화면 지도 편집기: 대상 창 캡처 위의 칸을 눌러 이름·종류·위험 표시를 정해 저장한다 (S6)
Dialog {
    id: dlg
    title: "화면 지도 편집"
    modal: true
    anchors.centerIn: parent
    width: Math.min(1000, parent.width - 30)
    height: Math.min(700, parent.height - 30)
    standardButtons: Dialog.NoButton
    property var data: ({})
    property string selId: ""
    property string message: ""
    readonly property var cands: data.candidates || []
    readonly property var shot: data.shot || null
    readonly property var sel: { for (var i = 0; i < cands.length; i++) if (cands[i].id === selId) return cands[i]; return null }
    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    header: Text { text: "화면 지도 편집 — " + (data.program || ""); padding: 16; font.bold: true
                   font.pixelSize: Theme.fsTitle; color: Theme.text; font.family: Theme.fontFamily }

    Connections {
        target: learn
        function onEditorReady(d) { dlg.data = d; if (!dlg.visible) dlg.open() }
        function onEditorMessage(m) { dlg.message = m }
    }
    onClosed: { selId = ""; message = "" }
    function pick(c) { selId = c.id; nameF.text = c.mapped && !c.temp ? c.label : ""; dangerBox.checked = c.danger
                       var k = c.kind === "combo" ? 2 : c.kind === "date" ? 3 : c.kind === "check" ? 4 : c.kind === "button" ? 5 : 0
                       kindBox.currentIndex = k }

    contentItem: RowLayout {
        spacing: 12
        Item {
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 300
            Image {
                id: img
                anchors.fill: parent
                fillMode: Image.PreserveAspectFit; cache: false
                horizontalAlignment: Image.AlignLeft; verticalAlignment: Image.AlignTop
                source: dlg.shot ? "image://eww/" + dlg.shot.id : ""
                // 그림이 차지한 실제 영역(PreserveAspectFit)
                readonly property real s: dlg.shot ? paintedWidth / dlg.shot.src_size[0] : 1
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
            Text { visible: !dlg.shot; anchors.centerIn: parent; text: "캡처를 가져오지 못했습니다(설정에서 화면 캡처 허용 확인). 아래 목록에서 고르세요."
                   color: Theme.sub; font.family: Theme.fontFamily; wrapMode: Text.Wrap; width: parent.width - 40 }
        }
        ColumnLayout {
            Layout.preferredWidth: 300; Layout.minimumWidth: 300; Layout.maximumWidth: 300; Layout.fillHeight: true; spacing: 8
            Text { Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily
                   text: "초록: 지도에 있는 칸 · 파랑: 저장한 칸 · 주황: 이름이 없는 칸. 칸을 눌러 이름을 붙이면 다음 대화에서도 AI가 그 이름으로 씁니다." }
            Text { visible: dlg.sel !== null; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.text; font.family: Theme.fontFamily
                   text: dlg.sel ? ("선택: " + (dlg.sel.label || "이름 없음") + " (" + dlg.sel.kind + ")" + (dlg.sel.value ? " = " + dlg.sel.value : "")) : "" }
            AppTextField { id: nameF; objectName: "editorName"; Layout.fillWidth: true; enabled: dlg.sel !== null
                        placeholderText: "이 칸을 부를 이름"; font.family: Theme.fontFamily }
            AppComboBox { id: kindBox; Layout.fillWidth: true; enabled: dlg.sel !== null; model: dlg.data.kinds || []; textRole: "label"
                       font.family: Theme.fontFamily }
            AppCheckBox { id: dangerBox; enabled: dlg.sel !== null; text: "위험 동작(누르면 사용자 승인 필요)"; font.family: Theme.fontFamily }
            AppButton { text: "이름 저장"; primary: true; enabled: dlg.sel !== null && nameF.text.trim().length > 0
                        onClicked: { dlg.message = ""; learn.editorSave(dlg.sel.id, nameF.text.trim(), (dlg.data.kinds || [])[kindBox.currentIndex].kind, dangerBox.checked) } }
            Text { visible: dlg.message !== ""; text: dlg.message; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.accent
                   font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }
            Text { text: "저장한 이름"; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
            ListView {
                id: lv
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 3
                model: dlg.data.learned || []
                delegate: Rectangle {
                    width: lv.width; height: 34; radius: Theme.radius - 2; color: Theme.toolBg
                    Text { anchors { left: parent.left; leftMargin: 8; right: del.left; verticalCenter: parent.verticalCenter }
                           text: modelData.name + (modelData.saved ? "" : " (임시)") + (modelData.danger ? " (위험)" : ""); elide: Text.ElideRight
                           color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    AppButton { id: del; anchors { right: parent.right; verticalCenter: parent.verticalCenter; rightMargin: 4 }
                                text: "지우기"; plain: true; onClicked: learn.editorForget(modelData.name) }
                }
                Text { visible: lv.count === 0; anchors.centerIn: parent; text: "아직 없음"; color: Theme.sub; font.family: Theme.fontFamily }
            }
            AppButton { text: "닫기"; Layout.alignment: Qt.AlignRight; onClicked: dlg.close() }
        }
    }
}
