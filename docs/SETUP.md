# PS5 Autoloader — Setup Guide

## Requirements

- Linux host with Docker on the same LAN as the PS5
- PS5 firmware 2.00–13.60
- PS5 connected via Ethernet to the same switch/VLAN as the host

## Network Configuration

### PS5 Settings

Settings → Network → Set Up Internet Connection → Manual:
- **IP Address:** a static IP on your LAN (e.g. `192.168.1.100`)
- **Subnet Mask:** `255.255.255.0`
- **Default Gateway:** your router IP
- **Primary DNS:** your Docker host IP (serves DNS blocking)
- **Secondary DNS:** `1.1.1.1`

### Deployment

```bash
git clone <this-repo>
cd ps5-blu-point-autoloader

cp .env.example .env
# Edit .env with your values:
#   IFACE=eth0                   (LAN interface facing the PS5)
#   TARGET_IP=192.168.1.100      (PS5 static IP)
#   FIRMWARE=13.60               (PS5 firmware version)
#   PS5_MAC=AA:BB:CC:DD:EE:FF    (PS5 MAC address)
#   WEBUI_ENABLED=1
#   DNS_LISTEN=192.168.1.1       (host's LAN IP, for DNS binding)

docker compose up -d --build
```

## How It Works

1. Detects PS5 state: offline → online → jailbroken
2. When PS5 boots: sends RAs, waits for DHCPv6 Solicit
3. Runs the exploit chain (ASLR → GOT leak → ROP → KASLR → Relapse)
4. Pushes `autoloader.elf` to elfldr → pldmgr loads payloads
5. Goes silent until PS5 reboots

## Web UI

Access at `http://<HOST_IP>:9055`:
- Start/Stop/Restart the exploit loop
- Configure interface, PS5 IP, firmware, MAC
- Edit DNS blocking rules (blocked/allowed domains)
- Live log streaming with colored status

## DNS Blocking

The bundled dnsmasq container replaces nanoDNS entirely:
- Blocks telemetry, updates, CRL, and commerce domains
- Allows static assets, game art, trophies, and UI
- Editable from the Web UI (DNS Rules tab)

**Important:** Disable nanoDNS on the PS5 — remove `local/nanodns` from `/data/pldmgr/autoload.txt`.

## Firewall

The exploit uses `AF_PACKET` raw sockets (bypasses ip6tables). No firewall rules needed for the exploit itself.

For Web UI and DNS access:
```bash
sudo ufw allow from <LAN>/24 to any port 9055 proto tcp comment "Autoloader Web UI"
sudo ufw allow from <LAN>/24 to any port 53 proto udp comment "DNS for PS5"
```

## Debug Mode

Set `DEBUG=1` in `.env` for verbose exploit output.
