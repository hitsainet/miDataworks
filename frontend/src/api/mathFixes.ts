// The Corrections card's data (027 FR-027.24): every stored artifact computed before an ENH-018
// fix, with the action that computes it again. Read only.
import type { RerunsOut } from '@/types/mathFixes';

import { api } from './client';

export const mathFixesApi = {
  reruns: (page = 1, limit = 50) => api<RerunsOut>(`/api/v1/math-fixes/reruns?page=${page}&limit=${limit}`),
};
