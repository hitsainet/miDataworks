// Feature 018 routes the Code rules screen uses (backend/src/api/v1/endpoints/code_rules.py).
// Revoke and Approve again are the operator's alone (agents get 403 agent_forbidden) and ask for
// the Settings PIN when one is set: the client asks for it on 403 PIN_REQUIRED and sends the
// request once more (api/client.ts), the same flow as every Settings write.
// ENH-014 PW2 (Q-PW2-1 (a), superseding 018's "no code editor" for the UI): the dry run and the
// operator's save. The operator's save is the approval (Q-PW2-3 (a)); it asks for the Settings PIN
// when one is set through the same client flow.
import { api, json } from '@/api/client';
import type {
  ApprovalActionResult,
  ApprovalDecision,
  CodeRuleApprovalState,
  CodeRuleDetail,
  CodeRuleDryRun,
  CodeRuleSaved,
  CodeRuleSaveRequest,
  CodeRuleSummary,
  CodeRuleTestRequest,
} from '@/types/codeRules';

const enc = encodeURIComponent;

export const codeRulesApi = {
  list: (params: { behaviourKey?: string; includeArchived?: boolean }) => {
    const q = new URLSearchParams({ limit: '200' });
    if (params.behaviourKey) q.set('behaviour_key', params.behaviourKey);
    if (params.includeArchived) q.set('include_archived', 'true');
    return api<{ items: CodeRuleSummary[]; total: number }>(`/api/v1/code-rules?${q.toString()}`);
  },
  /** A hash's approval state NOW, with its history (newest first); answers for any hash. */
  approvalState: (sha: string) =>
    api<{ code_sha256: string; state: CodeRuleApprovalState; history: ApprovalDecision[] }>(
      `/api/v1/code-rules/approvals?code_sha256=${enc(sha)}`,
    ),
  get: (name: string, version: number) => api<CodeRuleDetail>(`/api/v1/code-rules/${enc(name)}/versions/${version}`),
  revoke: (sha: string, reason: string) =>
    api<ApprovalActionResult>(`/api/v1/code-rules/approvals/${enc(sha)}/revoke`, json('POST', { reason })),
  approveAgain: (sha: string, reason: string) =>
    api<ApprovalActionResult>(`/api/v1/code-rules/approvals/${enc(sha)}/approve`, json('POST', { reason })),
  archive: (name: string) => api<{ archived: boolean }>(`/api/v1/code-rules/${enc(name)}/archive`, json('POST', {})),
  unarchive: (name: string) => api<{ archived: boolean }>(`/api/v1/code-rules/${enc(name)}/unarchive`, json('POST', {})),
  contract: () => api<{ contract_version: string; code_rules_enabled: boolean }>('/api/v1/runner/contract'),
  /** A dry run (FR-018.27): an unsaved document with its cases, or a stored name and version. Stores nothing. */
  test: (body: CodeRuleTestRequest) => api<CodeRuleDryRun>('/api/v1/code-rules/test', json('POST', body)),
  /** Version n+1 of the name. The operator's save approves this exact code (writes its approve row). */
  save: (body: CodeRuleSaveRequest) => api<CodeRuleSaved>('/api/v1/code-rules', json('POST', body)),
};
