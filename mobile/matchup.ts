const previewTeams=new Set(['minnesota-vikings','new-england-patriots','boston-celtics','new-york-knicks','duke-blue-devils','kansas-jayhawks']);
const known:Record<string,string>={'minnesota-vikings':'MIN','new-england-patriots':'NE','boston-celtics':'BOS','new-york-knicks':'NYK','duke-blue-devils':'DUKE','kansas-jayhawks':'KU'};
const slug=(team:string)=>team.normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
export function teamIdentity(team:string,preview:boolean,approvedOrigin?:string){
  const key=slug(team);
  const initials=Object.hasOwn(known,key)?known[key]:key.split('-').filter(Boolean).slice(0,3).map(p=>p[0].toUpperCase()).join('')||'—';
  if(!key||key.length>110)return {initials,uri:null};
  if(preview)return {initials,uri:previewTeams.has(key)?`/team-marks/${key}.png`:null};
  if(approvedOrigin){
    try{
      const u=new URL(approvedOrigin);
      if(u.protocol==='https:'&&!u.username&&!u.password&&u.pathname==='/'&&!u.search&&!u.hash)
        return {initials,uri:new URL(`/team-marks/${key}.png`,u.origin).href};
    }catch{/* initials remain visible */}
  }
  return {initials,uri:null};
}

export function friendlyContext(title:string,detail:string){
  if(title!=='Rest and schedule')return detail;
  const rest=detail.match(/^(.+?): ([0-9.]+)h since previous start\. (.+?): ([0-9.]+)h\./);
  if(!rest)return detail;
  const a=Number(rest[2]), b=Number(rest[4]);
  if(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b<0)return detail;
  const delta=Math.abs(a-b);
  if(delta<8)return 'Both teams have a similar turnaround between games.';
  const rested=a>b?rest[1]:rest[3], other=a>b?rest[3]:rest[1];
  if(delta>=20&&delta<36)return `${rested} had about a day more between games than ${other}.`;
  if(delta>=36)return `${rested} had about ${Math.round(delta/24)} days more between games than ${other}.`;
  return `${other} has the shorter turnaround between games.`;
}
