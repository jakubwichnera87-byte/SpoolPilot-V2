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
    const left=Math.ceil((Number(time.dataset.until)-Date.now()/1000)/60)
    time.textContent=left>0?'Pozostało '+left+' min':'Czas minął. Sprawdź suszarkę.'
  }
}
setInterval(countdown,15000)

export function workshop(api,refresh){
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
    input(order,'Masa opakowania netto (g)','grams',1000,10000000,0.01,0.01)
    input(order,'Liczba opakowań','quantity',1,1000,1)
    const refill=element('label')
    const check=element('input')
    check.name='refill'
    check.type='checkbox'
    refill.append(check,' Wkład bez szpuli')
    order.append(refill)
    if(!reel.archived){
      menu.append(element('p','Sprawdź zalecenia producenta. Minutnik nie steruje suszarką.'))
      const dry=operation(menu,'dry',reel,'Uruchom minutnik')
      input(dry,'Czas (min)','minutes','',10080,1)
      input(dry,'Temperatura (°C)','temperature','',300,0.1,0.1)
    }
    card.append(menu)
  }

  function draw({reels,shopping,drying}){
    const orders=$('#orders'),sessions=$('#sessions')
    orders.replaceChildren()
    sessions.replaceChildren()
    const active=drying.filter(x=>x.status==='running')
    $('#workSummary').textContent='Zakupy ('+shopping.length+') · Aktywne suszenie ('+active.length+')'
    if(!shopping.length) orders.append(element('p','Dodaj pozycję z karty szpuli.'))
    for(const o of shopping){
      const row=element('article')
      row.append(element('b',o.name+' · '+o.material),
        element('p',(o.refill?'Wkład':'Szpula')+' · do odbioru '+o.quantity+' szt.'))
      const details=element('details')
      details.append(element('summary','Odbierz dostawę'))
      const receive=operation(details,'receive',o,'Dodaj odebrane do magazynu')
      input(receive,'Odebrano (szt.)','quantity',1,Math.min(o.quantity,100),1)
      input(receive,'Masa netto sztuki (g)','grams',o.grams??'',10000000,0.01,0.01)
      input(receive,'Tara po założeniu (g)','tare',o.refill?'':o.tare,10000000,0,0.01)
      input(receive,'Cena za kg (zł)','price',o.price/100,100000,0,0.01)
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
        timer.dataset.until=d.started+d.minutes*60
        row.append(timer)
        operation(row,'finish_dry',d,'Zakończ')
        operation(row,'cancel_dry',d,'Anuluj')
      }else row.append(element('p',(d.status==='finished'?'Zakończono ':'Anulowano ')+stamp(d.ended)))
      sessions.append(row)
    }
    countdown()
    const totals=new Map()
    for(const reel of reels.filter(x=>!x.archived)){
      const key=reel.material.toUpperCase()
      totals.set(key,(totals.get(key)??0)+reel.grams)
    }
    function threshold(){
      const low=[...totals].filter(([,grams])=>grams<$('#threshold').valueAsNumber)
      $('#low').textContent=low.length?low.map(([key,g])=>key+' · '+Number(g.toFixed(2))+' g').join(' / '):'Brak materiałów poniżej progu.'
    }
    $('#threshold').oninput=threshold
    threshold()
  }
  return {tools,draw}
}
