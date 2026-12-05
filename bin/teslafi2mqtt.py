#!/usr/bin/env python3
"""TeslaFi2MQTT – LoxBerry plugin daemon.

Polls the latest logged vehicle state from TeslaFi (never wakes the car) and publishes it
to MQTT (retained), so the LoxBerry MQTT Gateway can pass it to the Loxone Miniserver.

Two ways to read TeslaFi:
  * mode "mcp" – TeslaFi MCP endpoint (https://www.teslafi.com/mcp.php), read-only Bearer token
  * mode "api" – classic TeslaFi API (feed.php?command=lastGood), API token from TeslaFi settings
  * mode "auto" – try MCP first, then the classic API

Only the Python standard library is used (incl. a minimal MQTT 3.1.1 publisher).
The config file is re-read whenever it changes, so the web UI never needs to restart the service.
"""
import json
import os
import signal
import socket
import struct
import sys
import time
import urllib.error
import urllib.request

PLUGIN = 'teslafi2mqtt'
VERSION = '0.2.0'
LBHOME = os.environ.get('LBHOMEDIR', '/opt/loxberry')
CFG = os.environ.get('TESLAFI2MQTT_CFG', f'{LBHOME}/config/plugins/{PLUGIN}/{PLUGIN}.json')
STATE = os.environ.get('TESLAFI2MQTT_STATE', f'{LBHOME}/data/plugins/{PLUGIN}/state.json')
LBGENERAL = f'{LBHOME}/config/system/general.json'
UA = f'teslafi2mqtt/{VERSION} (LoxBerry plugin)'
MCP_URL = 'https://www.teslafi.com/mcp.php'
API_URL = 'https://www.teslafi.com/feed.php?command=lastGood'
DEFAULTS = {
    'enabled': True,
    'mode': 'auto',          # auto | mcp | api
    'token': '',
    'vehicle_id': '',        # optional: TeslaFi vehicle_id (MCP) or VIN (classic API); empty = default vehicle
    'interval': 60,          # seconds between polls (min 30)
    'topic': 'teslafi',      # MQTT base topic
    'home_names': 'Home',    # TeslaFi tagged location name(s) counted as home, comma separated
    'mqtt_host': '',         # empty = LoxBerry MQTT settings
    'mqtt_port': 0,
    'mqtt_user': '',
    'mqtt_pass': '',
    'loglevel': 6,
}

RUN = True
ERR_SINCE = None   # time of the first failed poll in a row (for status/alert)
ALERT_AFTER = 1800  # s of continuous errors before status/alert = 1


def load_conf():
    c = dict(DEFAULTS)
    try:
        with open(CFG, encoding='utf-8') as f:
            c.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f'<ERROR> cannot read config {CFG}: {e}', flush=True)
    try:
        c['interval'] = max(30, int(c.get('interval') or 60))
    except (TypeError, ValueError):
        c['interval'] = 60
    c['topic'] = (c.get('topic') or 'teslafi').strip('/ ')
    return c


CONF = load_conf()


def log(level, msg):
    # LoxBerry loglevels: 3 error, 4 warning, 6 info, 7 debug
    names = {3: 'ERROR', 4: 'WARNING', 6: 'INFO', 7: 'DEBUG'}
    try:
        lim = int(CONF.get('loglevel', 6))
    except (TypeError, ValueError):
        lim = 6
    if level <= lim:
        print(f'<{names.get(level, "INFO")}> {time.strftime("%Y-%m-%d %H:%M:%S")} {msg}', flush=True)


# ---------------------------------------------------------------- MQTT (3.1.1, QoS 0, retained)

def _enc_str(s):
    b = s.encode('utf-8')
    return struct.pack('!H', len(b)) + b


def _rem_len(n):
    out = b''
    while True:
        d = n % 128
        n //= 128
        out += bytes([d | (0x80 if n else 0)])
        if not n:
            return out


def mqtt_settings():
    host = CONF.get('mqtt_host')
    port = int(CONF.get('mqtt_port') or 0)
    user, pw = CONF.get('mqtt_user'), CONF.get('mqtt_pass')
    if not host:
        try:
            with open(LBGENERAL, encoding='utf-8') as f:
                m = json.load(f).get('Mqtt', {})
            host = m.get('Brokerhost') or 'localhost'
            port = port or int(m.get('Brokerport') or 1883)
            user = user or m.get('Brokeruser') or ''
            pw = pw or m.get('Brokerpass') or ''
        except Exception:
            host = 'localhost'
    return host, port or 1883, user, pw


def mqtt_publish(messages):
    """messages: list of (topic, payload). One connection per batch, retained, QoS 0."""
    host, port, user, pw = mqtt_settings()
    flags = 0x02  # clean session
    payload = _enc_str(f'{PLUGIN}-{os.getpid()}')
    if user:
        flags |= 0x80
        payload += _enc_str(user)
        if pw:
            flags |= 0x40
            payload += _enc_str(pw)
    var = _enc_str('MQTT') + bytes([4, flags]) + struct.pack('!H', 60)
    pkt = bytes([0x10]) + _rem_len(len(var) + len(payload)) + var + payload
    with socket.create_connection((host, port), timeout=10) as s:
        s.sendall(pkt)
        ack = s.recv(4)
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            raise ConnectionError(f'MQTT CONNACK refused ({ack.hex()})')
        for topic, value in messages:
            body = _enc_str(topic) + str(value).encode('utf-8')
            s.sendall(bytes([0x31]) + _rem_len(len(body)) + body)  # PUBLISH QoS0 retain
        s.sendall(b'\xe0\x00')  # DISCONNECT


# ---------------------------------------------------------------- TeslaFi

class Unauthorized(Exception):
    pass


class TeslaFiMCP:
    def __init__(self, token):
        self.token, self.sid, self.n = token, None, 0

    def _post(self, payload):
        h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
             'Authorization': 'Bearer ' + self.token, 'User-Agent': UA}
        if self.sid:
            h['Mcp-Session-Id'] = self.sid
        req = urllib.request.Request(MCP_URL, data=json.dumps(payload).encode(), method='POST', headers=h)
        try:
            r = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Unauthorized(f'MCP HTTP {e.code}')
            raise
        body = r.read().decode('utf-8', 'replace')
        self.sid = r.headers.get('Mcp-Session-Id') or self.sid
        if 'text/event-stream' in (r.headers.get('Content-Type') or ''):
            msgs = [json.loads(l[5:]) for l in body.splitlines() if l.startswith('data:') and l[5:].strip()]
            return msgs[-1] if msgs else {}
        return json.loads(body) if body.strip() else {}

    def _rpc(self, method, params=None):
        self.n += 1
        r = self._post({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params or {}})
        if 'error' in r:
            err = r['error']
            if isinstance(err, dict) and err.get('code') in (401, 403, -32001):
                raise Unauthorized(f'MCP {err}')
            raise RuntimeError(f'MCP error: {err}')
        return r.get('result', {})

    def init(self):
        self.sid, self.n = None, 0
        self._rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                 'clientInfo': {'name': PLUGIN, 'version': VERSION}})
        try:
            self._post({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        except Exception:
            pass

    def status(self, vehicle_id=''):
        args = {'vehicle_id': int(vehicle_id)} if str(vehicle_id).strip().isdigit() else {}
        res = None
        for attempt in (1, 2):
            try:
                if not self.sid:
                    self.init()
                res = self._rpc('tools/call', {'name': 'get_vehicle_status', 'arguments': args})
                break
            except Unauthorized:
                raise
            except Exception:
                self.sid = None
                if attempt == 2:
                    raise
        if res.get('isError'):
            raise RuntimeError('MCP tool error: ' + ''.join(c.get('text', '') for c in res.get('content', []))[:200])
        if res.get('structuredContent') is not None:
            return res['structuredContent']
        return json.loads(''.join(c.get('text', '') for c in res.get('content', []) if c.get('type') == 'text'))


def normalize_mcp(d):
    b, c, loc = d.get('battery') or {}, d.get('charging') or {}, d.get('location') or {}
    sec, cl = d.get('security') or {}, d.get('climate') or {}
    return {
        'vehicle_name': d.get('vehicle_name'),
        'car_state': d.get('car_state'),
        'last_updated': d.get('last_updated'),
        'charging_state': c.get('state'),
        'plugged_in': c.get('plugged_in'),
        'charger_power_kw': c.get('charger_power_kw'),
        'energy_added_kwh': c.get('energy_added_kwh'),
        'charge_limit_pct': c.get('charge_limit_pct'),
        'time_to_full_h': c.get('time_to_full_hours'),
        'battery_level_pct': b.get('level_pct'),
        'range': b.get('range'),
        'location': loc.get('name'),
        'odometer': d.get('odometer'),
        'locked': sec.get('locked'),
        'sentry_mode': sec.get('sentry_mode'),
        'inside_temp': cl.get('inside_temp'),
        'outside_temp': cl.get('outside_temp'),
        'firmware': (d.get('firmware') or {}).get('current_version'),
    }


def read_api(token, vin=''):
    url = API_URL + (f'&vin={vin}' if vin and not str(vin).isdigit() else '')
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token, 'User-Agent': UA})
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=30).read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Unauthorized(f'API HTTP {e.code}')
        raise
    if isinstance(d, dict) and set(d) == {'response'}:
        if (d['response'] or {}).get('result') == 'unauthorized':
            raise Unauthorized('API unauthorized')
        raise RuntimeError(f'API response: {d["response"]}')
    return d


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _mi2km(v):
    v = _num(v)
    return None if v is None else round(v * 1.609344, 2)


def normalize_api(d):
    # The classic TeslaFi feed passes Tesla's raw values: distances are always in miles,
    # regardless of the TeslaFi unit setting ("measure").
    state = d.get('charging_state')
    return {
        'vehicle_name': d.get('display_name'),
        'car_state': d.get('carState') or d.get('state'),
        'last_updated': d.get('Date'),
        'charging_state': state,
        'plugged_in': None if state is None else state not in ('Disconnected', ''),
        'charger_power_kw': _num(d.get('charger_power')),
        'energy_added_kwh': _num(d.get('charge_energy_added')),
        'charge_limit_pct': _num(d.get('charge_limit_soc')),
        'time_to_full_h': _num(d.get('time_to_full_charge')),
        'battery_level_pct': _num(d.get('battery_level')),
        'range': _mi2km(d.get('battery_range')),
        'location': d.get('location') or d.get('tagged_location'),
        'odometer': _mi2km(d.get('odometer')),
        'locked': d.get('locked'),
        'sentry_mode': d.get('sentry_mode'),
        'inside_temp': _num(d.get('inside_temp')),
        'outside_temp': _num(d.get('outside_temp')),
        'firmware': d.get('car_version') or d.get('Version'),
    }


# ---------------------------------------------------------------- main loop

def to_epoch(s):
    if not s:
        return None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S'):
        try:
            return int(time.mktime(time.strptime(str(s)[:19], fmt)))
        except ValueError:
            pass
    return None


def b01(v):
    if v is None:
        return ''
    if isinstance(v, str):
        return 1 if v.strip().lower() in ('1', 'true', 'yes', 'on') else 0
    return 1 if v else 0


def build_messages(n, ok, err, source):
    t = CONF['topic']
    home = [h.strip().lower() for h in str(CONF.get('home_names') or '').split(',') if h.strip()]
    msgs = [(f'{t}/status/ok', 1 if ok else 0), (f'{t}/status/error', err or ''),
            (f'{t}/status/source', source or ''), (f'{t}/status/lastpoll', int(time.time())),
            (f'{t}/status/alert', 1 if ERR_SINCE and time.time() - ERR_SINCE >= ALERT_AFTER else 0)]
    if not ok:
        return msgs
    state = n.get('charging_state') or ''
    loc = n.get('location') or ''
    vals = {
        'charging_state': state,
        'charging': 1 if state.lower() in ('charging', 'starting') else 0,
        'plugged_in': b01(n.get('plugged_in')),
        'charger_power_kw': n.get('charger_power_kw'),
        'energy_added_kwh': n.get('energy_added_kwh'),
        'charge_limit_pct': n.get('charge_limit_pct'),
        'time_to_full_h': n.get('time_to_full_h'),
        'battery_level_pct': n.get('battery_level_pct'),
        'range_km': n.get('range'),
        'location': loc,
        'at_home': 1 if loc and loc.strip().lower() in home else 0,
        'car_state': n.get('car_state') or '',
        'vehicle_name': n.get('vehicle_name') or '',
        'last_updated': n.get('last_updated') or '',
        'last_updated_epoch': to_epoch(n.get('last_updated')),
        'odometer_km': n.get('odometer'),
        'locked': b01(n.get('locked')),
        'sentry_mode': b01(n.get('sentry_mode')),
        'inside_temp': n.get('inside_temp'),
        'outside_temp': n.get('outside_temp'),
        'firmware': n.get('firmware') or '',
    }
    vals['charging_at_home'] = 1 if vals['charging'] and vals['at_home'] else 0
    vals['plugged_in_at_home'] = 1 if vals['plugged_in'] == 1 and vals['at_home'] else 0
    for k, v in vals.items():
        msgs.append((f'{t}/{k}', '' if v is None else v))
    return msgs


def poll(mcp):
    tok = (CONF.get('token') or '').strip()
    if not tok:
        raise Unauthorized('no token configured')
    mode = CONF.get('mode') or 'auto'
    if mode in ('mcp', 'auto'):
        try:
            return normalize_mcp(mcp.status(CONF.get('vehicle_id'))), 'mcp'
        except Unauthorized:
            if mode == 'mcp':
                raise
    return normalize_api(read_api(tok, CONF.get('vehicle_id'))), 'api'


def write_state(obj):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE)
    except Exception as e:
        log(4, f'cannot write state file: {e}')


def stop(*_):
    global RUN
    RUN = False


def main():
    global CONF, ERR_SINCE
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    once = '--once' in sys.argv
    cfg_mtime, mcp, last_err = 'init', None, 'init'
    log(6, f'{PLUGIN} {VERSION} started, config {CFG}')
    while RUN:
        try:
            m = os.path.getmtime(CFG)
        except OSError:
            m = None
        if m != cfg_mtime:
            CONF, cfg_mtime = load_conf(), m
            mcp = TeslaFiMCP((CONF.get('token') or '').strip())
            log(6, f'config loaded: mode={CONF["mode"]} interval={CONF["interval"]}s topic={CONF["topic"]} enabled={CONF["enabled"]}')
        if CONF.get('enabled'):
            src = ''
            try:
                n, src = poll(mcp)
                msgs, err = build_messages(n, True, '', src), None
            except Unauthorized as e:
                err = f'unauthorized - check token ({e})'
                msgs = build_messages({}, False, err, '')
            except Exception as e:
                err = f'{type(e).__name__}: {e}'[:300]
                msgs = build_messages({}, False, err, '')
            if err:
                if ERR_SINCE is None:
                    ERR_SINCE = time.time()
                msgs = build_messages({}, False, err, '')  # rebuild with current alert state
            elif ERR_SINCE is not None:
                ERR_SINCE = None
                msgs = build_messages(n, True, '', src)  # recovered: rebuild with alert 0
            try:
                mqtt_publish(msgs)
                mq = 'ok'
            except Exception as e:
                mq = f'{type(e).__name__}: {e}'
                log(3, f'MQTT publish failed: {mq}')
            if err != last_err:
                log(3 if err else 6, err or f'TeslaFi read OK via {src}')
                last_err = err
            log(7, 'published: ' + ', '.join(f'{k.split("/", 1)[1]}={v}' for k, v in msgs))
            write_state({'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'ok': err is None, 'error': err,
                         'source': src, 'mqtt': mq, 'values': {k.split('/', 1)[1]: v for k, v in msgs}})
        if once:
            break
        for _ in range(int(CONF['interval'])):
            if not RUN:
                break
            try:
                if os.path.getmtime(CFG) != cfg_mtime:
                    break
            except OSError:
                pass
            time.sleep(1)
    log(6, f'{PLUGIN} stopped')


if __name__ == '__main__':
    main()
