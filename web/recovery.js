import {repair} from './repair.js'
const $=s=>document.querySelector(s)
const mobile=window.SpoolPilotMobile
const status=$('#backupStatus')
const apply=$('#restoreBackup')
const file=$('#backupFile')
let preview=null
const setBackup=repair(request)

function summary(d){
  const where=mobile?'lokalna baza telefonu':'lokalna baza serwera'
  return ['Cel: '+where,'Aktywne szpule: '+d.active,
    'Masa aktywnych szpul: '+d.grams.toLocaleString('pl-PL')+' g',
    'Ulubione wydruki: '+d.favorites,'Otwarte zakupy: '+d.openOrders,
    'Niezakończone zadania LAN: '+d.unfinished,
    d.stations?'Profile drukarek · '+d.stations+' (po odtworzeniu uzupełnij adresy i numery seryjne)':'',
    d.defaults?.price!=null?d.defaults.price+' zł/kg':'',
    d.defaults?.rate!=null?d.defaults.rate+' zł/kWh':'',
    d.defaults?.watts!=null?d.defaults.watts+' W':''].filter(Boolean).join(' · ')
}

async function request(action,body='{}',ticket){
  const headers={'Content-Type':'application/json','X-Database':window.databaseEpoch??''}
  if(ticket) headers['X-Preview']=ticket
  const data=mobile?JSON.parse(action==='/recover'
    ?mobile.recover(body,window.databaseEpoch??'',ticket??'')
    :mobile.request(action,body,window.databaseEpoch??'')):
    await (await fetch(action,{method:'POST',headers,body})).json()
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
    if(!preview?.target) status.textContent='Sprawdź zapisany plik w podglądzie poniżej.'
  }catch(e){status.textContent=e.message}
  finally{$('#backup').disabled=false}
}

const panel=$('#replacePanel'), safety=$('#safetyFile'), safetyStatus=$('#safetyStatus')
const word=$('#replaceConfirm'), replace=$('#replaceBackup')
word.oninput=()=>{replace.disabled=!preview?.proof||word.value!=='ZASTĄP'}
safety.onchange=async()=>{
  const selected=safety.files[0], candidate=preview
  if(!candidate?.target) return
  candidate.proof=null
  word.value=safetyStatus.textContent=''
  replace.disabled=true
  if(!selected) return
  try{
    safety.disabled=true
    if(selected.size>16*1024*1024) throw Error('Limit kopii to 16 MiB.')
    const verified=await request('/preview',await selected.text())
    if(candidate!==preview) return
    if(verified.target!==candidate.target||verified.ticket===null)
      throw Error('Zmieniły się dane lub stan drukarki. Ponów podgląd.')
    if(verified.source!==candidate.target) throw Error('Plik nie odpowiada obecnej bazie.')
    candidate.proof=verified.proof
    safetyStatus.textContent='Kopia obecnej bazy zgodna.'
    word.oninput()
  }catch(e){if(candidate===preview) safetyStatus.textContent=e.message}
  finally{safety.disabled=false;safety.value=''}
}
replace.onclick=async()=>{
  if(!preview?.proof||word.value!=='ZASTĄP'||!confirm(mobile?'Zastąpić całą lokalną bazę telefonu wybraną kopią?':'Zastąpić wszystkie dane serwera wybraną kopią i odłączyć telefony?')) return
  try{
    replace.disabled=safety.disabled=file.disabled=true
    const {text:document,target,proof,ticket}=preview
    const result=await request('/replace',JSON.stringify({document,target,proof,ticket,confirm:word.value}),ticket)
    if(result.restored) location.reload()
  }catch(e){status.textContent=e.message;panel.hidden=true;preview=null}
  finally{safety.disabled=file.disabled=false}
}

file.onchange=async()=>{
  const selected=file.files[0]
  preview=null
  panel.hidden=replace.disabled=true
  word.value=safetyStatus.textContent=''
  setBackup(null)
  apply.hidden=true
  status.textContent=''
  if(!selected) return
  try{
    if(selected.size>16*1024*1024) throw Error('Limit kopii to 16 MiB.')
    file.disabled=true
    const text=await selected.text()
    const {counts:c,created,empty,backup,details,blocked,ticket,target,current,obstacle}=await request('/preview',text)
    setBackup(backup)
    status.textContent=[new Date(created).toLocaleString('pl-PL'),summary(details),
      'Szpule: '+c.reels+' (archiwum: '+c.archive+')','Wydruki: '+c.jobs,'Cykle: '+c.drying,
      'Pozycje zakupowe z historią: '+c.shopping,'Zadania LAN: '+c.runs,'Odczyty zmian podajników: '+c.feed_events,
      'Drukarki w serwisie: '+c.equipment,'Zadania: '+c.schedules,'Wpisy serwisu: '+c.service_log,
      blocked||(empty?'Możesz odtworzyć tę kopię.':obstacle||'Kopia różni się od bieżących danych.')].join(' · ')
    if(empty&&!blocked){
      preview={text,ticket}
      apply.hidden=false
    }else if(!blocked&&!obstacle){
      preview={text,ticket,target}
      $('#replaceCurrent').textContent='Przed zmianą · '+summary(current)
      panel.hidden=false
    }
  }catch(e){status.textContent=e.message}
  finally{file.disabled=false;file.value=''}
}

apply.onclick=async()=>{
  if(!preview||!confirm('Odtworzyć wybraną kopię w pustej bazie V2 na tym urządzeniu?')) return
  try{
    apply.disabled=file.disabled=true
    const result=await request('/recover',preview.text,preview.ticket)
    if(result.restored) location.reload()
  }catch(e){status.textContent=e.message;apply.hidden=true;preview=null}
  finally{apply.disabled=file.disabled=false}
}

const legacyFile=$('#legacyFile'), legacyStatus=$('#legacyStatus'), importButton=$('#applyLegacy')
const reportNames={
  renumbered:'Zmienione numery szpul',
  creation_dates:'Wydruki z datą utworzenia zamiast zakończenia',
  cost_defaults:'Domyślne ustawienia kosztów',dry_intervals:'Odstępy kontroli suszenia',refills:'Wkłady',reserves:'Progi zapasu',skipped_settings:'Pominięte ustawienia',
  weigh_dates:'Daty ważeń',invalid_weigh_dates:'Błędne daty ważeń',
  repeated_cloud_ids:'Powtórzenia ID Cloud',cloud_ids:'Rozpoznane zadania Cloud',invalid_cloud_ids:'Błędne identyfikatory Cloud',
  single_spool:'Wydruki z pojedynczym przypisaniem',active:'Aktywne szpule', archived:'Archiwum', slots:'Podajniki', prints:'Wydruki',
  drying:'Cykle suszenia', shopping:'Pozycje zakupowe', editable_jobs:'Wydruki z korektą',
  with_plan:'Z zapisaną masą planowaną',invalid_plan:'Pominięte niepoprawne masy planu',
  below_plan:'Udane wydruki z zużyciem poniżej planu',
  file_without_plan:'Archiwum 3MF bez masy planowanej',
  material_conflicts:'Wydruki z niezgodnym materiałem · sprawdź w historii',
  readonly_jobs:'Rozliczenia tylko do odczytu', summary_only:'Tylko podsumowania',
  history_only_lines:'Korekta tylko w historii', derived_mass:'Masa wyliczona z zużycia',
  missing_price:'Brak ceny szpuli', missing_cost:'Niepełny koszt wydruku',
  unknown_color:'Zastępczy kolor', undated:'Brak daty wydruku',
  missing_links:'Brak powiązania', skipped_supply:'Pominięte zakupy i suszenie',
  locked_slots:'Blokady podajników',linked_tags:'Powiązane RFID',skipped_tags:'Pominięte RFID',
  service_tasks:'Zadania serwisowe', service_logs:'Wpisy serwisu', detached_logs:'Wpisy bez zadania',
  unknown_meters:'Brak licznika godzin', unsupported_sections:'Pominięte sekcje'
}
function idLookup(ids){
  const area=document.createElement('section')
  area.id='legacyLookup'
  const label=document.createElement('label')
  label.textContent='Numer szpuli w eksporcie 20.0.3'
  const input=document.createElement('input')
  input.type='search'
  input.placeholder='np. 34 lub -27'
  input.autocomplete='off'
  label.append(input)
  const output=document.createElement('output')
  const note=document.createElement('p')
  note.textContent='Numery dotyczą tego podglądu. Po imporcie sprawdź każdą starą etykietę przed ważeniem lub rozliczeniem.'
  input.oninput=()=>{
    const old=input.value.trim()
    output.textContent=!old?'':Object.prototype.hasOwnProperty.call(ids,old)?
      'Po imporcie V2 · SP-'+ids[old]:'Brak numeru w eksporcie.'
  }
  area.append(label,output,note)
  return area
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
      if(result.report[key]&&!['cost_defaults','dry_intervals','refills','reserves','active','archived','slots','prints','drying','shopping','editable_jobs','service_tasks','service_logs','locked_slots','linked_tags','weigh_dates','cloud_ids','single_spool'].includes(key))
        row.className='review'
      row.append(name,count)
      panel.append(row)
    }
    const totals=document.createElement('p')
    totals.textContent=summary(result.details)
    const verified=document.createElement('p')
    verified.id='verifiedImport'
    const v=result.report.verified
    const grams=x=>x.toLocaleString('pl-PL')+' g'
    const cost=(amount,missing)=>amount.toLocaleString('pl-PL',{minimumFractionDigits:2})+' zł'+
      (missing?' (brak danych dla '+missing+' wydr.)':'')
    verified.textContent=['Sprawdzono masy i koszty z eksportem','Aktywne '+grams(v.active_g),
      'Archiwum '+grams(v.archived_g),'Wydruki '+grams(v.printed_g),
      'Znane koszty materiału '+cost(v.material_pln,v.missing_material),
      'Znane koszty energii '+cost(v.energy_pln,v.missing_energy)].join(' · ')
    if(result.report.active+result.report.archived) panel.prepend(idLookup(result.report.spool_ids))
    panel.prepend(totals,verified)
    staged=result.document?result:null
    legacyStatus.textContent=result.blocked||(staged?'Sprawdź raport przed importem.':'Baza była już używana. Dostępny tylko podgląd.')
    importButton.hidden=!staged
  }catch(e){legacyStatus.textContent=e.message}
  finally{legacyFile.disabled=false;legacyFile.value=''}
}
importButton.onclick=async()=>{
  if(!staged||!confirm('Zaimportować obsługiwane dane z raportu do pustej bazy V2?')) return
  try{
    importButton.disabled=legacyFile.disabled=true
    const result=await request('/recover',staged.document,staged.ticket)
    if(result.restored) location.reload()
  }catch(e){legacyStatus.textContent=e.message;importButton.hidden=true;staged=null}
  finally{importButton.disabled=legacyFile.disabled=false}
}
