import QtQuick
import QtQuick.Controls.Basic

// 드롭다운: 둥근 모서리·포인트 색 초점. 직접 입력(editable)도 그대로 지원한다.
ComboBox {
    id: c
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fs
    implicitHeight: 36
    Component.onCompleted: if (editable && contentItem && contentItem.background !== undefined) contentItem.background = null
    leftPadding: 10
    rightPadding: 30
    indicator: Icon {
        x: c.width - width - 10; y: (c.height - height) / 2
        name: "down"; size: 14; color: Theme.sub
    }
    background: Rectangle {
        implicitWidth: 120; implicitHeight: 36
        radius: Theme.radius
        color: c.enabled ? Theme.panel : Theme.toolBg
        border.width: c.activeFocus || c.popup.visible ? 2 : 1
        border.color: c.activeFocus || c.popup.visible ? Theme.accent : Theme.line2
    }
    delegate: ItemDelegate {
        id: d
        width: c.width
        implicitHeight: 34
        highlighted: c.highlightedIndex === index
        text: c.textRole ? (Array.isArray(c.model) ? modelData[c.textRole] : model[c.textRole]) : modelData
        contentItem: Text {
            textFormat: Text.PlainText
            text: d.text; font: c.font; color: Theme.text; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle { radius: Theme.radius - 2; color: d.highlighted || d.hovered ? Theme.hover : Qt.alpha(Theme.hover, 0) }
    }
    popup: Popup {
        y: c.height + 2
        width: c.width
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 280)
        padding: 4
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: c.popup.visible ? c.delegateModel : null
            currentIndex: c.highlightedIndex
            ScrollIndicator.vertical: ScrollIndicator { }
        }
        background: Rectangle { radius: Theme.radiusCard - 2; color: Theme.panel; border.color: Theme.line2 }
    }
}
