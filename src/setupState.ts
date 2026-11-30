// What a machine needs before Open Scriptorium works end to end. No editor dependencies, so it can be tested on its own.

export type SetupStepId = 'tectonic' | 'researchAssistant' | 'zotero' | 'agents' | 'compile';

export interface SetupFacts {
  tectonic: string | null;
  tectonicConfiguredMissing: boolean;
  researchAssistantEnabled: boolean;
  venvReady: boolean;
  paperIndexReady: boolean;
  metadataDbPath: string;
  zoteroDir: string | null;
  /** Zotero application found, even if it has no library yet. */
  zoteroAppInstalled?: boolean;
  agents: { antigravity: boolean; claudeCode: boolean; vsCodeMcp: boolean };
  compiled: boolean;
}

export interface SetupStep {
  id: SetupStepId;
  title: string;
  done: boolean;
  /** Steps that are optional never make the guide open by itself. */
  required: boolean;
  detail: string;
  /** Command that fixes or performs this step. */
  command: string;
}

/** Walkthrough id as contributed in package.json (`<publisher>.<name>#<walkthrough id>`). */
export const WALKTHROUGH_ID = 'stevieTheTurtle.open-scriptorium#openScriptorium.gettingStarted';

/** Context key set to true once a step is done; the walkthrough's completion events listen to it. */
export function contextKey(id: SetupStepId): string {
  return `openScriptorium.setup.${id}`;
}

export function setupSteps(facts: SetupFacts): SetupStep[] {
  const agents = [
    facts.agents.antigravity && 'Antigravity',
    facts.agents.claudeCode && 'Claude Code',
    facts.agents.vsCodeMcp && 'VS Code MCP',
  ].filter(Boolean) as string[];
  const ra = facts.researchAssistantEnabled;

  return [
    {
      id: 'tectonic',
      title: 'LaTeX engine (Tectonic)',
      done: Boolean(facts.tectonic),
      required: true,
      detail: facts.tectonic
        ? facts.tectonic
        : facts.tectonicConfiguredMissing
          ? 'openScriptorium.tectonicPath points to a file that does not exist'
          : 'not installed: one click downloads it to ~/.open-scriptorium/bin',
      command: 'openScriptorium.installTectonic',
    },
    {
      id: 'researchAssistant',
      title: 'Research Assistant and paper index',
      done: !ra || (facts.venvReady && facts.paperIndexReady),
      required: ra,
      detail: !ra
        ? 'disabled in settings'
        : !facts.venvReady
          ? 'not installed on this machine (needs Python 3.10+)'
          : facts.paperIndexReady
            ? facts.metadataDbPath
            : 'installed, but no paper index yet: point it at a shared library or sync Zotero',
      command: 'openScriptorium.researchAssistant.setup',
    },
    {
      id: 'zotero',
      title: 'Zotero library',
      done: !ra || Boolean(facts.zoteroDir),
      required: false,
      detail: !ra
        ? 'Research Assistant disabled'
        : facts.zoteroDir ?? (facts.zoteroAppInstalled ? 'Zotero is installed but has no library yet: open it once' : 'Zotero not installed'),
      command: 'openScriptorium.researchAssistant.setupZotero',
    },
    {
      id: 'agents',
      title: 'AI agents (citation skill / MCP)',
      done: !ra || agents.length > 0,
      required: false,
      detail: !ra ? 'Research Assistant disabled' : agents.length ? agents.join(', ') : 'no agent registered yet',
      command: 'openScriptorium.researchAssistant.registerClients',
    },
    {
      id: 'compile',
      title: 'First compile',
      done: facts.compiled,
      required: false,
      detail: facts.compiled ? 'PDF and SyncTeX data produced' : 'compile the document once (Ctrl+Enter)',
      command: 'openScriptorium.compile',
    },
  ];
}

/** True when a required piece is missing, i.e. this machine has not been set up yet. */
export function needsSetup(steps: SetupStep[]): boolean {
  return steps.some((step) => step.required && !step.done);
}
