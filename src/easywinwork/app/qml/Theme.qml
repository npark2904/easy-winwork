pragma Singleton
import QtQuick

QtObject {
    property bool dark: false
    readonly property string fontFamily: "맑은 고딕"
    readonly property string monoFamily: "Consolas"
    readonly property int fs: 14
    readonly property int fsSmall: 12

    readonly property color bg: dark ? "#14161a" : "#f4f5f7"
    readonly property color panel: dark ? "#1b1e24" : "#ffffff"
    readonly property color side: dark ? "#181a1f" : "#eceef2"
    readonly property color border: dark ? "#2d313a" : "#dde1e7"
    readonly property color text: dark ? "#e6e8ec" : "#1b1f24"
    readonly property color sub: dark ? "#9aa1ad" : "#667085"
    readonly property color accent: "#2f6fed"
    readonly property color accentText: "#ffffff"
    readonly property color userBubble: "#2f6fed"
    readonly property color aiBubble: dark ? "#1f232a" : "#ffffff"
    readonly property color toolBg: dark ? "#23272f" : "#eef1f5"
    readonly property color codeBg: dark ? "#0f1115" : "#f1f3f6"
    readonly property color warnBg: dark ? "#3a2f12" : "#fff7e6"
    readonly property color warn: "#e09b00"
    readonly property color danger: "#d92d20"
    readonly property color ok: "#12a150"
    readonly property color errBg: dark ? "#3a1a18" : "#fdecea"
    readonly property color hover: dark ? "#272b33" : "#e3e7ee"
}
