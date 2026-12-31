// "Compare with a label column" (ENH-014 PW2 FR-PW2.21; ENH-006 D116 G4): how often a calibration
// set's human labels agree with a version's label column, overall, split by the column's yes and
// no, and per stratum. Read-only: nothing is stored. Every figure names its sample and carries its
// 95% Wilson interval (PPRD section 7.1).
import { useState } from 'react';

import { RefusalBox } from '@/components/common/RefusalBox';
import { useCalibrationStore } from '@/stores/calibrationStore';
import type { AgreementFigure, CalibrationSet } from '@/types/calibration';

import { fmt3, fmtInt, fmtPct } from './format';

const input = 'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 outline-hidden';
const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-indigo-500';

/** "87.5% [0.811, 0.920] (95% Wilson interval), 112 of 128 rows agree". */
export function agreementText(f: AgreementFigure): string {
  if (f.agreement === null) return `no rows to compare (n = ${fmtInt(f.rows)})`;
  const ci = f.ci_low !== null && f.ci_high !== null ? ` [${fmt3(f.ci_low)}, ${fmt3(f.ci_high)}] (95% Wilson interval)` : '';
  return `${fmtPct(f.agreement)}${ci}, ${fmtInt(f.agree)} of ${fmtInt(f.rows)} rows agree`;
}

export function LabelAgreementCompare({ set }: { set: CalibrationSet }) {
  const compareLabelColumn = useCalibrationStore((s) => s.compareLabelColumn);
  const answer = useCalibrationStore((s) => s.labelAgreements[set.id]);
  const refusal = useCalibrationStore((s) => (s.labelAgreementError?.setId === set.id ? s.labelAgreementError.refusal : null));
  const [open, setOpen] = useState(false);
  const [versionId, setVersionId] = useState(set.version_id);
  const [column, setColumn] = useState('');
  const [positive, setPositive] = useState('');
  const [split, setSplit] = useState('');
  if (!open) {
    return <button type="button" className={secondary} onClick={() => setOpen(true)}>Compare with a label column</button>;
  }
  const ready = versionId.trim() !== '' && column.trim() !== '' && positive.trim() !== '';
  return (
    <div className="stack-y-2" data-testid={`label-agreement-${set.id}`}>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-slate-600 dark:text-slate-300">Version ID<input aria-label="Compared version ID" className={`${input} block font-mono`} value={versionId} onChange={(e) => setVersionId(e.target.value)} /></label>
        <label className="text-xs text-slate-600 dark:text-slate-300">Label column<input aria-label="Compared label column" className={`${input} block font-mono`} value={column} onChange={(e) => setColumn(e.target.value)} /></label>
        <label className="text-xs text-slate-600 dark:text-slate-300">The column&apos;s positive value<input aria-label="Compared positive value" className={`${input} block font-mono`} value={positive} onChange={(e) => setPositive(e.target.value)} /></label>
        <label className="text-xs text-slate-600 dark:text-slate-300">Split (optional)<input aria-label="Compared split" className={`${input} block font-mono`} value={split} onChange={(e) => setSplit(e.target.value)} /></label>
        <button
          type="button"
          className={secondary}
          disabled={!ready}
          onClick={() =>
            void compareLabelColumn(set.id, {
              version_id: versionId.trim(),
              label_column: column.trim(),
              positive_value: positive.trim(),
              ...(split.trim() ? { split: split.trim() } : {}),
            })
          }
        >
          Compare the labels
        </button>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">Read-only: the comparison is computed now and nothing is stored.</p>
      <RefusalBox refusal={refusal} testId="label-agreement-refusal" />
      {answer && (
        <div className="text-sm stack-y-1" data-testid="label-agreement-result">
          <p data-testid="label-agreement-overall">Overall: {agreementText(answer.overall)}.</p>
          <p className="text-xs">Where {answer.label_column} = {answer.positive_value}: {agreementText(answer.overall.column_yes)}.</p>
          <p className="text-xs">Where it is not: {agreementText(answer.overall.column_no)}.</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {fmtInt(answer.labelled_rows_found)} of {fmtInt(answer.labelled_rows)} human-labelled rows found in version {answer.version_id}
            {answer.split ? ` split ${answer.split}` : ''}; {fmtInt(answer.rows_no_value)} with no value, {fmtInt(answer.rows_excluded)} excluded.
          </p>
          {answer.strata.length > 0 && (
            <ul className="text-xs" data-testid="label-agreement-strata">
              {answer.strata.map((st) => (
                <li key={JSON.stringify(st.values)}>{Object.entries(st.values).map(([k, v]) => `${k} ${v}`).join(', ')}: {agreementText(st)}</li>
              ))}
              {answer.strata_truncated && <li>…{fmtInt(answer.strata_total - answer.strata.length)} more strata not shown.</li>}
            </ul>
          )}
          <p className="text-xs">{answer.note}</p>
        </div>
      )}
    </div>
  );
}
