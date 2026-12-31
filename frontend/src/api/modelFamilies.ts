// The model-family alias table (TD-027-1): read, preview, set and clear. Writes are Settings writes
// (the client asks for the PIN when one is set).
import type { ModelFamilies } from '@/types/modelFamilies';

import { api, json } from './client';

const URL = '/api/v1/settings/model-families';
const enc = encodeURIComponent;

export const modelFamiliesApi = {
  read: (modelId?: string) =>
    api<ModelFamilies>(modelId ? `${URL}?${new URLSearchParams({ model_id: modelId }).toString()}` : URL),
  set: (key: string, family: string, reason: string) =>
    api<ModelFamilies>(`${URL}/${enc(key)}`, json('PUT', { family, reason })),
  clear: (key: string, reason: string) => api<ModelFamilies>(`${URL}/${enc(key)}`, json('DELETE', { reason })),
};
