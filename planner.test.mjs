import {test} from 'node:test'
import assert from 'node:assert/strict'
import {plan,estimate,gramsPerMeter} from './web/planner.mjs'
const a={id:1,material:'PLA',grams:608,price:8000,diameter:1.75,density:1.24}
const b={...a,id:2,grams:295}
const opts={count:7,need:125,reserve:45,unit:'g'}
test('whole copies stay on a single reel and preserve the reserve',()=>{
  const result=plan([b,a],opts)
  assert.deepEqual(result,{allocations:[{id:1,quantity:4,used:500,left:108},
    {id:2,quantity:2,used:250,left:45}],remaining:1,cents:6000})
  assert.equal(plan([a,b],{...opts,count:3}).allocations.length,1)
  assert.equal(plan([{...a,grams:169},{...b,grams:169}],opts).remaining,7)
})
test('metres use density and diameter, rounded up to whole grams per copy',()=>{
  assert.equal(gramsPerMeter(a).toFixed(3),'2.983')
  assert.deepEqual(estimate(a,{...opts,unit:'m',need:10}),{grams:30,copies:18})
  assert.equal(estimate({...a,density:null},{...opts,unit:'m'}),null)
})
test('invalid input and incompatible reels are rejected',()=>{
  for(const entry of [a,{...b,material:'ABS'},{...b,diameter:2.85}]) assert.ok(plan([a,entry],opts).error)
  for(const params of [{count:1.2},{need:0},{reserve:-1}]) assert.ok(plan([a],{...opts,...params}).error)
})
