const $=s=>document.querySelector(s)
const mobile=window.SpoolPilotMobile
const status=$('#backupStatus')
const apply=$('#restoreBackup')
const file=$('#backupFile')
let preview=null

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
  apply.hidden=true
  status.textContent=''
  if(!selected) return
  try{
    if(selected.size>16*1024*1024) throw Error('Limit kopii to 16 MiB.')
    file.disabled=true
    const text=await selected.text()
    const {counts:c,created,empty}=await request('/preview',text)
    status.textContent=[new Date(created).toLocaleString('pl-PL'),
      'Szpule: '+c.reels+' (archiwum: '+c.archive+')','Wydruki: '+c.jobs,'Cykle: '+c.drying,
      'Pozycje zakupowe z historią: '+c.shopping,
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
