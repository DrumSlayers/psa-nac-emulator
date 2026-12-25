// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick 2.5

Rectangle {
    color: "#101820"
    property int taps: 0

    Text {
        id: title
        anchors.centerIn: parent
        color: "white"
        font.pixelSize: 64
        text: "Hello from a native app"
    }
    Text {
        anchors.top: title.bottom
        anchors.topMargin: 24
        anchors.horizontalCenter: parent.horizontalCenter
        color: "#29a3ff"
        font.pixelSize: 36
        text: "taps: " + taps
    }
    Rectangle {
        width: 160; height: 160; radius: 80
        anchors.bottom: parent.bottom; anchors.bottomMargin: 60
        anchors.horizontalCenter: parent.horizontalCenter
        color: "#29a3ff"
        RotationAnimation on rotation { from: 0; to: 360; duration: 4000; loops: Animation.Infinite }
        Rectangle { width: 20; height: 60; color: "white"; anchors.horizontalCenter: parent.horizontalCenter }
    }
    MouseArea { anchors.fill: parent; onClicked: taps += 1 }
}
