import assert from 'node:assert/strict';
import { test } from 'node:test';
import { parseBib } from '../../src/bib.ts';
import {
  extractCitationContextFromText,
  mergeCitations,
  parseNotesFile,
  parseStatusFile,
  selectCitationNotes,
  type CitationNote,
} from '../../src/citations.ts';

test('notes: ignores comment keys, accepts single objects and lists, requires quote', () => {
  const notes = parseNotesFile(
    JSON.stringify({
      _about: 'ignored',
      a: [{ quote: 'Verbatim quote.', page: 12, file: 'chapters/ch1.tex' }, { quote: '' }],
      b: { quote: 'Single note', page: '3-4' },
      c: [{ claim: 'missing quote' }],
    }),
  );
  assert.deepEqual([...notes.keys()], ['a', 'b']);
  assert.deepEqual(notes.get('a'), [{ quote: 'Verbatim quote.', page: 12, file: 'chapters/ch1.tex' }]);
  assert.deepEqual(notes.get('b'), [{ quote: 'Single note', page: '3-4' }]);
});

test('status: parses version 1 citation_status.json and snake_case fallback', () => {
  const status = parseStatusFile(
    JSON.stringify({
      version: 1,
      citations: {
        ok: { indexed: true, citedIn: null, inside: null },
        secondhand: {
          indexed: false,
          citedIn: { count: 2, papers: [{ title: 'Paper A', page: 10, quote: 'As shown in [26], mind has two dimensions.', quotePage: 3 }] },
          inside: null,
        },
        unsourced: { indexed: false, cited_in: { count: 0, papers: [] } },
        inBook: { indexed: true, citedIn: null, inside: { title: 'Handbook', page: 42 } },
      },
    }),
  );
  assert.equal(status.get('ok')?.indexed, true);
  assert.equal(status.get('secondhand')?.indexed, false);
  assert.equal(status.get('secondhand')?.citedIn?.count, 2);
  assert.equal(status.get('secondhand')?.citedIn?.papers[0].title, 'Paper A');
  assert.equal(status.get('secondhand')?.citedIn?.papers[0].quote, 'As shown in [26], mind has two dimensions.');
  assert.equal(status.get('secondhand')?.citedIn?.papers[0].quotePage, 3);
  assert.equal(status.get('unsourced')?.citedIn?.count, 0);
  assert.deepEqual(status.get('inBook')?.inside, { title: 'Handbook', page: 42 });
});

test('mergeCitations combines bib metadata, notes, and status', () => {
  const bib = parseBib('@article{doe2020, author={Doe, Jane}, title={A Study}, journal={J. Test}, year={2020}}');
  const notes = parseNotesFile(JSON.stringify({ doe2020: [{ quote: 'Exact sentence.', page: 7 }] }));
  const status = parseStatusFile(JSON.stringify({ version: 1, citations: { doe2020: { indexed: false, citedIn: { count: 0, papers: [] } } } }));
  const merged = mergeCitations(bib, notes, status);

  assert.equal(merged.doe2020.title, 'A Study');
  assert.equal(merged.doe2020.shortAuthors, 'Doe');
  assert.equal(merged.doe2020.venue, 'J. Test');
  assert.equal(merged.doe2020.indexed, false);
  assert.equal(merged.doe2020.citedIn?.count, 0);
  assert.equal(merged.doe2020.notes[0].quote, 'Exact sentence.');
});

test('selectCitationNotes disambiguates two citations to the same paper on the same sentence', () => {
  const notes: CitationNote[] = [
    {
      quote: 'We define SIAs as virtually or physically embodied agents capable of social interaction.',
      page: 2,
      file: 'chapters/ch1.tex',
      claim: 'the broader family of Socially Interactive Agents',
    },
    {
      quote: 'Virtual humans are artificial characters who look and act like humans but inhabit a simulated environment.',
      page: 6,
      file: 'chapters/ch1.tex',
      claim: 'Virtual Humans (VHs) are defined as "artificial characters who look and act like humans but inhabit a simulated environment"',
    },
  ];
  const pageText =
    'Within the broader family of Socially Interactive Agents [82], Virtual Humans (VHs) are defined as "artificial characters who look and act like humans but inhabit a simulated environment" [82], combining appearance and behaviour [84].';

  const firstIdx = pageText.indexOf('82');
  const firstCtx = extractCitationContextFromText(pageText, firstIdx, firstIdx + 2);
  const firstPicked = selectCitationNotes(notes, { file: 'chapters/ch1.tex', ...firstCtx });
  assert.deepEqual(firstPicked.map((n) => n.page), [2]);

  const secondIdx = pageText.indexOf('82', firstIdx + 2);
  const secondCtx = extractCitationContextFromText(pageText, secondIdx, secondIdx + 2);
  const secondPicked = selectCitationNotes(notes, { file: 'chapters/ch1.tex', ...secondCtx });
  assert.deepEqual(secondPicked.map((n) => n.page), [6]);
});

test('selectCitationNotes returns all notes claimed by one phrase while hiding unused notes', () => {
  const notes: CitationNote[] = [
    {
      quote: 'Level 1 concerns realistic appearance modeling.',
      page: 1,
      file: 'chapters/ch1.tex',
      claim: 'realistic appearance modeling',
    },
    {
      quote: 'Level 2 concerns smooth and flexible motion modeling.',
      page: 2,
      file: 'chapters/ch1.tex',
      claim: 'flexible motion modeling',
    },
    {
      quote: 'Crowd simulation scales to hundreds of agents.',
      page: 14,
      file: 'chapters/ch1.tex',
      claim: 'simulating large virtual crowds',
    },
    {
      quote: 'Historical survey of early computer graphics characters.',
      page: 3,
      file: 'chapters/ch2.tex',
      claim: 'early computer graphics characters',
    },
  ];

  const pageText = 'Believable characters require both realistic appearance modeling and flexible motion modeling [12].';
  const idx = pageText.indexOf('12');
  const ctx = extractCitationContextFromText(pageText, idx, idx + 2);
  const picked = selectCitationNotes(notes, { file: 'chapters/ch1.tex', ...ctx });
  assert.deepEqual(picked.map((n) => n.page).sort((a, b) => Number(a) - Number(b)), [1, 2]);
});

test('selectCitationNotes matches author-in-text (citet) claims after the citation', () => {
  const notes: CitationNote[] = [
    {
      quote: 'Eight dimensions define a believable agent.',
      page: 5,
      file: 'chapters/ch1.tex',
      claim: 'dimensions that together define a believable agent',
    },
    {
      quote: 'Believability is distinct from visual realism.',
      page: 1,
      file: 'chapters/ch1.tex',
      claim: 'Believability is distinct from visual realism',
    },
  ];

  const pageText =
    'Synthesising two decades of research on virtual agents, Smith et al. [45] identify a set of dimensions that together define a believable agent.';
  const idx = pageText.indexOf('45');
  const ctx = extractCitationContextFromText(pageText, idx, idx + 2);
  const picked = selectCitationNotes(notes, { file: 'chapters/ch1.tex', ...ctx });
  assert.deepEqual(picked.map((n) => n.page), [5]);
});

test('selectCitationNotes supports semicolon-separated claims on a single note', () => {
  const notes: CitationNote[] = [
    {
      quote: 'Agents collaborate with users on shared objects in the room.',
      page: 4,
      file: 'chapters/ch1.tex',
      claim: 'work next to it on a shared task; move among and act on the same objects',
    },
    {
      quote: 'Language models hold open-ended human-like dialogue.',
      page: 1,
      file: 'chapters/ch1.tex',
      claim: 'language models can replicate human-like conversation',
    },
  ];

  const pageText = 'Users can also work next to it on a shared task [78].';
  const idx = pageText.indexOf('78');
  const ctx = extractCitationContextFromText(pageText, idx, idx + 2);
  const picked = selectCitationNotes(notes, { file: 'chapters/ch1.tex', ...ctx });
  assert.deepEqual(picked.map((n) => n.page), [4]);
});

test('extractCitationContextFromText expands cleanly across multi-key brackets even when rect overlaps a bracket', () => {
  const pageText = 'Characters work on a shared task [77, 75], and then move around [12].';
  const start = pageText.indexOf('[77');
  const ctxFirst = extractCitationContextFromText(pageText, start, start + 3); // includes '['
  assert.equal(ctxFirst.beforeClause, 'Characters work on a shared task');
  assert.equal(ctxFirst.afterClause, 'and then move around');

  const endIdx = pageText.indexOf('75]');
  const ctxSecond = extractCitationContextFromText(pageText, endIdx, endIdx + 3); // includes ']'
  assert.equal(ctxSecond.beforeClause, 'Characters work on a shared task');
  assert.equal(ctxSecond.afterClause, 'and then move around');
});
