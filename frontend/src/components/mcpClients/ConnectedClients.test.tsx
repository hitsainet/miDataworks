// ENH-015 FR-14 to FR-16 (025 FTASKS 10.0): the Connected clients page through its real API client,
// mounted from the panel registry (so removing its nav entry or its component mapping turns this
// red), and the client-connection approval card through the real RequestRow.
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { RequestRow } from '@/components/approvals/ApprovalsBanner';
import { ACTION_LABELS } from '@/components/settings/AgentAccessCard';
import { PANEL_COMPONENTS } from '@/config/panelComponents';
import { getPanel, PANEL_IDS } from '@/config/panels';
import { mockFetch } from '@/test/fetchMock';
import type { Approval, ConnectedClient } from '@/types/api';

const NOW = new Date().toISOString();

const row = (over: Partial<ConnectedClient> = {}): ConnectedClient => ({
  client_id: 'mdw_cl_AAAAAAAAAAAAAAAAAAAAAA',
  client_name: 'Claude Code',
  kind: 'oauth',
  redirect_uris: ['http://127.0.0.1:53682/callback'],
  resource: 'https://mcp-dataworks.hitsai.net/mcp',
  approved_by: 'Ada',
  approved_at: NOW,
  last_used_at: NOW,
  last_source_address: '192.0.2.10',
  last_user_agent: 'claude-code/2.1',
  status: 'active',
  revoked_at: null,
  revoked_by: null,
  revoked_reason: null,
  ...over,
});

function renderPage() {
  const panel = getPanel('connected-clients');
  const Screen = PANEL_COMPONENTS['connected-clients'];
  return render(<Screen panel={panel} />);
}

describe('Connected clients page', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('has its own navigation entry right before Approvals (Q1; Approvals sits above Help since 2026-12-29)', () => {
    const i = PANEL_IDS.indexOf('connected-clients');
    expect(i).toBeGreaterThan(0);
    expect(PANEL_IDS[i + 1]).toBe('approvals');
    expect(getPanel('connected-clients').label).toBe('Connected clients');
  });

  it('lists each client with who approved it and when and where it was last used', async () => {
    mockFetch({ 'GET /api/v1/mcp-clients': { clients: [row(), row({ client_id: 'mdw_cl_BBBBBBBBBBBBBBBBBBBBBB', client_name: 'Old', status: 'revoked', revoked_reason: 'operator', revoked_at: NOW, revoked_by: 'Ada' })] } });
    renderPage();
    const active = await screen.findByTestId('clients-active');
    expect(within(active).getByText('Claude Code')).toBeInTheDocument();
    expect(within(active).getByTestId('client-last-used')).toHaveTextContent('192.0.2.10');
    expect(within(active).getByTestId('client-last-used')).toHaveTextContent('claude-code/2.1');
    expect(within(active).getByText(/by Ada/)).toBeInTheDocument();
    const revoked = screen.getByTestId('clients-revoked');
    expect(within(revoked).getByTestId('client-status')).toHaveTextContent('revoked by you');
    expect(within(revoked).queryByRole('button', { name: /Revoke/ })).toBeNull();
  });

  it('revokes one client after a confirmation, with exactly one call naming it', async () => {
    let revoked = false;
    const { calls } = mockFetch({
      'GET /api/v1/mcp-clients': () => ({ json: { clients: [row(revoked ? { status: 'revoked', revoked_reason: 'operator', revoked_at: NOW } : {})] } }),
      'POST /api/v1/mcp-clients/mdw_cl_AAAAAAAAAAAAAAAAAAAAAA/revoke': () => {
        revoked = true;
        return { json: row({ status: 'revoked', revoked_reason: 'operator', revoked_at: NOW }) };
      },
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Claude Code' }));
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
    fireEvent.click(within(screen.getByTestId('revoke-confirm')).getByRole('button', { name: 'Confirm revoke' }));
    await screen.findByTestId('clients-revoked');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0].path).toBe('/api/v1/mcp-clients/mdw_cl_AAAAAAAAAAAAAAAAAAAAAA/revoke');
  });

  it('issues a per-client key behind its button and shows it once (Q3)', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/mcp-clients': { clients: [] },
      'POST /api/v1/mcp-clients/keys': { client_id: 'mdw_cl_CCCCCCCCCCCCCCCCCCCCCC', client_name: 'Old client', kind: 'key', key: 'mdw_ck_' + 'k'.repeat(43), shown_once: true },
    });
    renderPage();
    await screen.findByTestId('clients-empty');
    expect(screen.queryByTestId('issue-key-form')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add a client that cannot connect itself' }));
    fireEvent.change(screen.getByLabelText('What the key is for'), { target: { value: 'Old client' } });
    fireEvent.click(screen.getByRole('button', { name: 'Issue the key' }));
    const shown = await screen.findByTestId('key-shown-once');
    expect(within(shown).getByTestId('issued-key')).toHaveTextContent('mdw_ck_' + 'k'.repeat(43));
    expect(shown).toHaveTextContent('shown once');
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toEqual([{ method: 'POST', path: '/api/v1/mcp-clients/keys', body: { name: 'Old client' } }]);
    fireEvent.click(screen.getByRole('button', { name: 'Done, I copied it' }));
    await waitFor(() => expect(screen.queryByTestId('issued-key')).toBeNull());
  });
});

const connection = (loopback: boolean): Approval => ({
  id: 'apr_000000000000000000000001',
  action: 'mcp_client_connect',
  target: 'src.services.mcp_auth.approval.approve_connection',
  summary: 'Codex on 192.0.2.10 wants to use miDataworks’s tools.',
  payload: {},
  request_digest: 'x',
  requested_by: 'client:mdw_cl_AAAAAAAAAAAAAAAAAAAAAA',
  status: 'pending',
  expires_at: new Date(Date.now() + 600_000).toISOString(),
  decided_by: null,
  created_at: NOW,
  client_connection: {
    approval_id: 'apr_000000000000000000000001',
    action: 'mcp_client_connect',
    status: 'pending',
    client_id: 'mdw_cl_AAAAAAAAAAAAAAAAAAAAAA',
    client_name: 'Codex',
    redirect_uri: loopback ? 'http://127.0.0.1:1455/callback/abc' : 'https://claude.ai/api/mcp/auth_callback',
    redirect_is_loopback: loopback,
    warnings: loopback ? [] : ['non_loopback_redirect'],
    source_address: '192.0.2.10',
    user_agent: 'Mozilla/5.0',
    scope: 'full',
    resource: 'https://mcp-dataworks.hitsai.net/mcp',
    issuer: 'https://mcp-dataworks.hitsai.net',
    requested_at: NOW,
    expires_at: NOW,
    decided_by: null,
    decided_at: null,
  },
});

describe('the client-connection approval card (FR-7)', () => {
  it('names the client, source and browser, and warns only for a non-loopback redirect', () => {
    expect(ACTION_LABELS.mcp_client_connect).toBe('MCP client connection');
    const { unmount } = render(<ul><RequestRow request={connection(true)} now={Date.now()} /></ul>);
    const card = screen.getByTestId('client-connect-card');
    expect(card).toHaveTextContent('Codex on 192.0.2.10 wants to use');
    expect(card).toHaveTextContent('Mozilla/5.0');
    expect(within(card).queryByTestId('non-loopback-warning')).toBeNull();
    expect(screen.getByRole('button', { name: 'Approve mcp client connection' })).toBeInTheDocument();
    unmount();
    render(<ul><RequestRow request={connection(false)} now={Date.now()} /></ul>);
    expect(screen.getByTestId('non-loopback-warning')).toHaveTextContent('not on the requesting machine');
  });
});
