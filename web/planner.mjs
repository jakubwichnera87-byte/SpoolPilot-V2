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
