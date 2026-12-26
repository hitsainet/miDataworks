// ENH-014 PW2 FR-PW2.22: a dataset's description is edited on its card, through the real Datasets
// panel, store and API client. Removing the store call or the card's editor turns these red.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { DatasetsPanel } from '@/components/panels/DatasetsPanel';
import { getPanel } from '@/config/panels';
import { useSourcesStore } from '@/stores/sourcesStore';
import { mockFetch } from '@/test/fetchMock';
import { META } from '@/test/fixtures001';
import { DATASET } from '@/test/fixtures002';

afterEach(() => vi.unstubAllGlobals());
beforeEach(() => useSourcesStore.setState({ meta: META, sources: [] }));

const page = (items: unknown[]) => ({ items, total: items.length, page: 1, limit: 200 });

describe('FR-PW2.22 dataset description', () => {
  it('sends exactly one PATCH carrying only the description, keeps target_type, and shows the new text', async () => {
    let current = { ...DATASET, description: 'old words' };
    const { calls } = mockFetch({
      'GET /api/v1/datasets': () => ({ json: page([current]) }),
      'GET /api/v1/sources/meta': META,
      'GET /api/v1/sources': { items: [], total: 0, page: 1, limit: 100 },
      [`PATCH /api/v1/datasets/${DATASET.id}`]: (body: unknown) => {
        current = { ...current, ...(body as object) };
        return { json: { ...current, version_list: [] } };
      },
    });
    await act(async () => {
      render(<DatasetsPanel panel={getPanel('datasets')} />);
    });
    expect(await screen.findByTestId('dataset-description')).toHaveTextContent('old words');
    fireEvent.click(screen.getByRole('button', { name: `Edit the description of dataset ${DATASET.name}` }));
    const editor = screen.getByTestId('dataset-description-editor');
    fireEvent.change(within(editor).getByRole('textbox'), { target: { value: '  Jokes, labelled by a judge.  ' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Save description' }));
    await waitFor(() => expect(screen.getByTestId('dataset-description')).toHaveTextContent('Jokes, labelled by a judge.'));
    const patches = calls.filter((c) => c.method === 'PATCH');
    expect(patches).toHaveLength(1);
    expect(patches[0].path).toBe(`/api/v1/datasets/${DATASET.id}`);
    expect(patches[0].body).toEqual({ description: 'Jokes, labelled by a judge.' });
    // target_type is not sent, and the card still shows it unchanged.
    expect(current.target_type).toBe(DATASET.target_type);
    expect(screen.getByTestId('dataset-card')).toHaveTextContent(DATASET.target_type);
  });

  it('Cancel sends nothing', async () => {
    const { calls } = mockFetch({
      'GET /api/v1/datasets': page([{ ...DATASET }]),
      'GET /api/v1/sources/meta': META,
      'GET /api/v1/sources': { items: [], total: 0, page: 1, limit: 100 },
    });
    await act(async () => {
      render(<DatasetsPanel panel={getPanel('datasets')} />);
    });
    fireEvent.click(await screen.findByRole('button', { name: `Edit the description of dataset ${DATASET.name}` }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(0);
  });
});
