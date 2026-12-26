# blu_autoload — PS5 blu-point (DHCPv6) + automatischer Payload-Load

Glue-Script, das die **Kernel-Exploit-Kette beim Booten automatisch** anstößt und
deine ELFs danach **ohne manuelles pldmgr/YouTube** lädt. Ersetzt den
„YouTube öffnen → Exploit → kstuff/shadowmount von Hand laden"-Workflow durch
„PS5 bootet → Netzwerk-Exploit → Payloads automatisch".

## Ablauf

1. `blu_autoload.py` startet `ps5-blu-point/exploit.py --payload relapse`:
   DHCPv6-Pre-Auth-RCE → ASLR/KASLR-Bypass → **Relapse**-Kernel-Exploit →
   startet `elfldr`, das danach auf **TCP 9021** lauscht.
2. Wartet, bis elfldr Verbindungen annimmt.
3. Schickt jede in `autoload.txt` gelistete ELF-Ratio nacheinander an elfldr
   (rohe Bytes, eine Verbindung pro Payload) — mit optionalen Delays.

## Warum Port 9021 (nicht 9020)?

Während des Exploits öffnet die ROP-Kette einen **temporären** TCP-Pivot auf
**9020** (nur für KASLR-Leak + Relapse-Bootstrap). Danach lauscht `elfldr`
dauerhaft auf **9021** (`htons(9021)` ist fest in `wobkot-elfldr.elf`
eingebaut; das offizielle ps5-payload-dev/elfldr-README schickt Payloads auch
auf 9021). Keine Port-Konflikt.

## Voraussetzungen

- Python 3.8+ auf dem Host (Proxmox-VM/LXC oder RPi)
- **root/sudo** (Raw Sockets für DHCPv6)
- `ps5-blu-point/` neben dem Script (oder `--exploit-path` setzen)
- PS5 und Host im **selben Layer-2-Segment** (direktes Kabel / gleicher Switch,
  kein Router dazwischen)

## Netzwerk & UniFi-DHCPv6

blu-point schickt **selbst aktiv** ein Router-Advertisement mit `M=1,O=1`-Flags
alle ~2 s an `ff02::1` (`send_ra()` in `poc.py`). Das bringt die PS5 zum Booten/
Reconnecten dazu, DHCPv6-Solicits zu senden — **unabhängig von UniFi**.

- **UniFi-DHCPv6 ausschalten** ist sinnvoll: dann antwortet nur dein Rogue-Server
  auf den Solicit → keine Race → zuverlässiger Exploit.
- Für maximale Stabilität PS5 + Host am besten auf ein **eigenes VLAN/Segment**
  legen, dann ist UniFi komplett out of the picture.
- Nach dem Exploit ist der Netzwerkstack der PS5 in einem abnormalen Zustand
  (PSN/„Internetverbindung testen" können zicken). Ein Power-Cycle stellt normal
  her — für reines Homebrew/offline aber unproblematisch.

## Config: `autoload.txt`

Format (kompatibel zu itsPLK/ps5-y2jb-autoloader):

```text
# Kommentarzeilen mit #
kstuff.elf            # Payload-Datei ( relativ zu --payload-dir )
!2000                 # warte 2000 ms, bevor das NÄCHSTE Payload gesendet wird
shadowmount.elf
goldhen.elf
```

- Eine ELF pro Zeile, case-sensitive.
- `!<ms>` = Verzögerung vor dem nächsten Payload.
- Leere Zeilen + `#`-Kommentare werden ignoriert.
- Deine `.elf`-Dateien (kstuff, shadowmount, …) in `--payload-dir` legen
  (Default: das Verzeichnis von `autoload.txt`).

## Start

```bash
# isoliertes Setup (PS5 manuelle IP 10.77.0.2, Host 10.77.0.1):
sudo python3 blu_autoload.py --iface eth0 --target-ip 10.77.0.2 --firmware 13.00

# main-LAN (PS5 behält seine DHCPv4-Adresse, z. B. 10.0.0.50):
sudo python3 blu_autoload.py --iface eth0 --target-ip 10.0.0.50 --firmware 13.00

# elfldr läuft schon (z. B. exploit.py manuell gestartet) → nur Payloads pushen:
sudo python3 blu_autoload.py --skip-exploit --target-ip 10.77.0.2

# nur Plan anzeigen, nichts anfassen:
python3 blu_autoload.py --config autoload.txt --dry-run
```

Wichtige Optionen (jeweils über Environment-Variable überschreibbar,
CLI > Env > Default):

| Flag | Env | Bedeutung |
|------|-----|-----------|
| `--iface` | `IFACE` | Interface zur PS5 (Default `eth0`) |
| `--target-ip` | `TARGET_IP` | erreichbare IPv4 der PS5 (isoliert: `10.77.0.2`; LAN: DHCPv4-Adresse) — **Pflicht** |
| `--firmware` | `PS5_FIRMWARE` | PS5-Firmware (Default `13.00`, unterstützt) |
| `--ps5-mac` | `PS5_MAC` | PS5-MAC → Link-local wird abgeleitet (EUI-64) |
| `--payload` | `PAYLOAD` | Payload-Name (Default `relapse`) |
| `--retry-delay` | `RETRY_DELAY` | Wartezeit (s) zwischen `--loop`-Zyklen (Default `2`) |
| `--config` / `--payload-dir` | `CONFIG` | Pfad zu `autoload.txt` bzw. ELF-Verzeichnis |
| `--elfldr-port` | `ELFDR_PORT` | Payload-Port (Default `9021`) |
| `--skip-exploit` | — | Exploit überspringen, nur Payloads pushen |
| `--retries N` / `--loop` | — | bei Fehler ganz neu versuchen (PS5 bootet spät) |
| `--dry-run` | — | nur Plan ausgeben |

`DATA_DIR` (Default `/var/lib/ps5-blu-point`) und `LOG_DIR`
(Default `/var/log/ps5-blu-point`) sind die FHS-Standardpfade für
Payloads bzw. Logs.

## On-Bot Dauerbetrieb

Damit es wirklich „beim Booten" läuft, muss das Script auf dem Host **vorher**
laufen und lauscht dann auf den Solicit. Einfach als systemd-Service (mit
`Restart=always`) oder in einer Endlosschleife (`--loop`) starten:

Alle Einstellungen kommen aus der Umgebung (12-factor), z. B.
`/etc/ps5-blu-point.env` — nichts Deployment-spezifisches ist im
Service-File hardcodiert:

```ini
# /etc/systemd/system/blu-autoload.service
[Unit]
Description=PS5 blu-point auto-jailbreak + payload loader
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=-/etc/ps5-blu-point.env
ExecStart=/usr/bin/python3 /opt/ps5-blu-point-autoloader/blu_autoload.py
Restart=on-failure
RestartSec=5
StateDirectory=ps5-blu-point
LogsDirectory=ps5-blu-point

[Install]
WantedBy=multi-user.target
```

```bash
cat > /etc/ps5-blu-point.env <<'EOF'
IFACE=ens18
TARGET_IP=10.0.0.101
PS5_FIRMWARE=13.00
PS5_MAC=b4:1f:4d:2f:ff:33
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now blu-autoload
```

Sobald die PS5 bootet (und ein DHCPv6-Solicit schickt), zündet die Kette und die
Payloads aus `autoload.txt` werden automatisch geladen — kein YouTube, kein pldmgr.