"""Unit tests for research-assistant claim-support retrieval, reranking, and quote extraction."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

RA_ROOT = Path(__file__).resolve().parents[2] / "research-assistant"
sys.path.insert(0, str(RA_ROOT))

from core import claim_support, database  # noqa: E402
from core.models import Chunk, Paper  # noqa: E402
from cli import notes as cli_notes  # noqa: E402


class TestClaimSupport(unittest.TestCase):
    def test_clean_claim_text_strips_latex_and_pdf_artefacts(self) -> None:
        raw = "Trust in \\textbf{autonomous \\emph{systems}}~\\citep[p. 4]{lee2004} requires cali-\nbrated efﬁcacy. % comment"
        cleaned = claim_support.clean_claim_text(raw)
        self.assertEqual(cleaned, "Trust in autonomous systems requires calibrated efficacy.")

    def test_build_fts_or_query_sanitizes_punctuation_and_stopwords(self) -> None:
        q = database.build_fts_or_query("What is the role of self-attention: (Transformer) NOT/OR?")
        self.assertIn('"self"', q)
        self.assertIn('"attention"', q)
        self.assertIn('"transformer"', q)
        self.assertNotIn("(", q)
        self.assertNotIn(":", q)
        # Stopwords like "what", "is", "the", "of" are filtered
        self.assertNotIn('"the"', q)

    def test_split_sentences_respects_academic_abbreviations(self) -> None:
        text = (
            "As shown by Vaswani et al. (2017), attention replaces recurrence. "
            "See Fig. 2 for details on e.g. multi-head scaling. "
            "Empirical latency drops by 0.45 ms on average."
        )
        sents = claim_support.split_sentences(text)
        self.assertEqual(len(sents), 3)
        self.assertTrue(sents[0].startswith("As shown by Vaswani et al."))
        self.assertTrue(sents[1].startswith("See Fig. 2"))
        self.assertTrue(sents[2].startswith("Empirical latency"))

    def test_extract_best_quote_picks_supporting_sentence(self) -> None:
        chunk = (
            "We evaluated our method on three standard benchmarks in 2024. "
            "The Transformer is the first transduction model relying entirely on self-attention. "
            "Hyperparameters are listed in Appendix B."
        )
        quote, score = claim_support.extract_best_quote(
            "Transformers rely solely on self-attention mechanisms.",
            chunk,
        )
        self.assertIn("relying entirely on self-attention", quote)
        self.assertGreater(score, 0.2)

    def test_default_reranker_is_bge_reranker_base(self) -> None:
        from core.config import RetrievalConfig

        self.assertEqual(RetrievalConfig().reranker_model, "BAAI/bge-reranker-base")

    def test_score_with_cross_encoder_single_logit_and_nli(self) -> None:
        class FakeMsMarco:
            def __init__(self) -> None:
                self.seen_pairs: list[tuple[str, str]] = []

            def predict(self, pairs, show_progress_bar=False):
                self.seen_pairs = list(pairs)
                return [2.0, -2.0]

        ms = FakeMsMarco()
        scores = claim_support._score_with_cross_encoder(ms, [("claim1", "passage1"), ("claim2", "passage2")])
        self.assertEqual(ms.seen_pairs, [("claim1", "passage1"), ("claim2", "passage2")])
        self.assertGreater(scores[0], 0.85)
        self.assertLess(scores[1], 0.15)

        class FakeNli:
            model = SimpleNamespace(config=SimpleNamespace(id2label={0: "contradiction", 1: "entailment", 2: "neutral"}))

            def __init__(self) -> None:
                self.seen_pairs: list[tuple[str, str]] = []

            def predict(self, pairs, show_progress_bar=False):
                self.seen_pairs = list(pairs)
                return [[0.1, 4.0, 0.2], [4.0, 0.1, 0.2]]

        nli = FakeNli()
        nli_scores = claim_support._score_with_cross_encoder(nli, [("claim1", "passage1"), ("claim2", "passage2")])
        # NLI models must receive (premise=passage, hypothesis=claim)
        self.assertEqual(nli.seen_pairs, [("passage1", "claim1"), ("passage2", "claim2")])
        self.assertGreater(nli_scores[0], 0.9)
        self.assertLess(nli_scores[1], 0.1)

    def test_find_supporting_citations_end_to_end_fts_and_fake_reranker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("RA_DATA_DIR")
            os.environ["RA_DATA_DIR"] = tmp
            try:
                # Reset cached config/collections
                from core import config as cfg_mod
                cfg_mod._config = None
                database.reset_db()
                database.init_sqlite()

                p1 = Paper(
                    id="paper-transformer",
                    title="Attention Is All You Need",
                    authors=["Ashish Vaswani", "Noam Shazeer"],
                    year=2017,
                    file_path="/papers/vaswani2017.pdf",
                    file_hash="hash1",
                    added_at=datetime(2026, 1, 1),
                    tags=["@vaswani2017attention", "coll:NLP"],
                    page_count=15,
                    chunk_count=1,
                )
                p2 = Paper(
                    id="paper-trust",
                    title="Trust in Automation",
                    authors=["John D. Lee", "Katrina A. See"],
                    year=2004,
                    file_path="/papers/lee2004.pdf",
                    file_hash="hash2",
                    added_at=datetime(2026, 1, 1),
                    tags=["@lee2004trust", "coll:HRI"],
                    page_count=30,
                    chunk_count=1,
                )
                database.insert_paper(p1)
                database.insert_paper(p2)
                database.insert_chunks([
                    Chunk(
                        id="c1",
                        paper_id=p1.id,
                        content=(
                            "Recurrent neural networks have long dominated sequence modeling. "
                            "The Transformer is the first transduction model relying entirely on self-attention. "
                            "Training took 12 hours on eight GPUs."
                        ),
                        page_number=2,
                        chunk_index=0,
                    ),
                    Chunk(
                        id="c2",
                        paper_id=p2.id,
                        content=(
                            "Automation can fail unexpectedly in open environments. "
                            "Appropriate reliance depends on calibrating operator trust to system capability."
                        ),
                        page_number=5,
                        chunk_index=0,
                    ),
                ])

                class FakeReranker:
                    def predict(self, pairs, show_progress_bar=False):
                        return [3.5 if "self-attention" in passage.lower() else -2.0 for _, passage in pairs]

                with patch.object(claim_support, "get_provider", side_effect=RuntimeError("skip embeddings in unit test")), \
                     patch.object(claim_support, "chroma_query", return_value=[]), \
                     patch.object(claim_support, "_get_reranker", return_value=FakeReranker()):
                    res = claim_support.find_supporting_citations(
                        r"Modern models rely solely on \textbf{self-attention}~\cite{old}.",
                        top_k=5,
                        use_reranker=True,
                        reranker_model="fake-ce",
                    )

                self.assertEqual(res["reranker"], "fake-ce")
                self.assertGreaterEqual(len(res["results"]), 1)
                top = res["results"][0]
                self.assertEqual(top["citekey"], "vaswani2017attention")
                self.assertEqual(top["page"], 2)
                self.assertIn("relying entirely on self-attention", top["quote"])
                self.assertGreater(top["score"], 0.9)
            finally:
                if old_env is None:
                    os.environ.pop("RA_DATA_DIR", None)
                else:
                    os.environ["RA_DATA_DIR"] = old_env

    def test_clean_pdf_excerpt_joins_inline_hyphens_and_preserves_compounds(self) -> None:
        raw = "An immersive en- vironment con- tains first- and second-order efﬁcacy cues."
        cleaned = claim_support.clean_pdf_excerpt(raw)
        self.assertEqual(
            cleaned,
            "An immersive environment contains first- and second-order efficacy cues.",
        )

    def test_build_quote_candidates_retains_late_sentences_and_pairs_for_claim(self) -> None:
        chunk = " ".join([
            f"Background filler sentence number {i} discusses unrelated boilerplate setup."
            for i in range(1, 10)
        ]) + (
            " The participant feels surrounded by a three-dimensional virtual room. "
            "Virtual characters can inhabit that shared space alongside the user."
        )
        cands = claim_support.build_quote_candidates(
            chunk,
            max_candidates=6,
            claim="participant shares three-dimensional space with virtual characters",
        )
        self.assertTrue(
            any("three-dimensional virtual room" in c and "shared space" in c for c in cands),
            f"Expected 2-sentence late pair to survive pre-ranking, got: {cands}",
        )

    def test_find_supporting_citations_returns_multiple_passages_for_single_paper_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("RA_DATA_DIR")
            os.environ["RA_DATA_DIR"] = tmp
            try:
                from core import config as cfg_mod
                cfg_mod._config = None
                database.reset_db()
                database.init_sqlite()

                p1 = Paper(
                    id="paper-single",
                    title="Spatial Immersion Study",
                    authors=["Alex Researcher"],
                    year=2024,
                    file_path="/papers/spatial2024.pdf",
                    file_hash="hash-single",
                    added_at=datetime(2026, 1, 1),
                    tags=["@researcher2024spatial"],
                    page_count=8,
                    chunk_count=3,
                )
                database.insert_paper(p1)
                database.insert_chunks([
                    Chunk(
                        id="s1",
                        paper_id=p1.id,
                        content="In an immersive headset the participant occupies a surrounding three-dimensional space with virtual characters.",
                        page_number=2,
                        chunk_index=0,
                    ),
                    Chunk(
                        id="s2",
                        paper_id=p1.id,
                        content="Sensorimotor contingencies sustain the illusion of being located inside the virtual space.",
                        page_number=3,
                        chunk_index=1,
                    ),
                    Chunk(
                        id="s3",
                        paper_id=p1.id,
                        content="Perceptually the virtual character stands in the same three-dimensional space as the user.",
                        page_number=5,
                        chunk_index=2,
                    ),
                ])

                class FakeReranker:
                    def predict(self, pairs, show_progress_bar=False):
                        return [2.0 for _ in pairs]

                with patch.object(claim_support, "get_provider", side_effect=RuntimeError("skip embeddings")), \
                     patch.object(claim_support, "chroma_query", return_value=[]), \
                     patch.object(claim_support, "_get_reranker", return_value=FakeReranker()):
                    res = claim_support.find_supporting_citations(
                        "participant shares three-dimensional space with virtual characters",
                        top_k=5,
                        citekeys=["researcher2024spatial"],
                        use_reranker=True,
                        reranker_model="fake-ce",
                    )

                pages = {r["page"] for r in res["results"]}
                self.assertEqual(len(res["results"]), 3)
                self.assertEqual(pages, {2, 3, 5})
            finally:
                if old_env is None:
                    os.environ.pop("RA_DATA_DIR", None)
                else:
                    os.environ["RA_DATA_DIR"] = old_env

    def test_verify_quote_in_paper_and_verify_notes_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("RA_DATA_DIR")
            os.environ["RA_DATA_DIR"] = tmp
            try:
                from core import config as cfg_mod
                cfg_mod._config = None
                database.reset_db()
                database.init_sqlite()

                p1 = Paper(
                    id="paper-verify-1234",
                    title="Verification Paper",
                    authors=["Sam Author"],
                    year=2025,
                    file_path="/papers/verify2025.pdf",
                    file_hash="hash-verify",
                    added_at=datetime(2026, 1, 1),
                    tags=["@author2025verify"],
                    page_count=4,
                    chunk_count=2,
                )
                database.insert_paper(p1)
                database.insert_chunks([
                    Chunk(
                        id="v1",
                        paper_id=p1.id,
                        content="The rendered scene con- tains efﬁcient spatial cues for shared presence.",
                        page_number=2,
                        chunk_index=0,
                    ),
                    Chunk(
                        id="v2",
                        paper_id=p1.id,
                        content="Users respond naturally when characters react contingently.",
                        page_number=3,
                        chunk_index=1,
                    ),
                ])
                db_path = database.get_sqlite_path()

                # Exact verbatim match after repairing inline hyphen + ligature
                ok = cli_notes.verify_quote_in_paper(
                    "The rendered scene contains efficient spatial cues for shared presence.",
                    key="author2025verify",
                    page=2,
                    db_path=db_path,
                )
                self.assertTrue(ok["checked"])
                self.assertTrue(ok["matched"])
                self.assertTrue(ok["page_matches"])
                self.assertEqual(ok["matched_pages"], [2])

                # Cross-chunk boundary match
                cross = cli_notes.verify_quote_in_paper(
                    "shared presence. Users respond naturally",
                    paper_id="paper-verify-1234",
                    page=2,
                    db_path=db_path,
                )
                self.assertTrue(cross["matched"])
                self.assertEqual(cross["matched_pages"], [2, 3])

                # Wrong page flagged
                wrong_pg = cli_notes.verify_quote_in_paper(
                    "The rendered scene contains efficient spatial cues for shared presence.",
                    key="author2025verify",
                    page=4,
                    db_path=db_path,
                )
                self.assertTrue(wrong_pg["matched"])
                self.assertFalse(wrong_pg["page_matches"])
                self.assertIn("p.2", wrong_pg["warning"])

                # Paraphrased / non-verbatim quote flagged
                bad = cli_notes.verify_quote_in_paper(
                    "The virtual world includes fast 3D hints for co-presence.",
                    key="author2025verify",
                    page=2,
                    db_path=db_path,
                )
                self.assertTrue(bad["checked"])
                self.assertFalse(bad["matched"])
                self.assertIn("not found verbatim", bad["warning"])

                # End-to-end notes file verification
                notes_path = Path(tmp) / "references.notes.json"
                cli_notes.add_note(
                    notes_path,
                    key="author2025verify",
                    quote="The rendered scene contains efficient spatial cues for shared presence.",
                    page=2,
                    file_rel="chapters/ch1.tex",
                    paper_id="paper-verify-1234",
                )
                cli_notes.add_note(
                    notes_path,
                    key="author2025verify",
                    quote="Users respond naturally when characters react contingently.",
                    page=9,
                    file_rel="chapters/ch2.tex",
                    paper_id="paper-verify-1234",
                )
                report = cli_notes.verify_notes_file(notes_path, db_path=db_path)
                self.assertEqual(report["summary"]["verified"], 1)
                self.assertEqual(report["summary"]["page_mismatches"], 1)
                self.assertEqual(report["summary"]["unmatched"], 0)
            finally:
                if old_env is None:
                    os.environ.pop("RA_DATA_DIR", None)
                else:
                    os.environ["RA_DATA_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
