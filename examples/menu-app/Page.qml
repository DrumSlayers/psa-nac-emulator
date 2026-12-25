// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick 2.2
import UiKit 1.0

// A page of your own inside the NAC's applications menu, loaded by the Loader menu.awk adds.
// Colours and font are the factory ones, read at run time: day and night follow by themselves.
Rectangle {
    id: page
    color: Style.ambiance.global_content_background_color
    property int taps: 0

    Text {
        id: title
        anchors.centerIn: parent
        color: Style.ambiance.global_text_button_font_color_up
        font.family: Style.ambiance.font_1
        font.pixelSize: 56
        text: "Hello from my app"
    }
    Text {
        anchors.top: title.bottom
        anchors.topMargin: 20
        anchors.horizontalCenter: parent.horizontalCenter
        color: Style.ambiance.color_major
        font.family: Style.ambiance.font_1
        font.pixelSize: 32
        text: "taps: " + page.taps
    }
    MouseArea { anchors.fill: parent; onClicked: page.taps += 1 }

    Rectangle { // back to the menu
        anchors { left: parent.left; top: parent.top; margins: 24 }
        width: 200; height: 72; radius: 4
        color: back.pressed ? Style.ambiance.global_button_background_color_down : Style.ambiance.color_5
        Text {
            anchors.centerIn: parent
            color: Style.ambiance.global_text_button_font_color_up
            font.family: Style.ambiance.font_1
            font.pixelSize: 24
            text: "Back"
        }
        MouseArea { id: back; anchors.fill: parent; onClicked: page.parent.active = false }
    }
}
