import assert from 'node:assert/strict';
import { test } from 'node:test';
import { contextKey, needsSetup, setupSteps, type SetupFacts } from '../../src/setupState.ts';

const ready: SetupFacts = {
  tectonic: '/home/u/.open-scriptorium/bin/tectonic',
  tectonicConfiguredMissing: false,
  researchAssistantEnabled: true,
  venvReady: true,
  paperIndexReady: true,
  metadataDbPath: '/data/collections/Zotero/metadata.db',
  zoteroDir: '/home/u/Zotero',
  agents: { antigravity: false, claudeCode: true, vsCodeMcp: false },
  compiled: true,
};

test('a fully set up machine needs nothing', () => {
  const steps = setupSteps(ready);
  assert.ok(steps.every((s) => s.done));
  assert.equal(needsSetup(steps), false);
});

test('a fresh machine needs Tectonic and the Research Assistant', () => {
  const steps = setupSteps({
    ...ready,
    tectonic: null,
    venvReady: false,
    paperIndexReady: false,
    zoteroDir: null,
    agents: { antigravity: false, claudeCode: false, vsCodeMcp: false },
    compiled: false,
  });
  assert.equal(needsSetup(steps), true);
  const missing = steps.filter((s) => s.required && !s.done).map((s) => s.id);
  assert.deepEqual(missing, ['tectonic', 'researchAssistant']);
  assert.match(steps[1].detail, /Python 3\.10/);
});

test('optional steps alone never count as missing setup', () => {
  const steps = setupSteps({ ...ready, zoteroDir: null, agents: { antigravity: false, claudeCode: false, vsCodeMcp: false }, compiled: false });
  assert.equal(needsSetup(steps), false);
});

test('disabling the Research Assistant skips its steps', () => {
  const steps = setupSteps({ ...ready, researchAssistantEnabled: false, venvReady: false, paperIndexReady: false, zoteroDir: null });
  assert.equal(needsSetup(steps), false);
  assert.ok(steps.filter((s) => s.id !== 'tectonic' && s.id !== 'compile').every((s) => s.done));
});

test('an installed environment without an index is not done', () => {
  const steps = setupSteps({ ...ready, paperIndexReady: false });
  assert.equal(steps.find((s) => s.id === 'researchAssistant')?.done, false);
});

test('context keys match the walkthrough completion events', () => {
  assert.equal(contextKey('tectonic'), 'openScriptorium.setup.tectonic');
});
