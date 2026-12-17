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
