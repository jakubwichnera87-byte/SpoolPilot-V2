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

function calendarDay(d){
  // ISO years 0001–0099 would be interpreted as 1901–1999 by Date.UTC.
  const midnight=new Date(0)
  midnight.setUTCFullYear(d.getFullYear(),d.getMonth(),d.getDate())
  return midnight.valueOf()/DAY
}

export function dateRange(preset,now=new Date()){
  const today=calendarDay(now)
  const first=today-now.getDate()+1
  if(preset==='lastMonth'){
    const end=first-1
    return {from:iso(first-new Date(end*DAY).getUTCDate()),to:iso(end)}
  }
  const start={today,week:today-6,month:first,year:day(String(now.getFullYear()).padStart(4,'0')+'-01-01')}[preset]
  if(!Number.isFinite(start)) throw Error('Nieznany zakres dat.')
  return {from:iso(start),to:iso(today)}
}

function localDay(job) {
  const d=timestamp(job)
  return d ? calendarDay(d) : NaN
}

export function cost(job) {
  return [job.material_cost,job.power_cost].every(Number.isFinite)
    ? job.material_cost+job.power_cost : null
}

function summarize(rows) {
  let grams=0, cents=0, failed=0, mwh=0, power=0, seconds=0
  for (const job of rows) {
    grams+=Math.round(job.grams*100)
    failed+=Number(Boolean(job.failed))
    const energy=job.energy
    mwh=mwh==null||energy?.mwh==null?null:mwh+energy.mwh
    power=power==null||job.power_cost==null?null:power+job.power_cost
    seconds=seconds==null||!energy?.seconds?null:seconds+energy.seconds
    const amount=cost(job)
    cents=amount===null||cents===null?null:cents+amount
  }
  return {rows,grams:grams/100,cents,failed,mwh,power,seconds}
}

export function analyze(jobs,{from='',to='',query='',result='',review='',star=false,printer=''}={}) {
  const start=from?day(from):-Infinity, end=to?day(to):Infinity
  if (!(start<=end)) return {error:'Data końcowa musi przypadać w dniu rozpoczęcia lub później.'}
  const compare=Boolean(from&&to)
  const previous=start-(end-start+1)
  const q=query.trim().toLocaleLowerCase('pl')
  const selected=[], earlier=[]
  for(const job of jobs){
    if (review==='below'&&!job.legacyPlan?.below&&!job.platePlan?.below || review==='conflict'&&!job.materialConflict ||
        review==='file'&&(!job.legacyPlan?.file||job.legacyPlan.grams!=null)) continue
    if (star&&!job.favorite || printer&&printer!==job.printer) continue
    if (result && result!==(job.failed?'failed':'success')) continue
    if (q && ![job.title,job.reel,job.note,...(job.usage??[]).map(u=>u.label)].join(' ').toLocaleLowerCase('pl').includes(q)) continue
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
    String(j.grams).replace('.',','),j.failed?'Nie':'Tak',cost(j)===null?'':(cost(j)/100).toFixed(2).replace('.',','),
    j.note,j.favorite?'Tak':'Nie',j.energy?.seconds,
    j.energy?.mwh!=null?String(j.energy.mwh/1000).replace('.',','):'',j.energy?.tariff,
    j.energy?.offpeak,j.power_cost!=null?(j.power_cost/100).toFixed(2).replace('.',','):'',
    j.creationOnly?'Utworzenie':timestamp(j)?'Zakończenie':'Brak daty'].map(quote).join(';'))
  return '\ufeffData;Nazwa;Drukarka;Szpula;Masa (g);Udany;Koszt (PLN);Notatka;Ulubiony;Czas (s);Energia (Wh);Taryfa;Niższa strefa (s);Energia (PLN);Rodzaj daty\r\n'+lines.join('\r\n')
}

// Work backwards along real elapsed minutes. Local time can skip or repeat an hour.
export function lowMinutes(end,minutes,tariff,ranges){
  if(!Number.isInteger(minutes)||minutes<1||minutes>44640||!Number.isFinite(end))
    throw Error('Podaj czas wydruku od 1 do 44 640 minut.')
  const windows=ranges.map(([a,b])=>{
    const clock=time=>{
      if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) throw Error('Sprawdź godziny taryfy.')
      return Number(time.slice(0,2))*60+Number(time.slice(-2))
    }
    return [clock(a),clock(b)]
  })
  let low=0
  for(let i=1;i<=minutes;i++){
    const date=new Date(end-i*60000)
    const minute=date.getHours()*60+date.getMinutes()
    if((tariff==='G12w'&&[0,6].includes(date.getDay()))||
       windows.some(([a,b])=>a>b?minute>=a||minute<b:minute>=a&&minute<b)) low++
  }
  return low
}
