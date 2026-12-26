// ENH-011 DW-2's one-run override of the marked-data refusal (backend/src/api/v1/endpoints/
// endpoint_overrides.py). The body is exactly the refusal's details.next.args plus the reason; the
// server works out the host, the markings and the request digest itself (ENH-014 FR-PW2.43).
import { api, json } from '@/api/client';
import type { EndpointOverride, EndpointOverrideRequest } from '@/types/endpointOverrides';

export const endpointOverridesApi = {
  request: (body: EndpointOverrideRequest) => api<EndpointOverride>('/api/v1/endpoint-overrides', json('POST', body)),
};
