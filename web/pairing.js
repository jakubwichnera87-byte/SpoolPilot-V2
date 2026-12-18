import {graphic,attachScanner} from './labels.js'
const $=s=>document.querySelector(s)
const status=$('#pairStatus')
const mobile=window.SpoolPilotMobile
const box=$('#pairing')
if(mobile){
  box.hidden=$('#mobilePair').hidden=false
  $('#pairSummary').textContent='Magazyn serwera'
  const controls=document.querySelectorAll('#mobilePair button')
  const rows=$('#remoteItems')
  let pending=0
  let busy=false
  const outcomes={applied:'zapisano',duplicate:'już zapisano',conflict:'konflikty',rejected:'odrzucono',denied:'brak uprawnień',clock:'sprawdź czas pomiaru',retry:'brak potwierdzenia'}
  function button(text,action){
    const b=document.createElement('button')
    b.textContent=text
    b.onclick=action
    return b
  }
  function showReceipt(receipt){
    const panel=$('#syncReceipt'),report=$('#syncReport')
    report.replaceChildren()
    panel.hidden=!receipt
    if(!receipt){
      panel.open=false
      return
    }
    const names={weigh:'Ważenie',memo:'Notatka',shelf:'Lokalizacja'}
    report.append(new Date(receipt.startedMs).toLocaleString('pl-PL'))
    for(const entry of receipt.items){
      const row=document.createElement('p')
      row.textContent='SP-'+entry.id+' · '+names[entry.kind]+' · '+outcomes[entry.outcome]
      report.append(row)
    }
    const waiting=receipt.total-receipt.items.length
    if(waiting) report.append('Pominięte po przerwaniu połączenia: '+waiting)
  }
  window.pairResult=raw=>{
    const data=JSON.parse(raw)
    busy=false
    for(const b of controls) b.disabled=false
    rows.replaceChildren()
    showReceipt(data.paired?data.lastSync:null)
    const queue=data.pending??[]
    pending=queue.length
    $('#sync').hidden=!pending||!(data.writable||data.weighing||data.notes)
    if(!data.paired){
      status.textContent=data.error??'Brak sparowanego serwera'
      return
    }
    const parts=[data.host,data.cached?'Kopia lokalna':'Odczyt '+new Date().toLocaleTimeString('pl-PL'),
      [data.writable?'Edycja lokalizacji':'',data.weighing?'Ważenie':'',data.notes?'Notatki':''].filter(Boolean).join(' + ')||'Tylko odczyt','W kolejce: '+pending]
    if(data.printer){
      const p=data.printer
      const v=p.values,plan=v.cloudPlan??v.platePlan
      const info=p.status==='receiving'?[v.cooling?'Chłodzenie':v.state,v.cooling||v.mc_percent==null?'':v.mc_percent+'%',v.active,
        plan?.grams?'Płyta · '+plan.grams.toLocaleString('pl-PL')+' g':''].filter(Boolean).join(' · '):'brak aktualnych odczytów'
      parts.push((data.cached?'Ostatni odczyt serwera · ':'Drukarka · ')+info+(p.time?' · '+new Date(p.time).toLocaleString('pl-PL'):''))
      const f=v.forecast
      if(p.phoneResult==='failed') parts.push('Telefon zarejestrował przerwanie. Sprawdź faktyczne zużycie.')
      else if(p.phoneResult==='review') parts.push('Sprawdź wymiany szpul, ważenia i przebieg wydruku.')
      else if(f&&Number.isFinite(f.after)){
        if(p.phoneResult==='finished') parts.push('Telefon potwierdził koniec tego wydruku.')
        const amount=Math.abs(f.after).toLocaleString('pl-PL',{minimumFractionDigits:2})
        parts.push(f.slot+' · SP-'+f.reel+(f.after<0?' · planowany niedobór ':' · po wydruku około ')+amount+' g')
        if(data.cached) parts.push('Szacunek z planu. Stan serwera wymaga odświeżenia.')
      }
    }
    if(data.error) parts.unshift(data.error)
    for(const [key,value] of Object.entries(data.summary??{}))
      parts.push(outcomes[key]+' '+value)
    status.textContent=parts.join(' · ')
    for(const entry of queue){
      const row=document.createElement('p')
      const reel=data.reels.find(r=>r.id===entry.id)
      const prefix='SP-'+entry.id+' · '+(entry.outcome?outcomes[entry.outcome]+' · ':'')
      if(entry.gross!=null){
        row.textContent=prefix+'brutto '+entry.gross+' g'+(entry.measuredMs?' · '+new Date(entry.measuredMs).toLocaleString('pl-PL'):' · bez daty')+(reel?' · ostatni stan netto '+reel.grams+' g':' · brak aktywnej szpuli')
        if(entry.outcome==='clock') row.append(' · Odśwież dane, odrzuć wpis i zważ ponownie.')
        const stale=entry.scaleToken&&reel?.scaleToken?entry.scaleToken!==reel.scaleToken:
          reel?.version!=null&&reel.version!==entry.version
        if(entry.outcome==='conflict'||stale){
          row.append(' · Dane zmieniły się. Po synchronizacji sprawdź stan i w razie konfliktu odrzuć wpis oraz zważ ponownie.')
        }
      }else{
        const field=entry.memo?'memo':'shelf'
        const allowed=entry.memo?data.notes:data.writable
        const title=entry.memo?'Notatka':'Lokalizacja'
        const label=entry.memo?'notatkę':'lokalizację'
        if(entry.memo&&!allowed){
          row.textContent=prefix+'Notatka · sparuj ponownie z dostępem do notatek.'
        }else{
          row.textContent=prefix+title+' · '+(entry.before||'—')+' → '+(entry.after||'—')+
            (reel?' · ostatni odczyt: '+(reel[field]||'—'):' · brak aktywnej szpuli')
          if(allowed&&reel&&reel[field]!==entry.before&&reel[field]!==entry.after){
            row.append(button('Zachowaj '+label+' z telefonu',()=>{
              if(confirm('Przy następnej synchronizacji zmienić '+label+' SP-'+entry.id+' z „'+reel[field]+'” na „'+entry.after+'”?'))
                remote('resolve',{id:entry.id,operation:entry.operation,server:reel[field]})
            }))
          }
        }
      }
      row.append(button('Odrzuć zmianę',()=>{
        if(entry.outcome==='retry'&&!confirm('Brak potwierdzenia. Wpis mógł już trafić na serwer. Usunąć go tylko z kolejki telefonu?')) return
        remote('discard',{id:entry.id,operation:entry.operation})
      }))
      rows.append(row)
    }
    for(const reel of data.reels){
      const row=document.createElement('div')
      row.textContent=['SP-'+reel.id,reel.material,reel.name,reel.grams+' g',reel.shelf,reel.slot].filter(Boolean).join(' · ')
      const plan=data.printer?.values?.forecast
      if(data.cached&&data.printer?.phoneResult==='finished'&&plan?.reel===reel.id&&Number.isFinite(plan.after)){
        const amount=Math.abs(plan.after).toLocaleString('pl-PL',{minimumFractionDigits:2,maximumFractionDigits:2})
        row.textContent=['SP-'+reel.id,reel.material,reel.name,plan.slot,reel.shelf].filter(Boolean).join(' · ')
        const estimate=document.createElement('strong')
        estimate.textContent=plan.after<0?'Planowany niedobór '+amount+' g':'Po wydruku około '+amount+' g'
        row.append(document.createElement('br'),estimate,document.createElement('br'),
          'Według planu PC · ostatni stan serwera '+reel.grams.toLocaleString('pl-PL')+' g')
      }
      const pendingHere=queue.filter(x=>x.id===reel.id)
      const measurement=pendingHere.find(x=>x.gross!=null)
      const canAddText=!measurement||(reel.scaleToken&&measurement.scaleToken)
      if(data.writable&&canAddText&&!pendingHere.some(x=>x.gross==null&&!x.memo)){
        const input=document.createElement('input')
        input.setAttribute('aria-label','Lokalizacja SP-'+reel.id)
        input.value=reel.shelf
        input.maxLength=80
        row.append(input,button('Do kolejki',()=>remote('queue',{id:reel.id,after:input.value})))
      }
      if(data.notes&&canAddText&&!pendingHere.some(x=>x.memo)){
        const note=document.createElement('details')
        const summary=document.createElement('summary')
        summary.textContent='Notatka SP-'+reel.id
        const input=document.createElement('textarea')
        input.setAttribute('aria-label',summary.textContent)
        input.value=reel.memo
        input.maxLength=1000
        input.rows=3
        note.append(summary,input,button('Dodaj notatkę do kolejki',()=>remote('memo',{id:reel.id,after:input.value})))
        row.append(note)
      }
      if(data.weighing&&!measurement&&(!pendingHere.length||reel.scaleToken)){
        const label=document.createElement('label')
        label.textContent='Brutto SP-'+reel.id+' (g) · tara '+reel.tare+' g'
        const gross=document.createElement('input')
        gross.type='number'
        gross.step=.01
        gross.min=reel.tare
        gross.max=reel.tare+10000000
        gross.required=true
        label.append(gross)
        row.append(label,button('Dodaj ważenie',()=>{
          if(!gross.reportValidity()) return
          const net=(Math.round(gross.valueAsNumber*100)-Math.round(reel.tare*100))/100
          if(confirm('SP-'+reel.id+' · '+reel.grams+' → '+net+' g netto. Zapisać w kolejce? Czas potwierdzenia będzie czasem pomiaru.'))
            remote('weigh',{id:reel.id,gross:gross.value})
        }))
      }
      rows.append(row)
    }
  }
  function remote(action,data){
    if(busy) return
    stopCamera()
    busy=true
    for(const b of controls) b.disabled=true
    const link=$('#secret').value
    $('#secret').value=''
    rows.replaceChildren()
    status.textContent='Przetwarzanie…'
    mobile.remote(action,data?JSON.stringify(data):link)
  }
  const stopCamera=attachScanner({
    camera:$('#pairCamera'),video:$('#pairFinder'),photo:$('#pairPhoto'),result:status,
    valid:code=>/^spoolpilot:\/\/[0-9.]+:\d+\/[0-9a-f]{64}\/[a-zA-Z0-9_-]{43}$/.test(code),
    invalid:'Nie znaleziono kodu parowania V2.',
    reset:()=>{$('#secret').value=''},
    accept:code=>{
      $('#secret').value=code
      status.textContent='Serwer '+code.split('/')[2]+'. Sprawdź adres i naciśnij Połącz.'
    }
  })
  $('#join').onclick=()=>remote('pair')
  $('#pull').onclick=()=>remote('refresh')
  $('#sync').onclick=()=>remote('sync')
  $('#forget').onclick=()=>{
    if(!pending||confirm('Usunąć dostęp i wszystkie niewysłane zmiany?')) remote('forget')
  }
  box.ontoggle=()=>{
    if(box.open) remote('refresh')
    else {
      stopCamera()
      $('#secret').value=''
      showReceipt(null)
      rows.replaceChildren()
    }
  }
}else{
  const ticket=$('#ticket')
  let expiry
  function clear(){
    clearTimeout(expiry)
    $('#pairCode').replaceChildren()
    ticket.hidden=true
    ticket.value=''
  }
  async function share(action){
    clear()
    for(const b of [$('#invite'),$('#revoke'),$('#writable'),$('#shareNotes'),$('#weighing'),$('#shareTelemetry')]) b.disabled=true
    try{
      const response=await fetch('/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Database':window.databaseEpoch??''},body:JSON.stringify({writable:$('#writable').checked,notes:$('#shareNotes').checked,weighing:$('#weighing').checked,telemetry:$('#shareTelemetry').checked})})
      if(!response.ok) throw Error()
      const data=await response.json()
      if(data.link&&box.open){
        const permissions=[$('#writable').checked?'zmiana lokalizacji':'',$('#shareNotes').checked?'odczyt i zmiana notatek':'',$('#weighing').checked?'ważenie':'',$('#shareTelemetry').checked?'stan drukarki':''].filter(Boolean)
        status.textContent=permissions.length?'Link · '+permissions.join(' i ')+'.':'Link tylko do odczytu.'
        $('#weighing').checked=false
        $('#shareTelemetry').checked=false
        $('#writable').checked=false
        $('#shareNotes').checked=false
        $('#pairCode').replaceChildren(graphic(data.link))
        ticket.value=data.link
        ticket.hidden=false
        ticket.select()
        status.textContent+=' Skopiuj zaznaczony link.'
        expiry=setTimeout(()=>{clear();status.textContent='Link wygasł.'},300000)
      }else if(data.ok) status.textContent='Dostępy cofnięte.'
    }catch{status.textContent='Nie można zmienić dostępu.'}
    finally{for(const b of [$('#invite'),$('#revoke'),$('#writable'),$('#shareNotes'),$('#weighing'),$('#shareTelemetry')]) b.disabled=false}
  }
  box.ontoggle=()=>{if(!box.open){clear();status.textContent=''}}
  $('#invite').onclick=()=>share('invite')
  $('#revoke').onclick=()=>share('revoke')
  fetch('/sharing').then(r=>r.json()).then(data=>{
    if(data.enabled) box.hidden=$('#desktopPair').hidden=false
  }).catch(()=>{})
}
