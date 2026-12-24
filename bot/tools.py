"""
PoTaTO Discord Micro-Agent Tools, SQLite Persistence & Compact LLM Router.
Zero extra pip dependencies — pure Python 3 stdlib.
Works smoothly with Ollama (11434), llama-server (8080), Gemini API, OR offline edge-mode.
"""

from __future__ import annotations

import datetime
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from bot.obsidian_rag import ObsidianVaultRAG

BOT_DIR = Path(__file__).resolve().parent
REPO_DIR = BOT_DIR.parent
OPS_DIR = REPO_DIR / "ops"
RUN_DIR = OPS_DIR / "run"
LOGS_DIR = OPS_DIR / "logs"
CONFIG_FILE = OPS_DIR / "config.env"
DB_PATH = REPO_DIR / "potato.db"

ALLOWED_LOG_NAMES = {"web", "tunnel", "llm", "bot", "watchdog", "boot"}
ALLOWED_SERVICES = {"web", "tunnel", "llm", "bot", "all"}


def load_ops_env() -> dict[str, str]:
    """Loads ops/config.env without clobbering already-set environment variables."""
    loaded: dict[str, str] = {}
    if CONFIG_FILE.exists():
        for raw in CONFIG_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            loaded[k] = v
            if k not in os.environ or not os.environ[k]:
                os.environ[k] = v
    return loaded


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_bot_db() -> None:
    conn = _db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bot_reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                text TEXT NOT NULL,
                due_ts REAL NOT NULL,
                created_at TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bot_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


# -------------------------------------------------------------
# 1. DURATION PARSER & SQLITE REMINDERS / HISTORY
# -------------------------------------------------------------
def parse_duration(spec: str) -> int | None:
    """Parses compact durations like '30s', '15m', '2h', '1h30m', '1d' into seconds."""
    s = spec.strip().lower()
    if not s:
        return None
    matches = re.findall(r"(\d+)\s*(d|h|m|s)", s)
    if not matches:
        return None
    # Ensure entire string was valid duration tokens
    rebuilt = "".join(f"{n}{u}" for n, u in matches)
    if re.sub(r"\s+", "", s) != rebuilt:
        return None
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    total = sum(int(n) * mult[u] for n, u in matches)
    return total if 5 <= total <= 30 * 86400 else None


def add_reminder(channel_id: str, user_id: str, delay_sec: int, text: str) -> dict:
    due_ts = time.time() + delay_sec
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn = _db()
    try:
        cur = conn.execute(
            "INSERT INTO bot_reminders (channel_id, user_id, text, due_ts, created_at, done) VALUES (?, ?, ?, ?, ?, 0)",
            (str(channel_id), str(user_id), text.strip()[:300], due_ts, now_iso),
        )
        conn.commit()
        return {"id": cur.lastrowid, "due_ts": due_ts, "text": text.strip()[:300]}
    finally:
        conn.close()


def list_reminders(user_id: str | None = None) -> list[dict]:
    conn = _db()
    try:
        if user_id:
            rows = conn.execute(
                "SELECT id, channel_id, user_id, text, due_ts FROM bot_reminders WHERE done = 0 AND user_id = ? ORDER BY due_ts ASC LIMIT 12",
                (str(user_id),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, channel_id, user_id, text, due_ts FROM bot_reminders WHERE done = 0 ORDER BY due_ts ASC LIMIT 12"
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def pop_due_reminders() -> list[dict]:
    now = time.time()
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT id, channel_id, user_id, text, due_ts FROM bot_reminders WHERE done = 0 AND due_ts <= ? ORDER BY due_ts ASC",
            (now,),
        ).fetchall()
        if rows:
            ids = [(r["id"],) for r in rows]
            conn.executemany("UPDATE bot_reminders SET done = 1 WHERE id = ?", ids)
            conn.commit()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def append_history(channel_id: str, role: str, content: str) -> None:
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn = _db()
    try:
        conn.execute(
            "INSERT INTO bot_history (channel_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (str(channel_id), role, content[:600], now_iso),
        )
        # Keep only the latest 16 messages per channel to keep DB tiny
        conn.execute(
            """
            DELETE FROM bot_history
            WHERE channel_id = ?
              AND id NOT IN (
                  SELECT id FROM bot_history WHERE channel_id = ? ORDER BY id DESC LIMIT 16
              )
            """,
            (str(channel_id), str(channel_id)),
        )
        conn.commit()
    finally:
        conn.close()


def get_history(channel_id: str, limit: int = 4) -> list[dict]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT role, content FROM bot_history WHERE channel_id = ? ORDER BY id DESC LIMIT ?",
            (str(channel_id), limit),
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    finally:
        conn.close()


def clear_history(channel_id: str) -> None:
    conn = _db()
    try:
        conn.execute("DELETE FROM bot_history WHERE channel_id = ?", (str(channel_id),))
        conn.commit()
    finally:
        conn.close()


# -------------------------------------------------------------
# 2. POTATO OPS TOOLS (NO SSH NEEDED!)
# -------------------------------------------------------------
def _fmt_dur(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "--"
    s = int(seconds)
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {sec}s"
    return f"{sec}s"


def tool_server_status() -> str:
    lines: list[str] = ["**PoTaTO Node 01 — Live Status**"]
    status_file = RUN_DIR / "status.json"

    if status_file.exists():
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            sysm = data.get("system") or {}
            bat = data.get("battery")
            up = _fmt_dur(data.get("watchdog_uptime_sec"))
            lines.append(f"• **Watchdog:** pid `{data.get('watchdog_pid')}` | uptime `{up}`")
            if sysm.get("ram_total_gb") is not None:
                lines.append(
                    f"• **System:** RAM `{sysm['ram_used_gb']}/{sysm['ram_total_gb']} GB ({sysm['ram_percent']}%)` | "
                    f"Disk `{sysm['disk_free_gb']} GB free`"
                )
            if sysm.get("proc_count") is not None:
                lines.append(f"• **Processes:** `{sysm['proc_count']}/32` (Android PPK cap)")
            if bat:
                lines.append(
                    f"• **Battery:** `{bat.get('percentage')}%` ({bat.get('status')}) | Temp: `{bat.get('temperature_c')}°C`"
                )
            svcs = data.get("services") or {}
            if svcs:
                svc_parts = []
                for name, info in svcs.items():
                    icon = "🟢" if info.get("state") == "RUNNING" else "🟡"
                    svc_parts.append(
                        f"{icon} `{name}`: {info.get('state')} (up {_fmt_dur(info.get('uptime_sec'))}, restarts {info.get('restarts', 0)}, {info.get('note', '')})"
                    )
                lines.append("\n".join(svc_parts))
            return "\n".join(lines)
        except Exception:
            pass

    # Fallback if watchdog isn't running yet: check Termux battery & local FastAPI
    if shutil.which("termux-battery-status"):
        try:
            res = subprocess.run(["termux-battery-status"], capture_output=True, text=True, timeout=4)
            b = json.loads(res.stdout)
            lines.append(f"• **Battery:** `{b.get('percentage')}%` ({b.get('status')}) | Temp: `{b.get('temperature')}°C`")
        except Exception:
            pass

    port = os.environ.get("WEB_PORT", "8000")
    try:
        t0 = time.perf_counter()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
            ms = round((time.perf_counter() - t0) * 1000, 1)
            lines.append(f"• **FastAPI Web:** 🟢 healthy (`HTTP {resp.status}` in `{ms}ms`)")
    except Exception as exc:
        lines.append(f"• **FastAPI Web:** 🔴 unreachable (`{str(exc)[:60]}`)")

    disk = shutil.disk_usage(REPO_DIR)
    lines.append(f"• **Disk Free:** `{round(disk.free / (1024**3), 1)} GB`")
    lines.append("• *(Watchdog `ops/run/status.json` not found — run `potato start` on Termux)*")
    return "\n".join(lines)


def tool_tail_logs(service: str = "web", lines: int = 20) -> str:
    svc = service.strip().lower()
    if svc not in ALLOWED_LOG_NAMES:
        return f"Unknown log `{svc}`. Allowed: `{', '.join(sorted(ALLOWED_LOG_NAMES))}`"
    lf = LOGS_DIR / f"{svc}.log"
    if not lf.exists():
        return f"Log file not found yet: `ops/logs/{svc}.log`"
    content = lf.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = "\n".join(content[-max(1, min(lines, 40)) :])[-1750:]
    return f"**Last {lines} lines of `{svc}.log`:**\n```\n{tail or '(empty)'}\n```"


def tool_restart_service(service: str = "web") -> str:
    svc = service.strip().lower()
    if svc not in ALLOWED_SERVICES:
        return f"Invalid service `{svc}`. Allowed: `{', '.join(sorted(ALLOWED_SERVICES))}`"
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    (RUN_DIR / "command.json").write_text(json.dumps({"action": "restart", "service": svc}), encoding="utf-8")
    return f"Sent graceful restart command for **`{svc}`** to PoTaTO Watchdog."


def tool_trigger_update() -> str:
    try:
        pull = subprocess.run(
            ["git", "-C", str(REPO_DIR), "pull", "--ff-only", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=25,
        )
        out = (pull.stdout + "\n" + pull.stderr).strip()
        if pull.returncode != 0:
            return f"❌ `git pull` failed:\n```\n{out[:1200]}\n```"

        chk = subprocess.run(
            [sys.executable, "-m", "py_compile", str(REPO_DIR / "main.py"), str(BOT_DIR / "bot.py")],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if chk.returncode != 0:
            return f"❌ Syntax check failed (did not restart):\n```\n{chk.stderr[:1200]}\n```"

        RUN_DIR.mkdir(parents=True, exist_ok=True)
        (RUN_DIR / "command.json").write_text(json.dumps({"action": "restart", "service": "web"}), encoding="utf-8")
        return f"✅ Updated from `origin/main` & triggered `web` reload!\n```\n{out[:900]}\n```"
    except Exception as exc:
        return f"❌ Update error: `{exc}`"


def tool_recruiter_pings(limit: int = 6) -> str:
    if not DB_PATH.exists():
        return "No `potato.db` found yet."
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT id, name, role, message, is_private, created_at FROM guestbook ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        if not rows:
            return "No guestbook notes or recruiter pings in `potato.db` yet."
        out = ["**Latest Guestbook & Private Recruiter Pings:**"]
        for r in rows:
            tag = "🔒 PRIVATE" if r["is_private"] else "💬 PUBLIC"
            role = f" ({r['role']})" if r["role"] else ""
            dt = str(r["created_at"])[:16].replace("T", " ")
            out.append(f"• `[{tag}]` **{r['name']}**{role} ({dt}): {r['message']}")
        return "\n".join(out)
    except sqlite3.OperationalError:
        return "Guestbook table not initialized yet (start `main.py` once)."
    finally:
        conn.close()


def tool_create_qr(url: str, title: str = "", slug: str = "") -> str:
    target = url.strip()
    if not target:
        return "Usage: `!qr <url> [custom-slug]`"
    if not re.match(r"^https?://", target, re.I):
        target = "https://" + target
    label = title.strip() or urllib.parse.urlparse(target).netloc or "Discord QR"

    port = os.environ.get("WEB_PORT", "8000")
    payload = json.dumps(
        {
            "title": label[:100],
            "mode": "dynamic",
            "target_data": target,
            "slug": slug.strip(),
            "style_config": {"dotType": "rounded", "dotColor1": "#10b981", "cornerColor": "#10b981", "bgColor": "#ffffff"},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/qrs",
        data=payload,
        headers={"Content-Type": "application/json", "Host": "qrgen.runsonpotato.dev", "X-Forwarded-Proto": "https"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return (
                f"✅ Created dynamic tracked QR **{data['title']}**\n"
                f"• Short link: {data['encoded_value']}\n"
                f"• Target: {data['target_data']}\n"
                f"• Manage/Download: https://qrgen.runsonpotato.dev/dashboard"
            )
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        return f"❌ QR API error ({exc.code}): `{detail}`"
    except Exception as exc:
        return f"❌ Could not reach local QRGen API: `{exc}`"


# -------------------------------------------------------------
# 3. LIGHTWEIGHT WEB SEARCH (DUCKDUCKGO — ZERO API KEY)
# -------------------------------------------------------------
def tool_web_search(query: str, max_results: int = 3) -> list[dict]:
    q = query.strip()
    if not q:
        return []
    results: list[dict] = []

    # 1. DuckDuckGo Instant Answer JSON API
    try:
        url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"}
        )
        req = urllib.request.Request(url, headers={"User-Agent": "potato-bot/2.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if data.get("AbstractText"):
            results.append(
                {
                    "title": data.get("Heading") or q,
                    "snippet": data["AbstractText"][:260],
                    "url": data.get("AbstractURL") or "",
                }
            )
        for topic in (data.get("RelatedTopics") or [])[:max_results]:
            if isinstance(topic, dict) and topic.get("Text"):
                results.append(
                    {
                        "title": topic["Text"].split(" - ")[0][:80],
                        "snippet": topic["Text"][:220],
                        "url": topic.get("FirstURL") or "",
                    }
                )
            if len(results) >= max_results:
                break
    except Exception:
        pass

    # 2. Fallback: DuckDuckGo HTML Lite
    if not results:
        try:
            url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q})
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; potato-bot/2.0)"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                page = resp.read().decode("utf-8", errors="replace")
            links = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
            snips = re.findall(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
            for idx, (href, raw_title) in enumerate(links[:max_results]):
                title = html.unescape(re.sub(r"<[^>]+>", "", raw_title)).strip()
                snip = html.unescape(re.sub(r"<[^>]+>", "", snips[idx])).strip() if idx < len(snips) else ""
                results.append({"title": title[:90], "snippet": snip[:220], "url": href})
        except Exception:
            pass

    return results[:max_results]


# -------------------------------------------------------------
# 4. COMPACT MICRO-AGENT ROUTER & MULTI-BACKEND LLM CLIENT
# -------------------------------------------------------------
_resolved_gemini_model: str | None = None


def _list_ollama_models(base_url: str) -> list[str]:
    try:
        root = re.sub(r"/v1/?$", "", base_url.rstrip("/"))
        req = urllib.request.Request(f"{root}/api/tags", headers={"User-Agent": "potato-bot/2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m["name"] for m in (data.get("models") or []) if isinstance(m, dict) and m.get("name")]
    except Exception:
        return []


def _gemini_version_key(name: str) -> tuple:
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", name.lower())
    major = int(m.group(1)) if m else 0
    minor = int(m.group(2)) if (m and m.group(2)) else 0
    is_stable = 1 if ("preview" not in name.lower() and "exp" not in name.lower()) else 0
    is_base_flash = 1 if name.lower().endswith("-flash") else 0
    return (major, minor, is_stable, is_base_flash, name)


def _discover_gemini_models(api_key: str) -> list[str]:
    """Queries Gemini ListModels and returns candidate Flash models sorted newest-first."""
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        req = urllib.request.Request(url, headers={"User-Agent": "potato-bot/2.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = []
        for m in data.get("models") or []:
            name = str(m.get("name", "")).replace("models/", "")
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods or "flash" not in name.lower():
                continue
            if any(bad in name.lower() for bad in ("audio", "tts", "image", "robotics", "computer-use", "live", "embedding")):
                continue
            cands.append(name)
        cands.sort(key=_gemini_version_key, reverse=True)
        return cands
    except Exception:
        return []


def _call_ollama_native(base_url: str, model: str, messages: list[dict]) -> str | None:
    """Uses Ollama's native /api/chat tuned for Snapdragon 8 Gen 1 (4 performance cores, compact ctx)."""
    root = re.sub(r"/v1/?$", "", base_url.rstrip("/"))
    endpoint = f"{root}/api/chat"
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "num_ctx": 1024,
                "num_predict": 160,
                "num_thread": 4,
                "temperature": 0.4,
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        text = ((data.get("message") or {}).get("content") or "").strip()
        return text or None


def _call_openai_compat(base_url: str, api_key: str, model: str, messages: list[dict]) -> str | None:
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "max_tokens": 220,
            "temperature": 0.4,
        }
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if choices:
            text = ((choices[0].get("message") or {}).get("content") or "").strip()
            if text:
                return text
    return None


def _call_gemini_once(api_key: str, model: str, system_prompt: str, history: list[dict], user_text: str) -> str | None:
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    contents = []
    for turn in history[-4:]:
        role = "model" if turn["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": turn["content"]}]})
    contents.append({"role": "user", "parts": [{"text": user_text}]})
    payload = json.dumps(
        {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.5, "maxOutputTokens": 800},
        }
    ).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or []
        if cands:
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if text:
                return text
    return None


def _call_gemini(api_key: str, model: str, system_prompt: str, history: list[dict], user_text: str) -> tuple[str | None, str]:
    global _resolved_gemini_model
    tried: list[str] = []
    first = _resolved_gemini_model or model

    # 1. Try cached/configured model first
    try:
        res = _call_gemini_once(api_key, first, system_prompt, history, user_text)
        if res:
            _resolved_gemini_model = first
            return res, first
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        tried.append(first)

    # 2. On 404, iterate newest discovered Flash models until one succeeds
    last_exc: Exception | None = None
    for cand in _discover_gemini_models(api_key)[:6]:
        if cand in tried:
            continue
        tried.append(cand)
        try:
            res = _call_gemini_once(api_key, cand, system_prompt, history, user_text)
            if res:
                _resolved_gemini_model = cand
                print(f"[gemini] auto-selected working model '{cand}' (skipped {tried[:-1]})", flush=True)
                return res, cand
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code != 404:
                raise
    if last_exc:
        raise last_exc
    return None, first


def tool_llm_diagnostics() -> str:
    llm_base = os.environ.get("LLM_BASE_URL", "").strip() or "http://127.0.0.1:11434/v1"
    llm_model = os.environ.get("LLM_MODEL", "qwen2.5:1.5b").strip()
    g_key = os.environ.get("GEMINI_API_KEY", "").strip()
    default_prefer = "gemini" if g_key else "local"
    prefer = os.environ.get("LLM_PREFER", "").strip().lower() or default_prefer
    models = _list_ollama_models(llm_base)
    gem_models = _discover_gemini_models(g_key)[:5] if g_key else []
    gem_model = _resolved_gemini_model or os.environ.get("GEMINI_MODEL", "").strip() or (gem_models[0] if gem_models else "auto")
    lines = [
        "**PoTaTO LLM Diagnostics:**",
        f"• Primary brain (`LLM_PREFER`): `{prefer}` *(switch live with `!brain gemini` or `!brain local`)*",
        f"• `LLM_BASE_URL`: `{llm_base}` (4-core S22 CPU mode, `num_ctx=1024`)",
        f"• `LLM_MODEL`: `{llm_model}` | Ollama installed: `{', '.join(models) if models else 'none'}`",
        f"• `GEMINI_API_KEY`: `{'configured (' + gem_model + ')' if g_key else 'not set'}`",
    ]
    if gem_models:
        lines.append(f"• Gemini Flash models on key: `{', '.join(gem_models)}`")
    return "\n".join(lines)


def run_agent_turn(
    user_text: str,
    channel_id: str,
    rag: ObsidianVaultRAG,
    is_owner: bool = False,
) -> tuple[str, list[str], str]:
    """
    2-stage compact micro-agent designed for tiny 1.5B-3B LLMs (<650 tokens context):
      Stage 1: Select only relevant tools (Obsidian RAG, Server Status, Web Search).
      Stage 2: Synthesize with local Ollama/llama-server -> Gemini -> offline Edge fallback.
    """
    low = user_text.lower().strip()
    tools_used: list[str] = []
    tool_ctx: list[str] = []
    edge_parts: list[str] = []

    wants_status = any(k in low for k in ["server status", "battery", "cpu", "ram", "temp", "uptime", "how is the potato", "how's the potato"])
    wants_web = any(low.startswith(p) for p in ("search ", "google ", "look up ", "lookup ", "web ")) or "search the web" in low
    wants_notes = any(k in low for k in ["my note", "my notes", "obsidian", "vault", "what did i write", "remember what i noted"])

    if wants_status:
        tools_used.append("server_status")
        st_txt = tool_server_status()
        tool_ctx.append(f"[SERVER_STATUS]\n{st_txt[:450]}")
        edge_parts.append(st_txt)

    if is_owner and (wants_notes or (not wants_status and not wants_web)):
        hits = rag.search(user_text, top_k=2)
        min_score = 0.08 if wants_notes else 0.22
        strong = [h for h in hits if h["score"] >= min_score]
        if strong:
            tools_used.append("obsidian_rag")
            ctx_lines = [f"- {h['path']}: {h['text'][:240]}" for h in strong]
            tool_ctx.append("[OBSIDIAN_NOTES]\n" + "\n".join(ctx_lines))
            edge_parts.append(
                "**From your Obsidian Vault:**\n"
                + "\n".join(f"• `{h['path']}` *(score {h['score']})*: {h['text'][:220]}" for h in strong)
            )

    if wants_web:
        q = re.sub(r"^(search the web for|search for|search|google|look up|lookup|web)\s+", "", user_text, flags=re.I).strip()
        web_hits = tool_web_search(q or user_text, max_results=3)
        if web_hits:
            tools_used.append("web_search")
            tool_ctx.append("[WEB_RESULTS]\n" + "\n".join(f"- {w['title']}: {w['snippet']}" for w in web_hits))
            edge_parts.append(
                "**Web Search Results:**\n"
                + "\n".join(f"• **{w['title']}** — {w['snippet']}" + (f" ({w['url']})" if w["url"] else "") for w in web_hits)
            )

    system_prompt = (
        "You are PoTaTO, Ravi's compact personal AI agent running on a Samsung S22 Ultra. "
        "Reply directly in 2-5 concise sentences. Ground answers strictly in any TOOL CONTEXT below; do not invent facts."
    )
    if tool_ctx:
        system_prompt += "\n\nTOOL CONTEXT:\n" + "\n\n".join(tool_ctx)

    history = get_history(channel_id, limit=4)

    # Multi-backend inference: defaults to fast Gemini if key is set (with local Ollama fallback), or switch via !brain
    reply: str | None = None
    brain = "edge-tools"
    errors: list[str] = []
    g_key = os.environ.get("GEMINI_API_KEY", "").strip()
    prefer = os.environ.get("LLM_PREFER", "").strip().lower() or ("gemini" if g_key else "local")
    order = ["gemini", "local"] if prefer == "gemini" else ["local", "gemini"]

    llm_base = os.environ.get("LLM_BASE_URL", "").strip()
    if not llm_base and os.environ.get("LLM_ENABLED", "").strip().lower() in ("1", "true", "yes"):
        llm_base = "http://127.0.0.1:11434/v1"
    llm_model = os.environ.get("LLM_MODEL", "qwen2.5:1.5b").strip()
    llm_key = os.environ.get("LLM_API_KEY", "potato").strip()
    g_model = os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview").strip()

    for backend in order:
        if reply:
            break
        if backend == "local" and llm_base:
            msgs = [{"role": "system", "content": system_prompt}] + history + [{"role": "user", "content": user_text}]
            chosen_model = llm_model
            avail = _list_ollama_models(llm_base)
            is_ollama = bool(avail) or ":11434" in llm_base
            if avail and chosen_model not in avail:
                pref = [m for m in avail if m.startswith(chosen_model)]
                chosen_model = pref[0] if pref else avail[0]
            try:
                if is_ollama:
                    try:
                        reply = _call_ollama_native(llm_base, chosen_model, msgs)
                    except urllib.error.HTTPError as oe:
                        if oe.code == 404:
                            reply = _call_openai_compat(llm_base, llm_key, chosen_model, msgs)
                        else:
                            raise
                else:
                    reply = _call_openai_compat(llm_base, llm_key, chosen_model, msgs)
                if reply:
                    brain = f"local:{chosen_model}"
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:160]
                err_msg = f"local HTTP {exc.code}: {detail}"
                errors.append(err_msg)
                print(f"[llm-err] {err_msg}", flush=True)
            except Exception as exc:
                err_msg = f"local: {exc}"
                errors.append(err_msg)
                print(f"[llm-err] {err_msg}", flush=True)
        elif backend == "gemini" and g_key:
            try:
                reply, used_model = _call_gemini(g_key, g_model, system_prompt, history, user_text)
                if reply:
                    brain = f"gemini:{used_model}"
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:160]
                err_msg = f"gemini HTTP {exc.code}: {detail}"
                errors.append(err_msg)
                print(f"[gemini-err] {err_msg}", flush=True)
            except Exception as exc:
                err_msg = f"gemini: {exc}"
                errors.append(err_msg)
                print(f"[gemini-err] {err_msg}", flush=True)

    # Try 3: Clean offline Edge-mode fallback (works with zero LLM running!)
    if not reply:
        if edge_parts:
            reply = "\n\n".join(edge_parts)
        else:
            err_note = f"\n-# debug: `{'; '.join(errors)[:220]}`" if errors else ""
            reply = (
                "🥔 **PoTaTO Edge Mode** *(no local Ollama/LLM responded)*.\n"
                "All tools still work! Try `!help`, `!llm`, `!status`, `!note <text>`, `!search <query>`, `!web <query>`, `!remind 15m <task>`, `!pings`, or `!qr <url>`."
                + err_note
            )

    append_history(channel_id, "user", user_text)
    append_history(channel_id, "assistant", reply)
    return reply, tools_used, brain
