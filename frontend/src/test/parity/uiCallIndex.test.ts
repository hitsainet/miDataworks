// @vitest-environment node
// The UI call index (ENH-014 PW0 FR-6, FR-7): the committed frontend/parity/ui-call-index.json must
// equal what the generator computes from source NOW, byte for byte, so a client call changed without
// regenerating turns this job red. The backend guard (backend/tests/unit/test_ui_mcp_parity_guard.py)
// reads the committed file. Below that, one fixture per call style found in this app.
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

import { FRONTEND, INDEX_PATH, buildIndex, serialise } from '../../../scripts/parity/ui-call-index.mjs';
import type { UiCallIndex } from '../../../scripts/parity/ui-call-index.mjs';

const SLOW = 180_000;

describe('the committed UI call index', () => {
  it(
    'equals the generator output for the current source (run `npm run parity:index` when it does not)',
    () => {
      const fresh = serialise(buildIndex());
      const committed = readFileSync(INDEX_PATH, 'utf8');
      expect(committed === fresh, 'frontend/parity/ui-call-index.json is stale: run npm run parity:index').toBe(true);
    },
    SLOW,
  );

  it(
    'is byte-deterministic and holds no absolute path or time',
    () => {
      const a = serialise(buildIndex());
      const b = serialise(buildIndex());
      expect(a).toBe(b);
      expect(a).not.toContain(FRONTEND);
      expect(a).not.toMatch(/\d{4}-\d{2}-\d{2}T\d{2}:/);
    },
    SLOW,
  );

  it('sees the app: a known mounted call, no unresolved site', () => {
    const index = JSON.parse(readFileSync(INDEX_PATH, 'utf8')) as UiCallIndex;
    expect(index.calls.length).toBeGreaterThan(150);
    const create = index.calls.find((c) => c.client === 'datasetsApi.create');
    expect(create).toMatchObject({ method: 'POST', path: '/api/v1/datasets', via: 'api' });
    expect(create?.chain[0]).toBe('src/main.tsx:<module>');
    expect(index.unresolved).toEqual([]);
  });
});

// ---- fixtures: one per call style -------------------------------------------------------------

const CLIENT = `
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await send(path, init)) as T;
}
async function send(path: string, init: RequestInit): Promise<unknown> {
  const response = await fetch(path, init);
  return response.json();
}
export const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});
`;

function fixture(name: string, files: Record<string, string>): UiCallIndex {
  return buildIndex({
    rootDir: path.join(FRONTEND, '.parity-fixture', name),
    files: { 'src/api/client.ts': CLIENT, ...files },
  });
}

const MAIN = `
import { createRoot } from 'react-dom/client';
import App from './App';
createRoot(document.getElementById('root')!).render(<App />);
`;

describe('the generator, one fixture per call style', () => {
  it(
    'resolves the wrapper, a template path, a finite union and a direct fetch at mounted sites',
    () => {
      const index = fixture('styles', {
        'src/main.tsx': MAIN,
        'src/api/things.ts': `
          import { api, json } from './client';
          type Role = 'judge' | 'classifier';
          const t = (id: string) => \`/api/v1/things/\${encodeURIComponent(id)}\`;
          export const thingsApi = {
            create: (name: string) => api('/api/v1/things', json('POST', { name })),
            rename: (id: string, name: string) => api(t(id) + '?view=full', json('PATCH', { name })),
            role: (role: Role, body: { model_id: string; protocol?: string }) =>
              api(\`/api/v1/roles/\${role}\`, json('PUT', body)),
            upload: async (file: File) => {
              const form = new FormData();
              form.append('file', file);
              return fetch('/api/v1/things/import', { method: 'POST', body: form });
            },
          };
        `,
        'src/App.tsx': `
          import { thingsApi } from './api/things';
          export default function App() {
            return (
              <div>
                <button onClick={() => thingsApi.create('a')}>Create a thing</button>
                <button onClick={() => thingsApi.rename('x', 'b')}>Rename the thing</button>
                <button onClick={() => thingsApi.role('judge', { model_id: 'm' })}>Save the role</button>
                <input type="file" onChange={(e) => thingsApi.upload(e.target.files![0])} />
              </div>
            );
          }
        `,
      });
      const got = index.calls.map((c) => [c.method, c.path, c.body_keys, c.client, c.via]);
      expect(got).toEqual([
        ['PUT', '/api/v1/roles/classifier', ['model_id'], 'thingsApi.role', 'api'],
        ['PUT', '/api/v1/roles/judge', ['model_id'], 'thingsApi.role', 'api'],
        ['POST', '/api/v1/things', ['name'], 'thingsApi.create', 'api'],
        ['POST', '/api/v1/things/import', 'multipart', 'thingsApi.upload', 'fetch'],
        ['PATCH', '/api/v1/things/{}', ['name'], 'thingsApi.rename', 'api'],
      ]);
      expect(index.unresolved).toEqual([]);
      expect(index.calls[0].chain).toEqual(['src/main.tsx:<module>', 'src/App.tsx:App', 'src/api/things.ts:thingsApi.role']);
    },
    SLOW,
  );

  it(
    'counts nothing from a dead component, an imported-never-rendered one, or an uncalled store action',
    () => {
      const index = fixture('mounted', {
        'src/main.tsx': MAIN,
        'src/api/things.ts': `
          import { api, json } from './client';
          export const thingsApi = {
            used: () => api('/api/v1/used', json('POST')),
            unrendered: () => api('/api/v1/unrendered', json('POST')),
            dead: () => api('/api/v1/dead', json('POST')),
            storeOnly: () => api('/api/v1/store-only', json('POST')),
          };
        `,
        'src/store.ts': `
          import { create } from 'zustand';
          import { thingsApi } from './api/things';
          interface S { go: () => Promise<void>; never: () => Promise<void> }
          export const useThings = create<S>()(() => ({
            go: async () => { await thingsApi.used(); },
            never: async () => { await thingsApi.storeOnly(); },
          }));
        `,
        // Imported by App, never rendered.
        'src/Unrendered.tsx': `
          import { thingsApi } from './api/things';
          export function Unrendered() { return <button onClick={() => thingsApi.unrendered()}>Do it</button>; }
        `,
        // Defined and imported by nothing (TokenizationPreview's case).
        'src/Dead.tsx': `
          import { thingsApi } from './api/things';
          export function Dead() { return <button onClick={() => thingsApi.dead()}>Do it</button>; }
        `,
        'src/App.tsx': `
          import { useThings } from './store';
          import { Unrendered } from './Unrendered';
          export default function App() {
            const go = useThings((s) => s.go);
            return <button onClick={() => void go()}>Go now</button>;
          }
        `,
      });
      expect(index.calls.map((c) => c.path)).toEqual(['/api/v1/used']);
      expect(index.calls[0].chain).toEqual([
        'src/main.tsx:<module>',
        'src/App.tsx:App',
        'src/store.ts:useThings.go',
        'src/api/things.ts:thingsApi.used',
      ]);
      expect(index.unmounted.map((u) => u.path).sort()).toEqual(['/api/v1/dead', '/api/v1/store-only', '/api/v1/unrendered']);
    },
    SLOW,
  );

  it(
    'follows an eager import.meta.glob to its default exports, and body keys to each mounted caller',
    () => {
      const index = fixture('glob', {
        'src/main.tsx': MAIN,
        'src/api/things.ts': `
          import { api, json } from './client';
          export const thingsApi = {
            patch: (id: string, body: { a?: string; b?: string; c?: string }) =>
              api(\`/api/v1/things/\${id}\`, json('PATCH', body)),
          };
        `,
        'src/slots/slot.one.tsx': `
          import { thingsApi } from '../api/things';
          export default { id: 'one', Component: () => <button onClick={() => thingsApi.patch('x', { a: '1' })}>Save a</button> };
        `,
        'src/slots/slot.one.test.tsx': `
          import { thingsApi } from '../api/things';
          export default { id: 'test', Component: () => <button onClick={() => thingsApi.patch('x', { c: '1' })}>Save c</button> };
        `,
        'src/App.tsx': `
          const SLOTS = import.meta.glob(['./slots/slot.*.tsx', '!./**/*.test.tsx'], { eager: true });
          export default function App() {
            return <div>{Object.values(SLOTS).map((m) => String(m))}</div>;
          }
        `,
      });
      expect(index.calls.map((c) => [c.method, c.path, c.body_keys])).toEqual([['PATCH', '/api/v1/things/{}', ['a']]]);
    },
    SLOW,
  );

  it(
    'lists a free-string path and a bare primitive as unresolved',
    () => {
      const index = fixture('free', {
        'src/main.tsx': MAIN,
        'src/App.tsx': `
          import { api } from './api/client';
          export default function App({ url }: { url: string }) {
            const send = () => fetch(url, { method: 'POST' });
            const later = api;
            return <button onClick={() => { void send(); void later; }}>Send it</button>;
          }
        `,
      });
      expect(index.calls).toEqual([]);
      expect(index.unresolved.map((u) => u.reason).sort()).toEqual([
        'the api wrapper is used as a value, not called',
        'the path is not built from literals and parameters (a free string)',
      ]);
    },
    SLOW,
  );
});
