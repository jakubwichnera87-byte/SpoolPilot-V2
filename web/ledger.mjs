import {gramsPerMeter} from './planner.mjs'
// Proportions are derived from millimetres of feed, then scaled to the
// slicer's own mass for each tool. Round the cumulative mass, not each move.
function rounded(n,scale=100){
  const x=n*scale, lo=Math.floor(x)
  if(Math.abs(x-lo-.5)<Number.EPSILON*Math.max(1,x)*4) return (lo+lo%2)/scale
  return Math.round(x)/scale
}
export function densityRatio(reel,slicer){
  if(!(slicer>=.5&&slicer<=3)) return 1
  const inferred=reel.material?.toUpperCase()==='PLA'&&reel.subtype?.toUpperCase()==='CF'?1.29:null
  const actual=reel.density||inferred
  if(!actual||Math.abs(actual-slicer)<=.010000001) return 1
  return rounded(Math.max(.8,Math.min(1.25,actual/slicer)),10000)
}
export function adjusted(base,ratio,waste,startup,changes,loss){
  const mass=base*Math.max(.8,Math.min(1.25,ratio))
  const extra=mass*Math.min(waste,25)/100
  const purge=changes*Math.min(loss,3)
  const total=mass+extra+Math.min(startup,50)+purge
  return {total:rounded(total),waste:rounded(extra),purge:rounded(purge),exact:total}
}

export function fraction(layer,layers,percent){
  return Math.min(1,Math.max(0,percent>0?percent/100:layer/layers))
}

// Keep pre-layer estimates separate from the slicer's masses. A move in a
// labelled waste region is already represented by its tool's layer fraction.
export function auxiliaryUsage(data,segments,finish){
  const aux=data.auxiliary
  if(!aux||aux.uncertain||!data.extrusion?.length) return {start:[],shared:[],suggestion:null}
  const start=aux.start.map(([tool,mm])=>{
    const reel=segments.find(r=>r.tool===tool&&r.start===1)?.reel
    const density=reel?.density||data.densities?.[tool]
    const diameter=reel?.diameter||1.75
    const rate=density>=.5&&density<=3?gramsPerMeter({density,diameter}):null
    return {tool,mm,diameter,density,grams:rate?rounded(rate*mm/1000,1000):null}
  })
  const candidate=start[0]
  const suggestion=start.length===1&&data.tools.filter(g=>g>0).length===1&&data.tools[candidate.tool]>0
    &&segments.length===1&&segments[0].reel&&!segments[0].reel.archived&&segments[0].tool===candidate.tool
    &&candidate.grams>0&&candidate.grams<=50?candidate.grams:null
  const totals=new Map(), distances=new Map()
  for(const [tool,,mm] of data.extrusion) totals.set(tool,(totals.get(tool)||0)+mm)
  for(const [tool,layer,kind,mm] of aux.shared){
    if(layer>finish) continue
    const key=tool+'/'+kind
    const row=distances.get(key)??{tool,kind,mm:0}
    row.mm+=mm
    distances.set(key,row)
  }
  const shared=[...distances.values()].map(row=>({...row,
    grams:rounded(row.mm/totals.get(row.tool)*data.tools[row.tool])}))
  return {start,shared,suggestion}
}

export function allocate({tools,layers,extrusion=[],densities=[],objects=[]},segments,options){
  const {stop,include,waste,startup,loss,progress}=options
  if(!Number.isInteger(layers)||layers<1||layers>100000||!Number.isInteger(stop)||stop<1||stop>layers)
    throw Error('Sprawdź numer warstwy i liczbę warstw.')
  for(const [value,max] of [[waste,25],[startup,50],[loss,3],[progress,100]])
    if(!Number.isFinite(value)||value<0||value>max) throw Error('Sprawdź procent i dodatkowe zużycie.')
  if(!tools.length||tools.some(g=>!Number.isFinite(g)||g<0)) throw Error('Sprawdź masy w slicerze.')
  if(!segments.length||segments.length>100) throw Error('Wybierz od 1 do 100 odcinków.')
  const result=[],totals=new Map()
  const finish=stop-(include?0:1)
  const threshold=extrusion.length?finish:progress>0?layers*fraction(finish,layers,progress):finish
  // Scale by the complete tool path, including any subsequently skipped moves.
  const excluded=tools.map(()=>new Map())
  for(const [index,start] of (options.skips??[]).entries()){
    if(start===null) continue
    if(!extrusion.length||!objects[index]||!Number.isInteger(start)||start<1||start>layers)
      throw Error('Sprawdź pierwszą pominiętą warstwę obiektu.')
    for(const [tool,layer,mm] of objects[index].moves){
      if(layer>=start) excluded[tool].set(layer,(excluded[tool].get(layer)??0)+mm)
    }
  }
  const records=tools.map(()=>[])
  for(const [tool,layer,mm] of extrusion) records[tool].push([layer,mm])
  for(const [tool,grams] of tools.entries()){
    if(!grams) continue
    const rows=segments.filter(r=>r.tool===tool).sort((a,b)=>a.start-b.start)
    if(rows[0]?.start!==1) throw Error('Wybierz szpulę od pierwszej warstwy dla T'+tool+'.')
    const moves=records[tool]
    const full=moves.reduce((n,[,mm])=>n+mm,0)
    if(extrusion.length&&!full) throw Error('Niepełny zapis ekstruzji.')
    let cursor=0
    for(const [i,row] of rows.entries()){
      const {start,reel,changes}=row
      if(!Number.isInteger(start)||start<1||start>layers||rows[i-1]?.start===start)
        throw Error('Sprawdź kolejność i numery warstw zmiany szpuli.')
      if(!Number.isInteger(changes)||changes<0||changes>100000) throw Error('Sprawdź liczbę zmian AMS.')
      const end=(rows[i+1]?.start??(layers+1))-1
      let mm=0, first=start
      while(cursor<moves.length&&moves[cursor][0]<=end){
        const [layer,length]=moves[cursor++]
        if(layer>finish) continue
        const remaining=length-(excluded[tool].get(layer)??0)
        if(remaining<=0) continue
        if(!mm) first=layer
        mm+=remaining
      }
      const portion=full?mm/full:Math.max(0,Math.min(threshold,end)-start+1)/layers
      if(!portion) continue
      if(!reel||reel.archived) throw Error('Wybierz dostępną szpulę dla T'+tool+'.')
      const ratio=densityRatio(reel,densities[tool])
      result.push({tool,start,first,end:Math.min(end,Math.ceil(threshold)),reel,base:grams*portion,ratio,changes})
    }
  }
  result.sort((a,b)=>a.first-b.first||a.tool-b.tool)
  const parts=new Map()
  let exact=0,allocated=0
  for(const [i,r] of result.entries()){
    r.startup=i?0:startup
    const learned=options.learned?r.reel.calibration?.percent:null
    if(learned!=null&&(!Number.isFinite(learned)||learned<0||learned>10))
      throw Error('Sprawdź korektę materiału.')
    const calc=adjusted(r.base,r.ratio,learned??waste,r.startup,r.changes,loss)
    const component=parts.get(r.reel.id)??{base:0,fixed:0}
    component.base+=r.base*r.ratio
    component.fixed+=r.startup+r.changes*loss
    parts.set(r.reel.id,component)
    exact+=calc.exact
    const cents=Math.round(rounded(exact)*100)
    Object.assign(r,{grams:(cents-allocated)/100,waste:calc.waste,purge:calc.purge,base:rounded(r.base)})
    allocated=cents
    totals.set(r.reel.id,(totals.get(r.reel.id)??0)+Math.round(r.grams*100))
  }
  const usage=[...totals].filter(([,n])=>n>0).map(([id,n])=>({id,grams:n/100}))
  const basis={}
  for(const {id} of usage){
    // Round after reuniting segments. A cent assigned by cumulative rounding
    // must not produce a negative allowance for the following spool.
    const booked=totals.get(id)
    const fixed=Math.min(booked,Math.round(rounded(parts.get(id).fixed)*100))
    const base=Math.min(booked-fixed,Math.round(rounded(parts.get(id).base)*100))
    if(fixed||base!==booked) basis[id]={base,fixed,booked}
  }
  return {rows:result,usage,total:allocated/100,basis}
}

// Current layer may be only partly extruded. Bound remaining stock by
// allocating both ends of that layer against the same recorded reel changes.
export function forecast(data,segments,options,layer){
  const at=(stop,include)=>allocate(data,segments,{...options,stop,include,progress:0})
  const complete=at(data.layers,true)
  const before=at(layer,false), after=at(layer,true)
  function left(reel,plan){
    const used=plan.usage.find(item=>item.id===reel.id)?.grams??0
    return rounded(reel.grams-used)
  }
  return complete.usage.map(({id})=>{
    const {reel}=segments.find(s=>s.reel?.id===id)
    return {id,stock:reel.grams,min:left(reel,after),max:left(reel,before),end:left(reel,complete)}
  })
}
