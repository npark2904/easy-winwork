import QtQuick

Rectangle {
    id: c
    property color tint: Theme.panel
    property color edge: Theme.border
    radius: 12
    color: tint
    border.color: edge
    border.width: 1
}
