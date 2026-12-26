import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import "Aircraft" as Aircraft
ShellRoot {
 Aircraft.Service {
 id:svc
 stateDirectory:Quickshell.env("NEAREST_GUI_STATE")
 settings:({demoMode:true,rangeMiles:70})
 property string visitedTracker: ""
 function visit(provider) { visitedTracker = provider; return true }
 }
 QtObject { id:mockBar
 property var shell: QtObject {
 function serviceFor(name) {return svc}
 function updateEntryInline(name,settings) {widget.settings=settings;return true}
 }
 property bool indicatorItemsRevealed:true
 property bool foregroundAnimationEnabled:true
 property string position:"bottom"
 property bool vertical:false
 property int barSize:32
 property string fontFamily:Commons.Style.font.family
 property color barForeground:Commons.Color.foreground
 property color urgent:Commons.Color.urgent
 property var activePopout:null
 function requestPopout(owner) {activePopout=owner}
 function releasePopout(owner) {activePopout=null}
 function hideTooltip(owner) {}
 function showTooltip(owner,text) {}
 }
 FloatingWindow { id:win; visible:true; implicitWidth:560; implicitHeight:100; title:"Nearest Aircraft regression test"; color:Commons.Color.background
 Aircraft.BarWidget { id:widget; objectName:"widget"; x:10;y:30;bar:mockBar;settings:({demoMode:true,rangeMiles:70}) }
 }
 TestCase {
 name:"AircraftClickAndRange"; when:win.visible
 Component {
     id:backdrop
     Rectangle {
         property var view
         width:view.width+36
         height:view.height+36
         color:Commons.Color.background
         ShaderEffectSource { anchors.fill:parent; anchors.margins:18; sourceItem:parent.view }
     }
 }
 function capture(item, variable) {
     var path = Quickshell.env(variable)
     if (!path) return
     var background=backdrop.createObject(item.Window.window.contentItem,{view:item,x:600})
     wait(230)
     var saved = false
     verify(background.grabToImage(function(image) { saved = image.saveToFile(path) },Qt.size(Math.round(background.width*2),Math.round(background.height*2))))
     tryVerify(function() { return saved }, 3000)
     background.destroy()
 }
 function test_aircraftMouseButtons() {
 try {
 tryVerify(function(){return svc.fresh},5000)
 var initialReport = svc.data
 svc.data = {state:"rateLimited", configured:true, nearest:null}
 compare(widget.statusText, "✈ Feed rate limited")
 svc.data = {state:"clockSkew", configured:true, nearest:null}
 compare(widget.statusText, "✈ Check system clock")
 svc.data = initialReport
 if(Quickshell.env("NEAREST_TEST_BAR_IMAGE")) {
 var barCaptured=false
 verify(widget.grabToImage(function(image){image.saveToFile(Quickshell.env("NEAREST_TEST_BAR_IMAGE"));barCaptured=true}))
 tryVerify(function(){return barCaptured},3000)
 }
 mouseClick(widget,widget.width/2,widget.height/2,Qt.LeftButton)
 compare(svc.visitedTracker,"adsbx")
 verify(!widget.opened)
 verify(findChild(widget,"watchTails") === null)
 mouseClick(widget,widget.width/2,widget.height/2,Qt.RightButton)
 tryCompare(widget,"opened",true,3000)
 var fr=findChild(widget,"openFr24");verify(fr!==null);verify(fr.visible);verify(fr.enabled)
 var ad=findChild(widget,"openDefaultTracker");verify(ad!==null);verify(ad.visible);verify(ad.enabled)
 var radio=findChild(widget,"openLiveAtc");verify(radio!==null);verify(radio.visible);verify(radio.enabled)
 var card=findChild(widget,"aircraftCard");verify(card!==null)
 var clock=findChild(widget,"retryCountdown")
 verify(clock!==null)
 verify(!clock.visible)
 svc.data = {state:"rateLimited", configured:true, nearest:null, retryAt:svc.now+65, retryScope:"feed"}
 verify(clock.visible)
 verify(clock.text.includes("01:05"))
 verify(widget.statusText.includes("01:05"))
 svc.now+=5
 verify(clock.text.includes("01:00"))
 svc.now+=60
 verify(!clock.text.includes("00:00"))
 verify(!widget.statusText.includes("01:00"))
 svc.now-=65
 svc.data = Object.assign({},initialReport,{retryScope:"watchlist",retryAt:svc.now+30})
 verify(clock.visible && clock.text.includes("Watchlist") && clock.text.includes("00:30"))
 verify(svc.fresh)
 svc.data = initialReport
 verify(!clock.visible)
 var atc=findChild(widget,"atcFrequency");verify(atc!==null);verify(atc.visible)
 verify(atc.text.includes("Smyrna High"))
 verify(atc.text.startsWith("Estimated frequency · 118.875 MHz · "))
 var coverage=findChild(widget,"liveAtcCoverage");verify(coverage!==null);verify(coverage.visible)
 compare(coverage.text,"No matching LiveATC feed listed")
 verify(radio.text.includes("Browse Memphis Center feeds"))
 capture(card,"NEAREST_TEST_MEM")
 var demoData = svc.data
 var nationwideCases = JSON.parse(Quickshell.env("NEAREST_TEST_ATC_CASES"))
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:"memphisClarksville"})})
 verify(atc.text.startsWith("Estimated frequency · 124.125 MHz · "))
 verify(coverage.visible)
 compare(coverage.text,"No matching LiveATC feed listed")
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:"memphis"})})
 verify(atc.text.includes("Sector frequency unknown"))
 verify(!coverage.visible)
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:"approachEast", atcCode:"KBNA", descendingToFinal:true, altitudeFt:6000})})
 verify(atc.text.startsWith("Estimated frequency · 118.400 MHz · "))
 verify(!coverage.visible)
 verify(radio.text.includes("Listen on LiveATC"))
 compare(card.liveAtcDirectory,"kbna")
 compare(card.playerUrl, "https://www.liveatc.net/hlisten.php?mount=kbna_app_east&icao=kbna")
 var alternate = findChild(widget, "alternateLiveAtc")
 var browse = findChild(widget, "browseLiveAtc")
 verify(browse.visible && alternate.visible && alternate.text.includes("124.750"))
 capture(card, "NEAREST_TEST_NASHVILLE_IMAGE")
 for (var item of [["approachWest","kbna_app_west","119.350"], ["nashvilleFinal","kbna_app_final","124.750"], ["tower","kbna_twr","118.600"]]) {
     svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:item[0], atcCode:"KBNA"})})
     compare(card.playerUrl, "https://www.liveatc.net/hlisten.php?mount=" + item[1] + "&icao=kbna")
     verify(radio.text.includes(item[2]))
     compare(alternate.visible, item[0] === "nashvilleFinal")
 }
 svc.data = {state:"offline", configured:true, nearest:null}
 verify(!radio.visible && !browse.visible && !alternate.visible)
 compare(card.playerUrl, "")
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest,
     {atcHint:"atlantaTowerNorth", altitudeFt:1400})})
 compare(card.liveAtcDirectory,"katl")
 verify(atc.text.startsWith("Estimated frequency · 119.100 MHz · "))
 capture(card, "NEAREST_TEST_ATLANTA_TOWER_IMAGE")
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest,
     {atcHint:"center", atcCode:"ZTL", atcName:"Atlanta Center", altitudeFt:35000})})
 compare(card.liveAtcDirectory,"ztl")
 verify(atc.text.includes("Sector frequency unknown"))
 verify(radio.text.includes("Browse Atlanta Center feeds"))
 capture(card, "NEAREST_TEST_ATLANTA_CENTER_IMAGE")
 svc.data = Object.assign({}, demoData, {nearest:nationwideCases.miamiArrival})
 compare(card.liveAtcDirectory,"kmia")
 verify(atc.text.includes("Miami Intl (KMIA)"))
 verify(atc.text.includes("Estimated frequency · 120.500 MHz"))
 verify(!coverage.visible)
 capture(card, "NEAREST_TEST_MIAMI_ARRIVAL_IMAGE")
 svc.data = Object.assign({}, demoData, {nearest:nationwideCases.floridaOverflight})
 compare(card.liveAtcDirectory,"zma")
 verify(atc.text.includes("Miami Center (ZMA)"))
 verify(atc.text.includes("Sector frequency unknown"))
 capture(card, "NEAREST_TEST_MIAMI_CENTER_IMAGE")
 svc.data = Object.assign({}, demoData, {nearest:nationwideCases.uncheckedCenter})
 compare(card.liveAtcDirectory,"zla")
 verify(coverage.visible)
 compare(coverage.text,"LiveATC feed availability unverified")
 verify(radio.text.includes("Check LiveATC directory"))
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:"nashville"})})
 verify(atc.text.includes("Nashville (KBNA)"))
 verify(radio.text.includes("Browse Nashville feeds"))
 verify(!browse.visible && !alternate.visible)
 svc.data = Object.assign({}, demoData, {nearest:Object.assign({}, demoData.nearest, {atcHint:""})})
 verify(!atc.visible && !radio.visible)
 svc.data = demoData
 capture(card, "NEAREST_TEST_IMAGE")
 mouseClick(widget,widget.width/2,widget.height/2,Qt.MiddleButton)
 tryCompare(widget,"settingsMode",true)
 verify(widget.opened)
 verify(!radio.visible)
 verify(!coverage.visible)
 var option=findChild(widget,"optionList").itemAt(6)
 verify(option && !option.checked)
 option.clicked()
 tryVerify(()=>option.checked)
 option.clicked()
 tryVerify(()=>!option.checked)
 capture(findChild(widget,"flightOptions"),"NEAREST_TEST_OPTIONS")
 var watchRange=findChild(widget,"watchRange")
 var squawkRange=findChild(widget,"squawkRange")
 compare(watchRange.value,"local")
 compare(squawkRange.value,"local")
 var distantData = Object.assign({}, svc.data, {nearest:Object.assign({}, svc.aircraft, {distanceMi:400, watched:true, displayId:"N123AB", idKind:"tail", altitudeFt:8000, atcHint:""})})
 watchRange.changed("any")
 compare(svc.watchAnyRange,true)
 compare(svc.squawkAnyRange,false)
 svc.data=distantData
 verify(svc.fresh)
 svc.data=Object.assign({}, distantData, {nearest:nationwideCases.distantWatched})
 widget.open()
 tryCompare(widget,"settingsMode",false)
 verify(svc.fresh)
 compare(card.liveAtcDirectory,"katl")
 verify(atc.text.startsWith("Estimated frequency · 127.250 MHz · "))
 capture(card, "NEAREST_TEST_ATLANTA_WATCH_IMAGE")
 widget.openSettings()
 tryCompare(widget,"settingsMode",true)
 svc.data=distantData
 capture(widget, "NEAREST_TEST_WATCH_IMAGE")
 capture(card, "NEAREST_TEST_ALERT_SETTINGS_IMAGE")
 svc.data=Object.assign({}, distantData, {nearest:Object.assign({}, distantData.nearest, {watched:false, emergencySquawk:"7700"})})
 verify(!svc.fresh)
 var distantSquawk=svc.data
 watchRange.changed("local")
 squawkRange.changed("any")
 compare(svc.watchAnyRange,false)
 compare(svc.squawkAnyRange,true)
 svc.data=distantSquawk
 verify(svc.fresh)
 capture(widget, "NEAREST_TEST_SQUAWK_IMAGE")
 svc.data=distantData
 verify(!svc.fresh)
 squawkRange.changed("local")
 var picker=findChild(widget,"defaultTracker")
 verify(picker.visible)
 compare(picker.options.length,4)
 var toggle=findChild(widget,"squawkEnabled")
 verify(toggle.visible && toggle.checked)
 compare(svc.activeSquawkCodes,"7500,7600,7700")
 toggle.clicked()
 compare(svc.activeSquawkCodes,"")
 compare(svc.squawkCodes.join(","),"7500,7600,7700")
 toggle.clicked()
 compare(svc.activeSquawkCodes,"7500,7600,7700")
 var code=findChild(widget,"squawkOptions").itemAt(1)
 verify(code.visible && code.checked)
 code.clicked()
 compare(svc.activeSquawkCodes,"7500,7700")
 code.clicked()
 compare(svc.activeSquawkCodes,"7500,7600,7700")
 compare(svc.defaultTracker,"adsbx")
 picker.changed("radarbox")
 compare(svc.defaultTracker,"radarbox")
 verify(card.changeTracking("n456zz, N123AB","flightaware"))
 tryCompare(svc,"watchTails","N456ZZ,N123AB")
 compare(svc.defaultTracker,"flightaware")
 verify(!card.changeTracking("N456ZZ/","radarbox"))
 compare(svc.defaultTracker,"flightaware")
 tryVerify(function(){return svc.fresh && svc.aircraft.watched === true},5000)
 var alert = Object.assign({}, svc.aircraft, {watched:true})
 svc.data = Object.assign({}, svc.data, {nearest:alert})
 compare(widget.alertLabel,"Watched aircraft")
 alert = Object.assign({}, alert, {emergencySquawk:"7700"})
 svc.data = Object.assign({}, svc.data, {nearest:alert})
 verify(widget.alertLabel.includes("7700"))
 var previousData = svc.data
 mouseClick(widget,widget.width/2,widget.height/2,Qt.LeftButton)
 compare(svc.visitedTracker,"flightaware")
 tryCompare(widget,"opened",false)
 tryVerify(function(){return findChild(widget,"watchTails") === null})
 svc.data = {state:"empty", configured:true, nearest:null}
 svc.visitedTracker = ""
 mouseClick(widget,widget.width/2,widget.height/2,Qt.LeftButton)
 tryCompare(widget,"opened",true)
 tryCompare(widget,"settingsMode",false)
 compare(svc.visitedTracker,"")
 svc.data = Object.assign({}, previousData, {nearest:alert})
 ad=findChild(widget,"openDefaultTracker")
 card=findChild(widget,"aircraftCard")
 verify(ad.visible)
 verify(ad.text.includes("FlightAware"))
 verify(card.changeRange(1));tryCompare(svc,"rangeMiles",1,3000)
 verify(!widget.setRange(0));verify(!widget.setRange(101))
 // Use an isolated, unconfigured home. Inject only synthetic reports.
 verify(svc.stateDirectory.length > 0)
 widget.settings = {demoMode:false, rangeMiles:20}
 tryCompare(svc,"demo",false)
 tryVerify(() => svc.data.state === "configure",5000)
 var now = Date.now()/1000
 var arrival = Object.assign({}, nationwideCases.trend, {positionTime:now})
 compare(arrival.phase,"approach")
 compare(arrival.nextRadio.code,"KMIA")
 compare(arrival.nextRadio.mhz,"123.900")
 svc.data = {state:"ok", generatedAt:now, configured:true, nearest:arrival}
 var alertIcon = findChild(widget,"alertIcon")
 var flightIcon = findChild(widget,"flightIcon")
 verify(!alertIcon.visible && flightIcon.visible)
 compare(flightIcon.text,"✈")
 var follow = findChild(widget,"followFlight")
 tryVerify(() => follow.visible && follow.enabled)
 wait(250) // The panel grows from its compact empty state before hit testing.
 mouseClick(follow)
 verify(svc.following)
 compare(svc.aircraft.hex,arrival.hex)
 compare(follow.text,"Stop following")
 verify(findChild(widget,"nextRadio").text.includes("123.900"))
 verify(findChild(widget,"motion").text.includes("170 kt"))
 compare(findChild(widget,"profile").shape,"jet")
 capture(card,"NEAREST_TEST_PHASE")
 capture(widget,"NEAREST_TEST_TREND")
 svc.data = {state:"ok", generatedAt:now, configured:true, nearest:arrival, followed:arrival}
 verify(!alertIcon.visible && flightIcon.visible)
 compare(flightIcon.text,"◎")
 var watched = Object.assign({}, arrival, {watched:true})
 svc.data = Object.assign({}, svc.data, {followed:watched})
 verify(alertIcon.visible && flightIcon.visible)
 compare(alertIcon.text,"!")
 compare(alertIcon.color.toString(),"#ff992e")
 compare(flightIcon.text,"◎")
 compare(flightIcon.color, Commons.Color.accent)
 tryVerify(() => flightIcon.x >= alertIcon.x + alertIcon.width)
 var urgent = Object.assign({}, watched, {emergencySquawk:"7700"})
 svc.data = Object.assign({}, svc.data, {followed:urgent})
 verify(alertIcon.visible && flightIcon.visible)
 compare(alertIcon.color.toString(),"#ff5252")
 compare(flightIcon.text,"◎")
 svc.data = Object.assign({}, svc.data, {nearest:Object.assign({},urgent,{hex:"ffffff"})})
 verify(alertIcon.visible && !flightIcon.visible)
 svc.data = Object.assign({}, svc.data, {nearest:arrival, followed:watched})
 verify(findChild(widget,"atcFrequency").text.includes("120.500 MHz"))
 svc.data = {state:"empty",configured:true,generatedAt:now,nearest:null,followed:null}
 verify(svc.waitingForFlight)
 verify(!findChild(widget,"openLiveAtc").visible)
 compare(widget.statusText,"◎ Awaiting position")
 svc.data = Object.assign({}, svc.data, {flightState:"possibleLanding",lastContactAt:svc.now-4})
 compare(widget.statusText,"◎ Possible landing")
 capture(card,"NEAREST_TEST_GROUND")
 verify(findChild(widget,"flightNotice").text.includes("Last contact"))
 svc.data = Object.assign({}, svc.data, {flightState:"reacquired",followed:watched})
 verify(findChild(widget,"flightNotice").text.includes("Contact restored"))
 capture(card,"NEAREST_TEST_RECOVER")
 wait(100)
 mouseClick(follow)
 verify(!svc.following)
 svc.summary={label:"N123AB",address:"abc123",airport:"KMIA",minutes:84,peak:41000,time:now}
 svc.data={state:"empty",configured:true,nearest:null}
 wait(50)
 verify(findChild(widget,"flightSummary").visible)
 capture(card,"NEAREST_TEST_SUMMARY")
 findChild(widget,"dismissSummary").clicked()
 verify(!svc.summary)
 console.log("REGRESSION PASS: left-click opens saved tracker for fresh aircraft; right-click details and middle-click settings verified")
 widget.close()
 } catch (error) {
 console.error(error, error.stack)
 }
 Qt.callLater(Qt.quit)
 }
 }
 IpcHandler {target:"preview"; function quit():void {Qt.quit()} }
}
