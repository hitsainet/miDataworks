// ENH-014 FR-PW2.43: the marked-data refusal as the backend sends it (services/endpoint_data_guard.py
// `_refusal`): the ADR-013 envelope, its facts, and details.next naming the override to file.
import type { Route } from '@/test/fetchMock';

export const REFUSAL_CODE = 'SENSITIVE_DATA_EXTERNAL_ENDPOINT';

export function refusalDetails(entry: string, request: Record<string, unknown>, role = 'classifier') {
  return {
    role,
    host: 'api.external.example',
    locality: 'external',
    locality_basis: 'host is not on LOCAL_ENDPOINT_HOSTS',
    version_id: 'v1',
    marking: 'sensitive',
    marking_basis: { sensitivity: 'sensitive' },
    marked: [
      { version_id: 'v1', marking: 'sensitive', marking_basis: { sensitivity: 'sensitive' } },
      { source_id: 'src_2', marking: 'sensitive', marking_basis: { session_data_source: true } },
    ],
    entry,
    request_digest: 'sha256:0f0f',
    next: {
      tool: 'dataworks_request_endpoint_override',
      args: { entry, role, version_ids: ['v1'], source_ids: ['src_2'], declared: [], request },
      why: 'ask the operator for a one-run override with your reason',
    },
  };
}

export const refusalBody = (entry: string, request: Record<string, unknown>, role = 'classifier') => ({
  error: {
    code: REFUSAL_CODE,
    message: `Version v1 is marked sensitive, and the ${role} endpoint at api.external.example is external: its rows are not sent there.`,
    details: refusalDetails(entry, request, role),
  },
});

/** Refuses the first `refusals` calls with the marked-data refusal, then answers `ok`. */
export function refusedThen(entry: string, ok: unknown, refusals = 1, role = 'classifier'): Route {
  let n = 0;
  return (body) => {
    n += 1;
    if (n <= refusals) return { status: 409, json: refusalBody(entry, (body as Record<string, unknown>) ?? { query: true }, role) };
    return { json: ok };
  };
}

export const OVERRIDE_OUT = {
  id: 'eo_1',
  status: 'granted',
  entry: 'label_sample',
  role: 'classifier',
  host: 'api.external.example',
  base_url: 'https://api.external.example/v1',
  locality_basis: 'host is not on LOCAL_ENDPOINT_HOSTS',
  version_ids: ['v1'],
  source_ids: ['src_2'],
  markings: [],
  request: {},
  request_digest: 'sha256:0f0f',
  reason: 'r',
  requested_by: 'Ada',
  approved_by: 'Ada',
  approval_id: null,
  used_ref: null,
  used_at: null,
  created_at: '2026-11-30T15:00:00Z',
};
