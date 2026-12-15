import QtQuick

// 승인 카드의 설명 한 줄. "화면 값이 다름" 줄은 주의로 강조한다.
Text {
    textFormat: Text.PlainText
    property string line: ""
    readonly property bool diff: line.indexOf("화면 값이 다름") >= 0
    text: (diff ? "주의 · " : "") + line
    wrapMode: Text.Wrap
    color: diff ? Theme.danger : Theme.sub
    font.bold: diff
    font.family: Theme.fontFamily; font.pixelSize: Theme.fsSmall + 1
}
