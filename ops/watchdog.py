#!/usr/bin/env python3
"""
PoTaTO Self-Healing Process Supervisor & Watchdog (Termux / Linux / Windows)
Zero third-party dependencies — Python 3 stdlib only.

Usage:
  python ops/watchdog.py            # Run foreground supervisor loop (called by potato-ctl.sh)
  python ops/watchdog.py --status   # Print live ANSI status dashboard
  python ops/watchdog.py --doctor   # Run headless Android/Termux health & PPK diagnostics
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

OPS_DIR = Path(__file__).resolve().parent
REPO_DIR = OPS_DIR.parent
CONFIG_FILE = OPS_DIR / "config.env"
EXAMPLE_CONFIG = OPS_DIR / "config.env.example"
LOGS_DIR = OPS_DIR / "logs"
RUN_DIR = OPS_DIR / "run"
PID_FILE = RUN_DIR / "watchdog.pid"
STATUS_FILE = RUN_DIR / "status.json"
CMD_FILE = RUN_DIR / "command.json"
WATCHDOG_LOG = LOGS_DIR / "watchdog.log"

IS_WINDOWS = os.name == "nt"
IS_TERMUX = "TERMUX_VERSION" in os.environ or "/data/data/com.termux" in os.environ.get("PREFIX", "")

# ANSI helpers (disabled if stdout is not a TTY)
USE_COLOR = sys.stdout.isatty() and (not IS_WINDOWS or "WT_SESSION" in os.environ or "TERM" in os.environ)


def c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "--"
    s = int(seconds)
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    if d > 0:
        return f"{d}d {h}h {m}m"
    if h > 0:
        return f"{h}h {m}m"
    if m > 0:
        return f"{m}m {sec}s"
    return f"{sec}s"


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        data[k] = v
    return data


def load_config() -> dict[str, str]:
    cfg = parse_env_file(EXAMPLE_CONFIG)
    cfg.update(parse_env_file(CONFIG_FILE))
    for k in list(cfg.keys()):
        if k in os.environ and os.environ[k] != "":
            cfg[k] = os.environ[k]
    return cfg


def cfg_bool(cfg: dict[str, str], key: str, default: bool = False) -> bool:
    val = cfg.get(key, "").strip().lower()
    if not val:
        return default
    return val in ("1", "true", "yes", "on")


def cfg_int(cfg: dict[str, str], key: str, default: int) -> int:
    try:
        return int(cfg.get(key, "").strip())
    except Exception:
        return default


def cfg_float(cfg: dict[str, str], key: str, default: float) -> float:
    try:
        return float(cfg.get(key, "").strip())
    except Exception:
        return default


def is_pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if IS_WINDOWS:
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == STILL_ACTIVE
                return False
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def count_user_processes() -> int | None:
    if IS_WINDOWS:
        return None
    try:
        out = subprocess.check_output(["ps", "-e", "-o", "pid="], stderr=subprocess.DEVNULL, text=True, timeout=3)
        return len([ln for ln in out.splitlines() if ln.strip()])
    except Exception:
        try:
            return len([p for p in os.listdir("/proc") if p.isdigit()])
        except Exception:
            return None


def is_process_running_by_name(name: str) -> bool:
    if IS_WINDOWS:
        return False
    try:
        res = subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        return res.returncode == 0
    except Exception:
        try:
            out = subprocess.check_output(["ps", "-e", "-o", "comm="], stderr=subprocess.DEVNULL, text=True, timeout=3)
            return any(ln.strip() == name for ln in out.splitlines())
        except Exception:
            return False


def read_battery() -> dict | None:
    if shutil.which("termux-battery-status"):
        try:
            out = subprocess.check_output(["termux-battery-status"], stderr=subprocess.DEVNULL, text=True, timeout=4)
            data = json.loads(out)
            return {
                "percentage": data.get("percentage"),
                "temperature_c": round(float(data.get("temperature", 0)), 1) if data.get("temperature") is not None else None,
                "status": data.get("status", "UNKNOWN"),
                "plugged": data.get("plugged", "UNKNOWN"),
            }
        except Exception:
            pass
    sys_bat = Path("/sys/class/power_supply/battery")
    if sys_bat.exists():
        try:
            cap = int((sys_bat / "capacity").read_text().strip())
            temp_raw = int((sys_bat / "temp").read_text().strip())
            status = (sys_bat / "status").read_text().strip()
            return {
                "percentage": cap,
                "temperature_c": round(temp_raw / 10.0, 1),
                "status": status.upper(),
                "plugged": "PLUGGED" if status.lower() in ("charging", "full") else "UNPLUGGED",
            }
        except Exception:
            pass
    return None


def read_system_metrics() -> dict:
    disk = shutil.disk_usage(REPO_DIR)
    metrics: dict = {
        "disk_free_gb": round(disk.free / (1024 ** 3), 1),
        "disk_total_gb": round(disk.total / (1024 ** 3), 1),
        "disk_percent": round((disk.used / max(disk.total, 1)) * 100, 1),
        "ram_used_gb": None,
        "ram_total_gb": None,
        "ram_percent": None,
        "proc_count": count_user_processes(),
        "sshd_running": is_process_running_by_name("sshd") if not IS_WINDOWS else None,
    }
    try:
        import psutil  # optional; already in requirements.txt

        mem = psutil.virtual_memory()
        metrics["ram_used_gb"] = round(mem.used / (1024 ** 3), 2)
        metrics["ram_total_gb"] = round(mem.total / (1024 ** 3), 2)
        metrics["ram_percent"] = round(mem.percent, 1)
    except Exception:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            vals: dict[str, int] = {}
            for ln in meminfo.read_text(errors="replace").splitlines():
                parts = ln.split(":")
                if len(parts) == 2:
                    num = parts[1].strip().split()[0]
                    if num.isdigit():
                        vals[parts[0]] = int(num)
            tot_kb = vals.get("MemTotal", 0)
            avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
            if tot_kb > 0:
                used_kb = max(0, tot_kb - avail_kb)
                metrics["ram_total_gb"] = round(tot_kb / (1024 ** 2), 2)
                metrics["ram_used_gb"] = round(used_kb / (1024 ** 2), 2)
                metrics["ram_percent"] = round((used_kb / tot_kb) * 100, 1)
    return metrics


def tail_lines(path: Path, n: int = 6) -> str:
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except Exception:
        return ""


def rotate_log_if_needed(path: Path, max_bytes: int) -> None:
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            backup = path.with_suffix(path.suffix + ".1")
            if backup.exists():
                backup.unlink()
            path.replace(backup)
    except Exception:
        pass


def send_discord_alert(webhook_url: str, title: str, body: str) -> None:
    if not webhook_url:
        return
    try:
        content = f"**[PoTaTO Ops] {title}**\n{body}"[:1900]
        payload = json.dumps({"content": content}).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "potato-watchdog/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=6):
            pass
    except Exception:
        pass


def probe_http(url: str, timeout: float = 5.0) -> tuple[bool, float, str]:
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "potato-watchdog/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ms = round((time.perf_counter() - t0) * 1000, 1)
            ok = 200 <= resp.status < 400
            return ok, ms, f"HTTP {resp.status}"
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000, 1)
        return False, ms, str(exc)[:80]


def resolve_python_bin(cfg: dict[str, str]) -> str:
    configured = cfg.get("WEB_PYTHON", "").strip()
    if configured:
        return configured
    # Check local venv inside repo first, then current interpreter
    for cand in [
        REPO_DIR / "venv" / "bin" / "python",
        REPO_DIR / ".venv" / "bin" / "python",
        REPO_DIR / "venv" / "Scripts" / "python.exe",
    ]:
        if cand.exists():
            return str(cand)
    return sys.executable


def split_cmd(cmd_str: str) -> list[str]:
    parts = shlex.split(cmd_str, posix=not IS_WINDOWS)
    if IS_WINDOWS:
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in ('"', "'") else p for p in parts]
    return parts


class ManagedService:
    def __init__(
        self,
        name: str,
        cmd: list[str],
        workdir: Path,
        env_extra: dict[str, str],
        health_url: str | None = None,
        health_interval: int = 20,
        health_fail_limit: int = 3,
        startup_grace: int = 12,
        log_max_bytes: int = 2_097_152,
    ):
        self.name = name
        self.cmd = cmd
        self.workdir = workdir
        self.env_extra = env_extra
        self.health_url = health_url
        self.health_interval = max(5, health_interval)
        self.health_fail_limit = max(1, health_fail_limit)
        self.startup_grace = max(3, startup_grace)
        self.log_max_bytes = max(100_000, log_max_bytes)

        self.proc: subprocess.Popen | None = None
        self.log_fp = None
        self.log_path = LOGS_DIR / f"{name}.log"
        self.state = "STOPPED"
        self.started_at: float | None = None
        self.restarts = 0
        self.rapid_restarts = 0
        self.next_start_at = 0.0
        self.last_exit_code: int | None = None
        self.last_note = "ready"
        self.last_health_at = 0.0
        self.last_health_ms: float | None = None
        self.consecutive_health_fails = 0
        self.last_alert_at = 0.0

    def start(self, log_fn) -> None:
        self.stop(log_fn, quiet=True)
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        rotate_log_if_needed(self.log_path, self.log_max_bytes)
        self.log_fp = open(self.log_path, "a", encoding="utf-8", buffering=1)
        self.log_fp.write(f"\n--- [{now_iso()}] STARTING {self.name}: {' '.join(self.cmd)} ---\n")

        env = os.environ.copy()
        env.update(self.env_extra)
        env["PYTHONUNBUFFERED"] = "1"

        kwargs: dict = {
            "cwd": str(self.workdir),
            "stdout": self.log_fp,
            "stderr": subprocess.STDOUT,
            "env": env,
            "stdin": subprocess.DEVNULL,
        }
        if IS_WINDOWS:
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        try:
            self.proc = subprocess.Popen(self.cmd, **kwargs)
            self.started_at = time.time()
            self.state = "RUNNING"
            self.consecutive_health_fails = 0
            self.last_health_at = 0.0
            self.last_note = "running"
            log_fn(f"[{self.name}] started pid={self.proc.pid}")
        except FileNotFoundError as exc:
            self.state = "ERROR"
            self.last_note = f"binary not found: {exc.filename or self.cmd[0]}"
            self.next_start_at = time.time() + 30
            log_fn(f"[{self.name}] ERROR: {self.last_note}")
            self._close_log()
        except Exception as exc:
            self.state = "ERROR"
            self.last_note = f"spawn failed: {exc}"
            self.next_start_at = time.time() + 15
            log_fn(f"[{self.name}] ERROR: {self.last_note}")
            self._close_log()

    def _close_log(self) -> None:
        if self.log_fp:
            try:
                self.log_fp.close()
            except Exception:
                pass
            self.log_fp = None

    def stop(self, log_fn, quiet: bool = False) -> None:
        if self.proc and self.proc.poll() is None:
            pid = self.proc.pid
            if not quiet:
                log_fn(f"[{self.name}] stopping pid={pid}")
            try:
                if IS_WINDOWS:
                    self.proc.terminate()
                else:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    if IS_WINDOWS:
                        self.proc.kill()
                    else:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
                    self.proc.wait(timeout=3)
                except Exception:
                    pass
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        self.started_at = None
        self.state = "STOPPED"
        self._close_log()

    def tick(self, log_fn, webhook_url: str) -> None:
        now = time.time()

        # Check if currently running process exited
        if self.proc is not None:
            rc = self.proc.poll()
            if rc is not None:
                self.last_exit_code = rc
                ran_for = (now - self.started_at) if self.started_at else 0.0
                self.proc = None
                self.started_at = None
                self._close_log()

                self.restarts += 1
                self.rapid_restarts = 1 if ran_for > 60 else (self.rapid_restarts + 1)
                backoff = min(60, 2 * (2 ** min(self.rapid_restarts - 1, 5)))
                self.next_start_at = now + backoff
                self.state = "BACKOFF"
                self.last_note = f"exited ({rc}), retrying in {backoff}s"
                log_fn(f"[{self.name}] CRASHED exit={rc} after {ran_for:.1f}s -> restart in {backoff}s")

                if webhook_url and (now - self.last_alert_at > 120):
                    self.last_alert_at = now
                    snippet = tail_lines(self.log_path, 5)
                    msg = f"Service `{self.name}` exited (code `{rc}`) after {fmt_duration(ran_for)}. Auto-restarting in {backoff}s."
                    if snippet:
                        msg += f"\n```\n{snippet}\n```"
                    send_discord_alert(webhook_url, f"Service Crash: {self.name}", msg)
                return

            # Still alive — reset rapid_restarts after 60s of stability
            if self.started_at and (now - self.started_at > 60) and self.rapid_restarts > 0:
                self.rapid_restarts = 0

            # Active HTTP healthcheck (e.g., for uvicorn)
            if self.health_url and self.started_at and (now - self.started_at >= self.startup_grace):
                if now - self.last_health_at >= self.health_interval:
                    self.last_health_at = now
                    ok, ms, detail = probe_http(self.health_url, timeout=5.0)
                    self.last_health_ms = ms
                    if ok:
                        self.consecutive_health_fails = 0
                        self.state = "RUNNING"
                        self.last_note = f"healthy ({ms}ms)"
                    else:
                        self.consecutive_health_fails += 1
                        self.state = "DEGRADED"
                        self.last_note = f"health fail {self.consecutive_health_fails}/{self.health_fail_limit}: {detail}"
                        log_fn(f"[{self.name}] {self.last_note}")
                        if self.consecutive_health_fails >= self.health_fail_limit:
                            log_fn(f"[{self.name}] hung process detected — force restarting!")
                            self.restarts += 1
                            self.stop(log_fn)
                            self.next_start_at = now + 2
                            self.state = "BACKOFF"
                            self.last_note = "restarting (hung healthcheck)"
                            if webhook_url and (now - self.last_alert_at > 120):
                                self.last_alert_at = now
                                send_discord_alert(
                                    webhook_url,
                                    f"Hung Service Restarted: {self.name}",
                                    f"`{self.name}` failed {self.health_fail_limit} health probes (`{detail}`). Force-restarted automatically.",
                                )
            return

        # Not running — start if backoff elapsed
        if now >= self.next_start_at:
            self.start(log_fn)

    def to_dict(self) -> dict:
        now = time.time()
        return {
            "name": self.name,
            "state": self.state,
            "pid": self.proc.pid if self.proc and self.proc.poll() is None else None,
            "uptime_sec": round(now - self.started_at, 1) if self.started_at else 0,
            "restarts": self.restarts,
            "last_exit_code": self.last_exit_code,
            "last_health_ms": self.last_health_ms,
            "note": self.last_note,
            "cmd": " ".join(self.cmd),
        }


class PotatoWatchdog:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.started_at = time.time()
        self.running = True
        self.services: dict[str, ManagedService] = {}
        self.battery: dict | None = None
        self.last_bat_check = 0.0
        self.last_bat_alert = 0.0
        self.last_sshd_check = 0.0
        self.last_status_write = 0.0

    def log(self, msg: str) -> None:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        rotate_log_if_needed(WATCHDOG_LOG, cfg_int(self.cfg, "LOG_MAX_BYTES", 2_097_152))
        line = f"[{now_iso()}] {msg}\n"
        try:
            with open(WATCHDOG_LOG, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass
        if sys.stdout.isatty():
            sys.stdout.write(line)
            sys.stdout.flush()

    def build_services(self) -> dict[str, ManagedService]:
        cfg = self.cfg
        svcs: dict[str, ManagedService] = {}
        log_max = cfg_int(cfg, "LOG_MAX_BYTES", 2_097_152)
        py = resolve_python_bin(cfg)

        llm_enabled = cfg_bool(cfg, "LLM_ENABLED", False)
        llm_base = cfg.get("LLM_BASE_URL", "").strip()
        llm_model = cfg.get("LLM_MODEL", "").strip()

        shared_env: dict[str, str] = {}
        for k in (
            "DISCORD_WEBHOOK_URL",
            "DISCORD_BOT_TOKEN",
            "BOT_ALLOWED_USERS",
            "OBSIDIAN_VAULT_DIR",
            "LLM_BASE_URL",
            "LLM_MODEL",
            "LLM_API_KEY",
            "LLM_PREFER",
            "LOCAL_LLM_URL",
            "LOCAL_LLM_MODEL",
            "LOCAL_LLM_API_KEY",
            "GEMINI_API_KEY",
            "GEMINI_MODEL",
            "WEB_PORT",
        ):
            if cfg.get(k):
                shared_env[k] = cfg[k]

        # Auto-share local Ollama / llama-server with Mochi on main.py when LLM_ENABLED=1
        if llm_enabled and llm_base and "LOCAL_LLM_URL" not in shared_env:
            shared_env["LOCAL_LLM_URL"] = llm_base.rstrip("/") + "/chat/completions"
            if llm_model:
                shared_env["LOCAL_LLM_MODEL"] = llm_model
            if cfg.get("LLM_API_KEY"):
                shared_env["LOCAL_LLM_API_KEY"] = cfg["LLM_API_KEY"]

        # 1. Local LLM server (Ollama or llama-server) — started first so bot & web can use it
        if llm_enabled:
            lcmd = cfg.get("LLM_CMD", "").strip()
            if lcmd:
                llm_env: dict[str, str] = {"OLLAMA_KEEP_ALIVE": "15m"}
                if cfg.get("LLM_HOST"):
                    llm_env["OLLAMA_HOST"] = cfg["LLM_HOST"]
                svcs["llm"] = ManagedService(
                    name="llm",
                    cmd=split_cmd(lcmd),
                    workdir=REPO_DIR,
                    env_extra=llm_env,
                    health_url=cfg.get("LLM_HEALTH_URL", "").strip() or None,
                    health_interval=30,
                    health_fail_limit=3,
                    startup_grace=15,
                    log_max_bytes=log_max,
                )

        # 2. FastAPI Web Server (runsonpotato.dev + all subdomains)
        if cfg_bool(cfg, "WEB_ENABLED", True):
            host = cfg.get("WEB_HOST", "0.0.0.0") or "0.0.0.0"
            port = str(cfg_int(cfg, "WEB_PORT", 8000))
            svcs["web"] = ManagedService(
                name="web",
                cmd=[py, "-m", "uvicorn", "main:app", "--host", host, "--port", port],
                workdir=REPO_DIR,
                env_extra=shared_env,
                health_url=cfg.get("HEALTH_URL", f"http://127.0.0.1:{port}/api/health"),
                health_interval=cfg_int(cfg, "HEALTH_INTERVAL", 20),
                health_fail_limit=cfg_int(cfg, "HEALTH_FAIL_LIMIT", 3),
                startup_grace=cfg_int(cfg, "HEALTH_STARTUP_GRACE", 12),
                log_max_bytes=log_max,
            )

        # 3. Cloudflare Tunnel
        if cfg_bool(cfg, "TUNNEL_ENABLED", False):
            tcmd = cfg.get("TUNNEL_CMD", "").strip()
            if tcmd:
                svcs["tunnel"] = ManagedService(
                    name="tunnel",
                    cmd=split_cmd(tcmd),
                    workdir=REPO_DIR,
                    env_extra={},
                    log_max_bytes=log_max,
                )

        # 4. PoTaTO Discord Micro-Agent Bot (defaults to bot/bot.py inside this repo)
        if cfg_bool(cfg, "BOT_ENABLED", False):
            bcmd = cfg.get("BOT_CMD", "").strip()
            if bcmd:
                parsed_cmd = split_cmd(bcmd)
            elif (REPO_DIR / "bot" / "bot.py").exists():
                parsed_cmd = [py, str(REPO_DIR / "bot" / "bot.py")]
            else:
                parsed_cmd = []
            if parsed_cmd:
                bdir = Path(cfg.get("BOT_WORKDIR", "").strip() or str(REPO_DIR))
                if not bdir.exists():
                    bdir = REPO_DIR
                svcs["bot"] = ManagedService(
                    name="bot",
                    cmd=parsed_cmd,
                    workdir=bdir,
                    env_extra=shared_env,
                    log_max_bytes=log_max,
                )

        return svcs

    def ensure_sshd(self) -> None:
        if IS_WINDOWS or not cfg_bool(self.cfg, "ENSURE_SSHD", True):
            return
        if shutil.which("sshd") and not is_process_running_by_name("sshd"):
            try:
                subprocess.run(["sshd"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                self.log("[sshd] was not running — started sshd automatically")
            except Exception as exc:
                self.log(f"[sshd] failed to start: {exc}")

    def check_battery(self) -> None:
        bat = read_battery()
        self.battery = bat
        if not bat:
            return
        now = time.time()
        webhook = self.cfg.get("DISCORD_WEBHOOK_URL", "").strip()
        if not webhook or (now - self.last_bat_alert < 1800):
            return

        max_temp = cfg_float(self.cfg, "MAX_TEMP_C", 46.0)
        min_pct = cfg_int(self.cfg, "MIN_BATTERY_PCT", 15)
        temp = bat.get("temperature_c")
        pct = bat.get("percentage")
        status = str(bat.get("status", "")).upper()

        if temp is not None and temp >= max_temp:
            self.last_bat_alert = now
            self.log(f"[thermal] WARNING battery temp {temp}C >= {max_temp}C")
            send_discord_alert(webhook, "Thermal Warning", f"S22 Ultra battery temperature is **{temp}°C** (limit: {max_temp}°C). Battery: {pct}% ({status}).")
        elif pct is not None and pct <= min_pct and status == "DISCHARGING":
            self.last_bat_alert = now
            self.log(f"[battery] WARNING low battery {pct}% (DISCHARGING)")
            send_discord_alert(webhook, "Low Battery Warning", f"S22 Ultra is discharging at **{pct}%**! Check USB power cable.")

    def write_status(self) -> None:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": now_iso(),
            "watchdog_pid": os.getpid(),
            "watchdog_uptime_sec": round(time.time() - self.started_at, 1),
            "host": platform.node(),
            "is_termux": IS_TERMUX,
            "battery": self.battery,
            "system": read_system_metrics(),
            "services": {k: v.to_dict() for k, v in self.services.items()},
        }
        tmp = STATUS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, STATUS_FILE)

    def handle_commands(self) -> None:
        if not CMD_FILE.exists():
            return
        try:
            raw = CMD_FILE.read_text(encoding="utf-8")
            CMD_FILE.unlink(missing_ok=True)
            cmd = json.loads(raw)
        except Exception:
            return

        action = cmd.get("action", "")
        target = cmd.get("service", "")
        self.log(f"[ipc] received command: {action} {target}".strip())

        if action == "stop":
            self.running = False
        elif action == "restart":
            if target and target in self.services:
                self.services[target].stop(self.log)
                self.services[target].next_start_at = 0.0
                self.services[target].start(self.log)
            elif not target or target == "all":
                for svc in self.services.values():
                    svc.stop(self.log)
                    svc.next_start_at = 0.0
                    svc.start(self.log)
        elif action == "reload":
            self.cfg = load_config()
            new_svcs = self.build_services()
            for old_name in list(self.services.keys()):
                old_svc = self.services[old_name]
                new_svc = new_svcs.get(old_name)
                if (
                    new_svc is None
                    or new_svc.cmd != old_svc.cmd
                    or new_svc.env_extra != old_svc.env_extra
                    or new_svc.health_url != old_svc.health_url
                ):
                    old_svc.stop(self.log)
                    del self.services[old_name]
            for name, svc in new_svcs.items():
                if name not in self.services:
                    self.services[name] = svc
                    svc.start(self.log)

    def run(self) -> int:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        LOGS_DIR.mkdir(parents=True, exist_ok=True)

        # Single-instance lock check
        if PID_FILE.exists():
            try:
                old_pid = int(PID_FILE.read_text().strip())
                if old_pid != os.getpid() and is_pid_alive(old_pid):
                    sys.stderr.write(f"PoTaTO watchdog already running (pid={old_pid}).\n")
                    return 1
            except Exception:
                pass

        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        CMD_FILE.unlink(missing_ok=True)

        def _on_signal(signum, _frame):
            self.log(f"[watchdog] received signal {signum}, shutting down cleanly...")
            self.running = False

        signal.signal(signal.SIGTERM, _on_signal)
        signal.signal(signal.SIGINT, _on_signal)

        self.log(f"=== PoTaTO Watchdog started (pid={os.getpid()}, termux={IS_TERMUX}) ===")
        self.ensure_sshd()
        self.services = self.build_services()

        # Start LLM first and briefly wait for its health endpoint before starting bot/web
        if "llm" in self.services:
            llm_svc = self.services["llm"]
            llm_svc.start(self.log)
            if llm_svc.health_url:
                for _ in range(24):
                    if not self.running or llm_svc.proc is None or llm_svc.proc.poll() is not None:
                        break
                    ok, ms, _ = probe_http(llm_svc.health_url, timeout=1.5)
                    if ok:
                        llm_svc.last_health_ms = ms
                        llm_svc.last_note = f"healthy ({ms}ms)"
                        self.log(f"[llm] ready in {ms}ms")
                        break
                    time.sleep(0.5)

        for name, svc in self.services.items():
            if name == "llm":
                continue
            svc.start(self.log)

        self.write_status()
        self.last_status_write = time.time()

        webhook = self.cfg.get("DISCORD_WEBHOOK_URL", "").strip()
        if webhook:
            names = ", ".join(self.services.keys()) or "none"
            send_discord_alert(webhook, "Potato Node 01 Online", f"Watchdog started on `{platform.node()}`. Supervising: `{names}`.")

        try:
            while self.running:
                now = time.time()
                self.handle_commands()
                if not self.running:
                    break

                webhook = self.cfg.get("DISCORD_WEBHOOK_URL", "").strip()
                for svc in self.services.values():
                    svc.tick(self.log, webhook)

                if now - self.last_sshd_check >= 60:
                    self.last_sshd_check = now
                    self.ensure_sshd()

                if now - self.last_bat_check >= 60:
                    self.last_bat_check = now
                    self.check_battery()

                if now - self.last_status_write >= 4:
                    self.last_status_write = now
                    self.write_status()

                time.sleep(1.0)
        finally:
            self.log("[watchdog] stopping all managed services...")
            for svc in self.services.values():
                svc.stop(self.log)
            self.write_status()
            PID_FILE.unlink(missing_ok=True)
            self.log("=== PoTaTO Watchdog stopped ===")
        return 0


def print_status() -> int:
    pid = None
    alive = False
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text().strip())
            alive = is_pid_alive(pid)
        except Exception:
            pass

    print(c("1;36", "\n╔════════════════════════════════════════════════════════════╗"))
    print(c("1;36", "║") + c("1;37", "          PoTaTO Node 01 — Server Watchdog Status           ") + c("1;36", "║"))
    print(c("1;36", "╚════════════════════════════════════════════════════════════╝"))

    if not alive:
        print(f"  Watchdog : {c('1;31', 'STOPPED')}  (run: potato start)")
        if STATUS_FILE.exists():
            print(f"  Note     : showing last recorded snapshot ({STATUS_FILE.name})")
        else:
            print("")
            return 1

    data = json.loads(STATUS_FILE.read_text(encoding="utf-8")) if STATUS_FILE.exists() else {}
    if alive:
        up = fmt_duration(data.get("watchdog_uptime_sec"))
        print(f"  Watchdog : {c('1;32', 'ONLINE')} (pid={pid}, uptime={up})")

    sysm = data.get("system") or read_system_metrics()
    ram_str = (
        f"{sysm['ram_used_gb']}/{sysm['ram_total_gb']} GB ({sysm['ram_percent']}%)"
        if sysm.get("ram_total_gb") is not None
        else "n/a"
    )
    disk_str = f"{sysm['disk_free_gb']} GB free ({sysm['disk_percent']}% used)"
    print(f"  System   : RAM {ram_str}  |  Disk {disk_str}")

    procs = sysm.get("proc_count")
    if procs is not None:
        p_color = "1;32" if procs < 18 else ("1;33" if procs < 26 else "1;31")
        print(f"  Procs    : {c(p_color, str(procs))} active  (Android PPK default cap: 32)")

    bat = data.get("battery") or read_battery()
    if bat:
        pct = bat.get("percentage", "?")
        temp = bat.get("temperature_c", "?")
        st = bat.get("status", "?")
        print(f"  Battery  : {pct}% ({st})  |  Temp: {temp}°C")

    if sysm.get("sshd_running") is not None:
        ssh_lbl = c("1;32", "RUNNING") if sysm["sshd_running"] else c("1;31", "STOPPED")
        print(f"  SSH      : {ssh_lbl}")

    print("")
    print(c("1;90", f"  {'SERVICE':<10} {'STATE':<10} {'PID':<8} {'UPTIME':<10} {'RESTARTS':<9} {'INFO'}"))
    print(c("90", "  " + "-" * 64))
    svcs = data.get("services") or {}
    if not svcs:
        print("  (no managed services recorded)")
    for name, info in svcs.items():
        st = info.get("state", "UNKNOWN") if alive else "STOPPED"
        st_color = {"RUNNING": "1;32", "DEGRADED": "1;33", "BACKOFF": "1;33", "ERROR": "1;31"}.get(st, "90")
        pid_s = str(info.get("pid") or "--") if alive else "--"
        up_s = fmt_duration(info.get("uptime_sec")) if alive else "--"
        rst = str(info.get("restarts", 0))
        note = info.get("note", "")
        print(f"  {name:<10} {c(st_color, f'{st:<10}')} {pid_s:<8} {up_s:<10} {rst:<9} {note}")
    print("")
    return 0 if alive else 1


def print_doctor() -> int:
    cfg = load_config()
    print(c("1;36", "\n=== PoTaTO Headless Server Doctor ===\n"))

    def check(ok: bool, label: str, detail: str, warn: bool = False) -> None:
        badge = c("1;32", "[PASS]") if ok else (c("1;33", "[WARN]") if warn else c("1;31", "[FAIL]"))
        print(f"  {badge} {label:<26} {detail}")

    # 1. Config file
    check(CONFIG_FILE.exists(), "Local config.env", str(CONFIG_FILE) if CONFIG_FILE.exists() else "missing — run: ./ops/potato-ctl.sh install", warn=True)

    # 2. Watchdog running
    wd_pid = int(PID_FILE.read_text().strip()) if PID_FILE.exists() and PID_FILE.read_text().strip().isdigit() else None
    wd_ok = is_pid_alive(wd_pid)
    check(wd_ok, "Watchdog daemon", f"running (pid={wd_pid})" if wd_ok else "stopped — run: potato start")

    # 3. Local web health
    hurl = cfg.get("HEALTH_URL", "http://127.0.0.1:8000/api/health")
    hok, hms, hdetail = probe_http(hurl, timeout=3.0)
    check(hok, "FastAPI /api/health", f"{hdetail} in {hms}ms" if hok else f"unreachable ({hdetail})")

    # 4. Termux wake lock & boot
    if not IS_WINDOWS:
        wl = shutil.which("termux-wake-lock") is not None
        check(wl, "termux-wake-lock binary", "available" if wl else "not on Termux (skipped)", warn=True)

        boot_file = Path.home() / ".termux" / "boot" / "00-potato-boot.sh"
        check(boot_file.exists(), "Termux:Boot auto-start", str(boot_file) if boot_file.exists() else "not installed — run: potato install", warn=True)

        sshd_up = is_process_running_by_name("sshd")
        check(sshd_up, "SSH daemon (sshd)", "running" if sshd_up else "not running — start with: sshd", warn=True)

        procs = count_user_processes()
        if procs is not None:
            check(procs < 24, "Process count (PPK risk)", f"{procs} active (Android 12+ default phantom limit is 32)", warn=True)

    # 5. Tunnel
    cf_bin = shutil.which("cloudflared")
    t_en = cfg_bool(cfg, "TUNNEL_ENABLED", False)
    check(
        bool(cf_bin) and t_en,
        "Cloudflare Tunnel",
        "managed by watchdog" if (cf_bin and t_en) else ("cloudflared found, set TUNNEL_ENABLED=1 in ops/config.env" if cf_bin else "cloudflared not in PATH"),
        warn=True,
    )

    # 5b. Local LLM (Ollama / llama-server)
    llm_en = cfg_bool(cfg, "LLM_ENABLED", False)
    llm_hurl = cfg.get("LLM_HEALTH_URL", "http://127.0.0.1:11434/api/tags").strip()
    if llm_en:
        lok, lms, ldetail = probe_http(llm_hurl, timeout=2.5) if llm_hurl else (True, 0.0, "enabled")
        check(lok, "Local LLM (Ollama/llama)", f"ready ({lms}ms)" if lok else f"unreachable ({ldetail})", warn=True)
    else:
        has_ollama = shutil.which("ollama") is not None
        check(False, "Local LLM (Ollama/llama)", "disabled (set LLM_ENABLED=1 when ready)" + (" — ollama binary found" if has_ollama else ""), warn=True)

    # 5c. Discord Bot
    bot_en = cfg_bool(cfg, "BOT_ENABLED", False)
    has_tok = bool(cfg.get("DISCORD_BOT_TOKEN", "").strip())
    check(
        bot_en and has_tok,
        "Discord Micro-Agent Bot",
        "enabled & token configured" if (bot_en and has_tok) else ("set BOT_ENABLED=1 & DISCORD_BOT_TOKEN in ops/config.env"),
        warn=True,
    )

    # 6. Discord alerts
    has_hook = bool(cfg.get("DISCORD_WEBHOOK_URL", "").strip())
    check(has_hook, "Discord crash alerts", "configured" if has_hook else "optional — set DISCORD_WEBHOOK_URL in ops/config.env", warn=True)

    # 7. Disk & Battery
    sysm = read_system_metrics()
    check(sysm["disk_free_gb"] > 2.0, "Disk space", f"{sysm['disk_free_gb']} GB free / {sysm['disk_total_gb']} GB total")

    bat = read_battery()
    if bat:
        temp = bat.get("temperature_c")
        ok_bat = (temp is None or temp < 45) and (bat.get("percentage", 100) > 20)
        check(ok_bat, "Battery & Thermal", f"{bat.get('percentage')}% ({bat.get('status')}), {temp}°C", warn=True)

    print("\n  Tip for Samsung S22 Ultra random kills & reboots:")
    print("   1. Disable Samsung Device Care -> Auto Optimization -> Auto restart")
    print("   2. Set Termux & Termux:Boot battery to 'Unrestricted' (never sleeping)")
    print("   3. Disable Android Phantom Process Killer via Wireless ADB or USB:")
    print("      See ops/fix-samsung-adb.sh (Termux) or ops/fix-samsung-adb.ps1 (Windows)\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="PoTaTO self-healing server watchdog")
    parser.add_argument("--status", action="store_true", help="Display live watchdog & service status")
    parser.add_argument("--doctor", action="store_true", help="Run headless Termux/Samsung health checks")
    args = parser.parse_args()

    if args.status:
        return print_status()
    if args.doctor:
        return print_doctor()
    return PotatoWatchdog().run()


if __name__ == "__main__":
    raise SystemExit(main())
