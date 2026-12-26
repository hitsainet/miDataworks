// Train D4 (D4-Q2): says so when this tab runs an older build than the one served, and reloads on
// request. Drawn above every screen; nothing when the tab is current.
import { RefreshCw } from 'lucide-react';

import { Button } from '@/components/common/Button';
import { useNewVersion } from '@/hooks/useNewVersion';

export function NewVersionBanner({ reload = () => window.location.reload() }: { reload?: () => void } = {}) {
  const newer = useNewVersion();
  if (!newer) return null;
  return (
    <div role="status" data-testid="new-version-banner" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-card border border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/60 px-4 py-2 text-sm">
      <span>
        A newer version of miDataworks is available. This tab is running an older one; reload it to use the new version.
      </span>
      <Button size="sm" variant="secondary" leftIcon={<RefreshCw className="w-3.5 h-3.5" />} onClick={reload}>
        Reload
      </Button>
    </div>
  );
}
