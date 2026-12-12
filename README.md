# WiZ bulb control

Control the Philips WiZ bulb from this PC over the home Wi-Fi. No app, cloud,
or extra Python packages needed.

## Usage

```
light --help
light status
light on | off | toggle
light brightness 40
light color blue          (or hex ff8800, or 255,0,120)
light white warm          (warm / neutral / cool / daylight, or 2200-6500)
light scene list
light scene party
light discover
```

Run from this folder, or add this folder to your PATH to use `light` anywhere.
Without the wrapper: `python wiz.py <command>`.

## The bulb

| | |
|---|---|
| IP (current) | `192.168.29.214` |
| MAC | `44:4F:8E:BA:4E:7D` |
| Network | Home Wi-Fi, `192.168.29.0/24` (PC is `192.168.29.250`) |
| Signal | about -81 dBm (weak, so the script retries each command) |

## How it works

- WiZ bulbs listen for JSON messages on **UDP port 38899** on the local network.
- `{"method":"getPilot","params":{}}` asks for the current state (on/off,
  brightness, scene, colour, signal strength, MAC).
- `{"method":"setPilot","params":{...}}` changes it. Params include `state`,
  `dimming` (10-100), `r`/`g`/`b`, `temp` (2200-6500 K), `sceneId`, `speed`.
- To find a bulb, send `getPilot` to every address on the subnet and see who
  replies. A plain broadcast from Windows can go out the wrong adapter
  (WSL/VirtualBox), so the script binds to the Wi-Fi address first.
- There's no password: any device on the Wi-Fi can control the bulb.

## Why the WiZ app is still needed

- **First setup:** the app gives the bulb your Wi-Fi name and password, using
  Bluetooth or a temporary hotspot.
- **Control away from home:** the app sends commands through WiZ's cloud
  servers, because the bulb's private IP can't be reached from outside.
- **Extras:** schedules, rooms and groups, Alexa or Google Home, and firmware
  updates are tied to the WiZ account.
- At home, the app sends the same local messages this script uses.

## Will the IP change?

Possibly. The router assigns addresses (DHCP) and may give a different one
after a reboot, a lease expiry, or a long power-off. Two safeguards:

1. **Script:** if the bulb doesn't answer at the saved IP, the script scans the
   subnet, matches the bulb by MAC (which never changes), and saves the new IP
   to `wiz_config.json`.
2. **Router (recommended):** add a DHCP reservation (also called static lease
   or address binding) for MAC `44:4F:8E:BA:4E:7D` with IP `192.168.29.214`.
   The router is likely JioFiber at `http://192.168.29.1`.
