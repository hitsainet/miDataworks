import type { FitBand } from '@/types/jlens';

/** Where a fitting corpus's character band came from, in words (FR-026.11, R6). */
export function bandSourceWords(band: FitBand): string {
  const basis = band.band_basis;
  if (basis.source === 'miworkbench_fit_default') {
    return `The recipe's own fit default (${basis.reference ?? 'miWorkbench'})${
      basis.upstream_max_chars ? `; the reference fitter caps text at ${basis.upstream_max_chars.toLocaleString('en-US')} characters` : ''
    }.`;
  }
  if (basis.source === 'miworkbench_measurement') {
    return `Measured by miWorkbench for this model (band ${basis.reference ?? '?'}${
      basis.tokenizer_revision ? `, tokenizer revision ${basis.tokenizer_revision}` : ''
    }).`;
  }
  const why = band.miworkbench_read === 'not_configured'
    ? 'no miWorkbench is configured'
    : band.miworkbench_read === 'route_not_served'
      ? 'miWorkbench does not serve measured bands yet'
      : band.miworkbench_read === 'unreachable'
        ? 'miWorkbench did not answer'
        : 'miWorkbench served none';
  return `Entered by the operator (${basis.reference ?? 'no reference'}: ${basis.reason}); ${why}.`;
}
