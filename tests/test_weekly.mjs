import {test} from 'node:test';
import assert from 'node:assert/strict';
import {budget, traffic, election, ballots, life} from '../reading/web/lab.js';

test('distinguish net saving from discretionary time and account for maintenance',()=>{
  assert.deepEqual(budget(10,40,5,45,480,20),{gross:350,net:305,owned:61,weeks:480/305});
  assert.equal(budget(1,1,2,0,0,100).weeks,null);
  assert.equal(budget(1,5,5,0,480,80).owned,0);
});
test('road network agrees with the segment costs for every quota',()=>{
  const list=Array.from({length:31},(_,i)=>traffic(100*i));
  for(const {load,mean} of list)assert.equal(mean,(2*load*load/100+2*(3000-load)*40)/3000);
  assert.equal(list[0].mean,55);
  assert.equal(list[30].mean,60);
  assert.equal(list[10].mean,Math.min(...list.map(x=>x.mean)));
  assert.equal(list[10].normal,60);
});
test('agenda determines the winner despite fixed votes',()=>{
  for(const last of ballots[0])assert.equal(election(last)[1].winner,last);
});
test('the pattern moves once every four generations',()=>{
  for(let i=0;i<=8;i++)assert.deepEqual(life(i*4,false),life(0,false).map(k=>k+i*14));
  assert.deepEqual(life(4,true),[]);
});
