// "Send all sets of this behaviour" (ENH-014 PW2 FR-PW2.10; 017 TD-017.29): the behaviour's main set
// and its sub-question sets go as ONE `POST /detector-sets/send`, each shared version published
// once. The single send's dialog supplies the namespace and visibility (private by default). The
// service caps the sets per send (DETECTOR_MAX_SETS_PER_SEND) and its refusal is shown verbatim.
import { useState } from 'react';

import { RefusalBox } from '@/components/common/RefusalBox';
import { useDetectorSetsStore } from '@/stores/detectorSetsStore';
import type { DetectorSet } from '@/types/detectorSets';

import { SendDialog } from './SendDialog';

const secondary = 'rounded-control border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:opacity-50';

export const GROUP_SEND_NEEDS_MIWORKBENCH = 'Sending needs miWorkbench, which is not configured.';

export function GroupSend({ current, noMiWorkbench }: { current: DetectorSet; noMiWorkbench: boolean }) {
  const behaviourSets = useDetectorSetsStore((s) => s.behaviourSets);
  const loadBehaviourSets = useDetectorSetsStore((s) => s.loadBehaviourSets);
  const sendGroup = useDetectorSetsStore((s) => s.sendGroup);
  const groupSend = useDetectorSetsStore((s) => s.groupSend);
  const groupError = useDetectorSetsStore((s) => s.groupError);
  const [open, setOpen] = useState(false);
  if (!current.behaviour_key) return null;
  const ids = behaviourSets.map((x) => x.id);
  return (
    <div className="mt-3 stack-y-2" data-testid="group-send">
      {!open ? (
        <button
          type="button"
          className={secondary}
          disabled={noMiWorkbench}
          title={noMiWorkbench ? GROUP_SEND_NEEDS_MIWORKBENCH : undefined}
          onClick={() => {
            setOpen(true);
            void loadBehaviourSets();
          }}
        >
          Send all sets of this behaviour
        </button>
      ) : (
        <div className="rounded-control border border-slate-200 dark:border-slate-700 p-3 stack-y-2">
          <h4 className="text-xs font-semibold">Every set of behaviour {current.behaviour_key}, in one send</h4>
          <ul className="text-sm" data-testid="group-send-sets">
            {behaviourSets.map((x) => <li key={x.id}>{x.name}{x.id === current.id ? ' (this set)' : ''}</li>)}
          </ul>
          {behaviourSets.length > 0 && (
            <SendDialog
              roles={[]}
              refusal={null}
              checked
              unavailable={noMiWorkbench ? GROUP_SEND_NEEDS_MIWORKBENCH : null}
              label={`Send these ${behaviourSets.length} sets to miWorkbench`}
              onSend={(body) => void sendGroup({ set_ids: ids, namespace: body.namespace, visibility: body.visibility })}
            />
          )}
          <p className="text-xs text-slate-500 dark:text-slate-400">Each set is checked when it is sent; a set whose checks refuse stops the send and names the check.</p>
        </div>
      )}
      {noMiWorkbench && <p className="text-xs text-slate-500 dark:text-slate-400" data-testid="group-send-unavailable">{GROUP_SEND_NEEDS_MIWORKBENCH}</p>}
      <RefusalBox refusal={groupError} testId="group-send-refusal" />
      {groupSend?.approval_id && <p role="status" data-testid="group-send-approval">Waiting for the operator to approve this send ({groupSend.approval_id}).</p>}
      {groupSend?.sends && (
        <ul role="status" className="text-xs" data-testid="group-send-started">
          {groupSend.sends.map((x) => <li key={x.send_id}>{x.set_id}: send {x.send_id} {x.state}</li>)}
        </ul>
      )}
    </div>
  );
}
