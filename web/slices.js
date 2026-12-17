const file=document.querySelector('#model')
const report=document.querySelector('#report')
const plates=document.querySelector('#plates')
let request
function node(tag,text){
  const element=document.createElement(tag)
  element.textContent=text
  return element
}
function transfer(title,grams){
  const button=node('button',title+' · '+grams+' g')
  button.disabled=!(grams>0)
  button.onclick=()=>{
    document.querySelector('#unit').value='g'
    const need=document.querySelector('#need')
    need.value=Math.ceil(grams*1000)/1000
    need.dispatchEvent(new Event('input',{bubbles:true}))
    need.focus()
  }
  report.append(button)
}
function show(data){
  report.replaceChildren()
  if(data.plates){
    const select=node('select','')
    select.add(new Option('Wybierz płytę',''))
    for(const id of data.plates) select.add(new Option('Płyta '+id,id))
    const label=node('label','Płyta do analizy')
    label.append(select)
    plates.replaceChildren(label)
    select.onchange=()=>{
      if(select.value) inspect(select.value)
      else {request.abort(); report.replaceChildren()}
    }
    return
  }
  const metrics=[data.plate!=null?'Płyta '+data.plate:'G-code',
    data.grams!=null?data.grams+' g':'Brak danych o masie',
    'Zmiany narzędzia: '+data.count]
  if(data.layers) metrics.push('Warstwy: '+data.layers)
  report.append(node('h2',metrics.join(' · ')))
  if(data.tools.length>1){
    report.append(node('p','Wybierz zużycie jednego narzędzia do planu serii.'))
    data.tools.forEach((g,i)=>transfer('Użyj T'+i,g))
  }else if(data.grams>0 && !data.count){
    transfer('Użyj w planie',data.grams)
  }else if(data.grams>0){
    report.append(node('p','Brak podziału masy między narzędzia. Sprawdź wartości w slicerze.'))
  }
  if(data.changes.length){
    const timeline=node('details','')
    timeline.append(node('summary','Kolejność zmian · pierwsze '+data.changes.length))
    for(const event of data.changes)
      timeline.append(node('div','Warstwa '+(event.layer??'—')+' → T'+event.tool))
    report.append(timeline)
  }
}
async function inspect(plate){
  request?.abort()
  const controller=request=new AbortController()
  const body=file.files[0]
  report.replaceChildren()
  if(!body) return
  if(body.size>64*1024*1024||!body.size){
    report.textContent='Wybierz niepusty plik do 64 MiB.'
    return
  }
  report.textContent='Analizuję plik…'
  try{
    const headers={'Content-Type':'application/octet-stream'}
    if(plate) headers['X-Plate']=plate
    const response=await fetch('/slice',{method:'POST',headers,body,signal:controller.signal})
    const data=await response.json()
    if(controller.signal.aborted) return
    if(!response.ok) report.textContent=data.error
    else show(data)
  }catch{
    if(!controller.signal.aborted) report.textContent='Nie udało się odczytać pliku.'
  }
}
file.onchange=()=>{plates.replaceChildren();inspect()}

if(window.SpoolPilotMobile) document.querySelector('#slice').hidden=true
