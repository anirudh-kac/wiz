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
light serve               (web control page for your phone, see below)
```

Needs Python 3.8+ and nothing else. Works on Windows, Linux and macOS.

**Windows:** run `light <command>` from this folder (uses `light.cmd`), or add
the folder to your PATH. Without the wrapper: `python wiz.py <command>`.

**Linux / macOS:**
```sh
git clone https://github.com/anirudh-kac/wiz.git && cd wiz
./light status
# optional: use `light` from anywhere
mkdir -p ~/.local/bin && ln -s "$PWD/light" ~/.local/bin/light
```
The computer must be on the same Wi-Fi/LAN as the bulb. Under WSL2 or Docker,
the network is virtual: `discover` won't find the bulb, but commands still
work using the saved IP.

### Run the web page as a service (Linux, systemd)

Starts `light serve` at boot and restarts it if it crashes:
```sh
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/light-serve.service <<EOF
[Unit]
Description=WiZ light control page
After=network-online.target

[Service]
ExecStart=/usr/bin/env python3 $PWD/wiz.py serve -q
Restart=on-failure

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now light-serve
sudo loginctl enable-linger "$USER"   # keep running when logged out
```
Check it with `systemctl --user status light-serve`. If the `ufw` firewall
is on, allow only Tailscale: `sudo ufw allow in on tailscale0 to any port 8080`.
Tailscale on Linux: `curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`.

## Phone / remote control

`light serve` starts a small control page on port 8080, with on/off,
brightness, whites, colours and scenes. The PC must be on and awake at home.

- **On home Wi-Fi:** open `http://192.168.29.250:8080` on your phone.
- **From anywhere:** use [Tailscale](https://tailscale.com), a free private
  network between your own devices:
  1. Install Tailscale on the PC (`winget install tailscale.tailscale`) and sign in.
  2. Install the Tailscale app on your phone and sign in with the **same account**.
  3. Open `http://<pc-name>:8080` on your phone. Use the PC's name or its
     `100.x.y.z` address, both shown in the Tailscale app.

Never forward port 8080 (or the bulb's 38899) on your router: the page has
no password, so only devices on your Wi-Fi or your Tailscale account
should be able to reach it.

Options: `light serve --port 9000`, `light serve -q` (no request logging).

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
