"""
Pure-Python Hybrid BM25 + Char-Trigram RAG engine for an Obsidian Markdown Vault.
Zero heavy ML/embedding dependencies — fast on ARM64 / Termux.
"""

from __future__ import annotations

import datetime
import math
import os
import re
from collections import Counter
from pathlib import Path

SKIP_DIRS = {".obsidian", ".trash", ".git", "node_modules", "__pycache__"}
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "did", "do", "for", "from",
    "have", "how", "i", "in", "is", "it", "me", "my", "of", "on", "or", "that",
    "the", "this", "to", "was", "what", "when", "where", "who", "with", "you",
}


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_+#.-]+", text.lower()) if len(t) >= 2 and t not in STOPWORDS]


def _trigrams(text: str) -> Counter:
    clean = re.sub(r"\s+", " ", text.lower()).strip()
    if len(clean) < 3:
        return Counter({clean: 1}) if clean else Counter()
    return Counter(clean[i : i + 3] for i in range(len(clean) - 2))


def _cosine(c1: Counter, c2: Counter) -> float:
    if not c1 or not c2:
        return 0.0
    dot = sum(v * c2[k] for k, v in c1.items() if k in c2)
    if dot == 0:
        return 0.0
    n1 = math.sqrt(sum(v * v for v in c1.values()))
    n2 = math.sqrt(sum(v * v for v in c2.values()))
    return dot / max(n1 * n2, 1e-9)


def _strip_frontmatter(md: str) -> str:
    if md.startswith("---"):
        parts = md.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return md.strip()


def _chunk_markdown(rel_path: str, title: str, raw_md: str, max_chars: int = 460) -> list[dict]:
    body = _strip_frontmatter(raw_md)
    if not body:
        return []
    blocks = [b.strip() for b in re.split(r"\n{2,}", body) if b.strip()]
    chunks: list[dict] = []
    buf = ""
    for blk in blocks:
        if len(buf) + len(blk) + 2 <= max_chars:
            buf = f"{buf}\n\n{blk}".strip() if buf else blk
        else:
            if buf:
                chunks.append({"path": rel_path, "title": title, "text": buf})
            if len(blk) > max_chars:
                for i in range(0, len(blk), max_chars - 60):
                    part = blk[i : i + max_chars].strip()
                    if part:
                        chunks.append({"path": rel_path, "title": title, "text": part})
                buf = ""
            else:
                buf = blk
    if buf:
        chunks.append({"path": rel_path, "title": title, "text": buf})
    return chunks


class ObsidianVaultRAG:
    def __init__(self, vault_dir: str | Path):
        self.vault_dir = Path(os.path.expanduser(str(vault_dir)))
        self.inbox_dir = self.vault_dir / "Inbox"
        self._file_mtimes: dict[str, float] = {}
        self._file_chunks: dict[str, list[dict]] = {}
        self._chunks: list[dict] = []
        self._df: Counter = Counter()
        self._avgdl: float = 1.0
        self._dirty = True

    def ensure_dirs(self) -> None:
        self.inbox_dir.mkdir(parents=True, exist_ok=True)

    def sync_index(self) -> int:
        """Incrementally indexes changed/new Markdown notes in the Obsidian vault."""
        if not self.vault_dir.exists():
            self._chunks = []
            return 0

        seen: set[str] = set()
        changed = False

        for root, dirs, files in os.walk(self.vault_dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in files:
                if not fn.lower().endswith(".md"):
                    continue
                fp = Path(root) / fn
                try:
                    mtime = fp.stat().st_mtime
                except OSError:
                    continue
                rel = str(fp.relative_to(self.vault_dir)).replace("\\", "/")
                seen.add(rel)
                if self._file_mtimes.get(rel) != mtime:
                    try:
                        raw = fp.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    title = fp.stem.replace("_", " ").replace("-", " ").strip()
                    chunks = _chunk_markdown(rel, title, raw)
                    for ch in chunks:
                        indexed_str = f"{ch['title']} {ch['path']} {ch['text']}"
                        ch["tokens"] = _tokenize(indexed_str)
                        ch["tf"] = Counter(ch["tokens"])
                        ch["tri"] = _trigrams(indexed_str)
                    self._file_chunks[rel] = chunks
                    self._file_mtimes[rel] = mtime
                    changed = True

        for gone in list(self._file_mtimes.keys()):
            if gone not in seen:
                del self._file_mtimes[gone]
                self._file_chunks.pop(gone, None)
                changed = True

        if changed or self._dirty:
            all_chunks: list[dict] = []
            df: Counter = Counter()
            total_len = 0
            for clist in self._file_chunks.values():
                for ch in clist:
                    all_chunks.append(ch)
                    total_len += len(ch["tokens"])
                    for tok in set(ch["tokens"]):
                        df[tok] += 1
            self._chunks = all_chunks
            self._df = df
            self._avgdl = (total_len / len(all_chunks)) if all_chunks else 1.0
            self._dirty = False

        return len(self._chunks)

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        self.sync_index()
        if not self._chunks:
            return []

        q_toks = _tokenize(query)
        q_tri = _trigrams(query)
        n_docs = len(self._chunks)
        k1, b = 1.4, 0.75

        scored: list[tuple[float, dict]] = []
        max_bm25 = 0.0
        raw_scores: list[tuple[float, float, dict]] = []

        for ch in self._chunks:
            dl = max(len(ch["tokens"]), 1)
            bm25 = 0.0
            for qt in q_toks:
                tf = ch["tf"].get(qt, 0)
                if tf <= 0:
                    continue
                df = self._df.get(qt, 0)
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                bm25 += idf * ((tf * (k1 + 1)) / (tf + k1 * (1 - b + b * (dl / self._avgdl))))
            if bm25 > max_bm25:
                max_bm25 = bm25
            tri_sim = _cosine(q_tri, ch["tri"])
            raw_scores.append((bm25, tri_sim, ch))

        for bm25, tri_sim, ch in raw_scores:
            norm_bm25 = (bm25 / max_bm25) if max_bm25 > 0 else 0.0
            score = 0.65 * norm_bm25 + 0.35 * tri_sim
            if score > 0.05:
                scored.append((score, ch))

        scored.sort(key=lambda x: x[0], reverse=True)
        out = []
        seen_paths: set[str] = set()
        for sc, ch in scored:
            if ch["path"] in seen_paths and len(out) + 1 >= top_k:
                continue
            seen_paths.add(ch["path"])
            out.append(
                {
                    "path": ch["path"],
                    "title": ch["title"],
                    "text": ch["text"][:360],
                    "score": round(sc, 3),
                }
            )
            if len(out) >= top_k:
                break
        return out

    def save_note(self, note_text: str, author: str, title: str | None = None, extra_tags: list[str] | None = None) -> str:
        self.ensure_dirs()
        clean_body = note_text.strip()
        if not clean_body:
            raise ValueError("Note content cannot be empty.")

        # Extract inline #tags cleanly
        inline_tags = re.findall(r"(?<!\w)#([a-zA-Z0-9_-]{2,24})", clean_body)
        tags = ["potato-agent", "inbox"]
        for t in (extra_tags or []) + inline_tags:
            tl = t.lower()
            if tl not in tags:
                tags.append(tl)

        now = datetime.datetime.now()
        stamp = now.strftime("%Y-%m-%d_%H%M%S")
        slug_src = title or clean_body.splitlines()[0][:36]
        slug = re.sub(r"[^a-z0-9]+", "-", slug_src.lower()).strip("-")[:32]
        filename = f"{stamp}_{slug}.md" if slug else f"{stamp}.md"
        filepath = self.inbox_dir / filename

        tag_list = ", ".join(tags)
        md = (
            "---\n"
            f"date: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"author: {author}\n"
            f"tags: [{tag_list}]\n"
            "---\n\n"
            f"{clean_body}\n"
        )
        filepath.write_text(md, encoding="utf-8")
        self._dirty = True
        return f"Inbox/{filename}"

    def list_recent_notes(self, limit: int = 8) -> list[dict]:
        if not self.vault_dir.exists():
            return []
        notes: list[tuple[float, str]] = []
        for root, dirs, files in os.walk(self.vault_dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in files:
                if not fn.lower().endswith(".md"):
                    continue
                fp = Path(root) / fn
                try:
                    notes.append((fp.stat().st_mtime, str(fp.relative_to(self.vault_dir)).replace("\\", "/")))
                except OSError:
                    continue
        notes.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "path": p,
                "modified": datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M"),
            }
            for ts, p in notes[:limit]
        ]
