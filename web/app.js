const $ = s => document.querySelector(s)
const form = $('form'), modal = $('dialog'), fields = form.elements
let reels = [], jobs = [], action, current
const money = cents => (cents / 100).toLocaleString('pl-PL', {style:'currency',currency:'PLN'})
const sum = (rows, fn) => rows.reduce((a,r) => a+fn(r),0)
const date = job => new Date(job.created.replace(' ','T')+'Z').toLocaleString('pl-PL')
for (const bank of 'ABCD') for (let n=1;n<=4;n++) fields.slot.add(new Option(bank+n,bank+n))

function node(tag, value) {
  const el = document.createElement(tag)
  el.textContent = value
  return el
}

function draw() {
  const q = $('#search').value.toLowerCase().trim()
  const need = Number($('#need').value), reserve = Number($('#reserve').value)
  const list = reels.filter(r=>[r.name,r.material,r.shelf,r.slot,r.color,'SP-'+r.id].join(' ').toLowerCase().includes(q))
  $('#summary').textContent = list.length+' szpul · '+sum(list,r=>r.grams)+' g · '+money(sum(list,r=>Math.round(r.price*r.grams/1000)))
  $('#items').replaceChildren()
  if (!list.length) $('#items').append(node('p',reels.length?'Brak wyników.':'Dodaj pierwszą szpulę, aby sprawdzić, na ile wydruków wystarczy.'))
  for (const r of list) {
    const card = node('article','')
    const dot = node('i','')
    dot.style.backgroundColor = r.color
    const edit = node('button','Edytuj'), job = node('button','Rozlicz wydruk')
    edit.onclick = ()=>openForm('edit',r)
    job.onclick = ()=>openForm('job',r)
    job.disabled = !r.grams
    const copies = need>0 && reserve>=0 ? Math.floor(Math.max(0,r.grams-reserve)/need) : '—'
    card.append(dot,node('small','SP-'+r.id+' · '+(r.slot||'Poza AMS')),
      node('h2',r.material+' · '+r.name),node('p',r.shelf||'Bez lokalizacji'),
      node('strong',r.grams+' g'),node('p','Liczba kopii przy tej rezerwie: '+copies),job,edit)
    $('#items').append(card)
  }
  $('#jobs').replaceChildren()
  $('#cost').textContent = jobs.length+' wydruków · '+sum(jobs,j=>j.grams)+' g · '+money(sum(jobs,j=>j.material_cost+j.power_cost))
  for (const j of jobs) {
    const row = node('article','')
    row.append(node('small',date(j)+' · '+(j.failed?'Nieudany':'Udany')),node('h2',j.title),
      node('p',j.reel+' · '+j.grams+' g'),node('b',money(j.material_cost+j.power_cost)),
      node('p','Filament '+money(j.material_cost)+' · Energia '+money(j.power_cost)))
    $('#jobs').append(row)
  }
}
async function refresh(){
  try {
    const response = await fetch('/state')
    if(!response.ok) throw Error()
    ;({reels,jobs} = await response.json())
    $('#error').textContent=''
    draw()
  } catch {$('#error').textContent='Nie można odczytać danych. Sprawdź serwer i odśwież stronę.'}
}
function openForm(mode,r={}){
  form.reset()
  action=mode
  current={id:r.id,version:r.version,request_id:crypto.randomUUID()}
  const job=mode==='job'
  $('#job').hidden=$('#job').disabled=!job
  $('#reel').hidden=$('#reel').disabled=job
  $('#remove').hidden=mode!=='edit'
  $('#warning').textContent=''
  $('dialog h2').textContent=job?'Rozlicz · '+r.name:mode==='edit'?'Edytuj szpulę':'Nowa szpula'
  $('#mass').textContent=job?'Zużycie (g), dostępne '+r.grams+' g':'Pozostało netto (g)'
  fields.grams.min=job?1:0
  fields.grams.max=job?r.grams:10000000
  fields.grams.value=job?$('#need').value:1000
  if(mode==='edit'){
    for(const key of ['name','material','color','shelf','slot','grams','tare']) fields[key].value=r[key]??''
    fields.price.value=r.price/100
  }
  modal.showModal()
}
async function save(mode){
  try {
    const data={...current,...Object.fromEntries(new FormData(form))}
    const response=await fetch('/'+mode,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
    if(!response.ok) throw Error((await response.json()).error)
    modal.close()
    await refresh()
  } catch(e){$('#warning').textContent=e.message}
}
form.onsubmit=e=>{e.preventDefault();save(action)}
$('#gross').oninput=fields.tare.oninput=()=>{
  if($('#gross').value!=='') fields.grams.value=Number($('#gross').value)-Number(fields.tare.value)
}
fields.grams.oninput=()=>$('#gross').value=''
$('#remove').onclick=()=>{if(confirm('Usunąć szpulę? Historia wydruków pozostanie.'))save('delete')}
$('#add').onclick=()=>openForm('add')
$('#cancel').onclick=()=>modal.close()
$('#stock').onclick=()=>{$('#inventory').hidden=false;$('#history').hidden=true;refresh()}
$('#log').onclick=()=>{$('#inventory').hidden=true;$('#history').hidden=false;refresh()}
$('.filters').oninput=draw
$('#csv').onclick=()=>{
  const quote=x=>'"'+String(x).replace(/^[\s]*[=+@-]/,"'$&").replaceAll('"','""')+'"'
  const rows=jobs.map(j=>[date(j),j.title,j.reel,j.grams,j.failed?'Nie':'Tak',((j.material_cost+j.power_cost)/100).toFixed(2).replace('.',',')].map(quote).join(';'))
  const a=node('a','')
  a.href=URL.createObjectURL(new Blob(['\ufeffData;Nazwa;Szpula;Masa (g);Udany;Koszt (PLN)\r\n'+rows.join('\r\n')],{type:'text/csv'}))
  a.download='wydruki.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
refresh()
