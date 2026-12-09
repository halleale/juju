/** Plot only saved, timestamped observations. Never interpolate unseen quotes. */
export type LineTick={line:number;odds:number;at:string};
export function savedTrend(history:LineTick[],cutoff:number){
  const byTime=new Map<number,LineTick|null>();
  for(const row of history){
    const at=Date.parse(row.at);
    if(!Number.isFinite(at)||!Number.isFinite(cutoff)||at>cutoff||!Number.isFinite(row.line)||
       !Number.isInteger(row.odds)||Math.abs(row.odds)<100)continue;
    const other=byTime.get(at);
    if(other===null||other&&(other.line!==row.line||other.odds!==row.odds))byTime.set(at,null);
    else byTime.set(at,row);
  }
  const rows=[...byTime].filter((e):e is [number,LineTick]=>e[1]!==null).sort((a,b)=>a[0]-b[0]);
  if(rows.length<2)return null;
  const first=rows[0][0],last=rows[rows.length-1][0];
  const min=Math.min(...rows.map(([,r])=>r.line)),max=Math.max(...rows.map(([,r])=>r.line));
  return {min,max,rows:rows.map(([at,row])=>({...row,x:(at-first)/(last-first),y:min===max?.5:(max-row.line)/(max-min)}))};
}
