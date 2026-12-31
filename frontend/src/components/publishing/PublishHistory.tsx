// Published and exported (FR-008.55): repository, short commit, visibility and the hash pill.
// miWorkbench probe-dataset publishes are emerald, miForge entries orange (R-03.59).
import { CheckCircle2, FileText, ShieldCheck, Upload, XCircle } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/common/Button';
import { Card } from '@/components/common/Card';
import { WhoBadge } from '@/components/common/WhoBadge';
import { CardEditor } from '@/components/publishing/CardEditor';
import type { ExportRecord, PublishRecord } from '@/types/publishing';

function splitSummary(p: PublishRecord): string {
  const splits = p.files.filter((f) => f.role === 'split');
  return splits.length ? splits.map((f) => `${f.split}`).join(' · ') : p.kind === 'card_only' ? 'card only' : 'version publish';
}

/** ENH-014 FR-PW2.33: why "Push card only" is disabled, or null when it may run. */
export const NO_TOKEN_REASON = 'Set a Hugging Face token in Settings to push a card to the Hub.';

export function PublishHistory({
  publishes,
  exports,
  onReverify,
  onPushCard,
  tokenSet = false,
}: {
  publishes: PublishRecord[];
  exports: ExportRecord[];
  onReverify: (id: string) => void;
  /** FR-PW2.33: republish only the card; resolves true when accepted. */
  onPushCard?: (id: string, prose: string) => Promise<boolean>;
  /** Whether a Hugging Face token is stored (Settings); the push needs it. */
  tokenSet?: boolean;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [prose, setProse] = useState('');
  const [busy, setBusy] = useState(false);
  if (!publishes.length && !exports.length) {
    return <div className="text-sm text-slate-500 dark:text-slate-400">Nothing published or exported yet.</div>;
  }
  return (
    <div data-testid="publish-history">
      {publishes.map((p) => {
        const verified = p.status === 'published';
        const tone = p.send_id ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-900 dark:text-slate-100';
        return (
          <Card key={p.id} className="mb-3 py-4" padding="sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3 min-w-0">
                <span className="rounded-control bg-indigo-500/10 p-2 text-indigo-500"><Upload className="w-4 h-4" aria-hidden /></span>
                <div className="min-w-0">
                  <div className={`font-semibold font-mono text-sm break-all ${tone}`}>{p.repo_id}</div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {p.status.replace('_', ' ')} · {splitSummary(p)} · by <WhoBadge who={p.started_by} />
                  </div>
                  {p.error && <div className="text-xs text-red-700 dark:text-red-300">{p.error.message}</div>}
                </div>
              </div>
              <div className="flex items-center gap-2">
                {p.commit && <span className="font-mono text-xs text-slate-500 dark:text-slate-400">{p.commit.slice(0, 8)}</span>}
                {p.visibility_after && <span className="rounded-full border border-slate-300 dark:border-slate-600 px-2 py-0.5 text-xs">{p.visibility_after === 'public' ? 'Public' : 'Private'}</span>}
                {verified ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-green-500/10 px-2 py-0.5 text-xs text-green-700 dark:text-green-300"><CheckCircle2 className="w-3 h-3" aria-hidden />Hashes match</span>
                ) : p.status === 'verification_failed' ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-red-500/10 px-2 py-0.5 text-xs text-red-700 dark:text-red-300"><XCircle className="w-3 h-3" aria-hidden />Hashes differ</span>
                ) : null}
                {p.commit && (
                  <Button variant="ghost" size="sm" leftIcon={<ShieldCheck className="w-3 h-3" />} onClick={() => onReverify(p.id)}>
                    Re-verify
                  </Button>
                )}
                {onPushCard && verified && (
                  <span title={tokenSet ? undefined : NO_TOKEN_REASON}>
                    <Button variant="ghost" size="sm" leftIcon={<FileText className="w-3 h-3" />} disabled={!tokenSet} onClick={() => { setEditing(editing === p.id ? null : p.id); setProse(''); }} aria-label={`Push card only for ${p.repo_id}`}>
                      Push card only
                    </Button>
                  </span>
                )}
              </div>
            </div>
            {onPushCard && verified && !tokenSet && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400" data-testid={`push-card-reason-${p.id}`}>{NO_TOKEN_REASON}</p>}
            {onPushCard && editing === p.id && tokenSet && (
              <div className="mt-3" data-testid={`push-card-${p.id}`}>
                <CardEditor id={`card-prose-${p.id}`} draft={null} prose={prose} onProse={setProse} />
                <div className="flex justify-end gap-2">
                  <Button variant="ghost" size="sm" onClick={() => setEditing(null)} disabled={busy}>Cancel</Button>
                  <Button
                    size="sm"
                    loading={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        if (await onPushCard(p.id, prose)) setEditing(null);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Push the card to {p.repo_id}
                  </Button>
                </div>
              </div>
            )}
          </Card>
        );
      })}
      {exports.map((e) => (
        <Card key={e.id} className="mb-3 py-4" padding="sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className={`font-mono text-sm ${e.target === 'miforge_set' ? 'text-orange-600 dark:text-orange-400' : ''}`}>
              {e.target === 'trl' ? `TRL ${String(e.params.trl_type).toUpperCase()}` : e.target === 'reward_bundle' ? 'Reward bundle' : `miForge ${String(e.params.miforge_set_kind)}`} · {e.status}
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400">{(e.files ?? []).filter((f) => f.role === 'data').length} file(s){e.error ? ` · ${e.error.message}` : ''}</div>
          </div>
        </Card>
      ))}
    </div>
  );
}
