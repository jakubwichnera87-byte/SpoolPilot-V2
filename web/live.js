const panel=document.querySelector('#live')
const readings=document.querySelector('#readings')
const link=document.querySelector('#link')
const statuses={disabled:'Monitor wyłączony',offline:'Brak połączenia',connecting:'Łączenie…',denied:'Odmowa dostępu',
  stale:'Brak aktualnych danych',receiving:'Odbieram dane',waiting:'Czekam na pomiar'}
const phases={IDLE:'Gotowa',RUNNING:'Drukowanie',PAUSE:'Pauza',FINISH:'Ukończono',
  PREPARE:'Przygotowanie',FAILED:'Błąd'}
function line(tag,text){
  const element=document.createElement(tag)
  element.textContent=text
  readings.append(element)
  return element
}
function render({status,age,values:v,captureError,unconfirmedPrint,etaMs,time,source}){
  document.querySelector('#liveSource').textContent=source==='cloud'?'Bambu Cloud · MQTT':'Drukarka LAN'
  cloudActive=source==='cloud'&&status!=='disabled'
  const alert=document.querySelector('#printUnknown')
  if(unconfirmedPrint!=null) alert.hidden=!unconfirmedPrint
  panel.hidden=status==='disabled'&&alert.hidden
  link.textContent=(statuses[status]??'')+(age==null?'':' · ostatni raport '+age+' s temu')
  readings.replaceChildren()
  if(captureError) line('b','Błąd zapisu przebiegu LAN. Sprawdź bazę i kolejność szpul.')
  const show=status==='receiving'&&Object.keys(v.slots??{}).length>0
  document.querySelector('#rfid').hidden=!show
  if(!show) document.querySelector('#tagOptions').replaceChildren()
  if(status!=='receiving') return
  const cooling=v.state==='RUNNING'&&v.cooling
  line('h2',[cooling?'Chłodzenie':phases[v.state]??v.state,v.name].filter(Boolean).join(' · '))
  if(cooling){
    line('p','Grzałki wyłączone. Czekam na wynik wydruku.'+(v.mc_percent==null?'':' Drukarka podaje '+v.mc_percent+'%.'))
  }else if(v.mc_percent!=null){
    const progress=document.createElement('progress')
    progress.max=100
    progress.value=v.mc_percent
    progress.setAttribute('aria-label','Postęp wydruku')
    readings.append(progress)
    line('b',v.mc_percent+'%')
  }
  if(v.platePlan){
    const plan=v.platePlan
    const issue={reading:'Pobieram plan z drukarki…',plate:'Sprawdź numer płyty',layers:'Brak zgodnej liczby warstw',
      login:'Drukarka odrzuciła logowanie. Sprawdź kod LAN i połącz ponownie.',
      access:'Brak dostępu do pliku po zalogowaniu.',certificate:'Sprawdź certyfikat drukarki i połącz ponownie.',
      ambiguous:'Dwa pliki pasują do tego zadania. Wybierz właściwy plik w planerze.',
      identity:'Suma kontrolna pliku różni się od zapowiedzi z Bambu Studio.',missing:'Brak pliku w drukarce',transfer:'Nie udało się pobrać planu',weight:'Brak masy w pliku'}
    line('p',plan.grams?'Plan całej płyty'+(plan.plate?' nr '+plan.plate:'')+' · '+plan.grams.toLocaleString('pl-PL',{minimumFractionDigits:2})+' g · FTPS':
      'FTPS · '+(issue[plan.reason]??'Brak planu'))
    if(plan.skipped&&plan.grams) line('p','Plan sprzed pominięcia obiektów. Sprawdź rozliczenie.')
    if(plan.startGrams!=null){
      const grams=n=>n.toLocaleString('pl-PL',{minimumFractionDigits:2})
      line('p','Szacowane zużycie od początku druku · '+grams(plan.startGrams)+' g na początku warstwy '+v.layer_num+
        ' · '+grams(plan.endGrams)+' g po tej warstwie')
    }
  }
  const mass=n=>n.toLocaleString('pl-PL',{minimumFractionDigits:2,maximumFractionDigits:2})+' g'
  if(v.cloudPlan){
    const plan=v.cloudPlan
    const reasons={reading:'Pobieram masę płyty…',weight:'Brak masy płyty w raporcie',missing:'Brak raportu dla tego zadania',
      unavailable:'Nie udało się odczytać masy z konta',ambiguous:'Niejednoznaczny identyfikator zadania',
      conflict:'Niezgodne dane materiału lub sumy mas'}
    line('p','Bambu Cloud · '+(plan.grams?'plan płyty '+mass(plan.grams):reasons[plan.reason]??'Brak planu'))
    if(plan.skipped) line('p','Pominięto obiekty. Plan całej płyty wymaga korekty.')
    else if(plan.slotGrams) line('p','Plan AMS · '+Object.entries(plan.slotGrams).map(([slot,g])=>slot+' '+mass(g)).join(' · '))
    else if(plan.grams&&!v.forecast) line('p','Sprawdź podział na szpule w Historii.')
  }
  if(v.pairedPlan){
    const paired=v.pairedPlan
    if(paired.studio) line('p','Bambu Studio · lokalny plan '+mass(paired.planned))
    line('p','Plan z serwera zapisany na telefonie · '+paired.slot+
      (paired.after>=0?' · po wydruku około '+mass(paired.after):' · niedobór '+mass(-paired.after)))
  }
  if(v.forecast){
    const f=v.forecast
    const warnings={slot:'Aktywny podajnik różni się od planu.',material:'Materiał szpuli nie zgadza się z planem.',
      verify:'Sprawdź przypisanie szpuli, zmiany podajników i ważenia.'}
    if(f.reason) line('b',warnings[f.reason])
    else{
      if(f.studio) line('p','Bambu Studio · lokalny plan '+mass(f.planned)+' · sprawdź przypisanie przed rozliczeniem.')
      line('b',(f.cached?'Według planu z serwera · ':'')+f.slot+' · SP-'+f.reel+(f.cached?' · przed drukiem ':' · w magazynie ')+mass(f.before)+
        (f.after<0?' · zabraknie około '+mass(-f.after):' · po wydruku około '+mass(f.after)))
      if(f.after>=0&&f.after<=5) line('p','Zapas do 5 g. Sprawdź szpulę.')
    }
  }
  const metrics=[]
  if(v.layer_num!=null) metrics.push('Warstwa '+v.layer_num+' / '+(v.total_layer_num??'—'))
  if(!cooling&&v.state==='RUNNING'&&v.mc_remaining_time!=null){
    metrics.push(v.mc_remaining_time===0?'Pozostało mniej niż minutę':'Pozostało '+v.mc_remaining_time+' min')
    if(etaMs>time){
      const end=new Date(etaMs)
      const options={hour:'2-digit',minute:'2-digit'}
      if(end.toDateString()!==new Date(time).toDateString()) Object.assign(options,{day:'2-digit',month:'2-digit'})
      metrics.push('Koniec ok. '+end.toLocaleString('pl-PL',options))
    }
  }
  for(const [key,title] of [['nozzle','Dysza'],['bed','Stół'],['chamber','Komora']]){
    const temp=v[key+'_temper']
    if(temp!=null) metrics.push(title+' '+temp+' °C')
  }
  line('p',metrics.join(' · '))
  for(const [bank,unit] of Object.entries(v.units??{})){
    const info=['AMS '+bank]
    if(unit.temp!=null) info.push(unit.temp+' °C')
    if(unit.humidity!=null) info.push('wilgotność '+unit.humidity+'/5')
    line('p',info.join(' · '))
  }
  const slots={...v.slots}
  if(v.external) slots.EXT=v.external
  if(v.active) line('b','Aktywny podajnik · '+v.active)
  for(const [key,slot] of Object.entries(slots)){
    const product=[slot.material,slot.variant].filter(Boolean).join(' ')
    const shade=slot.colorName?(slot.exactColor?'':'≈ ')+slot.colorName:''
    const row=line('div',[key,product,shade,slot.color?'#'+slot.color:'',slot.remain==null?'':slot.remain+'%'].filter(Boolean).join(' · '))
    if(slot.color){
      const chip=document.createElement('span')
      chip.className='swatch'
      chip.style.backgroundColor='#'+slot.color
      row.prepend(chip)
    }
  }
}
const mobile=window.SpoolPilotMobile
const form=document.querySelector('#printerForm'), stop=document.querySelector('#stopLAN')
const message=document.querySelector('#lanMessage'), submit=form.querySelector('button')
document.querySelector('#directLAN').hidden=false
const toggle=document.querySelector('#toggleLAN')
if(mobile){
  const outcomes=document.querySelector('#outcomes')
  outcomes.checked=mobile.outcomeSetting()
  outcomes.onchange=()=>mobile.outcomes(outcomes.checked)
  toggle.onclick=()=>mobile.background(!mobile.monitoring())
  document.querySelector('#sessionNote').append(' Android może przerwać pracę w tle.')
}
let timer,request=0,waitForMonitor,cloudActive=false
async function poll(){
  clearTimeout(timer)
  const ticket=++request
  let delay=3000
  try{
    let report
    if(mobile) report=JSON.parse(mobile.readings())
    else{
      const response=await fetch('/telemetry',{signal:AbortSignal.timeout(4000)})
      if(!response.ok) throw Error()
      report=await response.json()
    }
    if(ticket!==request) return
    render(report)
    form.hidden=report.status!=='disabled'
    stop.hidden=!form.hidden
    document.querySelector('#lanBackground').hidden=!mobile||stop.hidden
    if(mobile) toggle.textContent=mobile.monitoring()?'Wyłącz monitorowanie w tle':'Monitoruj w tle'
    document.querySelector('#savedProfile').hidden=form.hidden||!report.saved
    if(form.hidden) message.textContent=link.textContent+(report.saveError?' · Nie udało się zapisać ustawień.':
      report.saved&&report.source==='lan'?' · Zapisane połączenie dostępne':'')
    if(!mobile&&!form.hidden) delay=15000
  }catch{
    if(ticket===request&&!panel.hidden) render({status:'offline'})
  }finally{
    if(ticket===request) timer=setTimeout(poll,delay)
  }
}
let pendingLAN
const reuse=document.querySelector('#reusePrinter'),forget=document.querySelector('#forgetPrinter')
window.printerResult=error=>{
  const pending=pendingLAN
  pendingLAN=null
  if(typeof error==='string'&&error.startsWith('{')){
    try{
      const answer=JSON.parse(error)
      if(answer.fingerprint&&answer.pem&&pending){
        if(confirm('Drukarka '+pending.serial+' · '+pending.host+'\nSHA-256\n'+answer.fingerprint+
          '\nCzy odcisk zgadza się z certyfikatem Twojej drukarki?')){
          return connect({...pending,pem:answer.pem})
        }
        error='Przerwano. Kod LAN nie został wysłany do drukarki.'
      }else if(answer.forgotten) error='Usunięto zapisane połączenie.'
      else error='Nie rozpoznano odpowiedzi drukarki.'
    }catch{error='Sprawdź dane drukarki.'}
  }
  reuse.disabled=forget.disabled=false
  const settle=waitForMonitor
  waitForMonitor=null
  if(settle) settle(error)
  stop.disabled=submit.disabled=false
  message.textContent=error
  poll()
}
async function connect(data){
  reuse.disabled=forget.disabled=stop.disabled=submit.disabled=true
  if(mobile){
    mobile.printer(data?JSON.stringify({...data,epoch:window.databaseEpoch??''}):'')
    return
  }
  try{
    const reply=await fetch('/lan',{method:'POST',headers:{'Content-Type':'application/json',
      'X-Database':window.databaseEpoch??''},body:JSON.stringify(data??{stop:true})})
    const result=await reply.json()
    window.printerResult(result.error??(result.fingerprint||result.forgotten?JSON.stringify(result):''))
  }catch{window.printerResult('Nie udało się potwierdzić stanu połączenia LAN.')}
}
window.cloudMonitor=(settings)=>new Promise((resolve,reject)=>{
  if(!settings&&!cloudActive) return resolve()
  if(stop.disabled||submit.disabled||waitForMonitor) return reject(Error('Trwa zmiana połączenia.'))
  waitForMonitor=error=>{
    if(error) return reject(Error(error))
    cloudActive=!!settings
    resolve()
  }
  connect(settings)
})
form.onsubmit=async e=>{
  e.preventDefault()
  if(submit.disabled) return
  submit.disabled=true
  const data=Object.fromEntries(new FormData(form))
  form.elements.code.value=''
  form.elements.pem.value=''
  try{
    data.remember=form.elements.remember.checked
    if(!data.pem.size){
      delete data.pem
      pendingLAN=data
      message.textContent='Pobieram certyfikat drukarki…'
      return connect({mode:'certificate',host:data.host,serial:data.serial})
    }
    if(data.pem.size>12000) throw Error()
    data.pem=await data.pem.text()
    await connect(data)
  }catch{window.printerResult('Wybierz certyfikat drukarki PEM do 12 kB.')}
}
reuse.onclick=()=>connect({mode:'saved'})
forget.onclick=()=>{if(confirm('Usunąć zapisane dane połączenia LAN z tego urządzenia?')) connect({mode:'forget'})}
stop.onclick=()=>connect(null)
poll()
