# Nearest Aircraft v0.3.0-beta.3 · 26 December 2026

**Follow a flight from climb to landing.** The bar can show climb and descent arrows. The popup adds rotating aircraft profiles, flight phase, speed, track or heading and vertical rate when available.

- A short in-memory track supports reacquisition and US radio estimates. A steady track can show a possible next facility or frequency. Browser audio stays on the chosen feed.
- Three distinct ground fixes spanning 20 seconds or more end following and leave a dismissible summary. Missing coverage alone cannot confirm landing. The optional 15-minute timeout starts disabled.
- Middle-click for six individual notification switches. Watchlist takeoff and entry, emergency and landing alerts start enabled. Restored contact and frequency changes are opt-in.
- Following works wherever ADSB.fi provides coverage. Radio and nearby-airport estimates use bundled US data. Exact controller assignments and receiver coverage remain unverified.

After updating, run `omarchy restart shell`. The temporary selection and summary clear on restart. Verify your range, watchlist and squawk settings. See [test cases](TESTING.md) and [screenshots](README.md#screenshots).

---

# Nearest Aircraft v0.3.0-beta.2 · 22 December 2026

**See nearby aircraft sooner.** The bar shows fresh results while it checks your watchlist, selected squawk codes and followed aircraft. Requests still run one at a time. This update shortens the wait to see available results without increasing the polling rate.

- **Alerts and Follow Flight** — Reports for the same aircraft are combined. A newer emergency code can appear alongside the freshest position. A stale report no longer hides the next eligible aircraft.
- **Partial outages** — A slow or failed watchlist lookup need not interrupt Follow Flight. Individual lookups retry separately. A provider rate limit still pauses all requests.
- **Retry countdown** — Right-click to see which lookup is waiting and when it can retry. When no fresh aircraft is visible, the bar can show the countdown too. A fresh emergency keeps priority until the normal 20-second age limit.
- **Recovery and diagnostics** — Invalid saved retry fields are ignored independently. Valid cooldowns survive a restart. Diagnostic logs use curl error codes and connection timings to distinguish DNS, connection and response failures.

Follow Flight works worldwide where ADSB.fi has coverage. LiveATC suggestions remain US-focused. Frequencies are estimates and receiver coverage varies.

## Updating

After installing the beta, run `omarchy restart shell` to load the new service. Saved settings persist. The restart ends the temporary Follow Flight selection.

## Feedback wanted

If a lookup fails, tell us which one, what the countdown showed and whether fresh reports returned automatically. Please omit private locations, registrations and raw logs.

---

# Nearest Aircraft v0.3.0-beta.1 · 14 December 2026

**Follow a flight worldwide wherever ADSB.fi has fresh coverage.** Right-click an aircraft with a standard ICAO address and choose **Follow this aircraft**. The bar stays with it beyond your usual radius. Choose **Stop following** to return to the nearest aircraft.

- **◎** marks the selected aircraft. **! ◎** means the same aircraft also has a watchlist or emergency alert. An unrelated emergency temporarily takes priority.
- **Awaiting position** keeps the selection while fresh airborne reports are missing. Closing the popup keeps following. Restarting the shell clears the temporary selection.
- **US LiveATC suggestions** use position, altitude and direction. The offline snapshot includes FAA radio records for 1,806 airports. Some US approaches, departures and towers show estimated frequencies. During climb or descent a regional Center directory may be the best match.
- Selected Nashville matches open a browser player. Other locations generally open a directory. Memphis estimates can show a known gap in listening coverage. A browser player already open stays on its channel.
- This trial also includes the Pause fix, clearer clock and Retry messages, rate-limit recovery for Any range, longer feed timeouts and bounded local diagnostics.

Following can send the aircraft's address to ADSB.fi. Radio matching happens locally. These estimates cannot confirm controller assignments or reception. For hobby use only.

See [the tester guide](TESTING.md) for installation, examples and feedback.

---

# Nearest Aircraft v0.2.2

- **Automatic feed recovery.** The aircraft feed retries after temporary outages and rate limits. Retry delays start at 20 seconds and increase to 10 minutes. A longer provider cooldown takes precedence. Access restrictions still require manual retry.
- **More reliable polling.** Changing polling settings waits for the old worker to exit before starting another with the latest settings. A successful poll after sustained uptime restores the crash retry budget. Repeated rapid crashes still stop the worker.
- **Clearer LiveATC wording.** Specific frequencies are labelled **Estimated frequency**. Both Memphis sector estimates still show **No matching LiveATC feed listed**.

## Updating an existing install

Apply the update using Omarchy's plugin controls, then run this command to load the new service code.

```sh
omarchy restart shell
```

The restart preserves your saved location, search range, watchlist and alert settings.

## Validation

The release ZIP was tested from a clean extraction. All 60 Python tests, JavaScript UI checks, Omarchy manifest validation, the Quickshell popup test and the three worker lifecycle tests passed. Feed recovery was tested with simulated outages and rate limits.

---

# Nearest Aircraft v0.2.1

## Nationwide U.S. LiveATC lookup

Right-click the bar widget for the LiveATC directory relevant to the displayed aircraft. Your saved location still sets your search radius. If a distant watched aircraft triggers an Any range alert, the popup uses that aircraft's location to choose the directory.

The lookup runs locally with FAA data for 4,721 public-use airports and 23 upper-airspace facilities. A low-altitude match can suggest an airport, tower, approach or departure. A high-altitude match can suggest a Center. The popup leaves the frequency unknown unless it has enough evidence for a specific estimate. It labels feed availability as unverified when the directory has not been checked.

The existing watchlist, squawk alerts, search radius and default tracker carry over when updating from the previous release.

## Screenshots

These captures use simulated aircraft. The Miami airport and Miami Center directory listings were checked.

| Case | Popup destination | Screenshot |
| --- | --- | --- |
| Miami arrival | Miami International approach (KMIA) | [Miami arrival](screenshots/miami-arrival.png) |
| South Florida overflight | Miami Center (ZMA) | [South Florida overflight](screenshots/south-florida-overflight.png) |
| Distant watched aircraft | Atlanta Final Approach (KATL) | [Distant watched aircraft](screenshots/distant-watched-aircraft.png) |

[FAA airport data](https://catalog.data.gov/dataset/aviation-facilities) · [FAA upper airspace boundaries](https://www.arcgis.com/home/item.html?id=67885972e4e940b2aa6d74024901c561)
