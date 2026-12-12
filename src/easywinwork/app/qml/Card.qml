import QtQuick

Rectangle {
    id: c
    property color tint: Theme.panel
    property color edge: Theme.border
    property int edgeWidth: 1
    radius: Theme.radiusCard
    color: tint
    border.color: edge
    border.width: edgeWidth
}
