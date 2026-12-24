#!/usr/bin/env python3
"""
PoTaTO Discord Micro-Agent Bot (bot/bot.py)
- Non-blocking async Discord bot tailored for Samsung S22 Ultra (Termux)
- Manages PoTaTO Ops (!status, !logs, !restart, !update, !pings, !qr)
- Obsidian Second-Brain Hybrid RAG (!note, !notes, !search, natural queries)
- SQLite Reminders (!remind, !reminders) & DuckDuckGo Web Search (!web)
- Compact <650-token Micro-Agent supporting Ollama, llama-server, Gemini, or Edge Mode
"""

from __future__ import annotations

import asyncio
import datetime
import os
import re
import sys
from pathlib import Path

# Ensure repo root is importable regardless of working directory
REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from bot.obsidian_rag import ObsidianVaultRAG
from bot.tools import (
    add_reminder,
    clear_history,
    init_bot_db,
    list_reminders,
    load_ops_env,
    parse_duration,
    pop_due_reminders,
    run_agent_turn,
    tool_create_qr,
    tool_llm_diagnostics,
    tool_recruiter_pings,
    tool_restart_service,
    tool_server_status,
    tool_tail_logs,
    tool_trigger_update,
    tool_web_search,
)

load_ops_env()

try:
    import discord
except ImportError:
    sys.stderr.write("Missing dependency: discord.py. Install with: pip install discord.py\n")
    raise SystemExit(1)

DISCORD_BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
if not DISCORD_BOT_TOKEN:
    sys.stderr.write(
        "ERROR: DISCORD_BOT_TOKEN is not set.\n"
        "Run `potato config` and set DISCORD_BOT_TOKEN=\"...\" in ops/config.env.\n"
    )
    raise SystemExit(1)

ALLOWED_USER_IDS: set[str] = {
    uid.strip()
    for uid in os.environ.get("BOT_ALLOWED_USERS", "").split(",")
    if uid.strip()
}

VAULT_DIR = os.environ.get("OBSIDIAN_VAULT_DIR", "~/storage/shared/Documents/ObsidianVault")
rag = ObsidianVaultRAG(VAULT_DIR)
init_bot_db()

intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents)
_reminder_task: asyncio.Task | None = None

HELP_TEXT = """🥔 **PoTaTO Micro-Agent — Commands**
*(Works in DMs or when `@mentioned` — all tools run even with no local LLM!)*

**Server Ops (Owner):**
• `!status` — Watchdog services, RAM/disk, battery/temp & PPK proc count
• `!logs [web|tunnel|llm|bot|watchdog]` — Last 20 lines of a log
• `!restart [web|tunnel|llm|bot|all]` — Graceful service restart
• `!update` — `git pull origin main` + syntax check + zero-downtime web reload
• `!pings` — Read latest Guestbook & private recruiter pings from SQLite
• `!qr <url> [slug]` — Create a dynamic tracked `/r/{slug}` QR link

**Obsidian Second-Brain (Owner):**
• `!note <text>` *(or `note: <text>`)* — Save tagged Markdown note to Inbox
• `!notes` — List recent notes in your Obsidian Vault
• `!search <query>` — Hybrid BM25+trigram search across your vault

**Assistant & Micro-Agent:**
• `!remind 30m <task>` — Set a persistent SQLite reminder (`15m`, `2h`, `1d`)
• `!reminders` — List active reminders
• `!web <query>` — Quick DuckDuckGo web search
• `!clear` — Clear channel chat memory
• `!myid` — Print your Discord User ID for `BOT_ALLOWED_USERS`
• *Or just chat naturally — asks Obsidian/status/web automatically & synthesizes with Ollama/Gemini!*"""


def is_owner(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return False
    return str(user_id) in ALLOWED_USER_IDS


def owner_required_msg(user_id: int) -> str:
    if not ALLOWED_USER_IDS:
        return (
            f"🔒 Owner allowlist is not configured yet.\n"
            f"Add `BOT_ALLOWED_USERS=\"{user_id}\"` to `ops/config.env` and run `potato restart bot`."
        )
    return "🔒 Owner-only command."


async def send_chunked(message: discord.Message, text: str) -> None:
    clean = (text or "").strip() or "(empty response)"
    chunks: list[str] = []
    while len(clean) > 1900:
        cut = clean.rfind("\n", 0, 1900)
        if cut < 400:
            cut = 1900
        chunks.append(clean[:cut])
        clean = clean[cut:].lstrip("\n")
    chunks.append(clean)
    for idx, part in enumerate(chunks):
        if idx == 0:
            await message.reply(part, mention_author=False)
        else:
            await message.channel.send(part)


async def _reminder_loop() -> None:
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            due = await asyncio.to_thread(pop_due_reminders)
            for item in due:
                ch = bot.get_channel(int(item["channel_id"]))
                if ch is None:
                    try:
                        ch = await bot.fetch_channel(int(item["channel_id"]))
                    except Exception:
                        ch = None
                if ch is not None:
                    await ch.send(f"⏰ <@{item['user_id']}> **Reminder:** {item['text']}")
        except Exception as exc:
            print(f"[reminder-loop] error: {exc}", flush=True)
        await asyncio.sleep(15)


@bot.event
async def on_ready() -> None:
    global _reminder_task
    n_chunks = await asyncio.to_thread(rag.sync_index)
    print(
        f"[PoTaTO Bot] Online as {bot.user} | Vault chunks indexed: {n_chunks} | "
        f"Owners configured: {len(ALLOWED_USER_IDS)}",
        flush=True,
    )
    if _reminder_task is None or _reminder_task.done():
        _reminder_task = asyncio.create_task(_reminder_loop())


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author == bot.user or message.author.bot or not message.content:
        return

    is_dm = isinstance(message.channel, discord.DMChannel)
    if not is_dm and (bot.user is None or not bot.user.mentioned_in(message)):
        return

    # Strip @mention cleanly regardless of nickname
    raw_text = re.sub(rf"<@!?{bot.user.id}>", "", message.content).strip() if bot.user else message.content.strip()
    if not raw_text:
        await send_chunked(message, "🥔 Ready! Send `!help` to see all commands.")
        return

    low = raw_text.lower()
    uid = message.author.id
    cid = str(message.channel.id)
    owner = is_owner(uid)

    # --- Public / utility commands ---
    if low in ("!help", "help", "!commands", "!list"):
        await send_chunked(message, HELP_TEXT)
        return

    if low == "!myid":
        status = "✅ You are in `BOT_ALLOWED_USERS`." if owner else "Add this to `BOT_ALLOWED_USERS` in `ops/config.env`."
        await send_chunked(message, f"Your Discord User ID: `{uid}`\n{status}")
        return

    if low in ("!status", "status", "battery"):
        out = await asyncio.to_thread(tool_server_status)
        await send_chunked(message, out)
        return

    if low == "!llm":
        out = await asyncio.to_thread(tool_llm_diagnostics)
        await send_chunked(message, out)
        return

    if low.startswith("!brain"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        mode = raw_text[6:].strip().lower()
        if mode not in ("local", "gemini"):
            cur = os.environ.get("LLM_PREFER", "local")
            await send_chunked(message, f"Current primary brain: `{cur}`.\nSwitch with `!brain gemini` (fast cloud) or `!brain local` (private S22 Ollama).")
            return
        os.environ["LLM_PREFER"] = mode
        await send_chunked(message, f"🧠 Switched primary brain to **`{mode}`** (with automatic fallback to the other!).")
        return

    if low == "!clear":
        await asyncio.to_thread(clear_history, cid)
        await send_chunked(message, "🧹 Cleared conversation memory for this channel.")
        return

    # --- Reminders ---
    if low.startswith("!remind "):
        rest = raw_text[8:].strip()
        parts = rest.split(None, 1)
        if len(parts) < 2:
            await send_chunked(message, "Usage: `!remind 30m check S22 temperature` (supports `s`, `m`, `h`, `d`)")
            return
        secs = parse_duration(parts[0])
        if secs is None:
            await send_chunked(message, f"Couldn't parse duration `{parts[0]}`. Try `15m`, `2h`, `1h30m`, or `1d`.")
            return
        rem = await asyncio.to_thread(add_reminder, cid, str(uid), secs, parts[1])
        due_unix = int(rem["due_ts"])
        await send_chunked(message, f"⏰ Reminder `#{rem['id']}` set for <t:{due_unix}:R> (<t:{due_unix}:t>): **{rem['text']}**")
        return

    if low in ("!reminders", "reminders"):
        items = await asyncio.to_thread(list_reminders, str(uid))
        if not items:
            await send_chunked(message, "No active reminders. Set one with `!remind 20m <task>`.")
            return
        lines = ["**Your Active Reminders:**"]
        for it in items:
            du = int(it["due_ts"])
            lines.append(f"• `#{it['id']}` <t:{du}:R> — {it['text']}")
        await send_chunked(message, "\n".join(lines))
        return

    # --- Web search ---
    if low.startswith("!web "):
        q = raw_text[5:].strip()
        async with message.channel.typing():
            hits = await asyncio.to_thread(tool_web_search, q, 3)
        if not hits:
            await send_chunked(message, f"No web results found for `{q}`.")
            return
        lines = [f"**Web Results for `{q}`:**"]
        for h in hits:
            url_part = f"\n  <{h['url']}>" if h.get("url") else ""
            lines.append(f"• **{h['title']}** — {h['snippet']}{url_part}")
        await send_chunked(message, "\n".join(lines))
        return

    # --- Owner-only Ops & Obsidian commands ---
    if low.startswith("!logs"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        svc = raw_text[5:].strip() or "web"
        out = await asyncio.to_thread(tool_tail_logs, svc, 20)
        await send_chunked(message, out)
        return

    if low.startswith("!restart"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        svc = raw_text[8:].strip() or "web"
        out = await asyncio.to_thread(tool_restart_service, svc)
        await send_chunked(message, out)
        return

    if low == "!update":
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        async with message.channel.typing():
            out = await asyncio.to_thread(tool_trigger_update)
        await send_chunked(message, out)
        return

    if low in ("!pings", "!guestbook"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        out = await asyncio.to_thread(tool_recruiter_pings, 6)
        await send_chunked(message, out)
        return

    if low.startswith("!qr"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        args = raw_text[3:].strip().split()
        if not args:
            await send_chunked(message, "Usage: `!qr https://example.com [optional-slug]`")
            return
        url = args[0]
        slug = args[1] if len(args) > 1 else ""
        out = await asyncio.to_thread(tool_create_qr, url, "", slug)
        await send_chunked(message, out)
        return

    if low.startswith("!note") or low.startswith("note:"):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        note_body = raw_text.split(":", 1)[1].strip() if low.startswith("note:") else raw_text[5:].strip()
        if not note_body:
            await send_chunked(message, "Usage: `!note Remember to check Evopoint RAG latency #work`")
            return
        try:
            rel_path = await asyncio.to_thread(rag.save_note, note_body, message.author.name)
            await send_chunked(message, f"📝 Saved to Obsidian Vault: `{rel_path}`")
        except Exception as exc:
            await send_chunked(message, f"❌ Failed to save note: `{exc}`")
        return

    if low == "!notes":
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        recent = await asyncio.to_thread(rag.list_recent_notes, 8)
        if not recent:
            await send_chunked(message, f"No Markdown notes found in `{rag.vault_dir}` yet.")
            return
        lines = [f"**Recent Obsidian Notes (`{rag.vault_dir.name}`):**"]
        for n in recent:
            lines.append(f"• `{n['path']}` *(updated {n['modified']})*")
        await send_chunked(message, "\n".join(lines))
        return

    if low.startswith("!search "):
        if not owner:
            await send_chunked(message, owner_required_msg(uid))
            return
        q = raw_text[8:].strip()
        hits = await asyncio.to_thread(rag.search, q, 3)
        if not hits:
            await send_chunked(message, f"No matching notes in `{rag.vault_dir}` for `{q}`.")
            return
        lines = [f"**Obsidian Search for `{q}`:**"]
        for h in hits:
            lines.append(f"• **`{h['path']}`** *(score {h['score']})*\n  > {h['text'][:240].replace(chr(10), ' ')}")
        await send_chunked(message, "\n".join(lines))
        return

    # Catch typos/unknown !commands instead of letting the LLM hallucinate what they do
    if low.startswith("!"):
        bad_cmd = raw_text.split()[0]
        await send_chunked(message, f"❓ Unknown command `{bad_cmd}`. Send `!help` or `!list` to see all available commands.")
        return

    # --- Micro-Agent Natural Language Turn (non-blocking thread) ---
    async with message.channel.typing():
        reply, tools_used, brain = await asyncio.to_thread(run_agent_turn, raw_text, cid, rag, owner)
    footer = f"\n-# brain: `{brain}`" + (f" · tools: `{', '.join(tools_used)}`" if tools_used else "")
    await send_chunked(message, reply + footer)


if __name__ == "__main__":
    bot.run(DISCORD_BOT_TOKEN)
