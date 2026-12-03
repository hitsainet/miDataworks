// ENH-014 FR-PW2.43: the override box on its own (the call sites are test/endpointOverrideSites).
// Recording goes through the real store and API client; `resend` is the call site's own action.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { formRefusal } from '@/api/refusal';
import { ApiError } from '@/api/client';
import { mockFetch } from '@/test/fetchMock';
import { OVERRIDE_OUT, refusalBody } from '@/test/fixturesOverride';
import type { OverridableRefusal } from '@/stores/endpointOverrideStore';
import { overridable } from '@/stores/endpointOverrideStore';

import { EndpointOverrideBox } from './EndpointOverrideBox';

const REQUEST = { input_version_id: 'v1', role: 'classifier' };

function refused(details?: Record<string, unknown>, resend = vi.fn(async () => undefined)): OverridableRefusal {
  const body = refusalBody('label_sample', REQUEST);
  const error = new ApiError(409, body.error.code, body.error.message, details ?? body.error.details);
  const out = overridable(error, 'sample', resend);
  if (!out) throw new Error('not overridable');
  return out;
}

describe('EndpointOverrideBox', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps only the marked-data refusal (any other code is the plain refusal)', () => {
    expect(overridable(new ApiError(409, 'OTHER', 'm', {}), 's', async () => undefined)).toBeNull();
    expect(overridable(new Error('x'), 's', async () => undefined)).toBeNull();
    // api/refusal.ts keeps the details the box reads
    expect(formRefusal(new ApiError(409, 'C', 'm', { next: { args: { a: 1 } } })).details).toEqual({ next: { args: { a: 1 } } });
  });

  it('shows the facts, requires a reason, and files ONE override with next.args and the reason', async () => {
    const { calls } = mockFetch({ 'POST /api/v1/endpoint-overrides': OVERRIDE_OUT });
    const resend = vi.fn(async () => undefined);
    render(<EndpointOverrideBox refused={refused(undefined, resend)} />);
    const box = screen.getByTestId('endpoint-override-box');
    expect(box).toHaveTextContent('Version v1 is marked sensitive');
    expect(screen.getByTestId('endpoint-override-facts')).toHaveTextContent('classifier role at api.external.example');
    expect(screen.getByTestId('endpoint-override-facts')).toHaveTextContent('external (host is not on LOCAL_ENDPOINT_HOSTS)');
    expect(screen.getByTestId('endpoint-override-marked')).toHaveTextContent('version v1: marked sensitive');
    expect(screen.getByTestId('endpoint-override-marked')).toHaveTextContent('source src_2: marked sensitive');
    const allow = screen.getByRole('button', { name: 'Allow this run once' });
    expect(allow).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Why this one run/), { target: { value: '   ' } });
    expect(allow).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Why this one run/), { target: { value: 'Our own endpoint.' } });
    await act(async () => fireEvent.click(allow));
    const posts = calls.filter((c) => c.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0]).toEqual({
      method: 'POST',
      path: '/api/v1/endpoint-overrides',
      body: { entry: 'label_sample', role: 'classifier', version_ids: ['v1'], source_ids: ['src_2'], declared: [], request: REQUEST, reason: 'Our own endpoint.' },
    });
    expect(screen.getByTestId('endpoint-override-box-recorded')).toHaveTextContent('override eo_1, recorded by Ada');
    expect(resend).not.toHaveBeenCalled();
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Run it now' })));
    expect(resend).toHaveBeenCalledTimes(1);
    // Once: the button is gone after the first click.
    expect(screen.queryByRole('button', { name: 'Run it now' })).toBeNull();
    expect(screen.getByTestId('endpoint-override-box-recorded')).toHaveTextContent('Sent again');
  });

  it('a refused override shows the server reason and offers no resend', async () => {
    const { calls } = mockFetch({
      'POST /api/v1/endpoint-overrides': () => ({ status: 409, json: { error: { code: 'OVERRIDE_NOT_NEEDED', message: 'This run would not be refused: the classifier endpoint is local now.', details: {} } } }),
    });
    const resend = vi.fn(async () => undefined);
    render(<EndpointOverrideBox refused={refused(undefined, resend)} />);
    fireEvent.change(screen.getByLabelText(/Why this one run/), { target: { value: 'r' } });
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Allow this run once' })));
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
    expect(screen.getByTestId('endpoint-override-box-problem')).toHaveTextContent('would not be refused');
    expect(screen.queryByRole('button', { name: 'Run it now' })).toBeNull();
    expect(resend).not.toHaveBeenCalled();
  });

  it('a refusal that names no run (an already-started run) says so and files nothing', () => {
    const { calls } = mockFetch({});
    const details = { ...refusalBody('label_run', REQUEST).error.details, next: undefined };
    render(<EndpointOverrideBox refused={refused(details)} />);
    expect(screen.getByTestId('endpoint-override-box')).toHaveTextContent('names no run to allow');
    expect(screen.queryByRole('button', { name: 'Allow this run once' })).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it('a new refusal (the resend refused again) starts the box over', async () => {
    mockFetch({ 'POST /api/v1/endpoint-overrides': OVERRIDE_OUT });
    const first = refused();
    const { rerender } = render(<EndpointOverrideBox refused={first} />);
    fireEvent.change(screen.getByLabelText(/Why this one run/), { target: { value: 'r' } });
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Allow this run once' })));
    expect(screen.getByRole('button', { name: 'Run it now' })).toBeInTheDocument();
    rerender(<EndpointOverrideBox refused={refused()} />);
    expect(screen.queryByRole('button', { name: 'Run it now' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Allow this run once' })).toBeDisabled();
    rerender(<EndpointOverrideBox refused={null} />);
    expect(screen.queryByTestId('endpoint-override-box')).toBeNull();
  });
});
