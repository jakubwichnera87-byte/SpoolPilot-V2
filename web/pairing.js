const $=s=>document.querySelector(s)
const status=$('#pairStatus')
const mobile=window.SpoolPilotMobile
const box=$('#pairing')
if(mobile){
  box.hidden=$('#mobilePair').hidden=false
  $('#pairSummary').textContent='Magazyn serwera · tylko odczyt'
  const controls=document.querySelectorAll('#mobilePair button')
  const rows=$('#remoteItems')
  window.pairResult=raw=>{
    const data=JSON.parse(raw)
    for(const button of controls) button.disabled=false
    rows.replaceChildren()
    if(data.error) status.textContent=data.error
    else if(!data.paired) status.textContent='Brak sparowanego serwera'
    else{
      status.textContent=data.host+' · '+data.reels.length+' szpul · '+new Date().toLocaleTimeString('pl-PL')
      for(const reel of data.reels){
        const row=document.createElement('p')
        row.textContent=['SP-'+reel.id,reel.material,reel.name,reel.grams+' g',reel.shelf,reel.slot].filter(Boolean).join(' · ')
        rows.append(row)
      }
    }
  }
  function remote(action){
    for(const button of controls) button.disabled=true
    const link=$('#secret').value
    $('#secret').value=''
    rows.replaceChildren()
    status.textContent='Sprawdzam połączenie…'
    mobile.remote(action,link)
  }
  $('#join').onclick=()=>remote('pair')
  $('#pull').onclick=()=>remote('refresh')
  $('#forget').onclick=()=>remote('forget')
  box.ontoggle=()=>{
    if(box.open) remote('refresh')
    else rows.replaceChildren()
  }
}else{
  const ticket=$('#ticket')
  let expiry
  function clear(){
    clearTimeout(expiry)
    ticket.hidden=true
    ticket.value=''
  }
  async function share(action){
    clear()
    for(const b of [$('#invite'),$('#revoke')]) b.disabled=true
    try{
      const response=await fetch('/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})
      if(!response.ok) throw Error()
      const data=await response.json()
      if(data.link&&box.open){
        ticket.value=data.link
        ticket.hidden=false
        ticket.select()
        status.textContent='Skopiuj zaznaczony link.'
        expiry=setTimeout(()=>{clear();status.textContent='Link wygasł.'},300000)
      }else if(data.ok) status.textContent='Dostępy cofnięte.'
    }catch{status.textContent='Nie można zmienić dostępu.'}
    finally{for(const b of [$('#invite'),$('#revoke')]) b.disabled=false}
  }
  box.ontoggle=()=>{if(!box.open){clear();status.textContent=''}}
  $('#invite').onclick=()=>share('invite')
  $('#revoke').onclick=()=>share('revoke')
  fetch('/sharing').then(r=>r.json()).then(data=>{
    if(data.enabled) box.hidden=$('#desktopPair').hidden=false
  }).catch(()=>{})
}
