import QtQuick
import Quickshell
import Quickshell.Io
import "UiSafe.js" as Safe

Item {
    id: root
    property var settings: null
    // Test harnesses can use a separate private directory. Normal settings do
    // not contain home coordinates or alter the helper's fixed HTTPS source.
    property string stateDirectory: ""
    readonly property string helper: decodeURIComponent(String(Qt.resolvedUrl("nearest.py")).replace(/^file:\/\/(localhost)?/, ""))
    readonly property int rangeMiles: Safe.rangeMiles(settings ? settings.rangeMiles : undefined)
    readonly property string watchTails: Safe.parseWatchTails(settings ? settings.watchTails : "") || ""
    readonly property string defaultTracker: Safe.tracker(settings ? settings.defaultTracker : "")
    readonly property bool squawkEnabled: !settings || settings.squawkEnabled !== false
    readonly property var squawkCodes: Safe.squawkCodes(settings ? settings.squawkCodes : undefined)
    readonly property bool watchAnyRange: settings !== null && settings.watchAnyRange === true
    readonly property bool squawkAnyRange: settings !== null && settings.squawkAnyRange === true
    readonly property string activeSquawkCodes: squawkEnabled ? squawkCodes.join(",") : ""
    property bool intentionalRestart: false
    property bool ready: false
    property var readerOptions: []
    property string readerWatchTails: ""
    Component.onCompleted: {
        root.ready = true
        root.syncReaderSettings()
    }
    onSettingsChanged: {
        if (root.ready) settingsTimer.restart()
    }
    readonly property bool demo: settings !== null && settings.demoMode === true
    readonly property var extraArguments: stateDirectory ? ["--state-dir", stateDirectory] : []
    property var data: ({state:"loading", configured:false, nearest:null})
    property double now: Date.now() / 1000
    readonly property bool fresh: Safe.current(data, now) && Safe.number(data.nearest.distanceMi) && (data.nearest.distanceMi <= rangeMiles
        || (watchAnyRange && data.nearest.watched === true)
        || (squawkAnyRange && activeSquawkCodes !== "" && squawkCodes.includes(data.nearest.emergencySquawk)))
    readonly property var aircraft: fresh ? data.nearest : null
    property int crashCount: 0
    property bool readerMature: false
    property bool shuttingDown: false
    property var pendingControl: ({})
    property string lastAction: ""
    readonly property bool busy: controller.running
    signal controlFinished(bool success)

    function apply(line) {
        if (root.intentionalRestart || line.length > 16384) return
        try {
            var value = JSON.parse(line)
            if (value && value.schema === 1 && typeof value.state === "string") {
                if (value.state === "error" && root.data.configured === true)
                    value.configured = true
                root.data = value
                if (root.readerMature && value.configured === true && (value.state === "ok" || value.state === "empty"))
                    root.crashCount = 0
            }
        } catch (e) { root.data = {state:"error", configured:root.data.configured === true, nearest:null} }
    }
    function issue(payload) {
        if (controller.running || root.demo) return false
        root.pendingControl = payload
        root.lastAction = payload.action
        controller.running = true
        controlDeadline.restart()
        return true
    }
    function saveHome(latitude, longitude) {
        if (!Safe.number(latitude) || !Safe.number(longitude) || Math.abs(latitude)>90 || Math.abs(longitude)>180) return false
        return issue({action:"home", latitude:latitude, longitude:longitude})
    }
    function setEnabled(enabled) { return issue({action:enabled ? "resume" : "pause"}) }
    function visit(provider) {
        if (!root.fresh) return false
        var url = Safe.trackerUrl(root.aircraft, provider)
        if (!Safe.validLink(url, provider)) return false
        return Qt.openUrlExternally(url)
    }
    function syncReaderSettings() {
        if (root.settings === null) return
        var options = ["--range-miles", String(root.rangeMiles), "--watch-stdin", "--squawk-codes=" + root.activeSquawkCodes]
            .concat(root.watchAnyRange ? ["--watch-any-range"] : [])
            .concat(root.squawkAnyRange ? ["--squawk-any-range"] : [])
            .concat(root.extraArguments).concat(root.demo ? ["--demo"] : [])
        if (root.readerWatchTails === root.watchTails && JSON.stringify(root.readerOptions) === JSON.stringify(options))
            return
        root.readerOptions = options
        root.readerWatchTails = root.watchTails
        root.restartReader()
    }
    function restartReader() {
        if (root.shuttingDown || !root.ready || root.readerOptions.length === 0) return
        root.data = {state:"loading", configured:root.data.configured === true, nearest:null}
        root.crashCount = 0
        if (reader.running) {
            restartTimer.stop()
            if (!root.intentionalRestart) {
                root.intentionalRestart = true
                reader.running = false
            }
        } else {
            restartTimer.restart()
        }
    }
    Component.onDestruction: { root.shuttingDown = true; reader.running = false; controller.running = false }

    Timer { interval:1000; repeat:true; running:true; onTriggered:root.now = Date.now()/1000 }
    // A rescan may rebind the widget settings several times as the bar rebuilds.
    Timer { id:settingsTimer; interval:150; onTriggered:root.syncReaderSettings() }
    Timer { id:restartTimer; interval:1000; onTriggered:if (!root.shuttingDown && !reader.running && root.crashCount<3) reader.running=true }
    // A startup message is not enough to forgive a crash. Wait for a
    // successful poll after the worker has survived several polling intervals.
    Timer { id:readerMaturity; interval:30000; onTriggered:root.readerMature = true }
    Timer { id:controlDeadline; interval:5000; onTriggered:if (controller.running) controller.running=false }
    Process {
        id: reader
        stdinEnabled: true
        onStarted: {
            root.readerMature = false
            readerMaturity.restart()
            reader.write(root.readerWatchTails + "\n")
        }
        command: ["python3", "-B", root.helper, "worker"].concat(root.readerOptions)
        running: false
        stdout: SplitParser { splitMarker:"\n"; onRead:function(line) { root.apply(line) } }
        onExited: function(code, status) {
            if (root.shuttingDown) return
            readerMaturity.stop()
            if (root.intentionalRestart) {
                root.intentionalRestart = false
                restartTimer.restart()
                return
            }
            root.crashCount++
            root.data = {state:"error", configured:root.data.configured === true, nearest:null}
            if (root.crashCount<3) restartTimer.restart()
        }
    }
    Process {
        id: controller
        command: ["python3", "-B", root.helper, "control", "--quiet-control"].concat(root.extraArguments)
        stdinEnabled: true
        onStarted: {
            controller.write(JSON.stringify(root.pendingControl) + "\n")
            root.pendingControl = ({})
        }
        // The controller reports success via its exit code. Close both output
        // channels so the shell does not accumulate a response.
        stdout: null
        stderr: null
        onExited: function(code, status) {
            controlDeadline.stop()
            var success = code === 0 && status === 0
            if (success) {
                root.data = {state:root.lastAction === "pause" ? "paused" : "loading", configured:true, nearest:null}
                if (root.lastAction !== "pause" && !reader.running) root.restartReader()
            }
            root.controlFinished(success)
        }
    }
    IpcHandler {
        target: "shaggyrs6.nearest-aircraft.service"
        function openTracker(provider: string): bool { return root.visit(provider) }
        function status(): string {
            return JSON.stringify({state:root.data.state, configured:root.data.configured === true,
                fresh:root.fresh, demo:root.demo, rangeMiles:root.rangeMiles, workerRunning:reader.running,
                watchlistCount:root.watchTails ? root.watchTails.split(",").length : 0, defaultTracker:root.defaultTracker,
                squawkEnabled:root.squawkEnabled, squawkCodes:root.squawkCodes,
                watchAnyRange:root.watchAnyRange, squawkAnyRange:root.squawkAnyRange,
                displayId:root.aircraft ? Safe.plain(root.aircraft.displayId,24) : "",
                altitudeFt:root.aircraft ? root.aircraft.altitudeFt : null})
        }
    }
}
