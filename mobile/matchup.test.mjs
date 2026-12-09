import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {teamIdentity,friendlyContext} from './matchup.ts';

test('team marks stay in the sample pack unless an approved HTTPS host is configured',()=>{
  assert.deepEqual(teamIdentity('New York Knicks',false),{initials:'NYK',uri:null});
  assert.equal(teamIdentity('New York Knicks',true).uri,'/team-marks/new-york-knicks.png');
  assert.equal(teamIdentity('An Unmapped Team',true).uri,null);
  assert.equal(teamIdentity('Duke Blue Devils',false,'https://assets.example.org/').uri,'https://assets.example.org/team-marks/duke-blue-devils.png');
  assert.equal(teamIdentity('Duke Blue Devils',false,'https://user:secret@assets.example.org/').uri,null);
});

test('rest note states the schedule difference without selling it as an edge',()=>{
  assert.equal(friendlyContext('Rest and schedule','Boston Celtics: 47h since previous start. New York Knicks: 23h. Based on game starts, not time off court.'),
    'Boston Celtics had about a day more between games than New York Knicks.');
  assert.equal(friendlyContext('Rest and schedule','A: 24h since previous start. B: 26h.'),'Both teams have a similar turnaround between games.');
  assert.equal(friendlyContext('Player availability','Player listed Out.'),'Player listed Out.');
});
