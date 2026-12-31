// 026 FR-026.42 (FTASKS 12.7): the setting picker offers a J-Lens profile active in miServer, by id.
import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import type { SteeringSetting } from '@/types/generation';

import { SteeringSettingPicker } from './SteeringSettingPicker';

function Harness({ seen }: { seen: SteeringSetting[] }) {
  const [value, setValue] = useState<SteeringSetting>({ kind: 'none' });
  return (
    <SteeringSettingPicker
      label="Generator"
      value={value}
      onChange={(s) => {
        seen.push(s);
        setValue(s);
      }}
    />
  );
}

describe('steering setting picker: the jlens kind', () => {
  it('chooses a J-Lens profile and sends its id', () => {
    const seen: SteeringSetting[] = [];
    render(<Harness seen={seen} />);
    fireEvent.change(screen.getByLabelText('Generator steering'), { target: { value: 'jlens' } });
    fireEvent.change(screen.getByLabelText('Generator J-Lens profile id'), { target: { value: 'jp_0123456789ab' } });
    expect(seen.at(-1)).toEqual({ kind: 'jlens', profile_id: 'jp_0123456789ab' });
    expect(screen.getByRole('option', { name: 'J-Lens profile (active in miServer)' })).toBeInTheDocument();
  });
});
