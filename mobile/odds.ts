export type Quote = {book: string; points: number | null; american: number};
export function impliedProbability(american: number) {
  if (!Number.isFinite(american) || Math.abs(american) < 100) throw new RangeError('Invalid American odds');
  return american < 0 ? -american / (100 - american) : 100 / (american + 100);
}
export function compareAtLine(quotes: Quote[], points: number | null) {
  return quotes.filter(q => q.points === points).sort((a,b) => impliedProbability(a.american) - impliedProbability(b.american));
}
export function oddsLabel(n: number) { return n > 0 ? '+' + n : String(n); }
