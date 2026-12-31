// Feature 026 (FR-026.37, .38): the J-Lens sets screen: build a fitting corpus, check its overlap
// with evaluation sets, and the shelf of every version carrying a J-Lens mark, with the optional send
// of a published fitting corpus to miWorkbench (refused by name when no miWorkbench is configured).
import { useEffect } from 'react';

import { PageHead } from '@/components/layout/PageHead';
import type { PanelDef } from '@/config/panels';
import { useJlensSetsStore } from '@/stores/jlensSetsStore';

import { FitCorpusCard } from './FitCorpusCard';
import { MinimalPairsCard } from './MinimalPairsCard';
import { OverlapCard } from './OverlapCard';
import { secondary } from './styles';
import { WatchlistCalibrationCard } from './WatchlistCalibrationCard';
import { AnnotationCard } from './AnnotationCard';

export function JlensSetsPanel({ panel }: { panel: PanelDef }) {
  const sets = useJlensSetsStore((s) => s.sets);
  const sent = useJlensSetsStore((s) => s.sent);
  const refusal = useJlensSetsStore((s) => s.refusal);
  const loadSets = useJlensSetsStore((s) => s.loadSets);
  const send = useJlensSetsStore((s) => s.send);
  useEffect(() => {
    void loadSets();
  }, [loadSets]);
  return (
    <>
      <PageHead help="jlens-sets" title={panel.title} subtitle={panel.subtitle} />
      {refusal && (
        <div role="alert" data-testid="jlens-refusal" className="mb-4 rounded-card border border-red-300 dark:border-red-500/40 bg-red-50 dark:bg-red-500/10 px-4 py-2 text-sm">
          <span className="font-mono">{refusal.code}</span>: {refusal.message}
        </div>
      )}
      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <FitCorpusCard />
        <OverlapCard />
        <MinimalPairsCard />
        <WatchlistCalibrationCard />
        <AnnotationCard />
      </div>
      <section className="stack-y-2" data-testid="jlens-shelf">
        <h2 className="text-base font-semibold">Sets</h2>
        {sets.length === 0 ? (
          <p className="text-sm text-slate-500 dark:text-slate-400">No J-Lens sets yet. Build a fitting corpus above, or declare a set in a recipe.</p>
        ) : (
          <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-slate-500 dark:text-slate-400">
              <tr><th className="py-1 pr-2">Version</th><th className="py-1 pr-2">Kind</th><th className="py-1 pr-2">Model</th><th className="py-1 pr-2">Splits</th><th className="py-1 pr-2">Sensitivity</th><th className="py-1" /></tr>
            </thead>
            <tbody>
              {sets.map((s) => (
                <tr key={s.version_id} data-testid={`jlens-set-${s.version_id}`} className="border-t border-slate-200 dark:border-slate-700">
                  <td className="py-1 pr-2 font-mono text-xs">{s.version_id} (v{s.number})</td>
                  <td className="py-1 pr-2">{s.set_kind.replace(/_/g, ' ')}</td>
                  <td className="py-1 pr-2">{s.model_id}</td>
                  <td className="py-1 pr-2">{s.splits.join(', ')}</td>
                  <td className="py-1 pr-2">{(s.sensitivity ?? 'not declared').replace(/_/g, ' ')}</td>
                  <td className="py-1">
                    {s.set_kind === 'fit_corpus' && (
                      sent[s.version_id] ? (
                        <span className="text-xs text-green-700 dark:text-green-300">Sent to miWorkbench</span>
                      ) : (
                        <button type="button" className={secondary} onClick={() => void send(s.version_id)}>
                          Send to miWorkbench
                        </button>
                      )
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
    </>
  );
}
