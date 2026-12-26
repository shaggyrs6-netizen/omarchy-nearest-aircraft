import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "UiSafe.js" as Safe

BarWidget {
    id: root
    moduleName: "shaggyrs6.nearest-aircraft"
    settings: null // Omarchy supplies settings after attaching the bar.
    property bool settingsMode: false
    property var anchorItem: button
    readonly property var svc: bar && bar.shell ? bar.shell.serviceFor(moduleName) : null
    readonly property bool fresh: svc && svc.fresh
    readonly property var aircraft: fresh ? svc.aircraft : null
    readonly property color foreground: bar ? bar.barForeground : Commons.Color.foreground
    Translations { id:strings; directory:Qt.resolvedUrl("i18n") }
    property var pendingAlerts: []
    Connections {
        target: root.svc
        function onAlertRequested(kind, details) {
            if (root.svc.stateDirectory || root.svc.demo || root.pendingAlerts.length >= 8) return
            root.pendingAlerts.push(Safe.plain(strings.t("event."+kind)+" · "+details,128))
            if (!alertTimer.running) alertTimer.start()
        }
    }
    Timer {
        id: alertTimer
        interval: 1500
        triggeredOnStart: true
        repeat: true
        onTriggered: {
            if (!root.pendingAlerts.length || !root.svc || root.svc.demo || root.svc.pausing) {
                root.pendingAlerts=[]
                stop()
                return
            }
            Quickshell.execDetached(["/usr/bin/notify-send","--transient","--app-name=Nearest Aircraft",
                                     "--expire-time=6500","--","Nearest Aircraft",root.pendingAlerts.shift()])
        }
    }
    Binding {
        target: root.svc
        property: "settings"
        value: root.settings
        when: root.svc !== null && root.settings !== null
        // Keep the last settings while Omarchy recreates the bar widget.
        restoreMode: Binding.RestoreNone
    }

    readonly property string alertLabel: !aircraft ? "" : aircraft.emergencySquawk
        ? strings.t("alerts.squawk").arg(aircraft.emergencySquawk) : aircraft.watched ? strings.t("alerts.watched") : ""
    readonly property color alertColor: aircraft && aircraft.emergencySquawk ? "#ff5252"
        : aircraft && aircraft.watched ? "#ff992e" : foreground
    readonly property string stateKey: svc ? svc.statusKey : "loading"
    readonly property string statusText: {
        if (svc && svc.retryClock && !fresh && (svc.retryScope === "feed"
                || (svc.retryScope === "nearby" && stateKey === "offline")
                || (svc.retryScope === "follow" && stateKey === "followUnavailable")))
            return strings.t("bar.retry." + stateKey, strings.t("bar.retry.loading")).arg(svc.retryClock)
        return strings.t("bar." + stateKey, strings.t("bar.error"))
    }
    readonly property string idText: aircraft ? Safe.plain(aircraft.watched ? aircraft.tail : aircraft.displayId,12) : ""
    readonly property string altitudeText: aircraft && Safe.number(aircraft.altitudeFt) ? I18n.formatNumber(Math.round(aircraft.altitudeFt),0) + " ft" : "? ft"
    readonly property string distanceText: aircraft ? I18n.formatNumber(aircraft.distanceMi,1) + " mi" : ""
    implicitWidth: vertical ? barSize : Style.space(250)
    implicitHeight: vertical ? Style.space(250) : barSize

    WidgetButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: ""
        labelVisible: false
        hasVisualContent: true
        pressable: true
        tooltipText: Safe.plain(root.fresh ? strings.t("tooltip.aircraft").arg((root.alertLabel ? root.alertLabel + " · " : "") + root.idText).arg(root.altitudeText).arg(root.distanceText) : root.statusText)
        onPressed: function(code) {
            if (root.bar) root.bar.hideTooltip(root)
            if (code === Qt.MiddleButton) root.toggleView(true)
            else if (code === Qt.RightButton) root.toggleView(false)
            else if (code === Qt.LeftButton) {
                if (root.fresh && root.svc.visit(root.svc.defaultTracker)) root.close()
                else root.toggleView(false)
            }
        }
        Item {
            anchors.centerIn: parent
            width: root.vertical ? parent.height : parent.width
            height: root.vertical ? parent.width : parent.height
            rotation: root.vertical ? 270 : 0
            scale: button.pressScale
            LayoutMirroring.enabled: I18n.rightToLeft
            LayoutMirroring.childrenInherit: true
            Row {
                id: readout
                visible: root.fresh
                anchors.centerIn: parent
                spacing: Style.space(5)
                Row {
                    id: indicators
                    spacing: Style.space(2)
                    anchors.verticalCenter: parent.verticalCenter
                    PlainText {
                        objectName: "alertIcon"
                        visible: root.alertLabel !== ""
                        text: "!"
                        color: root.alertColor
                        renderType: Text.NativeRendering
                    }
                    PlainText {
                        objectName: "flightIcon"
                        // An unrelated emergency can temporarily take over the bar.
                        readonly property bool selected: root.svc && root.svc.following && !root.svc.emergencyOverride
                        visible: selected || !root.alertLabel
                        text: selected ? "◎" : "✈"
                        color: Commons.Color.accent
                        renderType: Text.NativeRendering
                    }
                }
                PlainText {
                    // Natural widths keep short flight IDs close to the numbers.
                    // Only long identifiers yield space when the readout is full.
                    width:Math.max(Style.space(28), Math.min(implicitWidth,
                        (root.vertical ? root.height : root.width) - Style.space(18)
                        - indicators.implicitWidth - altitude.implicitWidth - distance.implicitWidth
                        - dividerOne.implicitWidth - dividerTwo.implicitWidth - readout.spacing * 5))
                    text:root.idText
                    wrapMode:Text.NoWrap
                    elide:Text.ElideRight
                    anchors.verticalCenter:parent.verticalCenter
                    color:root.alertColor
                    font.weight:Font.DemiBold
                    renderType:Text.NativeRendering
                }
                PlainText { id:dividerOne; text:"·"; anchors.verticalCenter:parent.verticalCenter; color:root.foreground; opacity:.38 }
                PlainText { id:altitude; text:(Safe.option(root.settings,"showTrend") && root.aircraft ?
                    (root.aircraft.phase==="climb" ? "↗ " : ["descent","approach"].includes(root.aircraft.phase) ? "↘ " : "") : "") + root.altitudeText; wrapMode:Text.NoWrap; anchors.verticalCenter:parent.verticalCenter; color:root.foreground; opacity:.86; renderType:Text.NativeRendering }
                PlainText { id:dividerTwo; text:"·"; anchors.verticalCenter:parent.verticalCenter; color:root.foreground; opacity:.38 }
                PlainText { id:distance; text:root.distanceText; wrapMode:Text.NoWrap; anchors.verticalCenter:parent.verticalCenter; color:root.foreground; opacity:.86; renderType:Text.NativeRendering }
            }
            PlainText { visible:!root.fresh; anchors.centerIn:parent; text:root.statusText; color:root.foreground; wrapMode:Text.NoWrap; font.pixelSize:Style.font.bodySmall }
        }
    }
    readonly property bool opened: panel.opened
    readonly property bool popoutSwitchClosing: false
    function setOption(key, value) {
        if (!Object.prototype.hasOwnProperty.call(Safe.options,key) || !root.bar || !root.bar.shell) return false
        return root.bar.shell.updateEntryInline(root.moduleName,Object.assign({},root.settings,{[key]:value===true}))===true
    }
    function setRange(value) {
        if (!Safe.number(value) || value !== Math.floor(value) || value<1 || value>100 || !root.bar || !root.bar.shell) return false
        if (root.settings && root.settings.rangeMiles === value) return true
        var next = Object.assign({}, root.settings, {rangeMiles:value})
        return root.bar.shell.updateEntryInline(root.moduleName, next) === true
    }
    function setTracking(tails, provider) {
        var normalized = Safe.parseWatchTails(tails)
        if (normalized === null || !root.bar || !root.bar.shell) return false
        var tracker = Safe.tracker(provider)
        if (root.svc && root.svc.watchTails === normalized && root.svc.defaultTracker === tracker) return true
        var next = Object.assign({}, root.settings, {watchTails:normalized, defaultTracker:tracker})
        return root.bar.shell.updateEntryInline(root.moduleName, next) === true
    }
    function setSquawks(enabled, codes) {
        if (!root.bar || !root.bar.shell) return false
        var next = Object.assign({}, root.settings, {squawkEnabled:enabled, squawkCodes:Safe.squawkCodes(codes).join(",")})
        return root.bar.shell.updateEntryInline(root.moduleName, next) === true
    }
    function setAlertRange(key, anyRange) {
        if ((key !== "watchAnyRange" && key !== "squawkAnyRange") || !root.bar || !root.bar.shell) return false
        var next = Object.assign({}, root.settings, {[key]: anyRange === true})
        return root.bar.shell.updateEntryInline(root.moduleName, next) === true
    }
    function open() { settingsMode = false; panel.controller.show() }
    function openSettings() { settingsMode = true; panel.controller.show() }
    function toggleView(showSettings) {
        if (opened && settingsMode === showSettings) close()
        else if (showSettings) openSettings()
        else open()
    }
    function close() { panel.controller.hide() }
    function toggle() { toggleView(false) }
    function closeForPopoutSwitch() { close() }
    NearestPanel { id:panel; widget:root }
}
