"""Pure-stdlib read-only Zotero 10+ helper and guarded Run-JavaScript generator.

Never writes to zotero.sqlite: every read works on a temporary copy (db + WAL).
Writes happen only when the user reviews and pastes a generated script into
Zotero (Tools > Developer > Run JavaScript, "Run as async function").
"""
from __future__ import annotations

import contextlib
import difflib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Iterator, Optional

from cli.notes import discover_bib_files, find_workspace_root, load_workspace_settings

_DOI_RE = re.compile(r"(10\.\d{4,9}/[^\s\"'<>\]}]+)", re.I)
_ARXIV_MODERN_RE = re.compile(
    r"(?:arxiv(?:\.org/(?:abs|pdf)/|\s*:\s*)|10\.48550/arxiv\.)(\d{4}\.\d{4,5})(?:v\d+)?",
    re.I,
)
_ARXIV_LEGACY_RE = re.compile(
    r"(?:arxiv(?:\.org/(?:abs|pdf)/|\s*:\s*)|10\.48550/arxiv\.)([a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?",
    re.I,
)
_ARXIV_BARE_RE = re.compile(
    r"^(?:arxiv\s*:\s*)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?$",
    re.I,
)
_STOPWORDS = frozenset(
    "a an the of on in and or for to with at by from as is are be into via vs about over under using toward towards".split()
)


# ── Zotero discovery & read-only DB snapshot ─────────────────────────────────

def _zotero_prefs_data_dirs() -> list[Path]:
    home = Path.home()
    if os.name == "nt":
        roots = [home / "AppData" / "Roaming" / "Zotero" / "Zotero" / "Profiles"]
    elif sys.platform == "darwin":
        roots = [home / "Library" / "Application Support" / "Zotero" / "Profiles"]
    else:
        roots = [home / ".zotero" / "zotero"]
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for profile in sorted(root.iterdir()):
                prefs = profile / "prefs.js"
                if not prefs.is_file():
                    continue
                text = prefs.read_text(encoding="utf-8", errors="replace")
                if not re.search(r'user_pref\("extensions\.zotero\.useDataDir",\s*true\)', text):
                    continue
                m = re.search(r'user_pref\("extensions\.zotero\.dataDir",\s*("(?:[^"\\]|\\.)*")\)', text)
                if not m:
                    continue
                try:
                    raw = json.loads(m.group(1))
                except ValueError:
                    continue
                if isinstance(raw, str) and raw.strip():
                    p = Path(raw.strip())
                    if p not in found:
                        found.append(p)
        except OSError:
            continue
    return found


def resolve_zotero_dir(explicit: Optional[Path] = None, cwd: Optional[Path] = None) -> Path:
    """Locate the Zotero data directory containing zotero.sqlite."""
    candidates: list[Path] = []
    if explicit is not None:
        p = explicit.expanduser().resolve()
        if (p / "zotero.sqlite").is_file():
            return p
        raise FileNotFoundError(f"zotero.sqlite not found in {p}")

    if env := os.environ.get("ZOTERO_DIR", "").strip():
        candidates.append(Path(env).expanduser())

    ws_root = find_workspace_root(cwd)
    ws_zotero = load_workspace_settings(ws_root).get("openScriptorium.researchAssistant.zoteroDir")
    if isinstance(ws_zotero, str) and ws_zotero.strip():
        candidates.append(Path(ws_zotero.strip()).expanduser())

    candidates.extend(_zotero_prefs_data_dirs())
    for child in sorted(Path.home().glob("OneDrive*")):
        candidates.append(child / "ZoteroDocuments")
    candidates.append(Path.home() / "Zotero")

    for c in candidates:
        if (c / "zotero.sqlite").is_file():
            return c.resolve()
    raise FileNotFoundError(
        "Could not locate zotero.sqlite. Pass --zotero-dir or set ZOTERO_DIR / openScriptorium.researchAssistant.zoteroDir."
    )


@contextlib.contextmanager
def snapshot_zotero(zotero_dir: Path) -> Iterator[sqlite3.Connection]:
    src = zotero_dir / "zotero.sqlite"
    if not src.is_file():
        raise FileNotFoundError(f"zotero.sqlite not found in {zotero_dir}")
    with tempfile.TemporaryDirectory(prefix="os-zotero-") as td:
        dst = Path(td) / "zotero.sqlite"
        shutil.copy2(src, dst)
        wal = zotero_dir / "zotero.sqlite-wal"
        if wal.is_file():
            shutil.copy2(wal, Path(td) / "zotero.sqlite-wal")
        conn = sqlite3.connect(str(dst))
        try:
            yield conn
        finally:
            conn.close()


def _field(conn: sqlite3.Connection, item_id: int, name: str) -> Optional[str]:
    row = conn.execute(
        """SELECT v.value FROM itemData d
           JOIN fields f ON f.fieldID = d.fieldID
           JOIN itemDataValues v ON v.valueID = d.valueID
           WHERE d.itemID = ? AND f.fieldName = ?""",
        (item_id, name),
    ).fetchone()
    return row[0] if row else None


# ── Normalization & identifier extraction ────────────────────────────────────

def norm_text(s: Optional[str]) -> str:
    cleaned = html.unescape(s or "")
    cleaned = re.sub(r"</?(?:br|p|div)\b[^>]*>", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>|\\[a-z]+|[{}]", "", cleaned)
    cleaned = (
        cleaned.replace("\ufb01", "fi")
        .replace("\ufb02", "fl")
        .replace("\ufb00", "ff")
        .replace("\ufb03", "ffi")
        .replace("\ufb04", "ffl")
        .replace("\u00ad", "")
    )
    cleaned = unicodedata.normalize("NFKD", cleaned.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", cleaned)).strip()


def normalize_doi(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    m = _DOI_RE.search(raw.strip())
    if not m:
        return None
    doi = m.group(1).rstrip(".,;:)").lower()
    return doi if "/" in doi else None


def normalize_arxiv_id(raw: Optional[str], *, bare_ok: bool = False) -> Optional[str]:
    if not raw:
        return None
    s = raw.strip()
    for pat in (_ARXIV_MODERN_RE, _ARXIV_LEGACY_RE):
        m = pat.search(s)
        if m:
            return m.group(1).lower()
    if bare_ok:
        m = _ARXIV_BARE_RE.match(s)
        if m:
            return m.group(1).lower()
    return None


def _item_identifiers(conn: sqlite3.Connection, item_id: int) -> tuple[Optional[str], Optional[str]]:
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    for fname in ("DOI", "url", "extra", "archiveLocation", "callNumber"):
        val = _field(conn, item_id, fname)
        if not val:
            continue
        if doi is None:
            doi = normalize_doi(val)
        if arxiv_id is None:
            arxiv_id = normalize_arxiv_id(val)
    if arxiv_id is None and doi:
        arxiv_id = normalize_arxiv_id(doi)
    return doi, arxiv_id


def _parse_bib_files(bib_paths: list[Path]) -> list[dict[str, Any]]:
    """Parse one or more .bib files into normalized entry dicts."""
    # Reuse the robust brace-balanced BibTeX parser from scripts/citation_status.py.
    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from citation_status import parse_bib_file  # type: ignore[import-not-found]

    entries: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for bp in bib_paths:
        if not bp.is_file():
            continue
        for key, fields in parse_bib_file(bp).items():
            if key in seen_keys:
                continue
            seen_keys.add(key)
            doi = normalize_doi(fields.get("doi")) or normalize_doi(fields.get("url"))
            eprint = (fields.get("eprint") or "").strip()
            prefix = (fields.get("archiveprefix") or fields.get("eprinttype") or "").strip().lower()
            arxiv_id = normalize_arxiv_id(eprint, bare_ok=True) if eprint and (not prefix or prefix == "arxiv") else None
            if arxiv_id is None:
                for fn in ("url", "doi", "journal", "booktitle", "note", "howpublished"):
                    arxiv_id = normalize_arxiv_id(fields.get(fn))
                    if arxiv_id:
                        break
            entries.append(
                {
                    "key": key,
                    "title": fields.get("title", ""),
                    "author": fields.get("author", ""),
                    "year": fields.get("year", ""),
                    "doi": doi,
                    "arxiv": arxiv_id,
                }
            )
    return entries


# ── Core operations ──────────────────────────────────────────────────────────

def check_local_api(timeout: float = 0.5) -> bool:
    """Return True if Zotero's read-only Local API (127.0.0.1:23119) is reachable."""
    try:
        req = urllib.request.Request("http://127.0.0.1:23119/api/users/0/collections?limit=1")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status < 400
    except Exception:
        return False


def get_zotero_info(zotero_dir: Path) -> dict[str, Any]:
    with snapshot_zotero(zotero_dir) as conn:
        deleted = {r[0] for r in conn.execute("SELECT itemID FROM deletedItems")}
        pdf_parents = {
            pid
            for (pid,) in conn.execute(
                "SELECT DISTINCT parentItemID FROM itemAttachments WHERE contentType='application/pdf' AND parentItemID IS NOT NULL"
            )
            if pid not in deleted
        }
        keyed = sum(1 for pid in pdf_parents if _field(conn, pid, "citationKey"))
        col_count = conn.execute("SELECT COUNT(*) FROM collections").fetchone()[0]
    return {
        "zotero_dir": str(zotero_dir),
        "pdf_items": len(pdf_parents),
        "with_citation_key": keyed,
        "without_citation_key": len(pdf_parents) - keyed,
        "collections": col_count,
        "local_api_reachable": check_local_api(),
    }


def scan_keyless_items(zotero_dir: Path, *, all_items: bool = False, days: int = 7) -> list[dict[str, Any]]:
    """Find PDF-bearing Zotero items that have no native citationKey."""
    cutoff = time.time() - days * 86400
    with snapshot_zotero(zotero_dir) as conn:
        deleted = {r[0] for r in conn.execute("SELECT itemID FROM deletedItems")}
        rows = conn.execute(
            """SELECT a.parentItemID, ai.key FROM itemAttachments a
               JOIN items ai ON ai.itemID = a.itemID
               WHERE a.contentType = 'application/pdf' AND a.parentItemID IS NOT NULL"""
        ).fetchall()
        seen: set[int] = set()
        items: list[dict[str, Any]] = []
        for pid, akey in rows:
            if pid in seen or pid in deleted or _field(conn, pid, "citationKey"):
                continue
            folder = zotero_dir / "storage" / akey
            if not all_items and not (folder.exists() and folder.stat().st_ctime >= cutoff):
                continue
            seen.add(pid)
            key, typ = conn.execute(
                "SELECT i.key, t.typeName FROM items i JOIN itemTypes t ON t.itemTypeID = i.itemTypeID WHERE i.itemID = ?",
                (pid,),
            ).fetchone()
            creators = conn.execute(
                """SELECT ct.creatorType, cr.lastName FROM itemCreators ic
                   JOIN creators cr ON cr.creatorID = ic.creatorID
                   JOIN creatorTypes ct ON ct.creatorTypeID = ic.creatorTypeID
                   WHERE ic.itemID = ? ORDER BY ic.orderIndex""",
                (pid,),
            ).fetchall()
            authors = [ln for t, ln in creators if t == "author"] or [ln for _, ln in creators]
            doi, arxiv_id = _item_identifiers(conn, pid)
            items.append(
                {
                    "key": key,
                    "type": typ,
                    "title": _field(conn, pid, "title"),
                    "date": _field(conn, pid, "date"),
                    "author": authors[0] if authors else None,
                    "onlyEditors": not any(t == "author" for t, _ in creators),
                    "doi": doi,
                    "arxiv": arxiv_id,
                    "attachment": akey,
                }
            )
    return items


def existing_zotero_citekeys(zotero_dir: Path) -> set[str]:
    with snapshot_zotero(zotero_dir) as conn:
        deleted = {r[0] for r in conn.execute("SELECT itemID FROM deletedItems")}
        rows = conn.execute(
            """SELECT d.itemID, v.value FROM itemData d
               JOIN fields f ON f.fieldID = d.fieldID
               JOIN itemDataValues v ON v.valueID = d.valueID
               WHERE f.fieldName = 'citationKey'"""
        ).fetchall()
    return {val.lower() for iid, val in rows if iid not in deleted and val}


def match_items_to_bib(
    items: list[dict[str, Any]],
    bib_paths: list[Path],
    *,
    taken_keys: Optional[set[str]] = None,
) -> list[dict[str, Any]]:
    entries = _parse_bib_files(bib_paths)
    if not entries:
        return []
    by_doi = {e["doi"]: e for e in entries if e.get("doi")}
    by_arxiv = {e["arxiv"]: e for e in entries if e.get("arxiv")}
    taken = {k.lower() for k in (taken_keys or ())}

    result: list[dict[str, Any]] = []
    for it in items:
        matched_by = "title"
        best: Optional[dict[str, Any]] = None
        if it.get("doi") and it["doi"] in by_doi:
            best = by_doi[it["doi"]]
            matched_by = "doi"
        elif it.get("arxiv") and it["arxiv"] in by_arxiv:
            best = by_arxiv[it["arxiv"]]
            matched_by = "arxiv"

        t = norm_text(it.get("title"))
        if best is None:
            best = max(entries, key=lambda e: difflib.SequenceMatcher(None, t, norm_text(e["title"])).ratio())
        score = round(difflib.SequenceMatcher(None, t, norm_text(best["title"])).ratio(), 2)
        author_norm = norm_text(it.get("author"))
        author_ok = bool(author_norm) and author_norm[:5] in norm_text(best["author"])
        key_taken = best["key"].lower() in taken
        confident = (not key_taken) and (matched_by in ("doi", "arxiv") or (score >= 0.95 and author_ok))
        result.append(
            dict(
                it,
                bibKey=best["key"],
                bibTitle=best["title"],
                score=score,
                authorMatch=author_ok,
                matchedBy=matched_by,
                keyTaken=key_taken,
                confident=confident,
            )
        )
    return result


# ── Guarded Zotero Run-JavaScript generator ──────────────────────────────────

_JS_HEADER = """// Open Scriptorium zotero-library skill: {what}
// Zotero > Tools > Developer > Run JavaScript, tick "Run as async function", paste, Run.
// Only edits fields of existing items; never deletes items or attachments.
const changes = {changes};
const lib = Zotero.Libraries.userLibraryID;
const log = [];
for (const c of changes) {{
  const item = await Zotero.Items.getByLibraryAndKeyAsync(lib, c.key);
  if (!item) {{ log.push("NOT FOUND " + c.key); continue; }}
  const curKey = item.getField("citationKey") || "";
  const curTitle = item.getField("title");
"""

_JS_APPLY = """  if (curKey && curKey !== c.citationKey) { log.push("SKIP " + c.key + ": already has key " + curKey); continue; }
  if (curTitle !== c.expectTitle) { log.push("SKIP " + c.key + ": title changed since the check"); continue; }
  item.setField("citationKey", c.citationKey);
  if (c.newTitle) item.setField("title", c.newTitle);
  await item.saveTx();
  log.push("OK   " + c.key + " -> " + c.citationKey + (c.newTitle ? "  (title fixed)" : ""));
}
return log.join(String.fromCharCode(10));
"""

_JS_UNDO = """  if (curKey !== c.citationKey) { log.push("SKIP " + c.key + ": key is now " + JSON.stringify(curKey)); continue; }
  item.setField("citationKey", "");
  if (c.newTitle && curTitle === c.newTitle) item.setField("title", c.expectTitle);
  await item.saveTx();
  log.push("UNDONE " + c.key);
}
return log.join(String.fromCharCode(10));
"""


def write_citekeys_js(
    mapping: list[dict[str, Any]],
    out_dir: Path,
    *,
    accept: set[str] = frozenset(),
    titles: dict[str, str] = {},
) -> tuple[Path, Path, list[dict[str, Any]]]:
    chosen = [m for m in mapping if m.get("confident") or m.get("key") in accept]
    changes = [
        {
            "key": m["key"],
            "citationKey": m["bibKey"],
            "expectTitle": m.get("title"),
            "newTitle": titles.get(m["key"]),
        }
        for m in chosen
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(changes, ensure_ascii=False, indent=1)
    apply_path = out_dir / "apply_citekeys.js"
    undo_path = out_dir / "undo_citekeys.js"
    apply_path.write_text(
        _JS_HEADER.format(what=f"set citation keys on {len(changes)} items", changes=blob) + _JS_APPLY,
        encoding="utf-8",
    )
    undo_path.write_text(
        _JS_HEADER.format(what=f"UNDO citation keys on {len(changes)} items", changes=blob) + _JS_UNDO,
        encoding="utf-8",
    )
    return apply_path, undo_path, changes


def make_autokey(author: Optional[str], title: Optional[str], year: Optional[str]) -> str:
    """Better BibTeX default style: lowercase first author + 3 title words + year."""
    a = norm_text(author).replace(" ", "") or "anon"
    words = [w for w in norm_text(title).split() if w not in _STOPWORDS][:3]
    return a + "".join(w[:1].upper() + w[1:] for w in words) + (year or "")


def generate_autokeys_js(
    zotero_dir: Path,
    out_dir: Path,
    *,
    bib_paths: list[Path] = [],
    exclude: set[str] = frozenset(),
) -> tuple[Path, Path, list[dict[str, Any]]]:
    with snapshot_zotero(zotero_dir) as conn:
        deleted = {r[0] for r in conn.execute("SELECT itemID FROM deletedItems")}
        taken = {
            v.lower()
            for (v,) in conn.execute(
                """SELECT v.value FROM itemData d
                   JOIN fields f ON f.fieldID = d.fieldID
                   JOIN itemDataValues v ON v.valueID = d.valueID
                   WHERE f.fieldName = 'citationKey'"""
            )
            if v
        }
        if bib_paths:
            taken |= {e["key"].lower() for e in _parse_bib_files(bib_paths)}
        rows = conn.execute(
            """SELECT i.itemID, i.key FROM items i
               JOIN itemTypes t ON t.itemTypeID = i.itemTypeID
               WHERE t.typeName NOT IN ('attachment', 'note', 'annotation')"""
        ).fetchall()
        changes: list[dict[str, Any]] = []
        for iid, key in rows:
            if iid in deleted or key in exclude or _field(conn, iid, "citationKey"):
                continue
            cr = conn.execute(
                """SELECT ct.creatorType, cr.lastName FROM itemCreators ic
                   JOIN creators cr ON cr.creatorID = ic.creatorID
                   JOIN creatorTypes ct ON ct.creatorTypeID = ic.creatorTypeID
                   WHERE ic.itemID = ? ORDER BY ic.orderIndex""",
                (iid,),
            ).fetchall()
            authors = [ln for t, ln in cr if t in ("author", "programmer", "presenter")] or [ln for _, ln in cr]
            title = _field(conn, iid, "title")
            ym = re.search(r"\b(1[89]\d\d|20\d\d)\b", _field(conn, iid, "date") or "")
            base = make_autokey(authors[0] if authors else None, title, ym.group(1) if ym else None)
            k, n = base, 0
            while k.lower() in taken:
                suffix = chr(ord("a") + (n % 26)) if n < 26 else f"_{n}"
                k = base + suffix
                n += 1
            taken.add(k.lower())
            changes.append(
                {
                    "key": key,
                    "citationKey": k,
                    "expectTitle": title,
                    "newTitle": None,
                    "clashed": n > 0,
                }
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    js_changes = [{k: v for k, v in ch.items() if k != "clashed"} for ch in changes]
    blob = json.dumps(js_changes, ensure_ascii=False, indent=1)
    apply_path = out_dir / "apply_autokeys.js"
    undo_path = out_dir / "undo_autokeys.js"
    apply_path.write_text(
        _JS_HEADER.format(what=f"auto citation keys on {len(changes)} items", changes=blob) + _JS_APPLY,
        encoding="utf-8",
    )
    undo_path.write_text(
        _JS_HEADER.format(what=f"UNDO auto citation keys on {len(changes)} items", changes=blob) + _JS_UNDO,
        encoding="utf-8",
    )
    return apply_path, undo_path, changes


def list_collections(zotero_dir: Path) -> list[dict[str, Any]]:
    """Return the Zotero collection tree as a flat depth-annotated list."""
    with snapshot_zotero(zotero_dir) as conn:
        deleted = {r[0] for r in conn.execute("SELECT itemID FROM deletedItems")}
        rows = conn.execute(
            "SELECT collectionID, key, collectionName, parentCollectionID FROM collections"
        ).fetchall()
        trashed: set[int] = set()
        if conn.execute("SELECT name FROM sqlite_master WHERE name='deletedCollections'").fetchone():
            trashed = {r[0] for r in conn.execute("SELECT collectionID FROM deletedCollections")}

        kids: dict[Optional[int], list[tuple[str, int, str]]] = {}
        for cid, key, name, parent in rows:
            kids.setdefault(parent, []).append((name, cid, key))

        def count_items(cid: int) -> int:
            return sum(
                1
                for (iid,) in conn.execute("SELECT itemID FROM collectionItems WHERE collectionID = ?", (cid,))
                if iid not in deleted
            )

        out: list[dict[str, Any]] = []

        def walk(parent: Optional[int], depth: int, prefix: str) -> None:
            for name, cid, key in sorted(kids.get(parent, []), key=lambda x: x[0].lower()):
                path_str = f"{prefix}/{name}" if prefix else name
                out.append(
                    {
                        "key": key,
                        "name": name,
                        "path": path_str,
                        "depth": depth,
                        "items": count_items(cid),
                        "trashed": cid in trashed,
                    }
                )
                walk(cid, depth + 1, path_str)

        walk(None, 0, "")
    return out


def resolve_bib_paths(bib: Optional[Path] = None, cwd: Optional[Path] = None) -> list[Path]:
    return discover_bib_files(bib, cwd)
