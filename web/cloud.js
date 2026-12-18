import {progressEstimate} from './planner.mjs'
const $=s=>document.querySelector(s)
function node(tag,text){
  const n=document.createElement(tag)
  n.textContent=text
  return n
}
function pick(source,keys){
  if(!source||typeof source!=='object'||Array.isArray(source)) throw Error('Wybierz pojedyncze zadanie JSON.')
  return Object.fromEntries(keys.filter(k=>Object.hasOwn(source,k)).map(k=>[k,source[k]]))
}
function clean(raw){
  const task=pick(raw,['id','deviceId','title','weight','costTime','status','startTime','endTime'])
  if(typeof task.id==='number'&&!Number.isSafeInteger(task.id)) throw Error('Podaj identyfikator jako tekst.')
  if(raw.amsDetailMapping!=null){
    if(!Array.isArray(raw.amsDetailMapping)) throw Error('Niepoprawna lista AMS.')
    task.amsDetailMapping=raw.amsDetailMapping.map(row=>pick(row,['ams','amsId','slotId','weight','filamentType','targetFilamentType']))
  }
  if(new TextEncoder().encode(JSON.stringify(task)).length>10000) throw Error('Za duży raport.')
  return task
}
export function cloudImport(api,getReels,draft){
  const file=$('#cloudFile'), box=$('#cloudPreview'), status=$('#cloudStatus')
  function reset(){
    file.value=''
    box.replaceChildren()
    status.textContent=''
  }
  file.onchange=async()=>{
    const selected=file.files[0]
    reset()
    if(!selected) return
    file.disabled=true
    try{
      if(selected.size>1048576) throw Error('Limit pliku to 1 MiB.')
      await preview(clean(JSON.parse(await selected.text())))
    }catch(error){status.textContent=error instanceof SyntaxError?'Sprawdź format JSON.':error.message}
    finally{file.disabled=false}
  }
  async function preview(cloud){
      reset()
      const response=await api('/cloud-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(cloud)})
      const report=await response.json()
      if(report.error) throw Error(report.error)
      const stamp=report.running?'w toku':new Date(report.finished.replace(' ','T')+'Z').toLocaleString('pl-PL')
      box.append(node('b',report.title+' · '+stamp))
      if(report.lan) box.append(node('p','Powiązany wydruk #'+report.lan+'. Sprawdź wymiany szpul przed zapisem.'))
      const confirmFinish=node('input','')
      if(report.resume!=null){
        const label=node('label','')
        confirmFinish.type='checkbox'
        label.append(confirmFinish,'Nie dotarł ostatni raport drukarki. Potwierdzam zakończenie według Cloud i połączenie z wydrukiem #'+report.lan+'.')
        box.append(label)
      }
      const reels=getReels().filter(r=>!r.archived&&(report.running||r.grams>0||report.protected.includes(r.id)))
      const observed=report.rows.every(row=>row.observedReel!=null)
      if(observed) box.append(node('p','Podział z Bambu Cloud pasuje do historii podajników AMS. Sprawdź masy przed zapisem.'))
      const choices=report.rows.map(row=>{
        const label=node('label',[(row.slot||'Podajnik '+row.key),row.material,row.amount/100+' g'].filter(Boolean).join(' · '))
        const select=node('select','')
        select.add(new Option('Wybierz szpulę',''))
        for(const r of reels){
          if(row.compatible&&!row.compatible.includes(r.material)) continue
          const history=report.protected.includes(r.id)?' · tylko historia':''
          select.add(new Option('SP-'+r.id+' · '+[r.slot,r.name,r.material,r.grams+' g'].filter(Boolean).join(' · ')+history,r.id))
        }
        if(observed){
          select.value=String(row.observedReel)
          select.disabled=true
        }
        label.append(select)
        if(select.options.length===1) label.append(node("span","Brak pasującej szpuli w magazynie."))
        box.append(label)
        return select
      })
      const review=node('button',report.running?'Oszacuj zapas':'Sprawdź rozliczenie Cloud')
      const progress=node('input','')
      const estimates=node('div','')
      if(report.running){
        const label=node('label','Aktualny postęp wydruku (%)')
        progress.type='number'
        if(report.progress!=null){
          progress.value=report.progress
          box.append(node('p','Postęp z MQTT w chwili otwarcia zadania.'))
        }
        progress.min=0
        progress.max=100
        progress.step='any'
        label.append(progress)
        box.append(label,node('p','Szacunek liniowy zakłada stan szpul sprzed rozpoczęcia druku. Przy zmianach kolorów faktyczne zużycie może być inne. Bez zapisu do historii.'))
        for(const input of [...choices,progress]) input.oninput=()=>estimates.replaceChildren()
      }
      box.append(review,estimates)
      review.onclick=()=>{
        estimates.replaceChildren()
        const totals=new Map()
        const latest=getReels()
        for(const [i,select] of choices.entries()){
          const id=Number(select.value)
          if(!id){status.textContent='Wybierz szpulę dla każdej pozycji.';return}
          if(latest.find(r=>r.id===id)?.version!==reels.find(r=>r.id===id)?.version){
            status.textContent='Zmieniono magazyn. Wybierz zadanie ponownie.'
            return
          }
          totals.set(id,(totals.get(id)??0)+report.rows[i].amount)
        }
        status.textContent=''
        if(report.running){
          if(!Number.isFinite(progress.valueAsNumber)||!progress.validity.valid){
            status.textContent='Wpisz postęp od 0 do 100%.'
            return
          }
          for(const [id,n] of totals){
            const row=progressEstimate(latest.find(r=>r.id===id),n,progress.valueAsNumber)
            const grams=value=>value.toLocaleString('pl-PL')+' g'
            estimates.append(node('p','SP-'+id+' · łącznie '+grams(n/100)+' · zużyto około '+grams(row.used)+
              ' · potrzeba jeszcze '+grams(row.needed)+' · po wydruku '+grams(row.left)))
            if(row.warning) estimates.append(node('b',row.warning))
          }
          return
        }
        if(report.resume!=null&&!confirmFinish.checked){
          status.textContent='Potwierdź połączenie z niedokończonym wpisem.'
          return
        }
        draft([...totals].map(([id,n])=>({id,grams:n/100})),false,'',report.title,{...report,cloud})
      }
  }
  account(api,reset,async task=>{
    file.disabled=true
    try{
      const data=clean(task)
      if(task.receipt) data.receipt=task.receipt
      await preview(data)
    }
    catch(error){status.textContent=error.message}
    finally{file.disabled=false}
  })
  return reset
}

function account(api,reset,preview){
  const panel=$('#cloudAccount'),message=$('#cloudMessage'),device=$('#cloudDevice'),tasks=$('#cloudTasks')
  const mobile=window.SpoolPilotMobile
  let session='',offset=0,timer,pending
  if(mobile) window.cloudResult=raw=>pending?.(JSON.parse(raw))
  async function call(action,params={}){
    const body=JSON.stringify({action,session,...params})
    const data=mobile?await new Promise(resolve=>{pending=resolve;mobile.cloud(body)}):
      await (await api('/bambu',{method:'POST',headers:{'Content-Type':'application/json'},body})).json()
    if(data.error) throw Error(data.error)
    return data
  }
  function bind(id,handler){
    $(id).onclick=async()=>{
      if(panel.disabled||$('#cloudFile').disabled) return
      panel.disabled=$('#cloudFile').disabled=true
      message.textContent='Proszę czekać…'
      try{await handler()}
      catch(error){message.textContent=error.message}
      finally{panel.disabled=$('#cloudFile').disabled=false}
    }
  }
  function clearList(){
    reset()
    tasks.replaceChildren()
    $('#cloudNext').hidden=$('#cloudBack').hidden=true
    message.textContent=''
    offset=0
  }
  function leave(){
    clearTimeout(timer)
    clearList()
    session=''
    device.replaceChildren()
    $('#cloudCredentials').hidden=false
    $('#cloudChallenge').hidden=$('#cloudPicker').hidden=$('#cloudLogout').hidden=true
    $('#cloudCode').value=$('#cloudPassword').value=$('#cloudUser').value=''
  }
  async function devices(){
    clearList()
    device.replaceChildren()
    const result=await call('devices')
    device.add(new Option('Wybierz drukarkę',''))
    for(const d of result.devices)
      device.add(new Option([d.name,d.dev_product_name,d.dev_id].filter(Boolean).join(' · '),d.dev_id))
    message.textContent=result.devices.length?'Sprawdź numer seryjny przed pobraniem historii.':'Brak powiązanych drukarek.'
  }
  async function authorized(data){
    session=data.session
    const ready=data.step==='ready'
    clearTimeout(timer)
    timer=setTimeout(()=>{
      leave()
      message.textContent='Sesja wygasła.'
    },ready?900000:300000)
    $('#cloudCredentials').hidden=true
    $('#cloudLogout').hidden=false
    $('#cloudChallenge').hidden=ready
    $('#cloudPicker').hidden=!ready
    if(ready) return devices()
    $('#cloudPrompt').textContent=data.step==='email'?'Kod z wiadomości e-mail':'Kod z aplikacji uwierzytelniającej'
    message.textContent='Wpisz kod w ciągu 5 minut.'
  }
  async function history(page){
    if(!device.value) throw Error('Wybierz drukarkę.')
    clearList()
    const key=session
    const result=await call('tasks',{serial:device.value,offset:page})
    if(key!==session) return
    offset=page
    $('#cloudNext').hidden=!result.more
    $('#cloudBack').hidden=offset===0
    message.textContent='Strona '+(page/20+1)+' historii konta · zadania tej drukarki: '+result.tasks.length
    for(const task of result.tasks){
      const button=node('button',[task.title||'Zadanie '+task.id,task.status!==2?'w toku':task.endTime,task.weight==null?'brak masy':task.weight+' g'].join(' · '))
      button.onclick=async()=>{
        if(panel.disabled||$('#cloudFile').disabled) return
        panel.disabled=true
        try{
          await preview(task)
          $('#cloudPreview').scrollIntoView({block:'center'})
        }finally{panel.disabled=false}
      }
      tasks.append(button)
    }
  }
  bind('#cloudEmail',async()=>{
    $('#cloudPassword').value=''
    await authorized(await call('email',{region:$('#cloudRegion').value,account:$('#cloudUser').value.trim()}))
  })
  bind('#cloudLogin',async()=>{
    const password=$('#cloudPassword').value
    $('#cloudPassword').value=''
    const account=$('#cloudUser').value.trim()
    if(!password||!account) throw Error('Wpisz konto i hasło.')
    await authorized(await call('login',{region:$('#cloudRegion').value,account,password}))
  })
  bind('#cloudVerify',async()=>{
    const code=$('#cloudCode').value.trim()
    $('#cloudCode').value=''
    await authorized(await call('verify',{code}))
  })
  bind('#cloudLive',async()=>{
    if(!device.value) throw Error('Wybierz drukarkę.')
    await window.cloudMonitor({mode:'cloud',serial:device.value,session})
    message.textContent='Uruchomiono odbiór MQTT. Stan połączenia zobaczysz w panelu drukarki. Rozłączysz go w Ustawieniach.'
  })
  bind('#cloudLogout',async()=>{
    await window.cloudMonitor(null)
    try{await call('logout')}
    finally{leave()}
    message.textContent='Zakończono lokalną sesję.'
  })
  bind('#cloudDevices',devices)
  bind('#cloudSync',()=>history(0))
  bind('#cloudNext',()=>history(offset+20))
  bind('#cloudBack',()=>history(offset-20))
  device.onchange=clearList
}
