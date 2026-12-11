// Train D4 (D4-Q2, 2026-11-29): a tab knows when it runs an older build than the one served.
//
// Live check DW-1 3.1 failed because an Edge tab opened before a fix kept running the old bundle
// for days: the shell is served `no-cache`, but an open single-page app never asks for it again.
// The build writes its id into the shell (<meta name="midataworks-build">, vite.config.ts); this
// hook reads the running page's, fetches the served shell (no-store) on an interval and when the
// tab comes back to the front, and answers true once they differ. A page without the meta (the dev
// server, a test) never checks. A failed fetch changes nothing.
import { useCallback, useEffect, useRef, useState } from 'react';

export const BUILD_META = 'midataworks-build';
/** How often an open tab asks for the served shell. */
export const VERSION_CHECK_MS = 5 * 60 * 1000;
/** A focus or visibility change asks at most this often. */
export const VERSION_CHECK_MIN_GAP_MS = 30 * 1000;
export const SHELL_URL = '/index.html';

/** The build id in a shell's HTML, or null. */
export function buildIdOf(html: string): string | null {
  const meta = new DOMParser().parseFromString(html, 'text/html').querySelector(`meta[name="${BUILD_META}"]`);
  return meta?.getAttribute('content') || null;
}

/** The running page's build id, or null (a dev server writes none). */
export function runningBuildId(): string | null {
  return document.querySelector(`meta[name="${BUILD_META}"]`)?.getAttribute('content') || null;
}

export function useNewVersion(): boolean {
  const [newer, setNewer] = useState(false);
  const last = useRef(0);
  const running = useRef<string | null>(runningBuildId());

  const check = useCallback(async (force = false) => {
    const mine = running.current;
    if (!mine) return;
    const now = Date.now();
    if (!force && now - last.current < VERSION_CHECK_MIN_GAP_MS) return;
    last.current = now;
    try {
      const response = await fetch(SHELL_URL, { cache: 'no-store' });
      if (!response.ok) return;
      const served = buildIdOf(await response.text());
      if (served && served !== mine) setNewer(true);
    } catch {
      // Offline or the server restarting: ask again later.
    }
  }, []);

  useEffect(() => {
    if (!running.current) return undefined;
    const timer = setInterval(() => void check(true), VERSION_CHECK_MS);
    const onFront = () => {
      if (document.visibilityState === 'visible') void check();
    };
    window.addEventListener('focus', onFront);
    document.addEventListener('visibilitychange', onFront);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', onFront);
      document.removeEventListener('visibilitychange', onFront);
    };
  }, [check]);

  return newer;
}
