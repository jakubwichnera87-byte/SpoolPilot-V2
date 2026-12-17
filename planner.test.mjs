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

import {refill} from './web/planner.mjs'
test('AMS forecast keeps a separate pooled reserve and counts a reel only once',()=>{
  const active={...a,grams:40,slot:'A1',color:'#aabbcc',subtype:'Matte'}
  const spare={...active,id:4,grams:53.25,color:'#abbacd',slot:'A3'}
  const result=refill(active,[active,spare,spare],-43.25,10)
  assert.deepEqual(result,{matches:[spare],pooled:10,covered:true})
  assert.equal(refill(active,[spare],-43.26,10).covered,false)
  for(const diff of [{slot:'EXT'},{slot:'B2'},{slot:'A1'},{archived:true},
                     {subtype:'Basic'},{diameter:2.85},{material:'ABS'},{color:'#777777'}]){
    assert.equal(refill(active,[{...spare,...diff}],-5,10).matches.length,0)
  }
  assert.equal(refill({...active,slot:'EXT'},[spare],-5,10).matches.length,0)
  assert.equal(refill({...active,subtype:''},[spare],-5,10).matches.length,0)
})
