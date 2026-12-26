#!/usr/bin/env python3
"""Nearest airborne aircraft. Exact home coordinates and telemetry never enter logs."""
import argparse
from collections import deque, namedtuple
import ctypes
import datetime as dt
import email.utils
import fcntl
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

INTERVAL = 10
NEARBY_REQUEST_TIMEOUT = 20
WATCHLIST_REQUEST_TIMEOUT = 6
SQUAWK_REQUEST_TIMEOUT = 2
SLOW_REQUEST_MS = {'nearby': 8000, 'watchlist': 2000, 'follow': 2000, 'squawk': 1500}
FEED_BACKOFF_SECONDS = (20, 40, 80, 160, 320, 600)
MAX_AGE = 20
DEFAULT_RANGE_MILES = 70
MAX_RANGE_MILES = 100
MAX_BODY = 2_000_000
MAX_HEADERS = 65_536
MAX_LOCAL_STATE = 4096
MAX_WATCH_LIST = 511
MAX_FEED_DIAGNOSTICS = 48
MAX_CURL_TIMING_BYTES = 256
CURL_TIMINGS = (
    ('dnsMs', 'time_namelookup'), ('tcpMs', 'time_connect'),
    ('tlsMs', 'time_appconnect'), ('readyMs', 'time_pretransfer'),
    ('firstByteMs', 'time_starttransfer'), ('totalMs', 'time_total'),
)
CURL_TIMING_FORMAT = '%{stderr}NA-TIMING %{response_code} ' + ' '.join(
    '%{' + variable + '}' for _, variable in CURL_TIMINGS
) + '\n'
PR_SET_PDEATHSIG = 1
stopping = False
DEFAULT_STATE = Path(os.environ.get('XDG_STATE_HOME', str(Path.home()/'.local/state'))) / 'nearest-aircraft'
# Small factual code cross-reference, checked against IATA on 8 November 2026.
# Regional codeshares deliberately retain their broadcast callsigns.
AIRLINES = {'BAW':'BA','AAL':'AA','DAL':'DL','SWA':'WN','UAL':'UA','ASA':'AS','JBU':'B6',
            'FDX':'FX','UPS':'5X','FFT':'F9','SCX':'SY','VIR':'VS','HAL':'HA','GTI':'5Y',
            'PAC':'PO','NCR':'N8'}
REGIONAL = {'SKW','RPA','ENY','JIA','PDT','EDV','ASH','GJS'}

def number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False

def identifier(value, length=16):
    if not isinstance(value,str): return ''
    value=value.strip().upper()
    return value if len(value)<=length and re.fullmatch(r'[A-Z0-9][A-Z0-9-]*',value) else ''

def distance_bearing(lat, lon, target_lat, target_lon):
    p1,p2=map(math.radians,(lat,target_lat));dl=math.radians(target_lon-lon)
    h=math.sin((p2-p1)/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    metres=2*6371008.8*math.asin(math.sqrt(min(1,max(0,h))))
    bearing=(math.degrees(math.atan2(math.sin(dl)*math.cos(p2),math.cos(p1)*math.sin(p2)-math.sin(p1)*math.cos(p2)*math.cos(dl)))+360)%360
    directions=('N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW')
    return metres,bearing,directions[int((bearing+11.25)/22.5)%16]

# NWS Memphis CWSU sector outlines (turbulence high/ultra-high KML).
# VHF frequencies: FAA Southeast Chart Supplement effective 29 Oct 2026,
# Memphis Center Nashville RCAG, cross-checked against the SFDPS sector display.
MEMPHIS_SECTOR_62 = (
    (-85.58333, 36.90000),
    (-85.40000, 36.18333),
    (-85.32083, 35.82500),
    (-85.28333, 35.65000),
    (-86.00000, 35.51667),
    (-86.94194, 35.34389),
    (-87.00000, 35.33333),
    (-87.23278, 35.45528),
    (-87.50750, 35.81028),
    (-87.46833, 36.17917),
    (-87.51667, 36.25000),
    (-87.30000, 36.25000),
    (-87.00000, 36.36667),
    (-85.58333, 36.90000),
)
MEMPHIS_SECTOR_61 = (
    (-87.63333, 37.39167),
    (-87.39722, 37.27500),
    (-86.91667, 37.28889),
    (-86.48333, 37.30000),
    (-86.38806, 37.30000),
    (-86.15000, 37.30000),
    (-86.00000, 37.19444),
    (-85.96361, 37.16667),
    (-85.58333, 36.90000),
    (-85.40000, 36.18333),
    (-85.32083, 35.82500),
    (-85.28333, 35.65000),
    (-86.00000, 35.51667),
    (-86.94194, 35.34389),
    (-87.00000, 35.33333),
    (-87.23278, 35.45528),
    (-87.50750, 35.81028),
    (-87.46833, 36.17917),
    (-87.51667, 36.25000),
    (-88.03861, 37.00972),
    (-87.63333, 37.39167),
)


# FAA AIP KBNA AD 2.12, threshold latitude, longitude and true inbound course.
NASHVILLE_RUNWAYS = (
    (36.103331, -86.687961, 18), (36.124234, -86.679597, 198),  # 02C / 20C
    (36.117676, -86.686475, 18), (36.137842, -86.678565, 198),  # 02L / 20R
    (36.112713, -86.667643, 18), (36.133614, -86.659277, 198),  # 02R / 20L
    (36.141278, -86.695355, 133), (36.120496, -86.668178, 313),  # 13 / 31
)


def nashville_on_final(lat, lon, track, height):
    # Estimate only for a descent close to an extended runway centreline.
    for runway_lat, runway_lon, course in NASHVILLE_RUNWAYS:
        if track_difference(track, course) > 12:
            continue
        distance, inbound, _ = distance_bearing(lat, lon, runway_lat, runway_lon)
        miles = distance / 1852
        offset = track_difference(inbound, course)
        if (3 <= miles <= 10 and offset < 90
                and miles * math.sin(math.radians(offset)) <= 0.35
                and 180 * miles <= height <= 480 * miles):
            return True
    return False


ATLANTA_NORTH_FINAL = (
    (33.6495344, -84.4390256, 90),   # 08L threshold, true course
    (33.6495421, -84.4094539, 270),  # 26R threshold, true course
)


def inside_sector(lat, lon, outline, *, inset=True):
    lon += 360 * round((outline[0][0] - lon) / 360)
    # Estimate distance to the boundary locally and leave a 5 NM margin.
    longitude_scale = math.cos(math.radians(lat))
    latitude_margin = 0 if inset else 5 / 60
    longitude_margin = latitude_margin / max(longitude_scale, 0.01)
    if not (min(point[0] for point in outline) - longitude_margin < lon < max(point[0] for point in outline) + longitude_margin
            and min(point[1] for point in outline) - latitude_margin < lat < max(point[1] for point in outline) + latitude_margin):
        return False
    inside = False
    for (lon_a, lat_a), (lon_b, lat_b) in zip(outline, outline[1:]):
        if (lat_a > lat) != (lat_b > lat):
            crossing = lon_a + (lon_b - lon_a) * (lat - lat_a) / (lat_b - lat_a)
            if lon < crossing:
                inside = not inside
        x, y = (lon_a - lon) * longitude_scale, lat_a - lat
        dx, dy = (lon_b - lon_a) * longitude_scale, lat_b - lat_a
        length_squared = dx * dx + dy * dy
        along = max(0, min(1, -(x * dx + y * dy) / length_squared)) if length_squared else 0
        if math.hypot(x + along * dx, y + along * dy) <= 5 / 60:
            return not inset
    return inside


def track_difference(track, course):
    return abs((track - course + 180) % 360 - 180)


@lru_cache(maxsize=1)
def atc_data():
    data = read_local(Path(__file__).with_name('atc_us.json'), {}, max_bytes=2_000_000, allow_root=True)
    if isinstance(data, dict) and isinstance(data.get('airports'), list) and isinstance(data.get('airspace'), list):
        return data['airports'], data['airspace']
    return (), ()


@lru_cache(maxsize=1)
def radio_data():
    data = read_local(Path(__file__).with_name('radio_us.json'), {}, max_bytes=1_000_000, allow_root=True)
    return data if isinstance(data, dict) else {}


def terminal_frequency(hint, code, radial):
    role = {'airportApproach':'Approach', 'airportDeparture':'Departure',
            'airportTower':'Tower'}.get(hint)
    station = radio_data().get('stations', {}).get(code, {})
    if not role or not station:
        return ''
    magnetic = (radial - station['variation']) % 360
    matches = []
    for freq, sector, shared in station.get(role, []):
        arc = re.fullmatch(r'(\d{3})-(\d{3})(?: [NESWORTH/]+)?', sector)
        if arc:
            start, end = map(int, arc.groups())
            # Leave room for variation drift and handoffs near a boundary.
            if not 6 <= (magnetic - start) % 360 <= (end - start) % 360 - 6:
                continue
        elif sector in ('NORTH','EAST','SOUTH','WEST'):
            if track_difference(magnetic, ('NORTH','EAST','SOUTH','WEST').index(sector)*90) > 40:
                continue
        elif sector:
            # Runway, fix and procedure restrictions require extra evidence.
            return ''
        matches.append((shared, freq))
    dedicated = {f for shared, f in matches if not shared}
    choices = dedicated or {f for _, f in matches}
    return next(iter(choices)) if len(choices) == 1 else ''


def center_hint(lat, lon, baro):
    regions = atc_data()[1]
    if baro < 20000:
        regions = radio_data().get('lower', []) + [r for r in regions if r[0] in ('ZHN','TJZS')]
    for code, name, rings in regions:
        if not inside_sector(lat, lon, rings[0]) or any(inside_sector(lat, lon, hole, inset=False) for hole in rings[1:]):
            continue
        if baro < 20000:
            return 'regionalCenter', code, name
        if code == 'ZME':
            # Leave room around altitude transitions and sector edges.
            if 25000 <= baro <= 33500 and inside_sector(lat, lon, MEMPHIS_SECTOR_62):
                return 'memphisSmyrna', code, name
            if baro >= 36000 and inside_sector(lat, lon, MEMPHIS_SECTOR_61):
                return 'memphisClarksville', code, name
            return 'memphis', code, name
        return 'center', code, name
    return '', '', ''


def atlanta_terminal_hint(lat, lon, baro, track, vertical_rate, distance_nm):
    if vertical_rate < 0:
        for runway_lat, runway_lon, course in ATLANTA_NORTH_FINAL:
            distance, to_threshold, _ = distance_bearing(lat, lon, runway_lat, runway_lon)
            threshold_nm = distance / 1852
            offset = math.radians(track_difference(to_threshold, course))
            # Keep well inside the parallel runway spacing. Also require the
            # aircraft to be approaching the threshold along the runway axis.
            if (track_difference(track, course) <= 12 and offset < math.pi / 2
                    and threshold_nm * math.sin(offset) <= 0.10):
                if 0.6 <= threshold_nm <= 1.7 and 1100 <= baro <= 1750:
                    return 'atlantaTowerNorth'
                if 3.5 <= threshold_nm <= 10 and 1900 <= baro <= 4500:
                    return 'atlantaFinalNorth'
    if distance_nm <= 4 and 1050 <= baro <= 1800:
        return 'atlantaTower'
    if 5 <= distance_nm <= 24 and 2100 <= baro <= 9000:
        return 'atlantaApproach' if vertical_rate < 0 else 'atlantaDeparture'
    return 'atlanta'


def terminal_candidates(lat, lon, baro, track, vertical_rate):
    moving = (number(track) and 0 <= track < 360 and number(vertical_rate)
              and 300 <= abs(vertical_rate) <= 8000)
    for code, name, airport_lat, airport_lon, elevation, towered in atc_data()[0]:
        if abs(airport_lat - lat) > 0.51:
            continue
        height = baro - elevation if number(baro) else None
        if height is not None and not -200 <= height <= 10000:
            continue
        distance, radial, _ = distance_bearing(airport_lat, airport_lon, lat, lon)
        distance_nm = distance / 1852
        if distance_nm > (30 if towered else 3):
            continue
        _, inbound, _ = distance_bearing(lat, lon, airport_lat, airport_lon)
        angle = track_difference(track, inbound if vertical_rate < 0 else (inbound + 180) % 360) if moving else 55
        aligned = moving and angle <= 55
        if distance_nm > (15 if towered else 3) and not aligned:
            continue
        if not towered and height is not None and height > 3000:
            continue
        if height is None and distance_nm > 5:
            continue
        # Prefer a plausible flight path over an airport merely alongside it.
        score = distance_nm + (angle / 10 if moving else 0) + (0 if towered else 2)
        yield score, code, name, towered, height, distance_nm, radial, aligned


def atc_lookup(lat, lon, baro, track, vertical_rate, *, details=None):
    if number(baro) and 20000 <= baro <= 60000:
        return center_hint(lat, lon, baro)

    candidates = sorted(terminal_candidates(lat, lon, baro, track, vertical_rate))
    if not candidates:
        if number(baro) and 10000 <= baro < 20000:
            return center_hint(lat, lon, baro)
        return '', '', ''
    score, code, name, towered, height, distance_nm, radial, aligned = candidates[0]
    if len(candidates) > 1 and candidates[1][0] - score < 1:
        return '', '', ''

    hint = 'airport'
    if towered and aligned and height is not None:
        if distance_nm <= 4 and height <= 2000:
            hint = 'airportTower'
        elif 5 <= distance_nm and height <= 9000:
            hint = 'airportApproach' if vertical_rate < 0 else 'airportDeparture'

    if code == 'KATL':
        hint = atlanta_terminal_hint(lat, lon, baro, track, vertical_rate, distance_nm) if aligned and height is not None else 'atlanta'
    elif code == 'KBNA':
        hint = 'nashville'
        if aligned and height is not None:
            if distance_nm <= 4 and 750 <= baro <= 1500:
                hint = 'tower'
            elif vertical_rate < 0 and nashville_on_final(lat, lon, track, height):
                hint = 'nashvilleFinal'
            elif 5 <= distance_nm and 2000 <= baro <= 9000:
                # FAA KBNA ILS/LOC RWY 2L: margin around the printed sector split.
                if 38 <= radial <= 188:
                    hint = 'approachEast'
                elif radial >= 205 or radial <= 21:
                    hint = 'approachWest'
    if details is not None:
        frequency = terminal_frequency(hint, code, radial)
        if frequency:
            details['atcMHz'] = frequency
    return hint, code, name


def display_identity(row):
    tail=identifier(row.get('r'),24);callsign=identifier(row.get('flight'))
    flags=row.get('dbFlags');military=number(flags) and flags==int(flags) and int(flags)>=0 and bool(int(flags)&1)
    if military:
        return tail or callsign or row['hex'].upper(), 'tail' if tail else 'callsign' if callsign else 'hex', True, ''
    match=re.fullmatch(r'([A-Z]{3})([0-9]{1,4})',callsign)
    if match and match[1] in AIRLINES and int(match[2])>0:
        flight=AIRLINES[match[1]]+str(int(match[2]))
        return flight,'airline',False,flight
    if callsign[:3] in AIRLINES or callsign[:3] in REGIONAL:
        return callsign or tail or row['hex'].upper(),'callsign',False,''
    return tail or callsign or row['hex'].upper(),'tail' if tail else 'callsign' if callsign else 'hex',False,''

def links(tail,flight,hexcode):
    fr24=('https://www.flightradar24.com/data/aircraft/'+quote(tail.lower(),safe='-') if tail else
          'https://www.flightradar24.com/data/flights/'+flight.lower() if flight else 'https://www.flightradar24.com/')
    adsbx='https://globe.adsbexchange.com/'+('?icao='+hexcode if re.fullmatch(r'[0-9a-f]{6}',hexcode) else '')
    return fr24,adsbx

def valid_range(value):
    return number(value) and value == int(value) and 1 <= value <= MAX_RANGE_MILES

EMERGENCY_CODES = ('7500', '7600', '7700')
API_BASE = 'https://opendata.adsb.fi/api'


def alert_priority(candidate):
    tier = 0 if candidate['emergencySquawk'] else 1 if candidate['watched'] else 2
    return tier, candidate['distanceMi'], candidate['hex']


def wide_alert_queries(watch_tails, squawk_codes, watch_any, squawk_any):
    if watch_any and watch_tails:
        tails = ','.join(sorted(watch_tails))
        yield f'{API_BASE}/v2/registration/{tails}', watch_tails, ()
    if squawk_any:
        for code in EMERGENCY_CODES:
            if code in squawk_codes:
                yield f'{API_BASE}/v2/sqk/{code}', (), (code,)


class ClockSkewError(ValueError):
    """A valid feed timestamp falls outside the allowed local clock window."""


def collect_reports(data,home,now,range_miles=DEFAULT_RANGE_MILES,watch_tails=(),squawk_codes=EMERGENCY_CODES,*,alerts_only=False,only_hex=None,ground_reports=None,follow_address=None):
    if not valid_range(range_miles):raise ValueError("range")
    if not isinstance(data,dict) or not isinstance(data.get('ac'),list) or len(data['ac'])>5000:
        raise ValueError('schema')
    timestamp=data.get('now')
    if not number(timestamp) or not 1e12<timestamp<1e13: raise ValueError('clock')
    timestamp/=1000
    if now-timestamp>60 or timestamp-now>5:raise ClockSkewError('clock')
    candidates=[];counts={'received':len(data['ac']),'eligible':0,'groundRejected':0,'staleRejected':0,'invalidRejected':0}
    for row in data['ac']:
        if not isinstance(row,dict):counts['invalidRejected']+=1;continue
        code=row.get('hex','')
        if not isinstance(code,str) or not re.fullmatch(r'~?[0-9a-fA-F]{6}',code):
            counts['invalidRejected']+=1;continue
        if only_hex and code.lower() != only_hex:continue
        if row.get('category') in ('C1','C2','C3'):
            counts['groundRejected']+=1;continue
        lat,lon,age=row.get('lat'),row.get('lon'),row.get('seen_pos')
        if not all(number(v) for v in (lat,lon,age)) or abs(lat)>90 or abs(lon)>180 or age<0:
            counts['invalidRejected']+=1;continue
        position_time=timestamp-age
        if now-position_time>MAX_AGE or position_time-now>5:
            counts['staleRejected']+=1;continue
        baro,geom=row.get('alt_baro'),row.get('alt_geom')
        if baro == 'ground' or row.get('on_ground') is True or row.get('ground') is True:
            counts['groundRejected'] += 1
            if (ground_reports is not None and row.get('on_ground') is not False
                    and row.get('ground') is not False):
                tail = identifier(row.get('r'), 24)
                if code.lower() == follow_address or tail in watch_tails:
                    ground_reports.append((position_time, code.lower(), tail, lat, lon))
            continue
        altitude=baro if number(baro) and -2000<=baro<=65000 else None
        basis='barometric'
        if altitude is None and number(geom) and -2000<=geom<=100000:altitude=geom;basis='geometric'
        # Unknown air/ground state without a usable altitude is not evidence of flight.
        if altitude is None and row.get('on_ground') is not False:
            counts['invalidRejected']+=1;continue
        metres,bearing,direction=distance_bearing(home['latitude'],home['longitude'],lat,lon)
        if not alerts_only and not only_hex and code.lower() != follow_address and metres>range_miles*1609.344:continue
        counts['eligible']+=1
        display,kind,military,flight=display_identity(dict(row,hex=code.lower()))
        tail=identifier(row.get('r'),24);callsign=identifier(row.get('flight'))
        fr24,adsbx=links(tail,flight,code.lower())
        squawk=row.get('squawk')
        emergency = str(squawk) if type(squawk) in (str, int) and squawk in (
            '7500', '7600', '7700', 7500, 7600, 7700
        ) else ''
        if emergency not in squawk_codes:
            emergency = ''
        watched=bool(tail and tail in watch_tails)
        if alerts_only and not (watched or emergency):continue
        reported = type(squawk) in (str, int) and re.fullmatch(r'[0-7]{4}', str(squawk))
        candidates.append({'_observedAt':timestamp, '_reportedSquawk':bool(reported),'emergencySquawk':emergency,'watched':watched,'hex':code.lower(),'displayId':display,'idKind':kind,'tail':tail,'callsign':callsign,
            'military':military,'aircraftType':identifier(row.get('t'),12),'altitudeFt':altitude,'altitudeBasis':basis,
            'distanceMi':metres/1609.344,'bearingDeg':bearing,'direction':direction,'positionTime':position_time,
            'fr24Url':fr24,'adsbxUrl':adsbx, 'speedKt':bounded(row.get('gs'),0,1200),'headingDeg':bounded(row.get('true_heading'),0,360), '_radio':(lat,lon,baro,row.get('track'),row.get('baro_rate'))})
    return candidates, counts


# These special cases use the same estimates as the localised radio labels.
SPECIAL_MHZ = {'tower':'118.600', 'approachEast':'118.400', 'approachWest':'119.350',
               'nashvilleFinal':'124.750', 'memphisSmyrna':'118.875',
               'memphisClarksville':'124.125', 'atlantaTowerNorth':'119.100',
               'atlantaFinalNorth':'127.250'}
ARRIVALS = {'nashvilleFinal','tower','airportApproach','airportTower','atlantaApproach',
            'atlantaFinalNorth','atlantaTower','atlantaTowerNorth','approachEast','approachWest'}


def bounded(value, low, high):
    return value if number(value) and low <= value <= high else None


def motion(item, history):
    lat, lon, _, heading, rate = item['_radio']
    heading = bounded(heading, 0, 360)
    rate = bounded(rate, -10000, 10000)
    speed = item.get('speedKt')
    # Require a continuous short segment, with comparable altitude sources.
    points = []
    stamp = item['positionTime']
    for point in reversed(history):
        if point.time >= stamp:
            continue
        newer = points[-1].time if points else stamp
        if stamp - point.time > 50 or newer - point.time > 25:
            break
        points.append(point)
    stable = False
    if points and stamp - points[-1].time >= 10:
        prev = points[-1]
        elapsed = stamp - prev.time
        metres, bearing, _ = distance_bearing(prev.latitude, prev.longitude, lat, lon)
        derived = metres / elapsed * 3600 / 1852
        if 35 <= derived <= 800:
            if heading is None:
                heading = bearing
            if speed is None:
                speed = derived
            stable = (len(points) >= 2 and track_difference(heading, bearing) <= 15
                      and abs(derived - speed) < max(25, speed * .25)
                      and all(p.heading is None or track_difference(heading, p.heading) <= 20 for p in points))
        if stable:
            newer_lat, newer_lon = lat, lon
            for point in points:
                length, leg, _ = distance_bearing(point.latitude, point.longitude, newer_lat, newer_lon)
                if length < 40 or track_difference(leg, heading) > 25:
                    stable = False
                    break
                newer_lat, newer_lon = point.latitude, point.longitude
        if (prev.basis == item['altitudeBasis'] and prev.altitude is not None
                and item['altitudeFt'] is not None):
            trend = (item['altitudeFt'] - prev.altitude) * 60 / elapsed
            if abs(trend) <= 8000:
                if rate is None:
                    rate = trend
                elif abs(trend - rate) <= 600:
                    rate = .6 * rate + .4 * trend
                else:
                    stable = False
    return heading, rate, speed, stable


def projected_radio(lat, lon, altitude, heading, rate, speed, current):
    # Short straight-line projection. Require two consecutive matches beyond
    # a boundary. Never infer a frequency for a facility-only match.
    if None in (altitude, heading, rate, speed) or not 45 <= speed <= 700 or abs(rate) > 4000:
        return None
    previous = None
    for seconds in (30, 60, 90, 120, 150, 180):
        height = altitude + rate * seconds / 60
        if height < 100:
            break
        arc = speed * seconds * 1852 / 3600 / 6371008.8
        start, course = math.radians(lat), math.radians(heading)
        end = math.asin(max(-1, min(1, math.sin(start)*math.cos(arc) +
                                    math.cos(start)*math.sin(arc)*math.cos(course))))
        delta = math.atan2(math.sin(course)*math.sin(arc)*math.cos(start),
                           math.cos(arc)-math.sin(start)*math.sin(end))
        info = {}
        hint, code, _ = atc_lookup(math.degrees(end), (lon+math.degrees(delta)+180)%360-180,
                                   height, heading, rate, details=info)
        mhz = SPECIAL_MHZ.get(hint, info.get('atcMHz', ''))
        key = (hint, code, mhz)
        if (hint and hint not in ('airport','nashville','atlanta','regionalCenter')
                and key != current and (code != current[1] or mhz and mhz != current[2])
                and previous == key):
            return dict(hint=hint, code=code, mhz=mhz)
        previous = key
    return None


def landing_airport(lat, lon):
    choices = sorted((distance_bearing(lat, lon, a, b)[0], code)
                     for code, _, a, b, *_ in atc_data()[0] if abs(a-lat) <= .05)
    if choices and choices[0][0] <= 4000 and (len(choices) == 1 or choices[1][0] - choices[0][0] > 1000):
        return choices[0][1]
    return ''


def display_report(item, history=()):
    if not item:
        return None
    result = item.copy()
    result.pop('_reportedSquawk')
    result.pop('_observedAt')
    radio = result.pop('_radio')
    lat, lon, baro, _, _ = radio
    heading, rate, speed, stable = motion(item, history)
    baro = bounded(baro, -2000, 65000)
    result.update(trackDeg=heading, verticalFpm=rate, speedKt=speed)
    hint, code, name = atc_lookup(lat, lon, baro, heading, rate, details=result)
    result.update(atcHint=hint, atcCode=code, atcName=name)
    mhz = SPECIAL_MHZ.get(hint, result.get('atcMHz', ''))
    result['radioMHz'] = mhz
    result['confidence'] = 'moderate' if mhz and stable else 'limited'
    if stable and hint:
        result['nextRadio'] = projected_radio(lat, lon, baro, heading, rate, speed, (hint, code, mhz))
    result['phase'] = ('unknown' if rate is None else 'climb' if rate >= 300 else
                       'approach' if rate <= -300 and hint in ARRIVALS else
                       'descent' if rate <= -300 else
                       'cruise' if baro is not None and baro >= 18000 else 'level')
    if result['atcHint'] in ('approachEast', 'approachWest'):
        result['descendingToFinal'] = rate < 0 and baro <= 6000
    return result


def nearest(data,home,now,range_miles=DEFAULT_RANGE_MILES,watch_tails=(),squawk_codes=EMERGENCY_CODES,*,alerts_only=False,only_hex=None):
    rows, counts = collect_reports(data, home, now, range_miles, watch_tails, squawk_codes,
                                   alerts_only=alerts_only, only_hex=only_hex)
    reports = PollReports(home, range_miles, watch_tails, squawk_codes, alerts_only, alerts_only, only_hex)
    for item in rows:
        reports.by_hex.setdefault(item['hex'], []).append(item)
    winner, followed = reports.select(now)
    return (followed if only_hex else winner), counts

def private_directory(directory):
    directory=Path(directory)
    if directory.is_symlink():raise ValueError('unsafe_state')
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory.stat().st_uid!=os.getuid():raise ValueError('unsafe_state')
    directory.chmod(0o700)
    return directory

def read_local(path, default=None, *, max_bytes=MAX_LOCAL_STATE, allow_root=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or (info.st_uid != os.getuid() and not (allow_root and info.st_uid == 0)):
                return default
            if info.st_size > max_bytes:
                return default
            data = bytearray()
            while len(data) <= max_bytes:
                chunk = os.read(fd, min(65536, max_bytes + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
        finally:
            os.close(fd)
        if len(data) > max_bytes:
            return default
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return default

def write_local(path,data):
    if path.is_symlink():raise ValueError('unsafe_state')
    fd,temp=tempfile.mkstemp(prefix='.write-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),0o600);json.dump(data,f,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    except BaseException:
        # Preserve an interrupted temporary write for inspection; never remove user data.
        raise

def valid_home(config):
    return (isinstance(config,dict) and config.get('schema')==1 and
        number(config.get('latitude')) and number(config.get('longitude')) and
        abs(config['latitude'])<=90 and abs(config['longitude'])<=180 and isinstance(config.get('enabled'),bool))

RETRY_KEYS = ('nearbyRetryAt', 'watchlistRetryAt', 'followRetryAt',
              'squawk7500RetryAt', 'squawk7600RetryAt', 'squawk7700RetryAt')


def read_circuit(directory):
    """Recover each field independently so a bad counter cannot erase a provider hold."""
    saved = read_local(directory/'circuit.json', {})
    if not isinstance(saved, dict):
        return {}
    clean = {}
    for key in ('nextAllowedAt', *RETRY_KEYS):
        value = saved.get(key)
        # Reject negative, non-finite and out-of-calendar Unix timestamps.
        if number(value) and 0 <= value < 253402300800:
            clean[key] = value
    for key in ('failures', 'nearbyFailures'):
        count = saved.get(key)
        if type(count) is int and count >= 0:
            clean[key] = min(count, len(FEED_BACKOFF_SECONDS))
    for key in ('blocked', 'clockSkew'):
        if isinstance(saved.get(key), bool):
            clean[key] = saved[key]
    status = saved.get('httpStatus')
    if type(status) is int and -1 <= status <= 599:
        clean['httpStatus'] = status
    return clean


def control(directory,payload):
    if not isinstance(payload,dict):raise ValueError('invalid_input')
    directory=private_directory(directory);path=directory/'home.json'
    config=read_local(path,{})
    action=payload.get('action')
    if action=='home':
        config={'schema':1,'latitude':payload.get('latitude'),'longitude':payload.get('longitude'),'enabled':True,'revision':time.time_ns()}
        if not valid_home(config):raise ValueError('invalid_location')
    elif action in ('pause','resume') and valid_home(config):
        config=dict(config,enabled=action=='resume',revision=time.time_ns())
        if action=='resume':
            circuit = read_circuit(directory)
            circuit.update(blocked=False, failures=0)
            if circuit.get('httpStatus') != 429 or circuit.get('nextAllowedAt', 0) <= time.time():
                circuit.pop('httpStatus', None)
            circuit.pop('clockSkew', None)
            # Keep deadlines, including Retry-After on individual lookups.
            circuit.pop('nearbyFailures', None)
            write_local(directory/'circuit.json', circuit)
    else:raise ValueError('location_required')
    write_local(path,config)
    return {'ok':True}

def query_url(home,range_miles=DEFAULT_RANGE_MILES):
    if not valid_range(range_miles):raise ValueError("range")
    # Only a coarse grid centre goes to the provider; exact ranking happens locally.
    lat,lon=round(home['latitude'],1),round(home['longitude'],1)
    offset=distance_bearing(home['latitude'],home['longitude'],lat,lon)[0]/1852
    radius=math.ceil(range_miles*1609.344/1852+offset)+1
    return f'{API_BASE}/v3/lat/{lat:.1f}/lon/{lon:.1f}/dist/{radius}'

class FeedError(Exception):
    def __init__(self,code,retry_after=0):
        self.code=code
        self.retry_after=retry_after
        self.diagnostics = {}

def request_stop(_signal, _frame):
    global stopping
    stopping = True

def read_curl(command, shell_parent=None, request_config=None, *, diagnostics=None, supervisor_timeout=10):
    worker_pid = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)

    def arm_parent_death():
        # The worker is single-threaded. Arm this before exec and check for
        # a worker exit between fork and prctl.
        if libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
            os._exit(127)
        if os.getppid() != worker_pid:
            os._exit(127)

    deadline = time.monotonic() + supervisor_timeout
    timing = bytearray()
    if diagnostics is not None:
        command = [*command, '--write-out', CURL_TIMING_FORMAT]
    child = subprocess.Popen(
        command, stdin=subprocess.PIPE if request_config is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if diagnostics is not None else subprocess.DEVNULL, preexec_fn=arm_parent_death,
    )
    output = bytearray()
    body_start = None
    try:
        if request_config is not None:
            with child.stdin:
                child.stdin.write(request_config)
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            if child.stderr is not None:
                selector.register(child.stderr, selectors.EVENT_READ)
            while True:
                if stopping or (shell_parent is not None and os.getppid() != shell_parent):
                    raise SystemExit(0)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    if diagnostics is not None:
                        diagnostics['supervisorTimeout'] = True
                    raise FeedError(0)
                if not selector.get_map():
                    code = child.poll()
                    if code is not None:
                        if code:
                            raise FeedError(0)
                        return bytes(output)
                    time.sleep(min(remaining, 0.1))
                    continue
                for event, _ in selector.select(min(remaining, 0.1)):
                    stream = event.fileobj
                    if stream is child.stderr:
                        chunk = os.read(event.fd, 4096)
                        if chunk:
                            timing.extend(chunk[:MAX_CURL_TIMING_BYTES + 1 - len(timing)])
                        else:
                            selector.unregister(stream)
                        continue
                    limit = MAX_HEADERS + 4 if body_start is None else body_start + MAX_BODY
                    chunk = os.read(event.fd, min(8192, limit - len(output) + 1))
                    if not chunk:
                        selector.unregister(stream)
                        continue
                    output.extend(chunk)
                    if body_start is None:
                        separator = output.find(b'\r\n\r\n')
                        if separator >= 0:
                            if separator > MAX_HEADERS:
                                raise FeedError(-1)
                            body_start = separator + 4
                        elif len(output) >= MAX_HEADERS + 4:
                            raise FeedError(-1)
                    if body_start is not None and len(output) - body_start > MAX_BODY:
                        raise FeedError(-1)
    finally:
        exit_code = child.poll()
        child.stdout.close()
        if child.stderr is not None:
            child.stderr.close()
        if exit_code is None:
            child.kill()
            child.wait(timeout=1)
        if diagnostics is not None:
            if exit_code is not None:
                diagnostics['curlExit'] = exit_code
            # Only accept the exact numeric write-out line. Never keep stderr text.
            pattern = rb'NA-TIMING ([0-9]{3})' + rb' ([0-9]{1,3}\.[0-9]{6})' * len(CURL_TIMINGS) + rb'\n'
            match = re.fullmatch(pattern, timing)
            if match:
                diagnostics['httpStatus'] = int(match[1])
                for (key, _), raw in zip(CURL_TIMINGS, match.groups()[1:]):
                    seconds = float(raw)
                    diagnostics[key] = max(1, round(seconds * 1000)) if seconds else 0

def fetch(home,range_miles=DEFAULT_RANGE_MILES,shell_parent=None, *, diagnostics=None):
    return fetch_url(query_url(home,range_miles), shell_parent, diagnostics=diagnostics)


def fetch_url(url, shell_parent, timeout=NEARBY_REQUEST_TIMEOUT, *, diagnostics=None):
    command=['curl','-q','--silent','--include','--suppress-connect-headers','--max-time',str(timeout),
        '--connect-timeout','5','--max-filesize',str(MAX_BODY),'--max-redirs','0',
        '--user-agent','NearestAircraft/0.1 personal Omarchy bar widget',
        '--config','-']
    # Keep registrations out of process arguments, even for coverage-wide requests.
    request_config = f'url = "{url}"\n'.encode('ascii')
    if diagnostics is None:
        diagnostics = {}
    try:
        response = read_curl(command, shell_parent, request_config,
                             diagnostics=diagnostics, supervisor_timeout=timeout + 2)
        header,body=response.split(b'\r\n\r\n',1)
        if len(header)>MAX_HEADERS or len(body)>MAX_BODY:raise ValueError()
        status=int(header.splitlines()[0].split()[1])
        headers={line.split(b':',1)[0].lower():line.split(b':',1)[1].strip() for line in header.splitlines()[1:] if b':' in line}
        retry=0
        raw=headers.get(b'retry-after',b'').decode('ascii',errors='ignore')[:128]
        if raw.isdecimal():retry=float(raw)
        elif raw:
            try:retry=max(0,email.utils.parsedate_to_datetime(raw).timestamp()-time.time())
            except (ValueError,TypeError,OverflowError):pass
        if status!=200:raise FeedError(status,retry)
        return json.loads(body)
    except FeedError as error:
        error.diagnostics = diagnostics
        raise
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError, RecursionError) as error:
        failure = FeedError(0 if isinstance(error, (OSError, subprocess.TimeoutExpired)) else -1)
        failure.diagnostics = diagnostics
        raise failure from error

def state(code,configured=False,*,nearest=None,**extra):
    return dict(schema=1,state=code,configured=configured,nearest=nearest,generatedAt=time.time(),demo=False,**extra)

def feed_failure_state(circuit):
    if circuit.get('blocked'):
        return 'blocked'
    if circuit.get('httpStatus') == 429:
        return 'rateLimited'
    if circuit.get('clockSkew'):
        return 'clockSkew'
    return 'offline'

def record_feed_failure(circuit, error, now):
    status = error.code if isinstance(error, FeedError) else -1
    retry_after = error.retry_after if isinstance(error, FeedError) else 0
    previous = circuit.get('failures')
    failures = min(len(FEED_BACKOFF_SECONDS), previous + 1) if type(previous) is int and previous > 0 else 1
    delay = max(retry_after, FEED_BACKOFF_SECONDS[failures - 1])
    circuit.update(failures=failures, httpStatus=status,
                   blocked=400 <= status < 500 and status not in (408, 429),
                   nextAllowedAt=max(circuit['nextAllowedAt'], now + delay))
    if isinstance(error, ClockSkewError):
        circuit['clockSkew'] = True
    else:
        circuit.pop('clockSkew', None)

CURL_FAILURE_PHASES = {
    5: 'proxy_dns', 6: 'dns', 7: 'tcp', 35: 'tls', 51: 'tls', 58: 'tls',
    60: 'tls', 77: 'tls', 83: 'tls', 90: 'tls', 91: 'tls',
    52: 'first_byte', 55: 'request_setup', 18: 'response_body', 63: 'response_size',
}


def log_feed_failure(directory, scope, error):
    code = error.code if isinstance(error, FeedError) else -1
    metrics = error.diagnostics if isinstance(error, FeedError) else {}
    phase = 'unknown'
    if code > 0:
        phase = 'http_response'
    elif isinstance(error, ClockSkewError):
        phase = 'clock_skew'
    elif code < 0:
        phase = 'invalid_response'
    elif metrics.get('curlExit') in CURL_FAILURE_PHASES:
        phase = CURL_FAILURE_PHASES[metrics['curlExit']]
    elif 'dnsMs' in metrics:
        # A first-byte timestamp alone can be spurious on connection failure.
        # Pretransfer also completes on HTTP, where there is no TLS timing.
        if metrics.get('readyMs'):
            phase = 'response_body' if metrics.get('firstByteMs') else 'first_byte'
        elif metrics.get('tlsMs'):
            phase = 'request_setup'
        elif metrics.get('tcpMs'):
            phase = 'tls'
        elif metrics.get('dnsMs'):
            phase = 'tcp'
        else:
            phase = 'dns'
    append_feed_diagnostic(directory, scope, outcome='failure', feedCode=code, phase=phase, **metrics)

def log_slow_feed_success(directory, scope, metrics):
    if scope in SLOW_REQUEST_MS and metrics.get('totalMs', 0) > SLOW_REQUEST_MS[scope]:
        append_feed_diagnostic(directory, scope, outcome='slow_success', **metrics)

def append_feed_diagnostic(directory, scope, **details):
    record = dict(at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), scope=scope, **details)
    path = directory / 'feed-diagnostics.json'
    previous = read_local(path, [], max_bytes=32768)
    if not isinstance(previous, list):
        previous = []
    try:
        write_local(path, [*previous[-(MAX_FEED_DIAGNOSTICS - 1):], record])
    except (OSError, ValueError):
        # Diagnostics are best-effort and must not interfere with feed recovery.
        pass

def emit(data):
    print(json.dumps(data,allow_nan=False,separators=(',',':')),flush=True)

def demo_snapshot(kind='airline', watch_tails=()):
    now=time.time();row={'hex':'abc123','lat':36.201,'lon':-86.51,'seen_pos':0,'r':'N123AB','t':'B738','flight':'BAW232','alt_baro':31000,'track':72,'gs':446,'baro_rate':0}
    if kind=='ga':row.update(flight='N123AB',t='C172',alt_baro=3200)
    if kind=='military':row.update(flight='RCH123',r='10-0215',t='C17',dbFlags=1,alt_baro=18000)
    result,_=nearest({'now':now*1000,'ac':[row]},{'latitude':36.2,'longitude':-86.52},now,watch_tails=watch_tails)
    return dict(state('ok',True),nearest=result,demo=True)

def poll_is_current(directory, home):
    return not stopping and read_local(directory / 'home.json') == home


def follow_match(data, home, now, follow_hex, range_miles, watch_tails, squawk_codes, watch_any, squawk_any):
    if not follow_hex:
        return None
    reports = PollReports(home, range_miles, watch_tails, squawk_codes, watch_any, squawk_any, follow_hex)
    reports.add(data, now, 'follow')
    return reports.select(now)[1]


FlightPoint = namedtuple('FlightPoint', 'time latitude longitude altitude basis heading vertical_rate')


class FlightTrack:
    """Private to one follow session. Only completed polls advance the track."""

    def __init__(self):
        self.history = deque(maxlen=30)
        self.last_contact = 0
        self.ground_since = 0
        self.ground_count = 0
        self.searching = False

    def prune(self, now):
        while self.history and now - self.history[0].time > 300:
            self.history.popleft()

    def observe(self, now, aircraft, ground):
        self.prune(now)
        if aircraft:
            stamp = aircraft['positionTime']
            if stamp > self.last_contact:
                lat, lon, _, heading, rate = aircraft['_radio']
                self.history.append(FlightPoint(stamp, lat, lon, aircraft['altitudeFt'],
                                                aircraft['altitudeBasis'],
                                                heading if number(heading) and 0 <= heading <= 360 else None,
                                                rate if number(rate) else None))
                self.last_contact = stamp
            recovered = self.searching or self.ground_count > 0
            self.searching = False
            self.ground_count = self.ground_since = 0
            return 'reacquired' if recovered else 'airborne'
        if ground:
            if ground > self.last_contact:
                if not self.ground_count or ground - self.last_contact > 35:
                    self.ground_since = ground
                    self.ground_count = 0
                self.last_contact = ground
                self.ground_count += 1
            if self.ground_count >= 3 and ground - self.ground_since >= 20:
                return 'landed'
            return 'possibleLanding'
        self.ground_count = self.ground_since = 0
        self.searching = True
        return 'searching'


class PollReports:
    """Combine only this poll's observations. Never persist aircraft or positions."""

    def __init__(self, home, radius, tails, codes, watch_any, squawk_any, address, track=None):
        self.home, self.radius = home, radius
        self.tails, self.codes = tails, codes
        self.watch_any, self.squawk_any = watch_any, squawk_any
        self.address = address
        self.track = track
        self.ground_reports = {}
        self.alerts = []
        self.selected = None
        self.by_hex = {}
        self.counts = {}

    def add(self, data, now, scope, tails=(), codes=()):
        # Validate each endpoint's identity before using the full alert settings.
        grounds = []
        rows, counts = collect_reports(data, self.home, now, self.radius, self.tails, self.codes,
                                      alerts_only=scope in ('watchlist', 'squawk'),
                                      only_hex=self.address if scope == 'follow' else None,
                                      follow_address=self.address,
                                      ground_reports=grounds if scope != 'squawk' else None)
        for stamp, code, tail, lat, lon in grounds:
            if tails and tail not in tails:
                continue
            if stamp > self.ground_reports.get(code, (0,))[0]:
                self.ground_reports[code] = (stamp, tail, lat, lon)
        if scope == 'nearby':
            self.counts = counts
        for item in rows:
            if tails and item['tail'] not in tails:
                continue
            if codes and item['emergencySquawk'] not in codes:
                continue
            self.by_hex.setdefault(item['hex'], []).append(item)

    def latest_ground(self, now):
        if not self.track:
            return 0
        stamp = self.ground_reports.get(self.address, (0,))[0]
        if -5 <= now - stamp <= MAX_AGE and (stamp > self.track.last_contact or
                (self.track.ground_count and stamp == self.track.last_contact)):
            return stamp
        return 0

    def fresh_rows(self, code, now):
        rows = [r for r in self.by_hex.get(code, ()) if -5 <= now - r['positionTime'] <= MAX_AGE]
        if code != self.address or not self.track:
            floor = self.ground_reports.get(code, (0,))[0]
            return [r for r in rows if r['positionTime'] >= floor] if floor else rows
        # Never rewind a flight or revive an old airborne fix during a coverage gap.
        floor = self.track.last_contact
        ground = self.latest_ground(now)
        return [r for r in rows if r['positionTime'] >= max(floor, ground)
                and (r['positionTime'] > floor or not (self.track.ground_count or self.track.searching))]

    def has_position(self, now):
        return bool(self.latest_ground(now) or self.fresh_rows(self.address, now))

    def select(self, now):
        best = followed = None
        self.alerts = []
        for code, (stamp, tail, lat, lon) in self.ground_reports.items():
            if tail in self.tails and -5 <= now-stamp <= MAX_AGE and (
                    self.watch_any or distance_bearing(self.home['latitude'], self.home['longitude'], lat, lon)[0] <= self.radius*1609.344):
                self.alerts.append([code, tail, 'ground', '', stamp])
        for code in self.by_hex:
            fresh = self.fresh_rows(code, now)
            if not fresh:
                continue
            # A missing squawk is not a cancellation. A newer explicit code is.
            # Position age can differ from the time the feed reported a code.
            item = max(fresh, key=lambda r: (r['positionTime'], r['_observedAt'])).copy()
            fresh.sort(key=lambda r: (r['_observedAt'], r['positionTime'], bool(r['emergencySquawk'])))
            item['emergencySquawk'] = next((r['emergencySquawk'] for r in reversed(fresh)
                                            if r['_reportedSquawk']), '')
            if not item['tail']:
                item['tail'] = next((r['tail'] for r in reversed(fresh) if r['tail']), '')
                if item['tail']:
                    item['fr24Url'] = links(item['tail'], '', code)[0]
            local = item['distanceMi'] <= self.radius
            item['watched'] = bool(item['tail'] in self.tails and (local or self.watch_any))
            if not local and not self.squawk_any:
                item['emergencySquawk'] = ''
            if item['watched'] or item['emergencySquawk']:
                self.alerts.append([code, item['tail'] if item['watched'] else '',
                                    'inside' if local else 'outside', item['emergencySquawk'], item['positionTime']])
            if code == self.address:
                followed = item
            if local or item['watched'] or item['emergencySquawk']:
                if best is None or alert_priority(item) < alert_priority(best):
                    best = item
        self.selected = followed
        history = self.track.history if self.track else ()
        winner = display_report(best, history if best is followed else ())
        return winner, (winner if best is followed else display_report(followed, history))


def scheduled_state(code, configured, circuit, **fields):
    result = state(code, configured, **fields)
    if code in ('offline', 'clockSkew', 'rateLimited', 'loading'):
        deadline = circuit.get('nextAllowedAt', 0)
        if deadline > time.time():
            result.update(retryAt=deadline, retryScope='feed')
    return result


def selection_report(reports, circuit, retries, *, partial=False):
    now = time.time()
    best, followed = reports.select(now)
    if circuit.get('httpStatus') == 429:
        # Keep a fresh emergency visible until its normal expiry.
        emergency = best if best and best['emergencySquawk'] else None
        return scheduled_state('rateLimited', True, circuit, httpStatus=429, nearest=emergency,
                               followed=emergency if best is followed else None,
                               contacts=[r for r in reports.alerts if r[3]][:64])
    nearby_down = 'nearby' in retries
    status = 'ok' if best else 'offline' if nearby_down and not followed else 'empty'
    result = state(status, True, nearest=best, counts=reports.counts,
                   wideAlertUnavailable='watchlist' in retries or 'squawk' in retries,
                   nearbyUnavailable=nearby_down)
    if reports.address:
        result.update(followed=followed, followUnavailable='follow' in retries and not followed)
    if not partial and reports.alerts:
        result['contacts'] = sorted(reports.alerts, key=lambda r: not r[3])[:64]
    if reports.track:
        ground = reports.latest_ground(now)
        if not partial:
            result['flightState'] = reports.track.observe(now, reports.selected, ground)
            if result['flightState'] == 'landed':
                _, _, lat, lon = reports.ground_reports[reports.address]
                result['airportNear'] = landing_airport(lat, lon)
        elif ground and not followed:
            result['flightState'] = 'possibleLanding'
        contact = max(reports.track.last_contact, ground)
        if contact:
            result['lastContactAt'] = contact
    if partial:
        result['partial'] = True
    if retries:
        scope = min(retries, key=retries.get)
        result.update(retryAt=max(circuit['nextAllowedAt'], retries[scope]), retryScope=scope)
    return result


def poll_aircraft(directory, home, parent, circuit, reports, wide_queries):
    # Only provider-wide restrictions share a cooldown. Other failures use
    # bounded keys per endpoint, never registrations or aircraft addresses.
    circuit.pop('wideRetryAt', None)
    # Reaching this point means the global cooldown has expired, even if
    # nearby polling is still backing off independently.
    if circuit.get('httpStatus') == 429:
        circuit.pop('httpStatus', None)
        circuit['failures'] = 0
    nearby_retry = circuit.get('nearbyRetryAt')
    nearby_down = number(nearby_retry) and time.time() < nearby_retry
    if not nearby_down:
        diagnostics = {}
        try:
            data = fetch(home, reports.radius, parent, diagnostics=diagnostics)
            reports.add(data, time.time(), 'nearby')
            log_slow_feed_success(directory, 'nearby', diagnostics)
            circuit.update(failures=0, blocked=False)
            for key in ('httpStatus', 'clockSkew', 'nearbyRetryAt', 'nearbyFailures'):
                circuit.pop(key, None)
        except (FeedError, ValueError) as error:
            if (not (wide_queries or reports.address) or isinstance(error, ClockSkewError)
                    or isinstance(error, FeedError) and 400 <= error.code < 500 and error.code != 408):
                raise
            log_feed_failure(directory, 'nearby', error)
            retry = {'failures':circuit.get('nearbyFailures'), 'nextAllowedAt':0}
            record_feed_failure(retry, error, time.time())
            circuit.update(nearbyRetryAt=retry['nextAllowedAt'], nearbyFailures=retry['failures'],
                           failures=0, blocked=False)
            circuit.pop('httpStatus', None)
            circuit.pop('clockSkew', None)
            nearby_down = True

    queries = wide_queries
    if reports.address:
        queries += ((f'{API_BASE}/v2/hex/{reports.address}', (), ()),)
    retries = {'nearby': circuit['nearbyRetryAt']} if nearby_down else {}
    changed = not nearby_down
    for url, tails, codes in queries:
        scope = 'watchlist' if tails else 'squawk' if codes else 'follow'
        if scope == 'follow' and reports.has_position(time.time()):
            continue
        key = scope + (codes[0] if codes else '') + 'RetryAt'
        retry_at = circuit.get(key)
        if number(retry_at) and time.time() < retry_at:
            retries[scope] = min(retries.get(scope, retry_at), retry_at)
            continue
        # Share fresh selections before waiting on the next network request.
        # A missing target in a partial batch is not yet a loss of contact.
        if changed:
            interim = selection_report(reports, circuit, retries, partial=True)
            if interim['nearest'] or interim.get('followed'):
                if os.getppid() != parent or not poll_is_current(directory, home):
                    return None
                emit(interim)
            changed = False
        time.sleep(1.05)
        if os.getppid() != parent or not poll_is_current(directory, home):
            return None
        budget = time.time() + 1.1
        if budget > circuit['nextAllowedAt']:
            circuit['nextAllowedAt'] = budget
            write_local(directory/'circuit.json', circuit)
        timeout = SQUAWK_REQUEST_TIMEOUT if codes else WATCHLIST_REQUEST_TIMEOUT
        try:
            diagnostics = {}
            data = fetch_url(url, parent, timeout=timeout, diagnostics=diagnostics)
            reports.add(data, time.time(), scope, tails, codes)
            changed = True
            circuit.pop(key, None)
            log_slow_feed_success(directory, scope, diagnostics)
        except (FeedError, ValueError) as error:
            log_feed_failure(directory, scope, error)
            delay = max(30, error.retry_after) if isinstance(error, FeedError) else 30
            if isinstance(error, FeedError) and error.code == 429:
                circuit['httpStatus'] = 429
                circuit['nextAllowedAt'] = max(circuit['nextAllowedAt'], time.time() + delay)
                break
            circuit[key] = time.time() + delay
            retries[scope] = min(retries.get(scope, circuit[key]), circuit[key])
        finally:
            circuit['nextAllowedAt'] = max(circuit['nextAllowedAt'], time.time() + 1.05)

    return selection_report(reports, circuit, retries)


def worker(directory,demo=False,range_miles=DEFAULT_RANGE_MILES,watch_tails=(),squawk_codes=EMERGENCY_CODES,
           *,watch_any=False,squawk_any=False,follow_hex=''):
    if follow_hex and not re.fullmatch('[0-9a-f]{6}', follow_hex):
        raise ValueError('invalid aircraft address')

    if demo:
        emit(demo_snapshot(watch_tails=watch_tails))
        while True:time.sleep(INTERVAL);emit(demo_snapshot(watch_tails=watch_tails))
    directory=private_directory(directory)
    fd=os.open(directory/'worker.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return 3
    parent=os.getppid();last_revision=None;last_state=None;last_fetch=0
    track = None
    wide_queries = tuple(wide_alert_queries(watch_tails, squawk_codes, watch_any, squawk_any))
    while not stopping and os.getppid()==parent:
        home=read_local(directory/'home.json')
        revision=home.get('revision') if valid_home(home) else None
        circuit = read_circuit(directory)
        configured=valid_home(home)
        if revision!=last_revision:
            last_revision=revision;last_state=None
            track = None
        if follow_hex and track is None:
            track = FlightTrack()
        if track:
            track.prune(time.time())
        if not configured:code='configure'
        elif not home['enabled']:code='paused'
        elif circuit.get('blocked'):code='blocked'
        elif time.time() < circuit.get('nextAllowedAt', 0):
            code = feed_failure_state(circuit) if circuit.get('failures') or circuit.get('httpStatus') == 429 else None
            if code is None and last_state is None:
                code = 'loading'
        else:
            # Persist the budget across shell reloads and crashes before issuing the request.
            if time.monotonic()-last_fetch<INTERVAL:time.sleep(.5);continue
            last_fetch=time.monotonic();circuit['nextAllowedAt']=time.time()+INTERVAL
            write_local(directory/'circuit.json',circuit)
            try:
                if not poll_is_current(directory, home):
                    continue
                reports = PollReports(home, range_miles, watch_tails, squawk_codes,
                                      watch_any, squawk_any, follow_hex, track)
                report = poll_aircraft(directory, home, parent, circuit, reports, wide_queries)
                if report is None:
                    continue
                last_state = report['state']
            except (FeedError,ValueError) as error:
                log_feed_failure(directory, 'nearby', error)
                record_feed_failure(circuit, error, time.time())
                last_state = feed_failure_state(circuit)
                report = scheduled_state(last_state, True, circuit, httpStatus=circuit['httpStatus'])
            write_local(directory/'circuit.json',circuit)
            if not poll_is_current(directory, home):
                continue
            if report.get('flightState') == 'landed':
                track.history.clear()
                follow_hex, track = '', None
            emit(report)
            time.sleep(.5);continue
        if code and code != last_state:
            emit(scheduled_state(code, configured, circuit))
            last_state = code
        time.sleep(.5)
    return 0

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['worker','control','demo'])
    parser.add_argument('--state-dir',type=Path,default=DEFAULT_STATE)
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--quiet-control', action='store_true')
    parser.add_argument('--range-miles',type=int,default=DEFAULT_RANGE_MILES,choices=range(1,MAX_RANGE_MILES+1),metavar='1..100')
    parser.add_argument('--kind',choices=['airline','ga','military'],default='airline')
    parser.add_argument('--follow-stdin', action='store_true')
    parser.add_argument('--watch-stdin',action='store_true',help='read one watchlist line from stdin at worker startup')
    parser.add_argument('--squawk-codes',default=','.join(EMERGENCY_CODES))
    parser.add_argument('--watch-any-range',action='store_true')
    parser.add_argument('--squawk-any-range',action='store_true')
    args=parser.parse_args()
    squawk_codes=set(args.squawk_codes.split(',')) & set(EMERGENCY_CODES)
    if args.command=='demo':emit(demo_snapshot(args.kind));return 0
    if args.command=='control':
        try:
            raw=sys.stdin.buffer.readline(4097)
            if len(raw)>4096:raise ValueError('invalid_input')
            result = control(args.state_dir, json.loads(raw))
            if not args.quiet_control:
                emit(result)
            return 0
        except (OSError, ValueError):
            if not args.quiet_control:
                emit({'ok':False,'error':'invalid_location_or_state'})
            return 1
    if not args.demo:
        signal.signal(signal.SIGTERM, request_stop)
    try:
        follow_hex = ''
        watch_tails = ()
        if args.watch_stdin:
            with sys.stdin.buffer as stream:
                line = stream.readline(MAX_WATCH_LIST + 2)
                if args.follow_stdin:
                    address = stream.readline(8)
                    if not re.fullmatch(b'[0-9a-f]{6}\n', address):
                        raise ValueError('invalid aircraft address')
                    follow_hex = address[:6].decode('ascii')
            if len(line) > MAX_WATCH_LIST + 1 or not line.endswith(b'\n'):
                raise ValueError('invalid_watchlist')
            watch_tails = {tail for token in line[:-1].decode('ascii').split(',') if (tail := identifier(token,24))}
        return worker(args.state_dir,args.demo,args.range_miles,watch_tails,squawk_codes,
                      follow_hex=follow_hex,watch_any=args.watch_any_range,squawk_any=args.squawk_any_range)
    except (OSError,ValueError,TypeError,OverflowError):emit(state('error'));return 1

if __name__=='__main__':
    try:raise SystemExit(main())
    except (BrokenPipeError,KeyboardInterrupt):pass
