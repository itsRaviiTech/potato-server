# PoTaTO Discord Micro-Agent (`bot/`)

A compact, non-blocking `discord.py` agent built specifically for your **Samsung S22 Ultra (Termux)** — zero `openai` or `numpy` dependencies required!

## Features
- **PoTaTO Ops from Discord (no SSH needed):** `!status`, `!logs`, `!restart`, `!update`, `!pings` (private recruiter messages), `!qr <url> [slug]`
- **Obsidian Second-Brain RAG:** Pure-Python Hybrid BM25 + char-trigram search across your `ObsidianVault` (`!note`, `!notes`, `!search`, and automatic retrieval in chat!)
- **Personal Assistant:** Persistent SQLite reminders (`!remind 30m <task>`, `!reminders`) & DuckDuckGo web search (`!web <query>`)
- **Works With OR Without a Local LLM:**
  1. Local **Ollama** (`127.0.0.1:11434/v1`) or **`llama-server`** (`127.0.0.1:8080/v1`)
  2. Optional **Gemini API** fallback (`GEMINI_API_KEY`)
  3. **Edge Mode** (all Ops, Obsidian RAG, reminders, and web search still work cleanly with zero LLM running!)

---

## Quick Setup on Termux

1. Pull the repo & edit your private config:
   ```bash
   potato update
   potato config
   ```
2. In `ops/config.env`, enable the bot and paste your **regenerated** Discord Bot Token:
   ```env
   BOT_ENABLED=1
   DISCORD_BOT_TOKEN="YOUR_NEW_TOKEN_HERE"
   BOT_ALLOWED_USERS=""
   ```
3. Reload the watchdog so it starts `bot/bot.py`:
   ```bash
   potato reload
   potato status
   ```
4. DM the bot `!myid` on Discord → copy your numeric User ID → paste it into `BOT_ALLOWED_USERS="123456789012345678"` in `ops/config.env` → run `potato restart bot`.

---

## Adding Ollama Later (Optional)

When you're ready to run a tiny local model on the S22 Ultra:
```bash
pkg install ollama
ollama pull qwen2.5:1.5b
```
Then in `potato config` (`ops/config.env`), just flip:
```env
LLM_ENABLED=1
LLM_CMD="ollama serve"
LLM_MODEL="qwen2.5:1.5b"
```
Run `potato reload` — the watchdog will supervise `ollama serve` (auto-restarting if OOM-killed), start it **before** `bot`, and automatically share it with **both** your Discord bot and **Mochi** on `runsonpotato.dev`!
