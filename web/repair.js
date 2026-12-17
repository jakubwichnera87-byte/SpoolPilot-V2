const $=s=>document.querySelector(s)
function node(tag,text=''){
  const n=document.createElement(tag)
  n.textContent=text
  return n
}
const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:2})
const money=c=>(c/100).toLocaleString('pl-PL',{style:'currency',currency:'PLN'})

export function repair(request){
  const panel=$('#repair'),roll=$('#repairRoll'),rows=$('#repairRows')
  const result=$('#repairResult'),apply=$('#repairApply'),status=$('#repairStatus')
  const add=$('#repairMore'),check=$('#repairCheck'),editor=$('#repairEditor')
  let jobs=[],reels=[],backup=null,draft=null,revision=0
  function invalidate(){
    revision++
    draft=null
    apply.hidden=true
    result.replaceChildren()
    status.textContent=''
  }
  async function load(){
    invalidate()
    const ticket=revision
    editor.hidden=true
    try{
      const data=window.SpoolPilotMobile?JSON.parse(window.SpoolPilotMobile.request('/state','{}',window.databaseEpoch??'')):
        await (await fetch('/state')).json()
      if(ticket!==revision) return
      if(data.error) throw Error(data.error)
      jobs=data.jobs.filter(j=>j.usage.length&&j.usage.every(u=>u.editable))
      const available=new Set(jobs.flatMap(j=>j.usage.filter(u=>u.grams>0).map(u=>u.reel_id)))
      reels=data.reels.filter(r=>!r.archived&&available.has(r.id))
      roll.replaceChildren(new Option('Wybierz szpulę',''))
      for(const r of reels) roll.add(new Option('SP-'+r.id+' · '+r.name+' · '+r.material+' · '+r.grams+' g',r.id))
      rows.replaceChildren()
      add.disabled=check.disabled=true
      editor.hidden=!reels.length
      if(!reels.length) status.textContent='Brak aktywnych szpul z rozliczeniami do korekty.'
    }catch(error){status.textContent=error.message}
  }
  panel.ontoggle=()=>{if(panel.open) load()}
  $('#repairReload').onclick=load
  editor.oninput=invalidate
  function append(){
    const id=Number(roll.value)
    const row=node('fieldset')
    const label=node('label','Wydruk i zapisane zużycie')
    const select=node('select')
    select.className='repairJob'
    select.add(new Option('Wybierz wydruk',''))
    for(const job of jobs){
      const u=job.usage.find(x=>x.reel_id===id)
      if(!u||!u.grams) continue
      const option=new Option('#'+job.id+' · '+job.title+' · '+fmt(u.grams)+' g',job.id)
      option.dataset.revision=u.revision
      select.add(option)
    }
    label.className='wide'
    label.append(select)
    row.append(label)
    for(const [key,title,max] of [['base','Masa ze slicera (g)',10000000],['waste','Zapas (%)',25],['extra','Start i inne straty (g)',50]]){
      const text=node('label',title)
      const input=node('input')
      input.className=key
      input.type='number'
      input.min=key==='base'?.01:0
      input.max=max
      input.step=.01
      input.required=true
      if(key!=='base') input.value=0
      text.append(input)
      row.append(text)
    }
    const remove=node('button','Usuń pozycję')
    remove.onclick=()=>{invalidate();row.remove();add.disabled=false;check.disabled=!rows.children.length}
    row.append(remove)
    rows.append(row)
    add.disabled=rows.children.length>=Math.min(100,select.options.length-1)
    check.disabled=false
  }
  roll.onchange=()=>{
    invalidate()
    rows.replaceChildren()
    check.disabled=add.disabled=!roll.value
    if(roll.value) append()
  }
  add.onclick=()=>{invalidate();append()}
  check.onclick=async()=>{
    invalidate()
    const ticket=revision
    try{
      const reel=reels.find(r=>r.id===Number(roll.value))
      const entries=[...rows.children].map(row=>{
        const option=row.querySelector('select').selectedOptions[0]
        if(!option.value||!row.querySelector('input').value||row.querySelector('input:invalid'))
          throw Error('Wybierz wydruk i sprawdź wartości w każdej pozycji.')
        const entry={job:Number(option.value),revision:Number(option.dataset.revision)}
        for(const input of row.querySelectorAll('input')) entry[input.className]=input.value
        return entry
      })
      const data={id:reel.id,version:reel.version,entries}
      const report=await request('/repair-preview',JSON.stringify(data))
      if(ticket!==revision) return
      result.append(node('b','SP-'+reel.id+' · zużycie '+fmt(report.before)+' → '+fmt(report.after)+' g'),
        node('p','Stan magazynu '+fmt(report.stockBefore)+' → '+fmt(report.stockAfter)+' g'),
        node('p',report.measured?'Ostatnie ważenie · '+report.measured:'Brak zapisu ważenia'))
      for(const r of report.rows){
        result.append(node('p','#'+r.job+' · '+r.title+' · '+fmt(r.old)+' → '+fmt(r.new)+' g · '+
          (r.restored?'do magazynu +'+fmt(r.restored)+' g':'tylko historia')+
          ' · materiał całego wydruku '+money(r.costBefore)+' → '+money(r.costAfter)))
      }
      draft={...data,preview:report.preview}
      apply.hidden=false
      apply.disabled=!backup
      if(!backup) status.textContent='Sprawdź plik w sekcji „Kopia danych V2” przed zapisem.'
    }catch(error){if(ticket===revision) status.textContent=error.message}
  }
  apply.onclick=async()=>{
    if(!draft||!backup||!confirm('Zapisać wszystkie zmiany widoczne w podglądzie naprawy?')) return
    apply.disabled=true
    editor.disabled=true
    try{
      await request('/repair-apply',JSON.stringify({...draft,backup}))
      backup=null
      await load()
      status.textContent='Zapisano naprawę. Przed kolejną zmianą sprawdź nową kopię.'
    }catch(error){status.textContent=error.message}
    finally{editor.disabled=false;apply.disabled=!backup}
  }
  return value=>{
    backup=value
    apply.disabled=!backup
    if(value&&draft) status.textContent='Przy zapisie aplikacja sprawdzi zgodność kopii z bieżącymi danymi.'
  }
}
