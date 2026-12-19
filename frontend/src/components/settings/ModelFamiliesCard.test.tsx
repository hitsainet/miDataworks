import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { mockFetch } from '@/test/fetchMock';

import { ModelFamiliesCard } from './ModelFamiliesCard';

const URL = '/api/v1/settings/model-families';
const alias = {
  key: 'acme-support',
  action: 'set',
  family: 'llama-3.1',
  reason: 'a Llama 3.1 fine-tune',
  set_by: 'Ada',
  origin: 'operator',
  created_at: '2026-12-18T10:00:00Z',
};
const EMPTY = { aliases: [], history: [], preview: null };

describe('ModelFamiliesCard', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('says when no alias is in force', async () => {
    mockFetch({ [`GET ${URL}`]: EMPTY });
    render(<ModelFamiliesCard />);
    expect(await screen.findByTestId('model-family-none')).toHaveTextContent('every model is its own family');
  });

  it('lists the aliases in force with who set them, and the history', async () => {
    mockFetch({ [`GET ${URL}`]: { aliases: [alias], history: [alias], preview: null } });
    render(<ModelFamiliesCard />);
    const row = await screen.findByTestId('model-family-alias');
    expect(row).toHaveTextContent('acme-support → llama-3.1');
    expect(row).toHaveTextContent('by Ada on 2026-12-18: a Llama 3.1 fine-tune');
    expect(screen.getByTestId('model-family-history')).toHaveTextContent('acme-support set to llama-3.1 by Ada');
  });

  it('previews a model id with the alias it takes', async () => {
    const { calls } = mockFetch({
      [`GET ${URL}`]: EMPTY,
      [`GET ${URL}?model_id=acme%2FAcme-Support-7B`]: {
        ...EMPTY,
        aliases: [alias],
        preview: { model_id: 'acme/Acme-Support-7B', key: 'acme-support', family: 'llama-3.1', families: ['llama-3.1'] },
      },
    });
    render(<ModelFamiliesCard />);
    await screen.findByTestId('model-family-none');
    fireEvent.change(screen.getByLabelText('Model to check'), { target: { value: 'acme/Acme-Support-7B' } });
    fireEvent.click(screen.getByRole('button', { name: 'Show its family' }));
    expect(await screen.findByTestId('model-family-preview')).toHaveTextContent(
      'acme/Acme-Support-7B: family key acme-support, treated as llama-3.1 by an alias.',
    );
    expect(calls.at(-1)).toEqual({ method: 'GET', path: `${URL}?model_id=acme%2FAcme-Support-7B`, body: undefined });
  });

  it('saves an alias with its reason and clears one with a reason', async () => {
    const { calls } = mockFetch({
      [`GET ${URL}`]: EMPTY,
      [`PUT ${URL}/acme-support`]: { aliases: [alias], history: [alias], preview: null },
      [`DELETE ${URL}/acme-support`]: { aliases: [], history: [{ ...alias, action: 'clear', family: null, reason: 'gone' }, alias], preview: null },
    });
    render(<ModelFamiliesCard />);
    await screen.findByTestId('model-family-none');
    const save = screen.getByRole('button', { name: 'Save the alias' });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Family key'), { target: { value: 'acme-support' } });
    fireEvent.change(screen.getByLabelText('Is the family'), { target: { value: 'llama-3.1' } });
    expect(save).toBeDisabled(); // a reason is required
    fireEvent.change(screen.getByLabelText('Reason for the alias change'), { target: { value: 'a Llama 3.1 fine-tune' } });
    fireEvent.click(save);
    await screen.findByTestId('model-family-alias');
    expect(calls.find((c) => c.method === 'PUT')).toEqual({
      method: 'PUT',
      path: `${URL}/acme-support`,
      body: { family: 'llama-3.1', reason: 'a Llama 3.1 fine-tune' },
    });
    fireEvent.change(screen.getByLabelText('Reason for the alias change'), { target: { value: 'gone' } });
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    await waitFor(() => expect(screen.getByTestId('model-family-none')).toBeInTheDocument());
    expect(calls.find((c) => c.method === 'DELETE')).toEqual({ method: 'DELETE', path: `${URL}/acme-support`, body: { reason: 'gone' } });
  });

  it('shows a refusal', async () => {
    mockFetch({
      [`GET ${URL}`]: EMPTY,
      [`PUT ${URL}/x`]: () => ({
        status: 422,
        json: { error: { code: 'family_alias_self', message: 'An alias maps a key to a DIFFERENT family.', details: {} } },
      }),
    });
    render(<ModelFamiliesCard />);
    await screen.findByTestId('model-family-none');
    fireEvent.change(screen.getByLabelText('Family key'), { target: { value: 'x' } });
    fireEvent.change(screen.getByLabelText('Is the family'), { target: { value: 'x' } });
    fireEvent.change(screen.getByLabelText('Reason for the alias change'), { target: { value: 'r' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the alias' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('DIFFERENT family');
  });
});
