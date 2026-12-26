// "Compare probe and judge" (ENH-014 PW2 FR-PW2.12; FR-009.52 - FR-009.56): a probe-verdict label
// run and a judge label run on the same rows of one of the set's roles, against a reference (a label
// column or a label run). The answer is shown in AgreementReportView. The report reads stored label
// runs only; a probe-verdict run is scored by miServer, so without one the action is disabled and
// says so.
import { useEffect, useMemo, useState } from 'react';

import { RefusalBox } from '@/components/common/RefusalBox';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import { useLabelRunsStore } from '@/stores/labelRunsStore';
import type { AgreementReportIn, DetectorSet } from '@/types/detectorSets';

import { AgreementReportView } from './AgreementReportView';
import { ROLE_WORDS } from './format';

const input =
  'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 outline-hidden';
const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';
const label = 'text-xs text-slate-600 dark:text-slate-300';

const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function needsProbeRun(noMiServer: boolean): string {
  return noMiServer
    ? 'Comparing needs a probe-verdict label run, which miServer scores, and miServer is not configured.'
    : 'Comparing needs a completed probe-verdict label run (scored by miServer); there is none yet.';
}

export function AgreementReportForm({ current, noMiServer }: { current: DetectorSet; noMiServer: boolean }) {
  const runs = useLabelRunsStore((s) => s.list);
  const fetchRuns = useLabelRunsStore((s) => s.fetchRuns);
  const createAgreementReport = useDetectorSetsStore((s) => s.createAgreementReport);
  const report = useDetectorSetsStore((s) => s.agreement);
  const error = useDetectorSetsStore((s) => s.agreementError);
  const [open, setOpen] = useState(false);
  const [roleId, setRoleId] = useState(current.roles[0]?.id ?? '');
  const role = current.roles.find((r) => r.id === roleId) ?? null;
  const [probeRun, setProbeRun] = useState('');
  const [judgeRun, setJudgeRun] = useState('');
  const [refKind, setRefKind] = useState<'label_column' | 'label_run'>('label_column');
  const [column, setColumn] = useState(role?.label_column ?? '');
  const [positives, setPositives] = useState('');
  const [negatives, setNegatives] = useState('');
  const [refRun, setRefRun] = useState('');
  const [toReview, setToReview] = useState(false);
  useEffect(() => {
    if (open) void fetchRuns();
  }, [open, fetchRuns]);

  const done = runs.filter((r) => r.state === 'completed');
  const probeRuns = done.filter((r) => r.kind === 'probe_verdict');
  const judgeRuns = done.filter((r) => r.kind === 'judge' || r.kind === 'aggregate' || r.kind === 'classifier');
  const train = current.roles.find((r) => r.role === 'train');
  const chooseRole = (id: string) => {
    setRoleId(id);
    const r = current.roles.find((x) => x.id === id);
    setColumn(r?.label_column ?? '');
    setPositives(Object.entries(r?.label_mapping ?? {}).filter(([, t]) => t === 'positive').map(([v]) => v).join(', '));
    setNegatives(Object.entries(r?.label_mapping ?? {}).filter(([, t]) => t === 'negative').map(([v]) => v).join(', '));
  };
  const body = useMemo<AgreementReportIn | null>(() => {
    if (!role || !probeRun || !judgeRun) return null;
    const reference: AgreementReportIn['reference'] | null =
      refKind === 'label_column'
        ? column.trim() && list(positives).length && list(negatives).length
          ? { kind: 'label_column', column: column.trim(), positive_values: list(positives), negative_values: list(negatives) }
          : null
        : refRun ? { kind: 'label_run', label_run_id: refRun } : null;
    if (!reference) return null;
    return {
      version_id: role.version_id,
      split: role.split,
      probe_label_run_id: probeRun,
      judge_label_run_id: judgeRun,
      reference,
      training_version_id: train?.version_id ?? null,
      send_disagreements_to_review: toReview,
    };
  }, [role, probeRun, judgeRun, refKind, column, positives, negatives, refRun, train, toReview]);

  if (!open) {
    return (
      <button type="button" className={secondary} onClick={() => { chooseRole(roleId); setOpen(true); }}>
        Compare probe and judge
      </button>
    );
  }
  const noProbe = probeRuns.length === 0;
  return (
    <div className="stack-y-2 rounded-control border border-slate-200 dark:border-slate-700 p-3" data-testid="agreement-form">
      <h4 className="text-xs font-semibold">Compare a probe with a judge on the same rows</h4>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className={label}>Rows compared
          <select aria-label="Rows compared" className={`${input} block w-full`} value={roleId} onChange={(e) => chooseRole(e.target.value)}>
            {current.roles.map((r) => <option key={r.id} value={r.id}>{ROLE_WORDS[r.role]} · {r.dataset_name ?? r.version_id} v{r.version_number ?? '?'} · split {r.split}</option>)}
          </select>
        </label>
        <label className={label}>Probe-verdict label run
          <select aria-label="Probe label run" className={`${input} block w-full`} value={probeRun} disabled={noProbe} onChange={(e) => setProbeRun(e.target.value)}>
            <option value="">Choose a probe-verdict run</option>
            {probeRuns.map((r) => <option key={r.id} value={r.id}>{r.id}</option>)}
          </select>
        </label>
        <label className={label}>Judge label run
          <select aria-label="Judge label run" className={`${input} block w-full`} value={judgeRun} onChange={(e) => setJudgeRun(e.target.value)}>
            <option value="">Choose a judge run</option>
            {judgeRuns.map((r) => <option key={r.id} value={r.id}>{r.id} ({r.kind})</option>)}
          </select>
        </label>
        <label className={label}>Reference
          <select aria-label="Reference kind" className={`${input} block w-full`} value={refKind} onChange={(e) => setRefKind(e.target.value as 'label_column' | 'label_run')}>
            <option value="label_column">A label column of these rows</option>
            <option value="label_run">Another label run</option>
          </select>
        </label>
        {refKind === 'label_column' ? (
          <>
            <label className={label}>Reference column<input aria-label="Reference column" className={`${input} block w-full font-mono`} value={column} onChange={(e) => setColumn(e.target.value)} /></label>
            <label className={label}>Positive values (comma-separated)<input aria-label="Reference positive values" className={`${input} block w-full font-mono`} value={positives} onChange={(e) => setPositives(e.target.value)} /></label>
            <label className={label}>Negative values (comma-separated)<input aria-label="Reference negative values" className={`${input} block w-full font-mono`} value={negatives} onChange={(e) => setNegatives(e.target.value)} /></label>
          </>
        ) : (
          <label className={label}>Reference label run
            <select aria-label="Reference label run" className={`${input} block w-full`} value={refRun} onChange={(e) => setRefRun(e.target.value)}>
              <option value="">Choose a run</option>
              {done.map((r) => <option key={r.id} value={r.id}>{r.id} ({r.kind})</option>)}
            </select>
          </label>
        )}
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        Training version: {train ? `${train.dataset_name ?? train.version_id} v${train.version_number ?? '?'}` : 'none'}; a judge that labelled the training rows is flagged as the probe&apos;s own teacher.
      </p>
      <label className="inline-flex items-center gap-2 text-sm">
        <input type="checkbox" aria-label="Send disagreements to review" checked={toReview} onChange={(e) => setToReview(e.target.checked)} />
        Send disagreements to review
      </label>
      {noProbe && <p className="text-xs text-slate-600 dark:text-slate-300" data-testid="agreement-needs-probe">{needsProbeRun(noMiServer)}</p>}
      <button type="button" className={secondary} disabled={noProbe || !body} onClick={() => body && void createAgreementReport(body)}>
        Compare and store the report
      </button>
      <RefusalBox refusal={error} testId="agreement-refusal" />
      {report && (
        <div className="stack-y-1" data-testid="agreement-result">
          <AgreementReportView figures={report.figures} />
          <p className="text-xs">{report.wording}</p>
          {report.judge_is_training_labeler && <p className="text-xs text-amber-800 dark:text-amber-200">The judge labelled the training rows, so it is not an independent reference.</p>}
          {report.review_queue_id && <p className="text-xs">Disagreements are in review queue {report.review_queue_id}.</p>}
        </div>
      )}
    </div>
  );
}
