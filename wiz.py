#!/usr/bin/env python3
"""Control a Philips WiZ bulb over the local network (UDP port 38899).

No cloud, no account, no third-party packages. The bulb must be on the same
Wi-Fi as this computer. `light serve` starts a small web page so a phone can
control the bulb too (use Tailscale to reach it from outside the home).
"""

import argparse
import ipaddress
import json
import socket
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PORT = 38899
CONFIG_FILE = Path(__file__).with_name("wiz_config.json")
DEFAULT_CONFIG = {
    "mac": "444f8eba4e7d",
    "ip": "192.168.29.214",
}

SCENES = {
    "ocean": 1, "romance": 2, "sunset": 3, "party": 4, "fireplace": 5,
    "cozy": 6, "forest": 7, "pastel": 8, "wakeup": 9, "bedtime": 10,
    "warmwhite": 11, "daylight": 12, "coolwhite": 13, "nightlight": 14,
    "focus": 15, "relax": 16, "truecolors": 17, "tvtime": 18,
    "plantgrowth": 19, "spring": 20, "summer": 21, "fall": 22,
    "deepdive": 23, "jungle": 24, "mojito": 25, "club": 26,
    "christmas": 27, "halloween": 28, "candlelight": 29, "goldenwhite": 30,
    "pulse": 31, "steampunk": 32,
}
SCENE_NAMES = {v: k for k, v in SCENES.items()}

COLORS = {
    "red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255),
    "white": (255, 255, 255), "yellow": (255, 200, 0), "orange": (255, 100, 0),
    "purple": (140, 0, 255), "pink": (255, 40, 150), "cyan": (0, 255, 255),
    "magenta": (255, 0, 255), "lime": (120, 255, 0), "teal": (0, 160, 140),
}

# Named whites map to a colour temperature in Kelvin.
WHITES = {"warm": 2700, "neutral": 4000, "cool": 5500, "daylight": 6500}


class WizError(Exception):
    """A problem talking to the bulb or with the requested setting."""


# ---------------------------------------------------------------- config ---

def load_config():
    if CONFIG_FILE.exists():
        try:
            return {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text())}
        except (OSError, json.JSONDecodeError):
            pass
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))


# --------------------------------------------------------------- network ---

def local_ip(hint=None):
    """Best guess at this PC's address on the bulb's network."""
    target = hint or "8.8.8.8"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target, PORT))  # no packet is sent; just picks a route
        return s.getsockname()[0]
    finally:
        s.close()


def send(ip, payload, timeout=1.0, tries=3):
    """Send one JSON command to a bulb and return its reply, or None."""
    msg = json.dumps(payload).encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        for _ in range(tries):  # the bulb's signal is weak, so retry
            try:
                s.sendto(msg, (ip, PORT))
                while True:
                    data, addr = s.recvfrom(4096)
                    if addr[0] == ip:
                        return json.loads(data)
            except socket.timeout:
                continue
            except (OSError, json.JSONDecodeError):
                continue
    finally:
        s.close()
    return None


def scan(hint_ip=None, timeout=2.5):
    """Ask every address on the /24 subnet; return {ip: getPilot result}."""
    me = local_ip(hint_ip)
    net = ipaddress.ip_network(f"{me}/24", strict=False)
    msg = json.dumps({"method": "getPilot", "params": {}}).encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind((me, 0))
    s.settimeout(timeout)
    found = {}
    try:
        # Some systems (Linux) can raise for an unreachable address;
        # skip it and keep going.
        for host in [net.broadcast_address, *net.hosts()]:
            try:
                s.sendto(msg, (str(host), PORT))
            except OSError:
                pass
        while True:
            try:
                data, addr = s.recvfrom(4096)
                found[addr[0]] = json.loads(data).get("result", {})
            except socket.timeout:
                break
            except (OSError, json.JSONDecodeError):
                continue
    finally:
        s.close()
    return found


def find_bulb(cfg, verbose=True):
    """Return the bulb's current IP, re-scanning by MAC if it has moved."""
    reply = send(cfg["ip"], {"method": "getPilot", "params": {}})
    if reply and reply.get("result", {}).get("mac") == cfg["mac"]:
        return cfg["ip"]

    if verbose:
        print(f"Bulb not answering at {cfg['ip']}; scanning network...",
              file=sys.stderr)
    for ip, result in scan(cfg["ip"]).items():
        if result.get("mac") == cfg["mac"]:
            if ip != cfg["ip"]:
                cfg["ip"] = ip
                save_config(cfg)
                if verbose:
                    print(f"Found bulb at new address {ip} (saved).",
                          file=sys.stderr)
            return ip
    raise WizError("Bulb not found. Is it powered on and on the same Wi-Fi?")


def get_state(cfg):
    """Return (ip, getPilot result dict)."""
    ip = find_bulb(cfg)
    reply = send(ip, {"method": "getPilot", "params": {}})
    if not reply or "result" not in reply:
        raise WizError("No reply from bulb.")
    return ip, reply["result"]


def set_pilot(ip, **params):
    reply = send(ip, {"method": "setPilot", "params": params})
    if not reply or not reply.get("result", {}).get("success"):
        raise WizError(f"Bulb did not confirm the change. Reply: {reply}")


# ------------------------------------------------------- value parsing ---

def check_brightness(pct):
    pct = int(pct)
    if not 10 <= pct <= 100:
        raise WizError("Brightness must be between 10 and 100 "
                       "(bulb minimum is 10).")
    return pct


def parse_color(text):
    t = str(text).lower().lstrip("#")
    if t in COLORS:
        return COLORS[t]
    if len(t) == 6:
        try:
            return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    if "," in t:
        try:
            rgb = tuple(int(x) for x in t.split(","))
            if len(rgb) == 3 and all(0 <= v <= 255 for v in rgb):
                return rgb
        except ValueError:
            pass
    raise WizError(f"Unknown colour '{text}'. Use a name "
                   f"({', '.join(COLORS)}), a hex code like ff8800, "
                   "or r,g,b like 255,136,0.")


def parse_white(text):
    val = str(text).lower().rstrip("k")
    if val in WHITES:
        return WHITES[val]
    try:
        kelvin = int(val)
    except ValueError:
        raise WizError(f"Use {', '.join(WHITES)} or a number 2200-6500.")
    if not 2200 <= kelvin <= 6500:
        raise WizError("Colour temperature must be between 2200 and 6500 K.")
    return kelvin


def parse_scene(text):
    key = str(text).lower().replace(" ", "").replace("-", "")
    if key in SCENES:
        return SCENES[key]
    if key.isdigit() and int(key) in SCENE_NAMES:
        return int(key)
    raise WizError(f"Unknown scene '{text}'. Run: light scene list")


def describe(result):
    if not result.get("state"):
        return "OFF"
    parts = ["ON", f"brightness {result.get('dimming', '?')}%"]
    if result.get("sceneId"):
        name = SCENE_NAMES.get(result["sceneId"], f"#{result['sceneId']}")
        parts.append(f"scene {name}")
    elif result.get("temp"):
        parts.append(f"white {result['temp']}K")
    elif "r" in result:
        parts.append(f"colour rgb({result['r']},{result['g']},{result['b']})")
    return ", ".join(parts)


def signal_quality(rssi):
    return "good" if rssi > -67 else "ok" if rssi > -75 else "weak"


# -------------------------------------------------------------- commands ---

def cmd_status(args, cfg):
    ip, r = get_state(cfg)
    print(f"Bulb {ip}  (MAC {cfg['mac']})")
    print(f"  {describe(r)}")
    rssi = r.get("rssi")
    if rssi is not None:
        print(f"  Wi-Fi signal: {rssi} dBm ({signal_quality(rssi)})")


def cmd_on(args, cfg):
    set_pilot(find_bulb(cfg), state=True)
    print("On.")


def cmd_off(args, cfg):
    set_pilot(find_bulb(cfg), state=False)
    print("Off.")


def cmd_toggle(args, cfg):
    ip, r = get_state(cfg)
    on = bool(r.get("state"))
    set_pilot(ip, state=not on)
    print("Off." if on else "On.")


def cmd_brightness(args, cfg):
    pct = check_brightness(args.percent)
    set_pilot(find_bulb(cfg), state=True, dimming=pct)
    print(f"Brightness {pct}%.")


def cmd_color(args, cfg):
    r, g, b = parse_color(args.color)
    params = {"state": True, "r": r, "g": g, "b": b}
    if args.brightness:
        params["dimming"] = check_brightness(args.brightness)
    set_pilot(find_bulb(cfg), **params)
    print(f"Colour set to rgb({r},{g},{b}).")


def cmd_white(args, cfg):
    kelvin = parse_white(args.temp)
    params = {"state": True, "temp": kelvin}
    if args.brightness:
        params["dimming"] = check_brightness(args.brightness)
    set_pilot(find_bulb(cfg), **params)
    print(f"White {kelvin}K.")


def cmd_scene(args, cfg):
    if args.name is None or args.name.lower() == "list":
        for sid, name in sorted(SCENE_NAMES.items()):
            print(f"  {sid:>2}  {name}")
        return
    sid = parse_scene(args.name)
    params = {"state": True, "sceneId": sid}
    if args.speed:
        params["speed"] = args.speed
    set_pilot(find_bulb(cfg), **params)
    print(f"Scene {SCENE_NAMES.get(sid, sid)}.")


def cmd_discover(args, cfg):
    print("Scanning network for WiZ bulbs...")
    found = scan(cfg["ip"])
    if not found:
        print("None found.")
        return
    for ip, r in sorted(found.items(), key=lambda x: ipaddress.ip_address(x[0])):
        mark = "  <- saved bulb" if r.get("mac") == cfg["mac"] else ""
        print(f"  {ip:<16} MAC {r.get('mac', '?')}  {describe(r)}{mark}")


def cmd_config(args, cfg):
    if args.mac:
        cfg["mac"] = args.mac.lower().replace(":", "").replace("-", "")
    if args.ip:
        cfg["ip"] = args.ip
    if args.mac or args.ip:
        save_config(cfg)
        print("Saved.")
    print(json.dumps(cfg, indent=2))
    print(f"(stored in {CONFIG_FILE})")


# ------------------------------------------------------------ web server ---

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#16130f">
<title>Light</title>
<style>
  :root { --bg:#16130f; --card:#221e18; --line:#3a332a; --text:#f3ece2;
          --muted:#a89c8c; --accent:#ffb347; }
  * { box-sizing:border-box; }
  body { margin:0; font:16px/1.4 system-ui, -apple-system, Segoe UI, sans-serif;
         background:var(--bg); color:var(--text); }
  main { max-width:440px; margin:0 auto; padding:20px 16px 40px; }
  header { display:flex; align-items:center; gap:14px; margin-bottom:18px; }
  #glow { width:54px; height:54px; border-radius:50%; flex:none;
          background:#333; box-shadow:0 0 0 #0000; transition:all .3s; }
  h1 { font-size:20px; margin:0; }
  #summary { color:var(--muted); font-size:14px; }
  section { background:var(--card); border:1px solid var(--line);
            border-radius:14px; padding:14px; margin-bottom:12px; }
  h2 { font-size:13px; font-weight:600; color:var(--muted); margin:0 0 10px;
       text-transform:uppercase; letter-spacing:.06em; }
  .row { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; }
  .row.two { grid-template-columns:1fr 1fr; }
  button, select { font:inherit; color:var(--text); background:#2c2720;
         border:1px solid var(--line); border-radius:10px; padding:12px 6px;
         cursor:pointer; }
  button:active { transform:scale(.97); }
  button.primary { background:var(--accent); color:#1b1408; border:0;
                   font-weight:600; }
  .sw { height:44px; border:2px solid #0000; }
  input[type=range] { width:100%; accent-color:var(--accent); }
  input[type=color] { width:100%; height:44px; border:0; background:none;
                      padding:0; }
  .split { display:grid; grid-template-columns:1fr 1fr; gap:8px;
           margin-top:8px; }
  select { width:100%; }
  #msg { min-height:20px; font-size:14px; color:var(--muted);
         text-align:center; }
  #msg.err { color:#ff7b6b; }
</style>
</head>
<body>
<main>
  <header>
    <div id="glow"></div>
    <div><h1>Light</h1><div id="summary">Connecting...</div></div>
  </header>

  <section>
    <div class="row two">
      <button class="primary" onclick="set({state:true})">On</button>
      <button onclick="set({state:false})">Off</button>
    </div>
  </section>

  <section>
    <h2>Brightness <span id="bval"></span></h2>
    <input id="bright" type="range" min="10" max="100" step="5"
           oninput="bval.textContent=this.value+'%'"
           onchange="set({dimming:+this.value})">
  </section>

  <section>
    <h2>White</h2>
    <div class="row">
      <button onclick="set({white:'warm'})">Warm</button>
      <button onclick="set({white:'neutral'})">Neutral</button>
      <button onclick="set({white:'cool'})">Cool</button>
      <button onclick="set({white:'daylight'})">Day</button>
    </div>
  </section>

  <section>
    <h2>Colour</h2>
    <div class="row" id="swatches"></div>
    <div class="split">
      <input id="picker" type="color" value="#ff8800">
      <button onclick="set({color:picker.value})">Use picked</button>
    </div>
  </section>

  <section>
    <h2>Scene</h2>
    <select id="scene" onchange="this.value && set({scene:this.value})">
      <option value="">Choose a scene...</option>
    </select>
  </section>

  <div id="msg"></div>
</main>
<script>
const COLORS = __COLORS__, SCENES = __SCENES__;
const $ = id => document.getElementById(id);
const sw = $('swatches');
for (const [name, [r,g,b]] of Object.entries(COLORS)) {
  if (name === 'white') continue;
  const btn = document.createElement('button');
  btn.className = 'sw'; btn.title = name;
  btn.style.background = `rgb(${r},${g},${b})`;
  btn.onclick = () => set({color: name});
  sw.appendChild(btn);
}
for (const name of SCENES) {
  const o = document.createElement('option');
  o.value = name; o.textContent = name; $('scene').appendChild(o);
}

function kelvinRgb(k) {
  const t = (k - 2200) / 4300;
  return [255, Math.round(170 + 80*t), Math.round(90 + 160*t)];
}
function show(s) {
  $('summary').textContent = s.summary +
    (s.rssi != null ? ` · signal ${s.signal}` : '');
  let rgb = null;
  if (s.state) {
    if (s.temp) rgb = kelvinRgb(s.temp);
    else if (s.r != null) rgb = [s.r, s.g, s.b];
    else rgb = [255, 200, 140];
  }
  const g = $('glow');
  if (rgb) {
    const a = 0.35 + 0.65 * (s.dimming || 100) / 100;
    g.style.background = `rgba(${rgb},${a})`;
    g.style.boxShadow = `0 0 28px rgba(${rgb},${a*0.8})`;
  } else { g.style.background = '#333'; g.style.boxShadow = 'none'; }
  if (s.dimming) { $('bright').value = s.dimming;
                   $('bval').textContent = s.dimming + '%'; }
}
function note(text, err) {
  const m = $('msg'); m.textContent = text; m.className = err ? 'err' : '';
}
async function call(url, opts) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!data.ok) throw new Error(data.error);
  return data;
}
async function refresh() {
  try { show(await call('/api/status')); note(''); }
  catch (e) { note(e.message, true); }
}
async function set(body) {
  note('Sending...');
  try {
    show(await call('/api/set', {method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)}));
    note('Done');
    $('scene').value = '';
  } catch (e) { note(e.message, true); }
}
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 15000);
</script>
</body>
</html>
"""


def state_json(cfg):
    ip, r = get_state(cfg)
    out = {"ok": True, "ip": ip, "summary": describe(r),
           "state": bool(r.get("state")), "dimming": r.get("dimming"),
           "temp": r.get("temp") or None, "rssi": r.get("rssi")}
    if r.get("rssi") is not None:
        out["signal"] = signal_quality(r["rssi"])
    if r.get("sceneId"):
        out["scene"] = SCENE_NAMES.get(r["sceneId"])
    elif "r" in r and not r.get("temp"):
        out.update(r=r["r"], g=r["g"], b=r["b"])
    return out


def apply_request(cfg, body):
    """Turn a JSON body from the page into one setPilot call."""
    params = {}
    if "state" in body:
        params["state"] = bool(body["state"])
    if "dimming" in body:
        params["dimming"] = check_brightness(body["dimming"])
        params["state"] = True
    if "white" in body:
        params.update(state=True, temp=parse_white(body["white"]))
    if "color" in body:
        r, g, b = parse_color(body["color"])
        params.update(state=True, r=r, g=g, b=b)
    if "scene" in body:
        params.update(state=True, sceneId=parse_scene(body["scene"]))
    if not params:
        raise WizError("Nothing to change.")
    set_pilot(find_bulb(cfg), **params)


def make_handler(cfg, quiet):
    page = (PAGE.replace("__COLORS__", json.dumps(COLORS))
                .replace("__SCENES__", json.dumps(list(SCENES))).encode())

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/status":
                try:
                    self._json(200, state_json(cfg))
                except WizError as e:
                    self._json(502, {"ok": False, "error": str(e)})
            else:
                self._json(404, {"ok": False, "error": "Not found"})

        def do_POST(self):
            if self.path != "/api/set":
                self._json(404, {"ok": False, "error": "Not found"})
                return
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 4096)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise WizError("Expected a JSON object.")
                apply_request(cfg, body)
                self._json(200, state_json(cfg))
            except (WizError, ValueError, TypeError) as e:
                self._json(400, {"ok": False, "error": str(e)})

        def log_message(self, fmt, *args):
            if not quiet:
                super().log_message(fmt, *args)

    return Handler


def cmd_serve(args, cfg):
    server = HTTPServer((args.host, args.port), make_handler(cfg, args.quiet))
    host = socket.gethostname()
    print(f"Light control page running on port {args.port}.")
    print(f"  This PC:      http://localhost:{args.port}")
    print(f"  Home Wi-Fi:   http://{local_ip(cfg['ip'])}:{args.port}")
    print(f"  Tailscale:    http://{host.lower()}:{args.port}  "
          "(phone must be on Tailscale)")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


# ------------------------------------------------------------------- CLI ---

EPILOG = """\
examples:
  light status                 show on/off, brightness, colour, signal
  light on | off | toggle
  light brightness 40          10-100 %%
  light color blue             names: %(colors)s
  light color ff8800           hex code
  light color 255,0,120 -b 50  r,g,b with brightness 50%%
  light white warm             warm / neutral / cool / daylight
  light white 3000             or Kelvin, 2200-6500
  light scene list             show all scenes
  light scene party            run a built-in scene
  light scene ocean -s 50      scene with speed 10-200
  light discover               list every WiZ bulb on the network
  light config --ip 1.2.3.4    change saved IP (or --mac for another bulb)
  light serve                  web control page on port 8080 (for phones)

The bulb is found by its saved IP. If it does not answer there, the whole
subnet is scanned and the bulb is matched by MAC; the new IP is saved.
""" % {"colors": ", ".join(COLORS)}


def build_parser():
    p = argparse.ArgumentParser(
        prog="light",
        description="Control a Philips WiZ bulb over your local Wi-Fi "
                    "(UDP port 38899, no cloud needed).",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", metavar="<command>")

    sub.add_parser("status", help="show the bulb's current state"
                   ).set_defaults(func=cmd_status)
    sub.add_parser("on", help="turn on").set_defaults(func=cmd_on)
    sub.add_parser("off", help="turn off").set_defaults(func=cmd_off)
    sub.add_parser("toggle", help="switch on/off").set_defaults(func=cmd_toggle)

    b = sub.add_parser("brightness", aliases=["dim"],
                       help="set brightness 10-100 %%")
    b.add_argument("percent", type=int)
    b.set_defaults(func=cmd_brightness)

    c = sub.add_parser("color", aliases=["colour"],
                       help="set an RGB colour (name, hex or r,g,b)")
    c.add_argument("color")
    c.add_argument("-b", "--brightness", type=int, metavar="PCT")
    c.set_defaults(func=cmd_color)

    w = sub.add_parser("white", help="set white light (warm/cool/Kelvin)")
    w.add_argument("temp")
    w.add_argument("-b", "--brightness", type=int, metavar="PCT")
    w.set_defaults(func=cmd_white)

    s = sub.add_parser("scene", help="run a built-in scene, or 'scene list'")
    s.add_argument("name", nargs="?")
    s.add_argument("-s", "--speed", type=int, metavar="N",
                   help="animation speed 10-200")
    s.set_defaults(func=cmd_scene)

    sub.add_parser("discover", help="find all WiZ bulbs on the network"
                   ).set_defaults(func=cmd_discover)

    cf = sub.add_parser("config", help="show or change the saved bulb")
    cf.add_argument("--ip")
    cf.add_argument("--mac")
    cf.set_defaults(func=cmd_config)

    sv = sub.add_parser(
        "serve", help="run a web control page (for phones / remote use)",
        description="Serve a phone-friendly control page. Anyone who can "
                    "reach this PC on the port can control the light, so "
                    "use it on your home Wi-Fi or over Tailscale only; "
                    "never forward the port on your router.")
    sv.add_argument("-p", "--port", type=int, default=8080,
                    help="port to listen on (default 8080)")
    sv.add_argument("--host", default="0.0.0.0",
                    help="address to listen on (default: all interfaces)")
    sv.add_argument("-q", "--quiet", action="store_true",
                    help="don't log each request")
    sv.set_defaults(func=cmd_serve)
    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return
    try:
        args.func(args, load_config())
    except WizError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
