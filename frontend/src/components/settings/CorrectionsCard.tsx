// Corrections (027 FR-027.24, ENH-018): every stored artifact computed before a math fix, its fix
// ids and where to compute it again, in the app and through MCP. Read only: a re-run is started
// from the artifact's own screen.
import { useEffect, useState } from 'react';

import { mathFixesApi } from '@/api/mathFixes';
import type { RerunsOut } from '@/types/mathFixes';

const LIMIT = 50;

export function CorrectionsCard() {
  const [data, setData] = useState<RerunsOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);

  useEffect(() => {
    let live = true;
    mathFixesApi
      .reruns(page, LIMIT)
      .then((out) => live && (setData(out), setError(null)))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [page]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.limit)) : 1;
  return (
    <section
      className="rounded-card border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
      aria-labelledby="corrections-title"
      data-testid="corrections-card"
    >
      <h2 id="corrections-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">
        Corrections
      </h2>
      <p className="text-xs mb-3 text-slate-500 dark:text-slate-400">
        Results computed before an ENH-018 math correction. Each still reads as it did; compute it again to get the
        corrected figure. Agents list the same with dataworks_list_math_fix_reruns.
      </p>
      {error && (
        <p role="alert" className="text-xs mb-2 text-red-700 dark:text-red-400">
          The list cannot be read: {error}
        </p>
      )}
      {data && data.total === 0 && (
        <p className="text-xs text-slate-600 dark:text-slate-300" data-testid="corrections-none">
          Nothing to compute again: every stored result uses the corrected methods.
        </p>
      )}
      {data && data.total > 0 && (
        <>
          <p className="text-xs mb-2 text-slate-700 dark:text-slate-300" data-testid="corrections-counts">
            {data.total.toLocaleString('en-US')} result{data.total === 1 ? '' : 's'} to compute again:{' '}
            {Object.entries(data.counts_by_kind)
              .filter(([, n]) => n > 0)
              .map(([kind, n]) => `${kind.replaceAll('_', ' ')} ${n.toLocaleString('en-US')}`)
              .join(', ')}
            .
          </p>
          <ul className="stack-y-2" data-testid="corrections-list">
            {data.items.map((item) => (
              <li
                key={`${item.kind}:${item.id}`}
                className="rounded-control border border-slate-200 px-3 py-2 text-xs dark:border-slate-700"
                data-testid="correction-item"
              >
                <div className="font-medium text-slate-900 dark:text-slate-100">{item.title}</div>
                <div className="text-slate-600 dark:text-slate-300">{item.label}</div>
                <div className="mt-1 text-slate-500 dark:text-slate-400">
                  In the app: {item.action.ui_path} · Agent: <span className="font-mono">{item.action.mcp_tool}</span>
                </div>
              </li>
            ))}
          </ul>
          {pages > 1 && (
            <div className="mt-2 flex items-center gap-2 text-xs">
              <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="underline disabled:opacity-50">
                Previous
              </button>
              <span>
                Page {page} of {pages}
              </span>
              <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} className="underline disabled:opacity-50">
                Next
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
