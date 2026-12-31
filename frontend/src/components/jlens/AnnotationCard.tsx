// Feature 026 phase 5 (FR-026.31 - .35): annotation sets. Features come from an upload (works with no
// miWorkbench) or a pull from miWorkbench; judges from different families are bound and aggregated
// (independence warnings shown, never a refusal); the labels set keeps the gate columns; four review
// queues are made in one call.
import { useState } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';

import { card, input, primary, secondary } from './styles';

const list = (text: string) => text.split(/[\n,]/).map((s) => s.trim()).filter(Boolean);

function parseRows(text: string): Record<string, unknown>[] | undefined {
  if (!text.trim()) return undefined;
  try {
    const value: unknown = JSON.parse(text);
    return Array.isArray(value) && value.length > 0 ? (value as Record<string, unknown>[]) : undefined;
  } catch {
    return undefined;
  }
}

export function AnnotationCard() {
  const features = useJlensSetsStore((s) => s.features);
  const judging = useJlensSetsStore((s) => s.judging);
  const queues = useJlensSetsStore((s) => s.queues);
  const labels = useJlensSetsStore((s) => s.labels);
  const importAnnotationFeatures = useJlensSetsStore((s) => s.importAnnotationFeatures);
  const startAnnotationJudging = useJlensSetsStore((s) => s.startAnnotationJudging);
  const createAnnotationQueues = useJlensSetsStore((s) => s.createAnnotationQueues);
  const buildAnnotationLabels = useJlensSetsStore((s) => s.buildAnnotationLabels);
  const [dataset, setDataset] = useState('');
  const [rowsText, setRowsText] = useState('');
  const [sae, setSae] = useState('');
  const [model, setModel] = useState('');
  const [subject, setSubject] = useState('');
  const [featuresVersion, setFeaturesVersion] = useState('');
  const [judges, setJudges] = useState('');
  const [families, setFamilies] = useState('');
  const [aggregate, setAggregate] = useState('');
  const [labelsVersion, setLabelsVersion] = useState('');
  const [reviewRun, setReviewRun] = useState('');
  const [sample, setSample] = useState('25');
  const rows = parseRows(rowsText);
  const judgeIds = list(judges);
  const familyNames = list(families);
  return (
    <section className={card} data-testid="annotation-card">
      <h2 className="text-base font-semibold">Annotation sets</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Features to annotate: paste the rows (JSON, every column) or name an SAE to pull from miWorkbench. A row whose lens
        is not gated open needs an override for the same lens.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <input aria-label="Annotation dataset ID" placeholder="Dataset ID" className={input} value={dataset} onChange={(e) => setDataset(e.target.value)} />
        <input aria-label="Annotation SAE ID" placeholder="SAE ID (pull)" className={input} value={sae} onChange={(e) => setSae(e.target.value)} />
        <input aria-label="Annotation model ID" placeholder="Model ID (optional)" className={input} value={model} onChange={(e) => setModel(e.target.value)} />
        <input aria-label="Annotation subject model" placeholder="Subject model (optional)" className={input} value={subject} onChange={(e) => setSubject(e.target.value)} />
      </div>
      <textarea aria-label="Annotation feature rows" placeholder="Feature rows (JSON list, upload)" className={`${input} w-full`} rows={3} value={rowsText} onChange={(e) => setRowsText(e.target.value)} />
      <button
        type="button"
        className={primary}
        disabled={!dataset.trim() || Boolean(rows) === Boolean(sae.trim())}
        onClick={() =>
          void importAnnotationFeatures({
            dataset_id: dataset.trim(),
            ...(rows ? { rows } : { sae_id: sae.trim() }),
            ...(model.trim() ? { model_id: model.trim() } : {}),
            ...(subject.trim() ? { subject_model: subject.trim() } : {}),
          })
        }
      >
        Import features
      </button>
      {features && (
        <p className="text-sm" data-testid="annotation-features-result">
          {features.rows} features of {features.sae_id} ({features.pulled_from}): build {features.build}
          {features.version_id ? ` (version ${features.version_id})` : features.job_id ? ` (job ${features.job_id})` : ''}.
          {features.skipped && features.skipped.total > 0 && (
            <span data-testid="annotation-features-skipped">
              {' '}Skipped {features.skipped.total} with no J-lens:{' '}
              {Object.entries(features.skipped.by_reason).filter(([, v]) => v > 0).map(([k, v]) => `${k} ${v}`).join(', ')}.
            </span>
          )}
          {features.rubric_ids && (
            <span data-testid="annotation-features-rubrics">
              {' '}Judge rubrics: label agreement <span className="font-mono">{features.rubric_ids.label_agreement}</span>,
              readout class <span className="font-mono">{features.rubric_ids.readout_class}</span>.
            </span>
          )}
        </p>
      )}
      <h3 className="text-sm font-semibold">Judging</h3>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Start one judge label run per model on the features version (with the subject model and the label-agreement
        rubric above), then bind them here. The families must differ.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <input aria-label="Features version ID" placeholder="Features version ID" className={input} value={featuresVersion} onChange={(e) => setFeaturesVersion(e.target.value)} />
        <input aria-label="Judge label run IDs" placeholder="Judge run IDs (comma separated)" className={input} value={judges} onChange={(e) => setJudges(e.target.value)} />
        <input aria-label="Judge families" placeholder="Families, in the same order" className={input} value={families} onChange={(e) => setFamilies(e.target.value)} />
        <input aria-label="Aggregate run ID" placeholder="Aggregate run ID (labels, optional)" className={input} value={aggregate} onChange={(e) => setAggregate(e.target.value)} />
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={secondary}
          disabled={!featuresVersion.trim() || judgeIds.length < 2 || familyNames.length !== judgeIds.length}
          onClick={() =>
            void startAnnotationJudging({ features_version_id: featuresVersion.trim(), judge_label_run_ids: judgeIds, families: familyNames })
          }
        >
          Bind and aggregate judges
        </button>
        <button
          type="button"
          className={secondary}
          disabled={!dataset.trim() || !featuresVersion.trim() || judgeIds.length < 1}
          onClick={() =>
            void buildAnnotationLabels({
              dataset_id: dataset.trim(),
              features_version_id: featuresVersion.trim(),
              judge_label_run_ids: judgeIds,
              ...(aggregate.trim() ? { aggregate_run_id: aggregate.trim() } : {}),
            })
          }
        >
          Build labels set
        </button>
      </div>
      {judging && (
        <div className="text-sm" data-testid="annotation-judging-result">
          <p>Aggregate run <span className="font-mono">{judging.aggregate_run_id}</span>.</p>
          {judging.independence_warnings.length > 0 && (
            <ul className="list-disc pl-5 text-amber-700 dark:text-amber-300" data-testid="independence-warnings">
              {judging.independence_warnings.map((w) => (
                <li key={`${w.code}-${w.run_id}-${w.other}`}>
                  {w.code}: {w.identity} vs {w.other}
                  {w.rows != null ? ` (${w.rows} rows)` : ''}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {labels && (
        <p className="text-sm" data-testid="annotation-labels-result">
          Labels set: {labels.rows} rows, build {labels.build}
          {labels.version_id ? ` (version ${labels.version_id})` : ''}; gates {Object.entries(labels.gate_counts).map(([k, v]) => `${k} ${v}`).join(', ')}.
        </p>
      )}
      <h3 className="text-sm font-semibold">Review queues</h3>
      <div className="grid gap-2 sm:grid-cols-3">
        <input aria-label="Labels version ID" placeholder="Labels version ID" className={input} value={labelsVersion} onChange={(e) => setLabelsVersion(e.target.value)} />
        <input aria-label="Reviewed label run ID" placeholder="Label run ID" className={input} value={reviewRun} onChange={(e) => setReviewRun(e.target.value)} />
        <input aria-label="Queue sample" placeholder="Sample" className={input} value={sample} onChange={(e) => setSample(e.target.value)} />
      </div>
      <button
        type="button"
        className={secondary}
        disabled={!labelsVersion.trim() || !reviewRun.trim()}
        onClick={() =>
          void createAnnotationQueues({ labels_version_id: labelsVersion.trim(), label_run_id: reviewRun.trim(), sample: Number(sample) || 25 })
        }
      >
        Create four queues
      </button>
      {queues && (
        <ul className="text-sm" data-testid="annotation-queues-result">
          {Object.entries(queues.queues).map(([name, q]) => (
            <li key={name}>
              {name}: {q.rows} rows{q.queue_id ? ` (queue ${q.queue_id})` : ''}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
