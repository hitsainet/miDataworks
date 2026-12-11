// The set's behaviour definition (ENH-014 PW2 FR-PW2.9; Q-PW2-11 (a)): "Re-read from miWorkbench"
// takes the catalogue's current definition and shows the one it replaced; "Replace definition"
// records a pasted one, so a standalone installation can set it too. A refusal is shown verbatim and
// the set keeps the definition it has.
import { useState } from 'react';

import { RefusalBox } from '@/components/common/RefusalBox';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import type { DetectorSet } from '@/types/detectorSets';

const input =
  'rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 outline-hidden';
const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';
const hint = 'text-xs text-slate-500 dark:text-slate-400';

export const REREAD_NEEDS_MIWORKBENCH = 'Re-reading needs miWorkbench, whose behaviour catalogue holds the definition, and miWorkbench is not configured. Replace the definition by hand instead.';

const EXAMPLE = '{"key": "pii", "definition_version": 3, "positive_meaning": "the text names a person", "verified": false, "source": "supplied"}';

export function BehaviourDefinitionPanel({ current, noMiWorkbench }: { current: DetectorSet; noMiWorkbench: boolean }) {
  const rereadDefinition = useDetectorSetsStore((s) => s.rereadDefinition);
  const replaceDefinition = useDetectorSetsStore((s) => s.replaceDefinition);
  const reread = useDetectorSetsStore((s) => s.reread);
  const definitionError = useDetectorSetsStore((s) => s.definitionError);
  const [replacing, setReplacing] = useState(false);
  const [text, setText] = useState('');
  const [replaced, setReplaced] = useState(false);
  const d = current.behaviour_definition;
  const before = reread?.behaviour_definition?.reread?.replaced ?? null;
  return (
    <div className="stack-y-2 text-sm" data-testid="behaviour-definition">
      {d ? (
        <dl className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[10rem_1fr]">
          <dt className={hint}>Behaviour key</dt><dd className="font-mono">{d.key}</dd>
          <dt className={hint}>Definition version</dt><dd>{d.definition_version ?? 'not stated'}</dd>
          <dt className={hint}>Positive means</dt><dd>{d.positive_meaning ?? 'not stated'}</dd>
          <dt className={hint}>Checked against</dt><dd>{d.verified ? "miWorkbench's behaviour catalogue" : 'nothing: supplied by hand, not verified'}</dd>
        </dl>
      ) : (
        <p className={hint} data-testid="no-definition">No definition is recorded on this set.</p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={secondary}
          disabled={noMiWorkbench}
          title={noMiWorkbench ? REREAD_NEEDS_MIWORKBENCH : undefined}
          onClick={() => {
            setReplaced(false);
            void rereadDefinition();
          }}
        >
          Re-read from miWorkbench
        </button>
        <button type="button" className={secondary} onClick={() => setReplacing((v) => !v)}>Replace definition</button>
      </div>
      {noMiWorkbench && <p className={hint} data-testid="reread-unavailable">{REREAD_NEEDS_MIWORKBENCH}</p>}
      {reread && (
        <p role="status" data-testid="reread-replaced">
          Re-read: definition version {reread.definition_reread.from_version ?? 'none'} → {reread.definition_reread.to_version ?? 'none'}.
          {before ? ` It replaced version ${before.definition_version ?? 'not stated'} (${before.positive_meaning ?? 'no meaning stated'}, ${before.source ?? 'source not stated'}).` : ' No definition was recorded before.'}
          {reread.definition_reread.versions_keep_theirs ? ' The versions this set binds keep the definition they were built against.' : ''}
        </p>
      )}
      {replacing && (
        <div className="stack-y-2" data-testid="replace-definition">
          <label className="block text-xs text-slate-600 dark:text-slate-300">
            Recorded definition (JSON: key, definition_version, positive_meaning, verified, source, read_at)
            <textarea aria-label="Recorded definition" rows={4} placeholder={EXAMPLE} className={`${input} block w-full font-mono`} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <p className={hint}>The backend checks it against the recorded-definition schema before it is stored.</p>
          <button
            type="button"
            className={secondary}
            disabled={text.trim() === ''}
            onClick={async () => {
              setReplaced(false);
              if (await replaceDefinition(text)) {
                setReplaced(true);
                setReplacing(false);
              }
            }}
          >
            Record this definition
          </button>
        </div>
      )}
      {replaced && <p role="status" data-testid="definition-replaced">The pasted definition is recorded on this set.</p>}
      <RefusalBox refusal={definitionError} testId="definition-refusal" />
    </div>
  );
}
