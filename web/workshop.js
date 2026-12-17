const $=s=>document.querySelector(s)
const element=(tag,text='')=>{
  const node=document.createElement(tag)
  node.textContent=text
  return node
}
const stamp=seconds=>new Date(seconds*1000).toLocaleString('pl-PL')
function input(parent,title,name,value,max=10000000,minimum=0,step=1){
  const label=element('label',title)
  const field=element('input')
  field.name=name
  field.type='number'
  field.min=minimum
  field.max=max
  field.step=step
  field.value=value
  field.required=true
  label.append(field)
  parent.append(label)
  return field
}
function countdown(){
  for(const time of document.querySelectorAll('[data-until]')){
    const target=Number(time.dataset.minutes)
    const left=Math.min(target,Math.max(0,Math.ceil((Number(time.dataset.until)-Date.now()/1000)/60)))
    time.textContent=left>0?'Upłynęło '+(target-left)+' min · Pozostało '+left+' min':'Czas minął. Sprawdź suszarkę.'
  }
}
setInterval(countdown,15000)

export function workshop(api,refresh){
  let activeIds=new Set()
  function operation(parent,action,item,caption){
    const panel=element('form')
    const submit=element('button',caption)
    const error=element('p')
    error.setAttribute('role','alert')
    const token=crypto.randomUUID()
    panel.onsubmit=async e=>{
      e.preventDefault()
      if(action==='cancel_order'&&!confirm('Usunąć nieodebraną część z listy?')) return
      submit.disabled=true
      try{
        const data={...Object.fromEntries(new FormData(panel)),request_id:token,id:item.id,version:item.version}
        if(action==='dry_interval') data.category=item.category
        if(action==='reserve') Object.assign(data,{scope:item.scope,material:item.material})
        const result=await api('/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
        if(!result.ok) throw Error((await result.json()).error)
        await refresh()
      }catch(ex){error.textContent=ex.message}
      finally{submit.disabled=false}
    }
    const group=element('div')
    panel.append(group,submit,error)
    parent.append(panel)
    return group
  }

  function tools(card,reel){
    const menu=element('details')
    menu.append(element('summary','Zakupy i suszenie'))
    const order=operation(menu,'order',reel,'Dodaj do zakupów')
    input(order,'Masa opakowania netto (g)','grams',reel.nominal||1000,10000000,0.01,0.01)
    const total=input(order,'Liczba opakowań','quantity',1,1000,1)
    const inserts=input(order,'W tym wkłady bez szpuli','refills',reel.refill?1:0,1)
    total.oninput=()=>{inserts.max=total.value||1000}
    const label=element('label','Notatka do zakupu')
    const note=element('input')
    note.name='note'
    note.maxLength=500
    label.append(note)
    order.append(label)
    if(!reel.archived){
      const d=reel.drying
      menu.append(element('p',d.last!=null?'Ostatni pełny cykl: '+stamp(d.last):'Brak pełnego cyklu w historii.'))
      if(d.due) menu.append(element('p',d.due*1000<=Date.now()?'Sprawdź stan filamentu.':'Następna kontrola: '+stamp(d.due)))
      if(activeIds.has(reel.id)){
        menu.append(element('p','Minutnik działa. Zakończ go w Warsztacie.'))
      }else{
        const hint=d.generic?'Brak profilu dla tego materiału.':'Orientacyjnie: '+d.temp+' °C przez '+d.hours+' h.'
        menu.append(element('p',hint+' Sprawdź limity filamentu, szpuli i urządzenia u producenta. Minutnik nie steruje suszarką.'))
        const dry=operation(menu,'dry',reel,'Uruchom minutnik')
        input(dry,'Czas (min)','minutes','',10080,1)
        input(dry,'Temperatura (°C)','temperature','',300,0.1,0.1)
      }
    }
    card.append(menu)
  }

  function draw({reels,shopping,drying,reserves,intervals}){
    const orders=$('#orders'),sessions=$('#sessions')
    orders.replaceChildren()
    sessions.replaceChildren()
    const active=drying.filter(x=>x.status==='running')
    activeIds=new Set(active.map(x=>x.reel_id))
    const panel=$('#intervals')
    panel.replaceChildren()
    const categories={pa_tpu:'PA, TPU i inne higroskopijne',petg_abs:'PETG, ABS, ASA, PC i PCTG',pla:'PLA i pozostałe'}
    for(const [category,label] of Object.entries(categories)){
      const item=intervals[category]
      const row=operation(panel,'dry_interval',{category,version:item.version},'Zapisz odstęp')
      row.dataset.category=category
      input(row,label+' (dni)','days',item.days,3650,0)
    }
    const due=reels.filter(r=>!r.archived&&!activeIds.has(r.id)&&r.drying.due&&r.drying.due*1000<=Date.now())
    $('#dryReview').textContent=due.length?'Kontrola po suszeniu: '+due.map(r=>'SP-'+r.id+' · '+r.material).join(' / '):''
    $('#workSummary').textContent='Zakupy ('+shopping.length+') · Aktywne suszenie ('+active.length+')'
    if(!shopping.length) orders.append(element('p','Dodaj pozycję z karty szpuli.'))
    for(const o of shopping){
      const row=element('article')
      const full=o.quantity-o.refills
      const count=full&&o.refills?'Szpule: '+full+' · Wkłady: '+o.refills:
        (o.refills?'Wkład':'Szpula')+' · do odbioru '+o.quantity+' szt.'
      row.append(element('b',o.name+' · '+o.material),element('p',count))
      if(o.grams) row.append(element('p',o.grams+' g / szt.'))
      if(o.note) row.append(element('p',o.note))
      const details=element('details')
      details.append(element('summary','Odbierz dostawę'))
      const receive=operation(details,'receive',o,'Dodaj odebrane do magazynu')
      const amount=input(receive,'Odebrano (szt.)','quantity',1,Math.min(o.quantity,100),1)
      const refills=input(receive,'W tym odebrane wkłady','refills',full?0:1,1)
      input(receive,'Masa netto sztuki (g)','grams',o.grams??'',10000000,0.01,0.01)
      const tare=input(receive,'Tara pełnej szpuli (g)','tare',o.tare??'',10000000,0,0.01)
      const core=input(receive,'Tara rdzenia wkładu (g)','refill_tare','',10000000,0,0.01)
      function updateDelivery(){
        const total=amount.valueAsNumber||0
        refills.min=Math.max(0,total-full)
        refills.max=Math.min(total,o.refills)
        refills.readOnly=refills.min===refills.max
        if(refills.readOnly) refills.value=refills.min
        tare.disabled=tare.parentNode.hidden=total===refills.valueAsNumber
        core.disabled=core.parentNode.hidden=!refills.valueAsNumber
      }
      amount.oninput=refills.oninput=updateDelivery
      updateDelivery()
      input(receive,'Cena za kg (zł)','price',o.price==null?'':o.price/100,100000,0,0.01)
      const location=element('label','Lokalizacja')
      const field=element('input')
      field.name='shelf'
      field.maxLength=80
      location.append(field)
      receive.append(location)
      row.append(details)
      operation(row,'cancel_order',o,'Usuń z listy')
      orders.append(row)
    }
    if(!drying.length) sessions.append(element('p','Brak cykli. Uruchom minutnik na karcie szpuli.'))
    for(const d of [...active,...drying.filter(x=>x.status!=='running')]){
      const row=element('article')
      row.append(element('b','SP-'+d.reel_id+' · '+d.label),
        element('p',stamp(d.started)+' · '+d.minutes+' min · '+d.temperature+' °C'))
      if(d.status==='running'){
        const timer=element('p')
        timer.dataset.minutes=d.minutes
        timer.dataset.until=d.started+d.minutes*60
        row.append(timer)
        operation(row,'finish_dry',d,'Zakończ')
        operation(row,'cancel_dry',d,'Anuluj')
      }else if(d.status==='finished'){
        row.append(element('p','Zakończono '+stamp(d.ended)),
          element('p','Zapisano '+d.logged+' min'+(d.remaining?' · Do uzupełnienia '+d.remaining+' min':' · Pełny cykl')))
      }else row.append(element('p','Anulowano '+stamp(d.ended)))
      sessions.append(row)
    }
    countdown()
    const totals=new Map()
    const stock=reels.filter(r=>!r.archived)
    for(const reel of stock){
      const key=reel.material.toUpperCase()
      totals.set(key,(totals.get(key)??0)+Math.round(reel.grams*100))
    }
    const settings=$('#reserves')
    settings.replaceChildren()
    function edit(scope,material,label,fallback){
      const saved=reserves.find(r=>r.scope===scope&&r.material===material)
      const row=operation(settings,'reserve',saved??{scope,material,version:0},'Zapisz próg')
      const field=input(row,label,'grams',saved?.grams??fallback,10000000,0,0.01)
      row.dataset.scope=scope
      row.dataset.material=material
      return field
    }
    const common=edit('default','','Domyślny próg materiału (g)',250)
    common.id='threshold'
    const single=edit('reel','','Próg pojedynczej szpuli (g)',0)
    const low=[]
    for(const saved of reserves){
      if(saved.scope==='material'&&!totals.has(saved.material)) totals.set(saved.material,0)
    }
    for(const [key,amount] of totals){
      const field=edit('material',key,key+' · dostępne '+amount/100+' g · próg (g)',common.value)
      if(amount<Math.round(field.valueAsNumber*100)) low.push(key+' · '+amount/100+' g')
    }
    $('#low').textContent=low.length?'Niski zapas: '+low.join(' / '):'Brak materiałów poniżej progu.'
    const short=stock.filter(r=>Math.round(r.grams*100)<Math.round(single.valueAsNumber*100))
    $('#lowReels').textContent=short.length?'Niski stan szpul: '+short.map(r=>'SP-'+r.id+' · '+r.grams+' g').join(' / '):''
  }
  return {tools,draw}
}
