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
    task.amsDetailMapping=raw.amsDetailMapping.map(row=>pick(row,['ams','amsId','slotId','weight','filamentType']))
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
      const cloud=clean(JSON.parse(await selected.text()))
      const response=await api('/cloud-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(cloud)})
      const report=await response.json()
      if(report.error) throw Error(report.error)
      const end=new Date(report.finished.replace(' ','T')+'Z')
      box.append(node('b',report.title+' · '+end.toLocaleString('pl-PL')))
      if(report.lan) box.append(node('p','Powiązane zadanie LAN #'+report.lan+'. Sprawdź wymiany szpul przed zapisem.'))
      const reels=getReels().filter(r=>!r.archived&&(r.grams>0||report.protected.includes(r.id)))
      const choices=report.rows.map(row=>{
        const label=node('label',[(row.slot||'Podajnik '+row.key),row.material,row.amount/100+' g'].filter(Boolean).join(' · '))
        const select=node('select','')
        select.add(new Option('Wybierz szpulę',''))
        for(const r of reels){
          const history=report.protected.includes(r.id)?' · tylko historia':''
          select.add(new Option('SP-'+r.id+' · '+[r.slot,r.name,r.material,r.grams+' g'].filter(Boolean).join(' · ')+history,r.id))
        }
        label.append(select)
        box.append(label)
        return select
      })
      const review=node('button','Sprawdź rozliczenie Cloud')
      box.append(review)
      review.onclick=()=>{
        const totals=new Map()
        const latest=getReels()
        for(const [i,select] of choices.entries()){
          const id=Number(select.value)
          if(!id){status.textContent='Wybierz szpulę dla każdej pozycji.';return}
          if(latest.find(r=>r.id===id)?.version!==reels.find(r=>r.id===id)?.version){
            status.textContent='Zmieniono magazyn. Wczytaj plik ponownie.'
            return
          }
          totals.set(id,(totals.get(id)??0)+report.rows[i].amount)
        }
        status.textContent=''
        draft([...totals].map(([id,n])=>({id,grams:n/100})),false,'',report.title,{...report,cloud})
      }
    }catch(error){status.textContent=error instanceof SyntaxError?'Sprawdź format JSON.':error.message}
    finally{file.disabled=false}
  }
  return reset
}
