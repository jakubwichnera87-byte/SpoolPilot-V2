import {stockWarning} from './planner.mjs'
import {allocate,forecast,auxiliaryUsage} from './ledger.mjs'
const $=s=>document.querySelector(s)
function node(tag,text=''){
  const el=document.createElement(tag)
  el.textContent=text
  return el
}
const val=id=>$(id).valueAsNumber
const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:4})
function input(title,type,value,max){
  const label=node('label',title)
  const field=node('input')
  field.type='number'
  field.min=type==='start'?1:0
  field.max=max
  field.value=value
  field.className=type
  label.append(field)
  return label
}
export function reconcile(openDraft,refresh,postJSON){
  const panel=$('#split'), rows=$('#segments'), result=$('#estimateResult'), review=$('#reviewUsage')
  let reels=[],source=null,runs=[],linked=null
  const picker=$('#runChoice'),log=$('#runLog')
  function populateRuns(state){
    runs=state.runs??[]
    const action=$('#reviewRuns')
    action.hidden=$('#runPanel').hidden=!runs.length
    action.textContent='Do sprawdzenia w planerze · LAN ('+runs.length+')'
    action.onclick=()=>{
      $('#plan').click()
      panel.open=true
      panel.scrollIntoView({block:'start'})
    }
    const selected=picker.value
    picker.replaceChildren(new Option('Bez powiązania',''))
    for(const run of runs){
      const ended=run.phase==='FINISH'?'Ukończono':run.phase==='FAILED'?'Przerwano':'W toku'
      picker.add(new Option(['#'+run.id,run.printer,run.title||'LAN',ended].filter(Boolean).join(' · '),run.id))
    }
    if(selected&&runs.some(r=>r.id===Number(selected))){
      picker.value=selected
      const latest=runs.find(r=>r.id===Number(selected))
      if(linked?.revision!==latest.revision||linked.approved!==latest.approved||JSON.stringify(linked.proposal)!==JSON.stringify(latest.proposal)||JSON.stringify(linked.protected)!==JSON.stringify(latest.protected)){
        const keepRows=linked&&JSON.stringify(linked.events)===JSON.stringify(latest.events)
        const existing=keepRows?[...rows.children]:null
        const layers=val('#layerTotal')
        chooseRun()
        if(existing){
          rows.replaceChildren(...existing)
          if(!latest.layers&&!source?.layers&&layers>0){
            $('#layerTotal').value=layers
            if(latest.phase!=='FAILED') $('#stopAt').value=layers
          }
        }
      }
    }else if(linked){
      reset(null)
      $('#fullMass').value=''
    }
  }
  function chooseRun(){
    const id=Number(picker.value)
    if(linked?.id!==id) $('#fullMass').value=''
    if(linked&&id&&linked.id!==id) source=null
    const previousSkips=linked?.id===id?[...$('#skipLayers').querySelectorAll('input')].map(i=>i.value):[]
    reset(source)
    $('#skipLayers').querySelectorAll('input').forEach((el,i)=>{el.value=previousSkips[i]??''})
    picker.value=id?String(id):''
    linked=runs.find(r=>r.id===id)
    if(!linked) return
    const layers=source?.layers||linked.layers
    if(layers) $('#layerTotal').value=layers
    if(linked.phase==='FAILED'){
      $('#stopAt').value=linked.layer||1
      if(!source?.extrusion.length) $('#progressPct').value=linked.percent
    }else $('#stopAt').value=layers||1
    log.append(node('b',linked.started+' UTC · '+linked.percent+'% · warstwa '+linked.layer+'/'+(linked.layers||'—')))
    if(linked.proposal&&!source){
      const {plate,grams,layers}=linked.proposal
      const offer=node('button','Użyj '+fmt(grams)+' g z programu do cięcia')
      log.append(node('p','Propozycja według nazwy i liczby warstw'+(plate?' · płyta '+plate:'')+
        '. Zweryfikuj projekt, materiał, numer płyty i ewentualne pominięcia.'),offer)
      offer.onclick=async()=>{
        const id=linked.id, revision=linked.revision
        const proposal=JSON.stringify(linked.proposal)
        if(!confirm('Czy potwierdzasz '+fmt(grams)+' g dla tego wydruku ('+layers+' warstw) i jednej szpuli?')) return
        offer.disabled=true
        try{
          if(!await refresh()) throw Error('Brak aktualnego stanu. Spróbuj ponownie.')
          if(source||linked?.id!==id||linked.revision!==revision||JSON.stringify(linked.proposal)!==proposal)
            throw Error('Dane zadania uległy zmianie. Sprawdź podział ponownie.')
          $('#fullMass').value=grams
          calculate()
        }catch(e){log.append(node('p',e.message))}
        finally{offer.disabled=false}
      }
    }
    if(linked.platePlan){
      const {plate,grams,layers:total,conflict,single,skipped}=linked.platePlan
      const event=linked.events[0]
      const usable=!source&&linked.phase==='FINISH'&&single&&total===linked.layers&&
        !conflict&&!skipped&&linked.events.length===1&&event.layer===1&&event.reel_id&&
        !event.issue&&!linked.protected.includes(event.reel_id)
      const note=conflict?'Sprzeczne odczyty. Sprawdź płytę.':skipped?'Plan przed pominięciami.':
        usable?'Sprawdź szpulę i potwierdź rozliczenie.':'Sprawdź podział i faktyczne zużycie.'
      log.append(node('p','Plan FTPS'+(plate?' · płyta '+plate:'')+' · '+fmt(grams)+' g. '+note))
      if(usable&&!$('#fullMass').value) $('#fullMass').value=grams
      const reel=reels.find(r=>r.id===event?.reel_id)
      if(!linked.finished&&(linked.approved||(!source&&single&&total===linked.layers&&!conflict&&!skipped&&
        linked.events.length===1&&event.layer===1&&!event.issue&&reel&&reel.slot===event.slot&&reel.grams>=grams))){
        const withdraw=!!linked.approved
        const label=fmt(grams)+' g · '+event.slot+' · SP-'+event.reel_id
        const action=node('button',withdraw?'Wycofaj zgodę':'Zatwierdź odjęcie po zakończeniu')
        action.type='button'
        log.append(node('p',(withdraw?'Zatwierdzono dla tego zadania · ':'Plan do zatwierdzenia · ')+label+
          '. Wymaga potwierdzenia końca przez drukarkę na tym urządzeniu.'),action)
        const payload={run:id,runRevision:linked.revision,withdraw}
        if(!withdraw) Object.assign(payload,{id:reel.id,version:reel.version,slot:event.slot,grams})
        action.onclick=async()=>{
          if(!withdraw&&!confirm('Odjąć '+label+' po ukończeniu? Tylko dla tego zadania. Masa z FTPS bez dodatkowych korekt.')) return
          action.disabled=true
          try{
            await postJSON('/approve-run',payload)
            if(!await refresh()) throw Error('Odśwież dane LAN, żeby sprawdzić wynik.')
          }catch(e){log.append(node('p',e.message))}
          finally{action.disabled=false}
        }
      }
    }
    const reason={ambiguous:'niejednoznaczny odczyt',rfid:'inny identyfikator RFID',
      material:'inny materiał',color:'inny kolor',variant:'inna odmiana filamentu'}
    const starts=new Map()
    for(const event of linked.events){
      const {slot,layer,reel_id:id}=event
      const message=id?'SP-'+id:(reason[event.issue]||'brak przypisania')+' · wybierz szpulę ręcznie'
      log.append(node('div','Warstwa '+layer+' · '+slot+' · '+message))
      starts.set(layer,id)
    }
    const protectedReels=linked.protected.filter(id=>linked.events.some(e=>e.reel_id===id))
    if(protectedReels.length) log.append(node('p','Ważenie po zakończeniu. Tylko historia dla '+protectedReels.map(id=>'SP-'+id).join(', ')))
    if(source?.tools.length>1){
      log.append(node('p','Kilka narzędzi. Przypisz je ręcznie według raportu.'))
    }else if(starts.size&&starts.size<=100&&starts.size===linked.events.length&&starts.has(1)){
      rows.replaceChildren()
      for(const [layer,id] of starts){
        segment(0,layer)
        rows.lastChild.querySelector('select').value=id||''
      }
    }else{
      log.append(node('p','Niepełna lub niejednoznaczna kolejność. Wskaż szpule ręcznie.'))
    }
    calculate()
  }
  picker.onchange=chooseRun
  $('#updateRun').onclick=refresh
  function selectReels(select){
    const value=select.value
    select.replaceChildren(new Option('Wybierz szpulę',''))
    for(const r of reels) select.add(new Option(['SP-'+r.id,r.slot,r.material,r.name,r.grams+' g'].filter(Boolean).join(' · '),r.id))
    select.value=value
  }
  function segment(tool,start=1){
    const row=node('div')
    row.dataset.tool=tool
    const label=node('label','T'+tool+' · szpula')
    const select=node('select')
    selectReels(select)
    label.append(select)
    const remove=node('button','Usuń zmianę')
    remove.hidden=start===1
    remove.onclick=()=>{row.remove();calculate()}
    row.append(label,input('Od warstwy','start',start,100000),input('Zmiany AMS','changes',0,100000),remove)
    row.querySelector('.start').disabled=start===1
    rows.append(row)
  }
  function reset(file){
    linked=null
    picker.value=''
    log.replaceChildren()
    if(source?.digest!==file?.digest){
      $('#startup').value=0
      $('#purge').value=0
    }
    $('#startFromFile').checked=$('#extraFromSwap').checked=false
    source=file
    const details=file?.extrusion.length>0
    const layers=file?.layers||1
    $('#sourceName').textContent=file?file.name+' · '+(details?'Podział według ekstruzji':'Szacunek liniowy'):'Ręczne dane jednego narzędzia · szacunek liniowy'
    const objects=file?.objects??[]
    $('#excludedObjects').hidden=!objects.length
    $('#excludedObjects').open=false
    $('#skipLayers').replaceChildren()
    for(const item of objects){
      const label=input(item.name,'skipFrom','',layers)
      label.querySelector('input').min=1
      $('#skipLayers').append(label)
    }
    if(file?.objectWarning) $('#sourceName').textContent+=' · Niepełne oznaczenia obiektów. Sprawdź zużycie ręcznie.'
    $('#manualSplit').hidden=!file
    $('#fullMass').parentNode.hidden=!!file
    $('#layerTotal').disabled=!!file?.layers
    $('#layerTotal').value=$('#stopAt').value=layers
    $('#progressPct').parentNode.hidden=details
    $('#progressPct').value=0
    $('#includeStop').checked=true
    rows.replaceChildren()
    const buttons=$('#newSegment')
    buttons.replaceChildren()
    const masses=file?.tools??[null]
    masses.forEach((g,tool)=>{
      if(g===0) return
      segment(tool)
      const add=node('button','Dodaj zmianę szpuli T'+tool)
      add.onclick=()=>{
        if(rows.children.length>=100) return
        const starts=[...rows.querySelectorAll('[data-tool="'+tool+'"] .start')].map(i=>Number(i.value))
        segment(tool,Math.max(...starts)+1)
        calculate()
      }
      buttons.append(add)
    })
    calculate()
  }
  function showAuxiliary(data,segments,options){
    const box=$('#auxInfo'),start=$('#startFromFile'),extra=$('#extraFromSwap')
    box.replaceChildren()
    const parts=auxiliaryUsage(data,segments,options.stop-(options.include?0:1))
    if(data.auxiliary?.uncertain) box.append(node('p','Niepełne oznaczenia odpadu lub warstw. Sprawdź start i wymiany ręcznie.'))
    if(data.auxiliary?.flowCommand) box.append(node('p','W pliku jest M983. Wykonanie kalibracji wymaga potwierdzenia.'))
    const names={tower:'wieża czyszcząca',change:'wymiana',flush:'płukanie'}
    for(const r of parts.start){
      const grams=r.grams==null?' · brak gęstości':' ≈ '+fmt(r.grams)+' g przy '+fmt(r.diameter)+' mm i '+fmt(r.density)+' g/cm³'
      box.append(node('p','T'+r.tool+' · przed warstwą 1 · '+fmt(r.mm)+' mm'+grams))
    }
    for(const r of parts.shared)
      box.append(node('p','T'+r.tool+' · '+names[r.kind]+' · '+fmt(r.mm)+' mm ≈ '+fmt(r.grams)+' g już w podziale warstw'))
    box.hidden=!box.childElementCount
    $('#costStart').hidden=parts.suggestion==null
    if(parts.suggestion==null) start.checked=false
    $('#startup').disabled=start.checked
    if(start.checked) options.startup=parts.suggestion
    const confirm=options.loss>0&&segments.some(r=>r.changes>0)&&
      (data.auxiliary?.uncertain||data.auxiliary?.shared?.length>0)
    $('#costChange').hidden=!confirm
    if(!confirm) extra.checked=false
    if(confirm&&!extra.checked) throw Error('Sprawdź dodatkową stratę AMS lub ustaw ją na zero.')
  }
  function calculate(){
    review.disabled=true
    result.replaceChildren()
    if(!panel.open) return
    try{
      const running=linked&&!linked.finished
      if(running) result.append(node('p','Prognoza według ostatniego raportu. Odśwież dane po zmianie warstwy lub podajnika. Zapis dostępny po zakończeniu.'))
      if(linked?.layers&&source?.layers&&linked.layers!==source.layers)
        throw Error('Inna liczba warstw w raporcie i pliku. Sprawdź płytę.')
      if(linked?.phase==='FAILED'&&!linked.layer&&!linked.percent&&val('#stopAt')===1&&!val('#progressPct'))
        throw Error('Brak postępu z drukarki. Sprawdź masę i warstwę zatrzymania.')
      const data={...source,tools:source?.tools??[val('#fullMass')],layers:val('#layerTotal')}
      if(!data.tools.some(g=>g>0)) throw Error('Podaj masę całego wydruku.')
      const segments=[...rows.children].map(row=>({
        tool:Number(row.dataset.tool),start:row.querySelector('.start').valueAsNumber,
        changes:row.querySelector('.changes').valueAsNumber,
        reel:reels.find(r=>r.id===Number(row.querySelector('select').value))
      }))
      const skips=[...$('#skipLayers').querySelectorAll('input')].map(el=>el.value===''&&!el.validity.badInput?null:el.valueAsNumber)
      const removed=skips.flatMap((start,i)=>start==null?[]:[source.objects[i].name+' od warstwy '+start])
      if(removed.length) result.append(node('p','Pominięcia: '+removed.join(' / ')))
      const options={skips,learned:$('#useCalibration').checked,stop:val('#stopAt'),include:$('#includeStop').checked,
        waste:val('#allowance'),startup:val('#startup'),loss:val('#purge'),
        progress:source?.extrusion.length?0:val('#progressPct')}
      showAuxiliary(data,segments,options)
      if(options.learned){
        for(const r of new Set(segments.map(s=>s.reel).filter(Boolean))){
          const label=r.calibration?'z pustych szpul +'+fmt(r.calibration.percent)+'%':'bez próbek, zapas +'+fmt(options.waste)+'%'
          result.append(node('p','SP-'+r.id+' · '+label))
        }
      }
      if(running){
        if(!linked.layer) throw Error('Brak odczytu warstwy.')
        if(linked.layers&&linked.layers!==data.layers) throw Error('Sprawdź liczbę warstw w raporcie.')
        const stock=forecast(data,segments,options,linked.layer)
        result.append(node('b','Warstwa '+linked.layer+' · '+(source?.extrusion.length?'według ekstruzji':'szacunek liniowy')))
        for(const row of stock){
          const warning=stockWarning(row.end,reels.find(r=>r.id===row.id))
          if(warning){
            const note=node('p',warning)
            note.className='stockWarning'
            result.append(note)
          }
          const range=row.min===row.max?fmt(row.min):fmt(row.min)+'–'+fmt(row.max)
          result.append(node('p','SP-'+row.id+' · magazyn '+fmt(row.stock)+' g · na tej warstwie '+range+' g · '+
            'po zakończeniu '+fmt(row.end)+' g'))
        }
        return
      }
      const plan=allocate(data,segments,options)
      if(options.progress===0&&(options.stop<data.layers||!options.include)){
        const other=allocate(data,segments,{...options,include:!options.include})
        const [low,high]=options.include?[other.total,plan.total]:[plan.total,other.total]
        result.append(node('p','Zakres przy zatrzymaniu na warstwie '+options.stop+' · '+fmt(low)+'–'+fmt(high)+' g'))
      }
      const partial=options.progress>0?options.progress<100:options.stop<data.layers||!options.include
      const summary=options.progress>0?'Postęp '+options.progress+'%':
        'Warstwy '+(options.stop-(options.include?0:1))+'/'+data.layers
      const sourceLabel=source?.extrusion.length?'Ekstruzja':'Szacunek liniowy'
      result.append(node('b',summary+' · '+fmt(plan.total)+' g'))
      const notes=[sourceLabel+' · '+summary]
      if($('#startFromFile').checked) notes.push('Start według ruchów przed pierwszą warstwą')
      if($('#extraFromSwap').checked) notes.push('Potwierdzona dodatkowa strata AMS')
      if(removed.length){
        const original=allocate(data,segments,{...options,skips:[]})
        const reduction='Zmiana po pominięciach: '+fmt(plan.total-original.total)+' g'
        result.append(node('p',reduction))
        notes[0]+=' · '+reduction
        notes.push(...removed)
      }
      for(const row of plan.rows){
        const text='T'+row.tool+' · SP-'+row.reel.id+' · '+row.start+'–'+row.end+
          ' · '+fmt(row.base)+' g × '+fmt(row.ratio)+' + zapas '+fmt(row.waste)+
          ' g + start '+fmt(row.startup)+' g + AMS '+fmt(row.purge)+' g → '+fmt(row.grams)+' g'
        notes.push(text)
        result.append(node('p',text))
      }
      if(!plan.usage.length) return
      for(const u of plan.usage){
        if(!linked?.protected?.includes(u.id)&&u.grams>reels.find(r=>r.id===u.id).grams){
          result.append(node('p','Za mało filamentu na SP-'+u.id+'. Sprawdź odczyt i podział.'))
          return
        }
      }
      review.disabled=false
      const note=notes.join('\n')
      review.onclick=()=>openDraft(plan.usage,partial||linked?.phase==='FAILED',
        note.length<=1000?note:notes[0],linked?.title||source?.name,linked,plan.basis)
    }catch(error){result.append(node('p',error.message))}
  }
  function changePlate(file){
    const previous=linked
    reset(file)
    if(previous){
      picker.value=String(previous.id)
      chooseRun()
    }
  }
  $('#manualSplit').onclick=()=>changePlate(null)
  $('#layerTotal').oninput=()=>{$('#stopAt').value=$('#layerTotal').value}
  panel.oninput=e=>{
    if(e.target!==$('#extraFromSwap')) $('#extraFromSwap').checked=false
    if(e.target.matches('select,.start')) $('#startFromFile').checked=false
    calculate()
  }
  panel.ontoggle=calculate
  document.addEventListener('plateCleared',()=>{
    if(source) changePlate(null)
  })
  document.addEventListener('plateSelected',e=>{
    const {stopped,...plate}=e.detail
    if(!stopped||source?.digest!==plate.digest) changePlate(plate)
    if(stopped){
      $('#stopAt').value=stopped
      $('#progressPct').value=0
    }
    panel.open=true
    calculate()
    panel.scrollIntoView({block:'start'})
  })
  reset(null)
  return state=>{
    reels=state.reels.filter(r=>!r.archived)
    populateRuns(state)
    for(const select of rows.querySelectorAll('select')) selectReels(select)
    calculate()
  }
}
