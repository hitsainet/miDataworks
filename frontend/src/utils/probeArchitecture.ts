// A probe's head architecture and the filter every combined list of linear and non-linear probes
// takes (ENH-019 addition, operator request 2026-12-29). The same rules as the backend's
// services/probe_architecture.py, so the screen and an agent's `architecture` filter agree:
//   all (default) · linear · nonlinear (any KNOWN type but linear) · unknown (not stated) · one type.
// A sibling that predates the field sends no architecture: that is "unknown", never a guessed linear.

export type ArchitectureFilterValue = string;

export const ARCH_ALL = 'all';
export const ARCH_LINEAR = 'linear';
export const ARCH_NONLINEAR = 'nonlinear';
export const ARCH_UNKNOWN = 'unknown';
/** The types the suite names today, in the order the filter offers them. */
const KNOWN_ORDER = ['mlp', 'barrier_mlp'];
const NAMES: Record<string, string> = { linear: 'Linear', mlp: 'MLP', barrier_mlp: 'Barrier MLP' };

/** A stated architecture, or null when none is stated. */
export function archOf(value: string | null | undefined): string | null {
  const name = typeof value === 'string' ? value.trim().toLowerCase() : '';
  return name && name !== ARCH_UNKNOWN ? name : null;
}

/** The type as a person reads it: "Linear", "MLP", "Barrier MLP", "Unknown". */
export function archLabel(value: string | null | undefined): string {
  const a = archOf(value);
  if (a === null) return 'Unknown';
  return NAMES[a] ?? a.split('_').map((w) => (w.length <= 3 ? w.toUpperCase() : w[0].toUpperCase() + w.slice(1))).join(' ');
}

/** The head, inside a sentence: "linear head", "MLP head", "head type not stated". */
export function archPhrase(value: string | null | undefined): string {
  const a = archOf(value);
  if (a === null) return 'head type not stated';
  return `${a === ARCH_LINEAR ? 'linear' : archLabel(a)} head`;
}

export function matchesArch(value: string | null | undefined, filter: ArchitectureFilterValue): boolean {
  const a = archOf(value);
  if (filter === ARCH_ALL) return true;
  if (filter === ARCH_UNKNOWN) return a === null;
  if (filter === ARCH_NONLINEAR) return a !== null && a !== ARCH_LINEAR;
  return a === filter;
}

/** All, Linear, Non-linear, then each non-linear type the list carries, then Unknown when any row
 *  states none. */
export function archFilterOptions(values: Array<string | null | undefined>): Array<{ value: string; label: string }> {
  const seen = new Set(values.map(archOf));
  const types = [...seen].filter((a): a is string => a !== null && a !== ARCH_LINEAR);
  types.sort((x, y) => {
    const ix = KNOWN_ORDER.indexOf(x);
    const iy = KNOWN_ORDER.indexOf(y);
    return (ix < 0 ? 99 : ix) - (iy < 0 ? 99 : iy) || x.localeCompare(y);
  });
  return [
    { value: ARCH_ALL, label: 'All' },
    { value: ARCH_LINEAR, label: 'Linear' },
    { value: ARCH_NONLINEAR, label: 'Non-linear' },
    ...types.map((t) => ({ value: t, label: archLabel(t) })),
    ...(seen.has(null) ? [{ value: ARCH_UNKNOWN, label: 'Unknown' }] : []),
  ];
}
