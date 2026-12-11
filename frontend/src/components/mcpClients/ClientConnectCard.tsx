// A client-connection request on an approval card (ENH-015 FR-7, D10): the client's name, its
// redirect address with a warning badge when it is not on the requesting machine (visible without
// opening anything), the source address and browser, the scope and the expiry. Plain words.
import { TriangleAlert } from 'lucide-react';

import type { ClientConnection } from '@/types/api';

export function ClientConnectCard({ facts }: { facts: ClientConnection }) {
  const warn = facts.warnings.includes('non_loopback_redirect') || !facts.redirect_is_loopback;
  return (
    <div className="mt-1 text-xs text-slate-700 dark:text-slate-300" data-testid="client-connect-card">
      <div className="font-medium text-slate-900 dark:text-slate-100">
        {facts.client_name} on {facts.source_address || 'an unknown address'} wants to use miDataworks's tools.
      </div>
      {warn && (
        <div className="mt-1 inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 font-medium text-amber-800 dark:text-amber-300" role="note" data-testid="non-loopback-warning">
          <TriangleAlert size={12} aria-hidden="true" />
          Its redirect address is not on the requesting machine: approve only if you expect this client (for example claude.ai).
        </div>
      )}
      <dl className="mt-1 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
        <dt className="text-slate-500 dark:text-slate-400">Redirect address</dt>
        <dd className="min-w-0 break-all font-mono">{facts.redirect_uri}</dd>
        <dt className="text-slate-500 dark:text-slate-400">From</dt>
        <dd className="min-w-0 break-words">{facts.source_address || 'unknown'}</dd>
        <dt className="text-slate-500 dark:text-slate-400">Browser</dt>
        <dd className="min-w-0 break-words">{facts.user_agent || 'unknown'}</dd>
        <dt className="text-slate-500 dark:text-slate-400">Access</dt>
        <dd className="min-w-0 break-words">{facts.scope === 'full' ? 'all of miDataworks’s MCP tools (scope full)' : facts.scope}</dd>
        <dt className="text-slate-500 dark:text-slate-400">MCP address</dt>
        <dd className="min-w-0 break-all font-mono">{facts.resource}</dd>
      </dl>
    </div>
  );
}
