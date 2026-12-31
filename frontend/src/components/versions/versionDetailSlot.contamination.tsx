// ENH-014 FR-PW2.30: the contamination check. Shows the stored result (GET
// /versions/{id}/contamination, curationApi.contamination's first caller) and runs a new one against
// the benchmarks the detector sets name (POST /versions/{id}/contamination). A benchmark must be
// imported at its pinned revision; the server refuses any other revision.
// 026 FR-026.3: rows shorter than n words cannot be measured; the card names them beside the overlap
// figure, and a benchmark line is never green while some rows went unmeasured.
import { useEffect, useState } from 'react';

import { Button } from '@/components/common/Button';
import type { VersionSlot } from '@/components/versions/versionSlots';
import { useCurationStore } from '@/stores/curationStore';
import type { Version } from '@/types/versions';
import { formatEt } from '@/utils/format';

export function ContaminationSlot({ version }: { version: Version }) {
  const report = useCurationStore((s) => s.contaminationByVersion[version.id]);
  const benchmarks = useCurationStore((s) => s.benchmarks);
  const running = useCurationStore((s) => s.running.contamination ?? false);
  const error = useCurationStore((s) => s.errors.contamination ?? null);
  const fetchContamination = useCurationStore((s) => s.fetchContamination);
  const fetchBenchmarks = useCurationStore((s) => s.fetchBenchmarks);
  const runContamination = useCurationStore((s) => s.runContamination);
  const [chosen, setChosen] = useState<string[]>([]);
  useEffect(() => {
    void fetchContamination(version.id);
    void fetchBenchmarks();
  }, [version.id, fetchContamination, fetchBenchmarks]);
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const result = report?.result ?? null;

  return (
    <div className="text-sm stack-y-3">
      {report === undefined && !error && <p className="text-slate-500 dark:text-slate-400">Loading the contamination check…</p>}
      {report === null && <p className="text-slate-500 dark:text-slate-400" data-testid="contamination-none">No contamination check has been run on this version.</p>}
      {result && (
        <div data-testid="contamination-result">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {result.n_rows.toLocaleString('en-US')} rows checked for shared {result.n}-word sequences ({result.statistic}){report?.completed_at ? `, ${formatEt(report.completed_at)}` : ''}.
          </p>
          {result.rows_unmeasured > 0 && (
            <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="contamination-unmeasured">
              {result.rows_unmeasured.toLocaleString('en-US')} rows not measured (shorter than {result.n} words): no benchmark can say whether they overlap.
            </p>
          )}
          <ul className="mt-1 stack-y-1">
            {result.benchmarks.map((b) => (
              <li
                key={b.source_id}
                className={b.rows_overlapping || b.rows_unmeasured ? 'text-amber-700 dark:text-amber-300' : 'text-green-700 dark:text-green-300'}
              >
                {b.benchmark}@{b.revision.slice(0, 12)}: {b.rows_overlapping.toLocaleString('en-US')} of {result.n_rows.toLocaleString('en-US')} rows overlap its {b.items.toLocaleString('en-US')} items (largest overlap {(b.max_overlap * 100).toFixed(1)}% of a row's sequences)
                {b.items_unmeasured > 0 && `; ${b.items_unmeasured.toLocaleString('en-US')} of its ${b.items.toLocaleString('en-US')} items are shorter than ${result.n} words and can never match`}
              </li>
            ))}
          </ul>
        </div>
      )}
      <fieldset>
        <legend className="text-xs text-slate-600 dark:text-slate-300 mb-1">Benchmarks the detector sets name</legend>
        {benchmarks !== null && benchmarks.length === 0 && (
          <p className="text-xs text-slate-500 dark:text-slate-400">No detector set names a benchmark, so there is nothing to check against.</p>
        )}
        {(benchmarks ?? []).map((b) => (
          <label key={b.source_id} className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={chosen.includes(b.source_id)} disabled={!b.imported} onChange={() => toggle(b.source_id)} aria-label={`Check against ${b.display_name ?? b.repo_id ?? b.source_id}`} />
            <span>{b.display_name ?? b.repo_id ?? b.source_id}{b.imported ? '' : ' (not imported at its pinned revision)'}</span>
          </label>
        ))}
      </fieldset>
      <Button size="sm" variant="secondary" loading={running} disabled={chosen.length === 0 || running} onClick={() => void runContamination(version.id, chosen)}>
        Run contamination check
      </Button>
      {error && <p role="alert" className="text-xs text-red-700 dark:text-red-300">{error}</p>}
    </div>
  );
}

const slot: VersionSlot = {
  id: 'contamination',
  order: 135,
  title: 'Benchmark contamination',
  applies: (v) => v.state !== 'deleted' && v.splits.length > 0,
  Component: ContaminationSlot,
};
export default slot;
