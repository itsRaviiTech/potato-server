from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
import asyncio
import collections
import datetime
import json
import math
import os
import re
import secrets
import sqlite3
import string
import time
import urllib.error
import urllib.request
import psutil

app = FastAPI(title="Potato Server")

app.mount("/fonts", StaticFiles(directory="fonts"), name="fonts")
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")
if os.path.isdir(os.path.join("sites", "rvis", "images")):
    app.mount("/images", StaticFiles(directory=os.path.join("sites", "rvis", "images")), name="rvis_images")
if os.path.isdir(os.path.join("sites", "rvis")):
    app.mount("/rvis", StaticFiles(directory=os.path.join("sites", "rvis"), html=True), name="rvis_site")
if os.path.isdir(os.path.join("sites", "rag")):
    app.mount("/rag", StaticFiles(directory=os.path.join("sites", "rag"), html=True), name="rag_site")
templates = Jinja2Templates(directory="templates")


# -------------------------------------------------------------
# FEATURED PROJECTS (shared between homepage & /api/projects)
# -------------------------------------------------------------
FEATURED_PROJECTS = [
    {
        "id": "mcp-tool-indexing",
        "code": "PRJ_01",
        "year": "2026",
        "filter": "ai",
        "category": "AI / Agentic Systems",
        "name": "Dynamic API Tool-Indexing & MCP Agentic Pipeline",
        "highlight": "Hybrid semantic + keyword retrieval",
        "architecture": "OpenAPI / Tool Specs → Incremental Indexer → Hybrid BM25 + Embedding Search → MCP Server → Local LLM (GB10)",
        "description": (
            "Incremental tool-indexing architecture that dynamically indexes and retrieves "
            "relevant API tools for LLM agents using hybrid semantic and keyword search, "
            "reducing prompt token overhead and improving tool-selection accuracy on local inference."
        ),
        "highlights": [
            "Dynamically retrieves only top-relevant API tools per prompt instead of stuffing entire tool schemas into context.",
            "Combines semantic embeddings (embeddinggemma) with lexical keyword matching for higher tool-call precision.",
            "Integrated with Model Context Protocol (MCP) servers and local llama3.2 inference on NVIDIA DGX Blackwell (GB10).",
        ],
        "stack": ["Python", "MCP", "Hybrid Vector Search", "Ollama", "llama3.2", "embeddinggemma", "NVIDIA GB10"],
        "url": "",
        "repo": "",
        "status": "R&D · Evopoint",
    },
    {
        "id": "potato-server",
        "code": "PRJ_02",
        "year": "2026",
        "filter": "infra",
        "category": "Edge AI / Infrastructure",
        "name": "PoTaTO — Self-Hosted Edge AI Server",
        "highlight": "S22 Ultra ARM server in production",
        "architecture": "Samsung S22 Ultra (Termux) → FastAPI + SQLite + SSE → Cloudflare Tunnel + Tailscale → GitHub Pages Failover",
        "description": (
            "Repurposed a broken-screen Samsung S22 Ultra (Snapdragon 8 Gen 1, 12GB RAM, 512GB) "
            "into a headless Linux/Termux server hosting web apps, real-time SSE telemetry, "
            "local llama.cpp bots, and zero-trust Tailscale + Cloudflare Tunnels with GitHub Pages failover."
        ),
        "highlights": [
            "Single FastAPI process routes runsonpotato.dev, rvis.runsonpotato.dev, rag.runsonpotato.dev, and qrgen.runsonpotato.dev via Host headers.",
            "Streams live ARM64 CPU/RAM telemetry over Server-Sent Events with Android /proc/stat fallback handling.",
            "Zero-trust remote ops over Tailscale and Cloudflare Tunnels plus automated static failover.",
        ],
        "stack": ["Linux / Termux", "FastAPI", "SQLite", "SSE", "llama.cpp", "Cloudflare Tunnels", "Tailscale"],
        "url": "https://runsonpotato.dev",
        "repo": "https://github.com/itsRaviiTech/potato-server",
        "status": "Live · Node 01",
    },
    {
        "id": "rag-system",
        "code": "PRJ_03",
        "year": "2026",
        "filter": "ai",
        "category": "AI / Retrieval",
        "name": "RAG From Scratch",
        "highlight": "End-to-end custom retrieval engine",
        "architecture": "PDF / TXT Upload → Page-Aware Chunker → 384D Embeddings → NumPy Cosine Store → Grounded Cited Answer",
        "description": (
            "Custom retrieval-augmented generation engine built from first principles with NumPy "
            "and FastAPI — page-aware chunking, dense embeddings, cosine similarity search, and "
            "source-cited answers."
        ),
        "highlights": [
            "Zero-framework vector retrieval implemented directly in NumPy to demystify RAG internals.",
            "Tracks exact source filename and page number metadata per chunk for verifiable citations.",
            "Exposed via FastAPI REST endpoints (/api/upload, /api/query) and hosted at rag.runsonpotato.dev.",
        ],
        "stack": ["Python", "NumPy", "FastAPI", "RAG", "Vector Search", "PyPDF"],
        "url": "https://rag.runsonpotato.dev",
        "local_url": "/rag/",
        "repo": "https://github.com/itsRaviiTech/rag-from-scratch",
        "status": "Live · Subdomain",
    },
    {
        "id": "rvis-validation",
        "code": "PRJ_04",
        "year": "2025 – 2026",
        "filter": "systems",
        "category": "Performance / Algorithms",
        "name": "Real-Time Data Validation & Inspection System (R-VIS)",
        "highlight": "2,700+ rows in <3s (~2,000x speedup)",
        "architecture": "Excel Upload → Row-2 Schema Parser → O(1) Dict + Levenshtein Engine → Chunked DOM Grid (50 rows/tick)",
        "description": (
            "Client-side validation and smart data imputation platform built for Universiti Malaysia "
            "Terengganu using Levenshtein Distance algorithms, O(1) typo dictionaries, and chunked DOM "
            "processing — cutting institutional validation across 70+ modules from 3 weeks to ~10 minutes."
        ),
        "highlights": [
            "Validated 2,747 rows × 30 columns in under 3 seconds without freezing the browser via 50-row chunked execution.",
            "Reduced UMT institutional validation across 70+ modules from ~2–3 weeks to ~10 minutes (~2,000× speedup).",
            "100% client-side processing with adaptive localStorage learning and tiered confidence scoring.",
        ],
        "stack": ["PHP (CodeIgniter 4)", "JavaScript", "Levenshtein Engine", "Data Imputation", "DataTables"],
        "url": "https://rvis.runsonpotato.dev",
        "local_url": "/rvis/",
        "repo": "https://github.com/itsRaviiTech/rvis-showcase",
        "status": "Live · Subdomain",
    },
    {
        "id": "iot-telemetry",
        "code": "PRJ_05",
        "year": "2025",
        "filter": "systems",
        "category": "IoT / Embedded",
        "name": "IoT Environmental Telemetry System",
        "highlight": "Real-time sensor-to-dashboard pipeline",
        "architecture": "Rain Gauge + Temp/Soil Sensors → Raspberry Pi Pico W (MicroPython) → Live Telemetry Stream → Dashboard",
        "description": (
            "End-to-end hardware-software telemetry pipeline capturing mechanical tipping-bucket "
            "rain gauge events, temperature, and soil moisture inputs and streaming live metrics "
            "to a remote monitoring dashboard."
        ),
        "highlights": [
            "Captures hardware interrupt pulses from a mechanical tipping-bucket rain gauge alongside analog environmental sensors.",
            "Written in MicroPython on Raspberry Pi Pico W for low-power continuous field operation.",
            "Streams structured real-time telemetry to a remote monitoring interface.",
        ],
        "stack": ["MicroPython", "Raspberry Pi Pico W", "Telemetry", "Embedded"],
        "url": "",
        "repo": "",
        "status": "Hardware Pipeline",
    },
    {
        "id": "silk-break",
        "code": "PRJ_06",
        "year": "2026",
        "filter": "systems",
        "category": "Game Dev / Canvas Engine",
        "name": "SILK//BREAK — ASCII Parkour & Combo Arena",
        "highlight": "60fps custom ASCII engine · 4 kits · Live SQLite leaderboard",
        "architecture": "Fixed-Grid ASCII Canvas Engine → Web Audio Dynamic Synth → Seeded Daily PRNG → FastAPI + SQLite Leaderboard",
        "description": (
            "Zero-dependency 60fps ASCII action-platformer fusing Silksong-style aerial pogo parkour "
            "with League-inspired Q/W/E/R champion kits, 4 dynamic arenas, Hades-style Heat modifiers, "
            "style-reactive procedural synth music, and live Daily & All-Time leaderboards."
        ),
        "highlights": [
            "4 distinct champions (Threadblade, Void Reaver, Railgunner, Shadow Weaver) with unique Q/W/E/R mechanics and strict-grid directional ASCII art.",
            "Dynamic real-time lighting on an animated ASCII wave backdrop, bouncing spark physics, moving/crumbling platforms, and tactical enemy AI.",
            "Deterministic Daily Challenge seeds, Heat score multipliers, and rate-limited SQLite leaderboards hosted on Potato Node 01.",
        ],
        "stack": ["HTML5 Canvas", "Vanilla JS", "Web Audio API", "FastAPI", "SQLite", "ASCII Art"],
        "url": "https://runsonpotato.dev/silkbreak/",
        "local_url": "/silkbreak/",
        "repo": "https://github.com/itsRaviiTech/potato-server",
        "status": "Live · Playable",
    },
]


# -------------------------------------------------------------
# SQLITE STORAGE (visits + guestbook / private recruiter notes)
# -------------------------------------------------------------
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "potato.db")
_active_streams = 0
_rate_limit_hits: dict[str, list[float]] = {}


def init_db():
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kv (
                key TEXT PRIMARY KEY,
                val INTEGER NOT NULL
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO kv (key, val) VALUES ('total_visits', 0)")
        conn.execute("INSERT OR IGNORE INTO kv (key, val) VALUES ('potato_watts', 42)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS guestbook (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT DEFAULT '',
                message TEXT NOT NULL,
                is_private INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS qr_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                mode TEXT NOT NULL DEFAULT 'dynamic',
                target_data TEXT NOT NULL,
                style_config TEXT NOT NULL DEFAULT '{}',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS qr_scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                qr_id INTEGER NOT NULL,
                scanned_at TEXT NOT NULL,
                os_name TEXT NOT NULL DEFAULT 'Other',
                country TEXT NOT NULL DEFAULT 'Unknown',
                FOREIGN KEY (qr_id) REFERENCES qr_codes(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS silkbreak_scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                handle TEXT NOT NULL,
                score INTEGER NOT NULL,
                wave INTEGER NOT NULL,
                peak_rank TEXT NOT NULL DEFAULT 'D',
                augments INTEGER NOT NULL DEFAULT 0,
                map_name TEXT NOT NULL DEFAULT 'LOOM',
                kit TEXT NOT NULL DEFAULT 'THREAD',
                created_at TEXT NOT NULL
            )
            """
        )
        # Safe additive migration for existing potato.db instances
        cols = {r[1] for r in conn.execute("PRAGMA table_info(silkbreak_scores)").fetchall()}
        if "map_name" not in cols:
            conn.execute("ALTER TABLE silkbreak_scores ADD COLUMN map_name TEXT NOT NULL DEFAULT 'LOOM'")
        if "kit" not in cols:
            conn.execute("ALTER TABLE silkbreak_scores ADD COLUMN kit TEXT NOT NULL DEFAULT 'THREAD'")
        if "heat" not in cols:
            conn.execute("ALTER TABLE silkbreak_scores ADD COLUMN heat INTEGER NOT NULL DEFAULT 0")
        if "daily_date" not in cols:
            conn.execute("ALTER TABLE silkbreak_scores ADD COLUMN daily_date TEXT NOT NULL DEFAULT ''")
        conn.commit()
    finally:
        conn.close()


init_db()


def bump_visits() -> int:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("UPDATE kv SET val = val + 1 WHERE key = 'total_visits'")
        conn.commit()
        row = conn.execute("SELECT val FROM kv WHERE key = 'total_visits'").fetchone()
        return int(row[0]) if row else 1
    finally:
        conn.close()


def get_visits() -> int:
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute("SELECT val FROM kv WHERE key = 'total_visits'").fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def get_watts() -> int:
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute("SELECT val FROM kv WHERE key = 'potato_watts'").fetchone()
        return int(row[0]) if row else 42
    finally:
        conn.close()


def bump_watts() -> int:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("UPDATE kv SET val = val + 1 WHERE key = 'potato_watts'")
        conn.commit()
        row = conn.execute("SELECT val FROM kv WHERE key = 'potato_watts'").fetchone()
        return int(row[0]) if row else 43
    finally:
        conn.close()


# -------------------------------------------------------------
# HYBRID RETRIEVAL ENGINE (BM25 + char-trigram cosine over Ravi's dossier)
# -------------------------------------------------------------
DOSSIER_CHUNKS = [
    {
        "id": "profile",
        "section": "Profile & Availability",
        "title": "Ravishanker Bahalu (Ravi) — AI/ML & Software Engineer",
        "text": (
            "Ravishanker Bahalu (Ravi) is an AI/ML Engineer and Software Engineer based in Puchong, Selangor, Malaysia "
            "(hometown Melaka). He is graduating in March 2027 with a B.Comp.Sc. (Hons) Software Engineering from "
            "Universiti Malaysia Terengganu (UMT) with a 3.51 CGPA (Dean's List), after earning a Diploma in IT "
            "(Game Development) from Politeknik METrO Kuala Lumpur with a 3.92 CGPA. He is available for full-time "
            "AI/ML Engineer and Software Engineer roles starting January 19, 2027. Email: ravibahalu@gmail.com."
        ),
    },
    {
        "id": "evopoint-ai",
        "section": "Experience · Evopoint Sdn Bhd",
        "title": "Agentic AI, MCP & Local LLM R&D (Aug 2026 – Jan 2027)",
        "text": (
            "As a Technology Trainee (Software & AI Engineering Intern) at Evopoint Sdn Bhd in Puchong, Selangor, "
            "Ravi engineered incremental API tool-indexing pipelines and agentic AI workflows in Python using local LLMs "
            "(llama3.2, embeddinggemma), hybrid vector retrieval (semantic + keyword search), Model Context Protocol (MCP) "
            "servers, Ollama, CUDA, and NVIDIA DGX Blackwell (GB10) hardware infrastructure. This reduced prompt token "
            "overhead and improved agent tool-selection accuracy."
        ),
    },
    {
        "id": "evopoint-enterprise",
        "section": "Experience · Evopoint Sdn Bhd",
        "title": "Enterprise Power Platform & Corporate AI Training",
        "text": (
            "At Evopoint Sdn Bhd, Ravi architected an internal HR Management System prototype (leave management, "
            "attendance tracking, payslip generation, administrative analytics) using Microsoft Power Apps Canvas Apps, "
            "Power Automate, SharePoint Lists, and Power Fx. He also designed and facilitated 4-week Microsoft 365 Copilot "
            "and Power Platform workshops for enterprise clients including Takaful Malaysia and S P Setia, and supported "
            "SAMENTA AI Fest 2026."
        ),
    },
    {
        "id": "univrse",
        "section": "Experience · Univrse Interactive",
        "title": "Multimedia Developer, Assistant PM & Company MVP (2023)",
        "text": (
            "At Univrse Interactive Sdn Bhd (Mar 2023 – Aug 2023), Ravi acted as sole developer to build, test, and deploy "
            "a custom VR application within a strict 5-day sprint for FELDA Hari Peneroka 2023, experienced by the Prime "
            "Minister of Malaysia and broadcast nationally on TV3. He led 3 months of deep crash-log root cause analysis "
            "to stabilize a flagship mobile app, engineered Firebase auth pipelines, managed sprint UAT, and was awarded "
            "'Company MVP'."
        ),
    },
    {
        "id": "hezmedia-freelance",
        "section": "Experience · Hezmedia & Freelance",
        "title": "Backend Security, ESTCON 2022 & Contracted VR/UI",
        "text": (
            "As a Game Developer Intern at Hezmedia Interactive (Oct 2022 – Mar 2023), Ravi engineered backend logic and "
            "secure authentication flows and deployed a custom VR showcase on-site in Kuching, Sarawak for ESTCON 2022. "
            "As a freelance developer and UI/UX illustrator (2023–present), he delivered a contracted interactive VR "
            "installation for MBMB during Karnival ICT MBMB 2024."
        ),
    },
    {
        "id": "potato-infra",
        "section": "Infrastructure · PoTaTO",
        "title": "Self-Hosted S22 Ultra Linux Edge Server (runsonpotato.dev)",
        "text": (
            "PoTaTO (Portable Tachyon Terminal Outlet) is Ravi's self-hosted ARM64 edge server built on a broken-screen "
            "Samsung Galaxy S22 Ultra (Snapdragon 8 Gen 1, 12GB RAM, 512GB UFS) running headless Linux via Termux. "
            "It serves runsonpotato.dev, rvis.runsonpotato.dev, rag.runsonpotato.dev, and qrgen.runsonpotato.dev through FastAPI, SQLite, "
            "Server-Sent Events telemetry, local llama.cpp experiments, Tailscale, Cloudflare Tunnels, and GitHub Pages failover."
        ),
    },
    {
        "id": "rvis-project",
        "section": "Project · R-VIS (FYP)",
        "title": "Real-Time Data Validation & Inspection System (~2,000x Speedup)",
        "text": (
            "R-VIS is a client-side AI data validation and smart imputation platform built for Universiti Malaysia "
            "Terengganu (PHP CodeIgniter 4, JavaScript). Using Levenshtein Distance fuzzy matching, O(1) typo dictionaries, "
            "confidence scoring, localStorage learning, and 50-row chunked DOM execution, it validates 2,747 rows x 30 columns "
            "in under 3 seconds—cutting validation across 70+ modules from 3 weeks to ~10 minutes (~2,000x speedup) with 100% "
            "client-side privacy."
        ),
    },
    {
        "id": "rag-iot",
        "section": "Projects · RAG & IoT",
        "title": "RAG From Scratch & Raspberry Pi Pico W Telemetry",
        "text": (
            "RAG From Scratch (rag.runsonpotato.dev) is a custom document retrieval engine written in Python, NumPy, and "
            "FastAPI with page-aware PDF/text chunking, 384D embeddings, cosine-similarity search, and source citations. "
            "Ravi also built an IoT Environmental Telemetry System with MicroPython and Raspberry Pi Pico W streaming "
            "rain gauge, temperature, and soil moisture sensor events live to a monitoring dashboard."
        ),
    },
    {
        "id": "skills",
        "section": "Technical Skills",
        "title": "AI/ML, Languages, Edge Linux & Enterprise Stack",
        "text": (
            "Core technical skills: Python, Model Context Protocol (MCP), RAG, Hybrid Vector Search, Incremental Tool Indexing, "
            "Ollama, llama.cpp, llama3.2, embeddinggemma, CUDA, NVIDIA DGX Blackwell (GB10), FastAPI, Java, JavaScript, "
            "PHP (CodeIgniter 4), C#, C++ (Unity), Dart/Flutter, SQL (MySQL, PostgreSQL), Linux/Unix/Termux, Cloudflare "
            "Tunnels, Tailscale, Git, Firebase, MicroPython, and Microsoft Power Platform."
        ),
    },
]

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "for", "of", "and",
    "or", "with", "what", "who", "how", "when", "where", "does", "did", "do", "tell", "me",
    "about", "his", "he", "ravi", "ravishanker", "can", "you", "your", "have", "has",
}


def _tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9\+\.#]+", text.lower()) if len(w) > 1 and w not in _STOPWORDS]


def _trigrams(text: str) -> collections.Counter:
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) < 3:
        return collections.Counter([cleaned]) if cleaned else collections.Counter()
    return collections.Counter(cleaned[i : i + 3] for i in range(len(cleaned) - 2))


_DOC_TOKENS = [_tokenize(c["title"] + " " + c["text"] + " " + c["section"]) for c in DOSSIER_CHUNKS]
_DOC_TRIGRAMS = [_trigrams(c["title"] + " " + c["text"]) for c in DOSSIER_CHUNKS]
_DOC_NORM = [math.sqrt(sum(v * v for v in tg.values())) or 1.0 for tg in _DOC_TRIGRAMS]
_AVG_DL = sum(len(t) for t in _DOC_TOKENS) / max(1, len(_DOC_TOKENS))
_DF: dict[str, int] = collections.Counter()
for _toks in _DOC_TOKENS:
    for _t in set(_toks):
        _DF[_t] += 1


def hybrid_retrieve(query: str, top_k: int = 3) -> list[dict]:
    q_tokens = _tokenize(query)
    q_tg = _trigrams(query)
    q_norm = math.sqrt(sum(v * v for v in q_tg.values())) or 1.0
    n_docs = len(DOSSIER_CHUNKS)

    scored = []
    for idx, chunk in enumerate(DOSSIER_CHUNKS):
        # 1. BM25 lexical score
        tf = collections.Counter(_DOC_TOKENS[idx])
        dl = len(_DOC_TOKENS[idx]) or 1
        bm25 = 0.0
        for t in q_tokens:
            if t in tf:
                idf = math.log(1 + (n_docs - _DF[t] + 0.5) / (_DF[t] + 0.5))
                k1, b = 1.5, 0.75
                bm25 += idf * (tf[t] * (k1 + 1)) / (tf[t] + k1 * (1 - b + b * dl / _AVG_DL))

        # 2. Character trigram cosine similarity (fuzzy semantic proxy)
        dot = sum(v * _DOC_TRIGRAMS[idx].get(k, 0) for k, v in q_tg.items())
        cosine = dot / (q_norm * _DOC_NORM[idx])

        # Normalize & blend (0.65 BM25 + 0.35 cosine)
        bm25_norm = 1.0 - math.exp(-bm25 / 3.5) if bm25 > 0 else 0.0
        combined = round(0.65 * bm25_norm + 0.35 * cosine, 4)
        scored.append((combined, round(bm25_norm, 3), round(cosine, 3), chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "id": c["id"],
            "section": c["section"],
            "title": c["title"],
            "text": c["text"],
            "score": round(s, 3),
            "bm25": b,
            "cosine": cos,
        }
        for s, b, cos, c in scored[:top_k]
    ]


# -------------------------------------------------------------
# STATS HELPERS (Android/Termux blocks /proc/stat)
# -------------------------------------------------------------
NCPU = os.cpu_count() or 8
_system_cpu_ok = True


def cpu_percent_safe():
    global _system_cpu_ok
    if _system_cpu_ok:
        try:
            return psutil.cpu_percent(interval=None)
        except (PermissionError, OSError):
            _system_cpu_ok = False

    total = 0.0
    for p in psutil.process_iter():
        try:
            total += p.cpu_percent(interval=None)
        except (psutil.Error, OSError):
            continue
    return round(min(100.0, total / NCPU), 1)


def uptime_hours():
    try:
        return round(time.clock_gettime(time.CLOCK_BOOTTIME) / 3600, 1)
    except Exception:
        try:
            return round((time.time() - psutil.boot_time()) / 3600, 1)
        except Exception:
            return 0.0


def read_stats():
    try:
        ram = psutil.virtual_memory()
        total_b, used_b = ram.total, ram.total - ram.available
    except (PermissionError, OSError):
        total_b, used_b = 12 * 1024**3, 0

    return {
        "cpu_percent": cpu_percent_safe(),
        "ram_used_gb": round(used_b / (1024**3), 2),
        "ram_total_gb": round(total_b / (1024**3), 2),
        "ram_percent": round(used_b / total_b * 100, 1),
        "uptime_hours": uptime_hours(),
        "active_visitors": max(1, _active_streams),
        "total_visits": get_visits(),
        "potato_watts": get_watts(),
    }


# -------------------------------------------------------------
# 1. HOST-BASED SUBDOMAIN ROUTING & HOMEPAGE
# -------------------------------------------------------------
SUBDOMAIN_SITES = {
    "rvis": os.path.join("sites", "rvis", "index.html"),
    "rag": os.path.join("sites", "rag", "index.html"),
    "qrgen": os.path.join("sites", "qrgen", "index.html"),
    "silkbreak": os.path.join("sites", "silkbreak", "index.html"),
}


def get_request_host(request: Request) -> str:
    raw = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return raw.split(",")[0].strip().split(":")[0].lower()


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    host = get_request_host(request)

    for sub, html_path in SUBDOMAIN_SITES.items():
        if host.startswith(f"{sub}.") and os.path.isfile(html_path):
            return FileResponse(html_path)

    bump_visits()
    is_local = host in ("127.0.0.1", "localhost") or host.endswith(".localhost")
    projects_for_view = [
        {
            **p,
            "live_url": p.get("local_url") if (is_local and p.get("local_url")) else p.get("url", ""),
        }
        for p in FEATURED_PROJECTS
    ]

    context = {
        "request": request,
        "server_name": "Potato Node 01 (Samsung S22 Ultra)",
        "featured_projects": projects_for_view,
        "has_resume": os.path.isfile(os.path.join("static", "resume.pdf")),
        **read_stats(),
    }
    return templates.TemplateResponse(request=request, name="index.html", context=context)


# -------------------------------------------------------------
# 2. LIVE TELEMETRY, SSE STREAM & BENCHMARK ENDPOINTS
# -------------------------------------------------------------
@app.get("/api/stats")
async def stats():
    return read_stats()


@app.get("/api/stream")
async def stats_stream(request: Request):
    async def event_generator():
        global _active_streams
        _active_streams += 1
        try:
            while True:
                if await request.is_disconnected():
                    break
                payload = json.dumps(read_stats())
                yield f"data: {payload}\n\n"
                await asyncio.sleep(2.0)
        finally:
            _active_streams = max(0, _active_streams - 1)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/ping")
async def ping():
    return {
        "pong": True,
        "node": "s22-ultra-node-01",
        "server_time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


@app.post("/api/kudos")
async def give_potato_watt(request: Request):
    ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    key = f"kudos:{ip}"
    now = time.time()
    recent = [t for t in _rate_limit_hits.get(key, []) if now - t < 15]
    if len(recent) >= 12:
        raise HTTPException(status_code=429, detail="Whoa! The S22 Ultra is overheating—give it a few seconds.")
    recent.append(now)
    _rate_limit_hits[key] = recent
    return {"ok": True, "potato_watts": bump_watts()}


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


@app.post("/api/bench")
async def run_server_benchmark():
    """Runs a real server-side fuzzy-match + vector dot-product micro-benchmark on the host CPU."""
    pairs = [
        ("comuter scence", "computer science"),
        ("software enginering", "software engineering"),
        ("artifical inteligence", "artificial intelligence"),
        ("universiti malysia terenganu", "universiti malaysia terengganu"),
    ]
    iterations = 150
    t0 = time.perf_counter()
    edits = 0
    for _ in range(iterations):
        for a, b in pairs:
            edits += _levenshtein(a, b)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    ops = iterations * len(pairs)
    return {
        "node": "s22-ultra-node-01",
        "cpu_cores": NCPU,
        "ops": ops,
        "elapsed_ms": round(elapsed_ms, 2),
        "ops_per_sec": int(ops / max(elapsed_ms / 1000, 1e-6)),
        "checksum": edits,
    }


@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "node": "s22-ultra-junkbox",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


@app.get("/api/projects")
async def list_projects():
    return [{k: v for k, v in p.items() if k != "local_url"} for p in FEATURED_PROJECTS]


_GITHUB_USER = "itsRaviiTech"
_github_cache: dict = {"ts": 0.0, "data": None}


def _fetch_github_data() -> dict:
    headers = {"User-Agent": "runsonpotato-server/3.0", "Accept": "application/json"}
    repos_count = None
    stars_count = None
    total_contribs = None
    contributions: list[dict] = []

    try:
        req = urllib.request.Request(
            f"https://api.github.com/users/{_GITHUB_USER}/repos?per_page=100",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            repos = json.loads(resp.read().decode("utf-8"))
            own = [r for r in repos if isinstance(r, dict) and not r.get("fork")]
            repos_count = len(own)
            stars_count = sum(int(r.get("stargazers_count") or 0) for r in own)
    except Exception:
        pass

    # Primary contributions source: jogruber v4 API
    try:
        req = urllib.request.Request(
            f"https://github-contributions-api.jogruber.de/v4/{_GITHUB_USER}?y=last",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            cdata = json.loads(resp.read().decode("utf-8"))
            contributions = cdata.get("contributions") or []
            tot_obj = cdata.get("total") or {}
            if isinstance(tot_obj, dict) and tot_obj:
                total_contribs = sum(int(v or 0) for v in tot_obj.values())
    except Exception:
        pass

    # Fallback source: scrape GitHub's own public contributions calendar HTML
    if not contributions:
        try:
            req = urllib.request.Request(
                f"https://github.com/users/{_GITHUB_USER}/contributions",
                headers={"User-Agent": "Mozilla/5.0 (compatible; runsonpotato-server/3.0)"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            m_tot = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", html, re.I)
            if m_tot:
                total_contribs = int(m_tot.group(1).replace(",", ""))
            days = []
            for m in re.finditer(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="([0-4])"', html):
                days.append({"date": m.group(1), "level": int(m.group(2)), "count": None})
            days.sort(key=lambda d: d["date"])
            contributions = days
        except Exception:
            pass

    return {
        "user": _GITHUB_USER,
        "public_repos": repos_count,
        "stars": stars_count,
        "total_contributions": total_contribs,
        "contributions": contributions,
    }


@app.get("/api/github")
async def github_stats():
    now = time.time()
    cached = _github_cache.get("data")
    if cached and (now - _github_cache["ts"] < 900) and cached.get("contributions"):
        return cached
    fresh = await asyncio.to_thread(_fetch_github_data)
    if fresh.get("contributions"):
        _github_cache["ts"] = now
        _github_cache["data"] = fresh
        return fresh
    if cached:
        return cached
    return fresh


# -------------------------------------------------------------
# 3. LIVE HYBRID SEARCH + MOCHI MINI-AGENT (RAG + TOOL CALLING)
# -------------------------------------------------------------
class AskRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=240)


class ChatTurn(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1, max_length=2500)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=400)
    history: list[ChatTurn] = Field(default_factory=list)


_mochi_resolved_gemini: str | None = None


def _detect_llm_backend() -> dict:
    local_url = os.environ.get("LOCAL_LLM_URL", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    prefer = os.environ.get("LLM_PREFER", "").strip().lower() or ("gemini" if gemini_key else "local")
    local_cfg = {
        "provider": "local-llm",
        "model": os.environ.get("LOCAL_LLM_MODEL", "qwen-local"),
        "url": local_url,
    } if local_url else None
    gemini_cfg = {
        "provider": "gemini",
        "model": _mochi_resolved_gemini or os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview"),
        "key": gemini_key,
    } if gemini_key else None

    if prefer == "gemini" and gemini_cfg:
        return gemini_cfg
    if local_cfg:
        return local_cfg
    if gemini_cfg:
        return gemini_cfg
    return {"provider": "edge-rag", "model": "hybrid-bm25-cosine", "url": ""}


def _call_local_llm(url: str, model: str, messages: list[dict]) -> str | None:
    """Calls an OpenAI-compatible local llama.cpp / Ollama /v1/chat/completions endpoint."""
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": 220,
        }
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    api_key = os.environ.get("LOCAL_LLM_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=18) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            text = (msg.get("content") or "").strip()
            if text:
                return text
        if isinstance(data.get("message"), dict) and data["message"].get("content"):
            return str(data["message"]["content"]).strip()
    return None


def _mochi_gemini_ver_key(name: str) -> tuple:
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", name.lower())
    major = int(m.group(1)) if m else 0
    minor = int(m.group(2)) if (m and m.group(2)) else 0
    is_stable = 1 if ("preview" not in name.lower() and "exp" not in name.lower()) else 0
    is_base = 1 if name.lower().endswith("-flash") else 0
    return (major, minor, is_stable, is_base, name)


def _discover_mochi_gemini_models(api_key: str) -> list[str]:
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
            headers={"User-Agent": "potato-mochi/3.0"},
        )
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
        cands.sort(key=_mochi_gemini_ver_key, reverse=True)
        return cands
    except Exception:
        return []


def _call_gemini(api_key: str, model: str, system_text: str, history: list[dict], user_text: str) -> str | None:
    """Calls Gemini generateContent REST API using stdlib urllib with newest-first auto-404 fallback."""
    global _mochi_resolved_gemini
    active = _mochi_resolved_gemini or model

    def _once(mname: str) -> str | None:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{mname}:generateContent?key={api_key}"
        contents = []
        for turn in history[-4:]:
            role = "model" if turn["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": turn["content"]}]})
        contents.append({"role": "user", "parts": [{"text": user_text}]})
        payload = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": system_text}]},
                "contents": contents,
                "generationConfig": {"temperature": 0.65, "maxOutputTokens": 600},
            }
        ).encode("utf-8")
        req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            cands = data.get("candidates") or []
            if cands:
                parts = ((cands[0].get("content") or {}).get("parts")) or []
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if text:
                    return text
        return None

    tried = [active]
    try:
        res = _once(active)
        if res:
            _mochi_resolved_gemini = active
            return res
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise

    for cand in _discover_mochi_gemini_models(api_key)[:6]:
        if cand in tried:
            continue
        tried.append(cand)
        try:
            res = _once(cand)
            if res:
                _mochi_resolved_gemini = cand
                return res
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
    return None


def _tool_recent_guestbook() -> list[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT name, role, message FROM guestbook WHERE is_private = 0 ORDER BY id DESC LIMIT 3"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _run_mochi_tools(message: str, history: list[dict]) -> tuple[list[str], dict, list[dict]]:
    """Lightweight agentic tool router: selects only relevant tools & top RAG chunks (<700 tokens)."""
    low = message.lower().strip()
    tools_used: list[str] = []
    tool_outputs: dict = {}
    citations: list[dict] = []

    is_greeting = bool(
        re.fullmatch(
            r"(hi|hey|hello|yo|sup|meow|psps|pspsps|good\s+(morning|afternoon|evening)|how\s+are\s+you|who\s+are\s+you|what\s+are\s+you)[\!\?\.\s]*",
            low,
        )
    )
    wants_stats = any(k in low for k in ["cpu", "ram", "memory", "uptime", "how's the potato", "how is the potato", "server doing", "server status", "health", "watts", "online", "visitors", "temp", "alive"])
    wants_bench = any(k in low for k in ["benchmark", "bench", "speed test", "how fast is the phone", "test cpu"])
    wants_guestbook = any(k in low for k in ["guestbook", "recent notes", "visitor notes", "who visited"])
    wants_projects = any(k in low for k in ["list projects", "all projects", "what projects", "show projects", "what has ravi built", "portfolio projects"])

    # Follow-up expansion: if user asks "tell me more" / "explain that", borrow last user turn for retrieval
    retrieval_query = message
    if len(_tokenize(message)) <= 2 and history and not (is_greeting or wants_stats or wants_bench):
        prev_users = [h["content"] for h in history if h["role"] == "user"]
        if prev_users:
            retrieval_query = f"{prev_users[-1]} {message}"

    if wants_stats:
        tools_used.append("get_server_stats")
        tool_outputs["server_stats"] = read_stats()

    if wants_bench:
        tools_used.append("run_cpu_benchmark")
        pairs = [("comuter scence", "computer science"), ("software enginering", "software engineering")]
        t0 = time.perf_counter()
        for _ in range(150):
            for a, b in pairs:
                _levenshtein(a, b)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        tool_outputs["benchmark"] = {
            "ops": 300,
            "elapsed_ms": ms,
            "ops_per_sec": int(300 / max(ms / 1000, 1e-6)),
            "cores": NCPU,
        }

    if wants_guestbook:
        tools_used.append("read_guestbook")
        tool_outputs["guestbook"] = _tool_recent_guestbook()

    if wants_projects:
        tools_used.append("list_projects")
        tool_outputs["projects"] = [
            {"name": p["name"], "highlight": p["highlight"], "url": p.get("url") or ""}
            for p in FEATURED_PROJECTS
        ]

    # Always run hybrid RAG unless it's a pure greeting or pure live-stats/bench command
    should_rag = (not is_greeting) and (
        not tools_used
        or any(k in low for k in ["ravi", "evopoint", "r-vis", "rvis", "rag", "mcp", "ai", "ml", "hire", "cgpa", "umt", "skill", "experience", "univrse", "hezmedia", "gb10", "llm", "project", "contact", "available", "potato", "s22"])
    )
    if should_rag:
        matches = hybrid_retrieve(retrieval_query, top_k=3)
        if matches and matches[0]["score"] >= 0.04:
            tools_used.append("search_ravi_dossier")
            citations = [m for m in matches if m["score"] >= 0.04][:3]
            tool_outputs["rag_chunks"] = [
                {"section": c["section"], "title": c["title"], "text": c["text"], "score": c["score"]}
                for c in citations[:2]
            ]

    return tools_used, tool_outputs, citations


def _edge_buddy_reply(message: str, tools_used: list[str], tool_outputs: dict, citations: list[dict]) -> str:
    """Fast, witty, grounded fallback synthesizer when no local/cloud LLM is connected."""
    low = message.lower().strip()
    parts: list[str] = []

    if re.search(r"\b(hi|hey|hello|yo|sup|meow|psps|pspsps)\b", low) and not tools_used:
        return (
            "Meow! I'm Mochi, Ravi's tiny RAG agent living on his Samsung S22 Ultra. "
            "Ask me about his Evopoint AI/MCP work, R-VIS (~2,000× speedup), skills, or ask me to check the potato's live CPU/RAM!"
        )
    if any(k in low for k in ["who are you", "what are you", "how are you"]):
        st = read_stats()
        return (
            f"Purr~ I'm Mochi, a compact Hybrid-RAG + tool-calling cat agent running on Potato Node 01 "
            f"(currently {st['cpu_percent']}% CPU, {st['ram_used_gb']}/{st['ram_total_gb']} GB RAM). "
            "I answer questions about Ravi using BM25 + cosine retrieval and live server tools!"
        )
    if "hire" in low or "why should" in low:
        return (
            "Meow—easy one! Ravi brings hands-on AI/ML R&D (MCP tool-indexing, hybrid RAG, local LLMs on an NVIDIA GB10 at Evopoint), "
            "real shipped impact (R-VIS cut UMT's 3-week validation down to ~10 minutes, ~2,000× faster), and proven delivery under pressure "
            "(Company MVP at Univrse Interactive + 3.51 CGPA Dean's List). He's available full-time starting Jan 19, 2027 at ravibahalu@gmail.com!"
        )

    if "server_stats" in tool_outputs:
        s = tool_outputs["server_stats"]
        parts.append(
            f"Live check on the S22 Ultra right now: CPU is at {s['cpu_percent']}%, RAM {s['ram_used_gb']}/{s['ram_total_gb']} GB, "
            f"uptime {s['uptime_hours']}h, {s['active_visitors']} active visitor(s), and {s['potato_watts']}W of community power!"
        )
    if "benchmark" in tool_outputs:
        b = tool_outputs["benchmark"]
        parts.append(
            f"Just ran {b['ops']} Levenshtein fuzzy-match ops on the host CPU ({b['cores']} cores): "
            f"{b['elapsed_ms']} ms ({b['ops_per_sec']:,} ops/sec). Not bad for a phone!"
        )
    if "projects" in tool_outputs:
        names = "; ".join(f"{p['name']} ({p['highlight']})" for p in tool_outputs["projects"])
        parts.append(f"Ravi's featured builds: {names}. Click any project card above to open its architecture inspector!")
    if "guestbook" in tool_outputs:
        entries = tool_outputs["guestbook"]
        if entries:
            snippet = " | ".join(f"{e['name']}: \"{e['message'][:60]}\"" for e in entries)
            parts.append(f"Latest public notes in SQLite: {snippet}")
        else:
            parts.append("The SQLite guestbook is spotless right now—scroll down and be the first to sign it!")
    if citations:
        top = citations[0]
        parts.append(top["text"])
        if len(citations) > 1 and citations[1]["score"] >= max(0.22, top["score"] * 0.72):
            parts.append(citations[1]["text"])

    if parts:
        return " ".join(parts)

    return (
        "Mrrp? I didn't find an exact dossier match for that, but I can tell you about Ravi's AI/MCP work at Evopoint, "
        "his R-VIS (~2,000× speedup) FYP, his S22 Ultra server stats, or his Jan 19, 2027 availability!"
    )


@app.get("/api/agent/status")
async def agent_status():
    cfg = _detect_llm_backend()
    return {
        "name": "Mochi",
        "provider": cfg["provider"],
        "model": cfg["model"],
        "indexed_chunks": len(DOSSIER_CHUNKS),
        "tools": ["search_ravi_dossier", "get_server_stats", "run_cpu_benchmark", "list_projects", "read_guestbook"],
    }


@app.post("/api/chat")
async def chat_with_mochi(body: ChatRequest):
    t0 = time.perf_counter()
    hist = [{"role": h.role, "content": h.content} for h in body.history[-6:]]
    tools_used, tool_outputs, citations = _run_mochi_tools(body.message, hist)

    cfg = _detect_llm_backend()
    brain_used = f"{cfg['provider']}:{cfg['model']}"
    reply = None

    if cfg["provider"] in ("local-llm", "gemini"):
        context_blob = json.dumps(tool_outputs, ensure_ascii=False) if tool_outputs else "No tool output needed."
        system_prompt = (
            "You are Mochi, a friendly, concise, sharp cat AI buddy living on Ravishanker Bahalu's (Ravi's) "
            "self-hosted Samsung S22 Ultra portfolio server (runsonpotato.dev). "
            "Be warm and lightly cat-themed (occasional subtle 'meow' or 'purr', never cringe), professional for recruiters, "
            "and answer in 2-4 crisp sentences grounded STRICTLY in the provided tool/RAG context. Never invent facts.\n\n"
            f"LIVE TOOL & RAG CONTEXT:\n{context_blob}"
        )
        try:
            if cfg["provider"] == "local-llm":
                msgs = [{"role": "system", "content": system_prompt}] + hist[-4:] + [{"role": "user", "content": body.message}]
                reply = await asyncio.to_thread(_call_local_llm, cfg["url"], cfg["model"], msgs)
            else:
                reply = await asyncio.to_thread(_call_gemini, cfg["key"], cfg["model"], system_prompt, hist, body.message)
        except Exception:
            reply = None

    if not reply:
        brain_used = "edge-rag:hybrid-bm25-cosine"
        reply = _edge_buddy_reply(body.message, tools_used, tool_outputs, citations)

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "reply": reply,
        "brain": brain_used,
        "latency_ms": elapsed_ms,
        "tools_used": tools_used,
        "citations": [{"section": c["section"], "title": c["title"], "score": c["score"]} for c in citations[:2]],
    }


@app.post("/api/ask")
async def ask_dossier(body: AskRequest):
    t0 = time.perf_counter()
    results = hybrid_retrieve(body.query, top_k=3)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    if not results or results[0]["score"] < 0.04:
        return {
            "answer": (
                "I couldn't find a strong match in Ravi's dossier for that query. "
                "Try asking about his Evopoint AI/MCP internship, R-VIS speedup, S22 Ultra server, "
                "skills, education, or January 2027 availability."
            ),
            "mode": "hybrid-bm25-trigram",
            "latency_ms": elapsed_ms,
            "matches": [],
        }

    top = results[0]
    summary_parts = [top["text"]]
    if len(results) > 1 and results[1]["score"] >= max(0.18, top["score"] * 0.65):
        summary_parts.append(results[1]["text"])

    return {
        "answer": " ".join(summary_parts),
        "mode": "hybrid-bm25-trigram",
        "latency_ms": elapsed_ms,
        "matches": results,
    }


# -------------------------------------------------------------
# 4. SQLITE GUESTBOOK & PRIVATE RECRUITER PING
# -------------------------------------------------------------
class GuestbookInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    role: str = Field("", max_length=80)
    message: str = Field(..., min_length=2, max_length=400)
    is_private: bool = False


@app.get("/api/guestbook")
async def get_guestbook():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, name, role, message, created_at FROM guestbook WHERE is_private = 0 ORDER BY id DESC LIMIT 12"
        ).fetchall()
        total_notes = conn.execute("SELECT COUNT(*) FROM guestbook WHERE is_private = 0").fetchone()[0]
        return {"entries": [dict(r) for r in rows], "total_public": total_notes}
    finally:
        conn.close()


@app.post("/api/guestbook")
async def post_guestbook(body: GuestbookInput, request: Request):
    ip = (request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown"))
    now = time.time()
    recent = [t for t in _rate_limit_hits.get(ip, []) if now - t < 60]
    if len(recent) >= 5:
        raise HTTPException(status_code=429, detail="Rate limit reached. Please wait a minute before posting again.")
    recent.append(now)
    _rate_limit_hits[ip] = recent

    name = body.name.strip()
    role = body.role.strip()
    message = body.message.strip()
    if not name or not message:
        raise HTTPException(status_code=400, detail="Name and message are required.")

    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.execute(
            "INSERT INTO guestbook (name, role, message, is_private, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, role, message, 1 if body.is_private else 0, created_at),
        )
        conn.commit()
        entry_id = cur.lastrowid
    finally:
        conn.close()

    # Optional Discord webhook ping if configured on the potato
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if webhook:
        try:
            tag = "[PRIVATE RECRUITER PING]" if body.is_private else "[GUESTBOOK]"
            payload = json.dumps({"content": f"{tag} **{name}** ({role or 'Visitor'}): {message}"}).encode("utf-8")
            req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            pass

    return {
        "ok": True,
        "id": entry_id,
        "is_private": body.is_private,
        "created_at": created_at,
    }


# -------------------------------------------------------------
# 5. QRGEN DYNAMIC QR ENGINE, /r/{slug} REDIRECT & ANALYTICS
# -------------------------------------------------------------
def _qr_base_url(request: Request) -> str:
    host_raw = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    if host_raw.lower().startswith("qrgen."):
        return f"{proto}://{host_raw}"
    if host_raw.startswith(("127.0.0.1", "localhost")):
        return f"http://{host_raw}"
    return "https://qrgen.runsonpotato.dev"


def _detect_os(ua: str) -> str:
    u = (ua or "").lower()
    if "iphone" in u or "ipad" in u or "ios" in u:
        return "iOS"
    if "android" in u:
        return "Android"
    if "windows" in u:
        return "Windows"
    if "mac os" in u or "macintosh" in u:
        return "macOS"
    if "linux" in u:
        return "Linux"
    return "Other"


def _generate_slug(conn: sqlite3.Connection, length: int = 6) -> str:
    alphabet = string.ascii_lowercase + string.digits
    for _ in range(20):
        cand = "".join(secrets.choice(alphabet) for _ in range(length))
        exists = conn.execute("SELECT 1 FROM qr_codes WHERE slug = ?", (cand,)).fetchone()
        if not exists:
            return cand
    return secrets.token_hex(4)


def _serialize_qr(row: sqlite3.Row, base_url: str, total_scans: int) -> dict:
    try:
        style = json.loads(row["style_config"] or "{}")
    except Exception:
        style = {}
    mode = row["mode"]
    slug = row["slug"]
    target = row["target_data"]
    encoded = f"{base_url}/r/{slug}" if mode == "dynamic" else target
    return {
        "id": row["id"],
        "title": row["title"],
        "slug": slug,
        "mode": mode,
        "target_data": target,
        "encoded_value": encoded,
        "style_config": style,
        "is_active": bool(row["is_active"]),
        "total_scans": total_scans,
        "created_at": row["created_at"],
    }


class QRCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    mode: str = Field("dynamic", pattern="^(dynamic|static)$")
    target_data: str = Field(..., min_length=1, max_length=2000)
    slug: str = Field("", max_length=40)
    style_config: dict = Field(default_factory=dict)


class QRUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    target_data: str | None = Field(None, min_length=1, max_length=2000)
    is_active: bool | None = None
    style_config: dict | None = None


@app.get("/qrgen", response_class=HTMLResponse)
@app.get("/qrgen/", response_class=HTMLResponse)
async def qrgen_page():
    return FileResponse(os.path.join("sites", "qrgen", "index.html"))


@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/qrgen/dashboard", response_class=HTMLResponse)
async def qrgen_dashboard():
    return FileResponse(os.path.join("sites", "qrgen", "dashboard.html"))


@app.get("/r/{slug}")
async def qr_redirect(slug: str, request: Request):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT id, title, target_data, is_active FROM qr_codes WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="QR code not found.")
        if not row["is_active"]:
            return HTMLResponse(
                """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QR Paused // QRGEN</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#06080C;color:#F1F5F9;font-family:Inter,system-ui,sans-serif;padding:24px}.box{max-width:420px;background:#0D1117;border:1px solid #1E2736;border-radius:18px;padding:28px;text-align:center}h1{font-size:20px;margin:0 0 8px}p{color:#94A3B8;font-size:14px;margin:0}</style></head><body><div class="box"><h1>QR Code Paused</h1><p>This dynamic QR link is currently paused by its owner on runsonpotato.dev.</p></div></body></html>""",
                status_code=410,
            )

        target = row["target_data"].strip()
        if not re.match(r"^https?://", target, re.I):
            raise HTTPException(status_code=400, detail="Dynamic QR destination must start with http:// or https://")

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        os_name = _detect_os(request.headers.get("user-agent", ""))
        country = (request.headers.get("cf-ipcountry") or "Local").strip().upper()[:8]
        conn.execute(
            "INSERT INTO qr_scans (qr_id, scanned_at, os_name, country) VALUES (?, ?, ?, ?)",
            (row["id"], now_iso, os_name, country),
        )
        conn.commit()
        return RedirectResponse(url=target, status_code=302)
    finally:
        conn.close()


@app.get("/api/qrs")
async def list_qrs(request: Request):
    base_url = _qr_base_url(request)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT q.*, COUNT(s.id) AS scan_count
            FROM qr_codes q
            LEFT JOIN qr_scans s ON s.qr_id = q.id
            GROUP BY q.id
            ORDER BY q.id DESC
            """
        ).fetchall()
        return {
            "base_url": base_url,
            "items": [_serialize_qr(r, base_url, int(r["scan_count"] or 0)) for r in rows],
        }
    finally:
        conn.close()


@app.get("/api/qrs/{qr_id}")
async def get_qr(qr_id: int, request: Request):
    base_url = _qr_base_url(request)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT q.*, COUNT(s.id) AS scan_count
            FROM qr_codes q
            LEFT JOIN qr_scans s ON s.qr_id = q.id
            WHERE q.id = ?
            GROUP BY q.id
            """,
            (qr_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="QR not found")
        return _serialize_qr(row, base_url, int(row["scan_count"] or 0))
    finally:
        conn.close()


@app.post("/api/qrs")
async def create_qr(body: QRCreate, request: Request):
    base_url = _qr_base_url(request)
    target = body.target_data.strip()
    if body.mode == "dynamic" and not re.match(r"^https?://", target, re.I):
        target = "https://" + target

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        raw_slug = re.sub(r"[^a-z0-9_-]+", "", body.slug.strip().lower())
        slug = raw_slug or _generate_slug(conn)
        if conn.execute("SELECT 1 FROM qr_codes WHERE slug = ?", (slug,)).fetchone():
            raise HTTPException(status_code=409, detail="That short slug is already taken.")

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        style_json = json.dumps(body.style_config or {})
        if len(style_json) > 200_000:
            raise HTTPException(status_code=413, detail="Embedded logo image is too large (keep under ~120KB).")

        cur = conn.execute(
            "INSERT INTO qr_codes (title, slug, mode, target_data, style_config, is_active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (body.title.strip(), slug, body.mode, target, style_json, now_iso),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM qr_codes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _serialize_qr(row, base_url, 0)
    finally:
        conn.close()


@app.patch("/api/qrs/{qr_id}")
async def update_qr(qr_id: int, body: QRUpdate, request: Request):
    base_url = _qr_base_url(request)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM qr_codes WHERE id = ?", (qr_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="QR not found")

        new_title = body.title.strip() if body.title is not None else row["title"]
        new_target = body.target_data.strip() if body.target_data is not None else row["target_data"]
        if row["mode"] == "dynamic" and new_target and not re.match(r"^https?://", new_target, re.I):
            new_target = "https://" + new_target
        new_active = (1 if body.is_active else 0) if body.is_active is not None else row["is_active"]
        if body.style_config is not None:
            new_style = json.dumps(body.style_config)
            if len(new_style) > 200_000:
                raise HTTPException(status_code=413, detail="Embedded logo image is too large (keep under ~120KB).")
        else:
            new_style = row["style_config"]

        conn.execute(
            "UPDATE qr_codes SET title = ?, target_data = ?, is_active = ?, style_config = ? WHERE id = ?",
            (new_title, new_target, new_active, new_style, qr_id),
        )
        conn.commit()
        updated = conn.execute(
            """
            SELECT q.*, COUNT(s.id) AS scan_count
            FROM qr_codes q
            LEFT JOIN qr_scans s ON s.qr_id = q.id
            WHERE q.id = ?
            GROUP BY q.id
            """,
            (qr_id,),
        ).fetchone()
        return _serialize_qr(updated, base_url, int(updated["scan_count"] or 0))
    finally:
        conn.close()


@app.delete("/api/qrs/{qr_id}")
async def delete_qr(qr_id: int):
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("DELETE FROM qr_scans WHERE qr_id = ?", (qr_id,))
        cur = conn.execute("DELETE FROM qr_codes WHERE id = ?", (qr_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="QR not found")
        return {"ok": True, "deleted_id": qr_id}
    finally:
        conn.close()


@app.get("/api/analytics/overview")
async def qr_analytics_overview(qr_id: int | None = None):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        today = datetime.datetime.now(datetime.timezone.utc).date()
        days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
        since = days[0]

        if qr_id is not None:
            day_rows = conn.execute(
                "SELECT substr(scanned_at, 1, 10) AS day, COUNT(*) AS cnt FROM qr_scans WHERE qr_id = ? AND substr(scanned_at, 1, 10) >= ? GROUP BY day",
                (qr_id, since),
            ).fetchall()
            os_rows = conn.execute(
                "SELECT os_name AS label, COUNT(*) AS count FROM qr_scans WHERE qr_id = ? GROUP BY os_name ORDER BY count DESC",
                (qr_id,),
            ).fetchall()
            country_rows = conn.execute(
                "SELECT country AS label, COUNT(*) AS count FROM qr_scans WHERE qr_id = ? GROUP BY country ORDER BY count DESC",
                (qr_id,),
            ).fetchall()
        else:
            day_rows = conn.execute(
                "SELECT substr(scanned_at, 1, 10) AS day, COUNT(*) AS cnt FROM qr_scans WHERE substr(scanned_at, 1, 10) >= ? GROUP BY day",
                (since,),
            ).fetchall()
            os_rows = conn.execute(
                "SELECT os_name AS label, COUNT(*) AS count FROM qr_scans GROUP BY os_name ORDER BY count DESC"
            ).fetchall()
            country_rows = conn.execute(
                "SELECT country AS label, COUNT(*) AS count FROM qr_scans GROUP BY country ORDER BY count DESC"
            ).fetchall()

        day_map = {r["day"]: int(r["cnt"]) for r in day_rows}
        return {
            "timeline": [{"day": d[5:], "count": day_map.get(d, 0)} for d in days],
            "os": [dict(r) for r in os_rows],
            "countries": [dict(r) for r in country_rows],
        }
    finally:
        conn.close()


# -------------------------------------------------------------
# 6. SILK//BREAK — ASCII ARENA ROUTE & SQLITE LEADERBOARD
# -------------------------------------------------------------
class SilkBreakScoreInput(BaseModel):
    handle: str = Field(..., min_length=1, max_length=18)
    score: int = Field(..., ge=0, le=9_999_999)
    wave: int = Field(..., ge=1, le=999)
    peak_rank: str = Field("D", pattern="^(D|C|B|A|S|SSS)$")
    augments: int = Field(0, ge=0, le=99)
    map_name: str = Field("LOOM", max_length=16)
    kit: str = Field("THREAD", max_length=16)
    heat: int = Field(0, ge=0, le=200)
    daily_date: str = Field("", max_length=16)


@app.get("/silkbreak", response_class=HTMLResponse)
@app.get("/silkbreak/", response_class=HTMLResponse)
async def silkbreak_page():
    return FileResponse(os.path.join("sites", "silkbreak", "index.html"))


@app.get("/api/silkbreak/scores")
async def get_silkbreak_scores(daily: str | None = None):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        clean_daily = re.sub(r"[^0-9\-]", "", (daily or "").strip())[:10]
        if clean_daily:
            rows = conn.execute(
                """
                SELECT id, handle, score, wave, peak_rank, augments, map_name, kit, heat, daily_date, created_at
                FROM silkbreak_scores
                WHERE daily_date = ?
                ORDER BY score DESC, wave DESC, id ASC
                LIMIT 10
                """,
                (clean_daily,),
            ).fetchall()
            total_runs = conn.execute(
                "SELECT COUNT(*) FROM silkbreak_scores WHERE daily_date = ?",
                (clean_daily,),
            ).fetchone()[0]
        else:
            rows = conn.execute(
                """
                SELECT id, handle, score, wave, peak_rank, augments, map_name, kit, heat, daily_date, created_at
                FROM silkbreak_scores
                ORDER BY score DESC, wave DESC, id ASC
                LIMIT 10
                """
            ).fetchall()
            total_runs = conn.execute("SELECT COUNT(*) FROM silkbreak_scores").fetchone()[0]
        return {"entries": [dict(r) for r in rows], "total_runs": int(total_runs), "daily": clean_daily}
    finally:
        conn.close()


@app.post("/api/silkbreak/scores")
async def post_silkbreak_score(body: SilkBreakScoreInput, request: Request):
    ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    key = f"silkbreak:{ip}"
    now = time.time()
    recent = [t for t in _rate_limit_hits.get(key, []) if now - t < 60]
    if len(recent) >= 6:
        raise HTTPException(status_code=429, detail="Easy there—wait a minute before posting another score.")
    recent.append(now)
    _rate_limit_hits[key] = recent

    clean_handle = re.sub(r"[^a-zA-Z0-9_\-\.\s]", "", body.handle).strip()[:16]
    if not clean_handle:
        raise HTTPException(status_code=400, detail="Please enter a valid player handle.")
    clean_map = re.sub(r"[^A-Za-z0-9_\-]", "", body.map_name).upper()[:12] or "LOOM"
    clean_kit = re.sub(r"[^A-Za-z0-9_\-]", "", body.kit).upper()[:12] or "THREAD"
    clean_daily = re.sub(r"[^0-9\-]", "", (body.daily_date or "").strip())[:10]
    if clean_daily and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", clean_daily):
        clean_daily = ""

    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.execute(
            """
            INSERT INTO silkbreak_scores (handle, score, wave, peak_rank, augments, map_name, kit, heat, daily_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (clean_handle, int(body.score), int(body.wave), body.peak_rank, int(body.augments), clean_map, clean_kit, int(body.heat), clean_daily, created_at),
        )
        conn.commit()
        if clean_daily:
            rank_row = conn.execute(
                "SELECT COUNT(*) FROM silkbreak_scores WHERE daily_date = ? AND score > ?",
                (clean_daily, int(body.score)),
            ).fetchone()
        else:
            rank_row = conn.execute(
                "SELECT COUNT(*) FROM silkbreak_scores WHERE score > ?",
                (int(body.score),),
            ).fetchone()
        position = int(rank_row[0]) + 1 if rank_row else 1
        return {"ok": True, "id": cur.lastrowid, "position": position, "handle": clean_handle, "daily": clean_daily}
    finally:
        conn.close()
