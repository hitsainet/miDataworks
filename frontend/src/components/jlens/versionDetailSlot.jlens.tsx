// Feature 026 (FR-026.38): a version's J-Lens marks per split, its overlap state and the caveats a
// publish would carry now. Warnings are listed, never hidden. Shown only when a split carries a mark.
import { useEffect } from 'react';

import { useJlensSetsStore } from '@/stores/jlensSetsStore';
import type { Version } from '@/types/versions';

import type { VersionSlot } from '../versions/versionSlots';
import { OverlapWords } from './OverlapCard';

function JlensSlot({ version }: { version: Version }) {
  const detail = useJlensSetsStore((s) => s.detail[version.id]);
  const loadSet = useJlensSetsStore((s) => s.loadSet);
  useEffect(() => {
    void loadSet(version.id);
  }, [loadSet, version.id]);
  if (!detail) return <p className="text-sm text-slate-500 dark:text-slate-400">Reading the J-Lens marks…</p>;
  return (
    <div className="stack-y-2 text-sm" data-testid="jlens-slot">
      <p>
        {detail.set_kind.replace(/_/g, ' ')} for {detail.model_id}
        {detail.published ? `; published to ${detail.published.repo_id}` : '; not published'}.
      </p>
      <ul className="list-disc pl-5">
        {detail.splits.map((s) => {
          const mark = s.mark as Record<string, unknown>;
          return (
            <li key={s.name}>
              {s.name}: {s.rows.toLocaleString('en-US')} rows
              {mark.min_chars !== undefined ? `, ${String(mark.min_chars)} to ${String(mark.max_chars)} characters` : ''}
            </li>
          );
        })}
      </ul>
      <p>Overlap: <OverlapWords overlap={detail.overlap} /></p>
      {detail.caveats.length > 0 && (
        <ul className="list-disc pl-5 text-amber-700 dark:text-amber-300" data-testid="jlens-caveats">
          {detail.caveats.map((c) => <li key={String(c.code)}>{String(c.code)}: {String(c.message ?? '')}</li>)}
        </ul>
      )}
    </div>
  );
}

const slot: VersionSlot = {
  id: 'jlens',
  order: 465,
  title: 'J-Lens set',
  applies: (version) => version.splits.some((s) => Boolean((s as { jlens?: unknown }).jlens)),
  Component: JlensSlot,
};

export default slot;
