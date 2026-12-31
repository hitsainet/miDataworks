// Origin: miWorkbench (Onegaishimas/miWorkbench) frontend/src/config/panels.ts @ c829a2cc
// Mode: adapt (docs/REUSE.md). Kept: ONE registry, a type derived from it, and a narrowing guard
// for untrusted strings (persisted panel, URL hash). Changed: the registry also carries each
// screen's label, title, icon and owning feature, so navigation, routing and persisted state all
// read one list (miWorkbench's triplicated list once made a panel vanish on reload with no type
// error). Nav order is array order.
import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  Blocks,
  Braces,
  CircleHelp,
  Database,
  Microscope,
  KeyRound,
  FileCode2,
  ListChecks,
  Radar,
  Scale,
  ScanText,
  Settings,
  ShieldCheck,
  Sparkles,
  Tags,
  Upload,
  UserCheck,
} from 'lucide-react';

export interface PanelDef {
  id: string;
  /** Sidebar label. */
  label: string;
  /** Page title, sentence case (R-03.62). */
  title: string;
  /** One sentence under the title. */
  subtitle: string;
  icon: LucideIcon;
  /** The feature that builds the screen; Foundation registers it as an empty state. */
  feature: string;
  /** Rendered in the sidebar foot (Settings, beside the Manual link) instead of the main list. */
  foot?: boolean;
}

/** Every R-03.60 screen. Order is nav order. Approvals sits immediately above Help, as in every suite
 *  app (operator, 2026-12-29). */
export const PANELS = [
  { id: 'datasets', label: 'Datasets', title: 'Datasets', subtitle: 'Import from Hugging Face, curate and label into versions, publish back to the Hub', icon: Database, feature: '001 Sources and import' },
  { id: 'new-dataset', label: 'New dataset', title: 'New dataset', subtitle: 'Seven guided steps from a Hugging Face dataset to a published version.', icon: ListChecks, feature: '002 Versions, recipes and provenance' },
  { id: 'version', label: 'Version detail', title: 'Version detail', subtitle: 'What one version holds, how it was built and why rows left it.', icon: Activity, feature: '002 Versions, recipes and provenance' },
  { id: 'recipes', label: 'Recipes', title: 'Recipes', subtitle: 'Saved, hashed operator pipelines that rebuild a version exactly.', icon: FileCode2, feature: '002 Versions, recipes and provenance' },
  { id: 'label-runs', label: 'Label runs', title: 'Label runs', subtitle: 'Classifier, judge and probe runs: who labelled what, with which model, question or probe.', icon: Tags, feature: '005 Labeling and endpoints' },
  { id: 'calibration', label: 'Calibration', title: 'Calibration', subtitle: 'How far each labeller agrees with human labels, and whether it passes the gate.', icon: Scale, feature: '006 Calibration and human review' },
  { id: 'review', label: 'Review', title: 'Review', subtitle: 'Human decisions on sampled rows, for miDataworks and miForge.', icon: UserCheck, feature: '006 Calibration and human review' },
  { id: 'generation', label: 'Generation', title: 'Generation', subtitle: 'Synthetic rows and steered pairs generated through an endpoint.', icon: Sparkles, feature: '007 Synthetic generation and steered pairs' },
  { id: 'detector-sets', label: 'Detector sets', title: 'Detector sets', subtitle: 'Train, test, out-of-distribution and calibration sets for miWorkbench probes.', icon: Radar, feature: '009 Detector sets and the miWorkbench loop' },
  { id: 'rule-signals', label: 'Rule signals', title: 'Rule signals', subtitle: 'Rule sets and validators that decide facts about text the same way in every app.', icon: ScanText, feature: '016 Rule signals and conformance vectors' },
  { id: 'jlens-sets', label: 'J-Lens sets', title: 'J-Lens sets', subtitle: 'Fitting corpora and the other sets miWorkbench fits and checks a J-Lens with.', icon: Microscope, feature: '026 J-Lens sets' },
  { id: 'operators', label: 'Operators', title: 'Operators', subtitle: 'Every curation step available, across native, Data-Juicer and Data Designer.', icon: Blocks, feature: '003 Operator framework and engines' },
  { id: 'code-rules', label: 'Code rules', title: 'Code rules', subtitle: 'Python rules that only count, run isolated, and run only once you approve their exact code.', icon: Braces, feature: '018 Operator code rules' },
  { id: 'publish', label: 'Publish and export', title: 'Publish and export', subtitle: 'Push versions to the Hugging Face Hub and export files, with checks before and after.', icon: Upload, feature: '008 Publishing, export and handoff contract' },
  { id: 'connected-clients', label: 'Connected clients', title: 'Connected clients', subtitle: 'MCP clients you approved, when and where each was last used, and Revoke for any one of them.', icon: KeyRound, feature: '025 MCP client approval (ENH-015)' },
  { id: 'approvals', label: 'Approvals', title: 'Approvals', subtitle: 'Requests from AI agents that wait for your decision, and the ones already decided.', icon: ShieldCheck, feature: '010 MCP server (agent approvals)' },
  { id: 'help', label: 'Help', title: 'Help', subtitle: 'What each step does and how to get from a Hugging Face dataset to labeled rows.', icon: CircleHelp, feature: 'Foundation' },
  { id: 'settings', label: 'Settings', title: 'Settings', subtitle: 'Where miDataworks finds models and the other apps, and who may drive it.', icon: Settings, feature: 'Foundation', foot: true },
] as const satisfies readonly PanelDef[];

export type ActivePanel = (typeof PANELS)[number]['id'];

export const PANEL_IDS: readonly ActivePanel[] = PANELS.map((p) => p.id);

export const DEFAULT_PANEL: ActivePanel = 'datasets';

/** Narrow an untrusted string (localStorage, a URL hash) to a real panel. */
export function isActivePanel(value: string | null | undefined): value is ActivePanel {
  return value != null && (PANEL_IDS as readonly string[]).includes(value);
}

export function getPanel(id: ActivePanel): PanelDef {
  return PANELS.find((p) => p.id === id) as PanelDef;
}
