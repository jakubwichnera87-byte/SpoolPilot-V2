// Convert a local calendar date to a day number, independent of DST.
const DAY = 86400000
const day = iso => Date.parse(iso+'T00:00:00Z') / DAY
const iso = n => new Date(n*DAY).toISOString().slice(0,10)
export function timestamp(job) {
  if (!job.created) return null
  const raw = job.created.replace(' ','T')
  const t = new Date(/[Zz]|[+-]\d\d:\d\d$/.test(raw)?raw:raw+'Z')
  return Number.isNaN(t.valueOf()) ? null : t
}

function localDay(job) {
  const d=timestamp(job)
  return d ? Date.UTC(d.getFullYear(),d.getMonth(),d.getDate())/DAY : NaN
}

export function cost(job) {
  return [job.material_cost,job.power_cost].every(Number.isFinite)
    ? job.material_cost+job.power_cost : null
}

function summarize(rows) {
  let grams=0, cents=0, failed=0
  for (const job of rows) {
    grams+=job.grams
    failed+=Number(Boolean(job.failed))
    const amount=cost(job)
    cents=amount===null||cents===null?null:cents+amount
  }
  return {rows,grams:Number(grams.toFixed(2)),cents,failed}
}

export function analyze(jobs,{from='',to='',query='',result='',star=false,printer=''}={}) {
  const start=from?day(from):-Infinity, end=to?day(to):Infinity
  if (!(start<=end)) return {error:'Data końcowa musi przypadać w dniu rozpoczęcia lub później.'}
  const compare=Boolean(from&&to)
  const previous=start-(end-start+1)
  const q=query.trim().toLocaleLowerCase('pl')
  const selected=[], earlier=[]
  for(const job of jobs){
    if (star&&!job.favorite || printer&&printer!==job.printer) continue
    if (result && result!==(job.failed?'failed':'success')) continue
    if (q && ![job.title,job.reel,job.note].join(' ').toLocaleLowerCase('pl').includes(q)) continue
    if(!from&&!to) {selected.push(job);continue}
    const n=localDay(job)
    if(n>=start&&n<=end) selected.push(job)
    else if(compare&&n>=previous&&n<start) earlier.push(job)
  }
  const current=summarize(selected)
  if(!compare) return {current}
  const prior={...summarize(earlier),from:iso(previous),to:iso(start-1)}
  const delta=current.cents===null||prior.cents===null?null:current.cents-prior.cents
  return {current,prior,delta}
}

export function exportCSV(rows) {
  const quote=x=>'"'+String(x??'').replace(/^\s*[=+@-]/,"'$&").replaceAll('"','""')+'"'
  const lines=rows.map(j=>[timestamp(j)?.toLocaleString('pl-PL'),j.title,j.printer,j.reel,
    j.grams,j.failed?'Nie':'Tak',cost(j)===null?'':(cost(j)/100).toFixed(2).replace('.',','),
    j.note,j.favorite?'Tak':'Nie'].map(quote).join(';'))
  return '\ufeffData;Nazwa;Drukarka;Szpula;Masa (g);Udany;Koszt (PLN);Notatka;Ulubiony\r\n'+lines.join('\r\n')
}
