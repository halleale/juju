import {describe,it,expect} from 'vitest';
import {pushSetupError} from './push';
import {readTopics,watchUpdates} from './alerts';
import type {SlateResponse,Game} from './types';

const stamp='2026-12-26T15:00:00Z';
const now=Date.parse(stamp);
const game:Game={decisionKey:'a',eventId:'x',league:'nba',home:'Home',away:'Away',savedAt:stamp,
  kickoff:'2026-12-26T17:00:00Z',offers:[],researchStatus:'sourced',verdictLabel:'Research',
  brief:{web:{kind:'web',observedAt:stamp,sourceUrl:'https://example.org',detail:'Rest update'},move:null}};
const group={league:'nba' as const,title:'NBA',marketSnapshotStatus:'saved',marketSnapshotAt:stamp,
  coverage:{marketSnapshotStatus:'saved',marketSnapshotAt:stamp,marketOnly:0,withVerifiedContext:1,upcomingBriefs:1}};
function slate(row:Game):SlateResponse{
  return {demoFixtures:false,message:'',generatedAt:stamp,recommendationsEnabled:false,leagues:{nba:{...group,games:[row]}}};
}
describe('watchlist alerts',()=>{
  it('preserves legacy opt-ins, explicit mutes and known topics',()=>{
    expect(readTopics(null)).toEqual(['line_move','injury_flip']);
    expect(readTopics('[]')).toEqual([]);
    expect(readTopics('["research","unknown","research"]')).toEqual(['research']);
  });
  it('scopes alerts by league and game and deduplicates saved events',()=>{
    const event={kind:'line_move',league:'nba',eventId:'x',detail:'Moved',savedAt:'2026-12-26T14:45:00Z'};
    const updates=watchUpdates([event,event,{...event,league:'nfl'}],slate(game),['nba:x'],now);
    expect(updates.map(e=>e.detail)).toEqual(['Rest update','Moved']);
    expect(watchUpdates([event],slate(game),[],now)).toEqual([]);
  });
  it('excludes stale reports, samples and games after kickoff',()=>{
    for(const row of [game,{...game,sample:true},{...game,webResearch:{state:'stale'}}]){
      expect(watchUpdates([],slate(row),['nba:x'],row===game?Date.parse(game.kickoff):now)).toEqual([]);
    }
  });
});

describe('notification setup feedback',()=>{
  it('directs signed-out users to sign in',()=>{
    expect(pushSetupError(Object.assign(new Error(),{status:401}))).toMatch(/Sign in/);
  });
  it('distinguishes denied access from temporary failures',()=>{
    expect(pushSetupError({status:403})).toMatch(/account/);
    expect(pushSetupError({status:503})).toMatch(/Reload/);
    expect(pushSetupError(new TypeError('fetch failed'))).toMatch(/Reload/);
  });
});
