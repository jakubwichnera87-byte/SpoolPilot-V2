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
function render({status,age,values:v,captureError,unconfirmedPrint,etaMs,time}){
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
  line('h2',[phases[v.state]??v.state,v.name].filter(Boolean).join(' · '))
  if(v.mc_percent!=null){
    const progress=document.createElement('progress')
    progress.max=100
    progress.value=v.mc_percent
    progress.setAttribute('aria-label','Postęp wydruku')
    readings.append(progress)
    line('b',v.mc_percent+'%')
  }
  const metrics=[]
  if(v.layer_num!=null) metrics.push('Warstwa '+v.layer_num+' / '+(v.total_layer_num??'—'))
  if(v.state==='RUNNING'&&v.mc_remaining_time!=null){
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
async function poll(){
  // Slow down only after an explicit disabled status. A failed initial
  // request must recover even while the panel is still hidden.
  let delay=3000
  try{
    const response=await fetch('/telemetry',{signal:AbortSignal.timeout(4000)})
    if(!response.ok) throw Error()
    const report=await response.json()
    render(report)
    if(report.status==='disabled') delay=15000
  }catch{
    if(!panel.hidden) render({status:'offline'})
  }finally{
    setTimeout(poll,delay)
  }
}
const mobile=window.SpoolPilotMobile
if(!mobile) poll()
else{
  const form=document.querySelector('#printerForm'), stop=document.querySelector('#stopLAN')
  const message=document.querySelector('#lanMessage'), submit=form.querySelector('button')
  document.querySelector('#directLAN').hidden=false
  const toggle=document.querySelector('#toggleLAN')
  toggle.onclick=()=>mobile.background(!mobile.monitoring())
  function update(){
    const report=JSON.parse(mobile.readings())
    render(report)
    form.hidden=report.status!=='disabled'
    stop.hidden=!form.hidden
    document.querySelector('#lanBackground').hidden=stop.hidden
    toggle.textContent=mobile.monitoring()?'Wyłącz monitorowanie w tle':'Monitoruj w tle'
    if(form.hidden) message.textContent=link.textContent
  }
  window.printerResult=error=>{
    stop.disabled=submit.disabled=false
    message.textContent=error
    update()
  }
  form.onsubmit=async e=>{
    e.preventDefault()
    if(submit.disabled) return
    submit.disabled=true
    const data=Object.fromEntries(new FormData(form))
    form.elements.code.value=''
    try{
      if(!data.pem.size||data.pem.size>12000) throw Error()
      data.pem=await data.pem.text()
      mobile.printer(JSON.stringify(data))
    }catch{window.printerResult('Wybierz certyfikat drukarki PEM do 12 kB.')}
  }
  stop.onclick=()=>{
    stop.disabled=true
    mobile.printer('')
  }
  update()
  setInterval(update,3000)
}
