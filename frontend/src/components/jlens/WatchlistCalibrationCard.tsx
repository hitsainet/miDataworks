// Feature 026 phase 4 (FR-026.25 - .30): a labelled calibration set per watchlist (real usage kept in
// its own splits; held-out rows need human labels before a publish), and a control vocabulary from a
// typed list, an uploaded source or a watchlist document. Thresholds stay with miWorkbench.
import { useState } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';

import { card, input, primary, secondary } from './styles';

function parseWatchlist(text: string): Record<string, unknown> | undefined {
  if (!text.trim()) return undefined;
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : undefined;
  } catch {
    return undefined;
  }
}

export function WatchlistCalibrationCard() {
  const calibration = useJlensSetsStore((s) => s.calibration);
  const control = useJlensSetsStore((s) => s.control);
  const buildWatchlistCalibration = useJlensSetsStore((s) => s.buildWatchlistCalibration);
  const buildControlVocabulary = useJlensSetsStore((s) => s.buildControlVocabulary);
  const [dataset, setDataset] = useState('');
  const [model, setModel] = useState('');
  const [version, setVersion] = useState('');
  const [name, setName] = useState('');
  const [scoring, setScoring] = useState('');
  const [doc, setDoc] = useState('');
  const [heldOut, setHeldOut] = useState('0.3');
  const [strings, setStrings] = useState('');
  const [sourceId, setSourceId] = useState('');
  const watchlist = parseWatchlist(doc);
  const base = dataset.trim() && model.trim();
  const named = name.trim() && scoring.trim();
  const typed = strings.split('\n').map((s) => s.trim()).filter(Boolean);
  const controlFrom = [typed.length > 0, Boolean(sourceId.trim()), Boolean(watchlist)].filter(Boolean).length;
  return (
    <section className={card} data-testid="watchlist-calibration-card">
      <h2 className="text-base font-semibold">Watchlist calibration and control vocabulary</h2>
      <div className="grid gap-2 sm:grid-cols-2">
        <input aria-label="Calibration dataset ID" placeholder="Dataset ID" className={input} value={dataset} onChange={(e) => setDataset(e.target.value)} />
        <input aria-label="Calibration model ID" placeholder="Model ID" className={input} value={model} onChange={(e) => setModel(e.target.value)} />
      </div>
      <h3 className="text-sm font-semibold">Calibration set</h3>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        A labelled version (label, source_kind, label_origin) split into threshold_fit, held_out and the two real-usage
        splits. Name the watchlist or paste its miWorkbench document.
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <input aria-label="Labelled version ID" placeholder="Labelled version ID" className={input} value={version} onChange={(e) => setVersion(e.target.value)} />
        <input aria-label="Held-out fraction" placeholder="Held-out fraction" className={input} value={heldOut} onChange={(e) => setHeldOut(e.target.value)} />
        <input aria-label="Watchlist name" placeholder="Watchlist name" className={input} value={name} onChange={(e) => setName(e.target.value)} />
        <input aria-label="Scoring definition" placeholder="Scoring definition" className={input} value={scoring} onChange={(e) => setScoring(e.target.value)} />
      </div>
      <textarea aria-label="Watchlist document" placeholder="Watchlist document (JSON, optional)" className={`${input} w-full`} rows={3} value={doc} onChange={(e) => setDoc(e.target.value)} />
      <button
        type="button"
        className={primary}
        disabled={!base || !version.trim() || !(named || watchlist)}
        onClick={() =>
          void buildWatchlistCalibration({
            dataset_id: dataset.trim(),
            input_version_id: version.trim(),
            model_id: model.trim(),
            held_out_fraction: Number(heldOut),
            ...(watchlist ? { watchlist } : { watchlist_name: name.trim(), scoring_definition: scoring.trim() }),
          })
        }
      >
        Build calibration set
      </button>
      {calibration && (
        <p className="text-sm" data-testid="calibration-result">
          {calibration.watchlist_name}: build {calibration.build}
          {calibration.version_id ? ` (version ${calibration.version_id})` : calibration.job_id ? ` (job ${calibration.job_id})` : ''}.
          Realism-edit rubric <span className="font-mono">{calibration.realism_rubric_id}</span>.
        </p>
      )}
      <h3 className="text-sm font-semibold">Control vocabulary</h3>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        One of: strings typed one per line, an uploaded source with a token column, or the watchlist document above.
      </p>
      <textarea aria-label="Control strings" placeholder="One string per line" className={`${input} w-full`} rows={3} value={strings} onChange={(e) => setStrings(e.target.value)} />
      <input aria-label="Control source ID" placeholder="Uploaded source ID (token column)" className={input} value={sourceId} onChange={(e) => setSourceId(e.target.value)} />
      <button
        type="button"
        className={secondary}
        disabled={!base || controlFrom !== 1}
        onClick={() =>
          void buildControlVocabulary({
            dataset_id: dataset.trim(),
            model_id: model.trim(),
            ...(typed.length > 0 ? { strings: typed } : sourceId.trim() ? { source_id: sourceId.trim() } : { watchlist }),
          })
        }
      >
        Build control vocabulary
      </button>
      {control && (
        <p className="text-sm" data-testid="control-result">
          Control vocabulary: build {control.build}
          {control.strings != null ? `, ${control.strings} strings` : ''}
          {control.version_id ? ` (version ${control.version_id})` : ''}.
        </p>
      )}
    </section>
  );
}
