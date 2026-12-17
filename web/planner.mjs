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
