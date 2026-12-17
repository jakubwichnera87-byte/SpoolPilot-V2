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

import {dateRange} from './web/analysis.mjs'
test('previous calendar days cover the autumn clock change, leap day and January',()=>{
  for(const [from,to,start,end] of [
    ['2026-10-25','2026-10-25','2026-10-24','2026-10-24'],
    ['2024-03-01','2024-03-01','2024-02-29','2024-02-29'],
    ['2026-01-01','2026-01-07','2025-12-25','2025-12-31']
  ]){
    const {prior}=analyze([],{from,to})
    assert.deepEqual([prior.from,prior.to],[start,end])
  }
  const both=['2026-10-25T02:25:00+02:00','2026-10-25T02:25:00+01:00']
  const view=analyze(both.map(created=>({...base,created})),{from:'2026-10-25',to:'2026-10-25'})
  assert.equal(view.current.rows.length,2)
})
test('date shortcuts use local midnight and preserve leap years',()=>{
  const leap=new Date('2024-02-29T23:30:00Z')
  assert.deepEqual(dateRange('lastMonth',leap),{from:'2024-02-01',to:'2024-02-29'})
  assert.deepEqual(dateRange('today',leap),{from:'2024-03-01',to:'2024-03-01'})
  assert.deepEqual(dateRange('year',leap),{from:'2024-01-01',to:'2024-03-01'})
  assert.deepEqual(dateRange('week',new Date('2026-03-31T12:15:00Z')),{from:'2026-03-25',to:'2026-03-31'})
  assert.deepEqual(dateRange('lastMonth',new Date('2026-01-22')),{from:'2025-12-01',to:'2025-12-31'})
})
test('selection respects linked materials, missing costs, and CSV provenance',()=>{
  const item={...base,grams:30.01,creationOnly:true,created:'2026-03-29T23:59:59+02:00',usage:[{label:'PETG HF'}]}
  const other={...item,created:'2026-03-28T15:00:00Z',power_cost:null,title:'Omitted'}
  const {current,prior,delta}=analyze([item,other],{from:'2026-03-29',to:'2026-03-29',query:'petg'})
  assert.equal(current.grams,30.01)
  assert.equal(prior.cents,null)
  assert.equal(delta,null)
  const csv=exportCSV(current.rows)
  assert.ok(csv.includes('"30,01"')&&csv.includes('"Utworzenie"')&&!csv.includes('Omitted'))
})

test('separate reviews for plans, file evidence and material conflicts',()=>{
  const items=[{...base,legacyPlan:{below:true,grams:14,file:1}},
    {...base,legacyPlan:{grams:null,file:1}},{...base,materialConflict:true},base]
  for(const [index,review] of ['below','file','conflict'].entries())
    assert.deepEqual(analyze(items,{review}).current.rows,[items[index]])
})
