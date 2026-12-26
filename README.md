# Nearest Aircraft

[![Nearest Aircraft beta 3 · Flight following and US radio suggestions](media/v0.3.0-beta.3/Nearest-Aircraft-thumbnail.png)](https://github.com/shaggyrs6-netizen/omarchy-nearest-aircraft/blob/main/media/v0.3.0-beta.3/Nearest-Aircraft-beta-3.mp4)

**New in beta 3** · Follow a flight through coverage gaps, see its phase, get optional desktop alerts and check a possible next US radio facility. A likely landing returns the bar to nearby traffic.

**[Watch the 33-second Beta 3 demo](https://github.com/shaggyrs6-netizen/omarchy-nearest-aircraft/blob/main/media/v0.3.0-beta.3/Nearest-Aircraft-beta-3.mp4)** · [Download the 1080p MP4](https://github.com/shaggyrs6-netizen/omarchy-nearest-aircraft/releases/download/v0.3.0-beta.3/Nearest-Aircraft-beta-3.mp4)

Follow a simulated flight into Miami, explore desktop alerts and see a possible US radio handoff and landing summary. Includes narration and captions.

**v0.3.0-beta.3** · [Start here for beta installation and testing](TESTING.md) · [Animated preview](media/v0.3.0-beta.3/preview.gif) · [Changes](release-notes.md)

Follow Flight works worldwide wherever ADSB.fi has coverage. The radio suggestions focus on US airspace.

A compact Omarchy bar widget showing the nearest **reported airborne aircraft** to a location you set locally.

**Flight or tail number · Altitude · Distance**

- Civil, Military and unclassified aircraft are eligible.
- Search range from **1 to 100 statute miles**, default 70 miles.
- Airline flight numbers where reliably derivable, such as `BAW232 → BA232`; registrations preferred for GA and provider-flagged military aircraft.
- Red emergency squawk alerts, an orange tail-number watchlist and a selectable tracker that opens in your default browser.
- Separate range controls for watched tails and emergency squawks, plus an aircraft-based U.S. LiveATC directory lookup.
- Theme-aware compact readout, local home settings, pause/resume and demonstration mode.
- Live aircraft data from [ADSB.fi](https://adsb.fi/), normally refreshed every ten seconds while configured and enabled. Slow requests and provider cooldowns can extend that interval.

## Screenshots

These examples use synthetic flights and simulated outages in the real Omarchy widget.

| Miami approach and possible next frequency | Desktop alerts and flight options |
|---|---|
| ![Approach](screenshots/v0.3.0-beta.3/approach.png) | ![Alert switches](screenshots/v0.3.0-beta.3/options.png) |

[Bar](screenshots/v0.3.0-beta.3/trend.png) · [Contact restored](screenshots/v0.3.0-beta.3/recovered.png) · [Ground check](screenshots/v0.3.0-beta.3/landing.png) · [Flight summary](screenshots/v0.3.0-beta.3/summary.png) · [Memphis coverage gap](screenshots/v0.3.0-beta.3/memphis.png)

| Nearby result during a watchlist retry | Emergency on a followed aircraft |
| --- | --- |
| ![Watchlist retry](screenshots/v0.3.0-beta.2/nearby-first.png) | ![Followed aircraft squawking 7700](screenshots/v0.3.0-beta.2/follow-alert.png) |

| Provider cooldown | Follow Flight during a nearby search outage |
| --- | --- |
| ![Rate limit countdown](screenshots/v0.3.0-beta.2/retry-countdown.png) | ![Nearby search retry](screenshots/v0.3.0-beta.2/follow-recovery.png) |

### Worldwide tracking and US listening examples

| Follow Flight near London | Miami approach and watchlist |
| --- | --- |
| ![Follow Flight](screenshots/00-global-follow.png) | ![Watched and followed](screenshots/02-miami-approach.png) |

[Start following](screenshots/01-follow-flight.png) · [Nashville player](screenshots/03-nashville-player.png) · [Miami Center](screenshots/04-miami-center.png) · [Memphis coverage gap](screenshots/05-memphis-no-feed.png)

## Requirements

Omarchy Quattro with the Quickshell service/bar-widget plugin API, **Python 3** and **curl** on PATH. No API key or paid subscription is needed. The Python helper uses only the standard library. Node.js and Qt Test are needed only for the developer checks below.

## Install the public version

For the beta ZIP, follow [TESTING.md](TESTING.md) instead.

Review the code and install using Omarchy's plugin manager:

```sh
omarchy plugin add https://github.com/shaggyrs6-netizen/omarchy-nearest-aircraft --enable
```

If you installed without enabling it:

```sh
omarchy plugin enable shaggyrs6.nearest-aircraft --section centerBegin --index 0
```

This places the widget beside the clock. An existing manually installed plugin with the same ID should be reviewed before replacing it; do not overwrite its directory blindly.

## Set your location and range

1. Click **Set home** in the bar.
2. Enter decimal latitude and longitude from your own map pin.
3. Click **Save home & start** to begin polling.

The widget performs **no address lookup**. Exact coordinates are stored privately on your machine. Nothing polls before a valid location is saved.

Middle-click the bar widget to open **Settings**. Change **Search range** there and click **Apply**, or change it in the widget settings. Range is a whole number from 1 to 100 miles and persists across restarts. The popup also has **Pause polling**, **Resume polling** and **Change home** controls.

To open the popup from a terminal:

```sh
omarchy-shell shaggyrs6.nearest-aircraft open
```

To set the range from a terminal:

```sh
omarchy bar set shaggyrs6.nearest-aircraft rangeMiles 10 --json
```

**Demonstration mode** in widget settings uses synthetic aircraft, with a clearly labelled popup. It makes no feed requests and does not read your saved home.

## Alerts and tracking

In **Settings**, turn **Emergency squawk alerts** on or off and choose which codes to flag. All three codes are selected by default. Turning alerts off keeps your selections for next time.

Enter one or more registrations under **Watched tail numbers**, separated by commas, and click **Apply**. Matches use the feed's registration. The bar shows red for a selected emergency squawk, then orange for a watchlist match, then its normal nearest-aircraft readout. When multiple aircraft qualify at the same priority, the closest one is shown.

**Watched tail range** and **Squawk alert range** can each use **Selected range** or **Any range**. Selected range is the default and follows your saved search radius. Any range checks for matching fresh airborne reports throughout ADSB.fi coverage. Ordinary nearest-aircraft results still use your saved radius.

The **Default tracker** menu saves your choice between ADS-B Exchange, Flightradar24, AirNav Radar (RadarBox) and FlightAware. ADS-B Exchange is the default. Left-click an active aircraft in the bar to open your choice in the default browser. Right-click opens the aircraft details. The watchlist and tracker choice are saved in Omarchy's shell settings.

## Follow Flight

Right-click a fresh contact with a standard ICAO address and choose **Follow this aircraft**. Closing the popup leaves the selection active. An emergency alert temporarily takes priority and the popup identifies the retained selection. **Stop following**, switching to demo mode or restarting the shell/service clears the selection.

- **Awaiting position** keeps the selected address through a coverage gap. The popup shows the time since last contact when available. A newer position for that address restores contact automatically, even outside the search radius. A matching callsign or tail alone cannot take over the selection.
- **Possible landing** means the feed reported a fresh ground position. Three distinct ground positions spanning at least 20 seconds, with no gap over 35 seconds between fixes, end Follow Flight. The bar resumes normal selection. The popup keeps the last flight summary in memory until dismissed, replaced, demo mode or shell restart. Peak altitude and duration cover the time followed. A nearby airport is an estimate based on a distinct US airport within 4 km of the last ground fix. A fresh airborne report cancels a pending landing.
- If ground coverage disappears, the worker keeps looking by default. An optional timeout ends the selection after 15 minutes of successful checks without a position. Failed requests and long gaps do not count towards the timeout. A low altitude, timeout or missing signal alone cannot confirm a landing.

The worker keeps up to 30 airborne positions from the last five minutes in memory for the followed aircraft. This history disappears when following ends or the worker restarts. It is never saved to disk or sent to LiveATC. The summary stores only a few figures and the aircraft address in memory. Opening its tracker link sends that address to ADS-B Exchange.

## Flight options and alerts

Middle-click and scroll to **Flight options and desktop alerts**. The bar shows climb or descent arrows by default. The rotating symbol shows ground track when available. The popup distinguishes true heading from ground track. Missing speed, track and vertical rate can be estimated from recent positions. Flight phases and type silhouettes are approximate.

Watched takeoff, range entry, emergency and landing alerts start enabled. Contact restored, frequency changes and automatic timeout start disabled. Each option has a separate switch. Desktop alerts use the local notify-send utility and may display aircraft identifiers. The plugin requests transient alerts. Desktop notification policies may affect visibility and retention.

Takeoff requires an observed ground-to-air transition. Range entry can be inferred from first detection inside the radius after initial polling. Reception gaps can affect these estimates. Duplicate alerts are suppressed for five minutes. At most 64 alert reports are considered per completed poll, prioritising emergency codes. Frequency changes require two matching updates. No alert is guaranteed.

Following uses the aircraft address, so a change of address cannot be followed automatically. When existing reports lack a fresh position, the worker can send that address to ADSB.fi for an additional lookup outside your search radius. Pause stops requests. The selection stays in memory and does not change the saved watchlist or alert ranges.

## Listen on LiveATC

While following, the worker compares recent movement with the current track. On a steady course it projects up to three minutes ahead in 30-second steps. Two successive matches can produce a **Possible next** suggestion. Turns, missing data and unclear matches may suppress it. Moderate confidence means an estimated frequency and a consistent track. Limited confidence means less supporting evidence. These are informal estimates for hobby use only. The plugin cannot observe radio tuning, verify handoffs or retune an open player.

Right-click the widget for a LiveATC shortcut when it can match the displayed aircraft to a U.S. airport or Center. Your saved location is used to measure distance and apply your search radius. The displayed aircraft's position, altitude and flight path determine the ATC suggestion, including for distant Any-range alerts.

- **Airports:** The bundled FAA data covers public-use airports across all 50 states. The popup can suggest an airport, tower, approach or departure directory. It uses airport elevation, distance and track and withholds the shortcut when nearby airport matches are too close to call. FAA primary tower, approach and departure records support estimates across the US. Ambiguous channels, unknown runways and sector edges can leave the frequency unknown. Operating hours and active controller assignments are not verified. [FAA airport data](https://catalog.data.gov/dataset/aviation-facilities)
- **Centers:** Between 10,000 and 20,000 ft, a regional directory may be available outside terminal matches. High-altitude reports well inside the bundled FAA upper airspace boundaries get a Center directory. The two Memphis sector estimates remain available. Other Center matches leave the sector frequency unknown. [FAA airspace boundaries](https://www.arcgis.com/home/item.html?id=67885972e4e940b2aa6d74024901c561)
- **Nashville:** For a matched KBNA aircraft, the main button opens LiveATC’s browser player for Tower, East, West or Final. West also carries Final. A descending aircraft aligned with a [Nashville runway](https://www.faa.gov/air_traffic/publications/atpubs/aip_html/part3_ad_2.0_tennessee.html) can receive a Final estimate. A secondary button suggests a possible handoff when appropriate. **Browse Nashville feeds** opens the full directory. These are estimates and the aircraft’s actual radio assignment may differ.
- **LiveATC coverage:** Other facilities and uncertain Nashville matches open the provider’s public directory. If the directory hasn’t been manually checked, the popup says **LiveATC feed availability unverified**. The two Memphis no-feed notes reflect a manual check of those exact frequencies. Controller assignments and feed availability can change. [LiveATC feed directory](https://www.liveatc.net/feedindex.php)

## Pause, disable or remove

Closing the popup leaves the bar and polling running. Use **Pause polling** to retain the widget but stop requests.

Disable the plugin:

```sh
omarchy plugin disable shaggyrs6.nearest-aircraft
```

Remove it using the plugin manager:

```sh
omarchy plugin remove shaggyrs6.nearest-aircraft
```

Disabling stops the owned worker. Removing the plugin does not intentionally delete your private home settings under `~/.local/state/nearest-aircraft`; review that directory separately if you also want to remove saved location data. This plugin does not install a systemd service, independent autostart, privileged component or configuration hook.

## Privacy and network access

Your exact location is saved in `home.json` under `$XDG_STATE_HOME/nearest-aircraft` (normally `~/.local/state/nearest-aircraft`), with directory permissions 0700 and file permissions 0600. Range, demo and watchlist settings are stored in Omarchy's normal shell settings. The worker receives the watchlist over a private stdin pipe.

ADSB.fi receives a search centre **rounded to 0.1 degrees** and an expanded radius covering your selected circle. This still reveals an approximate area to the provider. Exact distance ranking happens locally. No raw aircraft responses, location history or analytics are saved. Opening a tracking link contacts the chosen external site through your browser.

Selecting **Any range** for the watchlist sends your saved registrations to ADSB.fi to look them up. **Selected range** checks those registrations locally. Any-range squawk requests send the selected emergency codes.

One Python worker is shared across bar instances. A lock and persisted request budget prevent duplicate polling during reloads. Requests use fixed HTTPS sources, connection/overall timeouts and response-size limits. Nearby failures retry automatically with backoff from 20 seconds to 10 minutes. A watchlist, individual squawk or flight lookup can retry independently after 30 seconds. HTTP 429 pauses all lookups. Longer provider retry delays are respected. Other nearby HTTP 4xx responses stop automatic polling, except 408 (request timeout). Resume and manual retry preserve valid provider cooldowns.

The worker sends fresh nearby results to the bar before waiting for extra lookups. Later results can update the selection or raise an alert. Requests are still spaced and run one at a time. An aircraft being followed or a higher-priority alert can stay visible while checks finish, subject to the same 20-second position age limit.

## Aircraft identifiers and coverage

Distance is horizontal. Ground contacts and surface vehicles are excluded. Positions must be no more than 20 seconds old, including provider delay; stale positions stop appearing as current.

Known numeric airline callsigns use a small curated ICAO/IATA mapping. Regional codeshares and alphanumeric callsigns remain as broadcast; marketed flight numbers cannot always be reconstructed. Missing tail numbers fall back to callsign, then contact address. Military metadata can be missing or incomplete.

Barometric altitude is preferred; a GPS/geometric fallback is labelled in the popup. Unavailable altitude is `? ft`. This is the nearest aircraft **reported by the available feed**, not a guarantee of every aircraft physically nearby. It is an interest widget, not a navigation or safety instrument.

Flightradar24 opens a public aircraft page where a registration is known, otherwise a recognised flight page or homepage. ADS-B Exchange selects the ICAO contact where supported. Neither link guarantees that the other provider has a current track.

## Updates and troubleshooting

Use Omarchy's normal plugin update controls. **Restart the Omarchy shell after every Nearest Aircraft update.** Run this command to load the new service code.

```sh
omarchy restart shell
```

Omarchy keeps the aircraft service running during ordinary plugin reloads, so a reload can leave the previous service code active. The restart preserves your saved settings. **Do not use `omarchy refresh shell`** for this step because it resets shell configuration.

If the bar shows **Offline** or **Rate limited**, it will try again automatically. Right-click for the retry countdown and the affected lookup. The countdown shows the earliest permitted attempt. A request already in progress can delay it. An active aircraft stays visible during a partial outage, and a fresh emergency takes priority over the countdown. **Lookup unavailable** means the followed flight lookup failed. **Awaiting position** means there is no fresh airborne report. For **Feed stopped**, resolve the provider restriction or earlier feed problem, then use **Retry feed** in the popup. Existing stops saved by an older version still require this one-time retry. Status without home coordinates:

```sh
omarchy-shell shaggyrs6.nearest-aircraft.service status
```

The worker gives nearby requests up to 20 seconds and watchlist or flight lookups up to
6 seconds. Each squawk lookup has a 2-second timeout. It keeps up to 48 recent failures or unusually slow successes in the private local file
`$XDG_STATE_HOME/nearest-aircraft/feed-diagnostics.json` (normally under
`~/.local/state`). It records the request type, exit status and elapsed time
at connection milestones when curl can report them. The file contains
no URLs, locations, registrations, squawk values or aircraft responses.

## Development checks

```sh
./bin/test
./bin/test-gui
./bin/test-worker
```

The first command runs Python tests, UI safety checks and Omarchy manifest validation. The second checks bar clicks, popup details and settings in an isolated Qt instance. The third exercises worker replacement and crash recovery with an offline helper. Both Qt checks use test data and leave your home settings and live feed alone.

The ATC lookup uses a bundled FAA snapshot at runtime. Maintainers can refresh it with `./bin/update-atc-data`, review the resulting `atc_us.json`, and rerun the checks above. The refresh command contacts the FAA data services.

## Licence and attribution

Source: [MIT](LICENSE). See [NOTICES.md](NOTICES.md). The preview is AI-generated promotional artwork. Widget screenshots use simulated aircraft.

Aircraft data is provided by [ADSB.fi](https://adsb.fi/). Its [open-data rules](https://github.com/adsbfi/opendata) allow personal, non-commercial use and require attribution; those service rules are separate from the source-code licence. No live feed dataset is redistributed here. Flightradar24, ADS-B Exchange, Omarchy and airline names belong to their respective owners; no endorsement is implied.
