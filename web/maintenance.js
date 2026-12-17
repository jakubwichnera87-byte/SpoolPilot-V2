const $=s=>document.querySelector(s)
function node(tag,text=''){
  const el=document.createElement(tag)
  el.textContent=text
  return el
}
const hours=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:3})+' h'
const captions={ok:'W terminie',soon:'Wkrótce',due:'Do wykonania',unknown:'Sprawdź licznik'}

export function maintenance(api,refresh){
  let devices=[],previous=''
  const select=$('#equipmentList')
  const panel=$('#servicePanel')
  function operation(parent,action,data,button,fields){
    const form=node('form')
    form.dataset.action=action
    for(const [name,title,value,max] of fields){
      const label=node('label',title)
      const input=node('input')
      input.name=name
      if(max){
        input.maxLength=max
        input.required=max===80
      }else{
        input.type='number'
        input.min=name==='period'?0.001:0
        input.max=1000000
        input.step=0.001
        input.required=true
      }
      input.value=value??''
      label.append(input)
      form.append(label)
    }
    const save=node('button',button)
    const error=node('p')
    error.setAttribute('role','alert')
    form.append(save,error)
    form.onsubmit=async e=>{
      e.preventDefault()
      if(action==='service_done'&&!confirm('Potwierdzasz wykonanie tej czynności przy podanym stanie licznika?')) return
      save.disabled=true
      try{
        const body=JSON.stringify({...Object.fromEntries(new FormData(form)),...data})
        const result=await api('/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body})
        if(!result.ok) throw Error((await result.json()).error)
        if(action==='equipment'){
          form.reset()
          parent.open=false
          select.value=''
        }
        await refresh()
      }catch(ex){error.textContent=ex.message}
      finally{save.disabled=false}
    }
    parent.append(form)
  }
  operation($('#newEquipment'),'equipment',{},'Dodaj drukarkę',[
    ['name','Nazwa drukarki','',80],['meter','Licznik godzin pracy (h)']])

  function show(){
    panel.replaceChildren()
    const m=devices.find(x=>x.id===Number(select.value))
    if(!m) return
    const version={machine:m.id,revision:m.revision}
    operation(panel,'meter',version,'Zapisz licznik',[['meter','Licznik godzin pracy (h)',m.meter]])
    if(m.meter!=null){
      const add=node('details')
      add.append(node('summary','Nowe zadanie serwisowe'))
      operation(add,'schedule',version,'Dodaj zadanie',[
        ['title','Czynność','',80],['description','Opis (opcjonalny)','',500],
        ['period','Interwał (h)'],['baseline','Licznik przy ostatnim serwisie (h)',m.meter]])
      panel.append(add)
    }
    const tasks=node('div')
    tasks.id='serviceTasks'
    for(const t of m.tasks){
      const card=node('article')
      const data={...version,task:t.id}
      const level=node('small',captions[t.status])
      level.className=t.status
      card.append(level,node('h2',t.title))
      if(t.description) card.append(node('p',t.description))
      if(t.remaining!=null){
        const progress=node('progress')
        progress.max=t.period
        progress.value=Math.min(t.period,m.meter-t.baseline)
        progress.setAttribute('aria-label','Upływ interwału · '+t.title)
        const label=t.remaining<0?'Po terminie o '+hours(-t.remaining):'Pozostało '+hours(t.remaining)
        card.append(progress,node('b',label))
      }
      card.append(node('p','Początek '+hours(t.baseline)+' · co '+hours(t.period)))
      const edit=node('details')
      edit.append(node('summary','Zmień interwał'))
      operation(edit,'reschedule',data,'Zapisz interwał',[['period','Interwał (h)',t.period]])
      card.append(edit)
      if(t.remaining!=null){
        const finish=node('details')
        finish.append(node('summary','Zarejestruj wykonanie'))
        operation(finish,'service_done',data,'Wykonano przy '+hours(m.meter),[
          ['notes','Notatka (opcjonalna)','',1000]])
        card.append(finish)
      }
      tasks.append(card)
    }
    panel.append(tasks,node('h2','Dziennik serwisowy'))
    if(!m.logs.length) panel.append(node('p','Brak wpisów dla tej drukarki.'))
    for(const entry of m.logs){
      const date=entry.performed?new Date(entry.performed.includes('T')?entry.performed:entry.performed.replace(' ','T')+'Z').toLocaleString('pl-PL'):'Bez daty'
      const log=node('div')
      log.className='serviceEntry'
      log.append(node('small',date+' · '+hours(entry.reading)),node('b',entry.title))
      if(entry.notes) log.append(node('p',entry.notes))
      panel.append(log)
    }
  }
  select.onchange=show
  return state=>{
    const fingerprint=JSON.stringify(state.equipment)
    if(previous===fingerprint) return
    previous=fingerprint
    devices=state.equipment
    const chosen=select.value
    select.replaceChildren(...devices.map(m=>new Option(m.name,m.id)))
    select.parentNode.hidden=!devices.length
    if(devices.length) select.value=chosen||devices[devices.length-1].id
    const tasks=devices.flatMap(m=>m.tasks)
    $('#serviceSummary').textContent='Serwis drukarek'+(tasks.length?
      ' · Do wykonania '+tasks.filter(t=>t.status==='due').length+' · Wkrótce '+tasks.filter(t=>t.status==='soon').length:'')
    show()
  }
}
