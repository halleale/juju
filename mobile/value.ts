import {impliedProbability} from './odds.ts';
export type Reference={name:string;line:number;forOdds:number;againstOdds:number};
export const minimumSources=2, minimumDemoEdge=.01;
export function decimal(american:number){
  impliedProbability(american);
  return 1+(american>0?american/100:100/-american);
}
export function estimateValue(line:number,price:number,references:Reference[]){
  // Only half-point spreads; this model does not factor push probability.
  if(!Number.isFinite(line)||Math.abs(line%1)!==.5)return null;
  const sources=[...new Map(references
    .filter(r=>r.line===line&&r.name.trim()&&[r.forOdds,r.againstOdds].every(o=>Number.isInteger(o)&&Math.abs(o)>=100))
    .map(r=>[r.name,r])).values()];
  if(sources.length<minimumSources)return null;
  const fair=sources.map(r=>{
    const p=impliedProbability(r.forOdds), q=impliedProbability(r.againstOdds);
    return p/(p+q);
  }).sort((a,b)=>a-b);
  const mid=Math.floor(fair.length/2);
  const probability=fair.length%2?fair[mid]:(fair[mid-1]+fair[mid])/2;
  const gross=decimal(price), breakEven=1/gross;
  return {probability,breakEven,ev:probability*gross-1,low:fair[0]*gross-1,high:fair[fair.length-1]*gross-1,sources};
}
