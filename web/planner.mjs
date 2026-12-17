// A metre of filament with a cross section of 1 mm² occupies 1 cm³.
export function gramsPerMeter(reel) {
  if (!(reel.density > 0 && reel.diameter > 0)) return null
  return Math.PI * (reel.diameter / 2) ** 2 * reel.density
}

export function estimate(reel, {need,unit,reserve}) {
  if (!Number.isFinite(need) || need<=0 || !Number.isInteger(reserve) || reserve<0) return null
  const factor=unit==='m'?gramsPerMeter(reel):1
  if(!factor) return null
  // Round each copy up to the smallest mass accepted by the ledger.
  const grams=Math.ceil(need*factor)
  const copies=Math.floor(Math.max(0,reel.grams-reserve)/grams)
  return {grams,copies}
}

export function plan(reels,options) {
  const count=options.count
  if(!Number.isSafeInteger(count)||count<1) return {error:'Podaj dodatnią liczbę sztuk.'}
  if(!reels.length) return {error:'Zaznacz szpule, których możesz użyć do tej serii.'}
  if(new Set(reels.map(r=>r.id)).size!==reels.length) return {error:'Powtórzona szpula.'}
  if(new Set(reels.map(r=>r.material.trim().toUpperCase())).size>1)
    return {error:'Wybierz szpule jednego materiału.'}
  if(new Set(reels.map(r=>r.diameter).filter(Boolean)).size>1)
    return {error:'Wybierz szpule o tej samej średnicy.'}
  const candidates=[]
  for(const r of reels){
    const value=estimate(r,options)
    if(!value) return {error:'Sprawdź zużycie i rezerwę. Dla metrów uzupełnij średnicę i gęstość każdej szpuli.'}
    candidates.push({r,...value})
  }
  // Fill the largest usable reels first to minimize the number of changes.
  candidates.sort((a,b)=>b.copies-a.copies||a.r.price-b.r.price||a.r.id-b.r.id)
  let remaining=count,cents=0
  const allocations=[]
  for(const {r,grams,copies} of candidates){
    const quantity=Math.min(copies,remaining)
    if(!quantity) continue
    const used=quantity*grams
    remaining-=quantity
    cents+=Math.round(used*r.price/1000)
    allocations.push({id:r.id,quantity,used,left:Number((r.grams-used).toFixed(2))})
  }
  return {allocations,remaining,cents}
}

// A forecast only. We cannot infer whether firmware will switch feeds.
export function refill(active,reels,after,reserve){
  const key=s=>s?.trim().toUpperCase()
  function similar(a,b){
    if(!/^#[\da-f]{6}$/i.test(a)||!/^#[\da-f]{6}$/i.test(b)) return false
    return [1,3,5].every(i=>Math.abs(parseInt(a.slice(i,i+2),16)-parseInt(b.slice(i,i+2),16))<=2)
  }
  const slots=new Set(),ids=new Set()
  const matches=[]
  if(/^[A-D][1-4]$/.test(active.slot)&&key(active.subtype)&&!active.archived){
    for(const r of reels){
      if(r.archived||r.id===active.id||r.grams<=0||!Number.isFinite(r.grams)) continue
      if(!/^[A-D][1-4]$/.test(r.slot)||r.slot[0]!==active.slot[0]||r.slot===active.slot) continue
      if(key(r.material)!==key(active.material)||key(r.subtype)!==key(active.subtype)) continue
      if(r.diameter&&active.diameter&&r.diameter!==active.diameter) continue
      if(!similar(r.color,active.color)||slots.has(r.slot)||ids.has(r.id)) continue
      matches.push(r)
      ids.add(r.id)
      slots.add(r.slot)
    }
  }
  const pooled=matches.reduce((n,r)=>n+Math.round(r.grams*100),Math.round(after*100))/100
  return {matches,pooled,covered:matches.length>0&&pooled>=reserve}
}

// Reserve viable original reels first. Each remaining assignment needs a
// distinct replacement, with the largest demands getting first choice.
export function repeatBatch(job,reels,drying,count,rate,watts){
  if(job.failed||!job.usage?.length) throw Error('Wybierz udany wydruk z przypisaniami.')
  if(!Number.isInteger(count)||count<1||count>10000) throw Error('Liczba kopii od 1 do 10 000.')
  const stock=new Map(reels.map(r=>[r.id,r])), totals=new Map()
  for(const u of job.usage){
    if(!stock.has(u.reel_id)||u.removed||!Number.isFinite(u.grams)||u.grams<0)
      throw Error('Brak danych szpuli źródłowej.')
    const amount=Math.round(u.grams*100)
    if(amount) totals.set(u.reel_id,(totals.get(u.reel_id)??0)+amount)
  }
  const mass=[...totals.values()].reduce((a,b)=>a+b,0)
  if(!mass||mass!==Math.round(job.grams*100)) throw Error('Sprawdź podział masy wydruku w historii.')
  const rows=[...totals].map(([id,amount])=>({id,grams:amount*count/100}))
    .sort((a,b)=>b.grams-a.grams||a.id-b.id)
  const used=new Set()
  const available=(r,g)=>!used.has(r.id)&&!r.archived&&!drying.has(r.id)&&r.grams>=g
  function assign(row,r){
    used.add(r.id)
    row.reel=r.id
    row.left=Number((r.grams-row.grams).toFixed(2))
    row.cost=Math.round(Math.round(row.grams*100)*r.price/100000)
  }
  for(const row of rows){
    const original=stock.get(row.id)
    if(available(original,row.grams)) assign(row,original)
  }
  const key=s=>s?.trim().toUpperCase()
  for(const row of rows){
    if(row.reel) continue
    const base=stock.get(row.id)
    if(!key(base.subtype)||!base.color) continue
    const best=reels.filter(r=>available(r,row.grams)&&r.diameter===base.diameter&&
      ['material','subtype','color'].every(k=>key(r[k])===key(base[k])))
      .sort((a,b)=>a.grams-b.grams||a.price-b.price||a.id-b.id)[0]
    if(best) assign(row,best)
  }
  const material=rows.every(r=>r.reel)?rows.reduce((n,r)=>n+r.cost,0):null
  const seconds=job.energy?.seconds>0?job.energy.seconds*count:null
  const estimated=job.energy?.mwh==null&&seconds!==null&&Number.isInteger(watts)&&watts>=1&&watts<=100000
  const wh=job.energy?.mwh!=null?job.energy.mwh*count/1000:estimated?seconds*watts/3600:null
  const power=wh!==null&&Number.isFinite(rate)&&rate>=0?Math.round(wh*rate/10):null
  const total=material!==null&&power!==null?material+power:null
  return {rows,grams:mass*count/100,seconds,wh,estimated,material,power,total}
}

export function calibrateCore(gross,nominal){
  const valid=value=>Number.isFinite(value)&&value>0&&value<=20000000&&
    Math.abs(Math.round(value*100)/100-value)<1e-8
  if(!valid(gross)||!valid(nominal)||nominal>10000000) throw Error('Podaj masę brutto i netto z etykiety w gramach.')
  const difference=Math.round(gross*100)-Math.round(nominal*100)
  if(difference<5||difference>1000000000) throw Error('Masa pełnej szpuli musi być większa od masy filamentu z etykiety.')
  return Math.round(difference/10)/10
}

// Informational only. The user's reserve is already enforced by plan().
export function runout(after,drift){
  const remaining=Math.round(after*100)/100
  const margin=Math.max(5,Math.abs(drift??0))
  const level=remaining<0?'shortage':remaining<=margin?'risk':'safe'
  return {level,shortfall:Math.max(0,-remaining),margin}
}

export function stockWarning(after,reel){
  const {level,shortfall,margin}=runout(after,reel.drift)
  if(level==='safe') return ''
  const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:2})
  const reason=level==='shortage'?'Zabraknie '+fmt(shortfall)+' g':
    'Ryzyko wyczerpania · próg '+fmt(margin)+' g'+(margin>5?' z ostatniego odchylenia':'')
  return 'SP-'+reel.id+' · '+reason+'. Sprawdź masę i szpulę zapasową.'
}

export function progressEstimate(reel,amount,percent){
  if(!Number.isInteger(amount)||amount<=0||!Number.isFinite(percent)||percent<0||percent>100)
    throw Error('Sprawdź masę i postęp wydruku.')
  // amount is in hundredths of a gram. Display current draw to tenths.
  const used=percent===100?amount:Math.min(amount,Math.round(amount*percent/1000)*10)
  const end=(Math.round(reel.grams*100)-amount)/100
  return {used:used/100,needed:(amount-used)/100,left:Math.max(0,end),warning:stockWarning(end,reel)}
}
