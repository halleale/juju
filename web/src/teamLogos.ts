import type { League } from './types';

// Exact provider names only. Unknown schools use a neutral fallback, never a guessed logo.
// Optional VITE_TEAM_LOGO_BASE may point to an authorized catalog using these paths.
const NFL: Record<string,string> = {
  'Arizona Cardinals':'ari','Atlanta Falcons':'atl','Baltimore Ravens':'bal','Buffalo Bills':'buf',
  'Carolina Panthers':'car','Chicago Bears':'chi','Cincinnati Bengals':'cin','Cleveland Browns':'cle',
  'Dallas Cowboys':'dal','Denver Broncos':'den','Detroit Lions':'det','Green Bay Packers':'gb',
  'Houston Texans':'hou','Indianapolis Colts':'ind','Jacksonville Jaguars':'jax','Kansas City Chiefs':'kc',
  'Las Vegas Raiders':'lv','Los Angeles Chargers':'lac','Los Angeles Rams':'lar','Miami Dolphins':'mia',
  'Minnesota Vikings':'min','New England Patriots':'ne','New Orleans Saints':'no','New York Giants':'nyg',
  'New York Jets':'nyj','Philadelphia Eagles':'phi','Pittsburgh Steelers':'pit','San Francisco 49ers':'sf',
  'Seattle Seahawks':'sea','Tampa Bay Buccaneers':'tb','Tennessee Titans':'ten','Washington Commanders':'wsh',
};
const NBA: Record<string,string> = {
  'Atlanta Hawks':'atl','Boston Celtics':'bos','Brooklyn Nets':'bkn','Charlotte Hornets':'cha',
  'Chicago Bulls':'chi','Cleveland Cavaliers':'cle','Dallas Mavericks':'dal','Denver Nuggets':'den',
  'Detroit Pistons':'det','Golden State Warriors':'gs','Houston Rockets':'hou','Indiana Pacers':'ind',
  'LA Clippers':'lac','Los Angeles Clippers':'lac','Los Angeles Lakers':'lal','Memphis Grizzlies':'mem',
  'Miami Heat':'mia','Milwaukee Bucks':'mil','Minnesota Timberwolves':'min','New Orleans Pelicans':'no',
  'New York Knicks':'ny','Oklahoma City Thunder':'okc','Orlando Magic':'orl','Philadelphia 76ers':'phi',
  'Phoenix Suns':'phx','Portland Trail Blazers':'por','Sacramento Kings':'sac','San Antonio Spurs':'sa',
  'Toronto Raptors':'tor','Utah Jazz':'utah','Washington Wizards':'wsh',
};
const NCAAB: Record<string,string> = {
  'Duke Blue Devils':'150','North Carolina Tar Heels':'153','Kansas Jayhawks':'2305','Kentucky Wildcats':'96',
  'UConn Huskies':'41','Connecticut Huskies':'41','Gonzaga Bulldogs':'2250','Purdue Boilermakers':'2509',
  'Houston Cougars':'248','Arizona Wildcats':'12','UCLA Bruins':'26','Michigan Wolverines':'130',
  'Michigan State Spartans':'127','Ohio State Buckeyes':'194','Indiana Hoosiers':'84','Illinois Fighting Illini':'356',
  'Wisconsin Badgers':'275','Iowa Hawkeyes':'2294','Iowa State Cyclones':'66','Marquette Golden Eagles':'269',
  'Creighton Bluejays':'156','Villanova Wildcats':'222','St. John\'s Red Storm':'2599','Georgetown Hoyas':'46',
  'Xavier Musketeers':'2752','Cincinnati Bearcats':'2132','Louisville Cardinals':'97','Syracuse Orange':'183',
  'Virginia Cavaliers':'258','Virginia Tech Hokies':'259','Clemson Tigers':'228','Florida State Seminoles':'52',
  'Miami Hurricanes':'2390','NC State Wolfpack':'152','Notre Dame Fighting Irish':'87','Baylor Bears':'239',
  'Texas Longhorns':'251','Texas Tech Red Raiders':'2641','TCU Horned Frogs':'2628','Oklahoma Sooners':'201',
  'Oklahoma State Cowboys':'197','Alabama Crimson Tide':'333','Auburn Tigers':'2','Arkansas Razorbacks':'8',
  'Florida Gators':'57','Tennessee Volunteers':'2633','LSU Tigers':'99','Texas A&M Aggies':'245',
  'Georgia Bulldogs':'61','South Carolina Gamecocks':'2579','Missouri Tigers':'142','Mississippi State Bulldogs':'344',
  'Ole Miss Rebels':'145','Vanderbilt Commodores':'238','San Diego State Aztecs':'21','New Mexico Lobos':'167',
  'Utah State Aggies':'328','Colorado Buffaloes':'38','Colorado State Rams':'36','Boise State Broncos':'68',
  'BYU Cougars':'252','Saint Mary\'s Gaels':'2608','Dayton Flyers':'2168','VCU Rams':'2670',
};
const CATALOG: Record<League,Record<string,string>> = {nfl:NFL,nba:NBA,ncaab:NCAAB};
export function teamLogo(league: League | undefined, name: string, base = import.meta.env.VITE_TEAM_LOGO_BASE || 'https://a.espncdn.com/i/teamlogos'): {url: string; code: string} | null {
  if (!league || base === 'disabled') return null;
  const code = CATALOG[league]?.[name];
  if (!code || !/^(https:\/\/|\/)[^\s]*$/.test(base)) return null;
  return {url:`${base.replace(/\/$/,'')}/${league==='ncaab'?'ncaa':league}/500/${code}.png`,code};
}
