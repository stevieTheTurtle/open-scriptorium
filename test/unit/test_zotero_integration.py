"""Unit tests for Zotero 10+ identifier extraction, DOI/arXiv/title citation matching, and ra zotero helpers."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RA_ROOT = ROOT / "research-assistant"
sys.path.insert(0, str(RA_ROOT))
sys.path.insert(0, str(RA_ROOT / "scripts"))

import citation_status  # noqa: E402
from cli import zotero as zot  # noqa: E402


def _make_fake_zotero(root: Path) -> Path:
    zdir = root / "zotero"
    (zdir / "storage" / "ATT1").mkdir(parents=True)
    (zdir / "storage" / "ATT2").mkdir(parents=True)
    (zdir / "storage" / "ATT3").mkdir(parents=True)
    (zdir / "storage" / "ATT1" / "paper1.pdf").write_bytes(b"%PDF-1.4")
    (zdir / "storage" / "ATT2" / "paper2.pdf").write_bytes(b"%PDF-1.4")
    (zdir / "storage" / "ATT3" / "paper3.pdf").write_bytes(b"%PDF-1.4")

    db = zdir / "zotero.sqlite"
    conn = sqlite3.connect(str(db))
    conn.executescript(
        """
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, key TEXT);
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, linkMode INTEGER, contentType TEXT, path TEXT);
        CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT);
        CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, creatorTypeID INTEGER, orderIndex INTEGER);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, key TEXT, collectionName TEXT, parentCollectionID INTEGER);
        CREATE TABLE deletedCollections (collectionID INTEGER PRIMARY KEY);
        CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);

        INSERT INTO itemTypes VALUES (1, 'journalArticle'), (2, 'attachment');
        INSERT INTO creatorTypes VALUES (1, 'author');
        INSERT INTO fields VALUES
          (1, 'title'), (2, 'date'), (3, 'citationKey'), (4, 'DOI'),
          (5, 'url'), (6, 'extra'), (7, 'abstractNote'), (8, 'archiveLocation'), (9, 'callNumber');

        -- Item 1: keyed item
        INSERT INTO items VALUES (10, 1, 'ZKEY1'), (11, 2, 'ATT1');
        INSERT INTO itemAttachments VALUES (11, 10, 0, 'application/pdf', 'storage:paper1.pdf');
        INSERT INTO creators VALUES (1, 'Ashish', 'Vaswani');
        INSERT INTO itemCreators VALUES (10, 1, 1, 0);
        INSERT INTO itemDataValues VALUES
          (1, 'Attention Is All You Need'), (2, '2017'), (3, 'vaswani2017attention'),
          (4, 'https://arxiv.org/abs/1706.03762v7');
        INSERT INTO itemData VALUES (10, 1, 1), (10, 2, 2), (10, 3, 3), (10, 5, 4);

        -- Item 2: keyless item with DOI and garbled HTML title
        INSERT INTO items VALUES (20, 1, 'ZKEY2'), (21, 2, 'ATT2');
        INSERT INTO itemAttachments VALUES (21, 20, 0, 'application/pdf', 'storage:paper2.pdf');
        INSERT INTO creators VALUES (2, 'Shunyu', 'Yao');
        INSERT INTO itemCreators VALUES (20, 2, 1, 0);
        INSERT INTO itemDataValues VALUES
          (5, '<b>REAC T</b>: Synergizing Reasoning and Acting in Language Models'),
          (6, '2023'),
          (7, '10.48550/arXiv.2210.03629');
        INSERT INTO itemData VALUES (20, 1, 5), (20, 2, 6), (20, 4, 7);

        -- Item 3: keyless item with standard DOI only
        INSERT INTO items VALUES (30, 1, 'ZKEY3'), (31, 2, 'ATT3');
        INSERT INTO itemAttachments VALUES (31, 30, 0, 'application/pdf', 'storage:paper3.pdf');
        INSERT INTO creators VALUES (3, 'Jane', 'Doe');
        INSERT INTO itemCreators VALUES (30, 3, 1, 0);
        INSERT INTO itemDataValues VALUES
          (8, 'Published Venue Title That Differs From Preprint'),
          (9, '2024'),
          (10, 'https://doi.org/10.1145/3544548.3580963');
        INSERT INTO itemData VALUES (30, 1, 8), (30, 2, 9), (30, 4, 10);

        -- Collections (nested + trashed)
        INSERT INTO collections VALUES (1, 'COL1', 'Thesis', NULL), (2, 'COL2', 'Ch2', 1), (3, 'COL3', 'Old', NULL);
        INSERT INTO deletedCollections VALUES (3);
        INSERT INTO collectionItems VALUES (1, 10), (2, 20), (2, 30);
        """
    )
    conn.commit()
    conn.close()
    return zdir


def _make_fake_ra_db(path: Path, rows: list[tuple[str, list[str], list[str]]]) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE papers (id TEXT, title TEXT, tags TEXT, authors TEXT, status TEXT)")
    for i, (title, tags, authors) in enumerate(rows, 1):
        conn.execute(
            "INSERT INTO papers VALUES (?, ?, ?, ?, 'indexed')",
            (f"p{i}", title, json.dumps(tags), json.dumps(authors)),
        )
    conn.commit()
    conn.close()


class CitationMatchingTests(unittest.TestCase):
    def test_doi_arxiv_and_html_split_title_matching(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "metadata.db"
            _make_fake_ra_db(
                db,
                [
                    (
                        "<b>REAC T</b>: Synergizing Reasoning and Acting in Language Models",
                        ["doi:10.48550/arxiv.2210.03629"],
                        ["Shunyu Yao"],
                    ),
                    (
                        "Published Venue Title That Differs Completely",
                        ["doi:10.1145/3544548.3580963"],
                        ["Jane Doe"],
                    ),
                    (
                        "<b>JARVIS</b>-1: Open-World Multi-Task Agents with Memory-Augmented Multimodal Language Models",
                        [],
                        ["Zihao Wang"],
                    ),
                    (
                        "REAC T: Synergizing Reasoning and Acting in Language Models",
                        [],
                        ["Shunyu Yao"],
                    ),
                ],
            )
            ra = citation_status.load_ra_index(db)
            assert ra is not None

            # 1. Exact DOI match even when citekey & title differ completely
            self.assertTrue(
                citation_status.is_indexed(
                    "doe2024preprint",
                    "Original Preprint Title",
                    "Doe, Jane",
                    ra,
                    bib_entry={"doi": "https://doi.org/10.1145/3544548.3580963."},
                )
            )
            # 2. arXiv ID match bridging DataCite DOI 10.48550/arXiv.* <-> BibTeX eprint
            self.assertTrue(
                citation_status.is_indexed(
                    "yao2022react",
                    "Completely Different Working Title",
                    "Yao, Shunyu",
                    ra,
                    bib_entry={"eprint": "2210.03629v3", "archiveprefix": "arXiv"},
                )
            )
            # 3. HTML tags stripped cleanly during title normalization
            self.assertTrue(
                citation_status.is_indexed(
                    "wang2023jarvis",
                    "JARVIS-1: Open-World Multi-Task Agents with Memory-Augmented Multimodal Language Models",
                    "Wang, Zihao",
                    ra,
                )
            )
            # 4. Split-word title ("REAC T") matches "ReAct" when author matches, rejected for wrong author
            self.assertTrue(
                citation_status.is_indexed(
                    "yao2022react_noids",
                    "ReAct: Synergizing Reasoning and Acting in Language Models",
                    "Yao, Shunyu",
                    ra,
                )
            )
            self.assertFalse(
                citation_status.is_indexed(
                    "someoneelse2022",
                    "ReAct: Synergizing Reasoning and Acting in Language Models",
                    "Smith, John",
                    ra,
                )
            )


class ZoteroCliHelpersTests(unittest.TestCase):
    def test_scan_match_citekeys_autokeys_and_collections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            zdir = _make_fake_zotero(root)
            bib = root / "refs.bib"
            bib.write_text(
                """
@article{yao2023react,
  title = {ReAct: Synergizing Reasoning and Acting in Language Models},
  author = {Yao, Shunyu and Zhao, Jeffrey},
  year = {2023},
  eprint = {2210.03629},
  archiveprefix = {arXiv}
}
@inproceedings{doe2024chi,
  title = {Preprint Name That Differs},
  author = {Doe, Jane},
  year = {2024},
  doi = {10.1145/3544548.3580963}
}
""",
                encoding="utf-8",
            )

            info = zot.get_zotero_info(zdir)
            self.assertEqual(info["pdf_items"], 3)
            self.assertEqual(info["with_citation_key"], 1)
            self.assertEqual(info["without_citation_key"], 2)

            scanned = zot.scan_keyless_items(zdir, all_items=True)
            self.assertEqual({it["key"] for it in scanned}, {"ZKEY2", "ZKEY3"})

            taken = zot.existing_zotero_citekeys(zdir)
            self.assertIn("vaswani2017attention", taken)

            mapping = zot.match_items_to_bib(scanned, [bib], taken_keys=taken)
            by_zkey = {m["key"]: m for m in mapping}
            # ZKEY2 matches via arXiv extracted from 10.48550/arXiv.2210.03629
            self.assertEqual(by_zkey["ZKEY2"]["bibKey"], "yao2023react")
            self.assertEqual(by_zkey["ZKEY2"]["matchedBy"], "arxiv")
            self.assertTrue(by_zkey["ZKEY2"]["confident"])
            # ZKEY3 matches via DOI despite completely different title
            self.assertEqual(by_zkey["ZKEY3"]["bibKey"], "doe2024chi")
            self.assertEqual(by_zkey["ZKEY3"]["matchedBy"], "doi")
            self.assertTrue(by_zkey["ZKEY3"]["confident"])

            js_dir = root / "js"
            apply_js, undo_js, changes = zot.write_citekeys_js(
                mapping, js_dir, titles={"ZKEY2": "ReAct: Synergizing Reasoning and Acting in Language Models"}
            )
            self.assertEqual(len(changes), 2)
            self.assertTrue(apply_js.is_file())
            self.assertTrue(undo_js.is_file())
            self.assertIn("yao2023react", apply_js.read_text(encoding="utf-8"))

            auto_apply, auto_undo, auto_changes = zot.generate_autokeys_js(
                zdir, js_dir, bib_paths=[bib], exclude={"ZKEY3"}
            )
            self.assertEqual(len(auto_changes), 1)
            self.assertEqual(auto_changes[0]["key"], "ZKEY2")
            self.assertTrue(auto_apply.is_file() and auto_undo.is_file())

            cols = zot.list_collections(zdir)
            by_key = {c["key"]: c for c in cols}
            self.assertEqual(by_key["COL2"]["path"], "Thesis/Ch2")
            self.assertEqual(by_key["COL2"]["items"], 2)
            self.assertTrue(by_key["COL3"]["trashed"])


if __name__ == "__main__":
    unittest.main()
