// Types for ui-call-index.mjs (the generator is plain ESM so CI runs it with Node alone).
export interface IndexCall {
  method: string;
  path: string;
  body_keys: string[] | 'unresolved' | 'multipart';
  site: string;
  client: string;
  via: 'api' | 'fetch';
  callers: string[];
  chain: string[];
}
export interface UiCallIndex {
  format: string;
  generator: string;
  entry: string;
  wrapper: string;
  counts: Record<string, number>;
  calls: IndexCall[];
  unresolved: { site: string; client: string; reason: string; via?: string }[];
  unmounted: { method: string; path: string; site: string; client: string }[];
  sockets: { event: string | null; site: string; client: string }[];
}
export const FRONTEND: string;
export const INDEX_PATH: string;
export const ENTRY: string;
export const WRAPPER_FILE: string;
export function buildIndex(options?: { rootDir?: string; files?: Record<string, string> }): UiCallIndex;
export function serialise(index: UiCallIndex): string;
