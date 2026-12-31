import { describe, expect, it } from 'vitest';
import { formatKickoff, coverageCaption, formatClv, formatOffer, formatOfferPair, formatUnits, leagueTitle, stanceCaption, thesisHeadline, verdictKind } from './format';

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

  it('maps unpublished research labels onto PLAY LEAN PASS', () => {
    expect(verdictKind('Research PLAY · unpublished', 'PLAY')).toBe('PLAY');
    expect(verdictKind('Shadow lean · unpublished', 'PASS', 'test_lean')).toBe('LEAN');
    expect(verdictKind('Research PASS · unpublished', 'PASS')).toBe('PASS');
  });

  it('keeps a one-line thesis and signed CLV', () => {
    expect(thesisHeadline(['critical_matchup_evidence_missing', 'Home is the cleaner side. The price still fails the guard.'])).toBe('critical matchup evidence missing');
    expect(thesisHeadline(['Home is the cleaner side. The price still fails the guard.'])).toBe('Home is the cleaner side.');
    expect(formatClv(0.042)).toBe('+0.042');
    expect(formatClv(-0.01)).toBe('-0.010');
  });

  it('shows both sides of the saved book pair', () => {
    expect(formatOfferPair([
      { selection: 'Home', line: -3.5, odds: -110, bookKey: 'draftkings' },
      { selection: 'Away', line: 3.5, odds: -110, bookKey: 'draftkings' },
    ], { bookKey: 'draftkings' })).toContain('Away +3.5');
  });
});

it('shows the same Eastern date as the slate for games near UTC midnight', () => {
  expect(formatKickoff('2026-12-31T01:30:00Z')).toContain('Dec 30');
  expect(formatKickoff('2026-07-01T04:30:00Z')).toContain('Jul 1');
});
