// Train D4 (D4-Q2): a tab running an older build than the served shell says so and offers a reload.
// The real hook runs over a fetch stub that answers the shell's HTML; the running build id is the
// page's own <meta name="midataworks-build">, as a production build writes it (vite.config.ts).
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { BUILD_META as CONFIG_META } from '../../../vite.config';
import { BUILD_META, SHELL_URL, VERSION_CHECK_MIN_GAP_MS, VERSION_CHECK_MS, buildIdOf } from '@/hooks/useNewVersion';

import { NewVersionBanner } from './NewVersionBanner';

const shell = (id: string | null) =>
  `<!doctype html><html><head>${id ? `<meta name="${BUILD_META}" content="${id}">` : ''}<script type="module" src="/assets/index-x.js"></script></head><body><div id="root"></div></body></html>`;

function serve(id: string | null) {
  const fetchMock = vi.fn(async () => new Response(shell(id), { status: 200, headers: { 'Content-Type': 'text/html' } }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function running(id: string | null) {
  document.head.querySelectorAll(`meta[name="${BUILD_META}"]`).forEach((m) => m.remove());
  if (id) {
    const meta = document.createElement('meta');
    meta.name = BUILD_META;
    meta.content = id;
    document.head.appendChild(meta);
  }
}

const toFront = () => act(async () => {
  fireEvent.focus(window);
  await Promise.resolve();
});

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  running(null);
});

describe('the new-version banner (train D4)', () => {
  it('the build plugin and the hook read the same meta name', () => {
    expect(CONFIG_META).toBe(BUILD_META);
    expect(buildIdOf(shell('abc'))).toBe('abc');
    expect(buildIdOf(shell(null))).toBeNull();
  });

  it('shows when the served shell names another build, on focus, and Reload reloads', async () => {
    running('old-build');
    const fetchMock = serve('new-build');
    const reload = vi.fn();
    render(<NewVersionBanner reload={reload} />);
    expect(screen.queryByTestId('new-version-banner')).toBeNull();
    await toFront();
    expect(await screen.findByTestId('new-version-banner')).toHaveTextContent('A newer version of miDataworks is available');
    expect(fetchMock).toHaveBeenCalledWith(SHELL_URL, { cache: 'no-store' });
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('asks on the interval too, without a focus', async () => {
    running('old-build');
    const fetchMock = serve('new-build');
    render(<NewVersionBanner />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(VERSION_CHECK_MS);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(await screen.findByTestId('new-version-banner')).toBeInTheDocument();
  });

  it('stays hidden while the served build is this one, and asks at most once per gap', async () => {
    running('same');
    const fetchMock = serve('same');
    render(<NewVersionBanner />);
    await toFront();
    await toFront();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(VERSION_CHECK_MIN_GAP_MS + 1);
    });
    await toFront();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId('new-version-banner')).toBeNull();
  });

  it('says nothing when the served page carries no build id (an error page answered 200)', async () => {
    // Review survivor FE5: a proxy's maintenance or error page has no <meta name="midataworks-build">;
    // it is not a newer build, so the banner must not offer a reload into it.
    running('old-build');
    const fetchMock = serve(null);
    render(<NewVersionBanner />);
    await toFront();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('new-version-banner')).toBeNull();
  });

  it('never checks on a page without a build id (the dev server), and a failed fetch says nothing', async () => {
    const fetchMock = serve('new-build');
    const { unmount } = render(<NewVersionBanner />);
    await toFront();
    expect(fetchMock).not.toHaveBeenCalled();
    unmount();
    running('old-build');
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
    render(<NewVersionBanner />);
    await toFront();
    expect(screen.queryByTestId('new-version-banner')).toBeNull();
  });
});
