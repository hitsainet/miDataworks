// Feature 026 phase 3 (FR-026.21 - .23): a J-Lens concept pair set from a minimal-pair chain in
// concept mode (the judge says 'a' for the seed, 'b' for its counterpart; latent drops a pair whose
// prompt states its concept), and miWorkbench's single-token check over a built set's strings.
import { useState } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';
import type { TokenCheckAnswer } from '@/types/jlens';

import { card, input, primary, secondary } from './styles';

const REASONS: Record<string, string> = {
  not_configured: 'no miWorkbench is configured',
  route_not_served: 'miWorkbench does not serve its token check',
  model_not_in_miworkbench: 'miWorkbench has no such model',
};

export function TokenCheckWords({ check }: { check: TokenCheckAnswer }) {
  if (check.state === 'not_measured') {
    return <span>Not measured: {REASONS[check.reason ?? ''] ?? check.reason}. The set still builds and publishes.</span>;
  }
  return (
    <span>
      Measured {check.strings} string{check.strings === 1 ? '' : 's'}: {check.unusable ?? 0} not a single token.
    </span>
  );
}

export function MinimalPairsCard() {
  const chain = useJlensSetsStore((s) => s.chain);
  const tokenCheck = useJlensSetsStore((s) => s.tokenCheck);
  const startConceptPairs = useJlensSetsStore((s) => s.startConceptPairs);
  const runTokenCheck = useJlensSetsStore((s) => s.runTokenCheck);
  const readTokenCheck = useJlensSetsStore((s) => s.readTokenCheck);
  const [f, setF] = useState({
    version: '', text: 'text', splits: 'train', size: '50', template: '', rubric: '', model: '',
    concept: 'concept', answer: 'answer', conceptB: 'concept_b', answerB: 'answer_b',
  });
  const [latent, setLatent] = useState(false);
  const [clamp, setClamp] = useState(false);
  const [checkVersion, setCheckVersion] = useState('');
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const ready = f.version.trim() && f.template.trim() && f.rubric.trim() && f.model.trim() && Number(f.size) > 0;
  const field = (k: keyof typeof f, label: string) => (
    <input aria-label={label} placeholder={label} className={input} value={f[k]} onChange={set(k)} />
  );
  const check = checkVersion.trim() ? tokenCheck[checkVersion.trim()] : undefined;
  return (
    <section className={card} data-testid="minimal-pairs-card">
      <h2 className="text-base font-semibold">Concept pairs</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Each seed row names its concept and answer and the ones its counterpart must express. The judge must say a for
        the seed and b for the counterpart; pairs are split dev and test with both rows of a pair in one split.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        {field('version', 'Seed version ID')}
        {field('model', 'Pair model ID')}
        {field('text', 'Text column')}
        {field('splits', 'Seed splits')}
        {field('size', 'Pairs to make')}
        {field('template', 'Respond template ID')}
        {field('rubric', 'Concept rubric ID')}
        {field('concept', 'Concept column')}
        {field('answer', 'Answer column')}
        {field('conceptB', 'Counterpart concept column')}
        {field('answerB', 'Counterpart answer column')}
      </div>
      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-1">
          <input type="checkbox" aria-label="Latent concepts only" checked={latent} onChange={(e) => setLatent(e.target.checked)} />
          Latent only (drop a pair whose prompt states its concept)
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" aria-label="Also for clamp" checked={clamp} onChange={(e) => setClamp(e.target.checked)} />
          Also for clamp
        </label>
      </div>
      <button
        type="button"
        className={primary}
        disabled={!ready}
        onClick={() =>
          void startConceptPairs({
            input_version_id: f.version.trim(),
            text_column: f.text.trim(),
            seed_splits: f.splits.split(/[\s,]+/).filter(Boolean),
            sample_size: Number(f.size),
            respond_template_id: f.template.trim(),
            rubric_id: f.rubric.trim(),
            flip_from: 'a',
            flip_to: 'b',
            concept_mode: {
              model_id: f.model.trim(),
              concept_column: f.concept.trim(),
              answer_column: f.answer.trim(),
              concept_b_column: f.conceptB.trim(),
              answer_b_column: f.answerB.trim(),
              uses: clamp ? ['swap', 'clamp'] : ['swap'],
              latent,
            },
          })
        }
      >
        Start concept pairs
      </button>
      {chain && (
        <p className="text-sm" data-testid="concept-chain">
          Chain <span className="font-mono">{chain.id}</span> is {chain.state} at stage {chain.stage}.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-2 border-t border-slate-200 dark:border-slate-700 pt-3">
        <input aria-label="Pair set version ID" placeholder="Pair set version ID" className={input} value={checkVersion} onChange={(e) => setCheckVersion(e.target.value)} />
        <button type="button" className={secondary} disabled={!checkVersion.trim()} onClick={() => void runTokenCheck(checkVersion.trim())}>
          Check tokens
        </button>
        <button type="button" className={secondary} disabled={!checkVersion.trim()} onClick={() => void readTokenCheck(checkVersion.trim())}>
          Read last check
        </button>
      </div>
      {check && (
        <p className="text-sm" data-testid="token-check-result"><TokenCheckWords check={check} /></p>
      )}
    </section>
  );
}
