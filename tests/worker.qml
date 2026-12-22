import QtQuick
import QtTest
import Quickshell
import "Aircraft" as Aircraft

ShellRoot {
    Aircraft.Service {
        id: service
        stateDirectory: Quickshell.env("NEAREST_TEST_WORKER_STATE")
    }

    TestCase {
        name: "AircraftWorkerLifecycle"

        function test_workerLifecycle() {
            try {
                service.settings = {rangeMiles: 20, watchTails: "N123AB"}
                var scenario = service.stateDirectory.split("/").pop()
                if (scenario === "follow") {
                    tryVerify(() => service.fresh, 5000)
                    service.toggleFollow()
                    tryVerify(() => service.data.starts === 2 && service.pinned !== null, 5000)
                    compare(service.aircraft.hex, "abc123")
                    compare(service.aircraft.distanceMi, 800)
                    compare(service.data.tail, "N123AB")
                    var original = service.data
                    var interim = Object.assign({}, original, {partial:true, followed:null})
                    service.apply(JSON.stringify(interim))
                    compare(service.aircraft.hex, "abc123")
                    service.data = Object.assign({}, original, {nearest:Object.assign({}, original.nearest, {hex:"cccccc", emergencySquawk:"7700"})})
                    service.apply(JSON.stringify(interim))
                    verify(service.emergencyOverride)
                    compare(service.aircraft.hex, "cccccc")
                    service.apply(JSON.stringify(original))
                    verify(!service.emergencyOverride)
                    compare(service.aircraft.hex, "abc123")
                    service.data = Object.assign({}, original, {followed:null})
                    verify(service.waitingForFlight && !service.fresh)
                    service.data = Object.assign({}, original, {followed:Object.assign({}, original.followed, {hex:"cccccc"})})
                    verify(!service.fresh)
                    service.data = Object.assign({}, original, {nearest:Object.assign({}, original.nearest, {emergencySquawk:"7700"})})
                    verify(service.emergencyOverride)
                    compare(service.aircraft.hex, "bbbbbb")
                    var emergency = Object.assign({}, original.nearest, {hex:"abc123", emergencySquawk:"7700"})
                    service.data = Object.assign({}, original, {state:"rateLimited", nearest:emergency, followed:emergency})
                    verify(service.fresh && !service.emergencyOverride)
                    compare(service.aircraft.emergencySquawk, "7700")
                    service.data = Object.assign({}, original, {state:"rateLimited", nearest:Object.assign({}, emergency, {hex:"bbbbbb"}), followed:null})
                    verify(service.fresh && service.emergencyOverride)
                    service.now += 21
                    verify(!service.fresh)
                    service.now -= 21
                    service.data = original
                    compare(service.aircraft.hex, "abc123")
                    service.toggleFollow()
                    tryVerify(() => service.data.starts === 3, 5000)
                    verify(!service.following && service.fresh)
                } else if (scenario === "pause") {
                    tryVerify(() => service.data.starts === 1, 5000)
                    verify(service.setEnabled(false))
                    verify(service.busy)
                    verify(!service.setEnabled(true))
                    tryVerify(() => !service.busy, 4000)
                    compare(service.data.state, "paused")
                    service.settings = {rangeMiles: 30, watchTails: "N456CD", watchAnyRange: true}
                    wait(1500)
                    compare(service.data.state, "paused")
                    verify(service.setEnabled(true))
                    tryVerify(() => service.data.starts === 2, 5000)
                    compare(service.data.rangeMiles, 30)
                    compare(service.data.tail, "N456CD")
                    compare(service.crashCount, 0)
                } else if (scenario === "slow-exit") {
                    tryVerify(() => service.data.starts === 1, 5000)
                    // An equivalent settings rebind must leave the worker running.
                    service.settings = {rangeMiles: 20, watchTails: "N123AB"}
                    wait(1500)
                    compare(service.data.starts, 1)
                    service.settings = {rangeMiles: 25, watchTails: "N456CD"}
                    tryCompare(service, "intentionalRestart", true, 1500)
                    // Coalesce another change while the old worker exits.
                    service.settings = {rangeMiles: 30, watchTails: "N789EF"}
                    tryVerify(() => service.data.starts === 2, 5000)
                    compare(service.data.state, "empty")
                    compare(service.data.rangeMiles, 30)
                    compare(service.data.tail, "N789EF")
                    wait(1500)
                    compare(service.data.starts, 2)
                } else if (scenario === "healthy-run") {
                    tryVerify(() => service.data.starts === 2, 5000)
                    compare(service.crashCount, 1)
                    tryCompare(service, "crashCount", 0, 36000)
                    compare(service.data.starts, 2)
                } else if (scenario === "rapid-exits") {
                    tryCompare(service, "crashCount", 3, 7000)
                    compare(service.data.state, "error")
                    wait(2000)
                    compare(service.crashCount, 3)
                    compare(service.data.state, "error")
                } else {
                    fail("Unknown worker scenario " + scenario)
                }
                console.log("WORKER REGRESSION PASS:", scenario)
            } catch (error) {
                console.error(error, error.stack)
            }
            Qt.callLater(Qt.quit)
        }
    }
}
