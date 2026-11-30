# Compile and navigate

- `Ctrl+Enter` compiles; by default the document also recompiles on save.
- `Ctrl+Alt+→` jumps from the cursor to the PDF. If nothing has been compiled yet, it compiles first.
- Double-click in the PDF (or `Ctrl+Alt+←`) jumps back to the source.

The PDF and SyncTeX data go to `.scriptorium/build/` (configurable with `openScriptorium.outDir`). Errors appear in the Problems panel and the **Open Scriptorium** output channel.
