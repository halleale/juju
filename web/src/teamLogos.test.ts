import { test, expect } from 'vitest';
import { teamLogo } from './teamLogos';
test('uses exact league and team mapping, with safe unknown fallback',()=>{
  expect(teamLogo('nfl','Baltimore Ravens')?.url).toContain('/nfl/500/bal.png');
  expect(teamLogo('nba','Los Angeles Clippers')?.url).toContain('/nba/500/lac.png');
  expect(teamLogo('ncaab','Duke Blue Devils')?.url).toContain('/ncaa/500/150.png');
  expect(teamLogo('nba','Baltimore Ravens')).toBeNull();
  expect(teamLogo('ncaab','Unknown Tigers')).toBeNull();
  expect(teamLogo('nfl','Baltimore Ravens','disabled')).toBeNull();
  expect(teamLogo('nfl','Baltimore Ravens','/assets/logos')?.url).toBe('/assets/logos/nfl/500/bal.png');
});
