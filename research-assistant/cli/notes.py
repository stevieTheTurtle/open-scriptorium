"""Pure-stdlib helpers for LaTeX citation evidence notes and BibTeX lookups.

Designed to run in <50 ms without importing heavy RAG/embedding dependencies,
so agents can append/inspect/audit citation notes without loading large JSON or
.bib files into LLM context.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, Optional


_JSON_LINE_COMMENT = re.compile(r"(?m)^\s*//.*$")
_JSON_TRAILING_COMMA = re.compile(r",(\s*[}\]])")
_BIB_ENTRY_START = re.compile(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,")
_BIB_FIELD = re.compile(r"\s*([A-Za-z][A-Za-z0-9_-]*)\s*=\s*")

_VERBATIM_TRANS = str.maketrans({
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00a0": " ",
})
_VERBATIM_LINE_HYPHEN = re.compile(r"([A-Za-z])-\s*\r?\n\s*([a-z])")
_VERBATIM_INLINE_HYPHEN = re.compile(
    r"([A-Za-z]{2,})-\s+(?!(?:and|or|to|by|of|in|for|with|from|as|at|on|the|but|nor|yet|so|than|that|which|while|where|when)\b)([a-z]{2,})"
)


def _load_json_lenient(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        cleaned = _JSON_TRAILING_COMMA.sub(r"\1", _JSON_LINE_COMMENT.sub("", text))
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return {}
    return parsed if isinstance(parsed, dict) else {}


def find_workspace_root(start_dir: Optional[Path] = None) -> Path:
    """Walk upward from start_dir looking for .vscode/settings.json or .git."""
    cur = (start_dir or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".vscode" / "settings.json").exists():
            return candidate
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return cur


def load_workspace_settings(workspace_root: Path) -> dict[str, Any]:
    return _load_json_lenient(workspace_root / ".vscode" / "settings.json")


def _resolve_rel(workspace_root: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (workspace_root / p)


def discover_bib_files(explicit: Optional[Path] = None, cwd: Optional[Path] = None) -> list[Path]:
    if explicit is not None:
        return [explicit.resolve()] if explicit.exists() else []
    root = find_workspace_root(cwd)
    settings = load_workspace_settings(root)
    main_file = settings.get("openScriptorium.mainFile")
    search_root = _resolve_rel(root, main_file).parent if isinstance(main_file, str) and main_file.strip() else root
    excluded = {".git", "node_modules", ".scriptorium", "_Old", ".venv", "open-scriptorium"}
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(search_root):
        dirnames[:] = [d for d in dirnames if d not in excluded]
        for fname in sorted(filenames):
            if fname.lower().endswith(".bib"):
                found.append(Path(dirpath) / fname)
    if not found and search_root != root:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in excluded]
            for fname in sorted(filenames):
                if fname.lower().endswith(".bib"):
                    found.append(Path(dirpath) / fname)
    return found


def resolve_notes_file(explicit: Optional[Path] = None, cwd: Optional[Path] = None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    root = find_workspace_root(cwd)
    settings = load_workspace_settings(root)
    configured = settings.get("openScriptorium.citations.notesFile")
    if isinstance(configured, str) and configured.strip():
        return _resolve_rel(root, configured.strip())
    bibs = discover_bib_files(None, cwd)
    if bibs:
        return bibs[0].with_suffix(".notes.json")
    return root / "references.notes.json"


def resolve_status_file(explicit: Optional[Path] = None, cwd: Optional[Path] = None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    root = find_workspace_root(cwd)
    settings = load_workspace_settings(root)
    configured = settings.get("openScriptorium.citations.statusFile")
    if isinstance(configured, str) and configured.strip():
        return _resolve_rel(root, configured.strip())
    out_dir = settings.get("openScriptorium.outDir")
    out_path = _resolve_rel(root, out_dir.strip()) if isinstance(out_dir, str) and out_dir.strip() else root / ".scriptorium" / "build"
    return out_path / "citation_status.json"


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _normalize_note_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def add_note(
    notes_path: Path,
    *,
    key: str,
    quote: str,
    file_rel: str = "",
    page: Optional[str | int] = None,
    claim: str = "",
    paper_id: str = "",
    added: Optional[str] = None,
) -> dict[str, Any]:
    """Append a verbatim citation evidence note to notes_path without overwriting existing entries."""
    clean_key = key.strip().lstrip("@")
    clean_quote = quote.strip()
    if not clean_key:
        raise ValueError("citekey must not be empty")
    if not clean_quote:
        raise ValueError("quote must not be empty")

    data = _load_json_lenient(notes_path)
    existing = _normalize_note_list(data.get(clean_key))

    note: dict[str, Any] = {"quote": clean_quote}
    if page is not None and str(page).strip() != "":
        page_str = str(page).strip()
        note["page"] = int(page_str) if page_str.isdigit() else page_str
    if file_rel.strip():
        note["file"] = file_rel.strip().replace("\\", "/")
    if claim.strip():
        note["claim"] = claim.strip()
    if paper_id.strip():
        note["paper_id"] = paper_id.strip()
    note["added"] = (added or date.today().isoformat()).strip()

    for prev in existing:
        if prev.get("quote", "").strip() == clean_quote and prev.get("file", "") == note.get("file", ""):
            return {
                "key": clean_key,
                "notes_file": str(notes_path),
                "duplicate": True,
                "count": len(existing),
                "note": prev,
            }

    existing.append(note)
    data[clean_key] = existing
    _write_json_atomic(notes_path, data)
    return {
        "key": clean_key,
        "notes_file": str(notes_path),
        "duplicate": False,
        "count": len(existing),
        "note": note,
    }


def get_notes(notes_path: Path, key: str) -> list[dict[str, Any]]:
    clean_key = key.strip().lstrip("@")
    data = _load_json_lenient(notes_path)
    return _normalize_note_list(data.get(clean_key))


# ─── Fast stdlib verbatim quote verification against metadata.db ─────────────

def _normalize_for_verbatim(text: str) -> str:
    """Normalize PDF extraction artefacts so verbatim quotes match indexed chunks."""
    if not text:
        return ""
    s = text.translate(_VERBATIM_TRANS)
    s = _VERBATIM_LINE_HYPHEN.sub(r"\1\2", s)
    s = _VERBATIM_INLINE_HYPHEN.sub(r"\1\2", s)
    # Remove soft hyphens and collapse all whitespace
    s = s.replace("\u00ad", "")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def resolve_metadata_db_path(explicit: Optional[Path] = None) -> Optional[Path]:
    """Locate the active Research Assistant SQLite metadata.db using stdlib only."""
    if explicit is not None:
        p = explicit.expanduser().resolve()
        return p if p.exists() else None

    ra_root = Path(__file__).resolve().parent.parent
    data_dir: Optional[Path] = None
    env_dir = os.environ.get("RA_DATA_DIR", "").strip()
    if env_dir:
        data_dir = Path(env_dir).expanduser().resolve()
    else:
        cfg_path = (
            Path(os.environ["RA_CONFIG_PATH"]).expanduser()
            if os.environ.get("RA_CONFIG_PATH")
            else ra_root / "config.yaml"
        )
        if cfg_path.exists():
            try:
                text = cfg_path.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"^\s*data_dir:\s*(.+?)\s*$", text, re.M)
                if m:
                    raw_val = m.group(1).strip().strip("\"'")
                    if raw_val and not raw_val.startswith("#"):
                        cand = Path(raw_val).expanduser()
                        data_dir = cand if cand.is_absolute() else (cfg_path.parent / cand).resolve()
            except Exception:
                pass
        if data_dir is None:
            data_dir = (ra_root / "data").resolve()

    active_name = "default"
    active_file = data_dir / ".active_collection"
    if active_file.exists():
        try:
            raw_active = active_file.read_text(encoding="utf-8").strip()
            if raw_active:
                active_name = raw_active
        except Exception:
            pass

    candidates = [data_dir / "collections" / active_name / "metadata.db"]
    if active_name != "Zotero":
        candidates.append(data_dir / "collections" / "Zotero" / "metadata.db")
    candidates.append(data_dir / "metadata.db")

    for cand in candidates:
        if cand.exists():
            return cand
    return None


def _resolve_paper_id_in_conn(conn: sqlite3.Connection, *, paper_id: str = "", key: str = "") -> Optional[str]:
    pid = paper_id.strip()
    if pid:
        row = conn.execute("SELECT id FROM papers WHERE id = ?", (pid,)).fetchone()
        if row:
            return str(row[0])
        if len(pid) >= 6:
            rows = conn.execute("SELECT id FROM papers WHERE id LIKE ? LIMIT 2", (f"{pid}%",)).fetchall()
            if len(rows) == 1:
                return str(rows[0][0])

    clean_key = key.strip().lstrip("@").lower()
    if clean_key:
        target_tag = f"@{clean_key}"
        for row in conn.execute("SELECT id, tags FROM papers"):
            raw_tags = row[1]
            if not raw_tags:
                continue
            try:
                tags = json.loads(raw_tags)
            except Exception:
                continue
            if isinstance(tags, list):
                for t in tags:
                    if isinstance(t, str) and t.strip().lower() == target_tag:
                        return str(row[0])
    return None


def verify_quote_in_paper(
    quote: str,
    *,
    key: str = "",
    paper_id: str = "",
    page: Optional[str | int] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Verify that `quote` appears verbatim in the indexed chunks of the cited paper."""
    norm_quote = _normalize_for_verbatim(quote)
    if not norm_quote:
        return {"checked": False, "matched": False, "reason": "Empty quote."}

    db = resolve_metadata_db_path(db_path)
    if db is None:
        return {"checked": False, "matched": False, "reason": "No local Research Assistant database found."}

    try:
        conn = sqlite3.connect(str(db))
        try:
            resolved_pid = _resolve_paper_id_in_conn(conn, paper_id=paper_id, key=key)
            if not resolved_pid:
                return {
                    "checked": False,
                    "matched": False,
                    "reason": f"Paper not found in local index ({paper_id or ('@' + key.lstrip('@'))}).",
                }
            rows = conn.execute(
                "SELECT page_number, chunk_index, content FROM chunks WHERE paper_id = ? ORDER BY page_number, chunk_index",
                (resolved_pid,),
            ).fetchall()
        finally:
            conn.close()
    except Exception as exc:
        return {"checked": False, "matched": False, "reason": f"Database read error: {exc}"}

    if not rows:
        return {
            "checked": False,
            "matched": False,
            "paper_id": resolved_pid,
            "reason": "Indexed paper has no text chunks.",
        }

    norm_chunks = [(int(r[0] or 0), _normalize_for_verbatim(r[2] or "")) for r in rows]
    matched_pages_set: set[int] = set()
    for pg, text in norm_chunks:
        if norm_quote in text:
            matched_pages_set.add(pg)

    # Also check across adjacent chunk boundaries (in case a quote spans two chunks)
    if not matched_pages_set and len(norm_chunks) > 1:
        for i in range(len(norm_chunks) - 1):
            pg_a, text_a = norm_chunks[i]
            pg_b, text_b = norm_chunks[i + 1]
            if norm_quote in f"{text_a} {text_b}":
                matched_pages_set.add(pg_a)
                if pg_b != pg_a:
                    matched_pages_set.add(pg_b)

    matched_pages = sorted(matched_pages_set)
    matched = bool(matched_pages)

    expected_page: Optional[int] = None
    if page is not None:
        ps = str(page).strip()
        if ps.isdigit():
            expected_page = int(ps)

    page_matches = True if (expected_page is None or not matched) else (expected_page in matched_pages)
    warning = ""
    if not matched:
        warning = f"Quote not found verbatim in indexed paper {resolved_pid[:8]} (check wording or PDF extraction)."
    elif not page_matches:
        pages_str = ", ".join(str(p) for p in matched_pages)
        warning = f"Quote found verbatim on p.{pages_str}, not p.{expected_page}."

    return {
        "checked": True,
        "matched": matched,
        "paper_id": resolved_pid,
        "matched_pages": matched_pages,
        "page_matches": page_matches,
        "warning": warning,
    }


def verify_notes_file(
    notes_path: Path,
    *,
    key: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Verify all notes (or one citekey's notes) in `notes_path` against metadata.db."""
    data = _load_json_lenient(notes_path)
    target_key = key.strip().lstrip("@") if key else None

    verified = 0
    page_mismatches: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    unchecked: list[dict[str, Any]] = []
    total = 0

    for k, raw_val in data.items():
        if k.startswith("_"):
            continue
        if target_key and k != target_key:
            continue
        for idx, note in enumerate(_normalize_note_list(raw_val), 1):
            quote = str(note.get("quote") or "").strip()
            if not quote:
                continue
            total += 1
            res = verify_quote_in_paper(
                quote,
                key=k,
                paper_id=str(note.get("paper_id") or ""),
                page=note.get("page"),
                db_path=db_path,
            )
            entry = {
                "key": k,
                "index": idx,
                "file": note.get("file", ""),
                "page": note.get("page"),
                "quote": quote[:120] + ("..." if len(quote) > 120 else ""),
                **res,
            }
            if not res.get("checked"):
                unchecked.append(entry)
            elif not res.get("matched"):
                unmatched.append(entry)
            elif not res.get("page_matches"):
                page_mismatches.append(entry)
            else:
                verified += 1

    return {
        "notes_file": str(notes_path),
        "summary": {
            "total_notes": total,
            "verified": verified,
            "page_mismatches": len(page_mismatches),
            "unmatched": len(unmatched),
            "unchecked": len(unchecked),
        },
        "page_mismatches": page_mismatches,
        "unmatched": unmatched,
        "unchecked": unchecked,
    }


# ─── BibTeX parser ───────────────────────────────────────────────────────────

def _read_bib_value(text: str, start: int) -> tuple[str, int]:
    n = len(text)
    i = start
    while i < n and text[i].isspace():
        i += 1
    if i >= n:
        return "", i
    if text[i] == "{":
        depth = 0
        for j in range(i, n):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return text[i + 1 : j], j + 1
        return text[i + 1 :], n
    if text[i] == '"':
        depth = 0
        for j in range(i + 1, n):
            ch = text[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif ch == '"' and depth == 0:
                return text[i + 1 : j], j + 1
        return text[i + 1 :], n
    j = i
    while j < n and text[j] not in ",}\r\n\t ":
        j += 1
    return text[i:j], j


def parse_bib_entries(text: str) -> dict[str, dict[str, Any]]:
    """Parse BibTeX entries into {citekey: {type, fields, raw}}."""
    entries: dict[str, dict[str, Any]] = {}
    n = len(text)
    for m in _BIB_ENTRY_START.finditer(text):
        entry_type = m.group(1).lower()
        if entry_type in {"comment", "string", "preamble"}:
            continue
        key = m.group(2)
        brace_open = text.find("{", m.start())
        depth = 0
        entry_end = n
        for idx in range(brace_open, n):
            if text[idx] == "{":
                depth += 1
            elif text[idx] == "}":
                depth -= 1
                if depth == 0:
                    entry_end = idx + 1
                    break

        fields: dict[str, str] = {}
        i = m.end()
        while i < entry_end - 1:
            fm = _BIB_FIELD.match(text, i)
            if not fm:
                break
            val, next_i = _read_bib_value(text, fm.end())
            fields[fm.group(1).lower()] = re.sub(r"\s+", " ", val).strip()
            i = next_i
            while i < entry_end - 1 and text[i].isspace():
                i += 1
            if i < entry_end - 1 and text[i] == ",":
                i += 1
            else:
                break

        entries[key] = {
            "key": key,
            "type": entry_type,
            "fields": fields,
            "raw": text[m.start() : entry_end].strip(),
        }
    return entries


def get_bib_entry(bib_paths: list[Path], key: str) -> Optional[dict[str, Any]]:
    clean_key = key.strip().lstrip("@")
    for bp in bib_paths:
        if not bp.exists():
            continue
        entries = parse_bib_entries(bp.read_text(encoding="utf-8", errors="replace"))
        if clean_key in entries:
            entry = entries[clean_key]
            entry["bib_file"] = str(bp)
            return entry
    return None


def audit_citations(
    notes_path: Optional[Path],
    status_path: Optional[Path],
    bib_paths: list[Path],
) -> dict[str, Any]:
    """Cross-check BibTeX keys, citation evidence notes, and citation_status.json."""
    bib_keys: set[str] = set()
    for bp in bib_paths:
        if bp.exists():
            bib_keys.update(parse_bib_entries(bp.read_text(encoding="utf-8", errors="replace")).keys())

    notes_raw = _load_json_lenient(notes_path) if notes_path else {}
    note_keys: set[str] = {
        k for k, v in notes_raw.items()
        if not k.startswith("_") and len(_normalize_note_list(v)) > 0
    }

    status_raw = _load_json_lenient(status_path) if status_path else {}
    status_map = status_raw.get("citations") if isinstance(status_raw.get("citations"), dict) else status_raw
    if not isinstance(status_map, dict):
        status_map = {}

    all_keys = sorted(bib_keys | {k for k in status_map if not k.startswith("_")})
    indexed_without_notes: list[str] = []
    yellow_secondhand: list[str] = []
    red_unsourced: list[str] = []
    unknown_without_notes: list[str] = []
    with_notes: list[str] = []

    for k in all_keys:
        has_note = k in note_keys
        if has_note:
            with_notes.append(k)
        st = status_map.get(k) if isinstance(status_map.get(k), dict) else None
        if st is None:
            if not has_note:
                unknown_without_notes.append(k)
            continue
        indexed = st.get("indexed")
        cited_in = st.get("citedIn") or st.get("cited_in")
        if indexed is True:
            if not has_note:
                indexed_without_notes.append(k)
        elif indexed is False:
            count = cited_in.get("count", 0) if isinstance(cited_in, dict) else 0
            if count > 0:
                yellow_secondhand.append(k)
            else:
                red_unsourced.append(k)
        elif not has_note:
            unknown_without_notes.append(k)

    notes_without_bib = sorted(note_keys - bib_keys) if bib_keys else []

    return {
        "notes_file": str(notes_path) if notes_path else None,
        "status_file": str(status_path) if status_path else None,
        "bib_files": [str(p) for p in bib_paths],
        "summary": {
            "total_keys": len(all_keys),
            "with_notes": len(with_notes),
            "indexed_without_notes": len(indexed_without_notes),
            "yellow_secondhand": len(yellow_secondhand),
            "red_unsourced": len(red_unsourced),
            "unknown_without_notes": len(unknown_without_notes),
        },
        "indexed_without_notes": indexed_without_notes,
        "yellow_secondhand": yellow_secondhand,
        "red_unsourced": red_unsourced,
        "unknown_without_notes": unknown_without_notes,
        "notes_without_bib": notes_without_bib,
    }
