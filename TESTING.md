# Test Nearest Aircraft · v0.3.0-beta.3

## Try the ZIP on Omarchy

Use a spare Omarchy account or a test machine without an existing Nearest Aircraft installation. The beta shares the stable plugin ID and settings. Leave an existing installation in place.

Extract the ZIP. In a terminal inside the extracted folder containing manifest.json, review the files and run the following for a fresh test account. The copy stops if the target already exists.

```bash
(
  set -eu
  id=shaggyrs6.nearest-aircraft
  base="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins"
  omarchy plugin validate .
  mkdir -p "$base"
  mkdir -m 700 "$base/$id"
  cp -R *.qml UiSafe.js nearest.py manifest.json atc_us.json radio_us.json i18n "$base/$id/"
  omarchy plugin enable "$id" --section centerBegin --index 0
  omarchy restart shell
)
```

Set a location in the popup. A nearby public landmark works. ADSB.fi receives an approximate search centre. Middle-click for range and alert settings. To end the trial, stop following, pause polling and run `omarchy plugin disable shaggyrs6.nearest-aircraft`. This leaves the files and settings in place.

## Beta 3 flight checks

1. Run `omarchy restart shell` after updating. Middle-click to check saved preferences and individual alert switches. Toggle the trend arrow during a climb or descent.
2. Follow a flight. Check speed, heading or track, vertical rate and phase. During a natural gap look for last contact and automatic recovery on the same address. The optional timeout counts successful missing-position checks only.
3. Watch for a possible landing. Three distinct ground fixes over at least 20 seconds should return the bar to normal. Check the last flight summary, tracker link and Dismiss button. A go-around before confirmation should keep following.
4. Compare the US frequency estimate and possible next facility during a steady approach and a turn. Report whether you heard the handoff. Memphis can show an estimate with a no-feed message.
5. Test one notification type at a time. Verify duplicates are suppressed. A watched takeoff requires ground coverage. Do not simulate emergency codes on real equipment.
6. Restart the shell. The temporary selection, history and summary should disappear. Preferences should persist.

## Beta 2 reliability checks

After installing, run `omarchy restart shell`. The restart clears any temporary Follow Flight selection. Check your saved range, watchlist, tracker and squawk settings.

- If a watchlist request is slow, check whether nearby traffic appears first.
- If the feed drops, right-click and check the retry countdown. Does polling recover without a restart? A provider rate limit pauses all requests. Please do not deliberately trigger a limit.
- When following a watched aircraft, look for both icons. A fresh emergency takes priority. During a partial outage, check whether the other lookups continue.

[Nearby result](screenshots/v0.3.0-beta.2/nearby-first.png) · [Followed alert](screenshots/v0.3.0-beta.2/follow-alert.png) · [Rate limit](screenshots/v0.3.0-beta.2/retry-countdown.png) · [Partial outage](screenshots/v0.3.0-beta.2/follow-recovery.png)

## Worldwide

Right-click a flight and choose **Follow this aircraft**. Check that the same flight stays selected beyond your radius and that **Stop following** returns to nearby traffic. A missing position should show a wait message. Aircraft without standard ICAO addresses may lack the follow option. LiveATC suggestions are US-focused.

## US LiveATC

Try an arrival, departure or overflight. Note the suggested facility and estimated frequency, then click the listening button. Did it open a player or a directory? Could you hear a matching callsign? If the aircraft changes areas, reopen the popup and compare. Browser audio does not retune itself.

## Feedback

[Report feedback on GitHub](https://github.com/shaggyrs6-netizen/omarchy-nearest-aircraft/issues/new) with the version and what happened. For radio feedback, include country or general airport area, flight phase, approximate altitude, suggested facility and MHz, what opened, and what you actually heard. “No receiver”, “wrong channel” and “couldn’t confirm” are all helpful. Please omit home coordinates, personal watchlists, identifiers and audio recordings.

[London example](screenshots/00-global-follow.png) · [Choose Follow](screenshots/01-follow-flight.png) · [Miami estimate](screenshots/02-miami-approach.png) · [Nashville player](screenshots/03-nashville-player.png) · [Miami Center](screenshots/04-miami-center.png) · [Memphis coverage gap](screenshots/05-memphis-no-feed.png)

All screenshots use synthetic aircraft in the real widget components.
