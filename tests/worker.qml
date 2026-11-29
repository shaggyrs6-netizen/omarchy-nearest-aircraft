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
                if (scenario === "slow-exit") {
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
