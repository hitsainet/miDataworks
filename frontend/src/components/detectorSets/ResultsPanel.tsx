// Results back from miWorkbench (FR-009.33 - FR-009.41): the rung in miWorkbench's own words, per-set
// AUROC with its interval and sample, firing rates, paired score or its reason, caveats verbatim.
import { useState } from 'react';

import type { FormRefusal } from '@/api/refusal';
import { ArchitectureFilter } from '@/components/common/ArchitectureFilter';
import { RefusalBox } from '@/components/common/RefusalBox';
import type { CommitRow, ProbeFigure, ResultsSnapshot, RewardEvaluationSlots, SetFigure } from '@/types/detectorSets';
import { ARCH_ALL, archLabel, matchesArch } from '@/utils/probeArchitecture';

import { CommitCheckBadge } from './CommitCheckBadge';
import { ROLE_WORDS, auroc, count, firing, interval, pct } from './format';
import { RewardMarkBadge } from './RewardMarkBadge';

// Feature 011 (FPRD section 4): where a paired score came from.
const SOURCE_WORDS: Record<string, string> = {
  mistudio: "from miWorkbench's evaluation",
  millm: 'from miServer scoring',
};

function pairedText(s: SetFigure): string {
  const p = s.paired;
  if (!p) return '';
  if (!p.available) return p.reason ?? 'not available';
  const from = p.source ? ` · ${SOURCE_WORDS[p.source] ?? p.source}` : '';
  return `${pct(p.paired)} ${interval(p.ci)}, ${count(p.pairs)} pairs${from}`;
}

function skippedTitle(s: SetFigure): string | undefined {
  const skipped = s.paired?.skipped ?? [];
  return skipped.length ? skipped.map((k) => `${k.source}: ${k.reason}`).join('\n') : undefined;
}

function Commits({ commits }: { commits: CommitRow[] | null | undefined }) {
  if (!commits) {
    return (
      <p className="text-xs text-slate-500 dark:text-slate-400" data-testid="commits-not-recorded">
        Commits: not recorded (a snapshot from before feature 011).
      </p>
    );
  }
  return (
    <ul className="stack-y-1 text-xs" data-testid="commits">
      {commits.map((c) => (
        <li key={c.role_id} className="flex flex-wrap items-center gap-2" data-testid={`commit-${c.role}`}>
          <span>{ROLE_WORDS[c.role]} · {c.view_name ?? c.probe_dataset_id}</span>
          <span className="font-mono" title={c.commit ?? undefined}>{c.commit ? c.commit.slice(0, 12) : 'no commit'}</span>
          <CommitCheckBadge check={c.commit_check} phrase={c.commit_check_phrase} />
        </li>
      ))}
    </ul>
  );
}

/** ENH-014 PW2 FR-PW2.14: mark a probe as used as a training reward (no unmark, TQ9). */
export interface RewardMarking {
  /** Why marking is not possible here (miWorkbench not configured), or null. */
  unavailable: string | null;
  marked: Record<string, unknown>;
  refusal: { probeId: string; refusal: FormRefusal } | null;
  onMark: (probeId: string, reason: string) => Promise<boolean>;
}

function MarkReward({ probeId, marking }: { probeId: string; marking: RewardMarking }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const btn = 'rounded-control border border-slate-300 dark:border-slate-600 px-2 py-1 text-xs focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';
  return (
    <div className="mt-2 stack-y-1" data-testid="mark-reward">
      {!open ? (
        <button type="button" className={btn} disabled={marking.unavailable !== null} title={marking.unavailable ?? undefined} onClick={() => setOpen(true)}>
          Mark as reward probe
        </button>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-xs text-slate-600 dark:text-slate-300">Why this probe is used as a training reward
            <input aria-label={`Reward reason for ${probeId}`} className="block rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1 text-sm" value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button type="button" className={btn} disabled={reason.trim() === ''} onClick={async () => { if (await marking.onMark(probeId, reason.trim())) setOpen(false); }}>
            Record the reward mark
          </button>
          <button type="button" className={btn} onClick={() => setOpen(false)}>Cancel</button>
        </div>
      )}
      <p className="text-xs text-slate-500 dark:text-slate-400">A reward probe is never shown as an evaluation again, and the mark cannot be undone.</p>
      {marking.refusal?.probeId === probeId && <RefusalBox refusal={marking.refusal.refusal} testId="reward-refusal" />}
    </div>
  );
}

function Probe({ figure, marking }: { figure: ProbeFigure; marking?: RewardMarking }) {
  const reward = figure.reward || Boolean(marking?.marked[figure.probe_id]);
  return (
    <div className="rounded-card border border-slate-200 dark:border-slate-700/60 p-3" data-testid={`probe-${figure.probe_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm">
          <span className="font-mono">{figure.probe_id}</span> · <span data-testid="probe-architecture">{archLabel(figure.architecture)}</span> · layer {figure.layer} · {figure.rule}
          {figure.selected ? ' · selected' : ''}
          {figure.gone ? ' · no longer in miWorkbench' : ''}
        </div>
        {reward ? (
          <RewardMarkBadge />
        ) : (
          <span title={figure.rung_next_step ?? ''} className="rounded-full bg-emerald-100 dark:bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-800 dark:text-emerald-200" data-testid="rung-pill">
            miWorkbench · {figure.rung_language ?? `rung ${figure.rung}`}
          </span>
        )}
      </div>
      <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
        Threshold {figure.threshold.toFixed(2)} cut at {pct(figure.target_fpr)} false positive rate (realised {pct(figure.realised_fpr)})
      </div>
      {!reward && (
        <table className="mt-2 w-full text-xs tabular-nums">
          <thead>
            <tr className="text-slate-500 dark:text-slate-400"><th className="text-left font-medium">Set</th><th className="text-right font-medium">AUROC [95% CI]</th><th className="text-right font-medium">n+ / n−</th><th className="text-right font-medium">Firing</th></tr>
          </thead>
          <tbody>
            {figure.sets.map((s) => (
              <tr key={s.probe_dataset_id} className="border-t border-slate-200 dark:border-slate-700/60">
                <td className="py-1">{s.role ? ROLE_WORDS[s.role] : ''} · {s.view_name}</td>
                <td className="text-right">{auroc(s.auroc)} {interval(s.ci)}</td>
                <td className="text-right">{count(s.n_positive)} / {count(s.n_negative)}</td>
                <td className="text-right">
                  {s.firing
                    ? s.firing.unreachable
                      ? 'unreachable'
                      : `${firing('positives', s.firing.positives_firing, s.firing.n_positive)}; ${firing('negatives', s.firing.negatives_firing, s.firing.n_negative)}`
                    : 'not reported'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {figure.sets.filter((s) => s.paired).map((s) => (
        <p key={`p-${s.probe_dataset_id}`} className="mt-1 text-xs" data-testid="paired-score" title={skippedTitle(s)}>
          Paired score ({s.view_name}): {pairedText(s)}
        </p>
      ))}
      {figure.caveats.threshold_transfer_caution && <p className="mt-1 text-xs text-amber-800 dark:text-amber-200">miWorkbench: {figure.caveats.threshold_transfer_caution}</p>}
      {figure.judge_runs.length > 0 && <p className="mt-1 text-xs">Compared with a judge on {figure.judge_runs.length} run(s).</p>}
      {marking && !reward && <MarkReward probeId={figure.probe_id} marking={marking} />}
      {figure.evaluation_slot && <EvaluationSlots slots={figure.evaluation_slot} />}
    </div>
  );
}

const NEAR_WORDS: Record<string, string> = {
  passed: 'near duplicates checked: none',
  found: 'near duplicates found',
  not_run: 'near duplicates not checked',
};

/** FR-009.71, TD-027-2: who may evaluate a reward probe, each detector with its separation verdict
 *  and whether the near-duplicate check ran (a snapshot from before it says "not recorded"). */
function EvaluationSlots({ slots }: { slots: RewardEvaluationSlots }) {
  return (
    <div className="mt-2 text-xs" data-testid="evaluation-slots">
      <div className="font-medium">Who may evaluate it</div>
      <ul className="mt-1 stack-y-0.5">
        <li data-testid="slot-judge">A judge: {slots.judge.allowed ? 'allowed' : 'refused'}</li>
        {slots.detectors.map((d) => (
          <li key={d.evaluator} data-testid={`slot-${d.evaluator}`} title={(d.warnings ?? []).join(' ')}>
            <span className="font-mono">{d.evaluator}</span>: {d.allowed ? 'allowed' : 'refused'}
            {d.verdict ? ` · ${d.verdict.replace('_', ' ')}` : ''}
            {' · '}
            {d.near_check ? NEAR_WORDS[d.near_check] : 'near check not recorded'}
            {d.near_pairs ? ` (${d.near_pairs.toLocaleString()} pairs)` : ''}
            <div className="text-slate-500 dark:text-slate-400">{d.reason}</div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ResultsPanel({ results, standalone = false, marking }: { results: ResultsSnapshot | null; standalone?: boolean; marking?: RewardMarking }) {
  // ENH-019 addition (operator 2026-12-29): filter the probes by head type, All by default.
  const [arch, setArch] = useState(ARCH_ALL);
  if (!results) {
    return (
      <p className="text-sm text-slate-500 dark:text-slate-400" data-testid="no-results">
        {standalone
          ? 'No results: results come back only from a configured miWorkbench.'
          : 'No results yet. After miWorkbench trains a probe on this set, press Refresh results.'}
      </p>
    );
  }
  const all = [...results.evaluations, ...results.training_reward];
  const evaluations = results.evaluations.filter((f) => matchesArch(f.architecture, arch));
  const rewards = results.training_reward.filter((f) => matchesArch(f.architecture, arch));
  return (
    <div className="stack-y-3" data-testid="results-panel">
      <div className="text-xs text-slate-500 dark:text-slate-400">Read at {results.read_at} by {results.read_by}</div>
      <Commits commits={results.commits} />
      {results.run_discovery?.note && (
        <p className="text-xs text-amber-800 dark:text-amber-200" data-testid="run-discovery-note">
          {results.run_discovery.note}
        </p>
      )}
      {!results.run_discovery && (
        <p className="text-xs text-slate-500 dark:text-slate-400" data-testid="run-discovery-not-recorded">
          How runs were found: not recorded.
        </p>
      )}
      {all.length > 0 && (
        <div className="flex flex-wrap items-center gap-3" data-testid="results-filters">
          <ArchitectureFilter values={all.map((f) => f.architecture)} value={arch} onChange={setArch} testId="results-arch-filter" />
          <span className="text-xs text-slate-500 dark:text-slate-400" data-testid="results-filter-count">{evaluations.length + rewards.length} of {all.length} probes shown</span>
        </div>
      )}
      {evaluations.map((f) => <Probe key={f.probe_id} figure={f} marking={marking} />)}
      {rewards.length > 0 && (
        <section>
          <h3 className="text-sm font-semibold">Training reward — not an evaluation</h3>
          {rewards.map((f) => <Probe key={f.probe_id} figure={f} />)}
        </section>
      )}
    </div>
  );
}
