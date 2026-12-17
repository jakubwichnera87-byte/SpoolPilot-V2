import {preview} from './path.js'
const file=document.querySelector('#model')
const report=document.querySelector('#report')
const plates=document.querySelector('#plates')
const mobile=window.SpoolPilotMobile
let request,waiting=false,expected=null,remote=null,reply
const folder=document.querySelector('#printerFolder'),names=document.querySelector('#printerName')
const list=document.querySelector('#listFiles'),read=document.querySelector('#readFile')
const clear=document.querySelector('#clearFile'),status=document.querySelector('#fileStatus')
if(mobile) window.filesResult=raw=>reply?.(JSON.parse(raw))
async function printer(data){
  const body=JSON.stringify(data)
  const result=mobile?await new Promise(resolve=>{reply=resolve;mobile.files(body)}):
    await (await fetch('/printer-files',{method:'POST',headers:{'Content-Type':'application/json'},body})).json()
  if(result.error) throw Error(result.error)
  return result
}
function lock(busy){
  list.disabled=folder.disabled=file.disabled=clear.disabled=busy
  names.disabled=read.disabled=busy||!names.options.length
  const choose=document.querySelector('#chooseModel')
  if(choose) choose.disabled=busy
  plates.inert=report.inert=busy
}
function clearView(){
  request?.abort()
  waiting=false
  expected=remote=null
  clear.hidden=true
  resetSource()
  plates.replaceChildren()
  report.replaceChildren()
}
async function run(operation){
  lock(true)
  try{await operation()}
  catch(error){status.textContent=error.message}
  finally{lock(false)}
}
folder.onchange=()=>{
  names.replaceChildren()
  lock(false)
  if(!remote) status.textContent=''
}
list.onclick=()=>run(async()=>{
  names.replaceChildren()
  status.textContent='Pobieram listę…'
  const {files}=await printer({action:'list',folder:folder.value})
  for(const name of files) names.add(new Option(name,name))
  status.textContent=files.length?'Dostępne pliki: '+files.length:'Brak plików G-code lub 3MF w katalogu.'
})
async function release(){
  if(!remote) return
  const {token}=remote
  clearView()
  status.textContent=''
  await printer({action:'release',token})
}
clear.onclick=()=>run(release)
read.onclick=()=>run(async()=>{
  if(remote) await release()
  clearView()
  file.value=''
  status.textContent='Pobieram plik z drukarki…'
  const data=await printer({action:'open',folder:folder.value,name:names.value})
  remote={token:data.token,name:names.value}
  clear.hidden=false
  status.textContent=''
  show(data)
})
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
  if(expected&&expected!==data.digest){
    resetSource()
    report.textContent='Plik zmienił się. Wybierz go ponownie.'
    return
  }
  if(data.plates){
    const select=node('select','')
    select.add(new Option('Wybierz płytę',''))
    for(const id of data.plates) select.add(new Option('Płyta '+id,id))
    const label=node('label','Płyta do analizy')
    label.append(select)
    plates.replaceChildren(label)
    select.onchange=()=>{
      if(select.value) inspect(select.value)
      else {waiting=false;request?.abort();report.replaceChildren();resetSource()}
    }
    return
  }
  const metrics=[...(remote?[remote.name]:[]),data.plate!=null?'Płyta '+data.plate:'G-code',
    data.grams!=null?data.grams+' g':'Brak danych o masie',
    'Zmiany narzędzia: '+data.count]
  if(data.layers) metrics.push('Warstwy: '+data.layers)
  report.append(node('h2',metrics.join(' · ')))
  if(data.layers||data.path.segments.length){
    report.append(preview(data,!!expected,layer=>inspect(data.plate,layer,data.digest)))
  }
  if(data.tools.length>1){
    report.append(node('p','Wybierz zużycie jednego narzędzia do planu serii.'))
    data.tools.forEach((g,i)=>transfer('Użyj T'+i,g))
  }else if(data.grams>0 && !data.count){
    transfer('Użyj w planie',data.grams)
  }else if(data.grams>0){
    report.append(node('p','Brak podziału masy między narzędzia. Sprawdź wartości w slicerze.'))
  }
  if(data.grams>0&&(data.tools.length>1||!data.count)){
    const use=node('button','Rozlicz warstwy i zmiany szpul')
    const name=(remote?.name??(mobile?'Wydruk':file.files[0].name))+(data.plate!=null?' · płyta '+data.plate:'')
    const detail={...data,name,tools:data.tools.length?data.tools:[data.grams]}
    use.onclick=()=>document.dispatchEvent(new CustomEvent('plateSelected',{detail}))
    if(data.path.layer<=data.layers&&data.path.segments.length){
      const stop=node('button','Przyjmij zatrzymanie na warstwie '+data.path.layer)
      stop.onclick=()=>document.dispatchEvent(new CustomEvent('plateSelected',{detail:{...detail,stopped:data.path.layer}}))
      report.querySelector('.toolpath')?.append(stop)
    }
    report.append(use)
  }
  if(data.changes.length){
    const timeline=node('details','')
    timeline.append(node('summary','Kolejność zmian · pierwsze '+data.changes.length))
    for(const event of data.changes)
      timeline.append(node('div','Warstwa '+(event.layer??'—')+' → T'+event.tool))
    report.append(timeline)
  }
}
function resetSource(){
  document.dispatchEvent(new Event('plateCleared'))
}
async function inspect(plate,target=1,digest=null){
  expected=digest
  if(!digest) resetSource()
  if(remote){
    return run(async()=>{
      report.textContent='Analizuję kopię '+remote.name+'…'
      try{
        const data=await printer({action:'inspect',token:remote.token,plate:plate==null?null:Number(plate),layer:target})
        show(data)
      }catch(error){resetSource();report.textContent=error.message}
    })
  }
  if(mobile){
    waiting=true
    report.textContent='Analizuję plik…'
    mobile.inspectPlate(plate==null?-1:Number(plate),target)
    return
  }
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
    if(plate!=null) headers['X-Plate']=plate
    headers['X-Layer']=target
    const response=await fetch('/slice',{method:'POST',headers,body,signal:controller.signal})
    const data=await response.json()
    if(controller.signal.aborted) return
    if(!response.ok) report.textContent=data.error
    else show(data)
  }catch{
    if(!controller.signal.aborted) report.textContent='Nie udało się odczytać pliku.'
  }
}
async function local(){
  if(remote) await run(release)
  plates.replaceChildren()
  inspect()
}
file.onchange=local

if(mobile){
  file.parentNode.hidden=true
  const choose=node('button','Wybierz G-code lub 3MF do 64 MiB')
  choose.id='chooseModel'
  choose.onclick=()=>mobile.chooseModel()
  plates.before(choose)
  window.modelSelected=local
  window.modelResult=raw=>{
    if(!waiting) return
    waiting=false
    const data=JSON.parse(raw)
    if(data.error) report.textContent=data.error
    else show(data)
  }
}
