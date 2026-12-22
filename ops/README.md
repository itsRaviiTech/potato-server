# PoTaTO Ops Kit — Headless S22 Ultra Server Manager

Self-healing process supervisor, Termux CLI (`potato`), `Termux:Boot` auto-start, and Samsung Android 12–15 anti-kill hardening—built with **zero extra pip dependencies** (pure Python 3 stdlib + Bash).

---

## 1. Two-Minute Setup Over SSH (Termux)

```bash
cd ~/potato-server
git pull origin main
bash ops/potato-ctl.sh install
```

Then configure your tunnel command & optional Discord webhook:

```bash
potato config
```

Inside `ops/config.env`:
- Set `TUNNEL_ENABLED=1` and paste your exact `cloudflared` command in `TUNNEL_CMD=...` (stop any manually running `uvicorn` / `cloudflared` first so the watchdog owns them cleanly).
- *(Optional)* Set `BOT_ENABLED=1` + `BOT_CMD=...` to supervise your Discord bot too.
- *(Optional)* Set `DISCORD_WEBHOOK_URL=...` to get instant Discord alerts on boot, crash/restart, hung recovery, or overheating (>46°C).

Start everything under the self-healing watchdog:

```bash
potato start
potato doctor
```

---

## 2. Daily Commands (from anywhere in Termux)

| Command | What It Does |
| :--- | :--- |
| `potato status` | Live ANSI dashboard (PIDs, uptime, healthcheck ms, RAM/disk, battery/temp, Android PPK proc count) |
| `potato doctor` | Diagnoses wake-lock, `sshd`, `Termux:Boot`, PPK process cap risk, `/api/health`, disk & thermal health |
| `potato update` | `git pull origin main` → syntax-checks `main.py` → restarts **only** `web` (never drops your Cloudflare tunnel!) |
| `potato logs web` | Live tail of `ops/logs/web.log` (also works for `tunnel`, `bot`, `watchdog`) |
| `potato restart web` | Gracefully restarts a single service (or `potato restart` for everything) |
| `potato reload` | Applies edits in `ops/config.env` live |
| `potato stop` | Cleanly stops watchdog + all managed process groups (zero zombie children) |

---

## 3. Stopping Android Kills & Random Samsung Reboots

### A. Auto-Start After Reboots (`Termux:Boot`)
1. Install **Termux:Boot** from **F-Droid** (must match F-Droid Termux's signing key).
2. Open the Termux:Boot app once (so Android registers its boot receiver).
3. `potato install` already created `~/.termux/boot/00-potato-boot.sh`, which automatically runs `termux-wake-lock`, starts `sshd`, waits for Wi-Fi, and launches `potato start`.
4. **Important for unattended headless boots:** Android encrypts app storage until first unlock after a cold reboot. If the phone stays safely at home as a dedicated server, set **Screen Lock → Swipe / None** so it boots straight into `Termux:Boot` without needing a PIN.

### B. Stop Random Samsung Reboots (Broken-Screen Tip: Use USB-C → HDMI!)
The S22 Ultra supports **Samsung DeX / HDMI display out** over any cheap USB-C to HDMI cable + USB mouse—even if the phone screen is completely dead! Once connected to a monitor/TV:
1. **Settings → Device care → Auto optimization → Auto restart** → turn **OFF** *(#1 cause of mystery Samsung reboots!)*.
2. **Settings → Battery → Battery protection** → enable **Maximum (80%)** to prevent heat/swelling when plugged in 24/7.
3. **Settings → Apps → Termux** & **Termux:Boot → Battery** → set to **Unrestricted**.
4. **Developer Options → Disable child process restrictions** → toggle **ON** *(One UI 6+ / Android 14+ built-in Phantom Process Killer switch!)*.

### C. Disable Phantom Process Killer via ADB (Optional, Persists Across Reboots)
If you ever connect the phone over USB to Windows or enable Wireless Debugging in Termux (`pkg install android-tools`):
- **From Termux / Linux:** `bash ops/fix-samsung-adb.sh`
- **From Windows PowerShell:** `powershell -ExecutionPolicy Bypass -File ops\fix-samsung-adb.ps1`
