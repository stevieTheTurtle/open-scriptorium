---
name: zotero-library
description: >-
  Inspect and safely maintain a Zotero 10+ library via the `ra zotero` CLI:
  align missing native Citation Keys to a project's .bib file, clean garbled
  PDF-extracted titles, generate automatic keys when Better BibTeX is not
  installed, and view or reorganize collections. Use when citations stay
  red/yellow even though the PDF is in Zotero, when new Zotero items show no
  @citekey in `ra`, or when asked to create, rename, move, populate, or trash
  Zotero collections. Never writes zotero.sqlite directly and never deletes
  items or PDFs; every write is a guarded script the user runs inside Zotero
  after explicit approval.
---

# Zotero Library Maintenance (Zotero 10+)

Targets **Zotero 10+** (native **Citation Key** field). Better BibTeX is
recommended for automatic key generation and `.bib` export, because on Zotero
10+ it writes directly into Zotero's native `Citation Key` field. This skill
handles everything Better BibTeX does not—aligning legacy `.bib` keys, cleaning
broken PDF titles, auto-keying libraries without plugins, and reorganizing
collections.

All bulk reads go through the **`ra` CLI** (`{{RA_CLI_CMD}} zotero ...`), which
auto-detects the Zotero data directory and workspace `.bib` files and reads
only from a temporary copy of `zotero.sqlite` (+ `-wal`).

### Live spot-checks (optional)
If Zotero is running with **Settings › Advanced › Allow other applications on
this computer to communicate with Zotero** enabled (read-only Local API), you
can verify edits live against `http://127.0.0.1:23119/api/users/0/<path>`
(`collections`, `collections/<KEY>/items/top`, `items/<KEY>`, `items?q=<text>`).
Check availability with `{{RA_CLI_CMD}} zotero info`.

## Hard Rules

1. **Never write `zotero.sqlite`** (or its `-wal`/`-journal`), and never touch
   `storage/`. Zotero caches and syncs the database; external writes corrupt it.
2. **Never delete items, attachments, or PDFs.** Never emit `item.eraseTx()`,
   `item.deleted = true`, `collection.eraseTx({ deleteItems: true })`, or
   "Delete Collection and Items". Removing an item *from a collection* is safe
   because the item remains in the library.
3. **Collections: ask first, every time.** Before creating, renaming, moving,
   filling/emptying, or trashing any collection, show the user the exact plan
   (names, keys, item counts, before → after) and wait for an explicit yes.
4. **Guarded scripts + undo only.** Every write is a JavaScript snippet the user
   pastes in **Zotero › Tools › Developer › Run JavaScript** with **"Run as
   async function"** ticked. Scripts verify current state before modifying an
   item, skip mismatches, and log every action. Always provide a matching undo
   script (and `DRY_RUN = true` first for collection edits).
5. **Collection deletion = Trash only** (`d.deleted = true`, restorable from
   Zotero's Trash; items stay untouched).
6. **Never invent bibliographic metadata.** Clean titles come from the paper
   itself (`{{RA_CLI_CMD}} detail <id>` / PDF first page) or the project `.bib`.

## CLI Commands (`{{RA_CLI_CMD}} zotero`)

| Command | Does |
|---|---|
| `{{RA_CLI_CMD}} zotero info` | Shows detected Zotero folder, citation-key coverage, collection count, and Local API reachability |
| `{{RA_CLI_CMD}} zotero scan [--all] [--days 7] [--out items.json]` | PDF-bearing items missing a native Citation Key |
| `{{RA_CLI_CMD}} zotero match [items.json] [--bib file.bib] [--all] [--out mapping.json]` | Matches keyless items to workspace `.bib` entries by DOI, arXiv ID, or title + author (`OK` / `REVIEW`, flags already-taken keys) |
| `{{RA_CLI_CMD}} zotero citekeys-js <mapping.json> <out_dir> [--accept KEY,...] [--titles titles.json]` | Generates guarded `apply_citekeys.js` + `undo_citekeys.js` |
| `{{RA_CLI_CMD}} zotero autokeys <out_dir> [--bib file.bib] [--exclude KEY,...]` | Generates Better-BibTeX-style keys (`firstauthorThreeTitleWordsYear`) for remaining keyless items (`apply_autokeys.js` + `undo_autokeys.js`) |
| `{{RA_CLI_CMD}} zotero collections` | Prints the collection tree with keys, live item counts, and trash flags |

Pass `--zotero-dir <path>` only if auto-detection needs an override. Write
temporary JSON and `.js` outputs into a scratch/temp folder, never into the
user's LaTeX source directory.

## Workflow A: Align Citation Keys & Clean Broken Titles

Use when PDFs are in Zotero and indexed, yet citations stay unverified
(red/yellow) or items lack `@citekey` in `ra`.

1. Run `{{RA_CLI_CMD}} zotero match --all --out <tmp>/mapping.json`.
   - `OK` lines matched by exact DOI, exact arXiv ID, or `score >= 0.95` +
     first-author surname (with an unused key).
   - Inspect every `REVIEW` line against `{{RA_CLI_CMD}} detail <id>` and
     `{{RA_CLI_CMD}} bib get <key>`: accept genuine matches (e.g. arXiv vs.
     published title) with `--accept`; skip chapters vs. whole books or
     different papers by the same authors, and flag `[KEY TAKEN]` clashes.
2. If any Zotero titles are clearly broken (HTML tags, mojibake, ALL CAPS,
   split words), write `<tmp>/titles.json` mapping `{"<ZOTERO_KEY>": "<Clean Title>"}`.
3. Generate scripts:
   `{{RA_CLI_CMD}} zotero citekeys-js <tmp>/mapping.json <tmp>/js [--accept K1,K2] [--titles <tmp>/titles.json]`
4. Syntax-check both generated scripts if `node` is available, summarize the
   planned edits for the user, and hand them `<tmp>/js/apply_citekeys.js` to run
   in **Zotero › Tools › Developer › Run JavaScript** (*Run as async function*).
5. After the user runs it:
   - Verify via the Local API (`items/<KEY>`) or `{{RA_CLI_CMD}} zotero info`.
   - Trigger **Open Scriptorium: Sync Zotero Library** (or run `ra-zotero-sync`)
     and recompile / refresh citation status to confirm unverified citations clear.

## Workflow A2: Auto-Generate Keys (Libraries Without Better BibTeX)

If the user does not use Better BibTeX and wants keys on papers not yet in a
`.bib` file:

1. Run Workflow A first so existing `.bib` citations get their exact manuscript
   keys rather than newly generated ones.
2. Run `{{RA_CLI_CMD}} zotero autokeys <tmp>/js [--exclude K1,K2]`.
3. Any `[CLASH - check duplicate]` line (e.g. `...2023a`) usually indicates a
   duplicate item in Zotero—exclude it and ask the user to merge duplicates
   manually in Zotero (*Duplicate Items › Merge*).
4. Show the list and hand over `<tmp>/js/apply_autokeys.js` (+ `undo_autokeys.js`).

## Workflow B: Reorganize Collections

1. Inspect the current tree with `{{RA_CLI_CMD}} zotero collections` (and live
   membership via Local API `/api/users/0/collections/<KEY>/items/top` if needed).
2. Present the exact before → after plan (Rule 3) and wait for explicit approval.
3. Generate a guarded script starting with `const DRY_RUN = true;` so the user
   can preview the log before flipping it to `false`, plus an inverse undo script:

```js
const DRY_RUN = true;
const lib = Zotero.Libraries.userLibraryID;
const log = [];
const col = (key) => Zotero.Collections.getByLibraryAndKey(lib, key);
const item = (key) => Zotero.Items.getByLibraryAndKeyAsync(lib, key);

// Create (parentKey optional):
// const c = new Zotero.Collection(); c.libraryID = lib; c.name = "NEW"; c.parentKey = "PARENTKEY";
// log.push("create " + c.name); if (!DRY_RUN) { await c.saveTx(); log.push("  key " + c.key); }

// Rename / move (parentKey = false moves to top level):
// const r = col("COLKEY"); log.push("rename " + r.name + " -> NEW");
// if (!DRY_RUN) { r.name = "NEW"; await r.saveTx(); }

// Add / remove item from collection (never deletes item from library):
// const it = await item("ITEMKEY"); const target = col("COLKEY");
// log.push("add " + it.getField("title") + " -> " + target.name);
// if (!DRY_RUN) { it.addToCollection(target.id); await it.saveTx(); }

// Move collection to Trash (restorable; items remain in library):
// const d = col("COLKEY"); log.push("trash " + d.name + " (" + d.getChildItems(false).length + " items stay in library)");
// if (!DRY_RUN) { d.deleted = true; await d.saveTx(); }

return (DRY_RUN ? "DRY RUN\n" : "") + log.join(String.fromCharCode(10));
```

4. Re-run `{{RA_CLI_CMD}} zotero collections` afterwards to verify the result.
