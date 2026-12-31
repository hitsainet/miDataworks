// The probe-type filter every combined list of linear and non-linear probes shows (ENH-019
// addition, operator 2026-12-29): All (default), Linear, Non-linear, each type seen, Unknown.
import { archFilterOptions, type ArchitectureFilterValue } from '@/utils/probeArchitecture';

export function ArchitectureFilter({
  values,
  value,
  onChange,
  testId,
  className = '',
}: {
  /** Every row's architecture (null = not stated), before filtering. */
  values: Array<string | null | undefined>;
  value: ArchitectureFilterValue;
  onChange: (value: ArchitectureFilterValue) => void;
  testId: string;
  className?: string;
}) {
  const options = archFilterOptions(values);
  return (
    // A span, not a label: the filter sits inside other labels (the Labeling probe picker).
    <span className={`text-xs inline-flex items-center gap-1 ${className}`}>
      <span className="text-slate-500 dark:text-slate-400">Probe type</span>
      <select
        aria-label="Probe type"
        data-testid={testId}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-control border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-1.5 py-0.5 text-xs focus-visible:ring-2 focus-visible:ring-indigo-500"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    </span>
  );
}
