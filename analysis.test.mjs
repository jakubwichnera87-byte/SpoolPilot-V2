import test from 'node:test'
import assert from 'node:assert/strict'
import {analyze,exportCSV} from './web/analysis.mjs'
process.env.TZ='Europe/Warsaw'
const base={title:'Model',printer:'Pi',reel:'PLA',grams:10,material_cost:125,power_cost:10,favorite:1,note:'Żółty'}
const jobs=['2026-03-26 22:59:59','2026-03-26 23:00:00','2026-03-28 23:00:00','2026-03-30 21:59:59','2026-03-30 22:00:00',null].map(created=>({...base,created}))
const dates={from:'2026-03-29',to:'2026-03-30'}
test('calendar periods straddle the DST boundary and include the whole end day',()=>{
  const {current,prior,delta}=analyze(jobs,dates)
  assert.deepEqual(current.rows,jobs.slice(2,4))
  assert.deepEqual(prior.rows,[jobs[1]])
  assert.equal(prior.from,'2026-03-27')
  assert.equal(prior.to,'2026-03-28')
  assert.equal(delta,135)
})
test('undated rows, open bounds and reversed dates',()=>{
  assert.equal(analyze(jobs).current.rows.length,6)
  assert.equal(analyze(jobs,{from:dates.from}).current.rows.length,3)
  assert.equal(analyze(jobs,{to:dates.to}).current.rows.length,4)
  assert.ok(analyze(jobs,{to:dates.from,from:dates.to}).error)
})
test('same filters for both intervals and no partial cost delta',()=>{
  const extra=[{...jobs[1],power_cost:null},{...jobs[2],favorite:0},{...jobs[1],printer:'X'},{...jobs[2],failed:1}]
  const view=analyze([...jobs,...extra],{...dates,star:true,printer:'Pi',result:'success',query:'ŻÓŁTY'})
  assert.equal(view.current.rows.length,2)
  assert.equal(view.prior.rows.length,2)
  assert.equal(view.delta,null)
})
test('CSV escapes formula prefixes, quotes and preserves Polish decimals',()=>{
  const csv=exportCSV([{...base,title:'=1+1',note:'a;"b"'}])
  assert.ok(csv.includes("'=1+1"))
  assert.ok(csv.includes('"a;""b"""'))
  assert.ok(csv.includes('"1,35"'))
})

import {lowMinutes} from './web/analysis.mjs'
test('night, optional afternoon and overlapping windows',()=>{
  const windows=[['22:00','06:00'],['13:00','15:00']]
  assert.equal(lowMinutes(Date.parse('2026-03-25T07:00'),600,'G12',windows),480)
  assert.equal(lowMinutes(Date.parse('2026-03-25T16:00'),240,'G12',windows),120)
  assert.equal(lowMinutes(Date.parse('2026-03-25T16:00'),240,'G12',[...windows,windows[1]]),120)
  assert.throws(()=>lowMinutes(Date.now(),0,'G12',windows))
})
test('actual elapsed minutes across both Warsaw clock changes and weekend',()=>{
  const night=[['22:00','06:00']]
  assert.equal(lowMinutes(Date.parse('2026-03-29T07:00'),600,'G12',night),420)
  assert.equal(lowMinutes(Date.parse('2026-10-25T07:00'),660,'G12',night),540)
  assert.equal(lowMinutes(Date.parse('2026-03-29T07:00'),600,'G12w',night),600)
  assert.equal(lowMinutes(Date.parse('2026-03-30T07:00'),600,'G12w',night),540)
})
test('energy totals follow filters and never report incomplete sums',()=>{
  const measured={...jobs[0],energy:{mwh:95000,seconds:3600}}
  const all=analyze([measured,{...jobs[1],printer:'X',power_cost:null}])
  assert.equal(all.current.mwh,null)
  assert.equal(all.current.seconds,null)
  assert.equal(all.current.power,null)
  const {current}=analyze(all.current.rows,{printer:'Pi'})
  assert.equal(current.seconds,3600)
  assert.equal(current.power,10)
  assert.equal(current.mwh,95000)
})
