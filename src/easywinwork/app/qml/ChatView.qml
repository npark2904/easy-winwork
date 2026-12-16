import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

Item {
    id: root
    property bool stick: true
    // 맨 끝에서 떨어진 거리(px). 조금 올린 정도로는 단추를 띄우지 않는다
    readonly property real fromBottom: Math.max(0, list.originY + list.contentHeight + list.bottomMargin - list.contentY - list.height)
    readonly property int followWithin: 40    // 이 안에서 멈추면 계속 새 내용을 따라간다
    readonly property int buttonBeyond: 200   // 이보다 멀어졌을 때만 '새 내용' 단추

    objectName: "chatView"
    function follow() { if (root.stick) list.positionViewAtEnd() }
    function toTop() { root.stick = false; list.positionViewAtBeginning() }

    ListView {
        id: list
        objectName: "chatList"
        anchors.top: parent.top; anchors.bottom: parent.bottom
        width: Math.round(Math.min(root.width - 24, 934))
        x: Math.round((root.width - width) / 2)
        rightMargin: 14   // 스크롤바 자리: 내용 위에 겹치지 않게
        topMargin: 16; bottomMargin: 16
        spacing: 12
        clip: true
        model: chatModel
        boundsBehavior: Flickable.StopAtBounds
        cacheBuffer: 2000
        onMovementEnded: root.stick = root.fromBottom <= root.followWithin
        onContentHeightChanged: if (root.stick) Qt.callLater(list.positionViewAtEnd)
        ScrollBar.vertical: ScrollBar { }
        WheelHandler {   // Ctrl+휠: 글자 크기
            acceptedModifiers: Qt.ControlModifier
            onWheel: (e) => controller.changeFontScale(e.angleDelta.y > 0 ? 1 : -1)
        }

        delegate: Loader {
            id: ld
            width: ListView.view.width - ListView.view.leftMargin - ListView.view.rightMargin
            sourceComponent: {
                switch (model.kind) {
                case "user": return userC
                case "ai": return aiC
                case "progress": return progC
                case "ask": return askC
                case "approve": return apprC
                case "pick": return pickC
                case "window_ask": return winAskC
                case "image": return imgC
                case "notice": return noticeC
                case "error": return errC
                case "footer": return footC
                }
                return null
            }

            // 항목 종류별 부품. 이 안에서 model.<role>로 값을 읽는다(delegate 범위).
            Component { id: userC; UserBubble { text: model.text || ""; attachments: model.attachments || [] } }
            Component { id: aiC; AiMessage { blocksModel: model.blocks; fullText: model.text || ""; streaming: !!model.streaming
                                isLast: list.count >= 0 && !controller.busy && controller.isLastAi(model.index) } }
            Component { id: progC; ProgressRow { steps: model.steps || []; title: model.text || ""; phase: model.state || ""; note: model.summary || "" } }
            Component { id: askC; AskCard { cardId: model.cardId || ""; state: model.state || "active"; summary: model.summary || ""; payload: model.payload || ({}) } }
            Component { id: apprC; ApproveCard { cardId: model.cardId || ""; state: model.state || "active"; summary: model.summary || ""; payload: model.payload || ({}) } }
            Component { id: winAskC; WindowAskCard { cardId: model.cardId || ""; state: model.state || "active"; summary: model.summary || ""; payload: model.payload || ({}) } }
            Component { id: pickC; PickCard { cardId: model.cardId || ""; state: model.state || "active"; summary: model.summary || ""; payload: model.payload || ({}) } }
            Component {
                id: imgC
                Item {
                    implicitHeight: pic.height + (cap.visible ? cap.height + 6 : 0)
                    Image {
                        id: pic
                        source: "image://eww/" + (model.imageId || "")
                        width: Math.min(sourceSize.width, parent.width * 0.7)
                        height: sourceSize.width > 0 ? width * sourceSize.height / sourceSize.width : 0
                        fillMode: Image.PreserveAspectFit
                        cache: false
                    }
                    Text { textFormat: Text.PlainText; id: cap; visible: (model.text || "").length > 0; anchors.top: pic.bottom; anchors.topMargin: 6
                           text: model.text || ""; color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                }
            }
            Component {
                id: noticeC
                Item {
                    implicitHeight: nb.height
                    Rectangle {
                        id: nb
                        x: Math.round((parent.width - width) / 2)
                        width: Math.round(Math.min(parent.width, nt.implicitWidth + 50 + (act.visible ? act.width + 8 : 0)))
                        height: Math.ceil(Math.max(nt.implicitHeight + 12, act.visible ? act.height + 10 : 0)); radius: Theme.radius
                        color: model.level === "info" ? Theme.toolBg : Theme.warnBg
                        Icon { x: 10; anchors.verticalCenter: parent.verticalCenter; size: 14
                               name: model.level === "info" ? "info" : "alert"; color: model.level === "info" ? Theme.sub : Theme.warn }
                        AppButton { id: act; objectName: "noticeAction"; visible: (model.action || "") === "settings_ai"; text: "설정 열기"
                                    anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                                    topPadding: 3; bottomPadding: 3; leftPadding: 10; rightPadding: 10; font.pixelSize: Theme.fsSmall
                                    onClicked: Window.window.openSettingsAt("ai") }
                        Text { textFormat: Text.PlainText; id: nt; x: 30; anchors.verticalCenter: parent.verticalCenter; width: Math.min(implicitWidth, parent.width - 40 - (act.visible ? act.width + 8 : 0))
                               wrapMode: Text.Wrap
                               text: model.text || ""
                               color: Theme.text; font.pixelSize: Theme.fsSmall + 1; font.family: Theme.fontFamily }
                    }
                }
            }
            Component {
                id: errC
                Item {
                    implicitHeight: er.height
                    Rectangle {
                        id: er
                        width: Math.floor(parent.width); height: Math.ceil(et.implicitHeight) + 24; radius: Theme.radiusCard
                        color: Theme.errBg; border.color: Theme.danger
                        Icon { x: 16; y: 14; name: "x"; size: 16; color: Theme.danger; weight: 2.4 }
                        Text { textFormat: Text.PlainText; id: et; x: 40; y: 12; width: parent.width - 56; wrapMode: Text.Wrap
                               text: (model.text || ""); color: Theme.text; font.pixelSize: Theme.fs; font.family: Theme.fontFamily }
                    }
                }
            }
            Component {
                id: footC
                Item {
                    id: footItem
                    property var bks: model.backups || []   // 이번 요청에서 만든 편집 전 백업(F9): "편집 전 백업 [보기]"
                    implicitHeight: footCol.implicitHeight
                    Column {
                        id: footCol
                        width: parent.width
                        spacing: Theme.gapXs
                        Text { textFormat: Text.PlainText; id: ft; width: parent.width; visible: text.length > 0; text: model.text || ""; color: Theme.sub
                               font.pixelSize: Theme.fsSmall - 1; font.family: Theme.fontFamily; horizontalAlignment: Text.AlignRight }
                        Repeater {
                            model: footItem.bks
                            Row {
                                x: footCol.width - width
                                spacing: Theme.gapS
                                Text { textFormat: Text.PlainText; anchors.verticalCenter: parent.verticalCenter
                                       text: "편집 전 백업" + (modelData.title ? " · " + modelData.title : "")
                                       width: Math.min(implicitWidth, footCol.width * 0.6); elide: Text.ElideRight
                                       color: Theme.sub; font.pixelSize: Theme.fsSmall; font.family: Theme.fontFamily }
                                AppButton { objectName: "backupView"; text: "보기"; font.pixelSize: Theme.fsSmall
                                            topPadding: Theme.gapXs; bottomPadding: Theme.gapXs; leftPadding: Theme.gapM; rightPadding: Theme.gapM
                                            onClicked: controller.openEditBackup(modelData.id) }
                            }
                        }
                    }
                }
            }
        }
    }

    AppButton {
        objectName: "newContent"
        visible: !root.stick && root.fromBottom > root.buttonBeyond
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 10 }
        text: "새 내용"; iconName: "arrowdown"; primary: true
        onClicked: { root.stick = true; list.positionViewAtEnd() }
    }

    Column {
        visible: list.count === 0
        anchors.centerIn: parent
        spacing: 8
        Text { textFormat: Text.PlainText; anchors.horizontalCenter: parent.horizontalCenter; text: "무엇을 도와드릴까요?"
               font.pixelSize: 22; font.bold: true; color: Theme.text; font.family: Theme.fontFamily }
        Text { textFormat: Text.PlainText; anchors.horizontalCenter: parent.horizontalCenter
               text: controller.targetTitle.length > 0 ? "사용 중인 창: " + controller.targetTitle + "\n예) 현재 화면을 알려줘 / @이름 으로 창을 지정할 수도 있습니다."
                                                       : "아래의 '창 추가'(또는 입력창에서 @)로 AI가 쓸 창을 고르세요.\n창을 안 골라도 요청하면 AI가 어느 창인지 물어봅니다."
               horizontalAlignment: Text.AlignHCenter
               color: Theme.sub; font.pixelSize: Theme.fs; font.family: Theme.fontFamily }
    }
}
