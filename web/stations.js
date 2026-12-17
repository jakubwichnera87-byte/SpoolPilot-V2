const $=s=>document.querySelector(s)
export function stations(api,slots){
  const form=$('#stationForm'),fields=form.elements
  const picker=$('#chooseStation'),settings=$('#stationSettings'),status=$('#stationMessage')
  let selected,profiles=[],editing,adopt=false,saving=false
  async function send(data,message=status){
    if(saving) return
    saving=true
    message.textContent='Zapisywanie…'
    try{
      const answer=await api('/station',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
      const result=await answer.json()
      if(!result.ok) throw Error(result.error||'Błąd zapisu.')
      if(message===status){
        try{sessionStorage.setItem('stationsOpen','1')}catch{}
      }
      location.reload()
    }catch(error){
      message.textContent=error.message
      saving=false
    }
  }
  function show(){
    $('#settings').click()
    settings.open=true
    settings.scrollIntoView({block:'start'})
  }
  $('#manageStations').onclick=show
  function select(profile,message){
    if(confirm('Aktywować drukarkę „'+profile.label+'” razem z jej podajnikami? Strona zostanie odświeżona.'))
      send({action:'select',id:profile.id},message)
  }
  picker.onchange=()=>{
    const choice=profiles.find(p=>p.id===Number(picker.value))
    picker.value=selected.id
    if(choice&&choice.id!==selected.id) select(choice,$('#switchMessage'))
  }
  fields.feeder.onchange=()=>{
    fields.units.readOnly=fields.feeder.value!=='AMS'
    fields.units.min=fields.feeder.value==='EXT'?0:1
    fields.units.value=fields.units.readOnly?fields.units.min:Math.max(1,Number(fields.units.value))
  }
  function edit(profile){
    editing=profile
    status.textContent=''
    form.reset()
    form.hidden=false
    $('#stationTitle').textContent=profile?'Edytuj profil':'Nowa drukarka'
    if(profile) for(const key of ['label','model','feeder','units','host','serial']) fields[key].value=profile[key]??''
    fields.serial.readOnly=Boolean(profile?.serial)
    fields.feeder.onchange()
    fields.adopt.required=adopt
    $('#adoptFeeds').hidden=!adopt
    fields.label.focus()
  }
  $('#newStation').onclick=()=>edit(null)
  $('#cancelStation').onclick=()=>{form.hidden=true;status.textContent=''}
  form.onsubmit=e=>{
    e.preventDefault()
    send({...Object.fromEntries(new FormData(form)),action:'save',id:editing?.id,adopt:fields.adopt.checked})
  }
  function button(text,action){
    const b=document.createElement('button')
    b.textContent=text
    b.onclick=action
    return b
  }
  return state=>{
    profiles=state.stations??[]
    selected=profiles.find(p=>p.selected)
    adopt=!selected&&state.reels.some(r=>r.slot)
    $('#stationBar').hidden=!selected
    picker.replaceChildren()
    const list=$('#stationList')
    list.replaceChildren()
    for(const p of profiles){
      picker.add(new Option(p.label+' · '+p.model,p.id,false,!!p.selected))
      const card=document.createElement('article')
      const title=document.createElement('b')
      title.textContent=(p.selected?'Aktywna · ':'')+p.label+' · '+p.model
      const info=document.createElement('p')
      info.textContent=[p.feeder==='EXT'?'EXT':p.units+' × '+p.feeder,'Przypisane szpule · '+p.mounted,
        p.host||'Uzupełnij dane LAN'].join(' · ')
      card.append(title,info,button('Edytuj profil',()=>edit(p)))
      if(!p.selected) card.append(button('Aktywuj',()=>select(p,status)))
      card.append(button('Usuń profil',()=>{
        if(confirm('Usunąć profil „'+p.label+'”? Historia wydruków pozostanie.')) send({action:'remove',id:p.id})
      }))
      list.append(card)
    }
    const lan=$('#printerForm').elements
    for(const key of ['host','serial']){
      if(selected) lan[key].value=selected[key]??''
      lan[key].readOnly=!!selected
    }
    $('#sessionStation').textContent=selected?
      selected.label+' · '+(selected.host?selected.model:'Uzupełnij adres i numer seryjny w profilu drukarki.'):''
    for(const item of slots.options) item.disabled=Boolean(selected&&/^[A-D][1-4]$/.test(item.value)
      &&item.value.charCodeAt(0)-65>=selected.units)
    try{
      if(sessionStorage.getItem('stationsOpen')){
        sessionStorage.removeItem('stationsOpen')
        show()
      }
    }catch{}
    return selected
  }
}
