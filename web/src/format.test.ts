import { describe, expect, it } from 'vitest';
import { coverageCaption, formatOffer, formatOfferPair, formatUnits, leagueTitle, stanceCaption } from './format';

describe('format helpers', () => {
  it('labels the three live leagues', () => {
    expect(leagueTitle('ncaab')).toMatch(/college basketball/i);
    expect(leagueTitle('nfl')).toBe('NFL');
  });

  it('keeps the exact saved offer together', () => {
    expect(formatOffer({ selection: 'Home', line: -3.5, odds: -110, bookKey: 'draftkings' }))
      .toContain('Home -3.5 (-110)');
  });

  it('does not treat a missing scan as a quiet market', () => {
    expect(coverageCaption('not_collected', null)).toMatch(/not a quiet slate/);
  });

  it('keeps research stance unpublished and sizes uncalibrated edges at zero units', () => {
    expect(stanceCaption('PASS', 0)).toMatch(/unpublished/);
    expect(formatUnits(0)).toContain('0.00');
  });

  it('shows both sides of the saved book pair', () => {
    expect(formatOfferPair([
      { selection: 'Home', line: -3.5, odds: -110, bookKey: 'draftkings' },
      { selection: 'Away', line: 3.5, odds: -110, bookKey: 'draftkings' },
    ], { bookKey: 'draftkings' })).toContain('Away +3.5');
  });
});
