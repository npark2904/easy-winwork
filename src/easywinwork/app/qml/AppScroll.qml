import QtQuick
import QtQuick.Controls.Basic

// 스크롤 영역: 스크롤바가 내용 위에 겹치지 않게 오른쪽에 자리를 비워 둔다. 안의 내용 너비는 availableWidth를 쓴다.
ScrollView {
    id: s
    clip: true
    contentWidth: availableWidth
    rightPadding: 14
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
}
