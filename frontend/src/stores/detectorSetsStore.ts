// Detector sets (FTDD 009 section 7.1). Server state is authoritative: every mutation is followed by
// a re-read. Send progress arrives on `dataworks/detector-sends/{id}` (hooks/useDetectorSend.ts),
// with polling of GET /detector-sends/{id} while the socket is down (ADR-008).
import { isBehaviourKey } from '@/components/behaviour/Behaviour017';
import { create } from 'zustand';

import { ApiError } from '@/api/client';
import { curationApi } from '@/api/curation';
import { detectorSetsApi } from '@/api/detectorSets';
import { formRefusal, localRefusal } from '@/api/refusal';
import type { FormRefusal } from '@/api/refusal';
import type { Benchmark } from '@/types/curation';
import type {
  AgreementReport,
  AgreementReportIn,
  ChecksResult,
  DetectorSet,
  DetectorSetReread,
  DetectorSetSummary,
  DetectorSetUpdate,
  GroupSendRequest,
  GroupSendStarted,
  LeakageRepairPlan,
  ResultsSnapshot,
  RewardMark,
  RoleIn,
  SendDetail,
} from '@/types/detectorSets';

interface DetectorSetsState {
  sets: DetectorSetSummary[];
  current: DetectorSet | null;
  checks: ChecksResult | null;
  send: SendDetail | null;
  results: ResultsSnapshot | null;
  pendingApproval: string | null;
  loading: boolean;
  error: string | null;
  notice: string | null;
  /** 017 FR-017.53: only one behaviour's sets when ``behaviourKey`` is set. */
  behaviourKey: string;
  setBehaviourKey: (key: string) => Promise<void>;
  fetchSets: () => Promise<void>;
  open: (id: string) => Promise<void>;
  close: () => void;
  createSet: (body: { name: string; description?: string; positive_meaning?: string; behaviour_key?: string; roles: RoleIn[] }) => Promise<DetectorSet | null>;
  updateRoles: (roles: RoleIn[]) => Promise<boolean>;
  /** 015: '' clears the key. */
  updateBehaviourKey: (key: string) => Promise<boolean>;
  runChecks: () => Promise<void>;
  startSend: (body: { namespace?: string | null; repositories?: Record<string, string>; visibility: 'private' | 'public' }) => Promise<boolean>;
  fetchSend: (sendId: string) => Promise<void>;
  resumeSend: () => Promise<void>;
  cancelSend: () => Promise<void>;
  refreshResults: () => Promise<void>;
  fetchResults: () => Promise<void>;
  archive: () => Promise<void>;
  // --- ENH-014 PW2 (FR-PW2.8 to FR-PW2.15) ---------------------------------------------------
  /** The list's "Show archived": archived sets are left out until it is on. */
  includeArchived: boolean;
  setIncludeArchived: (value: boolean) => Promise<void>;
  unarchive: () => Promise<void>;
  /** One part of "Edit set": exactly the keys given are sent (the route leaves absent keys). */
  updateSet: (patch: DetectorSetUpdate) => Promise<boolean>;
  editError: FormRefusal | null;
  /** The benchmark catalogue (`GET /curation/benchmarks`), read for "Edit set". */
  benchmarks: Benchmark[];
  loadBenchmarks: () => Promise<void>;
  /** The last re-read's answer (the definition it replaced), or the refusal, verbatim. */
  reread: DetectorSetReread | null;
  definitionError: FormRefusal | null;
  rereadDefinition: () => Promise<boolean>;
  /** Replace the recorded definition with a pasted `RecordedDefinitionIn` (JSON text). */
  replaceDefinition: (text: string) => Promise<boolean>;
  leakagePlan: LeakageRepairPlan | null;
  leakageError: FormRefusal | null;
  planLeakageRepair: () => Promise<void>;
  /** The open set's behaviour's sets (its main set and sub-question sets), for "Send all sets". */
  behaviourSets: DetectorSetSummary[];
  loadBehaviourSets: () => Promise<void>;
  groupSend: GroupSendStarted | null;
  groupError: FormRefusal | null;
  sendGroup: (body: GroupSendRequest) => Promise<boolean>;
  agreement: AgreementReport | null;
  agreementError: FormRefusal | null;
  createAgreementReport: (body: AgreementReportIn) => Promise<AgreementReport | null>;
  /** Marks made this session, by miWorkbench probe id (the snapshot shows them after a refresh). */
  rewardMarks: Record<string, RewardMark>;
  rewardError: { probeId: string; refusal: FormRefusal } | null;
  markReward: (probeId: string, reason: string) => Promise<boolean>;
}

/** What belongs to the open set, cleared on open and close. */
const PER_SET = {
  editError: null,
  reread: null,
  definitionError: null,
  leakagePlan: null,
  leakageError: null,
  behaviourSets: [],
  groupSend: null,
  groupError: null,
  agreement: null,
  agreementError: null,
  rewardError: null,
};

const message = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export const useDetectorSetsStore = create<DetectorSetsState>((set, get) => ({
  sets: [],
  current: null,
  checks: null,
  send: null,
  results: null,
  pendingApproval: null,
  loading: false,
  error: null,
  notice: null,
  ...PER_SET,
  includeArchived: false,
  benchmarks: [],
  rewardMarks: {},
  behaviourKey: '',
  setBehaviourKey: async (key) => {
    set({ behaviourKey: key });
    if (key === '' || isBehaviourKey(key)) await get().fetchSets();
  },
  fetchSets: async () => {
    try {
      const key = get().behaviourKey;
      const page = await detectorSetsApi.list(key && isBehaviourKey(key) ? key : undefined, get().includeArchived);
      set({ sets: page.items, error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  open: async (id) => {
    set({ loading: true, checks: null, send: null, results: null, notice: null, ...PER_SET });
    try {
      const current = await detectorSetsApi.get(id);
      set({ current, error: null });
      const last = current.sends?.[0];
      if (last) await get().fetchSend(last.id);
    } catch (e) {
      set({ error: message(e) });
    } finally {
      set({ loading: false });
    }
  },
  close: () => set({ current: null, checks: null, send: null, results: null, notice: null, pendingApproval: null, ...PER_SET }),
  createSet: async (body) => {
    try {
      const created = await detectorSetsApi.create(body);
      await get().fetchSets();
      set({ current: created, error: null });
      return created;
    } catch (e) {
      set({ error: message(e) });
      return null;
    }
  },
  updateRoles: async (roles) => {
    const current = get().current;
    if (!current) return false;
    try {
      const updated = await detectorSetsApi.update(current.id, { roles });
      set({ current: updated, checks: null, error: null });
      return true;
    } catch (e) {
      set({ error: message(e) });
      return false;
    }
  },
  updateBehaviourKey: async (key) => {
    const current = get().current;
    if (!current) return false;
    try {
      const updated = await detectorSetsApi.update(current.id, { behaviour_key: key });
      set({ current: updated, error: null });
      return true;
    } catch (e) {
      set({ error: message(e) });
      return false;
    }
  },
  runChecks: async () => {
    const current = get().current;
    if (!current) return;
    try {
      set({ checks: await detectorSetsApi.checks(current.id), error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  startSend: async (body) => {
    const current = get().current;
    if (!current) return false;
    try {
      const started = await detectorSetsApi.send(current.id, body);
      if (started.approval_id) {
        set({ pendingApproval: started.approval_id, notice: 'Waiting for the operator to approve this send.' });
      } else if (started.send_id) {
        await get().fetchSend(started.send_id);
        set({ notice: null });
      }
      set({ error: null });
      return true;
    } catch (e) {
      set({ error: message(e) });
      return false;
    }
  },
  fetchSend: async (sendId) => {
    try {
      set({ send: await detectorSetsApi.sendDetail(sendId) });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  resumeSend: async () => {
    const send = get().send;
    if (!send) return;
    try {
      await detectorSetsApi.resume(send.id);
      await get().fetchSend(send.id);
    } catch (e) {
      set({ error: message(e) });
    }
  },
  cancelSend: async () => {
    const send = get().send;
    if (!send) return;
    try {
      await detectorSetsApi.cancel(send.id);
      await get().fetchSend(send.id);
    } catch (e) {
      set({ error: message(e) });
    }
  },
  refreshResults: async () => {
    const current = get().current;
    if (!current) return;
    try {
      set({ results: await detectorSetsApi.refresh(current.id), error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },
  fetchResults: async () => {
    const current = get().current;
    if (!current) return;
    try {
      set({ results: await detectorSetsApi.results(current.id) });
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) set({ error: message(e) });
    }
  },
  archive: async () => {
    const current = get().current;
    if (!current) return;
    try {
      set({ current: await detectorSetsApi.archive(current.id) });
      await get().fetchSets();
    } catch (e) {
      set({ error: message(e) });
    }
  },
  setIncludeArchived: async (value) => {
    set({ includeArchived: value });
    await get().fetchSets();
  },
  unarchive: async () => {
    const current = get().current;
    if (!current) return;
    try {
      set({ current: await detectorSetsApi.unarchive(current.id), error: null });
      await get().fetchSets();
    } catch (e) {
      set({ error: message(e) });
    }
  },
  updateSet: async (patch) => {
    const current = get().current;
    if (!current) return false;
    set({ editError: null });
    try {
      const updated = await detectorSetsApi.update(current.id, patch);
      set({ current: { ...updated, sends: updated.sends ?? current.sends }, error: null });
      return true;
    } catch (e) {
      set({ editError: formRefusal(e) });
      return false;
    }
  },
  loadBenchmarks: async () => {
    try {
      set({ benchmarks: (await curationApi.benchmarks()).items });
    } catch (e) {
      set({ editError: formRefusal(e) });
    }
  },
  rereadDefinition: async () => {
    const current = get().current;
    if (!current) return false;
    set({ definitionError: null, reread: null });
    try {
      const answer = await detectorSetsApi.rereadDefinition(current.id);
      set({ current: { ...answer, sends: answer.sends ?? current.sends }, reread: answer });
      return true;
    } catch (e) {
      // Refused (no key, no catalogue, not catalogued): the set keeps its definition.
      set({ definitionError: formRefusal(e) });
      return false;
    }
  },
  replaceDefinition: async (text) => {
    const current = get().current;
    if (!current) return false;
    set({ definitionError: null, reread: null });
    let definition: unknown;
    try {
      definition = JSON.parse(text);
    } catch (e) {
      set({ definitionError: localRefusal(`The definition is not JSON: ${e instanceof Error ? e.message : String(e)}`) });
      return false;
    }
    if (definition === null || typeof definition !== 'object' || Array.isArray(definition)) {
      set({ definitionError: localRefusal('The definition must be a JSON object, as a resolve answer\'s record is.') });
      return false;
    }
    try {
      const updated = await detectorSetsApi.update(current.id, { behaviour_definition: definition as Record<string, unknown> });
      set({ current: { ...updated, sends: updated.sends ?? current.sends } });
      return true;
    } catch (e) {
      set({ definitionError: formRefusal(e) });
      return false;
    }
  },
  planLeakageRepair: async () => {
    const current = get().current;
    if (!current) return;
    set({ leakageError: null });
    try {
      set({ leakagePlan: await detectorSetsApi.planLeakageRepair(current.id) });
    } catch (e) {
      set({ leakageError: formRefusal(e), leakagePlan: null });
    }
  },
  loadBehaviourSets: async () => {
    const key = get().current?.behaviour_key;
    if (!key) {
      set({ behaviourSets: [] });
      return;
    }
    try {
      set({ behaviourSets: (await detectorSetsApi.list(key)).items.filter((x) => x.behaviour_key === key) });
    } catch (e) {
      set({ groupError: formRefusal(e) });
    }
  },
  sendGroup: async (body) => {
    set({ groupError: null, groupSend: null });
    try {
      set({ groupSend: await detectorSetsApi.sendGroup(body) });
      return true;
    } catch (e) {
      set({ groupError: formRefusal(e) });
      return false;
    }
  },
  createAgreementReport: async (body) => {
    set({ agreementError: null, agreement: null });
    try {
      const report = await detectorSetsApi.createAgreementReport(body);
      set({ agreement: report });
      return report;
    } catch (e) {
      set({ agreementError: formRefusal(e) });
      return null;
    }
  },
  markReward: async (probeId, reason) => {
    set({ rewardError: null });
    try {
      const mark = await detectorSetsApi.markReward(probeId, reason);
      set((s) => ({ rewardMarks: { ...s.rewardMarks, [probeId]: mark } }));
      return true;
    } catch (e) {
      set({ rewardError: { probeId, refusal: formRefusal(e) } });
      return false;
    }
  },
}));
