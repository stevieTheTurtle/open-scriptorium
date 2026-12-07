---
name: citation-evidence
description: >-
  Required whenever a .tex or .bib file gains, changes or is checked for a
  citation (\cite, \citep, \citet, \citealp, ...): every new citation must be
  backed by a verbatim quote from the user's local paper library, recorded in
  references.notes.json in the same edit. Searches that library with the
  low-token `ra` CLI (optional MCP fallback). Also use to answer literature
  questions from the user's papers, to look up BibTeX entries, or to audit
  unverified (yellow/red) citations in Open Scriptorium. Never invent quotes or
  BibTeX fields; query arXiv only when asked.
---

# Citation Evidence & Research Assistant Workflow (CLI-First)

You have access to the user's local paper knowledge base and citation evidence
helpers via the **`ra` CLI** (`{{RA_CLI_CMD}}`). When Open Scriptorium's warm
daemon is running, `ra` responds in ~50 ms; otherwise it falls back cleanly to
direct local execution.

*(Fallback: if shell access is unavailable and the user enabled `openScriptorium.researchAssistant.mcpFallback`, equivalent tools are exposed via the `research-assistant` MCP server.)*

## CLI Commands

Use `--compact` / `--top-k` to keep outputs tight and save tokens.

### Local Paper Library
- `{{RA_CLI_CMD}} search "<query>" -k 5 --compact` — Compact hybrid semantic + BM25 search returning `@citekey`, `Paper ID`, and `[p.N]` verbatim excerpts.
- `{{RA_CLI_CMD}} search "<query>" -k 8 --context` — Full `[Ref N]` + `--- REFERENCES BLOCK ---` format for answering literature questions directly in chat.
  - **Pushdown filters** (pushed directly into ChromaDB & SQLite FTS5 before ranking): `--citekey <key>` (repeatable or CSV, with/without `@`), `--paper-id <id_or_prefix>`, `--tag <tag_or_coll:Folder>` (repeatable; parent `coll:` matches subcollections), `--author <substr>`, `--year <YYYY>`, `--year-from <YYYY>`, `--year-to <YYYY>`.
  - **Retrieval knobs**: `--mode hybrid|semantic|bm25` (use `bm25` for exact acronyms/symbols/author terms, `semantic` for paraphrases), `--semantic-weight <float>`, `--bm25-weight <float>`, `--rrf-k <int>`, `--recall-k <int>`, `--rerank` (local CrossEncoder reranking for higher precision), `--max-chunks <N>`, `--max-chars <N>`.
- `{{RA_CLI_CMD}} find-support "<claim>" -k 8` — Hybrid recall + local CrossEncoder reranker + sentence-level verbatim quote extractor (supports `--citekey`, `--paper-id`, `--tag`, `--author`, `--year*`, `--mode`, `--recall-k`, `--per-paper <N>`, and `--no-rerank`). When filtered to a single paper (`--citekey <key>`), automatically returns up to `k` distinct passages across pages so you can compare candidates.
- `{{RA_CLI_CMD}} chunks <paper_id|@citekey> [--page N | --page-from N --page-to M]` — Read full verbatim indexed chunks for specific pages of a known paper (useful when a search excerpt is truncated, uses an undefined acronym, or crosses a chunk boundary). In PowerShell, quote `'@citekey'` or pass the paper ID so `@` is not treated as a splat.
- `{{RA_CLI_CMD}} detail <paper_id|@citekey>` — Full paper metadata & abstract.
- `{{RA_CLI_CMD}} list [--tag <tag>] [--year <YYYY>] --compact` — Browse indexed papers.
- `{{RA_CLI_CMD}} add <pdf_path> [--tags "a,b"]` — Index a local PDF.
- `{{RA_CLI_CMD}} status` — Paper/chunk counts and daemon health.

### Citation Evidence & BibTeX Helpers (Instant — No Need to Read Full JSON/.bib!)
- `{{RA_CLI_CMD}} notes add --key <citekey> --quote "<1-2 verbatim sentences>" --page <N> --file "<rel.tex>" --claim "<supported phrase>" --paper-id "<id>"`
  - Auto-discovers `openScriptorium.citations.notesFile` from `.vscode/settings.json` (or `<bib>.notes.json`), appends safely without overwriting existing notes, keeps JSON valid, and automatically verifies the quote verbatim and page number against the local paper index (pass `--strict` to fail on mismatch, or `--no-verify` to skip).
- `{{RA_CLI_CMD}} notes get <citekey>` — Inspect existing notes for one citekey.
- `{{RA_CLI_CMD}} notes verify [--key <citekey>]` — Verify verbatim quotes and page numbers in `references.notes.json` against the indexed paper chunks.
- `{{RA_CLI_CMD}} notes audit` — Cross-check `.bib`, `references.notes.json`, and `citation_status.json` (lists indexed keys missing notes, yellow second-hand keys, and red unsourced keys).
- `{{RA_CLI_CMD}} bib get <citekey>` — Print a single BibTeX entry without loading the entire `.bib` file.

### Online arXiv Discovery (Only When Explicitly Requested)
- `{{RA_CLI_CMD}} arxiv search "<query>" -n 10`
- `{{RA_CLI_CMD}} arxiv fetch <arxiv_id> [--add --tags "..."]`

## Mandatory Rule: Every New LaTeX Citation Needs Verbatim Evidence

Whenever you add a `\cite{key}` (`\citep`, `\citet`, `\citealp`, etc.) to any
`.tex` file, in the **same turn**, record a verbatim evidence note with
`{{RA_CLI_CMD}} notes add ...` (targeting `openScriptorium.citations.notesFile`,
e.g. `notes/references.notes.json`):

```json
{
  "citekey": [
    {
      "quote": "<1-2 sentences copied VERBATIM from the cited paper that support the claim>",
      "page": 12,
      "file": "chapters/background.tex",
      "claim": "<the prose phrase the citation supports>",
      "paper_id": "<research-assistant Paper ID>",
      "added": "YYYY-MM-DD"
    }
  ]
}
```

### Strict Guidelines

1. **Retrieve and compare candidates first**: For discovering papers, run `{{RA_CLI_CMD}} search "<query>" -k 5 --compact` or `{{RA_CLI_CMD}} find-support "<claim>" -k 8`. When verifying a claim against a known paper, run `{{RA_CLI_CMD}} find-support "<claim>" --citekey <key> -k 5` (which returns multiple passages across pages) and inspect candidate pages with `{{RA_CLI_CMD}} chunks <paper_id> --page-from N --page-to M` whenever a snippet is truncated or relies on earlier context. Never stop at the first snippet if a cleaner passage exists elsewhere in the paper.
2. **Copy quotes verbatim and verify**: Never paraphrase, summarize, or invent a quote. Only repair obvious PDF extraction artefacts (newline or inline line-break hyphens like `inter-\naction` or `con- tains` -> `contains`, or broken ligatures such as `ﬁ` -> `fi`). Check the verbatim verification output from `ra notes add`; if it warns of a quote or page mismatch, fix the wording or `--page` immediately.
3. **Require a self-contained, claim-specific passage**: Choose 1–2 sentences that directly support the specific thesis clause being made, not merely the paper's general topic. Avoid quotes containing undefined paper-internal acronyms or dangling pronouns (`"This shows..."`, `"They found..."`) unless defined inside the same excerpt; check adjacent pages via `ra chunks` for a self-contained alternative. If the closest passage only loosely supports the claim, tell the user explicitly.
4. **Match each distinct claim with its own note**: Open Scriptorium's PDF viewer selects notes by both `file` and `claim`, so when the same paper backs different claims (even in the same `.tex` file), record a separate note per claim and copy a verbatim substring of the enclosing `.tex` clause into `--claim`. Always append via `ra notes add` (never overwrite existing notes; preserve `_`-prefixed comment keys).
5. **BibTeX entries from Zotero / verified sources only**: Never fabricate BibTeX fields from memory. If a paper is missing from the library / Zotero, leave it out and inform the user.
6. **Unindexed or garbled PDFs**: If a cited paper is not in the Research Assistant index (yellow/red in the PDF viewer) or its extracted text is garbled (scanned PDF, poster), do not invent a note; list those citekeys in your reply for manual verification.

## Answering General Research Questions (Non-LaTeX)

When answering literature questions directly in chat using `{{RA_CLI_CMD}} search "<query>" --context`:
- Cite every claim inline as `[Ref N]` matching the evidence block number.
- Copy the `--- REFERENCES BLOCK ---` verbatim under `## References` at the end of your answer.
- Clearly distinguish local library results (`ra search`) from online arXiv results (`ra arxiv search`).
