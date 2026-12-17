import {repair} from './repair.js'
const $=s=>document.querySelector(s)
const mobile=window.SpoolPilotMobile
const status=$('#backupStatus')
const apply=$('#restoreBackup')
const file=$('#backupFile')
let preview=null
const setBackup=repair(request)

async function request(action,body='{}'){
  const data=mobile?JSON.parse(mobile.request(action,body)):
    await (await fetch(action,{method:'POST',headers:{'Content-Type':'application/json'},body})).json()
  if(data.error) throw Error(data.error)
  return data
}

$('#backup').onclick=async()=>{
  try{
    $('#backup').disabled=true
    const {document:text}=await request('/backup')
    if(mobile) mobile.saveBackup(text)
    else{
      const a=document.createElement('a')
      a.href=URL.createObjectURL(new Blob([text],{type:'application/json'}))
      a.download='SpoolPilot-V2-'+new Date().toISOString().replaceAll(':','-')+'.json'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),1000)
    }
    status.textContent='Sprawdź zapisany plik w podglądzie poniżej.'
  }catch(e){status.textContent=e.message}
  finally{$('#backup').disabled=false}
}

file.onchange=async()=>{
  const selected=file.files[0]
  preview=null
  setBackup(null)
  apply.hidden=true
  status.textContent=''
  if(!selected) return
  try{
    if(selected.size>16*1024*1024) throw Error('Limit kopii to 16 MiB.')
    file.disabled=true
    const text=await selected.text()
    const {counts:c,created,empty,backup}=await request('/preview',text)
    setBackup(backup)
    status.textContent=[new Date(created).toLocaleString('pl-PL'),
      'Szpule: '+c.reels+' (archiwum: '+c.archive+')','Wydruki: '+c.jobs,'Cykle: '+c.drying,
      'Pozycje zakupowe z historią: '+c.shopping,'Zadania LAN: '+c.runs,'Odczyty zmian podajników: '+c.feed_events,
      'Drukarki w serwisie: '+c.equipment,'Zadania: '+c.schedules,'Wpisy serwisu: '+c.service_log,
      empty?'Możesz odtworzyć tę kopię.':'Baza była już używana. Dostępny tylko podgląd.'].join(' · ')
    if(empty){
      preview=text
      apply.hidden=false
    }
  }catch(e){status.textContent=e.message}
  finally{file.disabled=false}
}

apply.onclick=async()=>{
  if(!preview||!confirm('Odtworzyć wybraną kopię w pustej bazie V2 na tym urządzeniu?')) return
  try{
    apply.disabled=file.disabled=true
    const result=await request('/recover',preview)
    if(result.restored) location.reload()
  }catch(e){status.textContent=e.message}
  finally{apply.disabled=file.disabled=false}
}

const legacyFile=$('#legacyFile'), legacyStatus=$('#legacyStatus'), importButton=$('#applyLegacy')
const reportNames={
  weigh_dates:'Daty ważeń',invalid_weigh_dates:'Błędne daty ważeń',
  cloud_ids:'Rozpoznane zadania Cloud',invalid_cloud_ids:'Błędne identyfikatory Cloud',
  single_spool:'Wydruki z pojedynczym przypisaniem',active:'Aktywne szpule', archived:'Archiwum', slots:'Podajniki', prints:'Wydruki',
  drying:'Cykle suszenia', shopping:'Pozycje zakupowe', editable_jobs:'Wydruki z korektą',
  readonly_jobs:'Rozliczenia tylko do odczytu', summary_only:'Tylko podsumowania',
  history_only_lines:'Korekta tylko w historii', derived_mass:'Masa wyliczona z zużycia',
  missing_price:'Brak ceny szpuli', missing_cost:'Niepełny koszt wydruku',
  unknown_color:'Zastępczy kolor', undated:'Brak daty wydruku',
  missing_links:'Brak powiązania', skipped_supply:'Pominięte zakupy i suszenie',
  locked_slots:'Blokady podajników',linked_tags:'Powiązane RFID',skipped_tags:'Pominięte RFID',
  service_tasks:'Zadania serwisowe', service_logs:'Wpisy serwisu', detached_logs:'Wpisy bez zadania',
  unknown_meters:'Brak licznika godzin', unsupported_sections:'Pominięte sekcje'
}
let staged=null
legacyFile.onchange=async()=>{
  const selected=legacyFile.files[0]
  const panel=$('#legacyReport')
  panel.replaceChildren()
  staged=null
  importButton.hidden=true
  legacyStatus.textContent=''
  if(!selected) return
  try{
    if(selected.size>16*1024*1024) throw Error('Limit eksportu to 16 MiB.')
    legacyFile.disabled=true
    legacyStatus.textContent='Sprawdzanie eksportu…'
    const result=await request('/legacy-preview',await selected.text())
    for(const [key,name] of Object.entries(reportNames)){
      const row=document.createElement('div')
      const count=document.createElement('b')
      count.dataset.metric=key
      count.textContent=result.report[key]
      if(result.report[key]&&!['active','archived','slots','prints','drying','shopping','editable_jobs','service_tasks','service_logs','locked_slots','linked_tags','weigh_dates','cloud_ids','single_spool'].includes(key))
        row.className='review'
      row.append(name,count)
      panel.append(row)
    }
    staged=result.document
    legacyStatus.textContent=staged?'Sprawdź raport przed importem.':'Baza była już używana. Dostępny tylko podgląd.'
    importButton.hidden=!staged
  }catch(e){legacyStatus.textContent=e.message}
  finally{legacyFile.disabled=false;legacyFile.value=''}
}
importButton.onclick=async()=>{
  if(!staged||!confirm('Zaimportować obsługiwane dane z raportu do pustej bazy V2?')) return
  try{
    importButton.disabled=legacyFile.disabled=true
    const result=await request('/recover',staged)
    if(result.restored) location.reload()
  }catch(e){legacyStatus.textContent=e.message}
  finally{importButton.disabled=legacyFile.disabled=false}
}
