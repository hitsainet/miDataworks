// The marked-data refusal (409 SENSITIVE_DATA_EXTERNAL_ENDPOINT, services/endpoint_data_guard.py
// _refusal) and the operator's one-run override (schemas/endpoint_overrides.py).

export const SENSITIVE_DATA_EXTERNAL_ENDPOINT = 'SENSITIVE_DATA_EXTERNAL_ENDPOINT';

/** One marked input the run reads (endpoint_data_guard.markings). */
export interface MarkedInput {
  version_id?: string;
  source_id?: string;
  declared?: string;
  marking: string;
  marking_basis?: Record<string, unknown>;
}

/** `details.next.args`: the run, named the way the override route takes it. */
export interface OverrideArgs {
  entry: string;
  role: string;
  version_ids: string[];
  source_ids: string[];
  declared: Array<[string, string]>;
  request: Record<string, unknown>;
}

export interface EndpointRefusalDetails {
  role?: string;
  host?: string;
  locality?: string;
  locality_basis?: string;
  marked?: MarkedInput[];
  entry?: string;
  request_digest?: string | null;
  next?: { tool: string; args: OverrideArgs; why: string };
}

export interface EndpointOverrideRequest extends OverrideArgs {
  reason: string;
}

export interface EndpointOverride {
  id: string;
  status: 'granted' | 'used';
  entry: string;
  role: string;
  host: string;
  request_digest: string;
  reason: string;
  approved_by: string;
  created_at: string;
}
