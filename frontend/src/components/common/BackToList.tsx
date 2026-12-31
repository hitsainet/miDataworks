// The way back from a detail that stands in for its list (operator, 2026-10-31 for detector sets and
// operators; 2026-12-29 for the version a dataset card opens, which had none). One look everywhere:
// a small ghost button with a left arrow, first and top left, under the screen's header.
// backToList.test.tsx renders every such detail and checks its label and where it leads.
import { ArrowLeft } from 'lucide-react';
import type { ReactNode } from 'react';

import { Button } from './Button';

export function BackToList({ label, onBack }: { label: string; onBack: () => void }): ReactNode {
  return (
    <Button variant="ghost" size="sm" leftIcon={<ArrowLeft size={14} />} onClick={onBack} data-testid="back-to-list">
      {label}
    </Button>
  );
}
