// Export (FR-008.25, 008.41): TRL-ready files (TRL is Hugging Face's Transformer Reinforcement
// Learning library), miForge sets and, ENH-014 FR-PW2.31, reward bundles (008 FR-008.46 - .49).
// FR-PW2.32: "Validate for TRL" runs the TRL format validator in check mode before an export.
import { Download, ScanSearch } from 'lucide-react';
import { useEffect, useState } from 'react';

import { Button } from '@/components/common/Button';
import { Card } from '@/components/common/Card';
import { useCurationStore } from '@/stores/curationStore';
import { useLabelingStore } from '@/stores/labelingStore';
import type { TrlValidation } from '@/types/curation';
import type { ExportRequest } from '@/types/publishing';

type Tab = 'trl' | 'miforge_set' | 'reward_bundle';
const TAB_LABEL: Record<Tab, string> = { trl: 'TRL files', miforge_set: 'miForge set', reward_bundle: 'Reward bundle' };

const TRL_TYPES = ['sft', 'dpo', 'kto', 'grpo_prompt', 'prm'];
const SETS = ['prompt_set', 'corpus', 'preference_pairs', 'test_set', 'retention_set'];

export function ExportPanel({ versionId, labelColumn, onExport }: { versionId: string; labelColumn: string; onExport: (r: ExportRequest) => void }) {
  const [tab, setTab] = useState<Tab>('trl');
  const [kind, setKind] = useState('dpo');
  const [setKindValue, setSetKind] = useState('prompt_set');
  const [format, setFormat] = useState<'parquet' | 'jsonl'>('parquet');
  const field = 'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500';
  const label = tab === 'trl' ? `Export ${kind.replace('_prompt', '').toUpperCase()} files` : tab === 'miforge_set' ? 'Export to miForge' : 'Export a reward bundle';
  const reward = useRewardForm(tab === 'reward_bundle');
  const validateTrl = useCurationStore((s) => s.validateTrl);
  const validating = useCurationStore((s) => s.running.trl ?? false);
  const trlError = useCurationStore((s) => s.errors.trl ?? null);
  // The findings belong to the version and TRL type they were run for; another choice hides them.
  const [checked, setChecked] = useState<{ key: string; result: TrlValidation } | null>(null);
  const validation = checked && checked.key === `${versionId}|${kind}` ? checked.result : null;
  const validate = async () => {
    const result = await validateTrl(versionId, kind);
    setChecked(result ? { key: `${versionId}|${kind}`, result } : null);
  };
  const request = (): ExportRequest | null =>
    tab === 'trl'
      ? { target: 'trl', version_id: versionId, trl_type: kind, format, label_column: labelColumn || null }
      : tab === 'miforge_set'
        ? { target: 'miforge_set', version_id: versionId, miforge_set_kind: setKindValue, format, label_column: labelColumn || null }
        : reward.request(versionId);
  return (
    <Card className="mb-6" data-testid="export-panel">
      <div className="font-semibold mb-1">Export</div>
      <div className="text-xs text-slate-500 dark:text-slate-400 mb-3">
        Files with exactly the columns the trainer reads, a row-key file beside each, and the handoff manifest. Every export is checked by the TRL format validator first; nothing is pushed to the Hub.
      </div>
      <div role="tablist" className="flex gap-2 mb-3">
        {(['trl', 'miforge_set', 'reward_bundle'] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={`rounded-control px-3 py-1 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 ${tab === t ? 'bg-indigo-500 text-white' : 'border border-slate-300 dark:border-slate-600'}`} onClick={() => setTab(t)}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-end gap-3">
        {tab === 'reward_bundle' ? (
          reward.fields(field)
        ) : tab === 'trl' ? (
          <label className="text-sm">
            Type
            <select className={`${field} ml-2`} value={kind} onChange={(e) => setKind(e.target.value)}>
              {TRL_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
        ) : (
          <label className="text-sm">
            Set kind
            <select className={`${field} ml-2`} value={setKindValue} onChange={(e) => setSetKind(e.target.value)}>
              {SETS.map((t) => <option key={t} value={t}>{t.replace('_', ' ')}</option>)}
            </select>
          </label>
        )}
        {tab !== 'reward_bundle' && (
          <label className="text-sm">
            Format
            <select className={`${field} ml-2`} value={format} onChange={(e) => setFormat(e.target.value as 'parquet' | 'jsonl')}>
              <option value="parquet">Parquet</option>
              <option value="jsonl">JSON Lines</option>
            </select>
          </label>
        )}
        {tab === 'trl' && (
          <Button variant="secondary" leftIcon={<ScanSearch className="w-4 h-4" />} disabled={!versionId} loading={validating} onClick={() => void validate()}>
            Validate for TRL
          </Button>
        )}
        <Button
          variant="secondary"
          leftIcon={<Download className="w-4 h-4" />}
          disabled={!versionId || (tab === 'reward_bundle' && !reward.ready)}
          onClick={() => {
            const r = request();
            if (r) onExport(r);
          }}
        >
          {label}
        </Button>
      </div>
      {tab === 'reward_bundle' && reward.problem && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{reward.problem}</p>}
      {tab === 'trl' && validation && <TrlFindings result={validation} />}
      {tab === 'trl' && trlError && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{trlError}</p>}
    </Card>
  );
}

/** FR-PW2.32: the validator's findings, read before Export. */
function TrlFindings({ result }: { result: TrlValidation }) {
  const failed = Object.entries(result.failure_counts);
  return (
    <div className="mt-3 text-sm" data-testid="trl-validation">
      <p className={result.valid ? 'text-green-700 dark:text-green-300' : 'text-amber-700 dark:text-amber-300'}>
        {result.valid
          ? `Valid for TRL ${result.trl_version} ${result.target_type}: all ${result.rows.toLocaleString('en-US')} rows pass${result.variant ? ` (columns ${result.variant.join(', ')})` : ''}.`
          : `Not valid for TRL ${result.trl_version} ${result.target_type}: ${failed.map(([rule, n]) => `${rule} failed on ${n.toLocaleString('en-US')} row${n === 1 ? '' : 's'}`).join('; ')} (of ${result.rows.toLocaleString('en-US')} rows).`}
      </p>
      {result.failures.length > 0 && (
        <ul className="mt-1 text-xs text-slate-600 dark:text-slate-300">
          {result.failures.slice(0, 5).map((f, i) => (
            <li key={i}>{f.rule} · {f.column}{f.row_key ? ` · row ${f.row_key.slice(0, 12)}` : ''}: {f.message}</li>
          ))}
        </ul>
      )}
      {result.not_checked.length > 0 && (
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Not checked: {result.not_checked.map((n) => `${n.rule} (${n.reason})`).join('; ')}.</p>
      )}
    </div>
  );
}

/** FR-PW2.31: the reward bundle's fields: a pointwise or binary rubric, the judge model, and the
 *  optional reward per verdict, question and seed. The server validates each again. */
function useRewardForm(active: boolean) {
  const rubrics = useLabelingStore((s) => s.rubrics);
  const fetchRubrics = useLabelingStore((s) => s.fetchRubrics);
  const [rubricId, setRubricId] = useState('');
  const [judge, setJudge] = useState('');
  const [scores, setScores] = useState('');
  const [question, setQuestion] = useState('');
  const [seed, setSeed] = useState('');
  useEffect(() => {
    if (active) void fetchRubrics();
  }, [active, fetchRubrics]);
  const usable = rubrics.filter((r) => r.style === 'pointwise' || r.style === 'binary');
  let parsedScores: Record<string, number> | undefined;
  let problem: string | null = null;
  if (scores.trim()) {
    try {
      const value = JSON.parse(scores) as unknown;
      if (!value || typeof value !== 'object' || Array.isArray(value) || Object.values(value).some((n) => typeof n !== 'number')) throw new Error('shape');
      parsedScores = value as Record<string, number>;
    } catch {
      problem = 'Reward per verdict must be a JSON object of numbers, for example {"yes": 1, "no": 0}.';
    }
  }
  if (seed.trim() && !/^\d+$/.test(seed.trim())) problem = 'The seed is a whole number, 0 or more.';
  const ready = Boolean(rubricId && judge.trim() && !problem);
  const request = (versionId: string): ExportRequest | null =>
    ready
      ? {
          target: 'reward_bundle',
          version_id: versionId,
          rubric_id: rubricId,
          judge_model_id: judge.trim(),
          ...(parsedScores ? { verdict_scores: parsedScores } : {}),
          ...(question.trim() ? { question: question.trim() } : {}),
          ...(seed.trim() ? { seed: Number(seed.trim()) } : {}),
        }
      : null;
  const fields = (field: string) => (
    <>
      <label className="text-sm">
        Rubric
        <select aria-label="Rubric" className={`${field} ml-2`} value={rubricId} onChange={(e) => setRubricId(e.target.value)}>
          <option value="">Choose a pointwise or binary rubric</option>
          {usable.map((r) => <option key={r.id} value={r.id}>{r.name} v{r.version} ({r.style})</option>)}
        </select>
      </label>
      <label className="text-sm">
        Judge model
        <input aria-label="Judge model" className={`${field} ml-2 font-mono`} value={judge} placeholder="org/model" onChange={(e) => setJudge(e.target.value)} />
      </label>
      <label className="text-sm">
        Reward per verdict (optional)
        <input aria-label="Reward per verdict" className={`${field} ml-2 font-mono`} value={scores} placeholder='{"yes": 1, "no": 0}' onChange={(e) => setScores(e.target.value)} />
      </label>
      <label className="text-sm">
        Question (optional)
        <input aria-label="Question" className={`${field} ml-2`} value={question} onChange={(e) => setQuestion(e.target.value)} />
      </label>
      <label className="text-sm">
        Seed (optional)
        <input aria-label="Seed" inputMode="numeric" className={`${field} ml-2 w-28`} value={seed} onChange={(e) => setSeed(e.target.value)} />
      </label>
    </>
  );
  return { ready, problem, request, fields };
}
