// ENH-014 FR-PW2.27: Download split. Signs an expiring link to one split
// (POST /versions/{id}/splits/{split}/download-url) and opens its RELATIVE `path`, which is on this
// origin whether or not the backend knows a public URL (services/split_download.py). A deleted
// version has no files, so the slot does not apply to it.
import { Download } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/common/Button';
import type { VersionSlot } from '@/components/versions/versionSlots';
import { useVersionsStore } from '@/stores/versionsStore';
import type { Version } from '@/types/versions';
import { formatBytes, formatEt } from '@/utils/format';

export function DownloadSlot({ version }: { version: Version }) {
  const splitDownloadUrl = useVersionsStore((s) => s.splitDownloadUrl);
  const [format, setFormat] = useState<'parquet' | 'jsonl'>('parquet');
  const [busy, setBusy] = useState<string | null>(null);
  const [opened, setOpened] = useState<string | null>(null);
  const download = async (split: string) => {
    setBusy(split);
    try {
      const link = await splitDownloadUrl(version.id, split, format);
      if (link) {
        window.open(link.path, '_blank', 'noopener');
        setOpened(`${split}: ${link.rows.toLocaleString('en-US')} rows as ${link.format === 'jsonl' ? 'JSON Lines' : 'Parquet'}. The link expires ${formatEt(new Date(link.expires_at * 1000).toISOString())}.`);
      }
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="text-sm">
      <label className="text-xs text-slate-600 dark:text-slate-300 inline-flex items-center gap-2 mb-2">
        File format
        <select
          aria-label="File format"
          value={format}
          onChange={(e) => setFormat(e.target.value as 'parquet' | 'jsonl')}
          className="rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1 text-sm"
        >
          <option value="parquet">Parquet (the stored file)</option>
          <option value="jsonl">JSON Lines (one JSON object per row)</option>
        </select>
      </label>
      <ul className="stack-y-2">
        {version.splits.map((s) => (
          <li key={s.name} className="flex items-center justify-between gap-2">
            <span className="text-xs text-slate-600 dark:text-slate-300">
              <span className="font-mono">{s.name}</span> · {s.rows.toLocaleString('en-US')} rows · {formatBytes(s.bytes)}
            </span>
            <Button size="sm" variant="secondary" leftIcon={<Download className="w-3.5 h-3.5" />} loading={busy === s.name} onClick={() => void download(s.name)} aria-label={`Download split ${s.name}`}>
              Download split
            </Button>
          </li>
        ))}
      </ul>
      {opened && <p role="status" className="text-xs mt-2 text-slate-500 dark:text-slate-400" data-testid="download-opened">{opened}</p>}
    </div>
  );
}

const slot: VersionSlot = {
  id: 'download',
  order: 105,
  title: 'Download',
  applies: (v) => v.state !== 'deleted' && v.splits.length > 0,
  Component: DownloadSlot,
};
export default slot;
