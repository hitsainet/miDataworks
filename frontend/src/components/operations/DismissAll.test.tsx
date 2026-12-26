// Operator report 2026-12-19: "Clear all" in Failed operations did nothing they could see. The
// server held 178,703 failures; the drawer loads one page (500) of them, so a clear-all that
// dismissed the page id by id left the next page in its place. This stub is a server holding more
// failures than one page, and the test asks what the operator asks: are they gone?
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useJobsStore } from '@/stores/jobsStore';
import { job } from '@/test/fetchMock';

import { OperationsDrawer } from './OperationsDrawer';

const PAGE = 500;
const DAY = 24 * 3600 * 1000;

function server(count: number, opts: { refuseDismissAll?: boolean } = {}) {
  const now = Date.now();
  let failed = Array.from({ length: count }, (_, i) => {
    const at = new Date(now - 2 * DAY - i * 60_000).toISOString();
    return job({ id: `job_${i}`, kind: 'diversity_report', status: 'failed', error: 'not loaded', created_at: at, completed_at: at });
  });
  const posts: string[] = [];
  const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === 'string' ? input : input.toString(), 'http://x');
      const method = init?.method ?? 'GET';
      if (method === 'GET' && url.pathname === '/api/v1/jobs') {
        if (url.searchParams.get('state') !== 'failed') return reply(200, { jobs: [] });
        const page = url.searchParams.get('page');
        const body: Record<string, unknown> = { jobs: failed.slice(0, PAGE) };
        if (page) Object.assign(body, { total: failed.length, page: Number(page), limit: PAGE });
        return reply(200, body);
      }
      if (method === 'POST') posts.push(url.pathname);
      if (method === 'POST' && url.pathname === '/api/v1/jobs/failed/dismiss-all') {
        if (opts.refuseDismissAll) return reply(503, { error: { code: 'DB_DOWN', message: 'The database is not answering.' } });
        const n = failed.length;
        failed = [];
        return reply(200, { dismissed_count: n });
      }
      const one = url.pathname.match(/^\/api\/v1\/jobs\/([^/]+)\/dismiss$/);
      if (method === 'POST' && one) {
        failed = failed.filter((j) => j.id !== one[1]);
        return reply(200, job({ id: one[1], status: 'failed' }));
      }
      return reply(404, { error: { code: 'NOT_FOUND', message: `no route ${method} ${url.pathname}` } });
    }),
  );
  return { posts, left: () => failed.length };
}

async function clearAll() {
  const button = await screen.findByRole('button', { name: /^Dismiss all \d+ failures?$/ });
  fireEvent.click(button);
  const confirm = screen.queryByRole('button', { name: /^Yes, dismiss/ });
  if (confirm) fireEvent.click(confirm);
}

describe('clear all failed operations', () => {
  beforeEach(() => useJobsStore.setState({ active: [], failed: [], failedTotal: null, error: null, lastNotice: null }));
  afterEach(() => vi.unstubAllGlobals());

  it('clears every failure on the server, not one page of them, in one request', async () => {
    const srv = server(PAGE + 100);
    render(<OperationsDrawer open onClose={() => {}} />);
    await act(() => useJobsStore.getState().fetchJobs());
    expect(await screen.findByRole('button', { name: /^Dismiss all 600 failures/ })).toBeInTheDocument();
    await clearAll();
    await waitFor(() => expect(screen.getByText('No failed jobs.')).toBeInTheDocument());
    expect(srv.left()).toBe(0);
    expect(srv.posts).toEqual(['/api/v1/jobs/failed/dismiss-all']);
  });

  it('the older-failures fold empties every older failure, not the page it shows (the 2026-12-19 report)', async () => {
    const srv = server(PAGE + 100);
    render(<OperationsDrawer open onClose={() => {}} />);
    await act(() => useJobsStore.getState().fetchJobs());
    fireEvent.click(await screen.findByRole('button', { name: /^Dismiss all (\d+ )?older failures/ }));
    await waitFor(() => expect(srv.left()).toBe(0), { timeout: 4000 });
    await waitFor(() => expect(screen.getByText('No failed jobs.')).toBeInTheDocument());
  });

  it('asks before it dismisses', async () => {
    const srv = server(3);
    render(<OperationsDrawer open onClose={() => {}} />);
    await act(() => useJobsStore.getState().fetchJobs());
    fireEvent.click(await screen.findByRole('button', { name: /^Dismiss all 3 failures/ }));
    expect(srv.posts).toEqual([]);
    expect(screen.getByRole('button', { name: /^Yes, dismiss/ })).toBeInTheDocument();
  });

  it('shows the refusal when the call fails', async () => {
    server(3, { refuseDismissAll: true });
    render(<OperationsDrawer open onClose={() => {}} />);
    await act(() => useJobsStore.getState().fetchJobs());
    await clearAll();
    expect(await screen.findByRole('alert')).toHaveTextContent('The database is not answering.');
  });
});
