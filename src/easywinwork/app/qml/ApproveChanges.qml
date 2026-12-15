import QtQuick
import QtQuick.Layouts

// 코드 승인 카드의 '바뀌는 것'(F13). 짧은 AI 호출이 코드를 읽고 만든 표시용 목록이다(안전 판단의 근거가 아님).
// 모르는 칸은 무시하고, 모르는 effect는 '기타'. 삭제·보내기·저장은 위험 색 + 글자로 표시한다.
// 위험 종류(risks)는 우리 코드의 글자 검사 결과이고, 요약에 빠진 것(warn)이 있으면 경고 줄을 보인다.
ColumnLayout {
    id: box
    property var changes: ({})
    readonly property var known: ["읽기", "추가", "바꾸기", "삭제", "이동", "보내기/제출", "저장", "기타"]
    readonly property var dangerous: ["삭제", "보내기/제출", "저장"]
    function eff(e) { return known.indexOf(e) >= 0 ? e : "기타" }
    function itemText(it) {
        var t = (it.target || "") + (it.detail ? " — " + it.detail : "")
        if (it.count) t += " (" + it.count + "곳)"
        if (it.before || it.after) t += "  " + (it.before || "") + " → " + (it.after || "")
        return t
    }
    spacing: 6

    Text {
        textFormat: Text.PlainText
        objectName: "changesSummary"
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: box.changes.summary || ""
        color: Theme.text; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
    }
    Repeater {
        model: box.changes.groups || []
        ColumnLayout {
            Layout.fillWidth: true; spacing: 3
            Text { textFormat: Text.PlainText; visible: !!modelData.title; text: modelData.title || ""; Layout.fillWidth: true; elide: Text.ElideRight
                   color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
            Repeater {
                model: modelData.items || []
                RowLayout {
                    Layout.fillWidth: true; spacing: 8
                    readonly property string e: box.eff(modelData.effect)
                    readonly property bool bad: box.dangerous.indexOf(e) >= 0
                    Rectangle {   // 종류 배지(위험 종류는 위험 색)
                        Layout.alignment: Qt.AlignTop
                        radius: 4; height: 20; Layout.preferredWidth: badge.implicitWidth + 12
                        color: parent.bad ? Theme.errBg : Theme.toolBg
                        border.color: parent.bad ? Theme.danger : Theme.border
                        Text { textFormat: Text.PlainText; id: badge; anchors.centerIn: parent; text: parent.parent.e
                               color: parent.parent.bad ? Theme.danger : Theme.sub; font.bold: parent.parent.bad
                               font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall }
                    }
                    Text { textFormat: Text.PlainText; objectName: "changesItem"; Layout.fillWidth: true; wrapMode: Text.Wrap; text: box.itemText(modelData)
                           color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1 }
                }
            }
        }
    }
    Text {
        textFormat: Text.PlainText
        visible: (box.changes.unsure || []).length > 0
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: "코드만 보고 알 수 없는 것: " + (box.changes.unsure || []).join(" · ")
        color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
    }
    Text {
        textFormat: Text.PlainText
        objectName: "changesRisks"
        visible: (box.changes.risks || []).length > 0
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: "코드 검사: " + (box.changes.risks || []).join("·") + " 동작이 들어 있습니다"
        color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
    }
    Text {
        textFormat: Text.PlainText
        objectName: "changesWarn"
        visible: (box.changes.warn || []).length > 0
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: "주의 · 요약에 빠진 동작이 있을 수 있습니다(" + (box.changes.warn || []).join("·") + "). 아래 코드를 확인하세요."
        color: Theme.danger; font.bold: true; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
    }
    Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: "AI가 코드를 읽고 만든 요약입니다. 승인하면 코드 전체가 실행됩니다."
        color: Theme.sub; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall
    }
}
