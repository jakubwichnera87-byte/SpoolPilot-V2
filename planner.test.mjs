import {test} from 'node:test'
import assert from 'node:assert/strict'
import {progressEstimate,runout,stockWarning,calibrateCore,repeatBatch,plan,estimate,gramsPerMeter} from './web/planner.mjs'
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

test('repeat groups each spool before multiplying duration, energy and cost',()=>{
  const job={grams:62.5,energy:{seconds:5400,mwh:125000},usage:[
    {reel_id:13,grams:10},{reel_id:14,grams:22.5},{reel_id:13,grams:30}]}
  const stock=[{...a,id:13,price:7250},{...b,id:14,price:6000}]
  const result=repeatBatch(job,stock,new Set(),3,1.2)
  assert.deepEqual(result.rows.map(r=>r.grams),[120,67.5])
  assert.deepEqual([result.grams,result.seconds,result.wh,result.material,result.power,result.total],
    [187.5,16200,375,1275,45,1320])
  const timed={...job,energy:{seconds:5400}}
  const projection=repeatBatch(timed,stock,new Set(),3,1.2,100)
  assert.deepEqual([projection.estimated,projection.wh,projection.power],[true,450,54])
  assert.equal(repeatBatch(timed,stock,new Set(),3,1.2).wh,null)
  assert.equal(repeatBatch(job,stock,new Set(),3,1.2,100).wh,375)
  assert.equal(repeatBatch({...job,energy:{mwh:0,seconds:5400}},stock,new Set(),3,1.2,100).wh,0)
  assert.throws(()=>repeatBatch({...job,failed:true},stock,new Set(),1,1))
  assert.throws(()=>repeatBatch(job,stock,new Set(),0,1))
  assert.throws(()=>repeatBatch({...job,grams:70},stock,new Set(),1,1))
})
test('repeat assigns distinct matching replacements and reports missing material',()=>{
  const base={...a,color:'#d3aa4f',subtype:'Silk'}
  const stock=[{id:13,grams:75,archived:true},{id:14,grams:10},{id:15,grams:180,price:6000},
    {id:16,grams:80},{id:17,grams:180},{id:18,grams:171,material:'PETG'},
    {id:19,grams:170,color:'#deaa4f'},{id:20,grams:170}].map(r=>({...base,...r}))
  const job={grams:240,usage:[{reel_id:13,grams:70},{reel_id:14,grams:160},{reel_id:14,grams:10}]}
  const result=repeatBatch(job,stock,new Set([20]),1,1)
  assert.deepEqual(result.rows.map(r=>[r.id,r.reel]),[[14,15],[13,16]])
  assert.equal(result.power,null)
  assert.equal(repeatBatch(job,stock,new Set([20]),2,1).material,null)
})

test('estimate the core on a full spool in tenths of a gram',()=>{
  assert.equal(calibrateCore(921.23,750),171.2)
  assert.equal(calibrateCore(921.25,750),171.3)
  for(const g of [0,700,750,NaN,Infinity,921.255]) assert.throws(()=>calibrateCore(g,750))
  assert.throws(()=>calibrateCore(921.23,0))
})

test('separate a real deficit from a small positive remainder and weighing error',()=>{
  for(const [after,drift,level,shortfall] of [
    [120,15,'safe',0],[8,15,'risk',0],[-25,15,'shortage',25],[3,0,'risk',0],
    [8,-15,'risk',0],[5,null,'risk',0],[5.01,null,'safe',0],[-0.01,0,'shortage',0.01]
  ]){
    const row=runout(after,drift)
    assert.deepEqual([row.level,row.shortfall],[level,shortfall])
  }
  assert.match(stockWarning(9,{id:5,drift:-10}),/SP-5 .*10 g z ostatniego odchylenia/)
})

test('a running cloud estimate does not debit a reel or hide a shortage',()=>{
  const reel={id:1,grams:35}
  const {used,needed,left,warning}=progressEstimate(reel,6250,21)
  assert.deepEqual([used,needed,left],[13.1,49.4,0])
  assert.match(warning,/27,5 g/)
  assert.equal(reel.grams,35)
  assert.equal(progressEstimate(reel,6254,100).needed,0)
  assert.throws(()=>progressEstimate(reel,6250,101))
})
