// "Edit set" (ENH-014 PW2 FR-PW2.8): four parts, each saved on its own. The route changes only the
// keys a PATCH carries (its top-level exclude_unset rule), so every part sends exactly its own keys
// and an untouched field keeps its value.
import { useEffect, useState } from 'react';

import { RefusalBox } from '@/components/common/RefusalBox';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import type { DetectorSet, MonitoredRefIn } from '@/types/detectorSets';

import { ROLE_WORDS } from './format';

const input =
  'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 outline-hidden';
const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';
const part = 'rounded-control border border-slate-200 dark:border-slate-700 p-3 stack-y-2';
const hint = 'text-xs text-slate-500 dark:text-slate-400';

const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

function monitoredFrom(current: DetectorSet): { kind: 'role' | 'version'; roleId: string; versionId: string; split: string; column: string } {
  const ref = (current.monitored_ref ?? {}) as Record<string, unknown>;
  return {
    kind: ref.kind === 'version' ? 'version' : 'role',
    roleId: typeof ref.role_id === 'string' ? ref.role_id : '',
    versionId: typeof ref.version_id === 'string' ? ref.version_id : '',
    split: typeof ref.split === 'string' ? ref.split : '',
    column: typeof ref.column === 'string' ? ref.column : '',
  };
}

export function EditSetDialog({ current, sets, onClose }: { current: DetectorSet; sets: Array<{ id: string; name: string }>; onClose: () => void }) {
  const updateSet = useDetectorSetsStore((s) => s.updateSet);
  const editError = useDetectorSetsStore((s) => s.editError);
  const benchmarks = useDetectorSetsStore((s) => s.benchmarks);
  const loadBenchmarks = useDetectorSetsStore((s) => s.loadBenchmarks);
  const [description, setDescription] = useState(current.description ?? '');
  const [meaning, setMeaning] = useState(current.positive_meaning ?? '');
  const [monitored, setMonitored] = useState(() => monitoredFrom(current));
  const [chosen, setChosen] = useState<string[]>(current.benchmark_source_ids ?? []);
  const [extra, setExtra] = useState('');
  const [borrows, setBorrows] = useState(current.borrows_from_set_id ?? '');
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    void loadBenchmarks();
  }, [loadBenchmarks]);

  const save = async (what: string, patch: Parameters<typeof updateSet>[0]) => {
    setSaved(null);
    if (await updateSet(patch)) setSaved(`Saved ${what}.`);
  };
  const monitoredRef: MonitoredRefIn | null =
    monitored.kind === 'role'
      ? monitored.roleId ? { kind: 'role', role_id: monitored.roleId } : null
      : monitored.versionId.trim() && monitored.split.trim() && monitored.column.trim()
        ? { kind: 'version', version_id: monitored.versionId.trim(), split: monitored.split.trim(), column: monitored.column.trim() }
        : null;
  // The catalogue lists the benchmarks some set already names; a first one is named by its source ID.
  const known = benchmarks.map((b) => b.source_id);
  const named = [...new Set([...chosen, ...list(extra)])];
  const others = sets.filter((x) => x.id !== current.id);

  return (
    <div className="mt-3 stack-y-3" data-testid="edit-set">
      <div className={part} data-testid="edit-set-text">
        <h4 className="text-xs font-semibold">Description and positive meaning</h4>
        <textarea aria-label="Set description" rows={2} className={`${input} w-full`} value={description} onChange={(e) => setDescription(e.target.value)} />
        <input aria-label="Set positive meaning" className={`${input} w-full`} value={meaning} onChange={(e) => setMeaning(e.target.value)} />
        <button type="button" className={secondary} onClick={() => void save('the description and positive meaning', { description, positive_meaning: meaning })}>
          Save description and meaning
        </button>
      </div>
      <div className={part} data-testid="edit-set-monitored">
        <h4 className="text-xs font-semibold">Monitored text</h4>
        <p className={hint}>The text the probe will watch in use: one of this set's roles, or a version split and column.</p>
        <select aria-label="Monitored text kind" className={input} value={monitored.kind} onChange={(e) => setMonitored({ ...monitored, kind: e.target.value as 'role' | 'version' })}>
          <option value="role">A role of this set</option>
          <option value="version">A version split and column</option>
        </select>
        {monitored.kind === 'role' ? (
          <select aria-label="Monitored role" className={input} value={monitored.roleId} onChange={(e) => setMonitored({ ...monitored, roleId: e.target.value })}>
            <option value="">Choose a role</option>
            {current.roles.map((r) => <option key={r.id} value={r.id}>{ROLE_WORDS[r.role]} · {r.view_name}</option>)}
          </select>
        ) : (
          <div className="flex flex-wrap gap-2">
            <input aria-label="Monitored version ID" placeholder="Version ID" className={input} value={monitored.versionId} onChange={(e) => setMonitored({ ...monitored, versionId: e.target.value })} />
            <input aria-label="Monitored split" placeholder="Split" className={input} value={monitored.split} onChange={(e) => setMonitored({ ...monitored, split: e.target.value })} />
            <input aria-label="Monitored column" placeholder="Column" className={input} value={monitored.column} onChange={(e) => setMonitored({ ...monitored, column: e.target.value })} />
          </div>
        )}
        <button type="button" className={secondary} disabled={!monitoredRef} onClick={() => monitoredRef && void save('the monitored text', { monitored_ref: monitoredRef })}>
          Save monitored text
        </button>
      </div>
      <div className={part} data-testid="edit-set-benchmarks">
        <h4 className="text-xs font-semibold">Benchmark sources</h4>
        <p className={hint}>Sources (feature 001) holding the behaviour&apos;s benchmarks; the contamination check reads every set&apos;s list. None ticked clears the list.</p>
        {benchmarks.length === 0 && <p className={hint} data-testid="no-benchmarks">No set names a benchmark yet. Name a first one by its source ID below.</p>}
        <ul className="stack-y-1 text-sm">
          {benchmarks.map((b) => (
            <li key={b.source_id}>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  aria-label={`Benchmark ${b.display_name ?? b.repo_id ?? b.source_id}`}
                  checked={chosen.includes(b.source_id)}
                  onChange={(e) => setChosen(e.target.checked ? [...chosen, b.source_id] : chosen.filter((x) => x !== b.source_id))}
                />
                <span>{b.display_name ?? b.repo_id ?? b.source_id}</span>
                <span className={hint}>{b.imported ? 'imported' : 'not imported'} · named by {b.named_by_sets.length} set{b.named_by_sets.length === 1 ? '' : 's'}</span>
              </label>
            </li>
          ))}
          {chosen.filter((x) => !known.includes(x)).map((x) => <li key={x} className="font-mono text-xs">{x} (named on this set)</li>)}
        </ul>
        <input aria-label="More benchmark source IDs" placeholder="More source IDs, comma-separated (optional)" className={`${input} w-full`} value={extra} onChange={(e) => setExtra(e.target.value)} />
        <button type="button" className={secondary} onClick={() => void save('the benchmark sources', { benchmark_source_ids: named })}>
          Save benchmarks
        </button>
      </div>
      <div className={part} data-testid="edit-set-borrows">
        <h4 className="text-xs font-semibold">Borrows rows from set</h4>
        <p className={hint}>A training-only set borrows its evaluation, out-of-distribution and calibration roles from a sibling set.</p>
        <select aria-label="Borrows rows from set" className={input} value={borrows} onChange={(e) => setBorrows(e.target.value)}>
          <option value="">No set (borrows nothing)</option>
          {others.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
        <button type="button" className={secondary} onClick={() => void save('the borrowed rows', { borrows_from_set_id: borrows })}>
          Save borrowed rows
        </button>
      </div>
      <RefusalBox refusal={editError} testId="edit-set-refusal" />
      {saved && !editError && <p role="status" className="text-sm" data-testid="edit-set-saved">{saved}</p>}
      <button type="button" className={secondary} onClick={onClose}>Close the editor</button>
    </div>
  );
}
