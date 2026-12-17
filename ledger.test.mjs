import test from 'node:test'
import assert from 'node:assert/strict'
import {forecast,allocate,adjusted,densityRatio,fraction} from './web/ledger.mjs'
const plate={tools:[100],layers:4,extrusion:[[0,1,100],[0,2,200],[0,3,300],[0,4,400]]}
const segments=[1,2,3].map(start=>({start,tool:0,reel:{id:start},changes:0}))
const opts={stop:4,include:true,progress:0,waste:2,startup:1.5,loss:0}
test('refill and replacement split by extrusion with startup only once',()=>{
  const plan=allocate(plate,segments,opts)
  assert.deepEqual(plan.usage.map(u=>u.grams),[11.7,20.4,71.4])
  assert.equal(plan.total,103.5)
  assert.deepEqual(plan.rows.map(r=>r.startup),[1.5,0,0])
})
test('bounds on stopped layer, repeated reel and incomplete mapping',()=>{
  const repeated=segments.map(r=>({...r,reel:{id:5}}))
  const stop={...opts,stop:3,startup:0,waste:0}
  assert.deepEqual(allocate(plate,repeated,stop).usage,[{id:5,grams:60}])
  assert.equal(allocate(plate,repeated,{...stop,include:false}).total,30)
  assert.equal(allocate(plate,repeated,{...stop,include:false,stop:1}).total,0)
  assert.throws(()=>allocate(plate,segments.slice(1),opts))
  assert.throws(()=>allocate(plate,[...segments,...segments],opts))
})
test('fallback progress and density guardrails',()=>{
  assert.equal(fraction(4,20,25),.25)
  assert.equal(fraction(4,20,0),.2)
  assert.equal(densityRatio({density:1.32},1.24),1.0645)
  assert.equal(densityRatio({density:1.32},1.31),1)
  assert.equal(densityRatio({density:1.32},null),1)
  assert.equal(densityRatio({density:1.5},1),1.25)
  assert.equal(adjusted(10.125,1,0,0,0,0).total,10.12)
  assert.equal(adjusted(100,1.5,50,60,2,5).total,212.25)
})
test('per-tool normalization, round once and charge each change to its assigned reel',()=>{
  const data={layers:2,tools:[10.125,10.125],extrusion:[[1,1,1],[0,2,5]]}
  const rows=[segments[0],{...segments[0],tool:1,reel:{id:2},changes:3}]
  const result=allocate(data,rows,{...opts,loss:.1,stop:2,waste:0})
  assert.equal(result.total,22.05)
  assert.equal(result.rows[0].tool,1)
  assert.equal(result.rows[0].purge,.3)
  assert.equal(result.usage.reduce((n,u)=>n+Math.round(u.grams*100),0),2205)
})
test('live projection bounds current layer without changing inventory',()=>{
  const reels=[{id:1,grams:15},{id:2,grams:100}]
  const rows=segments.map((s,i)=>({...s,reel:reels[i%2]}))
  assert.deepEqual(forecast(plate,rows,opts,2),[
    {id:1,stock:15,min:3.3,max:3.3,end:-68.1},
    {id:2,stock:100,min:79.6,max:100,end:79.6}
  ])
  assert.equal(reels[0].grams,15)
  assert.throws(()=>forecast(plate,rows,opts,0))
})
test('omit a part starting on layer two without redistributing its mass after a spool switch',()=>{
  const data={layers:3,tools:[12,6],extrusion:[[0,1,4],[0,2,4],[0,3,4],[1,1,6]],
    objects:[{name:'first',moves:[[0,1,2],[0,2,1],[0,3,1]]}]}
  const feeds=[segments[0],segments[2],{...segments[0],tool:1,reel:{id:4}}]
  const config={...opts,stop:3,startup:0,waste:0,skips:[2]}
  const result=allocate(data,feeds,config)
  assert.deepEqual(result.usage,[{id:1,grams:7},{id:4,grams:6},{id:3,grams:3}])
  assert.equal(result.total,16)
  assert.equal(allocate(data,feeds,{...config,include:false}).total,13)
  assert.equal(allocate(data,feeds,{...config,skips:[]}).total,18)
  assert.equal(allocate(data,feeds,{...config,skips:[],include:false}).total,14)
  assert.equal(allocate(data,feeds,{...config,stop:1}).total,10)
  assert.throws(()=>allocate(data,feeds,{...config,skips:[4]}))
  assert.throws(()=>allocate(data,feeds,{...config,skips:[0]}))
})
test('learned profile replaces reserve only for matching selected segments',()=>{
  const rolls=segments.map(s=>({...s,reel:{...s.reel}}))
  rolls[0].reel.calibration={percent:3.093}
  const setup={...opts,learned:true}
  assert.equal(allocate(plate,rolls,opts).total,103.5)
  const computed=allocate(plate,rolls,setup)
  assert.equal(computed.total,103.61)
  assert.equal(computed.rows[0].waste,.31)
  assert.equal(computed.rows[1].waste,.4)
  rolls[0].reel.calibration.percent=12
  assert.throws(()=>allocate(plate,rolls,setup))
})

import {auxiliaryUsage} from './web/ledger.mjs'
test('startup requires an unambiguous first reel and known density, waste is already represented',()=>{
  const data={...plate,densities:[1.24],auxiliary:{start:[[0,100]],shared:[[0,1,'tower',20],[0,2,'flush',40]]}}
  const first=segments.slice(0,1)
  const a=auxiliaryUsage(data,first,1)
  assert.equal(a.suggestion,.298)
  assert.deepEqual(a.shared,[{tool:0,kind:'tower',mm:20,grams:2}])
  assert.equal(auxiliaryUsage(data,first,2).shared.length,2)
  assert.equal(allocate(data,first,opts).total,103.5)
  assert.equal(auxiliaryUsage(data,segments,1).suggestion,null)
  assert.equal(auxiliaryUsage({...data,densities:[]},first,1).suggestion,null)
  assert.equal(auxiliaryUsage({...data,auxiliary:{...data.auxiliary,uncertain:true}},first,1).suggestion,null)
  assert.equal(auxiliaryUsage({...data,tools:[100,10]},first,1).suggestion,null)
})

test('carry the original material basis separately from the prior correction, startup and purge',()=>{
  const reel={id:7,calibration:{percent:3.093}}
  const same=segments.map(r=>({...r,reel,changes:1}))
  const result=allocate({...plate,tools:[940]},same,{...opts,learned:true,startup:7,loss:1})
  assert.deepEqual(result.basis[7],{base:94000,fixed:1000,booked:97907})
  assert.deepEqual(result.usage,[{id:7,grams:979.07}])
})
