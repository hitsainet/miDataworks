// Connected clients (ENH-015 FR-14 to FR-17; FPRD Q1 (a): its own entry beside Approvals). Every
// approved MCP client with who approved it and when, when and from where it was last used, and
// Revoke. Behind "Add a client that cannot connect itself" (Q3 (a)), a per-client key, shown ONCE.
// UI only: the routes refuse an agent, and no MCP tool reaches them (FR-17).
import { useCallback, useEffect, useState } from 'react';
import { Copy } from 'lucide-react';

import { mcpClientsApi } from '@/api/endpoints';
import { ApiError } from '@/api/client';
import { Button } from '@/components/common/Button';
import { LocalTime } from '@/components/common/LocalTime';
import { PageHead } from '@/components/layout/PageHead';
import type { PanelDef } from '@/config/panels';
import type { ClientKeyIssued, ConnectedClient } from '@/types/api';

const card = 'rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5';

const REVOKED_WHY: Record<string, string> = {
  operator: 'revoked by you',
  refresh_token_reuse: 'revoked: a renewal credential was used twice (a copy may exist elsewhere)',
  authorization_code_reuse: 'revoked: a one-time sign-in code was used twice',
};

function message(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function ClientRow({ client, onRevoke, busy }: { client: ConnectedClient; onRevoke: (c: ConnectedClient) => void; busy: boolean }) {
  const revoked = client.status === 'revoked';
  return (
    <li className="rounded-control border border-slate-200 px-3 py-2 text-xs text-slate-700 dark:border-slate-700 dark:text-slate-300" data-testid="client-row">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-slate-900 dark:text-slate-100">{client.client_name}</span>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] dark:bg-slate-700" data-testid="client-kind">
          {client.kind === 'key' ? 'per-client key' : 'connected itself'}
        </span>
        <span
          className={revoked ? 'rounded-full bg-red-500/15 px-2 py-0.5 text-[11px] font-semibold text-red-700 dark:text-red-300' : 'rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 dark:text-emerald-300'}
          data-testid="client-status"
        >
          {revoked ? REVOKED_WHY[client.revoked_reason ?? 'operator'] ?? 'revoked' : 'active'}
        </span>
      </div>
      <dl className="mt-1 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
        <dt className="text-slate-500 dark:text-slate-400">Approved</dt>
        <dd className="min-w-0 break-words">
          <LocalTime iso={client.approved_at} /> by {client.approved_by}
        </dd>
        <dt className="text-slate-500 dark:text-slate-400">Last used</dt>
        <dd className="min-w-0 break-words" data-testid="client-last-used">
          {client.last_used_at ? (
            <>
              <LocalTime iso={client.last_used_at} /> from {client.last_source_address ?? 'an unknown address'}
              {client.last_user_agent ? ` (${client.last_user_agent})` : ''}
            </>
          ) : (
            'not yet'
          )}
        </dd>
        {client.redirect_uris.length > 0 && (
          <>
            <dt className="text-slate-500 dark:text-slate-400">Redirect address</dt>
            <dd className="min-w-0 break-all font-mono">{client.redirect_uris.join(', ')}</dd>
          </>
        )}
        <dt className="text-slate-500 dark:text-slate-400">Client id</dt>
        <dd className="min-w-0 break-all font-mono">{client.client_id}</dd>
      </dl>
      {!revoked && (
        <div className="mt-2">
          <Button size="sm" variant="danger" disabled={busy} onClick={() => onRevoke(client)}>
            Revoke {client.client_name}
          </Button>
        </div>
      )}
    </li>
  );
}

function IssueKey({ onIssued }: { onIssued: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issued, setIssued] = useState<ClientKeyIssued | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      setIssued(await mcpClientsApi.issueKey(name.trim()));
      setName('');
      onIssued();
    } catch (e) {
      setError(message(e, 'Could not issue the key.'));
    } finally {
      setBusy(false);
    }
  };

  if (issued) {
    return (
      <div className="mt-3 rounded-control bg-amber-500/10 p-3 text-xs" data-testid="key-shown-once">
        <p className="font-medium text-amber-800 dark:text-amber-300" role="note">
          Copy this key into {issued.client_name} now. It is shown once and cannot be shown again.
        </p>
        <div className="mt-2 flex items-center gap-2">
          <code className="min-w-0 break-all font-mono text-slate-900 dark:text-slate-100" data-testid="issued-key">{issued.key}</code>
          <button
            type="button"
            aria-label="Copy the key"
            className="rounded-control p-1 hover:bg-slate-100 dark:hover:bg-slate-800"
            onClick={() => {
              try {
                void navigator.clipboard?.writeText(issued.key);
              } catch {
                // No clipboard (an insecure page): the key is on screen to select by hand.
              }
            }}
          >
            <Copy size={14} aria-hidden="true" />
          </button>
        </div>
        <p className="mt-2 text-slate-600 dark:text-slate-400">The client sends it as its bearer token, like the old shared token.</p>
        <Button className="mt-2" size="sm" variant="secondary" onClick={() => { setIssued(null); setOpen(false); }}>
          Done, I copied it
        </Button>
      </div>
    );
  }
  if (!open) {
    return (
      <Button className="mt-3" size="sm" variant="secondary" onClick={() => setOpen(true)}>
        Add a client that cannot connect itself
      </Button>
    );
  }
  return (
    <div className="mt-3 text-xs" data-testid="issue-key-form">
      <p className="mb-2 text-slate-600 dark:text-slate-400">
        Only for a client that cannot sign in by itself. The key is shown once; keep it like a password, and revoke it here when the client is gone.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={name}
          maxLength={200}
          onChange={(e) => setName(e.target.value)}
          placeholder="What the key is for"
          aria-label="What the key is for"
          className="min-w-48 flex-1 rounded-control border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-950"
        />
        <Button size="sm" disabled={busy || !name.trim()} onClick={() => void submit()}>
          Issue the key
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      {error && <p role="alert" className="mt-1 text-red-700 dark:text-red-400">{error}</p>}
    </div>
  );
}

export function ConnectedClientsPanel({ panel }: { panel: PanelDef }) {
  const [clients, setClients] = useState<ConnectedClient[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConnectedClient | null>(null);
  const [busy, setBusy] = useState(false);

  // Bumped to read the list again (after a revoke or a new key).
  const [reads, setReads] = useState(0);
  const load = useCallback(() => setReads((n) => n + 1), []);

  useEffect(() => {
    let live = true;
    mcpClientsApi
      .list()
      .then(({ clients: rows }) => {
        if (!live) return;
        setClients(rows);
        setError(null);
      })
      .catch((e: unknown) => {
        if (live) setError(message(e, 'Could not read the connected clients.'));
      });
    return () => {
      live = false;
    };
  }, [reads]);

  const revoke = async (client: ConnectedClient) => {
    setBusy(true);
    try {
      await mcpClientsApi.revoke(client.client_id);
      setConfirm(null);
      load();
    } catch (e) {
      setError(message(e, 'Could not revoke the client.'));
    } finally {
      setBusy(false);
    }
  };

  const active = (clients ?? []).filter((c) => c.status === 'active');
  const revoked = (clients ?? []).filter((c) => c.status === 'revoked');
  return (
    <>
      <PageHead help="connected-clients" title={panel.title} subtitle={panel.subtitle} />
      <div className="stack-y-5">
        <section className={card} aria-labelledby="clients-active-title" data-testid="clients-active">
          <h2 id="clients-active-title" className="mb-1 font-semibold text-slate-900 dark:text-slate-100">
            Connected ({active.length})
          </h2>
          <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
            A client connects itself: add the miDataworks MCP address to it, open the link it shows, and approve the request on the Approvals screen.
          </p>
          {error && <p role="alert" className="mb-2 text-sm text-red-700 dark:text-red-400">{error}</p>}
          {confirm && (
            <div className="mb-3 rounded-control bg-red-500/10 p-3 text-xs" role="alertdialog" aria-label="Confirm revoke" data-testid="revoke-confirm">
              <p className="text-slate-800 dark:text-slate-200">
                Revoke {confirm.client_name}? Its next call is refused at once. Your other clients keep working.
              </p>
              <div className="mt-2 flex gap-2">
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void revoke(confirm)}>
                  Confirm revoke
                </Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirm(null)}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
          {clients === null ? (
            <p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>
          ) : active.length === 0 ? (
            <p className="text-sm text-slate-500 dark:text-slate-400" data-testid="clients-empty">
              No client is connected.
            </p>
          ) : (
            <ul className="stack-y-2">
              {active.map((c) => (
                <ClientRow key={c.client_id} client={c} busy={busy} onRevoke={setConfirm} />
              ))}
            </ul>
          )}
          <IssueKey onIssued={load} />
        </section>
        {revoked.length > 0 && (
          <section className={card} aria-labelledby="clients-revoked-title" data-testid="clients-revoked">
            <h2 id="clients-revoked-title" className="mb-3 font-semibold text-slate-900 dark:text-slate-100">
              Revoked ({revoked.length})
            </h2>
            <ul className="stack-y-2">
              {revoked.map((c) => (
                <ClientRow key={c.client_id} client={c} busy={busy} onRevoke={setConfirm} />
              ))}
            </ul>
          </section>
        )}
      </div>
    </>
  );
}
