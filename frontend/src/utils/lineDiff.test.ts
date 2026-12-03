import { describe, expect, it } from 'vitest';

import { lineDiff } from './lineDiff';

describe('lineDiff', () => {
  it('is empty when the lines are the same', () => {
    expect(lineDiff('a\nb\n', 'a\nb', 'v1', 'draft')).toBe('');
  });
  it('marks removed and added lines and keeps the rest', () => {
    expect(lineDiff('a\nb\nc', 'a\nB\nc\nd', 'version 1', 'this draft')).toBe(
      ['--- version 1', '+++ this draft', ' a', '-b', '+B', ' c', '+d'].join('\n') + '\n',
    );
  });
});
