#!/usr/bin/env python3
"""Control a Philips WiZ bulb over the local network (UDP port 38899).

No cloud, no account, no third-party packages. The bulb must be on the same
Wi-Fi as this computer.
"""

import argparse
import ipaddress
import json
import socket
import sys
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
        s.sendto(msg, (str(net.broadcast_address), PORT))
        for host in net.hosts():
            s.sendto(msg, (str(host), PORT))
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
    sys.exit("Bulb not found. Is it powered on and on the same Wi-Fi?")


def set_pilot(ip, **params):
    reply = send(ip, {"method": "setPilot", "params": params})
    if not reply or not reply.get("result", {}).get("success"):
        sys.exit(f"Bulb did not confirm the change. Reply: {reply}")


# -------------------------------------------------------------- commands ---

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


def cmd_status(args, cfg):
    ip = find_bulb(cfg)
    reply = send(ip, {"method": "getPilot", "params": {}})
    if not reply:
        sys.exit("No reply from bulb.")
    r = reply["result"]
    print(f"Bulb {ip}  (MAC {cfg['mac']})")
    print(f"  {describe(r)}")
    rssi = r.get("rssi")
    if rssi is not None:
        quality = "good" if rssi > -67 else "ok" if rssi > -75 else "weak"
        print(f"  Wi-Fi signal: {rssi} dBm ({quality})")


def cmd_on(args, cfg):
    set_pilot(find_bulb(cfg), state=True)
    print("On.")


def cmd_off(args, cfg):
    set_pilot(find_bulb(cfg), state=False)
    print("Off.")


def cmd_toggle(args, cfg):
    ip = find_bulb(cfg)
    reply = send(ip, {"method": "getPilot", "params": {}})
    on = bool(reply and reply["result"].get("state"))
    set_pilot(ip, state=not on)
    print("Off." if on else "On.")


def cmd_brightness(args, cfg):
    pct = args.percent
    if not 10 <= pct <= 100:
        sys.exit("Brightness must be between 10 and 100 (bulb minimum is 10).")
    set_pilot(find_bulb(cfg), state=True, dimming=pct)
    print(f"Brightness {pct}%.")


def parse_color(text):
    t = text.lower().lstrip("#")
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
    sys.exit(f"Unknown colour '{text}'. Use a name ({', '.join(COLORS)}), "
             "a hex code like ff8800, or r,g,b like 255,136,0.")


def cmd_color(args, cfg):
    r, g, b = parse_color(args.color)
    params = {"state": True, "r": r, "g": g, "b": b}
    if args.brightness:
        params["dimming"] = args.brightness
    set_pilot(find_bulb(cfg), **params)
    print(f"Colour set to rgb({r},{g},{b}).")


def cmd_white(args, cfg):
    val = args.temp.lower().rstrip("k")
    if val in WHITES:
        kelvin = WHITES[val]
    else:
        try:
            kelvin = int(val)
        except ValueError:
            sys.exit(f"Use {', '.join(WHITES)} or a number 2200-6500.")
    if not 2200 <= kelvin <= 6500:
        sys.exit("Colour temperature must be between 2200 and 6500 K.")
    params = {"state": True, "temp": kelvin}
    if args.brightness:
        params["dimming"] = args.brightness
    set_pilot(find_bulb(cfg), **params)
    print(f"White {kelvin}K.")


def cmd_scene(args, cfg):
    if args.name is None or args.name.lower() == "list":
        for sid, name in sorted(SCENE_NAMES.items()):
            print(f"  {sid:>2}  {name}")
        return
    key = args.name.lower().replace(" ", "").replace("-", "")
    sid = SCENES.get(key)
    if sid is None and key.isdigit():
        sid = int(key)
    if sid is None:
        sys.exit(f"Unknown scene '{args.name}'. Run: scene list")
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
    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return
    args.func(args, load_config())


if __name__ == "__main__":
    main()
