// ENH-014 FR-PW2.38 (Q-PW2-6 (a)): "Clear the Hugging Face token" on the token card. Shown only when a
// token is set; its confirmation names what stops working and what keeps working; one
// DELETE /api/v1/settings/hf_token through settingsStore.clearSecret; the Settings PIN is asked once
// when one is set (the client's 403 PIN_REQUIRED flow); afterwards the card reads "(not set)".
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { registerPinPrompter } from '@/api/pinSession';
import { getPanel } from '@/config/panels';
import { useHealthStore } from '@/stores/healthStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { HEALTH, mockFetch, type Route } from '@/test/fetchMock';

import { SettingsPanel } from './SettingsPanel';

const TOKEN_SET = { key: 'hf_token', value: 'hf_...6789', is_sensitive: true, is_set: true, category: 'api_keys', description: '', type: 'secret' };
const TOKEN_UNSET = { ...TOKEN_SET, value: null, is_set: false };
const NAME = { key: 'operator_name', value: 'Ada', is_sensitive: false, is_set: true, category: 'identity', description: '', type: 'string' };
const PIN_REQUIRED = { status: 403, json: { error: { code: 'PIN_REQUIRED', message: 'Settings are locked with a PIN. Enter the Settings PIN to change them.', details: {} } } };

function setup(token: typeof TOKEN_SET | typeof TOKEN_UNSET, del?: Route) {
  useHealthStore.setState({ health: HEALTH as never });
  useSettingsStore.setState({ settings: [], notice: null, error: null, warning: null });
  let cleared = token === TOKEN_UNSET;
  const mock = mockFetch({
    'GET /api/v1/settings': () => ({ json: [cleared ? TOKEN_UNSET : token, NAME] }),
    'GET /api/v1/endpoint-roles': [],
    'GET /api/v1/agent-access': { mcp_public_url: null, mcp: { reachable: false, categories: null, reason: 'not set' }, gated_actions: {}, label_threshold: 5000, label_window_hours: 24, approval_ttl_hours: 24, activity: { window: 'last hour', identities: [], sessions: 0, requests: 0 } },
    'GET /api/v1/settings/environment': { settings: [], history: [] },
    'GET /api/v1/settings/pin': { configured: false, bypass_active: false, session_valid: false, session_ttl_s: 1800, header: 'X-Settings-Pin-Session' },
    'GET /api/v1/settings/shortcut-level': { margin_pp: 10, source: 'code_default', level: { margin_pp: 10, source: 'code_default', set_by: null, set_at: null, reason: null }, history: [] },
    'DELETE /api/v1/settings/hf_token': (body: unknown) => {
      const answer = del ? del(body) : { status: 204 };
      if ((answer.status ?? 200) < 300) cleared = true;
      return answer;
    },
  });
  render(<SettingsPanel panel={getPanel('settings')} />);
  return mock;
}

const deletes = (calls: Array<{ method: string; path: string }>) => calls.filter((c) => c.method === 'DELETE');

describe('Clear the Hugging Face token (FR-PW2.38)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is not offered when no token is set', async () => {
    setup(TOKEN_UNSET);
    await waitFor(() => expect(screen.getByLabelText('Hugging Face token')).toHaveAttribute('placeholder', '(not set)'));
    expect(screen.queryByRole('button', { name: 'Clear the Hugging Face token' })).toBeNull();
  });

  it('asks first, names what stops working, then sends ONE DELETE and the card reads (not set)', async () => {
    const { calls } = setup(TOKEN_SET);
    const open = await screen.findByRole('button', { name: 'Clear the Hugging Face token' });
    fireEvent.click(open);
    const confirm = screen.getByTestId('hf-token-clear-confirm');
    for (const words of ['gated or private datasets', 'publishing to the Hugging Face Hub', 'the publish checks', 're-verifying published file hashes', 'Importing public datasets keeps working']) {
      expect(confirm).toHaveTextContent(words);
    }
    expect(deletes(calls)).toHaveLength(0); // opening the confirmation sends nothing
    // Keep the token closes it and sends nothing.
    fireEvent.click(screen.getByRole('button', { name: 'Keep the token' }));
    expect(screen.queryByTestId('hf-token-clear-confirm')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Clear the Hugging Face token' }));
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Clear the token' })));
    expect(deletes(calls)).toEqual([{ method: 'DELETE', path: '/api/v1/settings/hf_token', body: undefined }]);
    await waitFor(() => expect(screen.getByLabelText('Hugging Face token')).toHaveAttribute('placeholder', '(not set)'));
    expect(screen.queryByRole('button', { name: 'Clear the Hugging Face token' })).toBeNull();
    expect(screen.getByText('Cleared the Hugging Face token.')).toBeInTheDocument();
  });

  it('with a Settings PIN set, the PIN is asked once and the DELETE is sent once more', async () => {
    let n = 0;
    const { calls } = setup(TOKEN_SET, () => (++n === 1 ? PIN_REQUIRED : { status: 204 }));
    const prompter = vi.fn(async () => true);
    const unregister = registerPinPrompter(prompter);
    try {
      fireEvent.click(await screen.findByRole('button', { name: 'Clear the Hugging Face token' }));
      await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Clear the token' })));
      await waitFor(() => expect(screen.getByLabelText('Hugging Face token')).toHaveAttribute('placeholder', '(not set)'));
      expect(prompter).toHaveBeenCalledTimes(1);
      expect(deletes(calls)).toHaveLength(2);
    } finally {
      unregister();
    }
  });

  it('a refusal is shown and the token stays set', async () => {
    const { calls } = setup(TOKEN_SET, () => ({ status: 403, json: { error: { code: 'agent_forbidden', message: 'Only the operator clears the Hugging Face token.', details: {} } } }));
    fireEvent.click(await screen.findByRole('button', { name: 'Clear the Hugging Face token' }));
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Clear the token' })));
    expect(deletes(calls)).toHaveLength(1);
    expect(await screen.findByText('Only the operator clears the Hugging Face token.')).toBeInTheDocument();
    expect(screen.getByTestId('hf-token-clear-confirm')).toBeInTheDocument();
  });
});
