import importlib.util
import json
import math
import os
from pathlib import Path
import select
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('nearest',ROOT/'nearest.py')
n=importlib.util.module_from_spec(spec);spec.loader.exec_module(n)
NOW=1794129000
HOME={'latitude':36.2,'longitude':-86.52}

def row(**changes):
    return dict({'hex':'abc123','lat':36.21,'lon':-86.52,'alt_baro':5000,'seen_pos':1,'r':'N123AB','flight':'N123AB','t':'C172'},**changes)

def feed(*rows):return {'now':NOW*1000,'ac':list(rows)}

class NearestTests(unittest.TestCase):
    def test_out_of_bounds_timestamp_uses_invalid_feed_path(self):
        with self.assertRaisesRegex(ValueError, "clock"):
            n.nearest(dict(feed(), now=10**400), HOME, NOW)

    def test_out_of_bounds_position_does_not_hide_valid_contact(self):
        candidate, counts = n.nearest(
            feed(row(lat=10**400), row(hex="def456")), HOME, NOW
        )
        self.assertEqual(candidate["hex"], "def456")
        self.assertEqual(counts["invalidRejected"], 1)

    def test_nearest_military_beats_more_distant_civil(self):
        result,_=n.nearest(feed(row(lat=36.22),row(hex='def456',lat=36.201,dbFlags=1,r='10-0215')),HOME,NOW)
        self.assertEqual(result['hex'],'def456');self.assertTrue(result['military'])
    def test_ground_aircraft_excluded(self):
        result,counts=n.nearest(feed(row(lat=36.20001,alt_baro='ground'),row(hex='def456')),HOME,NOW)
        self.assertEqual(result['hex'],'def456');self.assertEqual(counts['groundRejected'],1)
    def test_surface_vehicles_excluded(self):
        self.assertIsNone(n.nearest(feed(row(category='C2')),HOME,NOW)[0])
    def test_unknown_military_classification_eligible(self):
        self.assertIsNotNone(n.nearest(feed(row()),HOME,NOW)[0])
    def test_no_altitude_unknown_airborne_excluded(self):
        self.assertIsNone(n.nearest(feed(row(alt_baro=None)),HOME,NOW)[0])
    def test_explicit_airborne_unknown_altitude_kept_unknown(self):
        candidate,_=n.nearest(feed(row(alt_baro=None,on_ground=False)),HOME,NOW)
        self.assertIsNone(candidate['altitudeFt'])
    def test_stale_positions_excluded(self):
        self.assertIsNone(n.nearest(feed(row(seen_pos=21)),HOME,NOW)[0])
    def test_provider_age_added_to_position_age(self):
        data=feed(row(seen_pos=15));data['now']-=6000
        self.assertIsNone(n.nearest(data,HOME,NOW)[0])
    def test_future_clock_rejected(self):
        data=feed(row());data['now']+=6000
        with self.assertRaises(ValueError):n.nearest(data,HOME,NOW)
    def test_wrong_timestamp_units_rejected(self):
        data=feed(row());data['now']=NOW
        with self.assertRaises(ValueError):n.nearest(data,HOME,NOW)
    def test_non_numeric_position_rejected(self):
        for bad in (True,None,'36.2',float('nan'),float('inf'),91):
            with self.subTest(bad=bad):self.assertIsNone(n.nearest(feed(row(lat=bad)),HOME,NOW)[0])
    def test_missing_age_not_zero(self):
        a=row();a.pop('seen_pos');self.assertIsNone(n.nearest(feed(a),HOME,NOW)[0])
    def test_outside_radius_excluded(self):
        self.assertIsNone(n.nearest(feed(row(lat=40)),HOME,NOW)[0])
    def test_one_mile_includes_near_and_excludes_far(self):
        # Along a meridian: 1 degree is about 69.1 statute miles.
        near=row(lat=HOME['latitude']+0.9/69.1)
        far=row(hex='def456',lat=HOME['latitude']+1.1/69.1)
        candidate,counts=n.nearest(feed(near,far),HOME,NOW,1)
        self.assertEqual(candidate['hex'],near['hex']);self.assertEqual(counts['eligible'],1)
        self.assertIsNone(n.nearest(feed(far),HOME,NOW,1)[0])
        self.assertIsNotNone(n.nearest(feed(far),HOME,NOW,2)[0])
    def test_miles_are_not_nautical_miles(self):
        self.assertIsNone(n.nearest(feed(row(lat=HOME['latitude']+1.1/69.1)),HOME,NOW,1)[0])
    def test_invalid_ranges_rejected(self):
        for value in (0,101,1.5,True,'1',float('nan')):
            with self.subTest(value=value),self.assertRaises(ValueError):n.nearest(feed(row()),HOME,NOW,value)
    def test_small_query_still_covers_rounded_home_offset(self):
        home={'latitude':36.249,'longitude':-86.549}
        url=n.query_url(home,1)
        radius=int(url.rsplit('/',1)[1]);offset=n.distance_bearing(home['latitude'],home['longitude'],36.2,-86.5)[0]/1852
        self.assertGreaterEqual(radius,offset+1609.344/1852)
        self.assertLess(radius,int(n.query_url(home,70).rsplit('/',1)[1]))
    def test_numeric_airline_uses_iata_style(self):
        a,_=n.nearest(feed(row(flight='BAW232')),HOME,NOW)
        self.assertEqual(a['displayId'],'BA232');self.assertEqual(a['callsign'],'BAW232')
    def test_ga_uses_tail_even_if_callsign_differs(self):
        a,_=n.nearest(feed(row(flight='EJA123',r='N123AB')),HOME,NOW)
        self.assertEqual(a['displayId'],'N123AB')
    def test_military_tail_takes_priority_over_airline_mapping(self):
        a,_=n.nearest(feed(row(flight='BAW232',r='10-0215',dbFlags=1)),HOME,NOW)
        self.assertEqual(a['displayId'],'10-0215')
    def test_alphanumeric_airline_callsign_not_invented_flight(self):
        a,_=n.nearest(feed(row(flight='BAW23X')),HOME,NOW)
        self.assertEqual(a['displayId'],'BAW23X');self.assertEqual(a['idKind'],'callsign')
    def test_regional_callsign_not_invented_codeshare(self):
        a,_=n.nearest(feed(row(flight='ENY1234')),HOME,NOW)
        self.assertEqual(a['displayId'],'ENY1234')
    def test_missing_tail_falls_back(self):
        a,_=n.nearest(feed(row(flight='RCH123',r=None,dbFlags=1)),HOME,NOW)
        self.assertEqual(a['displayId'],'RCH123')
    def test_markup_in_identifiers_falls_back_safely(self):
        a,_=n.nearest(feed(row(flight='<img src=x>',r='&lt;img&gt;',t='<svg>')),HOME,NOW)
        self.assertEqual(a['displayId'],'ABC123');self.assertEqual(a['aircraftType'],'')
        self.assertNotIn('<',json.dumps(a))
    def test_non_icao_address_uses_base_adsbx_link(self):
        a,_=n.nearest(feed(row(hex='~abc123')),HOME,NOW)
        self.assertEqual(a['adsbxUrl'],'https://globe.adsbexchange.com/')
    def test_nashville_atc_hints_require_local_position_and_flight_path(self):
        for expected, aircraft in (
            ('approachEast', row(lon=-86.50, track=245, baro_rate=-700)),
            ('approachWest', row(lon=-86.85, track=300, baro_rate=700)),
            ('tower', row(lat=36.155, lon=-86.6782, alt_baro=1050, track=180, baro_rate=-500)),
            ('airport', row(lon=-86.50, track=65, baro_rate=-700)),
            ('nashville', row(lat=36.25, lon=-86.60, track=205, baro_rate=-700)),
            ('nashville', row(lon=-86.50, track=245, baro_rate=None)),
            ('nashville', row(lon=-86.50, track=245, baro_rate=10**400)),
        ):
            with self.subTest(expected=expected, aircraft=aircraft):
                selected, _ = n.nearest(feed(aircraft), HOME, NOW, 40)
                self.assertEqual(selected['atcHint'], expected)
                self.assertNotIn('_radio', selected)

    def test_memphis_hint_is_limited_to_conservative_local_high_airspace(self):
        self.assertEqual(n.atc_lookup(36.21, -86.52, 33000, None, None)[0], 'memphisSmyrna')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 38000, None, None)[0], 'memphisClarksville')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 35000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(36.38, -86.90, 33000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(37.0, -86.52, 33000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 19000, None, None)[0], '')
        self.assertEqual(n.atc_lookup(36.21, -86.52, None, None, None)[0], '')

    def test_atlanta_terminal_uses_runway_alignment_and_falls_back_safely(self):
        self.assertEqual(n.atc_lookup(33.64954, -84.32, 3200, 270, -700)[0], 'atlantaFinalNorth')
        self.assertEqual(n.atc_lookup(33.64954, -84.389, 1400, 270, -600)[0], 'atlantaTowerNorth')
        self.assertEqual(n.atc_lookup(33.64954, -84.55, 3200, 90, -700)[0], 'atlantaFinalNorth')
        self.assertEqual(n.atc_lookup(33.6472, -84.32, 3200, 270, -700)[0], 'atlantaApproach')
        self.assertEqual(n.atc_lookup(33.73, -84.21, 5200, 55, 800)[0], 'atlantaDeparture')
        self.assertEqual(n.atc_lookup(33.64954, -84.32, 3200, 90, -700)[0], '')

    def test_selected_aircraft_location_controls_atc_with_different_saved_homes(self):
        aircraft = row(lat=33.64954, lon=-84.32, alt_baro=3200, track=270, baro_rate=-700)
        atlanta_home = {'latitude':33.6367, 'longitude':-84.4279}
        nearby, _ = n.nearest(feed(aircraft), atlanta_home, NOW, 20)
        outside, _ = n.nearest(feed(aircraft), HOME, NOW, 20)
        watched, _ = n.nearest(feed(aircraft), HOME, NOW, 20, {'N123AB'}, (), alerts_only=True)
        self.assertIsNone(outside)
        self.assertLess(nearby['distanceMi'], 20)
        self.assertGreater(watched['distanceMi'], 200)
        self.assertEqual(nearby['atcHint'], 'atlantaFinalNorth')
        self.assertEqual(watched['atcHint'], nearby['atcHint'])

    def test_miami_arrival_uses_the_airport_and_south_florida_cruise_uses_center(self):
        miami = {'latitude':25.79536, 'longitude':-80.29012}
        arrival = row(lat=25.79536, lon=-80.13, alt_baro=4000, track=270, baro_rate=-700)
        overflight = row(lat=25.9, lon=-80.44, alt_baro=35000)
        for aircraft, expected in ((arrival, ('airportApproach', 'KMIA')), (overflight, ('center', 'ZMA'))):
            with self.subTest(expected=expected):
                selected, _ = n.nearest(feed(aircraft), miami, NOW, 20)
                self.assertEqual((selected['atcHint'], selected['atcCode']), expected)
        distant = row(lat=33.64954, lon=-84.32, alt_baro=3200, track=270, baro_rate=-700)
        selected, _ = n.nearest(feed(distant), miami, NOW, 20, {'N123AB'}, (), alerts_only=True)
        self.assertTrue(selected['watched'])
        self.assertGreater(selected['distanceMi'], 500)
        self.assertEqual((selected['atcHint'], selected['atcCode']), ('atlantaFinalNorth', 'KATL'))

    def test_nationwide_snapshot_supports_noncontiguous_regions(self):
        airport_rows, airspace_rows = n.atc_data()
        self.assertGreater(len(airport_rows), 4000)
        self.assertEqual(len({code for code, _, _ in airspace_rows}), 23)
        for lat, lon, track, airport, center in (
                (61.17, -150.3, 90, 'PANC', 'ZAN'),
                (21.32, -157.74, 270, 'PHNL', 'ZHN')):
            with self.subTest(airport=airport):
                self.assertEqual(n.atc_lookup(lat, lon, 4000, track, -700)[:2], ('airportApproach', airport))
                self.assertEqual(n.atc_lookup(lat, lon, 35000, None, None)[:2], ('center', center))
        self.assertEqual(n.atc_lookup(18.43, -66, 35000, None, None)[:2], ('center', 'TJZS'))

    def test_center_lookup_extends_beyond_the_terminal_area_and_avoids_edges(self):
        self.assertEqual(n.atc_lookup(34.95, -84.90, 35000, None, None)[:2], ('center', 'ZTL'))
        self.assertEqual(n.atc_lookup(35.16, -89.99, 34000, None, None)[0], 'memphis')
        rings = next(rings for code, _, rings in n.atc_data()[1] if code == 'ZTL')
        boundary_lon, boundary_lat = rings[0][0]
        self.assertEqual(n.atc_lookup(boundary_lat, boundary_lon, 35000, None, None)[0], '')
        self.assertEqual(n.atc_lookup(32.70, -117.20, 35000, None, None)[:2], ('center', 'ZLA'))
        self.assertEqual(n.atc_lookup(52, 0, 35000, None, None), ('', '', ''))

    def test_tracking_links_are_public_pages(self):
        a,_=n.nearest(feed(row()),HOME,NOW)
        self.assertEqual(a['fr24Url'],'https://www.flightradar24.com/data/aircraft/n123ab')
        self.assertEqual(a['adsbxUrl'],'https://globe.adsbexchange.com/?icao=abc123')
    def test_emergency_priority_and_watchlist_use_every_eligible_aircraft(self):
        ordinary = row(r='N123AB', squawk='1200')
        watched = row(hex='def456', lat=36.215, r='n456zz', flight='BAW232')
        for code in ('7500', '7600', '7700', 7700):
            with self.subTest(code=code):
                emergency = row(hex='abc456', lat=36.218, squawk=code)
                result, _ = n.nearest(feed(ordinary, watched, emergency), HOME, NOW, 2, {'N456ZZ'})
                self.assertEqual(result['hex'], emergency['hex'])
                self.assertEqual(result['emergencySquawk'], str(code))
        result, _ = n.nearest(feed(ordinary, watched), HOME, NOW, 2, {'N456ZZ'})
        self.assertEqual(result['tail'], 'N456ZZ')
        self.assertTrue(result['watched'])
        self.assertEqual(result['emergencySquawk'], '')

    def test_squawk_selection_does_not_disable_tail_watch(self):
        ordinary = row()
        watched = row(hex='def456', lat=36.215, r='N456ZZ', squawk='7600')
        emergency = row(hex='123abc', lat=36.218, squawk='7700')
        for codes in ((), ('7500', '7600')):
            with self.subTest(codes=codes):
                result, _ = n.nearest(feed(ordinary, watched, emergency), HOME, NOW, 2, {'N456ZZ'}, codes)
                self.assertTrue(result['watched'])
                self.assertEqual(result['emergencySquawk'], '7600' if codes else '')

    def test_watch_and_emergency_exclude_ground_stale_and_out_of_range(self):
        ordinary = row(flight='N456ZZ', squawk='1200')
        ground = row(hex='def456', r='N456ZZ', squawk='7500', alt_baro='ground')
        stale = row(hex='abc456', r='N456ZZ', squawk='7600', seen_pos=21)
        distant = row(hex='def123', r='N456ZZ', squawk='7700', lat=36.25)
        result, _ = n.nearest(feed(ordinary, ground, stale, distant), HOME, NOW, 1, {'N456ZZ'})
        self.assertEqual(result['hex'], ordinary['hex'])
        self.assertFalse(result['watched'])
        self.assertEqual(result['emergencySquawk'], '')

    def test_bearing_distance(self):
        metres,bearing,direction=n.distance_bearing(0,0,0,1)
        self.assertAlmostEqual(metres,111195,delta=1);self.assertEqual(direction,'E');self.assertAlmostEqual(bearing,90)

    def test_any_range_returns_only_requested_fresh_airborne_matches(self):
        watched = row(hex='def456', lat=45, r='N456ZZ', squawk='7700')
        emergency = row(hex='abc456', lat=50, squawk='7600')
        other = row(hex='def123', lat=38)
        ground = row(hex='def124', lat=38, r='N456ZZ', squawk='7600', alt_baro='ground')
        stale = row(hex='def125', lat=38, r='N456ZZ', squawk='7600', seen_pos=21)
        snapshot = feed(watched, emergency, other, ground, stale)
        local, _ = n.nearest(snapshot, HOME, NOW, 20, {'N456ZZ'})
        self.assertIsNone(local)
        tail_match, _ = n.nearest(snapshot, HOME, NOW, 20, {'N456ZZ'}, (), alerts_only=True)
        squawk_match, _ = n.nearest(snapshot, HOME, NOW, 20, (), ('7600',), alerts_only=True)
        self.assertEqual(tail_match['hex'], watched['hex'])
        self.assertEqual(tail_match['emergencySquawk'], '')
        self.assertGreater(tail_match['distanceMi'], 250)
        self.assertEqual(squawk_match['hex'], emergency['hex'])
        self.assertFalse(squawk_match['watched'])
        self.assertEqual(min([tail_match, squawk_match], key=n.alert_priority), squawk_match)

    def test_wide_queries_are_independent_and_registrations_stay_out_of_curl_argv(self):
        tails, codes = {'N456ZZ', 'N123AB'}, {'7500', '7700'}
        self.assertEqual(list(n.wide_alert_queries(tails, codes, False, False)), [])
        tail_requests = list(n.wide_alert_queries(tails, codes, True, False))
        self.assertEqual(len(tail_requests), 1)
        url, requested_tails, requested_codes = tail_requests[0]
        self.assertEqual((requested_tails, requested_codes), (tails, ()))
        self.assertTrue(url.endswith('/registration/N123AB,N456ZZ'))
        with patch.object(n, 'read_curl', return_value=b'HTTP/2 200\r\n\r\n{}') as curl:
            n.fetch_url(url, None)
        command, _, request = curl.call_args.args
        self.assertNotIn('N456ZZ', ' '.join(command))
        self.assertIn(b'N456ZZ', request)
        squawk_requests = list(n.wide_alert_queries(tails, codes, False, True))
        self.assertEqual([url.rsplit('/', 1)[-1] for url, _, _ in squawk_requests], ['7500', '7700'])
    def test_horizontal_distance_not_altitude_selects_nearest(self):
        a,_=n.nearest(feed(row(lat=36.201,alt_baro=35000),row(hex='def456',lat=36.21,alt_baro=1000)),HOME,NOW)
        self.assertEqual(a['hex'],'abc123')
    def test_query_does_not_include_precise_home(self):
        home={'latitude':36.234567,'longitude':-86.543219}
        url=n.query_url(home)
        self.assertIn('/lat/36.2/lon/-86.5/',url);self.assertNotIn('234567',url);self.assertNotIn('543219',url)
    def test_response_size_limit_passed_to_curl(self):
        response=b'HTTP/2 200\r\ncontent-type: application/json\r\n\r\n'+json.dumps(feed(row())).encode()
        with patch.object(n,'read_curl',return_value=response) as run:
            self.assertEqual(n.fetch(HOME)['now'],NOW*1000)
            arguments=run.call_args.args[0];self.assertIn('--max-filesize',arguments);self.assertIn('--max-time',arguments)
            self.assertEqual(arguments[:2], ['curl', '-q'])
    def test_stream_rejects_oversized_headers_and_body(self):
        for output in (b"H" * 80, b"HTTP/2 200\r\n\r\n" + b"B" * 17):
            with self.subTest(output=output), patch.object(n, "MAX_HEADERS", 64), patch.object(n, "MAX_BODY", 16):
                command = [sys.executable, "-c", f"import os; os.write(1, {output!r})"]
                with self.assertRaises(n.FeedError) as failure:
                    n.read_curl(command)
                self.assertEqual(failure.exception.code, -1)

    def test_stream_discards_stderr_without_blocking(self):
        response = b"HTTP/2 200\r\n\r\n{}"
        command = [
            sys.executable, "-c",
            f"import os; os.write(2, b'x' * 200000); os.write(1, {response!r})",
        ]
        received = n.read_curl(command)
        self.assertIsInstance(received, bytes)
        self.assertEqual(received, response)

    def test_429_preserves_retry_after(self):
        response=b'HTTP/2 429\r\nretry-after: 120\r\n\r\n{}'
        with patch.object(n,'read_curl',return_value=response):
            with self.assertRaises(n.FeedError) as context:n.fetch(HOME)
            self.assertEqual(context.exception.code,429);self.assertEqual(context.exception.retry_after,120)

class FeedRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.now = NOW
        n.control(self.directory, dict(action="home", **HOME))

    def run_worker(self, responses, report_count):
        requests = []
        reports = []
        responses = iter(responses)

        def fetch(*_args):
            requests.append(self.now)
            result = next(responses)
            if isinstance(result, Exception):
                raise result
            return {"now": self.now * 1000, "ac": []}

        def emit(data):
            reports.append(data["state"])
            if len(reports) == report_count:
                n.stopping = True

        def sleep(seconds):
            self.now += seconds
            self.assertLess(self.now, NOW + 3000, "worker never reached the expected state")

        with (patch.object(n, "fetch", side_effect=fetch),
              patch.object(n, "emit", side_effect=emit),
              patch.object(n, "stopping", False),
              patch.object(n.time, "sleep", side_effect=sleep),
              patch.object(n.time, "time", side_effect=lambda: self.now),
              patch.object(n.time, "monotonic", side_effect=lambda: self.now),
              patch.object(n.fcntl, "flock", wraps=n.fcntl.flock) as lock):
            try:
                self.assertEqual(n.worker(self.directory), 0)
            finally:
                if lock.called:
                    os.close(lock.call_args.args[0])
        return requests, reports

    def test_outage_recovers_after_more_than_three_failures_and_caps_backoff(self):
        errors = [n.FeedError(status) for status in (0, 503, 408, 0, 502, 0, 503)]
        requests, reports = self.run_worker([*errors, None], 8)
        self.assertEqual(reports, ["offline"] * 7 + ["empty"])
        self.assertEqual([b - a for a, b in zip(requests, requests[1:])],
                         [20, 40, 80, 160, 320, 600, 600])
        circuit = n.read_local(self.directory / "circuit.json")
        self.assertEqual(circuit["failures"], 0)
        self.assertFalse(circuit["blocked"])
        self.assertNotIn("httpStatus", circuit)

    def test_rate_limit_survives_worker_restart_and_honours_retry_after(self):
        requests, reports = self.run_worker([n.FeedError(429, 900)], 1)
        self.assertEqual((requests, reports), ([NOW], ["rateLimited"]))
        circuit = n.read_local(self.directory / "circuit.json")
        self.assertEqual(circuit["nextAllowedAt"], NOW + 900)
        self.assertFalse(circuit["blocked"])
        requests, reports = self.run_worker([None], 2)
        self.assertEqual((requests, reports), ([NOW + 900], ["rateLimited", "empty"]))

    def test_provider_restriction_still_requires_manual_retry(self):
        requests, reports = self.run_worker([n.FeedError(403)], 1)
        self.assertEqual((requests, reports), ([NOW], ["blocked"]))
        self.now = NOW + 100
        requests, reports = self.run_worker([], 1)
        self.assertEqual((requests, reports), ([], ["blocked"]))


class LocalStateTests(unittest.TestCase):
    def test_coordinates_private_and_not_returned(self):
        with tempfile.TemporaryDirectory() as d:
            directory=Path(d)/'state';result=n.control(directory,dict(action='home',**HOME))
            self.assertEqual(result,{'ok':True});saved=json.loads((directory/'home.json').read_text())
            self.assertEqual(saved['latitude'],HOME['latitude']);self.assertEqual(stat.S_IMODE((directory/'home.json').stat().st_mode),0o600)
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode),0o700)
    def test_pause_resume_preserves_home_and_request_budget(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);n.control(p,dict(action='home',**HOME));n.write_local(p/'circuit.json',{'nextAllowedAt':NOW+120,'blocked':True})
            n.control(p,{'action':'pause'});self.assertFalse(n.read_local(p/'home.json')['enabled'])
            n.control(p,{'action':'resume'});self.assertTrue(n.read_local(p/'home.json')['enabled'])
            self.assertEqual(n.read_local(p/'circuit.json')['nextAllowedAt'],NOW+120)
    def test_invalid_home_does_not_replace_previous(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);n.control(p,dict(action='home',**HOME));before=(p/'home.json').read_bytes()
            with self.assertRaises(ValueError):n.control(p,{'action':'home','latitude':91,'longitude':0})
            self.assertEqual((p/'home.json').read_bytes(),before)
    def test_symlink_state_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'real').mkdir();(p/'link').symlink_to(p/'real')
            with self.assertRaises(ValueError):n.control(p/'link',dict(action='home',**HOME))
    def test_local_read_rejects_symlink_and_directory(self):
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d)
            regular = directory / "regular.json"
            regular.write_text("{}")
            link = directory / "link.json"
            link.symlink_to(regular)
            self.assertEqual(n.read_local(regular, "default"), {})
            self.assertEqual(n.read_local(link, "default"), "default")
            self.assertEqual(n.read_local(directory, "default"), "default")

    def test_local_read_rejects_growth_after_fstat(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "home.json"
            path.write_bytes(b"{}" + b" " * (n.MAX_LOCAL_STATE - 2))
            original_fstat = os.fstat

            def grow_after_stat(fd):
                info = original_fstat(fd)
                with path.open("ab") as stream:
                    stream.write(b" ")
                return info

            self.assertEqual(n.read_local(path), {})
            with patch.object(n.os, "fstat", side_effect=grow_after_stat):
                self.assertEqual(n.read_local(path, "default"), "default")

    def test_local_read_fifo_without_writer_returns_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "home.json"
            os.mkfifo(path)
            result = subprocess.run(
                [sys.executable, "-B", "-c",
                 "import sys, nearest; assert nearest.read_local(sys.argv[1], 'default') == 'default'",
                 str(path)],
                cwd=ROOT, timeout=3, check=False,
            )
            self.assertEqual(result.returncode, 0)

    def test_worker_reads_watchlist_privately_at_startup(self):
        command = [sys.executable, '-B', str(ROOT/'nearest.py'), 'worker', '--demo', '--watch-stdin']
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(b'N123AB\n')
                proc.stdin.flush()
                self.assertTrue(select.select([proc.stdout], [], [], 3)[0])
                self.assertTrue(json.loads(proc.stdout.readline())['nearest']['watched'])
                self.assertNotIn(b'N123AB', Path(f'/proc/{proc.pid}/cmdline').read_bytes())
            finally:
                proc.terminate()
                proc.wait(timeout=3)

    def test_worker_rejects_oversized_or_incomplete_watchlist(self):
        command = [sys.executable, '-B', str(ROOT/'nearest.py'), 'worker', '--demo', '--watch-stdin']
        for line in (b'A' * 512 + b'\n', b'N123AB'):
            with self.subTest(line=line):
                proc = subprocess.run(command, input=line, capture_output=True, timeout=3)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(json.loads(proc.stdout)['state'], 'error')
                self.assertNotIn(line, proc.stdout)

    def test_unconfigured_worker_performs_no_network_call(self):
        with tempfile.TemporaryDirectory() as d:
            p=subprocess.Popen([sys.executable,'-B',str(ROOT/'nearest.py'),'worker','--state-dir',d],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                ready,_,_=select.select([p.stdout],[],[],3);self.assertTrue(ready)
                status=json.loads(p.stdout.readline());self.assertEqual(status['state'],'configure');self.assertFalse(status['configured'])
                self.assertFalse((Path(d)/'circuit.json').exists());self.assertFalse((Path(d)/'home.json').exists())
            finally:p.terminate();p.communicate(timeout=3)

if __name__=='__main__':unittest.main(verbosity=2)
