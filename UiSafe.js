.pragma library

// Shared shell tooltips may use AutoText. Remove markup delimiters even when
// the backend already validated the value; no network text becomes rich text.
function plain(value, limit) {
    if (typeof value !== "string" && typeof value !== "number") return ""
    return String(value).replace(/[<>&\x00-\x1f\x7f]/g, "").slice(0, limit || 256)
}
function number(value) { return typeof value === "number" && isFinite(value) }
function countdown(deadline, now) {
    if (!number(deadline) || !number(now) || deadline <= now) return ""
    var seconds = Math.ceil(deadline - now)
    var hours = Math.floor(seconds / 3600)
    function two(n) { return (n < 10 ? "0" : "") + n }
    return (hours ? hours + ":" : "") + two(Math.floor(seconds / 60) % 60) + ":" + two(seconds % 60)
}
function current(data, now) {
    var a = data ? data.nearest : null
    return !!(data && data.state === "ok" && a && number(a.positionTime) && number(data.generatedAt)
        && now - a.positionTime <= 20 && a.positionTime - now <= 5 && now - data.generatedAt <= 30)
}
function validLink(url, provider) {
    if (typeof url !== "string") return false
    if (provider === "adsbx") return /^https:\/\/globe\.adsbexchange\.com\/(\?icao=[0-9a-f]{6})?$/.test(url)
    if (provider === "fr24") return url === "https://www.flightradar24.com/"
        || /^https:\/\/www\.flightradar24\.com\/data\/(aircraft|flights)\/[a-z0-9-]{1,24}$/.test(url)
    if (provider === "radarbox") return /^https:\/\/www\.airnavradar\.com\/data\/registration(\/[A-Z0-9][A-Z0-9-]{0,23})?$/.test(url)
    if (provider === "flightaware") return /^https:\/\/www\.flightaware\.com\/live\/(flight\/[A-Z0-9][A-Z0-9-]{0,23})?$/.test(url)
    return false
}

function rangeMiles(value) { return number(value) && Math.floor(value) === value && value >= 1 && value <= 100 ? value : 70 }

function parseWatchTails(value) {
    if (typeof value !== "string" || value.length > 511) return null
    var tails = value.toUpperCase().split(/[\s,]+/).filter(function(tail) { return tail !== "" })
    if (tails.some(function(tail) { return !/^[A-Z0-9][A-Z0-9-]{0,23}$/.test(tail) })) return null
    var normalized = Array.from(new Set(tails)).join(",")
    return normalized.length <= 511 ? normalized : null
}

function tracker(value) {
    return ["fr24", "radarbox", "flightaware"].includes(value) ? value : "adsbx"
}

function trackerUrl(aircraft, provider) {
    if (provider === "adsbx") return aircraft.adsbxUrl
    if (provider === "fr24") return aircraft.fr24Url
    if (provider === "radarbox")
        return "https://www.airnavradar.com/data/registration" + (aircraft.tail ? "/" + aircraft.tail : "")
    if (provider === "flightaware") {
        var ident = aircraft.tail || aircraft.callsign
        return "https://www.flightaware.com/live/" + (ident ? "flight/" + ident : "")
    }
    return ""
}

function squawkCodes(value) {
    var supported = ["7500", "7600", "7700"]
    if (typeof value !== "string") return supported
    var selected = value.split(",")
    return supported.filter(function(code) { return selected.includes(code) })
}

var atcDirectories = {
    kbna: ["nashville", "tower", "approachEast", "approachWest", "nashvilleFinal"],
    katl: ["atlanta", "atlantaTower", "atlantaTowerNorth", "atlantaFinalNorth", "atlantaApproach", "atlantaDeparture"],
    zme: ["memphis", "memphisSmyrna", "memphisClarksville"]
}

function liveAtcDirectory(hint, facility) {
    if (typeof facility === "string") {
        if ((hint === "center" || hint === "regionalCenter") && /^(Z[A-Z]{2}|TJZS)$/.test(facility))
            return facility.toLowerCase()
        if (["airport", "airportTower", "airportApproach", "airportDeparture"].includes(hint)
                && /^[A-Z0-9]{3,4}$/.test(facility))
            return facility.toLowerCase()
    }
    return Object.keys(atcDirectories).find(code => atcDirectories[code].includes(hint)) || ""
}

function atcHint(value, facility) { return liveAtcDirectory(value, facility) ? value : "" }

// Only official browser player pages, with fixed, manually checked mount names.
function nashvillePlayer(hint, facility) {
    if (facility !== "KBNA") return ""
    var mount
    switch (hint) {
    case "tower": mount = "kbna_twr"; break
    case "approachEast": mount = "kbna_app_east"; break
    case "approachWest": mount = "kbna_app_west"; break
    case "nashvilleFinal": mount = "kbna_app_final"; break
    default: return ""
    }
    return "https://www.liveatc.net/hlisten.php?mount=" + mount + "&icao=kbna"
}

function liveAtcDirectoryUrl(hint, facility) {
    var directory = liveAtcDirectory(hint, facility)
    return directory ? "https://www.liveatc.net/search/?icao=" + directory : ""
}

function liveAtcUrl(hint, facility) {
    return nashvillePlayer(hint, facility) || liveAtcDirectoryUrl(hint, facility)
}

function liveAtcDirectoryChecked(directory) {
    return ["kbna", "katl", "kmia", "zma", "zme", "ztl"].includes(directory)
}

// Session-only preferences and event transitions. No shell command strings.
var options = {showTrend:true, notifyAirborne:true, notifyEntry:true, notifyEmergency:true,
               notifyLanding:true, notifyRestored:false, notifyRadio:false, expireFollow:false}
function option(settings, key) {
    return Object.prototype.hasOwnProperty.call(options,key)
        && (settings && typeof settings[key] === "boolean" ? settings[key] : options[key])
}
function safeId(value) {
    return typeof value === "string" && /^[A-Z0-9][A-Z0-9-]{0,23}$/.test(value) ? value : ""
}
function frequency(value) {
    return typeof value === "string" && /^1(?:1[89]|2[0-9]|3[0-6])\.[0-9]{3}$/.test(value) ? value : ""
}
function observeContacts(memory, rows, now, settings, emit) {
    // Coalesce endpoint overlap before evaluating any transitions.
    var latest = {}
    for (var r of rows.slice(0,64)) {
        if (!Array.isArray(r) || !/^~?[a-f0-9]{6}$/.test(r[0]) || !number(r[4])
            || now-r[4]>20 || r[4]-now>5 || !["inside","outside","ground"].includes(r[2])) continue
        if (!latest[r[0]] || latest[r[0]][4] <= r[4]) latest[r[0]]=r
    }
    for (var key of Object.keys(memory)) if (now-memory[key].time>600) delete memory[key]
    for (var address of Object.keys(latest)) {
        var row=latest[address], tail=safeId(row[1]), zone=row[2], squawk=row[3]
        var previous=memory[address]
        if (previous && previous.time>=row[4]) continue
        if (["7500","7600","7700"].includes(squawk) && (!previous || previous.squawk!==squawk))
            emit("notifyEmergency",address, (tail || address.toUpperCase())+" · "+squawk)
        if (tail && previous && previous.tail===tail && zone!=="ground") {
            if (previous.zone==="ground") emit("notifyAirborne",address,tail)
            if (zone==="inside" && previous.zone!=="inside") emit("notifyEntry",address,tail)
        } else if (tail && !previous && zone==="inside" && settings.ready) {
            emit("notifyEntry",address,tail)
        }
        memory[address]={time:row[4],zone:zone,tail:tail,squawk:squawk}
    }
    var keys=Object.keys(memory)
    if (keys.length>128) {
        keys.sort(function(a,b){return memory[a].time-memory[b].time})
        for (var k of keys.slice(0,keys.length-128)) delete memory[k]
    }
}
