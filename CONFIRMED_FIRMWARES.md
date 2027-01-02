# Confirmed firmwares

Which PS5 firmwares have actually been run on real hardware with this autoloader, based on community reports on X, GitHub issues and merged PRs. Offset tables existing for a firmware only means the chain builds offline, not that anyone has booted it on a console.

Last updated: 2027-01-02

## Status

| Firmware | Status | Tested by | Source |
|---|---|---|---|
| 4.51 | ✅ Hardware-verified | hadobedo | [PR #4](https://github.com/Darkatek7/ps5-blu-point-autoloader/pull/4) (merged) |
| 6.50 | ✅ Hardware-verified | edikiuspy ([@EDIKIUS_](https://x.com/EDIKIUS_)) | [PR #7](https://github.com/Darkatek7/ps5-blu-point-autoloader/pull/7) (merged), [X reply](https://x.com/EDIKIUS_/status/2137319443520999737) |
| 8.00 | ✅ Hardware-verified | panik303, @DwayneDiblee | [Issue #9](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/9), [X reply](https://x.com/DwayneDiblee/status/2137475820322988537), [follow-up](https://x.com/DwayneDiblee/status/2137536053217030308) |
| 9.00 | ✅ Hardware-verified | @RayoX63 (PS5 FAT) | [X reply](https://x.com/RayoX63/status/2137646609210995164) |
| 9.40 | ✅ Hardware-verified | @venom1000 | [X reply](https://x.com/venom1000/status/2137073042589356470), [video](https://x.com/venom1000/status/2137073421918089671) |
| 10.01 | ✅ Hardware-verified | mwilky (PS5 Pro) | [Issue #13](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/13) |
| 11.20 | ✅ Hardware-verified | @Eneramo_Dabeba | [X reply](https://x.com/Eneramo_Dabeba/status/2137199136470700328) |
| 12.40 | ✅ Hardware-verified | zedfour | [Issue #21](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/21) |
| 13.00 | ✅ Hardware-verified | Darkatek7 (author) | [Release post](https://x.com/Darkatek71/status/2136912660344238587) |
| 13.40 | ✅ Hardware-verified (reported) | @Cloudiny7 | [X reply](https://x.com/Cloudiny7/status/2137316224459555022), [quote post](https://x.com/Cloudiny7/status/2137065602405773693) |
| 13.42 | ✅ Hardware-verified | @0x1vanknmk (PS5 Pro) | [X reply](https://x.com/0x1vanknmk/status/2137048553541251156), [PR #6](https://github.com/Darkatek7/ps5-blu-point-autoloader/pull/6) (draft) |
| 13.60 | ✅ Hardware-verified | @venom1000, @czupryneq, @FRAZZON2 (Pro), @FabricioAraujo | [venom1000](https://x.com/venom1000/status/2137073042589356470), [czupryneq](https://x.com/czupryneq/status/2137287616735408345), [FRAZZON2](https://x.com/FRAZZON2/status/2137305446633398632), [FabricioAraujo](https://x.com/FabricioAraujo/status/2137327193428472020) |
| All other 2.00–13.60 versions | ⚠️ Offsets present, untested | | |
| 14.00 | ❌ Not supported (SCENET userland offsets only, no kernel/Relapse chain) | | |
| 14.10 and newer | ❌ Not supported (no offsets) | | |

## Notes on the reports

- **4.51**: hadobedo ran the full chain on a console up to `autoloader.elf` sent and `done: all payloads pushed`. Uses `KASLR_SETTLE_US=300000` and `PAYLOAD_DELAY=15` there. Only 4.51 was tested on hardware in that PR; the 4.00–6.50 fixes it ports are offline-checked only.
- **6.50**: edikiuspy tested on a retail PS5 with Docker Compose, full chain through pldmgr loading payloads. Later reported 5 runs on 6.50 in one day with no kernel panics. On 6.50, trigger the exploit after signing in and reaching the home screen, otherwise kstuff-ng / OnionHEN may report kstuff not loaded. The same `node_mutex` fix also went in for 6.00 and 6.02, but those two have not been reported on hardware.
- **8.00**: two separate reports on 2026-12-28. panik303 opened [issue #9](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/9) with the result "Works end-to-end (jailbreak + autoloader)" and confirmed the firmware in Settings > System > System Information. They also noticed the autoload being reported as complete before it actually was: the 10 second delay after kstuff-ng looked like completion, but the rest of the payloads still ran. The host log now clarifies that `done: all payloads pushed` only means the upload to elfldr finished; the PS5-side autoloader continues asynchronously. @DwayneDiblee wrote ["ok dude thats working fine here on 8.0.0 will submit a log!"](https://x.com/DwayneDiblee/status/2137475820322988537), then later ["rebooted 10 times from cold 10 successful jailbreaks"](https://x.com/DwayneDiblee/status/2137536053217030308). That follow-up doesn't repeat the firmware, but it comes after the 8.0.0 report. No log has been posted yet.
- **9.00**: @RayoX63 wrote ["It worked perfectly for me (5/5) on PS5 FAT 9.0 with Luckfox Pico Max in approximately 20 seconds on each boot."](https://x.com/RayoX63/status/2137646609210995164) They wrote "9.0", which is taken here as 9.00.
- **9.40**: @venom1000 said it "works on both" of their consoles (9.40 and 13.60), "as a first step it works on 9.40 with unactivated disc drive". The attached video shows a run with `--firmware 9.40`. They also noted that adding ps5-ddd-bypass disrupted things.
- **10.01**: mwilky opened [issue #13](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/13) with the result "Works end-to-end (jailbreak + autoloader)" and confirmed the firmware in Settings > System > System Information. Tested on a PS5 Pro (CFI-7021 B01Y) from a Debian 12 Proxmox LXC (bridged on vmbr0), running `webui.py` and `blu_autoload.py --loop` directly without Docker, with router IPv6 LAN / RADVD disabled. The full chain (ASLR bypass, GOT leak, TCP pivot, KASLR leak, Relapse, elfldr) completed reliably in about 19s on cold boot. With `PAYLOAD_DELAY=0`, kstuff-ng failed to initialize in time and shadowmountplus / ps5-fg-ng reported "kstuff not found"; setting `PAYLOAD_DELAY=15` in `.env` fixed that. They also pushed `pldmgr_v0.6.7.elf` directly via `AUTOLOADER`, which opened Payload Manager and ran `/data/pldmgr/autoload.txt` cleanly.
- **11.20**: @Eneramo_Dabeba wrote "work fine on 11.20". The same reply mentions a game showing "update now or later" on launch, which is a separate payload/HEN thing, not the chain itself.
- **12.40**: zedfour opened [issue #21](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/21) with "Works end-to-end (jailbreak + autoloader)" and attached a diagnostic report.
- **13.00**: verified end-to-end by the author on real hardware (release).
- **13.40**: @Cloudiny7 replied "Confirm it's working perfect!" with a container log screenshot whose header reads `Firmware 13.40 | payload: relapse`. The visible part of the screenshot shows the start of the run (ASLR attempts with ignored Solicits from other devices), not the final success lines.
- **13.42**: @0x1vanknmk on a 13.42 Pro: "Got it working on 13.42 Pro. The full chain lands reliably. It crashed once on the KASLR stage but succeeded on the next boots." Also listed in draft PR #6 (macOS scapy fix), tested on firmware 13.42.
- **13.60**: four separate reports. @czupryneq "works on 13.60", @FRAZZON2 "testado e aprovado fw 13.60 pro", @FabricioAraujo "works flawless here (13.60)", plus @venom1000 above. OotNative also reported "Working perfect!" on a 13.60 PS5 Pro with 5 payloads (Kstuff NG 1.06, Kraken mount, NanoDNS, ZFTPD, Klogsrv) in [issue #17](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/17). Later, @KernelMaligno [ran the full chain on 13.60](https://x.com/KernelMaligno/status/2137630950045479341) from a Linux VM wired directly to the PS5 and got the exploit and DDD bypass through, but then hit "disc unsupported". That's the disc pairing side, not the chain failing to land.

## Reported problems

| Firmware | Report | Source |
|---|---|---|
| 4.03 | @0xCryptoAdiict: "testing it and it crashes". Posted 2026-12-27 05:27 (Vienna), before the 4.51 fixes from PR #4 were merged (19:39 Vienna), so it may have been the old 4.x bugs. Not retested since. On 2026-12-28 they added that on 4.03 KStuff-ng 1.06 doesn't load, so shadowmount+ can't load either. | [X reply](https://x.com/0xCryptoAdiict/status/2137042759005712638), [later reply](https://x.com/0xCryptoAdiict/status/2137379918476624250) |
| 5.50 | Two failing reports: #20 reached the allproc lookup, then timed out on the first kernel batch read after switching the sysctl window high dword; #22 failed with `Echo failed (0B)` right after sending the Relapse bootstrap over Wi-Fi. The 5.50 `oid_c` offset table still carried `0x02A5EF6C/0x02A5EF70` (the 5.00/5.10 window, 0x140 short of the 5.50 addresses); corrected to `0x02A5F0AC/0x02A5F0B0` from upstream `ps5-blu-point` (pending hardware retest). #22 may additionally need the Wi-Fi/router DHCPv6 workaround. | [Issue #20](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/20), [Issue #22](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/22) |

## Add a report

Tested another firmware? Open an issue with the [firmware-support template](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/new?template=firmware-support.yml) and attach a report from `scripts/collect_logs.py`, or reply with your FW and result on X.
