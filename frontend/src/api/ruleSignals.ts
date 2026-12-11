// Feature 016 routes: the validator library and rule sets (FTDD 016 section 6.1). Since ENH-014 PW2
// (Q-PW2-1 (a), which supersedes 016-D6 for the UI) the screen also authors them: validate, save,
// clone, archive, unarchive and derive, beside the stateless preview.
import { api, json } from '@/api/client';
import type {
  ArchiveAnswer,
  CloneRequest,
  DeriveRequest,
  DerivationStarted,
  PreviewResult,
  RuleSetCloned,
  RuleSetSaved,
  RuleSetValidation,
  RuleDerivation,
  RuleSetDetail,
  RuleSetSummary,
  ValidatorDetail,
  ValidatorSummary,
} from '@/types/ruleSignals';

const enc = encodeURIComponent;

export const ruleSignalsApi = {
  listRuleSets: (params: { behaviourKey?: string; includeArchived?: boolean }) => {
    const q = new URLSearchParams({ limit: '200' });
    if (params.behaviourKey) q.set('behaviour_key', params.behaviourKey);
    if (params.includeArchived) q.set('include_archived', 'true');
    return api<{ items: RuleSetSummary[]; total: number }>(`/api/v1/rule-sets?${q.toString()}`);
  },
  getRuleSet: (name: string, version?: number) =>
    api<RuleSetDetail>(`/api/v1/rule-sets/${enc(name)}${version ? `?version=${version}` : ''}`),
  listValidators: () => api<{ items: ValidatorSummary[]; total: number }>('/api/v1/validators?limit=200'),
  getValidator: (id: string, version: number) =>
    api<ValidatorDetail>(`/api/v1/validators/${enc(id)}/versions/${version}`),
  getDerivation: (id: string) => api<RuleDerivation>(`/api/v1/rule-derivations/${enc(id)}`),
  /** The text is never stored or logged by the server (FR-016.19). */
  preview: (name: string, version: number, text: string) =>
    api<PreviewResult>('/api/v1/rule-sets/preview', json('POST', { name, version, text })),
  /** The unsaved document, as typed (FR-PW2.4): never stored or logged either. */
  previewDocument: (document: Record<string, unknown>, text: string) =>
    api<PreviewResult>('/api/v1/rule-sets/preview', json('POST', { document, text })),
  /** Every problem and failing case of an unsaved document; writes nothing. */
  validate: (document: Record<string, unknown>) =>
    api<RuleSetValidation>('/api/v1/rule-sets/validate', json('POST', { document })),
  /** Version n+1 of its name; `created: false` when it equals the latest version. */
  save: (document: Record<string, unknown>) => api<RuleSetSaved>('/api/v1/rule-sets', json('POST', { document })),
  clone: (name: string, body: CloneRequest) =>
    api<RuleSetCloned>(`/api/v1/rule-sets/${enc(name)}/clone`, json('POST', body)),
  archive: (name: string) => api<ArchiveAnswer>(`/api/v1/rule-sets/${enc(name)}/archive`, json('POST', {})),
  unarchive: (name: string) => api<ArchiveAnswer>(`/api/v1/rule-sets/${enc(name)}/unarchive`, json('POST', {})),
  derive: (body: DeriveRequest) => api<DerivationStarted>('/api/v1/rule-derivations', json('POST', body)),
};
