// Origin: miWorkbench (Onegaishimas/miWorkbench) frontend/src/components/datasets/DatasetCard.tsx @ c829a2cc
// Mode: adapt (docs/REUSE.md). Kept: an icon, the name, a meta line, size and rows, a state pill on
// the right, the whole card as the click target. Changed: head version number, target type, parent
// and warnings (FR-002.44); publish state comes from feature 008's slot, "Not published" in amber
// until it reports one; no download progress (imports live in feature 001's sources list).
import { Database } from 'lucide-react';
import { useState } from 'react';

import { ArchiveButton, ArchivedNote, isArchived } from '@/components/common/ArchiveControls';
import { Button } from '@/components/common/Button';
import type { DatasetSummary } from '@/types/versions';
import { formatBytes } from '@/utils/format';

import type { DatasetCardSlot } from './datasetCardSlots';

export function DatasetCard({
  dataset,
  slots,
  onOpen,
  onArchive,
  onUnarchive,
  onDescribe,
}: {
  dataset: DatasetSummary;
  slots: DatasetCardSlot[];
  onOpen: (d: DatasetSummary) => void;
  onArchive?: () => Promise<unknown>;
  onUnarchive?: () => Promise<unknown>;
  /** ENH-014 FR-PW2.22: save a new description (only the description is sent). */
  onDescribe?: (description: string) => Promise<unknown>;
}) {
  const archived = isArchived(dataset);
  const card = (
    <button
      type="button"
      onClick={() => onOpen(dataset)}
      className="text-left w-full rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-4 hover:border-indigo-400 focus:outline-hidden focus-visible:ring-2 focus-visible:ring-indigo-500"
      data-testid="dataset-card"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex gap-3 min-w-0">
          <Database className="w-[18px] h-[18px] mt-0.5 text-slate-500 dark:text-slate-400 shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <div className="font-semibold flex flex-wrap items-center gap-2">
              {dataset.name}
              <span className="font-mono text-xs text-slate-500 dark:text-slate-400">{dataset.head_number ? `v${dataset.head_number}` : 'no version yet'}</span>
            </div>
            <div className="text-xs mt-1 text-slate-500 dark:text-slate-400">
              {dataset.target_type} · {dataset.versions} version{dataset.versions === 1 ? '' : 's'}{dataset.parent_version_id ? ' · built from a parent version' : ''}
            </div>
            {dataset.description && (
              <div className="text-xs mt-1 text-slate-600 dark:text-slate-300" data-testid="dataset-description">{dataset.description}</div>
            )}
            {dataset.rows !== null && (
              <div className="text-xs mt-1 text-slate-500 dark:text-slate-400">
                Size: <b className="text-slate-800 dark:text-slate-100">{formatBytes(dataset.bytes ?? 0)}</b> · Rows: <b className="text-slate-800 dark:text-slate-100">{dataset.rows.toLocaleString('en-US')}</b>
              </div>
            )}
            {slots.length > 0 ? slots.map(({ id, Component }) => <Component key={id} dataset={dataset} />) : (
              <div className="text-xs mt-1 text-amber-700 dark:text-amber-400">Not published</div>
            )}
          </div>
        </div>
        <div className="flex flex-col items-end gap-2 shrink-0 text-xs">
          <span className={dataset.state === 'ready' ? 'text-green-700 dark:text-green-400' : 'text-slate-500 dark:text-slate-400'}>{dataset.state === 'ready' ? 'Ready' : 'Empty'}</span>
          {dataset.warnings_count > 0 && <span className="text-amber-700 dark:text-amber-400">{dataset.warnings_count} warning{dataset.warnings_count === 1 ? '' : 's'}</span>}
          {archived && <span className="rounded-full bg-slate-100 dark:bg-slate-900 px-1.5 py-0.5 text-slate-600 dark:text-slate-300" data-testid="archived-pill">Archived</span>}
        </div>
      </div>
    </button>
  );
  if ((!onArchive || !onUnarchive) && !onDescribe) return card;
  // The actions sit beside the card's button, never inside it (a button may not hold a button).
  return (
    <div className={archived ? 'opacity-80' : undefined} data-testid="dataset-card-wrap">
      {card}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1 pt-1">
        <ArchivedNote item={dataset} />
        <div className="ml-auto flex items-center gap-2">
          {onDescribe && <DescriptionEditor dataset={dataset} onSave={onDescribe} />}
          {onArchive && onUnarchive && <ArchiveButton item={dataset} noun={`dataset ${dataset.name}`} onArchive={onArchive} onUnarchive={onUnarchive} />}
        </div>
      </div>
    </div>
  );
}

/** ENH-014 FR-PW2.22: "Edit description" opens a text box; Save sends only the description. */
function DescriptionEditor({ dataset, onSave }: { dataset: DatasetSummary; onSave: (description: string) => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(dataset.description ?? '');
  const [busy, setBusy] = useState(false);
  if (!open)
    return (
      <Button size="sm" variant="secondary" onClick={() => { setText(dataset.description ?? ''); setOpen(true); }} aria-label={`Edit the description of dataset ${dataset.name}`}>
        Edit description
      </Button>
    );
  const save = async () => {
    setBusy(true);
    try {
      await onSave(text.trim());
      setOpen(false);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="w-full flex flex-col gap-2" data-testid="dataset-description-editor">
      <label className="text-xs text-slate-600 dark:text-slate-300">
        Description of {dataset.name} (up to 4,000 characters)
        <textarea
          className="mt-1 w-full min-w-[16rem] rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-sm"
          rows={3}
          maxLength={4000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      <div className="flex gap-2 justify-end">
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
        <Button size="sm" loading={busy} onClick={() => void save()}>Save description</Button>
      </div>
    </div>
  );
}
