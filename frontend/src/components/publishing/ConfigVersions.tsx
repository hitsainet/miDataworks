// ENH-014 FR-PW2.34: selector and grader configuration versions (FR-008.42), which miForge reads.
// Lists the stored versions (GET /config-versions) and saves a new one (POST /config-versions,
// ConfigVersionIn). The name rule is the server's (CONFIG_NAME); a name outside it is refused here
// before anything is sent, and the server refuses it the same way.
import { useEffect, useState } from 'react';

import { Button } from '@/components/common/Button';
import { Card } from '@/components/common/Card';
import { WhoBadge } from '@/components/common/WhoBadge';
import { usePublishStore } from '@/stores/publishStore';
import { CONFIG_NAME } from '@/types/publishing';
import { formatEt } from '@/utils/format';

const field = 'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500';

export const NAME_RULE = 'A name is lower-case letters, digits and hyphens, starts with a letter or digit, and is at most 100 characters.';

export function ConfigVersions() {
  const versions = usePublishStore((s) => s.configVersions);
  const error = usePublishStore((s) => s.configError);
  const fetchConfigVersions = usePublishStore((s) => s.fetchConfigVersions);
  const saveConfigVersion = usePublishStore((s) => s.saveConfigVersion);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<'selector' | 'grader'>('selector');
  const [name, setName] = useState('');
  const [body, setBody] = useState('{\n  "plugin": "rule",\n  "params": {}\n}');
  const [parent, setParent] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    void fetchConfigVersions();
  }, [fetchConfigVersions]);

  let parsed: Record<string, unknown> | null = null;
  let bodyProblem: string | null = null;
  try {
    const value = JSON.parse(body) as unknown;
    if (value && typeof value === 'object' && !Array.isArray(value)) parsed = value as Record<string, unknown>;
    else bodyProblem = 'The body is a JSON object.';
  } catch {
    bodyProblem = 'The body is not valid JSON.';
  }
  const nameProblem = name && !CONFIG_NAME.test(name) ? NAME_RULE : null;
  const parents = versions.filter((v) => v.kind === kind && v.name === name);
  const save = async () => {
    if (!parsed || nameProblem || !name) return;
    setBusy(true);
    setSaved(null);
    try {
      const row = await saveConfigVersion({ kind, name, body: parsed, ...(parent ? { parent_id: parent } : {}) });
      if (row) setSaved(`Saved ${row.kind} ${row.name} version ${row.number} (body hash ${row.body_sha256.slice(0, 12)}).`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="mb-6" data-testid="config-versions">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <div className="font-semibold">Configurations</div>
        <Button size="sm" variant="secondary" onClick={() => setOpen(!open)}>
          {open ? 'Close the new configuration form' : 'New configuration version'}
        </Button>
      </div>
      <div className="text-xs text-slate-500 dark:text-slate-400 mb-3">
        Selector and grader configurations miForge reads. Each save is a new numbered version; nothing is changed in place.
      </div>
      {versions.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">No configuration versions yet.</p>
      ) : (
        <ul className="stack-y-1 text-sm" data-testid="config-version-list">
          {versions.map((v) => (
            <li key={v.id} className="flex flex-wrap items-center gap-2">
              <span className="font-mono">{v.kind} · {v.name} v{v.number}</span>
              <span className="text-xs text-slate-500 dark:text-slate-400">plugin {v.plugin} · by <WhoBadge who={v.created_by} /> · {formatEt(v.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
      {open && (
        <div className="mt-4 grid gap-3 sm:grid-cols-2" data-testid="config-version-form">
          <label className="text-sm">
            <span className="block font-medium mb-1">Kind</span>
            <select aria-label="Configuration kind" className={`${field} w-full`} value={kind} onChange={(e) => { setKind(e.target.value as 'selector' | 'grader'); setParent(''); }}>
              <option value="selector">Selector</option>
              <option value="grader">Grader</option>
            </select>
          </label>
          <label className="text-sm">
            <span className="block font-medium mb-1">Name</span>
            <input aria-label="Configuration name" className={`${field} w-full font-mono`} value={name} placeholder="short-prompts" onChange={(e) => { setName(e.target.value); setParent(''); }} />
          </label>
          <label className="text-sm sm:col-span-2">
            <span className="block font-medium mb-1">Body (JSON)</span>
            <textarea aria-label="Configuration body" className={`${field} w-full h-28 font-mono`} value={body} onChange={(e) => setBody(e.target.value)} />
          </label>
          <label className="text-sm">
            <span className="block font-medium mb-1">Parent version (optional)</span>
            <select aria-label="Parent version" className={`${field} w-full`} value={parent} onChange={(e) => setParent(e.target.value)}>
              <option value="">None</option>
              {parents.map((v) => <option key={v.id} value={v.id}>{v.name} v{v.number}</option>)}
            </select>
          </label>
          <div className="flex items-end justify-end">
            <Button loading={busy} disabled={!name || Boolean(nameProblem) || !parsed || busy} onClick={() => void save()}>
              Save configuration version
            </Button>
          </div>
          {(nameProblem || bodyProblem) && (
            <p role="alert" className="sm:col-span-2 text-xs text-red-700 dark:text-red-300" data-testid="config-local-refusal">{nameProblem ?? bodyProblem}</p>
          )}
        </div>
      )}
      {saved && <p role="status" className="mt-2 text-xs text-green-700 dark:text-green-300">{saved}</p>}
      {error && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300" data-testid="config-error">{error}</p>}
    </Card>
  );
}
