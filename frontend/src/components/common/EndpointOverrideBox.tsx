// The marked-data refusal with its one-run override (ENH-014 FR-PW2.43; Q-PW2-10 (a)). Shown in place
// of the plain refusal when a request answers 409 SENSITIVE_DATA_EXTERNAL_ENDPOINT: the refusal's
// facts (the endpoint host, its locality, each marked input), a required reason, and "Allow this
// run once", which files ONE POST /api/v1/endpoint-overrides with the refusal's details.next.args and
// the reason. Once recorded, "Run it now" sends the refused request once more, and only once. The
// override is bound to that request's digest: if the request changed, the refusal comes back,
// which is harmless. The box never shows row text: the refusal carries none.
import { useState } from 'react';

import type { FormRefusal } from '@/api/refusal';
import { Button } from '@/components/common/Button';
import { RefusalBox } from '@/components/common/RefusalBox';
import { useEndpointOverrideStore, type OverridableRefusal } from '@/stores/endpointOverrideStore';
import type { EndpointOverride, EndpointRefusalDetails, MarkedInput } from '@/types/endpointOverrides';

const field =
  'w-full rounded-control px-3 py-2 text-sm border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100';

function inputName(m: MarkedInput): string {
  if (m.version_id) return `version ${m.version_id}`;
  if (m.source_id) return `source ${m.source_id}`;
  return "the recipe's declared data";
}

type Step =
  | { kind: 'asking' }
  | { kind: 'recorded'; override: EndpointOverride }
  | { kind: 'sent'; override: EndpointOverride };

export function EndpointOverrideBox({ refused, testId = 'endpoint-override-box' }: { refused: OverridableRefusal | null; testId?: string }) {
  const record = useEndpointOverrideStore((s) => s.record);
  // The box's own steps belong to one refusal: a new refusal (the resend refused again) starts over.
  const [forRefusal, setForRefusal] = useState<OverridableRefusal | null>(refused);
  const [reason, setReason] = useState('');
  const [step, setStep] = useState<Step>({ kind: 'asking' });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<FormRefusal | null>(null);
  if (refused !== forRefusal) {
    setForRefusal(refused);
    setReason('');
    setStep({ kind: 'asking' });
    setProblem(null);
  }
  if (!refused) return null;
  const details = refused.refusal.details as EndpointRefusalDetails;
  const marked = details.marked ?? [];
  const canOverride = Boolean(details.next);

  const allow = async () => {
    setBusy(true);
    setProblem(null);
    const out = await record(refused.refusal, reason);
    setBusy(false);
    if (out.ok) setStep({ kind: 'recorded', override: out.override });
    else setProblem(out.refusal);
  };
  const runNow = async () => {
    if (step.kind !== 'recorded') return;
    setStep({ kind: 'sent', override: step.override }); // once: the button goes away before the send
    await refused.resend();
  };

  return (
    <div
      role="alert"
      data-testid={testId}
      data-entry={details.entry ?? ''}
      className="mb-3 rounded-control border border-red-300 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 px-3 py-2 text-sm text-red-800 dark:text-red-200"
    >
      <p>{refused.refusal.message}</p>
      <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-xs text-slate-700 dark:text-slate-300" data-testid="endpoint-override-facts">
        <dt className="font-medium">Endpoint</dt>
        <dd className="min-w-0 break-all font-mono">
          {details.role ? `${details.role} role at ` : ''}
          {details.host || 'host not recorded'}
        </dd>
        <dt className="font-medium">Locality</dt>
        <dd>
          {details.locality ?? 'not recorded'}
          {details.locality_basis ? ` (${details.locality_basis})` : ''}
        </dd>
        <dt className="font-medium">Marked inputs</dt>
        <dd>
          {marked.length === 0 ? (
            'not recorded'
          ) : (
            <ul className="list-disc pl-4" data-testid="endpoint-override-marked">
              {marked.map((m, i) => (
                <li key={i}>
                  <span className="font-mono">{inputName(m)}</span>: marked {m.marking}
                </li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      {!canOverride ? (
        <p className="mt-2 text-xs">This refusal names no run to allow. Start the action again from its screen to be refused with one.</p>
      ) : step.kind === 'asking' ? (
        <div className="mt-3">
          <p className="text-xs text-slate-700 dark:text-slate-300">
            Allowing it lets exactly this one run send these rows to the external endpoint, once. The reason is recorded on
            the override and on the run.
          </p>
          <label htmlFor={`${testId}-reason`} className="mt-2 block text-xs font-medium text-slate-800 dark:text-slate-200">
            Why this one run may send marked rows to this endpoint (required)
          </label>
          <textarea
            id={`${testId}-reason`}
            className={field}
            rows={2}
            maxLength={2000}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <RefusalBox refusal={problem} testId={`${testId}-problem`} />
          <div className="mt-2">
            <Button size="sm" variant="danger" disabled={!reason.trim() || busy} loading={busy} onClick={() => void allow()}>
              Allow this run once
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-3" data-testid={`${testId}-recorded`}>
          <p className="text-xs text-slate-700 dark:text-slate-300">
            Allowed once: override <span className="font-mono">{step.override.id}</span>, recorded by {step.override.approved_by}.
            {step.kind === 'recorded'
              ? ' It is used by the next identical request only.'
              : ' Sent again; if the request changed since it was refused, it is refused again.'}
          </p>
          {step.kind === 'recorded' && (
            <div className="mt-2">
              <Button size="sm" onClick={() => void runNow()}>
                Run it now
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
