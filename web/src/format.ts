export function leagueTitle(league: string): string {
  if (league === 'ncaab') return "Men's college basketball";
  if (league === 'nba') return 'NBA';
  if (league === 'nfl') return 'NFL';
  return league.toUpperCase();
}

const kickoffFormatter = new Intl.DateTimeFormat('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'America/New_York',
    timeZoneName: 'short',
  });

export function formatKickoff(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return kickoffFormatter.format(date);
}

export function formatOffer(offer?: { selection?: string; line?: number; odds?: number; bookKey?: string } | null): string {
  if (!offer || offer.line === undefined || offer.odds === undefined) return 'No exact saved offer';
  const line = `${offer.line > 0 ? '+' : ''}${offer.line}`;
  const odds = `${offer.odds > 0 ? '+' : ''}${offer.odds}`;
  return `${offer.selection ?? 'Side'} ${line} (${odds}) · ${offer.bookKey ?? 'book unlisted'}`;
}

export function formatOfferPair(offers: { selection?: string; line?: number; odds?: number; bookKey?: string }[], featured?: { bookKey?: string } | null): string {
  const book = featured?.bookKey;
  const pair = offers.filter((offer) => !book || offer.bookKey === book).slice(0, 2);
  if (pair.length < 2) return formatOffer(pair[0] || featured || null);
  return pair.map((offer) => formatOffer(offer)).join('  ·  ');
}

export function coverageCaption(status: string, at: string | null): string {
  if (status === 'refresh_failed') return 'Market refresh failed. Earlier saved offers stay visible.';
  if (status === 'not_collected' || !at) return 'No saved market scan. This is not a quiet slate.';
  if (status === 'stale') return `Saved scan is stale · ${formatKickoff(at)}`;
  return `Saved scan · ${formatKickoff(at)}`;
}

export function stanceCaption(label?: string, units?: number): string {
  const stance = label || 'PASS';
  return `Research ${stance} · unpublished · ${formatUnits(units)}`;
}

export function formatUnits(units?: number): string {
  if (units == null) return 'sizing unavailable';
  return `${units.toFixed(2)} suggested units`;
}

export function leagueShort(league: string): string {
  if (league === 'ncaab') return 'NCAAB';
  return leagueTitle(league);
}

export function formatSigned(value?: number | null, digits = 1): string {
  if (value == null || Number.isNaN(value)) return '—';
  const text = Math.abs(value).toFixed(digits).replace(/\.0$/, '');
  return `${value > 0 ? '+' : value < 0 ? '-' : ''}${text}`;
}

export function formatOdds(value?: number | null): string {
  if (value == null) return '—';
  return `${value > 0 ? '+' : ''}${value}`;
}

export function formatLine(value?: number | null): string {
  if (value == null) return '—';
  return `${value > 0 ? '+' : ''}${value}`;
}

export function formatClv(value?: number | null): string {
  if (value == null) return 'not recorded';
  return `${value > 0 ? '+' : ''}${value.toFixed(3)}`;
}

export function verdictKind(label?: string, stance?: string, shadow?: string): 'PLAY' | 'LEAN' | 'PASS' {
  const text = `${stance || ''} ${label || ''} ${shadow || ''}`.toUpperCase();
  if (/\bPLAY\b/.test(text)) return 'PLAY';
  if (/\bLEAN\b/.test(text) || shadow === 'test_lean') return 'LEAN';
  return 'PASS';
}

export function readableReason(value?: string | null): string {
  if (!value) return '';
  if (/^[a-z0-9_]+$/.test(value)) return value.replaceAll('_', ' ');
  return value;
}

export function thesisHeadline(parts: (string | undefined | null)[]): string {
  const text = parts.map((part) => readableReason(part)).find((part) => part && part.trim()) || 'No sourced thesis is stored yet.';
  return text.split(/(?<=[.!?])\s/)[0];
}
