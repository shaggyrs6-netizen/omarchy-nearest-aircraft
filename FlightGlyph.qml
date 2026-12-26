import QtQuick
import qs.Commons
import qs.Commons as Commons

// Original top-down profiles. Unknown aircraft get the generic swept wing.
Item {
    id: root
    required property var plane
    readonly property string typeCode: plane ? String(plane.aircraftType || "") : ""
    readonly property string shape: /^(R22|R44|R66|B06|B407|EC|AS3|H60|S76|A139|H145|UH)/.test(typeCode) ? "rotor"
        : /^(C17$|C5|C130|C30J|A400|K35|C27)/.test(typeCode) ? "transport"
        : /^(F15|F16|F18|F22|F35|EUFI|RFAL)/.test(typeCode) ? "fighter"
        : /^(C1[578]|C20|C21|PA|BE|SR2|DA4|PC12)/.test(typeCode) ? "light"
        : /^(GL|G[2567]|C5[256]|CL[36]|E55|FA[578]|LJ)/.test(typeCode) ? "jet" : "airliner"
    readonly property real course: plane ? (typeof plane.trackDeg === "number" ? plane.trackDeg :
                                            typeof plane.headingDeg === "number" ? plane.headingDeg : 0) : 0
    readonly property color ink: Commons.Color.accent
    implicitWidth: Style.space(68)
    implicitHeight: implicitWidth
    Rectangle {
        anchors.fill:parent
        color:Qt.alpha(root.ink,.08)
        border.color:Qt.alpha(root.ink,.28)
        radius:width/2
        Repeater {
            model:12
            Item {
                required property int index
                anchors.fill:parent
                rotation:index*30
                Rectangle { anchors.horizontalCenter:parent.horizontalCenter; y:2; width:1; height:index%3 ? 2 : 5; color:root.ink; opacity:index%3 ? .35 : .8 }
            }
        }
    }
    Canvas {
        id:icon
        anchors.fill:parent
        rotation:root.course
        Behavior on rotation { RotationAnimation { duration:Style.duration(200); direction:RotationAnimation.Shortest; easing.type:Easing.OutCubic } }
        Connections {
            target:root
            function onShapeChanged() { icon.requestPaint() }
            function onInkChanged() { icon.requestPaint() }
        }
        onPaint: {
            var c=getContext("2d")
            c.reset()
            c.translate(width/2,height/2)
            c.scale(width/76,height/76)
            c.fillStyle=root.ink
            var outline={
                airliner:[0,-27, 2,-24, 3,-18, 3,-8, 24,5, 26,10, 3,3, 2,17, 10,23, 10,26, 1,23, 0,26],
                jet:[0,-27, 2,-22, 2,-7, 24,8, 24,12, 2,4, 2,17, 10,23, 10,25, 0,22],
                fighter:[0,-27, 3,-15, 4,-5, 7,-11, 8,-2, 21,11, 21,15, 7,12, 13,22, 4,20, 3,23, 0,22],
                light:[0,-20, 3,-19, 4,-8, 26,-7, 27,-3, 26,0, 4,1, 1,16, 10,18, 10,22, 0,21],
                transport:[0,-27, 4,-23, 5,-8, 27,2, 27,8, 5,4, 3,16, 13,21, 13,25, 0,22],
                rotor:[0,-15, 5,-12, 6,-4, 4,7, 2,10, 1,22, 6,23, 6,25, 0,24]
            }[root.shape]
            for(var side=0;side<2;side++) {
                c.scale(-1,1)
                c.beginPath()
                for(var i=0;i<outline.length;i+=2) c.lineTo(outline[i],outline[i+1])
                c.closePath()
                c.fill()
                if (root.shape==="airliner" || root.shape==="transport") c.fillRect(10,-6,4,9)
                if (root.shape==="transport") c.fillRect(18,-4,3,9)
                if (root.shape==="jet") c.fillRect(3,9,3,8)
                if (root.shape==="light") c.fillRect(0,-21,9,1)
            }
            if (root.shape==="rotor") {
                c.rotate(.6)
                c.fillRect(-25,-1,50,2)
                c.fillRect(-1,-25,2,50)
            }
        }
    }
}
