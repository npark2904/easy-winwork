pragma Singleton
import QtQuick

// 화면 색·모양 토큰. 테마 하나 = palettes 안의 항목 하나. 화면 부품은 Theme.<이름>만 쓴다(값을 직접 쓰지 않는다).
// 새 테마: palettes에 항목을 더하고 labels에 이름을 붙이면 설정의 "화면 테마"에 나타난다. 설명: doc/design/DESIGN.md
QtObject {
    id: root
    property string name: "quiet"                       // 설정 theme 값
    readonly property var names: ["quiet", "fluent", "dark"]
    // 설정 창에서 고를 수 있는 값: 위 테마들 + "system"(윈도우의 밝게/어둡게 설정을 따름. Main.qml이 quiet/dark로 바꿔 name에 넣는다)
    readonly property var choices: names.concat(["system"])
    readonly property var labels: ({ quiet: "조용한 밝은 화면", fluent: "Windows 11 풍 (파랑)", dark: "어두운 화면", system: "윈도우 설정 따르기 (밝음/어둠)" })
    property real scale: 1.0                            // 글자 크기 배율(설정 font_scale/100)

    readonly property var palettes: ({
        quiet: {
            bg: "#ffffff", panel: "#ffffff", side: "#f7f7f5", border: "#e8e8e4", line2: "#d9d9d3",
            text: "#1c1c1a", sub: "#6f6f68", hover: "#efefeb", toolBg: "#f6f6f3", codeBg: "#f6f6f3",
            accent: "#0d7a6b", accentHover: "#0a6a5d", accentDown: "#08594e", accentInk: "#ffffff", accentWeak: "#e6f3f1",
            me: "#efefeb", meText: "#1c1c1a", meChip: "#e2e2dc",
            ok: "#138a4a", warn: "#a15c00", warnBg: "#fff6e0",
            danger: "#c4321f", dangerHover: "#d4432f", dangerDown: "#a82a19", dangerBg: "#fdecea", dangerInk: "#ffffff",
            r: 8, rc: 12, rb: 14, stepMono: false, aiCard: false, avBg: "#0d7a6b", avFg: "#ffffff", toast: "#2b2b28"
        },
        fluent: {
            bg: "#f3f3f3", panel: "#ffffff", side: "#eaeaea", border: "#e3e3e3", line2: "#cfcfcf",
            text: "#1a1a1a", sub: "#5f5f5f", hover: "#dcdcdc", toolBg: "#f7f7f7", codeBg: "#f3f3f3",
            accent: "#0f6cbd", accentHover: "#0c5da5", accentDown: "#0a4f8d", accentInk: "#ffffff", accentWeak: "#e3effa",
            me: "#0f6cbd", meText: "#ffffff", meChip: "#0a5aa8",
            ok: "#107c10", warn: "#9d5d00", warnBg: "#fff4ce",
            danger: "#c42b1c", dangerHover: "#d43c2d", dangerDown: "#a82418", dangerBg: "#fde7e9", dangerInk: "#ffffff",
            r: 6, rc: 8, rb: 8, stepMono: false, aiCard: true, avBg: "#ffffff", avFg: "#0f6cbd", toast: "#2b2b2b"
        },
        dark: {
            bg: "#0e1116", panel: "#151a21", side: "#0b0e12", border: "#232a33", line2: "#2f3945",
            text: "#e6e9ee", sub: "#8b95a3", hover: "#1b222b", toolBg: "#10151b", codeBg: "#0b0f14",
            accent: "#3dd6a5", accentHover: "#5be3b9", accentDown: "#2bb98c", accentInk: "#06251c", accentWeak: "#133a2f",
            me: "#1b222b", meText: "#e6e9ee", meChip: "#27303b",
            ok: "#3dd6a5", warn: "#e0b04a", warnBg: "#2e2812",
            danger: "#ff6b5e", dangerHover: "#ff8277", dangerDown: "#e0564a", dangerBg: "#3a1a18", dangerInk: "#1a0805",
            r: 7, rc: 10, rb: 12, stepMono: true, aiCard: false, avBg: "#133a2f", avFg: "#3dd6a5", toast: "#2b3440"
        }
    })
    readonly property var p: palettes[name] || palettes.quiet

    // 글꼴·크기(테마와 무관). 크기 종류는 4단계 이내: 제목 16, 본문 14, 보조 12, 아주 작게 11
    readonly property string fontFamily: "Segoe UI"       // 한글은 Windows가 맑은 고딕으로 이어 붙인다
    readonly property string monoFamily: "Consolas"
    readonly property int fs: Math.round(14 * scale)
    readonly property int fsSmall: Math.round(12 * scale)
    readonly property int fsTitle: Math.round(16 * scale)
    readonly property string stepFamily: p.stepMono ? monoFamily : fontFamily
    // 간격(4의 배수, DESIGN.md 3장). 새 화면은 숫자 대신 이것을 쓴다
    readonly property int gapXs: 4
    readonly property int gapS: 8
    readonly property int gapM: 12
    readonly property int gapL: 16

    readonly property color bg: p.bg
    readonly property color panel: p.panel
    readonly property color side: p.side
    readonly property color border: p.border
    readonly property color line2: p.line2
    readonly property color text: p.text
    readonly property color sub: p.sub
    readonly property color hover: p.hover
    readonly property color toolBg: p.toolBg
    readonly property color codeBg: p.codeBg
    readonly property color accent: p.accent
    readonly property color accentHover: p.accentHover
    readonly property color accentDown: p.accentDown
    readonly property color accentInk: p.accentInk
    readonly property color accentWeak: p.accentWeak
    readonly property color userBubble: p.me
    readonly property color userText: p.meText
    readonly property color userChip: p.meChip
    readonly property color ok: p.ok
    readonly property color warn: p.warn
    readonly property color warnBg: p.warnBg
    readonly property color danger: p.danger
    readonly property color dangerHover: p.dangerHover
    readonly property color dangerDown: p.dangerDown
    readonly property color errBg: p.dangerBg
    readonly property color dangerInk: p.dangerInk
    readonly property color toastBg: p.toast
    readonly property color avatarBg: p.avBg
    readonly property color avatarFg: p.avFg
    readonly property bool aiCard: p.aiCard    // AI 답변을 카드로 감쌀지(false면 본문 그대로)
    readonly property int radius: p.r          // 버튼·작은 요소
    readonly property int radiusCard: p.rc     // 카드·입력창
    readonly property int radiusBubble: p.rb   // 말풍선
    readonly property bool dark: name === "dark"
}
