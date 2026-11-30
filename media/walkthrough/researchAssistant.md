# The Research Assistant

A local Python service that indexes your papers (SQLite metadata + a vector index) and answers citation questions. It powers:

- the yellow/red boxes on unverified citations in the PDF viewer;
- **Find Supporting Citation in Zotero** (`Ctrl+Alt+C`);
- the `ra` command-line tool your AI agents use to find verbatim quotes.

The wizard needs **Python 3.10 or newer**. If it is not on your `PATH`, install it from [python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH* on Windows) and run the wizard again.

**Already have a library on another PC?** If your paper index lives in a synced folder (e.g. OneDrive), the wizard detects it and offers to reuse it, so nothing needs re-indexing.
