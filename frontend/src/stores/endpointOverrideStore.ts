// ENH-014 FR-PW2.43: the operator's "Allow this run once" on a marked-data refusal. A store that
// meets the refusal keeps it as an OverridableRefusal (the refusal plus the one call that sends the
// refused request again); EndpointOverrideBox shows it, files the override through `record`, and
// then offers "Run it now", which calls `resend` once.
import { create } from 'zustand';

import { endpointOverridesApi } from '@/api/endpointOverrides';
import { formRefusal, type FormRefusal } from '@/api/refusal';
import { SENSITIVE_DATA_EXTERNAL_ENDPOINT, type EndpointOverride, type EndpointRefusalDetails } from '@/types/endpointOverrides';

export interface OverridableRefusal {
  refusal: FormRefusal;
  /** Sends the refused request again (the store action, with the same arguments). */
  resend: () => Promise<unknown>;
  /** The store action that was refused, so its own success clears it and no other's does. */
  site: string;
}

/** The refusal kept for the override box, or null when `e` is any other error. */
export function overridable(e: unknown, site: string, resend: () => Promise<unknown>): OverridableRefusal | null {
  const refusal = formRefusal(e);
  return refusal.code === SENSITIVE_DATA_EXTERNAL_ENDPOINT ? { refusal, resend, site } : null;
}

/** What a store keeps after `site` succeeded: its own refusal goes, another action's stays. */
export const clearedFor = (current: OverridableRefusal | null, site: string): OverridableRefusal | null =>
  current?.site === site ? null : current;

export type OverrideOutcome = { ok: true; override: EndpointOverride } | { ok: false; refusal: FormRefusal };

interface EndpointOverrideState {
  /** One POST /api/v1/endpoint-overrides: the refusal's next.args, plus the reason. */
  record: (refusal: FormRefusal, reason: string) => Promise<OverrideOutcome>;
}

export const useEndpointOverrideStore = create<EndpointOverrideState>(() => ({
  record: async (refusal, reason) => {
    const next = (refusal.details as EndpointRefusalDetails).next;
    if (!next) {
      return {
        ok: false,
        refusal: {
          code: 'LOCAL',
          message: 'This refusal names no run to override. Start the action again to be refused with one.',
          problems: [],
          details: {},
        },
      };
    }
    try {
      return { ok: true, override: await endpointOverridesApi.request({ ...next.args, reason: reason.trim() }) };
    } catch (e) {
      return { ok: false, refusal: formRefusal(e) };
    }
  },
}));
