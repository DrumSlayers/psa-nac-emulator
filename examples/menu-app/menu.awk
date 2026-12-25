# SPDX-License-Identifier: GPL-3.0-or-later
# Adds one button to the "My apps" tab of the NAC's applications menu, and the page it opens.
# The factory file (INTERNET_0006SkinLogic.qml, firmware 44.07.33.32) is not shipped: this makes a
# changed copy of your NAC's own. Exit 1 unless each of the four places was found exactly once.
#   awk -v dir=/opt/example -v label="My App" -f menu.awk FACTORY.qml > menu.qml
$0 == "    property bool myAppsTabVisibility: (InternetApi.features.tripComputer.available ||" {
    # the tab is there whatever the car's coding offers
    sub(/: \(/, ": true || (")
    d++
}
$0 == "        TabView {" {
    print "        Loader { // the page of the example"
    print "            id: examplePage"
    print "            anchors.fill: parent"
    print "            z: 100"
    print "            active: false"
    print "            source: \"file://" dir "/Page.qml\""
    print "        }"
    print ""
    a++
}
$0 == "                            } // smart grid" {
    print ""
    print "                                TwoToneButton { // the button of the example"
    print "                                    iconSource: \"file://" dir "/build/icon\""
    print "                                    text: \"" label "\""
    print "                                    onClicked: examplePage.active = true"
    print "                                }"
    c++
}
{ print }
$0 == "            id: tabView" {
    # nothing under the page gets a touch; the tabs stay when the page does not load
    print "            visible: examplePage.status !== Loader.Ready"
    b++
}
END { exit !(a == 1 && b == 1 && c == 1 && d == 1) }
