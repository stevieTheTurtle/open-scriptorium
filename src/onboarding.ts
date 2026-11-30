// First-run guide: checks what this machine is missing, opens the Getting Started walkthrough on a fresh install,
// and keeps the walkthrough's checkmarks and a "Finish setup" status bar item in sync.

import * as vscode from 'vscode';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { detectZoteroApp, inspectClientRegistrations } from './researchAssistantConfig.ts';
import type { ResearchAssistantService } from './researchAssistant.ts';
import type { CompileSession } from './session.ts';
import { WALKTHROUGH_ID, contextKey, needsSetup, setupSteps, type SetupStep } from './setupState.ts';

const OFFERED_KEY = 'openScriptorium.onboarding.offered';
const COMPILED_KEY = 'openScriptorium.onboarding.compiled';

export class OnboardingService implements vscode.Disposable {
  private readonly statusItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 49);
  private readonly disposables: vscode.Disposable[] = [];
  private steps: SetupStep[] = [];
  private refreshing: Promise<SetupStep[]> | undefined;

  constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly session: CompileSession,
    private readonly researchAssistant: ResearchAssistantService,
  ) {
    this.statusItem.text = '$(rocket) Finish setup';
    this.statusItem.tooltip = 'Open Scriptorium is not fully set up on this machine. Click to see what is missing.';
    this.statusItem.command = 'openScriptorium.healthCheck';

    this.disposables.push(
      this.statusItem,
      session.onDidFinish((finished) => {
        if (finished.result.success && !this.context.globalState.get<boolean>(COMPILED_KEY)) {
          void this.context.globalState.update(COMPILED_KEY, true).then(() => this.refresh());
        } else {
          void this.refresh();
        }
      }),
      researchAssistant.onDidSyncZotero(() => void this.refresh()),
      vscode.workspace.onDidChangeConfiguration((event) => {
        if (event.affectsConfiguration('openScriptorium')) void this.refresh();
      }),
      // Setup often happens outside the editor (installing Python, Zotero, an agent): recheck on focus.
      vscode.window.onDidChangeWindowState((state) => {
        if (state.focused) void this.refresh();
      }),
    );
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
  }

  /** Runs on activation: opens the guide once on a machine that is missing something required. */
  async start(): Promise<void> {
    const steps = await this.refresh();
    if (this.context.extensionMode === vscode.ExtensionMode.Test) return;
    if (!needsSetup(steps) || this.context.globalState.get<boolean>(OFFERED_KEY)) return;
    await this.context.globalState.update(OFFERED_KEY, true);
    await this.openGuide();
  }

  async openGuide(): Promise<void> {
    await this.refresh();
    await vscode.commands.executeCommand('workbench.action.openWalkthrough', WALKTHROUGH_ID, false);
  }

  /** Recomputes every check and publishes it as context keys for the walkthrough. */
  refresh(): Promise<SetupStep[]> {
    this.refreshing ??= this.compute().finally(() => {
      this.refreshing = undefined;
    });
    return this.refreshing;
  }

  private async compute(): Promise<SetupStep[]> {
    const folder = vscode.workspace.workspaceFolders?.[0]?.uri;
    const tectonic = this.session.locateTectonic(folder);
    const settings = this.researchAssistant.getSettings();
    const paths = this.researchAssistant.getPaths();
    const zoteroReady = Boolean(paths.zoteroDir && fs.existsSync(path.join(paths.zoteroDir, 'zotero.sqlite')));
    const clients = inspectClientRegistrations();

    this.steps = setupSteps({
      tectonic: tectonic.executable,
      tectonicConfiguredMissing: tectonic.configuredMissing,
      researchAssistantEnabled: settings.enabled,
      venvReady: fs.existsSync(paths.venvPython),
      paperIndexReady: fs.existsSync(paths.metadataDbPath),
      metadataDbPath: paths.metadataDbPath,
      zoteroDir: zoteroReady ? paths.zoteroDir : null,
      zoteroAppInstalled: zoteroReady || Boolean(detectZoteroApp()),
      agents: { antigravity: clients.antigravity, claudeCode: clients.claudeCode, vsCodeMcp: clients.vsCodeUser },
      compiled: this.context.globalState.get<boolean>(COMPILED_KEY, false),
    });

    await Promise.all(
      this.steps.map((step) => vscode.commands.executeCommand('setContext', contextKey(step.id), step.done)),
    );
    if (needsSetup(this.steps)) this.statusItem.show();
    else this.statusItem.hide();
    return this.steps;
  }

  /** Quick pick listing every check; picking one runs its fix. */
  async healthCheck(): Promise<void> {
    const steps = await this.refresh();
    type Item = vscode.QuickPickItem & { run?: () => Thenable<unknown> };
    const items: Item[] = steps.map((step) => ({
      label: `${step.done ? '$(pass-filled)' : step.required ? '$(error)' : '$(circle-large-outline)'} ${step.title}`,
      description: step.done ? 'ready' : step.required ? 'required' : 'recommended',
      detail: step.detail,
      run: () => vscode.commands.executeCommand(step.command),
    }));
    items.push(
      { label: '', kind: vscode.QuickPickItemKind.Separator },
      { label: '$(book) Open the Getting Started guide', run: () => this.openGuide() },
    );
    const picked = await vscode.window.showQuickPick(items, {
      title: `Open Scriptorium — Setup (${steps.filter((s) => s.done).length}/${steps.length} ready)`,
      placeHolder: 'Pick a step to set it up or fix it',
    });
    if (picked?.run) {
      await picked.run();
      await this.refresh();
    }
  }
}
