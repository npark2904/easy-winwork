import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs

Item {
    id: root
    objectName: "inputBar"
    implicitHeight: col.implicitHeight + 28
    function submit() {
        if (controller.busy || controller.readOnly) return
        var t = input.text.trim()
        if (t.length === 0 && attachModel.count === 0) return
        if (!controller.send(t)) return   // 보내지 못했으면(첨부 읽는 중 등) 쓴 글을 남긴다
        input.clear()
        mentioned = []
    }
    function focusInput() { input.forceActiveFocus() }

    // ---- ↑↓로 보낸 요청 불러오기
    property bool browsing: false
    property bool _setting: false
    function setFromHistory(t) { _setting = true; input.text = t; input.cursorPosition = t.length; _setting = false }

    // ---- '/'로 자주 쓰는 요청 불러오기
    property var slashItems: []
    property string slashEmpty: ""
    function updateSlash() {
        var m = /^\/(\S{0,20})$/.exec(input.text)
        if (!m || controller.readOnly) { slash.close(); return }
        var items = controller.templateSearch(m[1])
        slashEmpty = items.length > 0 ? "" : (controller.templateSearch("").length > 0 ? "'" + m[1] + "'에 맞는 요청이 없습니다."
                     : "저장한 '자주 쓰는 요청'이 아직 없습니다.\n보낼 글을 입력하고 아래 ☆ 단추를 누르면 여기에 저장됩니다.")
        slashItems = items
        if (slashList.currentIndex < 0 || slashList.currentIndex >= items.length) slashList.currentIndex = 0
        if (!slash.opened) slash.open()
    }
    function pickSlash(i) {
        if (i < 0 || i >= slashItems.length) return
        slash.close()
        setFromHistory(slashItems[i].text)
        input.forceActiveFocus()
    }
    Connections {
        target: controller
        function onQuoteRequested(q) { input.insert(input.length, (input.length > 0 && input.text.slice(-1) !== "\n" ? "\n" : "") + q); input.forceActiveFocus() }
        function onTemplatesChanged() { root.updateSlash() }
    }

    // ---- '@'로 창 지정: 입력창에서 @를 치면 열린 창·사용 중인 창 후보가 뜬다.
    //      줄마다 오른쪽에 동작(조작·참조, 사용 중인 창은 해제도)이 있고 ←→로 고른다. Enter = 확정, Esc = 닫기.
    property var mentionItems: []
    property var mentioned: []       // 입력창에 넣은 창 이름들(칩으로 그리고 통째로 지운다)
    property var chipRects: []
    function chipRanges() {          // [시작, 끝) 목록: 글 안의 '@이름'
        var out = [], t = input.text
        for (var i = 0; i < mentioned.length; i++) {
            var token = "@" + mentioned[i], at = t.indexOf(token)
            while (at >= 0) { out.push([at, at + token.length]); at = t.indexOf(token, at + token.length) }
        }
        return out
    }
    function updateChips() {
        var rects = [], rs = chipRanges()
        for (var i = 0; i < rs.length; i++) {
            var from = input.positionToRectangle(rs[i][0]), to = input.positionToRectangle(rs[i][1])
            if (Math.abs(from.y - to.y) < 1) rects.push(Qt.rect(from.x - 3, from.y, to.x - from.x + 6, from.height))
            else {   // 줄이 바뀐 긴 이름: 첫 줄은 끝까지, 마지막 줄은 처음부터
                rects.push(Qt.rect(from.x - 3, from.y, input.width - from.x, from.height))
                rects.push(Qt.rect(input.leftPadding - 3, to.y, to.x - input.leftPadding + 6, to.height))
            }
        }
        chipRects = rects
    }
    // Backspace(back=true)·Delete가 칩에 닿으면 칩 전체를 지운다. 지웠으면 true
    function removeChip(back) {
        if (input.selectionStart !== input.selectionEnd) {   // 선택이 칩을 걸치면 칩 전체를 포함시킨다
            var a = input.selectionStart, b = input.selectionEnd, rs = chipRanges()
            for (var i = 0; i < rs.length; i++)
                if (a < rs[i][1] && b > rs[i][0]) { a = Math.min(a, rs[i][0]); b = Math.max(b, rs[i][1]) }
            if (a !== input.selectionStart || b !== input.selectionEnd) input.select(a, b)
            return false
        }
        var pos = input.cursorPosition, list = chipRanges()
        for (var k = 0; k < list.length; k++) {
            var s = list[k][0], e = list[k][1]
            var hit = back ? (pos > s && (pos <= e || (pos === e + 1 && input.text.charAt(e) === " "))) : (pos >= s && pos < e)
            if (hit) {
                var end = input.text.charAt(e) === " " ? e + 1 : e
                input.remove(s, end); input.cursorPosition = s
                return true
            }
        }
        return false
    }
    property int mentionStart: -1
    property int mentionAct: 0       // 지금 줄에서 고른 동작(actions의 번호)
    readonly property var actionText: ({ write: "조작", read: "참조", release: "해제" })
    function defaultAct(it) {         // 처음 놓이는 동작: 사용 중이면 지금 권한, 아니면 조작
        if (!it) return 0
        var i = it.actions.indexOf(it.access)
        return i < 0 ? 0 : i
    }
    function updateMention() {
        var pos = input.cursorPosition
        var m = /(^|\s)@([^\s@]{0,20})$/.exec(input.text.substring(0, pos))
        if (!m || controller.readOnly) { mention.close(); return }
        var items = controller.mentionSearch(m[2])
        if (items.length === 0) { mention.close(); return }
        mentionStart = pos - m[2].length - 1
        mentionItems = items
        if (mentionList.currentIndex < 0 || mentionList.currentIndex >= items.length) mentionList.currentIndex = 0
        mentionAct = defaultAct(items[mentionList.currentIndex])
        if (!mention.opened) mention.open()
    }
    function pickMention(i) { pickMentionAct(i, mentionAct) }
    function pickMentionAct(i, act) {
        if (i < 0 || i >= mentionItems.length) return
        var it = mentionItems[i]
        var action = it.actions[act]
        input.remove(mentionStart, input.cursorPosition)
        mention.close()
        if (action === "release") {
            controller.releaseWindow(it.name)
            controller.toast("'" + it.name + "' 사용을 끝냈습니다.")
            return
        }
        if (mentioned.indexOf(it.name) < 0) mentioned = mentioned.concat([it.name])
        input.insert(mentionStart, "@" + it.name + " ")
        updateChips()
        if (it.kind === "open") controller.useWindow(it.hwnd, action)
        else if (it.access !== action) controller.setAccess(it.name, action)
    }

    Popup {
        id: mention
        objectName: "mentionPopup"
        parent: input
        x: 0; y: -height - 10
        width: Math.min(root.width - 40, 620)
        padding: 4
        focus: false
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.line2 }
        contentItem: ColumnLayout {
            spacing: 2
            ListView {
                id: mentionList
                objectName: "mentionList"
                Layout.fillWidth: true
                implicitHeight: Math.min(contentHeight, 280)
                model: root.mentionItems
                clip: true; currentIndex: 0
                onCurrentIndexChanged: root.mentionAct = root.defaultAct(root.mentionItems[currentIndex])
                delegate: Rectangle {
                    id: mrow
                    readonly property bool cur: index === mentionList.currentIndex
                    readonly property var item: modelData
                    readonly property int rowIndex: index
                    width: mentionList.width; height: 40; radius: Theme.radius - 2
                    color: cur ? Theme.hover : "transparent"
                    MouseArea { anchors.fill: parent; hoverEnabled: true
                                onEntered: mentionList.currentIndex = index
                                onClicked: { root.pickMentionAct(index, root.defaultAct(modelData)); input.forceActiveFocus() } }
                    RowLayout {
                        anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 6; spacing: 8
                        Icon { name: modelData.kind === "use" ? (modelData.access === "read" ? "eye" : "pointer") : "plus"; size: 16
                               color: modelData.kind === "use" ? Theme.ok : Theme.accent }
                        Column {
                            Layout.fillWidth: true
                            Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: modelData.label; color: Theme.text
                                   font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily; font.bold: true }
                            Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: modelData.sub; color: Theme.sub
                                   font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
                        }
                        Repeater {
                            model: modelData.actions
                            delegate: Rectangle {
                                objectName: "mentionAct_" + modelData
                                readonly property bool sel: mrow.cur && index === root.mentionAct
                                readonly property bool isNow: mrow.item.kind === "use" && modelData === mrow.item.access
                                width: actTxt.implicitWidth + 18; height: 26; radius: 13
                                color: sel ? (modelData === "release" ? Theme.danger : Theme.accent) : (actMouse.containsMouse ? Theme.hover : "transparent")
                                border.color: sel ? "transparent" : (isNow ? Theme.accent : Theme.line2)
                                Text { textFormat: Text.PlainText; id: actTxt; anchors.centerIn: parent
                                       text: root.actionText[modelData] + (isNow ? " ✓" : "")
                                       color: sel ? (modelData === "release" ? Theme.dangerInk : Theme.accentInk) : (modelData === "release" ? Theme.danger : Theme.text)
                                       font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily; font.bold: sel }
                                MouseArea { id: actMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                            onClicked: { root.pickMentionAct(mrow.rowIndex, index); input.forceActiveFocus() } }
                            }
                        }
                    }
                }
            }
            Text { textFormat: Text.PlainText; Layout.fillWidth: true; Layout.leftMargin: 8; Layout.bottomMargin: 2
                   text: "↑↓ 창 고르기 · ←→ 조작/참조(사용 중이면 해제) · Enter 확정 · Esc 닫기"
                   color: Theme.sub; font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily }
        }
    }

    Popup {
        id: slash
        objectName: "slashPopup"
        parent: input
        x: 0; y: -height - 10
        width: Math.min(root.width - 40, 560)
        padding: 4
        focus: false
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.line2 }
        contentItem: ListView {
            id: slashList
            implicitHeight: root.slashItems.length > 0 ? Math.min(contentHeight, 280) : emptyText.implicitHeight + 20
            Text { textFormat: Text.PlainText; id: emptyText; objectName: "slashEmpty"; visible: root.slashItems.length === 0; x: 10; y: 10; width: parent.width - 20
                   wrapMode: Text.Wrap; text: root.slashEmpty; color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
            model: root.slashItems
            clip: true; currentIndex: 0
            delegate: Rectangle {
                width: slashList.width; height: 44; radius: Theme.radius - 2
                color: index === slashList.currentIndex ? Theme.hover : "transparent"
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8; spacing: 8
                    Icon { name: "star"; size: 16; color: Theme.accent }
                    Column {
                        Layout.fillWidth: true
                        Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: modelData.name; color: Theme.text
                               font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily; font.bold: true }
                        Text { textFormat: Text.PlainText; width: parent.width; elide: Text.ElideRight; text: modelData.text.replace(/\s+/g, " "); color: Theme.sub
                               font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                    }
                    Icon { name: "trash"; size: 14; color: delT.containsMouse ? Theme.danger : Theme.sub
                           MouseArea { id: delT; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                       onClicked: controller.deleteTemplate(modelData.id)
                                       Accessible.role: Accessible.Button; Accessible.name: "자주 쓰는 요청 삭제" } }
                }
                MouseArea { anchors.fill: parent; hoverEnabled: true; z: -1
                            onEntered: slashList.currentIndex = index
                            onClicked: root.pickSlash(index) }
            }
        }
    }

    Dialog {
        id: tplDlg
        modal: true; anchors.centerIn: Overlay.overlay
        width: 420
        title: "자주 쓰는 요청으로 저장"
        standardButtons: Dialog.Save | Dialog.Cancel
        onOpened: { tplName.text = input.text.trim().replace(/\s+/g, " ").substring(0, 20); tplName.forceActiveFocus(); tplName.selectAll() }
        onAccepted: controller.addTemplate(tplName.text, input.text)
        contentItem: ColumnLayout {
            spacing: 8
            Text { textFormat: Text.PlainText; text: "지금 입력한 요청을 저장합니다. 입력창에서 /를 치면 이름이나 내용으로 찾아 불러옵니다."; wrapMode: Text.Wrap; Layout.fillWidth: true
                   color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
            AppTextField { id: tplName; objectName: "tplName"; Layout.fillWidth: true; placeholderText: "이름"; font.family: Theme.fontFamily }
        }
        background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.border }
    }

    FileDialog {
        id: fileDlg
        title: "첨부할 파일 고르기"
        fileMode: FileDialog.OpenFiles
        nameFilters: ["지원 파일 (*.xlsx *.csv *.tsv *.pdf *.docx *.pptx *.hwpx *.html *.htm *.mht *.mhtml *.txt *.md *.png *.jpg *.jpeg *.gif *.webp *.bmp *.tif *.tiff *.ico *.svg)", "모든 파일 (*)"]
        onAccepted: controller.addFiles(selectedFiles)
    }

    ColumnLayout {
        id: col
        x: 20; y: 14; width: root.width - 40; spacing: 8

        Flow {
            objectName: "attachList"
            Layout.fillWidth: true; spacing: 6; visible: attachModel.count > 0
            Repeater {
                model: attachModel
                Rectangle {
                    radius: Theme.radius; color: Theme.toolBg; border.color: Theme.border
                    width: chip.implicitWidth + 16; height: 30
                    RowLayout {
                        id: chip; anchors.centerIn: parent; spacing: 6
                        Icon { name: "clip"; size: 14; color: Theme.sub }
                        Text { textFormat: Text.PlainText; text: name + "  · " + kind + (state === "읽는 중" ? " (읽는 중…)" : "")
                               color: Theme.text; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                        Icon { objectName: "attachRemove"; name: "x"; size: 12; color: Theme.sub
                               MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.PointingHandCursor
                                           onClicked: controller.removeAttachment(index)
                                           Accessible.role: Accessible.Button; Accessible.name: "첨부 빼기: " + name } }
                    }
                    MouseArea { anchors.fill: parent; z: -1; cursorShape: Qt.PointingHandCursor
                                onClicked: controller.previewAttachment(index) }
                }
            }
        }

        Rectangle {
            id: box
            Layout.fillWidth: true
            implicitHeight: inner.implicitHeight + 16
            radius: Theme.radiusCard; color: Theme.panel
            border.width: input.activeFocus ? 2 : 1
            border.color: input.activeFocus ? Theme.accent : Theme.line2
            ColumnLayout {
                id: inner
                x: 12; y: 8; width: box.width - 24; spacing: 2
                ScrollView {
                    id: scroll
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(Math.max(input.contentHeight + 12, 36), 140)
                    TextArea {
                        id: input
                        objectName: "inputText"
                        enabled: !controller.readOnly
                        placeholderText: controller.readOnly ? "이전 대화는 읽기만 가능합니다. '새 대화'로 이어가세요."
                                         : "요청을 입력하세요"
                        wrapMode: TextArea.Wrap
                        color: Theme.text; placeholderTextColor: Theme.sub
                        selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
                        font.family: Theme.fontFamily; font.pixelSize: Theme.fs
                        leftPadding: 2; rightPadding: 2; topPadding: 6; bottomPadding: 6
                        background: Item {
                            Repeater {
                                model: root.chipRects
                                Rectangle { objectName: "mentionChip"; x: modelData.x; y: modelData.y; width: modelData.width; height: modelData.height
                                            radius: 6; color: Theme.accentWeak; border.color: Theme.accent }
                            }
                        }
                        onTextChanged: { if (!root._setting) { root.browsing = false; controller.historyReset() } root.updateMention(); root.updateSlash(); Qt.callLater(root.updateChips) }
                        onWidthChanged: Qt.callLater(root.updateChips)
                        onCursorPositionChanged: root.updateMention()
                        Accessible.name: "요청 입력"
                        Accessible.role: Accessible.EditableText
                        Keys.onPressed: (e) => {
                            if ((e.key === Qt.Key_Backspace || e.key === Qt.Key_Delete) && !input.inputMethodComposing
                                    && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) {
                                if (root.removeChip(e.key === Qt.Key_Backspace)) { e.accepted = true; return }
                            }
                            if (slash.opened && root.slashItems.length === 0 && e.key === Qt.Key_Escape) { slash.close(); e.accepted = true; return }
                            if (slash.opened && root.slashItems.length > 0) {
                                if (e.key === Qt.Key_Down) { slashList.currentIndex = Math.min(slashList.currentIndex + 1, root.slashItems.length - 1); e.accepted = true; return }
                                if (e.key === Qt.Key_Up) { slashList.currentIndex = Math.max(slashList.currentIndex - 1, 0); e.accepted = true; return }
                                if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Tab) && !input.inputMethodComposing) {
                                    root.pickSlash(slashList.currentIndex); e.accepted = true; return
                                }
                                if (e.key === Qt.Key_Escape) { slash.close(); e.accepted = true; return }
                            }
                            if (!mention.opened && !(e.modifiers & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier))) {
                                if (e.key === Qt.Key_Up && (input.text.length === 0 || root.browsing)) {
                                    var pv = controller.historyPrev(input.text); root.setFromHistory(pv); root.browsing = true; e.accepted = true; return
                                }
                                if (e.key === Qt.Key_Down && root.browsing) {
                                    root.setFromHistory(controller.historyNext()); root.browsing = true; e.accepted = true; return
                                }
                            }
                            if (mention.opened) {
                                if (e.key === Qt.Key_Down) { mentionList.currentIndex = Math.min(mentionList.currentIndex + 1, root.mentionItems.length - 1); e.accepted = true; return }
                                if (e.key === Qt.Key_Up) { mentionList.currentIndex = Math.max(mentionList.currentIndex - 1, 0); e.accepted = true; return }
                                if (e.key === Qt.Key_Right && !(e.modifiers & Qt.ShiftModifier)) {
                                    var n = root.mentionItems[mentionList.currentIndex].actions.length
                                    root.mentionAct = Math.min(root.mentionAct + 1, n - 1); e.accepted = true; return
                                }
                                if (e.key === Qt.Key_Left && !(e.modifiers & Qt.ShiftModifier)) {
                                    root.mentionAct = Math.max(root.mentionAct - 1, 0); e.accepted = true; return
                                }
                                if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Tab) && !input.inputMethodComposing) {
                                    root.pickMention(mentionList.currentIndex); e.accepted = true; return
                                }
                                if (e.key === Qt.Key_Escape) { mention.close(); e.accepted = true; return }
                            }
                            if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !(e.modifiers & Qt.ShiftModifier)) {
                                if (input.inputMethodComposing) { e.accepted = false; return }  // 한글 조합 확정 중이면 전송하지 않음
                                e.accepted = true
                                root.submit()
                            } else if (e.matches(StandardKey.Paste) && controller.clipboardHasAttachable()) {
                                e.accepted = true
                                controller.pasteFromClipboard()
                            } else if (e.matches(StandardKey.Paste) && controller.pasteLongText()) {
                                e.accepted = true   // 긴 글은 첨부로 접었다
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true; spacing: 6
                    AppButton { iconName: "clip"; iconSize: 18; plain: true; enabled: !controller.readOnly; onClicked: fileDlg.open()
                                topPadding: 5; bottomPadding: 5; leftPadding: 8; rightPadding: 8
                                ToolTip.visible: hovered; ToolTip.text: "파일 첨부 (끌어다 놓기·붙여넣기도 됩니다)" }
                    AppButton { objectName: "btnTemplate"; iconName: "star"; iconSize: 18; plain: true; enabled: !controller.readOnly
                                onClicked: { if (input.text.trim().length === 0) controller.toast("저장할 요청을 먼저 입력하세요."); else tplDlg.open() }
                                topPadding: 5; bottomPadding: 5; leftPadding: 8; rightPadding: 8
                                ToolTip.visible: hovered; ToolTip.text: "지금 입력한 요청을 자주 쓰는 요청으로 저장 (입력창에서 /로 불러오기)" }
                    AppButton { objectName: "btnPrecise"; text: "더 똑똑하게"; plain: !controller.precise; primary: controller.precise
                                enabled: !controller.readOnly && !controller.busy
                                topPadding: 5; bottomPadding: 5; leftPadding: 10; rightPadding: 10
                                onClicked: controller.setPrecise(!controller.precise)
                                Accessible.name: "더 똑똑한 AI에게 맡기기"
                                ToolTip.visible: hovered; ToolTip.delay: 400
                                ToolTip.text: controller.precise ? "켜짐: 다음 요청 하나를 더 똑똑한 AI(" + controller.preciseModelLabel + ")가 처리합니다. 보내면 자동으로 꺼집니다."
                                                                 : "어려운 일일 때 켜고 보내면, 그 요청 하나만 더 똑똑한 AI(" + controller.preciseModelLabel + ")에게 맡깁니다. " + controller.aiInfo.precise_cost }
                    AppButton { objectName: "btnHelp"; iconName: "help"; iconSize: 18; plain: true; active: help.opened
                                topPadding: 5; bottomPadding: 5; leftPadding: 8; rightPadding: 8
                                onClicked: help.opened ? help.close() : help.open()
                                Accessible.name: "입력창 사용법"
                                ToolTip.visible: hovered && !help.opened; ToolTip.text: "입력창 사용법"
                                Popup {
                                    id: help; objectName: "helpPopup"
                                    y: -height - 8; padding: 14; width: Math.min(root.width - 40, 430)
                                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                                    background: Rectangle { radius: Theme.radiusCard; color: Theme.panel; border.color: Theme.line2 }
                                    contentItem: GridLayout {
                                        columns: 2; columnSpacing: 14; rowSpacing: 7
                                        Repeater {
                                            model: ["Enter", "보내기", "Shift+Enter", "줄바꿈", "@", "AI가 쓸 창 고르기 (←→ 조작·참조·해제)",
                                                    "/", "자주 쓰는 요청 불러오기 (☆ 단추로 저장)", "↑ / ↓", "이전에 보낸 요청 다시 쓰기",
                                                    "Ctrl+Shift+W", "사용 중인 창 관리", "Ctrl+.", "중지", "Ctrl+Alt+Q", "비상정지 (어디에서나)"]
                                            Text {
                                                textFormat: Text.PlainText
                                                readonly property bool isKey: index % 2 === 0
                                                Layout.fillWidth: !isKey
                                                text: modelData; wrapMode: Text.Wrap
                                                color: isKey ? Theme.accent : Theme.text; font.bold: isKey
                                                font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
                                            }
                                        }
                                    }
                                }
                    }
                    Item { Layout.fillWidth: true }
                    AppButton {
                        text: controller.busy ? "중지" : "보내기"
                        iconName: controller.busy ? "stop" : "send"
                        primary: !controller.busy; danger: controller.busy
                        enabled: controller.busy || (!controller.readOnly && (input.text.trim().length > 0 || attachModel.count > 0))
                        onClicked: controller.busy ? controller.stop() : root.submit()
                    }
                }
            }
        }
    }
}
