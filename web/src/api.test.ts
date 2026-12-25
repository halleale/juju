import { describe, expect, it } from 'vitest';
import { readableError } from './api';

describe('API error contract', () => {
  it('turns a promotion guard into a readable message', () => {
    expect(readableError(JSON.stringify({ ok: false, reason: 'sample_or_metric_guard' }), 409))
      .toMatch(/Promotion blocked/);
  });

  it('keeps a plain-text failure readable', () => {
    expect(readableError('Authentication required.', 401)).toBe('Authentication required.');
  });

  it('explains a rate-limited live odds refresh', () => {
    expect(readableError(JSON.stringify({ detail: 'Refresh is limited to once a minute.' }), 429))
      .toBe('Refresh is limited to once a minute.');
  });
});
