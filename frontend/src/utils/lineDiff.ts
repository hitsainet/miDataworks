// A line difference for the code-rule save review (ENH-014 FR-PW2.3): the stored source against the
// draft, every line kept, prefixed ' ', '-' or '+' (components/approvals/CodeRuleCard.tsx DiffView
// draws it). Longest common subsequence over lines; the sources are small (a code rule).

/** '' when the two texts have the same lines; otherwise a header pair and every line. */
export function lineDiff(before: string, after: string, beforeLabel: string, afterLabel: string): string {
  const a = before.replace(/\n$/, '').split('\n');
  const b = after.replace(/\n$/, '').split('\n');
  const n = a.length;
  const m = b.length;
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: string[] = [];
  let i = 0;
  let j = 0;
  let changed = false;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) {
      out.push(` ${a[i]}`);
      i++;
      j++;
    } else if (i < n && (j === m || lcs[i + 1][j] >= lcs[i][j + 1])) {
      out.push(`-${a[i]}`);
      i++;
      changed = true;
    } else {
      out.push(`+${b[j]}`);
      j++;
      changed = true;
    }
  }
  return changed ? [`--- ${beforeLabel}`, `+++ ${afterLabel}`, ...out].join('\n') + '\n' : '';
}
