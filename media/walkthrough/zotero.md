# Zotero

The Research Assistant reads your Zotero data folder (the one containing `zotero.sqlite`) directly and never writes to it. It is detected automatically from Zotero's own preferences and common folders (including OneDrive); otherwise set `openScriptorium.researchAssistant.zoteroDir`.

**Recommended for LaTeX (Zotero 10+):** install [Better BibTeX](https://retorque.re/zotero-better-bibtex/installation/) so every new paper automatically gets a native **Citation Key** (and optional auto-exported `.bib`). Even without Better BibTeX, Open Scriptorium verifies citations by DOI, arXiv ID, and title + author, and ships the `zotero-library` agent skill (`ra zotero`) to backfill missing keys or organize collections safely.

New PDFs are picked up within seconds by a lightweight watcher on Zotero's `storage/` folder; metadata edits are picked up at the next sync.
