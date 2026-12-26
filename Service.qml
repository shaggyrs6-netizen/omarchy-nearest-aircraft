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
    readonly property string retryClock: Safe.countdown(data.retryAt, now)
    readonly property string retryScope: ["feed","nearby","watchlist","squawk","follow"].includes(data.retryScope)
        ? data.retryScope : ""
    property string followHex: ""
    property string followLabel: ""
    readonly property bool following: followHex !== ""
    // A secondary 429 may arrive after a valid emergency. Keep it only while fresh.
    readonly property bool coolingAlert: data.state === "rateLimited" && !!data.nearest
        && activeSquawkCodes !== "" && squawkCodes.includes(data.nearest.emergencySquawk)
    readonly property bool nearestFresh: Safe.current(coolingAlert
        ? {state:"ok", nearest:data.nearest, generatedAt:data.generatedAt} : data, now) && Safe.number(data.nearest.distanceMi) && (data.nearest.distanceMi <= rangeMiles
        || (watchAnyRange && data.nearest.watched === true)
        || (squawkAnyRange && activeSquawkCodes !== "" && squawkCodes.includes(data.nearest.emergencySquawk)))
    readonly property bool emergencyOverride: following && nearestFresh && !!data.nearest.emergencySquawk && data.nearest.hex !== followHex
    readonly property var pinned: {
        if (coolingAlert && nearestFresh && data.nearest.hex === followHex) return data.nearest
        var target = data.followed
        if (!following || !target || target.hex !== followHex || !Safe.number(target.distanceMi)) return null
        if (data.state !== "ok" && data.state !== "empty") return null
        return Safe.current({state:"ok", nearest:target, generatedAt:data.generatedAt}, now) ? target : null
    }
    readonly property var aircraft: following && !emergencyOverride ? pinned : nearestFresh ? data.nearest : null
    readonly property bool fresh: !!aircraft
    readonly property bool waitingForFlight: following && !fresh && (data.state === "ok" || data.state === "empty")
    property var summary: null
    property double startedAt: 0
    property double highest: -10000
    property double missingSeconds: 0
    property double previousMiss: 0
    property string noticeKey: ""
    property string previousRadio: ""
    property string pendingRadio: ""
    property var contacts: ({})
    property var recentlySent: ({})
    property bool primed: false
    signal alertRequested(string kind, string details)
    Timer { id: briefNotice; interval:30000; onTriggered:root.noticeKey="" }
    function announce(kind, address, details) {
        if (demo || !Safe.option(settings,kind) || !details) return
        var key = kind + ":" + address + ":" + details
        for (var old of Object.keys(recentlySent))
            if (now-recentlySent[old] >= 300) delete recentlySent[old]
        if (recentlySent[key] !== undefined || Object.keys(recentlySent).length >= 128) return
        recentlySent[key] = now
        alertRequested(kind,Safe.plain(details,64))
    }
    function observeFlight(value) {
        if (demo || value.demo || value.partial) return
        if (value.configured && (value.state==="ok" || value.state==="empty" || value.state==="offline" || value.state==="rateLimited")) {
            Safe.observeContacts(contacts, value.contacts || [], now, {ready:primed}, announce)
            if (!value.nearbyUnavailable && value.state!=="rateLimited") primed=true
        }
        if (!following) return
        var target = value.followed
        if (target && target.hex===followHex && Safe.current({state:"ok",nearest:target,generatedAt:value.generatedAt},now)) {
            missingSeconds=0
            previousMiss=0
            if (Safe.number(target.altitudeFt)) highest=Math.max(highest,target.altitudeFt)
            if (value.flightState==="reacquired") {
                noticeKey="follow.reacquired"
                briefNotice.restart()
                announce("notifyRestored",followHex,Safe.safeId(followLabel))
            }
            var mhz=Safe.frequency(target.radioMHz)
            if (mhz && previousRadio && previousRadio!==mhz) {
                if (pendingRadio===mhz) {
                    announce("notifyRadio",followHex,Safe.safeId(followLabel)+" · "+mhz+" MHz")
                    previousRadio=mhz
                    pendingRadio=""
                } else pendingRadio=mhz
            } else {
                if (mhz) previousRadio=mhz
                pendingRadio=""
            }
        } else {
            pendingRadio=""
            noticeKey=""
            if (value.flightState==="searching" && !value.followUnavailable && Safe.option(settings,"expireFollow")) {
                if (previousMiss && now-previousMiss<=45) missingSeconds+=Math.max(0,now-previousMiss)
                previousMiss=now
                if (missingSeconds>=900) {
                    toggleFollow()
                    noticeKey="follow.expired"
                    briefNotice.restart()
                }
            } else {
                previousMiss=0
                if (value.flightState==="possibleLanding") missingSeconds=0
            }
        }
        if (value.flightState==="landed") {
            summary={label:followLabel, address:followHex, peak:highest,
                     minutes:Math.max(0,Math.round((now-startedAt)/60)),
                     airport:Safe.safeId(value.airportNear), time: value.lastContactAt || now}
            announce("notifyLanding",followHex,Safe.safeId(followLabel))
        }
    }
    function openSummary() {
        if (!summary || !/^[a-f0-9]{6}$/.test(summary.address)) return false
        var url="https://globe.adsbexchange.com/?icao="+summary.address
        return Safe.validLink(url,"adsbx") && Qt.openUrlExternally(url)
    }
    property string landedLabel: ""
    Timer { id: landingNotice; interval: 60000; onTriggered: root.landedLabel = "" }
    readonly property bool possibleLanding: waitingForFlight && data.flightState === "possibleLanding"
        && Safe.number(data.lastContactAt) && now - data.lastContactAt <= 20
    readonly property string statusKey: possibleLanding ? "possibleLanding"
        : following && !fresh && data.followUnavailable ? "followUnavailable"
        : waitingForFlight ? "waitingForFlight"
        : data.state === "ok" && !fresh ? "stale" : String(data.state || "loading")
    function toggleFollow() {
        if (busy || demo || shuttingDown) return
        noticeKey=""
        previousMiss=missingSeconds=0
        previousRadio=pendingRadio=""
        var snapshot = root.data
        var selected = following ? null : aircraft
        if (following) {
            followHex = ""
            followLabel = ""
        } else {
            if (!fresh || !/^[0-9a-f]{6}$/.test(aircraft.hex)) return
            landedLabel = ""
            startedAt=now
            highest=Safe.number(selected.altitudeFt) ? selected.altitudeFt : -10000
            previousRadio=Safe.frequency(selected.radioMHz)
            followLabel = Safe.plain(aircraft.displayId, 24)
            followHex = aircraft.hex
        }
        syncReaderSettings()
        // Keep the last fresh sample while the worker respects its poll budget.
        // The usual age and identity checks still apply during this transition.
        if (snapshot.state === "ok" || snapshot.state === "empty")
            root.data = Object.assign({}, snapshot, {followed:selected, flightState:"", lastContactAt:null})
    }
    property int crashCount: 0
    property bool readerMature: false
    property bool shuttingDown: false
    property var pendingControl: ({})
    property string lastAction: ""
    property bool pausing: false
    readonly property bool busy: pausing || controller.running
    signal controlFinished(bool success)

    function apply(line) {
        if (root.pausing || root.intentionalRestart || line.length > 16384) return
        try {
            var value = JSON.parse(line)
            if (value && value.schema === 1 && typeof value.state === "string") {
                if (value.state === "error" && root.data.configured === true)
                    value.configured = true
                if (value.partial === true) {
                    // A pending lookup should not flash a lower priority contact
                    // over a fresh alert or erase a still-fresh followed aircraft.
                    var next = value.nearest
                    var ground = value.flightState === "possibleLanding"
                    if (root.pinned && !value.followed && !ground) value.followed = root.pinned
                    if (!value.followed && !ground && root.possibleLanding)
                        value.flightState = "possibleLanding"
                    if (root.nearestFresh && !(ground && root.data.nearest.hex === root.followHex) && (!next || next.hex !== root.data.nearest.hex)) {
                        var previous = root.data.nearest
                        if ((previous.emergencySquawk && !(next && next.emergencySquawk))
                            || (previous.watched && !(next && (next.watched || next.emergencySquawk)))) {
                            value.nearest = previous
                            value.state = "ok"
                        }
                    }
                }
                root.observeFlight(value)
                if (root.following && !value.partial && value.flightState === "landed") {
                    root.landedLabel = root.followLabel
                    landingNotice.restart()
                    root.followHex = ""
                    root.followLabel = ""
                    // The worker has dropped the address. Keep future starts in sync.
                    root.readerOptions = root.readerOptions.filter(arg => arg !== "--follow-stdin")
                }
                root.data = value
                if (value.partial !== true && root.readerMature && value.configured === true && (value.state === "ok" || value.state === "empty"))
                    root.crashCount = 0
            }
        } catch (e) { root.data = {state:"error", configured:root.data.configured === true, nearest:null} }
    }
    function issue(payload) {
        if (root.busy || root.demo || root.shuttingDown) return false
        root.pendingControl = payload
        root.lastAction = payload.action
        if (payload.action === "pause") {
            previousMiss=0
            // Wait for the worker and its curl child to exit before saving
            // and acknowledging Pause. No queued restart may race this stop.
            root.pausing = true
            restartTimer.stop()
            if (reader.running) {
                reader.running = false
                return true
            }
        }
        root.startController()
        return true
    }
    function startController() {
        controller.running = true
        controlDeadline.restart()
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
        if (!Safe.option(settings,"expireFollow")) previousMiss=missingSeconds=0
        if (root.demo) {
            root.followHex = ""
            root.followLabel = ""
            root.landedLabel = ""
            root.noticeKey = ""
            root.contacts = ({})
            root.primed = false
            root.summary = null
        }
        var options = ["--range-miles", String(root.rangeMiles), "--watch-stdin", "--squawk-codes=" + root.activeSquawkCodes]
            .concat(root.following ? ["--follow-stdin"] : [])
            .concat(root.watchAnyRange ? ["--watch-any-range"] : [])
            .concat(root.squawkAnyRange ? ["--squawk-any-range"] : [])
            .concat(root.extraArguments).concat(root.demo ? ["--demo"] : [])
        if (root.readerWatchTails === root.watchTails && JSON.stringify(root.readerOptions) === JSON.stringify(options))
            return
        root.readerOptions = options
        root.readerWatchTails = root.watchTails
        if (root.pausing || (root.data.state === "paused" && !reader.running && !root.demo)) return
        root.restartReader()
    }
    function restartReader() {
        if (root.shuttingDown || root.pausing || !root.ready || root.readerOptions.length === 0) return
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
    Timer { id:restartTimer; interval:1000; onTriggered:if (!root.shuttingDown && !root.pausing && !reader.running && root.crashCount<3) reader.running=true }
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
            reader.write(root.readerWatchTails + "\n" + (root.following ? root.followHex + "\n" : ""))
        }
        command: ["python3", "-B", root.helper, "worker"].concat(root.readerOptions)
        running: false
        stdout: SplitParser { splitMarker:"\n"; onRead:function(line) { root.apply(line) } }
        onExited: function(code, status) {
            if (root.shuttingDown) return
            readerMaturity.stop()
            if (root.pausing) {
                root.intentionalRestart = false
                root.startController()
                return
            }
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
            if (root.shuttingDown) return
            var success = code === 0 && status === 0
            root.pausing = false
            if (success) {
                root.data = {state:root.lastAction === "pause" ? "paused" : "loading", configured:true, nearest:null}
                if (root.lastAction !== "pause" && !reader.running) root.restartReader()
            } else if (root.lastAction === "pause") {
                // Re-read the persisted state if saving Pause failed.
                root.restartReader()
            }
            root.controlFinished(success)
        }
    }
    IpcHandler {
        target: "shaggyrs6.nearest-aircraft.service"
        function openTracker(provider: string): bool { return root.visit(provider) }
        function status(): string {
            return JSON.stringify({state:root.data.state, configured:root.data.configured === true,
                fresh:root.fresh, retryScope:root.retryScope, retryCountdown:root.retryClock, following:root.following, demo:root.demo, rangeMiles:root.rangeMiles, workerRunning:reader.running,
                watchlistCount:root.watchTails ? root.watchTails.split(",").length : 0, defaultTracker:root.defaultTracker,
                squawkEnabled:root.squawkEnabled, squawkCodes:root.squawkCodes,
                watchAnyRange:root.watchAnyRange, squawkAnyRange:root.squawkAnyRange,
                displayId:root.aircraft ? Safe.plain(root.aircraft.displayId,24) : "",
                altitudeFt:root.aircraft ? root.aircraft.altitudeFt : null})
        }
    }
}
