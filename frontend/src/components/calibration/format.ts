// One formatter per figure kind (FTID 006 section 11): three decimals, tabular figures, every number
// with its sample. verdictText is the ONE source of the verdict pill's words (FTID 006 section 6).
import type { CalibrationGate, CalibrationStatus, GateRule, Verdict, VerdictOut } from '@/types/calibration';

export const fmt3 = (x: number) => x.toFixed(3);
export const fmtInt = (n: number) => n.toLocaleString('en-US');
export const fmtPct = (x: number) => `${(x * 100).toFixed(1)}%`;

export function formatInterval(i: { value: number; ci_low: number; ci_high: number }): string {
  return `${fmt3(i.value)} [${fmt3(i.ci_low)}, ${fmt3(i.ci_high)}]`;
}

const RULE_TEXT: Record<GateRule, (compared: string, threshold: string, met: boolean) => string> = {
  held_out_rater: (c, t, met) => `${met ? 'level with' : 'below'} held-out rater (${c} ${met ? '≥' : '<'} ${t})`,
  paired_rater: (c, t, met) => `paired difference with the held-out rater, lower bound ${c} ${met ? '≥' : '<'} ${t}`,
  operator_target: (c, t, met) => `CI lower bound ${c} ${met ? '≥' : '<'} ${t} (operator target)`,
  default_c3: (c, t, met) => `CI lower bound ${c} ${met ? '≥' : '<'} ${t} (default)`,
};

export function verdictText(v: Pick<VerdictOut, 'verdict' | 'rule' | 'numbers'>): string {
  if (v.verdict === 'invalid') return 'Invalid · a sanity check failed';
  if (v.verdict === 'insufficient') {
    // FR-027.11 amendment (operator, 2026-12-18): the paired rater rule decides only from 30 rows
    if (v.numbers.too_few_rows === true)
      return `Insufficient · too few rows for the paired rater rule (${String(v.numbers.n)} < ${String(v.numbers.min_rows)})`;
    return 'Insufficient · AUROC needs both human classes';
  }
  const compared = typeof v.numbers.compared === 'number' ? fmt3(v.numbers.compared) : '?';
  const t = v.numbers.threshold;
  const threshold = typeof t === 'number' ? (v.rule === 'default_c3' ? t.toFixed(2) : fmt3(t)) : '?';
  const met = v.verdict === 'passes';
  const head = met ? 'Passes' : 'Fails';
  return v.rule ? `${head} · ${RULE_TEXT[v.rule](compared, threshold, met)}` : head;
}

export const VERDICT_TONE: Record<Verdict, string> = {
  passes: 'border-green-300 dark:border-green-500/40 bg-green-50 dark:bg-green-500/10 text-green-800 dark:text-green-300',
  fails: 'border-amber-300 dark:border-amber-500/40 bg-amber-50 dark:bg-amber-500/10 text-amber-800 dark:text-amber-300',
  invalid: 'border-red-300 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 text-red-800 dark:text-red-300',
  insufficient: 'border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300',
};

/** 027 E1: what a record computed before ENH-018 carries in place of a calibration gate. */
export const COMPUTED_BEFORE =
  'Computed before ENH-018 fix DW-027-F01, DW-027-N01, DW-027-F09: no calibration gate was measured. Compute it again in Calibration.';

/** 027 FR-027.10: the calibration gate in one line; the bars are provisional (to be measured). */
export function calibrationGateText(gate: CalibrationGate | null | undefined): string {
  if (!gate) return 'Calibration gate: not recorded.';
  if (gate.verdict === 'not_computed') return `Calibration gate not computed: ${gate.reason ?? 'no figures'}.`;
  const head = gate.verdict === 'passes' ? 'Calibration gate passed' : 'Calibration gate failed';
  const parts = [`ECE ${gate.ece === null ? '?' : fmt3(gate.ece)} over ${gate.ece_bins} bins (bar ${gate.bars.ece_max.toFixed(2)})`];
  const p = gate.kept_positive_precision;
  if (p) parts.push(`kept-positive precision ${fmt3(p.value)} [${fmt3(p.ci_low)}, ${fmt3(p.ci_high)}] · ${fmtInt(p.n)} rows (bar ${gate.bars.kept_precision_min.toFixed(2)} on the lower bound)`);
  return `${head}: ${parts.join(', ')}; provisional bars.${gate.reason && gate.verdict === 'fails' ? ` ${gate.reason}.` : ''}`;
}

/** The Label-step callout's reading of a status (005 FR-005.50 against 006 FR-006.20). Gate 2 is
 * the RANKING gate (AUROC, 027 FR-027.8): a pass says the labeler orders rows like people do, not
 * that its scores are calibrated probabilities. */
export function statusWords(status: CalibrationStatus | undefined): { tone: 'pass' | 'fail' | 'none'; text: string } {
  if (!status || status.status === 'none_recorded' || !status.verdict) {
    return { tone: 'none', text: 'No ranking gate yet: no calibration record exists for this labeler and question.' };
  }
  const tail = status.method_version ? ` ${calibrationGateText(status.calibration_gate)}` : ` ${COMPUTED_BEFORE}`;
  if (status.verdict === 'passes')
    return { tone: 'pass', text: `Ranking gate passed: this labeler and question pass the ranking gate (AUROC) against human labels.${tail}` };
  if (status.verdict === 'fails')
    return { tone: 'fail', text: `Ranking gate failed: this labeler and question fail the ranking gate (AUROC) against human labels.${tail}` };
  return { tone: 'fail', text: `Ranking gate ${status.verdict}: the latest record is ${status.verdict}, which blocks a public push. Open Calibration to see why.` };
}
