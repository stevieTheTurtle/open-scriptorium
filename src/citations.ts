// Pure citation data parsing and merging: .bib metadata + evidence notes + external status JSON.
// No editor dependencies, so it can be tested on its own.

import { shortAuthors, venueOf, type BibFields } from './bib.ts';

export interface CitationNote {
  quote: string;
  page?: number | string;
  file?: string;
  claim?: string;
  claims?: string[];
}

export interface CitationMatchContext {
  file?: string | null;
  /** Immediate clause before the citation (since previous sentence end, semicolon, or citation). */
  beforeClause?: string;
  /** Full text of the enclosing sentence before the citation. */
  beforeSentence?: string;
  /** Immediate clause after the citation (up to next sentence end, semicolon, or citation). */
  afterClause?: string;
  /** Full text of the enclosing sentence after the citation. */
  afterSentence?: string;
}

export interface CitationPaperRef {
  title: string;
  page?: number | string;
  quote?: string;
  quotePage?: number | string;
}

export interface CitationProvenance {
  count: number;
  papers: CitationPaperRef[];
}

export interface CitationStatus {
  indexed: boolean | null;
  citedIn: CitationProvenance | null;
  inside: CitationPaperRef | null;
}

export interface CitationEntry {
  title: string;
  authors: string;
  shortAuthors: string;
  year: string;
  venue: string;
  indexed: boolean | null;
  notes: CitationNote[];
  citedIn: CitationProvenance | null;
  inside: CitationPaperRef | null;
}

function asPaperRef(raw: unknown): CitationPaperRef | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.title !== 'string' || !obj.title.trim()) return null;
  const ref: CitationPaperRef = { title: obj.title };
  if (typeof obj.page === 'number' || typeof obj.page === 'string') ref.page = obj.page;
  if (typeof obj.quote === 'string' && obj.quote.trim()) ref.quote = obj.quote;
  const quotePage = obj.quotePage ?? obj.quote_page;
  if (typeof quotePage === 'number' || typeof quotePage === 'string') ref.quotePage = quotePage;
  return ref;
}

function asProvenance(raw: unknown): CitationProvenance | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  const count = typeof obj.count === 'number' && Number.isFinite(obj.count) ? obj.count : 0;
  const papers = Array.isArray(obj.papers) ? obj.papers.map(asPaperRef).filter((p): p is CitationPaperRef => p !== null) : [];
  return { count, papers };
}

/** Reads a notes JSON file ({ key: note | note[] }), ignoring keys that start with "_". */
export function parseNotesFile(text: string): Map<string, CitationNote[]> {
  const result = new Map<string, CitationNote[]>();
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return result;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return result;

  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (key.startsWith('_')) continue;
    const list = Array.isArray(value) ? value : value && typeof value === 'object' ? [value] : [];
    const notes: CitationNote[] = [];
    for (const item of list) {
      if (!item || typeof item !== 'object') continue;
      const obj = item as Record<string, unknown>;
      if (typeof obj.quote !== 'string' || !obj.quote.trim()) continue;
      const note: CitationNote = { quote: obj.quote };
      if (typeof obj.page === 'number' || typeof obj.page === 'string') note.page = obj.page;
      if (typeof obj.file === 'string' && obj.file) note.file = obj.file;
      if (typeof obj.claim === 'string' && obj.claim) note.claim = obj.claim;
      if (Array.isArray(obj.claims)) {
        const claims = obj.claims.filter((c): c is string => typeof c === 'string' && c.trim().length > 0);
        if (claims.length) note.claims = claims;
      }
      notes.push(note);
    }
    if (notes.length) result.set(key, notes);
  }
  return result;
}

/** Reads a citation status JSON file ({ version: 1, citations: { key: { indexed, citedIn, inside } } }). */
export function parseStatusFile(text: string): Map<string, CitationStatus> {
  const result = new Map<string, CitationStatus>();
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return result;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return result;
  const root = parsed as Record<string, unknown>;
  const map = root.citations && typeof root.citations === 'object' && !Array.isArray(root.citations) ? (root.citations as Record<string, unknown>) : root;

  for (const [key, value] of Object.entries(map)) {
    if (key.startsWith('_') || !value || typeof value !== 'object' || Array.isArray(value)) continue;
    const obj = value as Record<string, unknown>;
    const indexed = typeof obj.indexed === 'boolean' ? obj.indexed : null;
    const citedIn = asProvenance(obj.citedIn ?? obj.cited_in);
    const inside = asPaperRef(obj.inside);
    if (indexed === null && !citedIn && !inside) continue;
    result.set(key, { indexed, citedIn, inside });
  }
  return result;
}

/** Merges BibTeX entries, evidence notes, and external status into the payload sent to the PDF viewer. */
export function mergeCitations(
  bib: Map<string, BibFields>,
  notes: Map<string, CitationNote[]>,
  status: Map<string, CitationStatus>,
): Record<string, CitationEntry> {
  const keys = new Set<string>([...bib.keys(), ...notes.keys(), ...status.keys()]);
  const out: Record<string, CitationEntry> = {};
  for (const key of keys) {
    const fields = bib.get(key);
    const st = status.get(key);
    out[key] = {
      title: fields?.title ?? '',
      authors: fields?.author ?? '',
      shortAuthors: shortAuthors(fields?.author),
      year: fields?.year ?? '',
      venue: fields ? venueOf(fields) : '',
      indexed: st?.indexed ?? null,
      notes: notes.get(key) ?? [],
      citedIn: st?.citedIn ?? null,
      inside: st?.inside ?? null,
    };
  }
  return out;
}

// ---- Phrase-aware citation note selection ----------------------------------------------------

const STOPWORDS = new Set([
  'a', 'an', 'the', 'of', 'in', 'on', 'to', 'for', 'with', 'by', 'at', 'from', 'as', 'into',
  'onto', 'upon', 'over', 'under', 'about', 'after', 'before', 'between', 'through', 'during',
  'is', 'are', 'was', 'were', 'be', 'been', 'being', 'am',
  'have', 'has', 'had', 'do', 'does', 'did',
  'that', 'this', 'these', 'those', 'it', 'its', 'they', 'them', 'their', 'we', 'our', 'he', 'she', 'his', 'her',
  'who', 'whom', 'whose', 'which', 'what', 'when', 'where', 'why', 'how',
  'and', 'or', 'but', 'nor', 'so', 'yet', 'not', 'no', 'if', 'then', 'than', 'while', 'whereas',
  'can', 'could', 'may', 'might', 'must', 'shall', 'should', 'will', 'would',
  'also', 'only', 'just', 'very', 'more', 'most', 'much', 'many', 'some', 'any', 'all', 'both', 'each', 'other',
  'such', 'same', 'well', 'even', 'still', 'often', 'used', 'using', 'based', 'within', 'across', 'toward', 'towards',
]);

const ABBREVIATIONS = /(?:^|[\s(])(?:et\s+al|e\.g|i\.e|vs|cf|p|pp|fig|figs|tab|sec|ch|dr|prof|mr|mrs|ms|no|vol|ed|eds|al|inc|ltd|etc)\.$/i;
const CITATION_GROUP = /\[\s*\d[\d,\s–-]*\]|\([^()]*\b(?:19|20)\d{2}[a-z]?\b[^()]*\)/g;
const CLAIM_MATCH_THRESHOLD = 0.45;
const QUOTE_FALLBACK_THRESHOLD = 0.25;

function normalizePath(file: string): string {
  return file.trim().replaceAll('\\', '/').replace(/^\.\//, '');
}

function normalizePhrase(text: string): string {
  return text
    .replace(/\\(?:cite\w*|ref|eqref|label)\*?(?:\[[^\]]*\])*\{[^}]*\}/g, ' ')
    .replace(/\\[a-zA-Z]+\*?\{([^}]*)\}/g, '$1')
    .replace(/[{}]/g, ' ')
    .replace(/[’‘`]/g, "'")
    .replace(/[“”]/g, '"')
    .replace(/[–—]/g, '-')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s'-]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function normalizeToken(raw: string): string {
  let tok = raw.toLowerCase().replace(/^'+|'+$/g, '');
  // Align common British / American spellings before light stemming.
  tok = tok
    .replace(/our(s|ed|ing)?$/, 'or$1')
    .replace(/is(e|ed|ing|ation|ations|able)$/, 'iz$1')
    .replace(/ll(ed|ing)$/, 'l$1');
  if (tok.length > 5) {
    tok = tok
      .replace(/ies$/, 'y')
      .replace(/(?:ing|ed|es)$/, '')
      .replace(/s$/, '');
  } else if (tok.length > 3 && tok.endsWith('s') && !tok.endsWith('ss')) {
    tok = tok.slice(0, -1);
  }
  return tok;
}

function contentTokens(text: string): string[] {
  const norm = normalizePhrase(text);
  if (!norm) return [];
  const raw = norm.split(/[\s'-]+/).filter(Boolean);
  const out: string[] = [];
  for (const word of raw) {
    if (word.length < 2 || STOPWORDS.has(word)) continue;
    const stemmed = normalizeToken(word);
    if (stemmed.length >= 2 && !STOPWORDS.has(stemmed)) out.push(stemmed);
  }
  return out;
}

function tokenMatchesSet(token: string, set: Set<string>, list: string[]): boolean {
  if (set.has(token)) return true;
  if (token.length < 5) return false;
  for (const other of list) {
    if (other.length < 5) continue;
    if (other.startsWith(token) || token.startsWith(other)) return true;
  }
  return false;
}

function scorePhraseAgainstText(phrase: string, text: string): number {
  const normPhrase = normalizePhrase(phrase);
  const normText = normalizePhrase(text);
  if (!normPhrase || !normText) return 0;
  if (normPhrase.length >= 8 && normText.includes(normPhrase)) return 1.0;

  const pList = contentTokens(phrase);
  const tList = contentTokens(text);
  if (!pList.length || !tList.length) return 0;

  const uniquePhrase = [...new Set(pList)];
  const tSet = new Set(tList);
  let matched = 0;
  for (const tok of uniquePhrase) {
    if (tokenMatchesSet(tok, tSet, tList)) matched++;
  }
  if (uniquePhrase.length >= 2 && matched < 2) return 0;

  let score = matched / uniquePhrase.length;

  // Small bonus when adjacent content words from the claim stay close together in the prose.
  if (pList.length >= 2 && matched >= 2) {
    let hasNearbyPair = false;
    for (let i = 0; i < pList.length - 1 && !hasNearbyPair; i++) {
      const a = pList[i];
      const b = pList[i + 1];
      for (let j = 0; j < tList.length; j++) {
        if (!tokenMatchesSet(a, new Set([tList[j]]), [tList[j]])) continue;
        const winEnd = Math.min(tList.length, j + 4);
        for (let k = j + 1; k < winEnd; k++) {
          if (tokenMatchesSet(b, new Set([tList[k]]), [tList[k]])) {
            hasNearbyPair = true;
            break;
          }
        }
        if (hasNearbyPair) break;
      }
    }
    if (hasNearbyPair) score = Math.min(1.0, score + 0.1);
  }
  return score;
}

function noteClaimPhrases(note: CitationNote): string[] {
  const out: string[] = [];
  if (note.claim?.trim()) {
    out.push(note.claim.trim());
    if (note.claim.includes(';')) {
      for (const part of note.claim.split(';')) {
        const trimmed = part.trim();
        if (trimmed) out.push(trimmed);
      }
    }
  }
  if (note.claims?.length) {
    for (const c of note.claims) {
      const trimmed = c.trim();
      if (trimmed) out.push(trimmed);
    }
  }
  return out;
}

function scoreNoteClaim(note: CitationNote, text: string | undefined): number {
  if (!text?.trim()) return 0;
  let best = 0;
  for (const phrase of noteClaimPhrases(note)) {
    const s = scorePhraseAgainstText(phrase, text);
    if (s > best) best = s;
  }
  return best;
}

function scoreNoteQuote(note: CitationNote, text: string | undefined): number {
  if (!text?.trim() || !note.quote?.trim()) return 0;
  const qList = [...new Set(contentTokens(note.quote))];
  const tList = [...new Set(contentTokens(text))];
  if (!qList.length || !tList.length) return 0;
  const qSet = new Set(qList);
  let matched = 0;
  for (const tok of tList) {
    if (tokenMatchesSet(tok, qSet, qList)) matched++;
  }
  if (matched < 2) return 0;
  return matched / Math.min(tList.length, qList.length);
}

function findSentenceStart(text: string, pos: number): number {
  const minPos = Math.max(0, pos - 600);
  for (let i = pos - 1; i >= minPos; i--) {
    const ch = text[i];
    if (ch !== '.' && ch !== '!' && ch !== '?') continue;
    const after = text.slice(i + 1, pos);
    if (!/^\s+["'“‘(\[]?[A-Z0-9]/.test(after)) continue;
    const before = text.slice(Math.max(0, i - 16), i + 1);
    if (ch === '.' && (ABBREVIATIONS.test(before) || /(?:^|\s)[A-Z]\.$/.test(before))) continue;
    const ws = after.match(/^\s*/)?.[0].length ?? 0;
    return i + 1 + ws;
  }
  return minPos;
}

function findSentenceEnd(text: string, pos: number): number {
  const maxPos = Math.min(text.length, pos + 600);
  for (let i = pos; i < maxPos; i++) {
    const ch = text[i];
    if (ch !== '.' && ch !== '!' && ch !== '?') continue;
    const before = text.slice(Math.max(0, i - 16), i + 1);
    if (ch === '.' && (ABBREVIATIONS.test(before) || /(?:^|\s)[A-Z]\.$/.test(before))) continue;
    const next = text.slice(i + 1, Math.min(text.length, i + 12));
    if (!next || /^\s+(?:["'“‘(\[]?[A-Z0-9]|$)/.test(next)) return i + 1;
  }
  return maxPos;
}

function expandCitationGroup(text: string, start: number, end: number): [number, number] {
  const leftWin = Math.max(0, start - 60);
  const rightWin = Math.min(text.length, end + 60);
  // Include a small overlap into [start, end] in case the PDF link rect already covers one bracket.
  const leftSearchEnd = Math.min(end, start + 2);
  const rightSearchStart = Math.max(start, end - 2);
  const left = text.slice(leftWin, leftSearchEnd);
  const right = text.slice(rightSearchStart, rightWin);

  const openBracket = left.lastIndexOf('[');
  const closeBracketBefore = left.lastIndexOf(']');
  const closeBracket = right.indexOf(']');
  const openBracketAfter = right.indexOf('[');
  if (
    openBracket !== -1 &&
    openBracket > closeBracketBefore &&
    closeBracket !== -1 &&
    (openBracketAfter === -1 || closeBracket < openBracketAfter)
  ) {
    return [leftWin + openBracket, rightSearchStart + closeBracket + 1];
  }

  const openParen = left.lastIndexOf('(');
  const closeParenBefore = left.lastIndexOf(')');
  const closeParen = right.indexOf(')');
  const openParenAfter = right.indexOf('(');
  if (
    openParen !== -1 &&
    openParen > closeParenBefore &&
    closeParen !== -1 &&
    (openParenAfter === -1 || closeParen < openParenAfter)
  ) {
    const inside = text.slice(leftWin + openParen, rightSearchStart + closeParen + 1);
    if (/\b(?:19|20)\d{2}[a-z]?\b/.test(inside)) {
      return [leftWin + openParen, rightSearchStart + closeParen + 1];
    }
  }
  return [start, end];
}

function lastClauseAfterBreaks(beforeSentence: string): string {
  let cut = 0;
  const semi = beforeSentence.lastIndexOf(';');
  if (semi !== -1) cut = Math.max(cut, semi + 1);
  CITATION_GROUP.lastIndex = 0;
  for (let m = CITATION_GROUP.exec(beforeSentence); m; m = CITATION_GROUP.exec(beforeSentence)) {
    cut = Math.max(cut, m.index + m[0].length);
  }
  return beforeSentence.slice(cut).replace(/^[\s,;:–—-]+/, '').trim();
}

function firstClauseBeforeBreaks(afterSentence: string): string {
  let cut = afterSentence.length;
  const semi = afterSentence.indexOf(';');
  if (semi !== -1) cut = Math.min(cut, semi);
  CITATION_GROUP.lastIndex = 0;
  const m = CITATION_GROUP.exec(afterSentence);
  if (m) cut = Math.min(cut, m.index);
  return afterSentence.slice(0, cut).replace(/^[\s,;:–—-]+/, '').trim();
}

/** Extracts immediate before/after clause and sentence context around a citation span in page text. */
export function extractCitationContextFromText(
  pageText: string,
  citeStart: number,
  citeEnd: number,
): Omit<CitationMatchContext, 'file'> {
  if (!pageText || citeStart < 0 || citeEnd <= citeStart || citeStart >= pageText.length) {
    return {};
  }
  const [groupStart, groupEnd] = expandCitationGroup(pageText, citeStart, Math.min(citeEnd, pageText.length));
  const sentStart = findSentenceStart(pageText, groupStart);
  const sentEnd = findSentenceEnd(pageText, groupEnd);

  const beforeSentence = pageText.slice(sentStart, groupStart).trim();
  const afterSentence = pageText.slice(groupEnd, sentEnd).trim();
  const beforeClause = lastClauseAfterBreaks(beforeSentence);
  const afterClause = firstClauseBeforeBreaks(afterSentence);

  return { beforeClause, beforeSentence, afterClause, afterSentence };
}

function rankMatchingNotes(
  pool: CitationNote[],
  scorer: (note: CitationNote) => number,
  threshold: number,
): CitationNote[] {
  const scored = pool
    .map((note, idx) => ({ note, idx, score: scorer(note) }))
    .filter((entry) => entry.score >= threshold);
  if (!scored.length) return [];
  scored.sort((a, b) => b.score - a.score || a.idx - b.idx);
  return scored.map((entry) => entry.note);
}

/**
 * Selects the note(s) supporting the specific hovered citation occurrence.
 * Returns one or more matching notes for the hovered phrase while hiding unused notes
 * for the same paper that belong to other chapters or other claims.
 */
export function selectCitationNotes(notes: CitationNote[], context: CitationMatchContext = {}): CitationNote[] {
  if (!notes || !notes.length) return [];
  if (notes.length === 1) return [notes[0]];

  let pool = notes;
  const normFile = context.file ? normalizePath(context.file) : '';
  if (normFile) {
    const fileMatched = notes.filter((n) => n.file && normalizePath(n.file) === normFile);
    const unscoped = notes.filter((n) => !n.file);
    if (fileMatched.length) pool = [...fileMatched, ...unscoped];
    else if (unscoped.length) pool = unscoped;
  }
  if (pool.length <= 1) return pool;

  // Prefer the immediate clause preceding the citation (\citep / trailing citation),
  // then the immediate clause following it (\citet / author-in-text citation),
  // then widen to the enclosing sentence before falling back to quote overlap.
  const fullSentence = [context.beforeSentence, context.afterSentence].filter(Boolean).join(' ').trim();
  const claimScopes = [context.beforeClause, context.afterClause, context.beforeSentence, fullSentence];
  for (const scope of claimScopes) {
    if (!scope?.trim()) continue;
    const hits = rankMatchingNotes(pool, (note) => scoreNoteClaim(note, scope), CLAIM_MATCH_THRESHOLD);
    if (hits.length) return hits;
  }

  for (const scope of [context.beforeClause, context.afterClause, fullSentence]) {
    if (!scope?.trim()) continue;
    const hits = rankMatchingNotes(pool, (note) => scoreNoteQuote(note, scope), QUOTE_FALLBACK_THRESHOLD);
    if (hits.length) return hits;
  }

  return pool;
}
