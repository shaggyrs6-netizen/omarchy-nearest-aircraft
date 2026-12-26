import importlib.util
import json
import math
import os
from pathlib import Path
import select
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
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

class FlightTrackTests(unittest.TestCase):
    def setUp(self):
        self.track = n.FlightTrack()

    def poll(self, offset, *rows, partial=False):
        now = NOW + offset
        reports = n.PollReports(HOME, 20, (), (), False, False, 'abc123', self.track)
        reports.add(dict(now=now*1000, ac=list(rows)), now, 'nearby')
        with patch.object(n.time, 'time', return_value=now):
            return n.selection_report(reports, {}, {}, partial=partial)

    def test_ground_must_be_fresh_distinct_and_sustained(self):
        ground = row(alt_baro='ground')
        self.poll(0, row())
        self.poll(10, ground, partial=True)
        self.assertEqual(self.track.ground_count, 0)
        self.assertEqual(self.poll(10, ground, ground)['flightState'], 'possibleLanding')
        self.poll(20, dict(ground, seen_pos=11))
        self.assertEqual(self.track.ground_count, 1)
        self.poll(21, ground)
        self.assertEqual(self.poll(25, ground)['flightState'], 'possibleLanding')
        self.assertEqual(self.poll(31, ground)['flightState'], 'landed')

    def test_ground_interruptions_and_go_around(self):
        ground = row(on_ground=True, alt_baro=None)
        self.poll(0, ground)
        self.poll(10, ground)
        self.assertEqual(self.poll(20, row(alt_baro=300))['flightState'], 'reacquired')
        self.poll(30, ground)
        self.poll(40, ground)
        self.assertEqual(self.poll(50)['flightState'], 'searching')
        self.assertEqual(self.poll(60, ground)['flightState'], 'possibleLanding')
        self.poll(70, ground)
        self.assertEqual(self.poll(120, ground)['flightState'], 'possibleLanding')

    def test_ground_noise_and_old_fixes_cannot_replace_contact(self):
        self.poll(0, row())
        for invalid in [dict(category='C1'), dict(seen_pos=21), dict(on_ground=False),
                        dict(hex='aaaaaa'), dict(lat=None)]:
            self.assertEqual(self.poll(5, row(alt_baro='ground', **invalid))['flightState'], 'searching')
        self.assertIsNone(self.poll(10, row(seen_pos=11))['followed'])
        self.assertIsNone(self.poll(11, row(seen_pos=15))['followed'])
        self.assertEqual(self.poll(12, row(lat=25.7))['flightState'], 'reacquired')
        result = self.poll(20, row(seen_pos=10), row(alt_baro='ground'))
        self.assertIsNone(result['nearest'])
        self.assertIsNone(result['followed'])

    def test_history_bounded_private_and_deduplicated(self):
        for index in range(40):
            result = self.poll(index, row(lat=25.7, track=270, baro_rate=-500))
        self.assertIsNone(result['nearest'])
        self.assertEqual(result['followed']['hex'], 'abc123')
        self.assertNotIn('25.7', json.dumps(result))
        self.assertNotIn('history', result)
        self.poll(40, row(seen_pos=2))
        self.assertEqual(len(self.track.history), 30)
        self.assertEqual(self.track.history[0].time, NOW+9)
        self.assertEqual(self.track.history[-1].vertical_rate, -500)
        self.track.prune(NOW+339)
        self.assertFalse(self.track.history)


class MotionTests(unittest.TestCase):
    def test_miami_trend_fills_missing_motion_and_predicts_tower(self):
        track = n.FlightTrack()
        for step in (2,1,0):
            stamp = NOW - 10*step
            reports = n.PollReports(HOME,20,(),(),False,False,'abc123',track)
            sample = row(lat=25.70-.005*step,lon=-80.16+.0068*step,
                         alt_baro=4000+183*step,seen_pos=0)
            reports.add(dict(now=stamp*1000, ac=[sample]), stamp, 'follow')
            _, arrival = reports.select(stamp)
            if step:
                self.assertIsNone(arrival.get('nextRadio'))
            track.observe(stamp,reports.selected,0)
        self.assertEqual(arrival['phase'],'approach')
        self.assertEqual(arrival['confidence'],'moderate')
        self.assertEqual(arrival['radioMHz'],'120.500')
        self.assertEqual(arrival['nextRadio'],dict(code='KMIA',hint='airportTower',mhz='123.900'))
        self.assertIsNone(arrival['headingDeg'])
        self.assertAlmostEqual(arrival['trackDeg'],309,delta=2)
        self.assertAlmostEqual(arrival['speedKt'],170,delta=5)
        self.assertNotIn('_radio',arrival)
        track.history[-2] = track.history[-2]._replace(heading=110)
        self.assertIsNone(reports.select(stamp)[1].get('nextRadio'))

    def test_phases_and_invalid_motion(self):
        for rate,alt,phase in [(400,4500,'climb'),(-500,28000,'descent'),(0,29000,'cruise'),
                               (100,3000,'level'),(None,3000,'unknown')]:
            result,_ = n.nearest(feed(row(alt_baro=alt,baro_rate=rate,track=310,true_heading=300)),HOME,NOW)
            self.assertEqual(result['phase'],phase)
            self.assertEqual(result['headingDeg'],300)
        result,_ = n.nearest(feed(row(track=999,baro_rate=10**400,true_heading='bad',gs=-1)),HOME,NOW)
        for field in ('speedKt','trackDeg','headingDeg','verticalFpm','nextRadio'):
            self.assertIsNone(result.get(field))

    def test_watchlist_ground_requires_requested_tail_and_exact_address(self):
        track = n.FlightTrack()
        for step in range(3):
            stamp=NOW+step*10
            reports=n.PollReports(HOME,20,('N123AB',),(),True,False,'abc123',track)
            ground=row(alt_baro='ground',lat=25.79536,lon=-80.29012)
            def add(r):
                reports.add(dict(now=stamp*1000,ac=[r]),stamp,'watchlist',tails=('N123AB',))
            add(dict(ground,r='N777XX'))
            add(dict(ground,hex='abc456'))
            self.assertFalse(reports.has_position(stamp))
            add(ground)
            self.assertTrue(reports.has_position(stamp))
            with patch.object(n.time,'time',return_value=stamp):
                result=n.selection_report(reports,{}, {})
            self.assertEqual(result['contacts'][0][2],'ground')
        self.assertEqual(result['flightState'],'landed')
        self.assertEqual(result['airportNear'],'KMIA')
        self.assertNotIn('25.79536',json.dumps(result))
        self.assertFalse(n.landing_airport(0,0))

    def test_alert_batch_bounded_and_prioritised(self):
        reports=n.PollReports(HOME,20,('N123AB',),('7700',),False,False,'')
        reports.add(feed(*[row(hex=f'{i:06x}') for i in range(100)],row(squawk='7700')),NOW,'nearby')
        with patch.object(n.time,'time',return_value=NOW):
            result=n.selection_report(reports,{}, {})
        self.assertEqual(len(result['contacts']),64)
        self.assertEqual(result['contacts'][0][3],'7700')
        self.assertLess(len(json.dumps(result)),16384)

    def test_projection_rejects_unstable_or_incomplete_motion(self):
        for rate,speed in [(None,200),(0,None),(5000,180),(-100,900)]:
            self.assertIsNone(n.projected_radio(25.70,-80.16,3000,310,rate,speed,('airport','KMIA','')))
        with patch.object(n,'atc_lookup',side_effect=[('center','ZMA',''),('center','ZTL','')]*3):
            self.assertIsNone(n.projected_radio(25.70,-80.16,30000,310,0,400,('center','ZMA','')))


class FlightTests(unittest.TestCase):
    def test_terminal_estimates(self):
        for code, frequency, position in [
                ('KMIA', '120.500', (25.70,-80.16,4000,310,-700)),
                ('KMIA', '125.500', (25.70,-80.16,4000,130,700)),
                ('KORD', '119.000', (41.98,-87.75,4000,270,-700)),
                ('KJFK', '135.900', (40.64,-73.60,4000,90,700)),
                ('PANC', '118.300', (61.17,-150.05,700,90,-700)),
                ('PHNL', '124.800', (21.32,-157.74,4000,90,700)),
                ('KSEA', None, (47.45,-122.15,4000,270,-700)),
                ('KMIA', None, (25.79536,-80.13,4000,270,-700))]:
            with self.subTest(code=code, position=position):
                details = {}
                self.assertEqual(n.atc_lookup(*position, details=details)[1], code)
                self.assertEqual(details.get('atcMHz'), frequency)

    def test_mid_altitude_is_regional_only(self):
        for lat,lon,center in [(25.7,-80.16,'ZMA'), (36.21,-86.52,'ZME'),
                               (61.17,-150.05,'ZAN'), (21.32,-157.74,'ZHN')]:
            self.assertEqual(n.atc_lookup(lat,lon,15000,None,None)[:2], ('regionalCenter', center))

    def test_follow_never_substitutes_a_nearer_or_stale_report(self):
        def select(*aircraft):
            return n.follow_match(feed(row(hex='bbb123'),*aircraft), HOME, NOW, 'abc123',
                                  20, {'N123AB'}, n.EMERGENCY_CODES, False, False)
        for missing in [row(seen_pos=21),row(alt_baro='ground'),row(hex='eeeeee')]:
            self.assertIsNone(select(missing))
        distant = select(row(lat=25.70,lon=-80.16,alt_baro=4000,track=310,baro_rate=-700,squawk='7700'))
        self.assertEqual(distant['atcMHz'], '120.500')
        self.assertFalse(distant['watched'] or distant['emergencySquawk'])
        self.assertEqual(select(row())['hex'], 'abc123')

    def test_invalid_follow_rejected_before_request(self):
        with self.assertRaises(ValueError):
            n.worker(None, follow_hex='abc123/xyz')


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
        with self.assertRaises(n.ClockSkewError):n.nearest(data,HOME,NOW)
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
            ('nashvilleFinal', row(lat=36.22, lon=-86.64, alt_baro=2550, track=198, baro_rate=-750)),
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

    def test_nashville_final_and_handoff_require_a_plausible_descent(self):
        for track, rate, altitude in [(198, 700, 2550), (235, -750, 2550), (198, -750, 7500)]:
            hint, _, _ = n.atc_lookup(36.22, -86.64, altitude, track, rate)
            self.assertNotEqual(hint, "nashvilleFinal")
        for track, rate, altitude, expected in [(245, -700, 5000, True),
                                                 (65, 700, 5000, False),
                                                 (245, -700, 8000, False)]:
            aircraft = row(lon=-86.50, track=track, baro_rate=rate, alt_baro=altitude)
            selected, _ = n.nearest(feed(aircraft), HOME, NOW, 40)
            self.assertEqual(selected["atcHint"], "approachEast")
            self.assertEqual(selected["descendingToFinal"], expected)

    def test_memphis_hint_is_limited_to_conservative_local_high_airspace(self):
        self.assertEqual(n.atc_lookup(36.21, -86.52, 33000, None, None)[0], 'memphisSmyrna')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 38000, None, None)[0], 'memphisClarksville')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 35000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(36.38, -86.90, 33000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(37.0, -86.52, 33000, None, None)[0], 'memphis')
        self.assertEqual(n.atc_lookup(36.21, -86.52, 19000, None, None)[:2], ('regionalCenter', 'ZME'))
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
            self.assertEqual(arguments[arguments.index('--max-time') + 1], '20')
            self.assertEqual(run.call_args.kwargs['supervisor_timeout'], 22)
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
        diagnostics = {}
        received = n.read_curl(command, diagnostics=diagnostics)
        self.assertIsInstance(received, bytes)
        self.assertEqual(received, response)
        self.assertEqual(diagnostics, {"curlExit": 0})

    def test_429_preserves_retry_after(self):
        response=b'HTTP/2 429\r\nretry-after: 120\r\n\r\n{}'
        with patch.object(n,'read_curl',return_value=response):
            with self.assertRaises(n.FeedError) as context:n.fetch(HOME)
            self.assertEqual(context.exception.code,429);self.assertEqual(context.exception.retry_after,120)

class FeedDiagnosticsTests(unittest.TestCase):
    def test_curl_timeout_records_completed_connection_and_pending_first_byte(self):
        received = threading.Event()
        release = threading.Event()

        class Stall(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                received.set()
                release.wait(3)

        with socketserver.TCPServer(("127.0.0.1", 0), Stall) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            server.timeout = 3
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/private-test-sentinel"
                with patch.dict(os.environ, {"no_proxy": "127.0.0.1"}), self.assertRaises(n.FeedError) as failure:
                    n.fetch_url(url, None, timeout=0.5)
                self.assertTrue(received.is_set())
                error = failure.exception
                self.assertEqual(error.code, 0)
                self.assertEqual(error.diagnostics["curlExit"], 28)
                self.assertGreater(error.diagnostics["readyMs"], 0)
                self.assertEqual(error.diagnostics["firstByteMs"], 0)
            finally:
                release.set()
                thread.join(timeout=4)

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            n.log_feed_failure(directory, "nearby", error)
            path = directory / "feed-diagnostics.json"
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            record, = n.read_local(path)
            self.assertEqual(record["phase"], "first_byte")
            self.assertNotIn("private-test-sentinel", path.read_text())

    def test_delayed_responses_complete_and_are_logged(self):
        for scope, delay, timeout in (("nearby", 15.25, n.NEARBY_REQUEST_TIMEOUT),
                                      ("watchlist", 2.25, n.WATCHLIST_REQUEST_TIMEOUT)):
            with self.subTest(scope=scope):
                self.assert_slow_response_logged(scope, delay, timeout)

    def assert_slow_response_logged(self, scope, delay, timeout):
        class SlowResponse(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                time.sleep(delay)
                self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")

        with socketserver.TCPServer(("127.0.0.1", 0), SlowResponse) as server:
            server.timeout = 3
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            try:
                metrics = {}
                url = f"http://127.0.0.1:{server.server_address[1]}/"
                with patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
                    self.assertEqual(n.fetch_url(url, None, timeout, diagnostics=metrics), {})
            finally:
                thread.join(timeout=4)

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            n.log_slow_feed_success(directory, scope, metrics)
            n.log_slow_feed_success(directory, scope, {"totalMs": n.SLOW_REQUEST_MS[scope]})
            record, = n.read_local(directory / "feed-diagnostics.json")
            self.assertEqual(record["scope"], scope)
            self.assertEqual(record["outcome"], "slow_success")
            self.assertGreater(record["firstByteMs"], n.SLOW_REQUEST_MS[scope])

    def test_recovery_curl_phase_uses_exit_code_before_timings(self):
        with tempfile.TemporaryDirectory() as directory:
            for code, expected in [(6,'dns'), (7,'tcp'), (35,'tls'), (60,'tls'), (28,'tcp')]:
                error = n.FeedError(0)
                error.diagnostics = dict(curlExit=code, dnsMs=1, tcpMs=0, tlsMs=0,
                                         readyMs=0, firstByteMs=5000)
                n.log_feed_failure(Path(directory), 'nearby', error)
                log = n.read_local(Path(directory)/'feed-diagnostics.json')
                self.assertEqual(log[-1]['phase'], expected)
                self.assertEqual(log[-1]['curlExit'], code)

    def test_diagnostics_keep_only_recent_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            for status in range(500, 500 + n.MAX_FEED_DIAGNOSTICS + 2):
                n.log_feed_failure(directory, "watchlist", n.FeedError(status))
            records = n.read_local(directory / "feed-diagnostics.json", max_bytes=32768)
            self.assertEqual(len(records), n.MAX_FEED_DIAGNOSTICS)
            self.assertEqual(records[0]["feedCode"], 502)
            self.assertEqual(records[-1]["phase"], "http_response")


class FeedRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.now = NOW
        n.control(self.directory, dict(action="home", **HOME))

    def test_recovery_real_worker_streams_while_watchlist_waits(self):
        # Exercise the actual line protocol and child supervisor with a local
        # stand-in for curl. Only release the second response after reading the first.
        curl = self.directory/'curl'
        curl.write_text(f"#!{sys.executable}\n" + r"""
import json,sys,time
from pathlib import Path
request=sys.stdin.read()
watch='/registration/' in request
if watch:
    ready=Path(__file__).with_name('ready')
    ready.touch()
    for _ in range(200):
        if ready.with_name('release').exists():
            break
        time.sleep(.02)
    else:
        sys.exit(28)
row=dict(hex='aaaaaa' if watch else 'bbbbbb', r='N123AB' if watch else 'N999ZZ',
         lat=36.21,lon=-86.52,alt_baro=4200,seen_pos=0)
print('HTTP/2 200\r\n\r\n'+json.dumps({'now':time.time()*1000,'ac':[row]}))
""")
        curl.chmod(0o700)
        args = [sys.executable,'-B',str(ROOT/'nearest.py'),'worker','--state-dir',
                str(self.directory),'--watch-stdin','--watch-any-range']
        with subprocess.Popen(args, env=dict(os.environ, PATH=str(self.directory)),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
            try:
                worker.stdin.write(b'N123AB\n')
                worker.stdin.close()
                for _ in range(250):
                    if (self.directory/'ready').exists():
                        break
                    time.sleep(.02)
                self.assertTrue((self.directory/'ready').exists())
                self.assertTrue(select.select([worker.stdout],[],[],1)[0])
                first = json.loads(worker.stdout.readline())
                self.assertTrue(first['partial'])
                self.assertEqual(first['nearest']['hex'],'bbbbbb')
                (self.directory/'release').touch()
                self.assertTrue(select.select([worker.stdout],[],[],3)[0])
                final = json.loads(worker.stdout.readline())
                self.assertNotIn('partial',final)
                self.assertEqual(final['nearest']['hex'],'aaaaaa')
            finally:
                worker.terminate()
                worker.wait(timeout=4)

    def test_recovery_does_not_offer_retry_for_provider_block(self):
        self.run_worker([n.FeedError(403)],1)
        self.assertNotIn('retryAt', self.snapshots[0])

    def test_recovery_invalid_state_repaired_on_resume(self):
        path = self.directory/'circuit.json'
        n.write_local(path,dict(nextAllowedAt=None, blocked=True, failures='bad', httpStatus=429))
        n.control(self.directory,dict(action='resume'))
        self.assertNotIn('nextAllowedAt', n.read_local(path))
        self.assertEqual(self.run_worker([None],1)[1],['empty'])

    def test_recovery_publishes_before_dependent_lookups_finish(self):
        seen = []
        def slow_fetch(url, *args, **kwargs):
            seen.append(self.progress[-1]['nearest']['hex'] if self.progress else None)
            self.now += 2
            if '/registration/' in url:
                return dict(now=self.now*1000, ac=[row(hex='eeeeee', r='N456ZZ',lat=35)])
            return dict(now=self.now*1000, ac=[row(hex='aaaaaa',squawk='7700')])
        self.run_worker([feed(row())],1,wide_fetch=slow_fetch,watch_tails={'N456ZZ'},
                        watch_any=True,squawk_any=True,squawk_codes=('7700',))
        self.assertEqual(seen, ['abc123','eeeeee'])
        self.assertEqual(self.progress[0]['generatedAt'],NOW)
        self.assertEqual(self.snapshots[0]['nearest']['emergencySquawk'],'7700')

    def test_recovery_rejects_bad_saved_values_but_preserves_rate_limit(self):
        path = self.directory/'circuit.json'
        for bad in [None, 'bad', False, [], {}, -5, 10**400, 10**15]:
            n.write_local(path,dict(nextAllowedAt=bad,failures='3',blocked='false',nearbyRetryAt=bad))
            start = self.now
            requests, reports = self.run_worker([None],1)
            self.assertEqual(reports,['empty'])
            self.assertEqual(requests,[start])
        path.write_text('{"nextAllowedAt":NaN,"failures":Infinity}')
        self.assertEqual(self.run_worker([None],1)[1], ['empty'])
        n.write_local(path, dict(httpStatus=429,nextAllowedAt=self.now+61,failures=[]))
        self.run_worker([],1)
        self.assertEqual(self.snapshots[0]['retryAt'],self.snapshots[0]['generatedAt']+61)
        self.assertEqual(self.snapshots[0]['state'],'rateLimited')

    def test_recovery_countdown_survives_resume_and_expires(self):
        self.run_worker([n.FeedError(503,120)],1)
        self.assertEqual(self.snapshots[0]['retryAt'],NOW+120)
        self.now += 35
        with patch.object(n.time, 'time', return_value=self.now):
            n.control(self.directory, {'action':'resume'})
        calls, statuses = self.run_worker([None],2)
        self.assertEqual(statuses,['loading','empty'])
        self.assertEqual(calls,[NOW+120])
        self.assertEqual(self.snapshots[0]['retryAt'],NOW+120)
        self.assertNotIn('retryAt',self.snapshots[-1])

    def test_recovery_secondary_retry_has_scope_and_expiry(self):
        self.run_worker([feed(row())],1,follow_hex='bbbbbb',wide_fetch=n.FeedError(0))
        report = self.snapshots[0]
        self.assertEqual(report['retryScope'],'follow')
        self.assertEqual(report['retryAt'],report['generatedAt']+30)
        self.assertEqual(report['nearest']['hex'],'abc123')
        self.assertTrue(report['followUnavailable'])

    def test_recovery_does_not_publish_after_pause(self):
        def watch(*args, **kwargs):
            n.control(self.directory, {'action':'pause'})
            return dict(now=self.now*1000, ac=[row()])
        self.run_worker([None],1,watch_tails={'N123AB'},watch_any=True,
                        squawk_any=True,wide_fetch=watch)
        self.assertEqual(self.progress,[])
        self.assertEqual(self.snapshots[0]['state'],'paused')
        self.assertNotIn('retryAt', self.snapshots[0])

    def test_merge_follow_recovers_before_longer_nearby_retry(self):
        calls = []
        def lookup(*args, **kwargs):
            calls.append(self.now)
            if len(calls) == 1:
                raise n.FeedError(429, 30)
            return dict(now=self.now*1000, ac=[row(lat=25.7)])
        self.run_worker([n.FeedError(503, 120)], 2, wide_fetch=lookup, follow_hex='abc123')
        self.assertGreaterEqual(calls[1]-calls[0], 30)
        self.assertEqual(self.snapshots[0]['state'], 'rateLimited')
        self.assertEqual(self.snapshots[1]['state'], 'empty')
        self.assertEqual(self.snapshots[1]['followed']['hex'], 'abc123')

    def test_merge_ignores_unrelated_rows_and_preserves_missing_fields(self):
        def lookup(url, *args, **kwargs):
            if url.endswith('/7700'):
                return dict(now=self.now*1000, ac=[])
            return dict(now=self.now*1000, ac=[row(hex='ff0011', r='N404', squawk='7700', lat=36.2),
                                                row(r='', squawk='7600', alt_baro=6100)])
        self.run_worker([feed(row())], 1, wide_fetch=lookup, squawk_codes=('7600','7700'),
                        squawk_any=True, watch_tails={'N123AB'}, follow_hex='abc123')
        selected = self.snapshots[0]['followed']
        self.assertEqual(self.snapshots[0]['nearest']['hex'], 'abc123')
        self.assertEqual(selected['tail'], 'N123AB')
        self.assertTrue(selected['watched'])
        self.assertEqual(selected['emergencySquawk'], '7600')
        self.assertTrue(selected['fr24Url'].endswith('/n123ab'))
        self.assertFalse(any(k.startswith('_') for k in selected))

    def test_merge_alert_update_can_have_older_position(self):
        def lookup(*args, **kwargs):
            return dict(now=self.now*1000, ac=[row(seen_pos=6, squawk='7700', alt_baro=9000)])
        self.run_worker([feed(row(squawk='1200', seen_pos=0))], 1, wide_fetch=lookup,
                        squawk_any=True, squawk_codes=('7700',), follow_hex='abc123')
        target = self.snapshots[0]['followed']
        self.assertEqual(target['altitudeFt'], 5000)
        self.assertEqual(target['emergencySquawk'], '7700')

    def test_merge_new_explicit_code_clears_alert(self):
        self.run_worker([feed(row(squawk='7700'))], 1, watch_tails={'N123AB'}, watch_any=True,
                        wide_fetch=lambda *a, **kw: dict(now=self.now*1000, ac=[row(squawk='1200')]))
        self.assertFalse(self.snapshots[0]['nearest']['emergencySquawk'])

    def test_merge_nearby_rate_limit_prevents_other_requests(self):
        self.run_worker([n.FeedError(429,120)], 1, follow_hex='abc123', squawk_any=True)
        self.assertEqual(self.snapshots[0]['state'], 'rateLimited')

    def test_merge_broken_squawk_lookup_does_not_block_other_codes(self):
        calls = []
        def lookup(url,*args,**kwargs):
            code = url.split('/')[-1]
            calls.append(code)
            if code == '7500':
                raise n.FeedError(503)
            return dict(now=self.now*1000, ac=[row(squawk=code)] if code=='7700' else [])
        self.run_worker([None,None], 2, wide_fetch=lookup, squawk_any=True)
        self.assertEqual(calls, ['7500','7600','7700','7600','7700'])
        self.assertTrue(all(r['nearest']['emergencySquawk']=='7700' for r in self.snapshots))

    def test_merge_alerts_across_sources_and_follow(self):
        def lookup(url, *args, **kwargs):
            rows = [row(squawk='7700', alt_baro=7200)] if url.endswith('/7700') else []
            return dict(now=self.now*1000, ac=rows)
        self.run_worker([feed(row())], 1, wide_fetch=lookup, follow_hex='abc123',
                        watch_tails={'N123AB'}, squawk_any=True)
        report = self.snapshots[0]
        self.assertEqual(report['nearest'], report['followed'])
        self.assertEqual(report['followed']['emergencySquawk'], '7700')
        self.assertTrue(report['nearest']['watched'])
        self.assertEqual(report['nearest']['altitudeFt'], 7200)

    def test_merge_registration_alone_can_report_any_range_emergency(self):
        def lookup(url, *args, **kwargs):
            rows = [row(lat=25.7, squawk='7700')] if '/registration/' in url else []
            return dict(now=self.now*1000, ac=rows)
        self.run_worker([None], 1, wide_fetch=lookup, watch_tails={'N123AB'},
                        watch_any=True, squawk_any=True)
        item = self.snapshots[0]['nearest']
        self.assertEqual(item['emergencySquawk'], '7700')
        self.assertTrue(item['watched'])

    def test_merge_keeps_ranges_independent(self):
        self.run_worker([None], 1, wide_fetch=lambda *a, **kw: feed(row(lat=25.7, squawk='7700')),
                        watch_tails={'N123AB'}, watch_any=True)
        self.assertEqual(self.snapshots[0]['nearest']['emergencySquawk'], '')

    def test_merge_uses_fresh_watch_position_after_nearby_expires(self):
        self.run_worker([feed(row(seen_pos=19))], 1, follow_hex='abc123',
                        watch_tails={'N123AB'}, watch_any=True,
                        wide_fetch=lambda *a, **kw: feed(row(seen_pos=0, alt_baro=6500)))
        report = self.snapshots[0]
        self.assertEqual(report['followed'], report['nearest'])
        self.assertEqual(report['followed']['altitudeFt'], 6500)

    def test_merge_selects_fresh_runner_up_after_emergency_expires(self):
        self.run_worker([feed(row(squawk='7700', seen_pos=19), row(hex='cccccc'))],
                        1, wide_fetch=lambda *a, **kw: feed(),
                        watch_tails={'N0TEST'}, watch_any=True)
        self.assertEqual(self.snapshots[0]['nearest']['hex'], 'cccccc')

    def test_merge_preserves_emergency_during_secondary_rate_limit(self):
        self.run_worker([feed(row(squawk='7700'))], 1, wide_fetch=n.FeedError(429, 120),
                        watch_tails={'N0TEST'}, watch_any=True)
        report = self.snapshots[0]
        self.assertEqual(report['state'], 'rateLimited')
        self.assertEqual(report['contacts'][0][3], '7700')
        self.assertEqual(report['nearest']['emergencySquawk'], '7700')

    def test_merge_watch_failure_does_not_suppress_follow_or_squawks(self):
        calls = []
        def lookup(url, *args, **kwargs):
            calls.append(url.split('/')[-2])
            if '/registration/' in url:
                raise n.FeedError(400)
            item = row(hex='cccccc', squawk='7700') if '/sqk/' in url else row(lat=25.7)
            return dict(now=self.now*1000, ac=[item])
        self.run_worker([None, None], 2, wide_fetch=lookup, watch_tails={'N0TEST'},
                        watch_any=True, follow_hex='abc123', squawk_any=True, squawk_codes=('7700',))
        self.assertEqual(calls, ['registration','sqk','hex','sqk','hex'])
        for report in self.snapshots:
            self.assertEqual(report['followed']['hex'], 'abc123')
            self.assertEqual(report['nearest']['emergencySquawk'], '7700')
            self.assertTrue(report['wideAlertUnavailable'])

    def test_merge_nearby_outage_retries_follow_independently(self):
        self.run_worker([n.FeedError(503), None], 3, follow_hex='abc123',
                        wide_fetch=lambda *a, **kw: dict(now=self.now*1000, ac=[row(lat=25.7)]))
        self.assertTrue(all(r.get('followed') for r in self.snapshots))
        self.assertEqual([r['nearbyUnavailable'] for r in self.snapshots], [True, True, False])

    def test_follow_reuses_nearby_then_reacquires_by_address(self):
        calls = []
        def lookup(url, *args, **kwargs):
            calls.append(url)
            return dict(now=self.now * 1000, ac=[] if len(calls)==1 else [row(lat=25.70,lon=-80.16)])
        self.run_worker([feed(row(),row(hex='bbbbbb',squawk='7700')),None,None],
                        3,wide_fetch=lookup,follow_hex='abc123')
        self.assertEqual(calls, [n.API_BASE+'/v2/hex/abc123']*2)
        first,lost,found = self.snapshots
        self.assertEqual([r['flightState'] for r in self.snapshots], ['airborne','searching','reacquired'])
        self.assertEqual(lost['lastContactAt'], first['followed']['positionTime'])
        self.assertEqual(first['nearest']['hex'], 'bbbbbb')
        self.assertEqual(first['followed']['hex'], 'abc123')
        self.assertIsNone(lost['followed'])
        self.assertIsNone(found['nearest'])
        self.assertEqual(found['followed']['hex'], 'abc123')

    def test_landing_ends_direct_requests_and_keeps_normal_search(self):
        calls = []
        def lookup(url, *args, **kwargs):
            calls.append(url)
            return dict(now=self.now*1000, ac=[row(alt_baro='ground', lat=25.7)])
        self.run_worker([feed(row()), None, None, None,
                         dict(now=(NOW+40)*1000, ac=[row(hex='bbbbbb')])],
                        5, wide_fetch=lookup, follow_hex='abc123')
        self.assertEqual(len(calls), 3)
        self.assertEqual([r.get('flightState') for r in self.snapshots],
                         ['airborne','possibleLanding','possibleLanding','landed',None])
        self.assertEqual(self.snapshots[-1]['nearest']['hex'], 'bbbbbb')
        self.assertNotIn('abc123', (self.directory/'circuit.json').read_text())

    def test_pause_before_follow_lookup(self):
        def pause(seconds):
            if seconds == 1.05:
                n.control(self.directory, {"action":"pause"})
        _, states = self.run_worker([None],1,on_sleep=pause,follow_hex='abc123')
        self.assertEqual(states, ['paused'])

    def test_follow_timeout_does_not_block_watchlist(self):
        def lookup(url, *args, **kwargs):
            if '/hex/' in url:
                raise n.FeedError(0)
            return dict(now=self.now*1000, ac=[row(hex='cccccc',lat=25.7)])
        self.run_worker([None,None],2,wide_fetch=lookup,follow_hex='abc123',
                        watch_tails={'N123AB'},watch_any=True)
        for snapshot in self.snapshots:
            self.assertFalse(snapshot['wideAlertUnavailable'])
            self.assertEqual(snapshot['nearest']['hex'],'cccccc')

    def test_follow_reuses_wide_watch_and_honours_rate_limit(self):
        def lookup(url, *args, **kwargs):
            self.assertIn('/registration/',url)
            return dict(now=self.now * 1000, ac=[row(lat=25.70,lon=-80.16)])
        self.run_worker([None],1,wide_fetch=lookup,follow_hex='abc123',
                        watch_tails={'N123AB'},watch_any=True)
        self.assertEqual(self.snapshots[0]['followed']['hex'],'abc123')
        self.now += 15
        _, states = self.run_worker([None],1,wide_fetch=n.FeedError(429, 60),follow_hex='abc123')
        self.assertEqual(states,['rateLimited'])

    def run_worker(self, responses, report_count, *, wide_fetch=None, on_sleep=None, **worker_options):
        self.snapshots = []
        self.progress = []
        requests = []
        reports = []
        responses = iter(responses)

        def fetch(*_args, **_kwargs):
            requests.append(self.now)
            result = next(responses)
            if isinstance(result, Exception):
                raise result
            return {"now": self.now * 1000, "ac": []} if result is None else result

        def emit(data):
            if data.get('partial'):
                self.progress.append(data)
                return
            self.snapshots.append(data)
            reports.append(data["state"])
            if len(reports) == report_count:
                n.stopping = True

        def sleep(seconds):
            self.now += seconds
            if on_sleep:
                on_sleep(seconds)
            self.assertLess(self.now, NOW + 3000, "worker never reached the expected state")

        with (patch.object(n, "fetch", side_effect=fetch),
              patch.object(n, "fetch_url", side_effect=wide_fetch or AssertionError("unexpected Any-range lookup")),
              patch.object(n, "emit", side_effect=emit),
              patch.object(n, "stopping", False),
              patch.object(n.time, "sleep", side_effect=sleep),
              patch.object(n.time, "time", side_effect=lambda: self.now),
              patch.object(n.time, "monotonic", side_effect=lambda: self.now),
              patch.object(n.fcntl, "flock", wraps=n.fcntl.flock) as lock):
            try:
                self.assertEqual(n.worker(self.directory, **worker_options), 0)
            finally:
                if lock.called:
                    os.close(lock.call_args.args[0])
        return requests, reports

    def test_pause_during_request_spacing_prevents_watchlist_lookup(self):
        def pause_before_lookup(seconds):
            if seconds == 1.05:
                n.control(self.directory, {"action": "pause"})

        requests, reports = self.run_worker(
            [feed(row())], 1, on_sleep=pause_before_lookup,
            watch_tails=("N123AB",), watch_any=True, squawk_any=True,
        )
        self.assertEqual((requests, reports), ([NOW], ["paused"]))

    def test_pause_during_watchlist_prevents_subsequent_squawk_requests(self):
        calls = []

        def pause_during_lookup(url, *_args, **_kwargs):
            calls.append(url)
            n.control(self.directory, {"action": "pause"})
            return feed(row())

        _, reports = self.run_worker(
            [None], 1, wide_fetch=pause_during_lookup,
            watch_tails=("N123AB",), watch_any=True, squawk_any=True,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(reports, ["paused"])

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

    def test_clock_skew_has_a_distinct_status_and_recovers_automatically(self):
        old_feed = {"now": (NOW - 61) * 1000, "ac": []}
        requests, reports = self.run_worker([old_feed], 1)
        self.assertEqual((requests, reports), ([NOW], ["clockSkew"]))
        requests, reports = self.run_worker([None], 2)
        self.assertEqual((requests, reports), ([NOW + 20], ["clockSkew", "empty"]))
        self.assertNotIn("clockSkew", n.read_local(self.directory / "circuit.json"))

    def test_invalid_timestamp_still_reports_feed_unavailable(self):
        requests, reports = self.run_worker([{"now": NOW, "ac": []}], 1)
        self.assertEqual((requests, reports), ([NOW], ["offline"]))

    def test_watchlist_rate_limit_survives_restart_and_recovers(self):
        self.assert_any_range_rate_limit_recovers(watch_tails=("N123AB",), watch_any=True)

    def test_squawk_rate_limit_survives_restart_and_recovers(self):
        self.assert_any_range_rate_limit_recovers(squawk_codes=("7700",), squawk_any=True)

    def assert_any_range_rate_limit_recovers(self, **worker_options):
        wide_requests = []

        def wide_fetch(*_args, **_kwargs):
            wide_requests.append(self.now)
            if len(wide_requests) == 1:
                raise n.FeedError(429, 600)
            return {"now": self.now * 1000, "ac": []}

        requests, reports = self.run_worker([None], 1, wide_fetch=wide_fetch, **worker_options)
        self.assertEqual((requests, reports), ([NOW], ["rateLimited"]))
        circuit = n.read_local(self.directory / "circuit.json")
        cooldown_end = wide_requests[0] + 600
        self.assertEqual(self.snapshots[0]["retryAt"], cooldown_end)
        self.assertEqual(circuit["nextAllowedAt"], cooldown_end)
        self.assertEqual(circuit["httpStatus"], 429)
        self.assertEqual(circuit["failures"], 0)
        self.assertFalse(circuit["blocked"])

        requests, reports = self.run_worker([None], 2, wide_fetch=wide_fetch, **worker_options)
        self.assertEqual(reports, ["rateLimited", "empty"])
        self.assertEqual(len(requests), 1)
        self.assertGreaterEqual(requests[0], cooldown_end)
        self.assertLess(requests[0] - cooldown_end, 0.51)
        self.assertEqual(len(wide_requests), 2)
        self.assertGreater(wide_requests[1], requests[0])
        self.assertNotIn("httpStatus", n.read_local(self.directory / "circuit.json"))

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

    def test_resume_keeps_an_active_rate_limit_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            n.control(path, dict(action="home", **HOME))
            n.write_local(path / "circuit.json", {"httpStatus": 429, "nextAllowedAt": NOW + 600})
            with patch.object(n.time, "time", return_value=NOW):
                n.control(path, {"action": "pause"})
                n.control(path, {"action": "resume"})
            circuit = n.read_local(path / "circuit.json")
            self.assertEqual(circuit["httpStatus"], 429)
            self.assertEqual(circuit["nextAllowedAt"], NOW + 600)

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
