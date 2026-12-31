// Operator, 2026-12-29: a dataset card on the Datasets screen opens its version, and that screen had
// no way back like the detector set's "Back to all sets". Every detail that stands in for its list
// carries the one BackToList link under the header; this drives the version's. Detector sets
// (detectorSets009.test.tsx) and operators (operators.test.tsx) drive theirs.
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { VersionDetailPanel } from '@/components/panels/VersionDetailPanel';
import { getPanel } from '@/config/panels';
import { useVersionsStore } from '@/stores/versionsStore';
import { mockFetch } from '@/test/fetchMock';
import { META, VERSION } from '@/test/fixtures002';

afterEach(() => {
  useVersionsStore.setState({ selectedId: null, versions: {}, versionList: [], lineage: null, error: null });
  window.location.hash = '';
});

const renderVersion = async (selected: boolean) => {
  mockFetch({
    'GET /api/v1/datasets/meta': META,
    'GET /api/v1/versions': { items: [], total: 0, page: 1, limit: 200 },
    [`GET /api/v1/versions/${VERSION.id}`]: VERSION,
  });
  if (selected) useVersionsStore.setState({ selectedId: VERSION.id, versions: { [VERSION.id]: VERSION } });
  window.location.hash = '#/version';
  await act(async () => {
    render(<VersionDetailPanel panel={getPanel('version')} />);
  });
};

describe('the version a dataset card opens has a way back', () => {
  it.each([
    ['an open version', true],
    ['no version chosen', false],
  ])('with %s: Back to all datasets sits under the header and returns to #/datasets', async (_name, selected) => {
    await renderVersion(selected);
    const nav = screen.getByTestId('version-detail-nav');
    const back = within(nav).getByRole('button', { name: 'Back to all datasets' });
    expect(back).toBe(within(nav).getByTestId('back-to-list'));
    expect(nav.firstElementChild).toBe(back);
    // under the header: the page title comes before it
    const title = screen.getByRole('heading', { level: 1 });
    expect(title.compareDocumentPosition(nav) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(back);
    expect(window.location.hash).toBe('#/datasets');
  });
});
