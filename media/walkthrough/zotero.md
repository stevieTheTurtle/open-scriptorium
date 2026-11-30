# Zotero

The Research Assistant reads your Zotero data folder (the one containing `zotero.sqlite`) directly and never writes to it. It is detected automatically in the usual places, including OneDrive; otherwise set `openScriptorium.researchAssistant.zoteroDir`.

Give each item a **Citation Key** in Zotero (for example with Better BibTeX) so that `\cite{key}` in your thesis matches the paper in the index.

New PDFs are picked up within seconds by a lightweight watcher on Zotero's `storage/` folder; metadata edits are picked up at the next sync.
