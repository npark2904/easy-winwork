import QtQuick

// 선 아이콘(그림 모양은 app/icons.py의 PATHS). 색은 color로, 크기는 size로 바꾼다. 이모지 대신 쓴다.
Item {
    id: root
    property string name: ""
    property color color: Theme.text
    property int size: 18
    property real weight: 2        // 24칸 기준 선 굵기
    property bool filled: false
    property bool spin: false
    implicitWidth: size; implicitHeight: size
    width: size; height: size

    function hex(v) { var h = Math.round(v * 255).toString(16); return h.length < 2 ? "0" + h : h }

    Image {
        id: img
        anchors.fill: parent
        source: root.name.length > 0 ? "image://icon/" + root.name + "/" + hex(root.color.r) + hex(root.color.g) + hex(root.color.b)
                                       + "/" + root.weight + (root.filled ? "/f" : "") : ""
        sourceSize: Qt.size(root.size * 3, root.size * 3)   // 확대 화면(배율)에서도 또렷하게
        smooth: true; mipmap: true
        fillMode: Image.PreserveAspectFit
        opacity: root.color.a
        RotationAnimator on rotation { running: root.spin; from: 0; to: 360; duration: 900; loops: Animation.Infinite }
    }
}
