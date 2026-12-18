import {cloudImport} from './cloud.js'
import {reconcile} from './reconcile.js'
import {maintenance} from "./maintenance.js"
import {workshop} from './workshop.js'
import {labels} from './labels.js'
import {stations} from './stations.js'
import {stockWarning,calibrateCore,repeatBatch,estimate,gramsPerMeter,plan,refill} from './planner.mjs'
import {analyze, dateRange, cost, timestamp, exportCSV, lowMinutes} from './analysis.mjs'
const mobile=window.SpoolPilotMobile
async function api(path,options){
  if(!mobile){
    if(options?.method==='POST') options.headers['X-Database']=window.databaseEpoch??''
    return fetch(path,options)
  }
  const data=JSON.parse(mobile.request(path,options?.body??'{}',window.databaseEpoch??''))
  return {ok:!data.error,json:async()=>data}
}
const $ = s => document.querySelector(s)
const form = $('dialog form'), modal = $('dialog'), fields = form.elements
let reels = [], jobs = [], action, current, dryingIds=new Set(), candidates=[]
const money = cents => (cents / 100).toLocaleString('pl-PL', {style:'currency',currency:'PLN'})
const sum = (rows, fn) => rows.reduce((a,r) => a+fn(r),0)
const date = job => timestamp(job)?.toLocaleString('pl-PL')??'Bez daty'
for (const bank of 'ABCD') for (let n=1;n<=4;n++) fields.slot.add(new Option(bank+n,bank+n))

function node(tag, value) {
  const el = document.createElement(tag)
  el.textContent = value
  return el
}

const supply=workshop(api,refresh)
const service=maintenance(api,refresh)
const showStations=stations(api,fields.slot)
let activeStation
function draft(usage,partial,note,name,run,basis){
  const [first,...others]=usage
  openForm('job',reels.find(r=>r.id===first.id),run)
  if(basis) current.plannedBasis=basis
  if(run?.cloud){
    current.cloud=run.cloud
    if(run.rows.every(row=>row.observedReel!=null)) current.observedSplit=true
    if(run.resume!=null) current.confirmCloudFinish=run.resume
    fields.printer.value='Bambu Cloud'
    fields.minutes.value=Math.round((run.seconds??0)/60)
    previewEnergy()
  }else if(run){
    current.run=run.id
    current.runRevision=run.revision
    fields.printer.value=run.printer||'LAN'
  }
  fields.grams.value=first.grams
  fields.failed.checked=partial
  fields.note.value=note
  fields.title.value=name?.slice(0,80)??''
  $('#extras').open=others.length>0
  for(const entry of others) $('#amounts input[data-id="'+entry.id+'"]').value=entry.grams
}
const splitPrint=reconcile(draft,refresh,postJSON)
const resetCloud=cloudImport(api,()=>reels,draft)
const selectedReels=new Set()
function options(){
  return {need:$('#need').valueAsNumber, unit:$('#unit').value,
    reserve:$('#reserve').valueAsNumber, count:$('#count').valueAsNumber}
}
function drawPlan(){
  const chosen=reels.filter(r=>!r.archived&&selectedReels.has(r.id))
  const result=plan(chosen,options())
  const box=$('#allocation')
  $('#unpick').hidden=!chosen.length
  box.replaceChildren()
  if(result.error){
    box.append(node('p',result.error))
    return
  }
  const status=result.remaining?'Brakuje materiału na '+result.remaining+' szt.':'Materiał wystarczy na całą serię'
  box.append(node('strong',status),node('p','Szacowany koszt zaplanowanego materiału · '+money(result.cents)))
  for(const a of result.allocations){
    const r=chosen.find(x=>x.id===a.id)
    box.append(node('div','SP-'+a.id+' · '+r.name+' · '+a.quantity+' szt. · '+a.used+' g · pozostanie '+a.left+' g'))
  }
  for(const r of chosen){
    const left=chosen.length===1?r.grams-estimate(r,options()).grams*options().count:
      result.allocations.find(a=>a.id===r.id)?.left
    if(left!=null){
      const warning=stockWarning(left,r)
      if(warning){
        const note=node('p',warning)
        note.className='stockWarning'
        box.append(note)
      }
    }
    if(dryingIds.has(r.id)) box.append(node('p','SP-'+r.id+' · Trwa suszenie.'))
    else if(r.drying.due&&r.drying.due*1000<=Date.now())
      box.append(node('p','SP-'+r.id+' · Sprawdź stan filamentu przed drukiem.'))
  }
  if(chosen.length===1&&/^[A-D][1-4]$/.test(chosen[0].slot)){
    const active=chosen[0]
    const {count,reserve}=options()
    const after=active.grams-estimate(active,options()).grams*count
    if(after<reserve){
      const backup=refill(active,reels.filter(r=>!dryingIds.has(r.id)),after,reserve)
      const forecast=node('div','')
      forecast.className='refill'
      forecast.append(node('b','Szacowany zapas AMS · '+active.slot))
      if(!active.subtype) forecast.append(node('p','Uzupełnij wariant materiału w edycji szpuli.'))
      else if(dryingIds.has(active.id)) forecast.append(node('p','Trwa suszenie wybranej szpuli.'))
      else if(!backup.matches.length) forecast.append(node('p','Brak zgodnej szpuli zapasowej w tym module.'))
      else{
        const list=backup.matches.map(r=>r.slot+' (SP-'+r.id+')').join(', ')
        forecast.append(node('p','Możliwe rezerwy · '+list),
          node('b',backup.covered?'Z rezerwą AMS pozostanie '+backup.pooled+' g':
            'Do pokrycia serii i rezerwy brakuje '+Number((reserve-backup.pooled).toFixed(2))+' g'),
          node('p','Sprawdź fizyczne szpule i Auto Refill na drukarce. Prognoza nie zmienia planu ani kosztu.'))
      }
      box.append(forecast)
    }
  }
  box.append(node('p','Wybrane szpule: '+chosen.map(x=>'SP-'+x.id).join(', ')+'. Sprawdź kolory i profile. Plan nie zmienia stanu magazynu.'))
}
$('#unpick').onclick=()=>{selectedReels.clear();draw()}
let shelfFilter=null
function shelfButton(value){
  const button=node('button',value||'Bez lokalizacji')
  button.className='shelfLink'
  button.title='Pokaż tylko szpule w tej lokalizacji'
  button.onclick=()=>{
    shelfFilter=value||''
    draw()
    $('#shelfFilter').focus()
  }
  return button
}
$('#shelfFilter').onclick=()=>{
  shelfFilter=null
  draw()
  $('#search').focus()
}
function draw() {
  const archive=document.body.dataset.view==='stock' && $('#archived').checked
  const q = $('#search').value.toLowerCase().trim()
  drawPlan()
  const narrowed=shelfFilter!==null
  $('#shelfFilter').hidden=!narrowed
  $('#shelfFilter').textContent='× Usuń filtr · '+(shelfFilter||'Bez lokalizacji')
  const list = reels.filter(r=>r.archived===archive && (!narrowed||(r.shelf||'')===shelfFilter) && matchesReel(r,q))
  candidates=list.filter(r=>!r.archived&&!dryingIds.has(r.id))
  $('#batch').hidden=!candidates.length
  labels(list)
  $('#total').textContent=list.length
  $('#weight').textContent=Number(sum(list,r=>r.grams).toFixed(2)).toLocaleString('pl-PL')+' g'
  $('#value').textContent=money(sum(list,r=>Math.round(r.price*r.grams/1000)))
  $('#items').replaceChildren()
  if (!list.length) {
    const empty=node('div','')
    empty.className='empty'
    empty.append($('header b svg').cloneNode(true),
      node('h2',q||narrowed?'Brak wyników':archive?'Archiwum jest puste':'Dodaj pierwszą szpulę'),
      node('p',q||narrowed?'Zmień zapytanie lub usuń filtr lokalizacji.':archive?'Tutaj znajdziesz zarchiwizowane szpule.':'W magazynie podaj materiał i masę filamentu. Planer obliczy, na ile wydruków wystarczy.'))
    $('#items').append(empty)
  }
  for (const r of list) {
    const card = node('article','')
    const line=r.subtype&&!r.name.toLowerCase().includes(r.subtype.toLowerCase())?
      r.material+' '+r.subtype:r.material
    const dot = node('i','')
    dot.style.backgroundColor = r.color
    const edit = node('button','Edytuj'), job = node('button','Rozlicz wydruk')
    edit.onclick = ()=>openForm('edit',r)
    job.dataset.action='record-job'
    job.onclick = ()=>openForm('job',r)
    job.disabled = !r.grams
    const copies=estimate(r,options())?.copies??'—'
    const factor=gramsPerMeter(r)
    const choice=node('label','')
    const pick=node('input','')
    pick.type='checkbox'
    pick.checked=selectedReels.has(r.id)
    pick.onchange=()=>{
      if(pick.checked) selectedReels.add(r.id)
      else selectedReels.delete(r.id)
      drawPlan()
    }
    choice.append(pick,' Do serii · SP-'+r.id)
    const copiesText=node('p','Liczba kopii przy tej rezerwie: '+copies)
    copiesText.className=choice.className='planning'
    const actions=node('div','')
    actions.className='actions'
    actions.append(job,edit)
    const mounted=r.parked?r.parked.label+' · '+r.parked.slot:r.slot||'Poza AMS'
    card.append(dot,node('small','SP-'+r.id+' · '+mounted+(r.locked||r.parked?.locked?' · Blokada':'')+(r.tagged?' · RFID':'')+(r.refill?' · Wkład':'')),
      node('h2',line+' · '+r.name),shelfButton(r.shelf),
      node('strong',r.grams+' g'),node('small',factor?' ≈ '+(r.grams/factor).toFixed(1)+' m':''),choice,copiesText,actions)
    const toggle=node('button',r.archived?'Przywróć':'Archiwizuj')
    toggle.onclick=async()=>{
      if(!r.archived&&!confirm('Przenieść SP-'+r.id+' do archiwum i zwolnić podajnik?')) return
      try{
        const response=await api(r.archived?'/restore':'/archive',{method:'POST',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({id:r.id,version:r.version})})
        if(!response.ok) throw Error((await response.json()).error)
        selectedReels.delete(r.id)
        await refresh()
      }catch(e){$('#error').textContent=e.message}
    }
    if(r.archived) card.replaceChildren(dot,node('small','SP-'+r.id),node('h2',line+' · '+r.name),shelfButton(r.shelf),node('p',r.grams+' g'))
    if(r.archived) card.append(toggle)
    else {
      if(r.grams>0){
        const empty=node('details','')
        empty.append(node('summary','Szpula się skończyła'))
        const learn=node('input','')
        learn.type='checkbox'
        const label=node('label','')
        label.append(learn,' Ucz się z mas bazowych. Potwierdzam, że od ostatniego ważenia ujęto wszystkie wydruki tego materiału i wariantu. Wpisy ręczne zawierają wyłącznie surowe masy z programu do cięcia.')
        const save=node('button','Zapisz 0 g'), message=node('p','')
        message.setAttribute('role','status')
        const ref=r.reference
        const possible=ref&&!ref.changed&&ref.base>=200&&Math.round(ref.base*100)*11>=Math.round((ref.grams-ref.fixed)*100)*10&&Math.abs(ref.grams-ref.used-r.grams)<.005
        const fmt=grams=>grams.toLocaleString('pl-PL',{maximumFractionDigits:2})
        if(ref&&(ref.fixed||ref.base!==ref.used)) empty.append(node('p','Masa bazowa '+fmt(ref.base)+' g · start i płukanie '+fmt(ref.fixed)+' g · zapas '+fmt(ref.used-ref.base-ref.fixed)+' g.'))
        if(possible) empty.append(node('p','Od ważenia '+ref.grams+' g odliczono '+ref.used+' g. Różnica '+r.grams+' g.'),label)
        else empty.append(node('p',ref?.changed?'Bez uczenia. Masa po edycji różni się od wyliczenia w planerze.':'Bez uczenia. Potrzebne ważenie, co najmniej 200 g masy bazowej i odchylenie do 10%.'))
        save.onclick=async()=>{
          if(!confirm('Potwierdzić fizyczne zużycie SP-'+r.id+' i zmienić '+r.grams+' g na 0 g? Historia pozostanie bez zmian.')) return
          save.disabled=true
          try{
            const response=await api('/depleted',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({id:r.id,version:r.version,learn:learn.checked})})
            if(!response.ok) throw Error((await response.json()).error)
            await refresh()
          }catch(e){message.textContent=e.message}
          finally{save.disabled=false}
        }
        empty.append(save,message)
        card.append(empty)
      }
      if(r.calibration) card.append(node('p','Korekta dla tego wariantu +'+r.calibration.percent.toLocaleString('pl-PL')+'% · próbek '+r.calibration.samples))
      actions.append(toggle)
    }
    supply.tools(card,r)
    $('#items').append(card)
  }
  drawHistory()
}

let visible=[]
function linkPanel(job){
  const panel=node('details','')
  panel.append(node('summary','Powiąż zużycie ze szpulą'))
  panel.ontoggle=()=>{
    if(!panel.open||panel.children.length>1) return
    const list=node('div',''),status=node('p','')
    const more=node('button','Dodaj szpulę'),save=node('button','Zapisz powiązania')
    status.setAttribute('role','status')
    if(job.materialConflict) panel.append(node('p','W kopii materiał wydruku różni się od materiału przypisanej szpuli. Wybierz szpulę użytą w rzeczywistości. Zapas pozostanie bez zmian.'))
    panel.append(node('p','Sprawdź ID szpuli i wcześniejsze odliczenia. Domyślnie uzupełniasz tylko historię. Po zapisie nie można zmienić przypisania.'),list,more,status,save)
    const entries=new Set()
    function add(){
      const box=node('div','')
      function field(title,n){
        const label=node('label',title)
        label.append(n)
        box.append(label)
        return n
      }
      const reel=field('Szpula',node('select',''))
      reel.add(new Option('Wybierz szpulę',''))
      for(const r of reels) reel.add(new Option('SP-'+r.id+' · '+r.name+' · '+r.material+' · '+r.grams+' g'+(r.archived?' · archiwum':''),r.id))
      const grams=field('Zużyto (g)',node('input',''))
      const mode=field('Rozliczenie',node('select',''))
      mode.add(new Option('Tylko historia','history'))
      const debit=new Option('Odejmij brakującą masę','debit')
      mode.add(debit)
      const prior=field('Już odjęto (g)',node('input',''))
      const guard=node('small','Niepełna data ważenia w eksporcie. Dla tej szpuli dostępne jest tylko powiązanie w historii.')
      box.append(guard)
      for(const n of [grams,prior]){
        n.type='number'
        n.min=0
        n.step=.01
        n.max=job.grams
      }
      if(!entries.size) grams.value=job.grams
      function update(){
        const r=reels.find(x=>x.id===Number(reel.value))
        const end=timestamp(job)
        guard.hidden=!r?.guardUntil
        debit.disabled=job.materialConflict||!r||!!r.guardUntil||!!r.archived||!end||job.creationOnly||
          [r?.reference?.created,r?.legacyWeighed].some(t=>t&&timestamp({created:t})>end)
        mode.value='history'
        prior.value=''
        prior.parentNode.hidden=true
      }
      reel.onchange=update
      mode.onchange=()=>{prior.parentNode.hidden=mode.value==='history'}
      update()
      const remove=node('button','Usuń pozycję')
      box.append(remove)
      const item={reel,grams,mode,prior}
      entries.add(item)
      remove.onclick=()=>{box.remove();entries.delete(item);more.disabled=false}
      list.append(box)
      more.disabled=entries.size>=Math.min(100,reels.length)
    }
    more.onclick=add
    add()
    save.onclick=async()=>{
      try{
        const usage=[],checks=[]
        for(const row of entries){
          const r=reels.find(x=>x.id===Number(row.reel.value))
          if(!r||usage.some(u=>u.id===r.id)) throw Error('Wybierz różne szpule.')
          const grams=row.grams.valueAsNumber,mode=row.mode.value
          if(!row.grams.validity.valid||!(grams>0)) throw Error('Sprawdź masę wydruku.')
          const prior=mode==='debit'?row.prior.valueAsNumber:0
          const debit=mode==='debit'?Number((grams-prior).toFixed(2)):0
          if(mode==='debit'&&(!row.prior.validity.valid||!(debit>0)||debit>r.grams))
            throw Error('Podaj już odjętą masę, także gdy wynosi 0. Sprawdź stan szpuli.')
          usage.push({id:r.id,version:r.version,grams,mode,prior})
          checks.push('SP-'+r.id+' · '+grams+' g · '+(debit?'odjąć '+debit+' g':'tylko historia'))
        }
        if(!usage.length||sum(usage,u=>Math.round(u.grams*100))!==Math.round(job.grams*100))
          throw Error('Rozdziel dokładnie '+job.grams+' g.')
        if(!confirm(['Powiązać wydruk „'+job.title+'”?',...checks].join('\n'))) return
        save.disabled=true
        const response=await api('/link-usage',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({id:job.id,usage})})
        if(!response.ok) throw Error((await response.json()).error)
        await refresh()
      }catch(error){status.textContent=error.message}
      finally{save.disabled=false}
    }
  }
  return panel
}

function repeatPanel(job){
  const panel=node('details','')
  panel.append(node('summary','Zaplanuj powtórkę'))
  panel.ontoggle=()=>{
    if(!panel.open||panel.children.length>1) return
    function field(title,value,min,step){
      const label=node('label',title)
      const input=node('input','')
      input.type='number'
      input.min=min
      input.step=step
      input.value=value
      label.append(input)
      panel.append(label)
      return input
    }
    const copies=field('Liczba kopii',1,1,1)
    copies.max=10000
    const rate=field('Średnia stawka (zł/kWh)',defaults.rate??(job.energy?.tariff==='flat'?job.energy.rate/10000:''),0,.0001)
    const watts=job.energy?.mwh==null&&job.energy?.seconds>0
      ?field('Średnia moc do oszacowania energii (W)',defaults.watts??'',1,1):null
    if(watts) watts.max=100000
    const result=node('div','')
    result.setAttribute('role','status')
    panel.append(result,node('p','Symulacja według bieżących cen szpul. Sprawdź materiał, kolor, średnicę i przypisania przed drukiem. Stan magazynu pozostaje bez zmian.'))
    function preview(){
      result.replaceChildren()
      try{
        const batch=repeatBatch(job,reels,dryingIds,copies.valueAsNumber,rate.valueAsNumber,watts?.valueAsNumber)
        const info=[batch.grams+' g']
        if(batch.seconds!==null) info.push((batch.seconds/3600).toLocaleString('pl-PL',{maximumFractionDigits:2})+' h')
        if(batch.wh!==null) info.push((batch.estimated?'Szacunek ':'')+batch.wh.toLocaleString('pl-PL',{maximumFractionDigits:3})+' Wh')
        result.append(node('b',info.join(' · ')))
        for(const row of batch.rows){
          const from='SP-'+row.id+' · '+row.grams+' g'
          if(!row.reel){
            result.append(node('p',from+' · Brak dostępnej szpuli na całą serię.'))
            continue
          }
          const reel=reels.find(r=>r.id===row.reel)
          const warning=stockWarning(row.left,reel)
          if(warning){
            const note=node('p',warning)
            note.className='stockWarning'
            result.append(note)
          }
          const match=row.reel===row.id?'':' → zamiennik SP-'+row.reel
          result.append(node('p',from+match+' · '+(reel.slot||'bez podajnika')+' · pozostanie '+row.left+' g · '+money(row.cost)))
        }
        if(batch.material!==null) result.append(node('p','Filament '+money(batch.material)))
        if(batch.power!==null) result.append(node('p','Energia '+money(batch.power)))
        else result.append(node('p',batch.wh===null?'Brak danych o energii.':'Podaj stawkę, aby uwzględnić energię.'))
        if(batch.total!==null) result.append(node('b','Razem '+money(batch.total)))
      }catch(error){result.textContent=error.message}
    }
    panel.oninput=preview
    preview()
  }
  return panel
}

function comparison(current,prior){
  const panel=$('#periodTotals')
  panel.replaceChildren()
  $('#periodDates').textContent='Wybrano '+$('#from').value+' – '+$('#to').value+
    ' · Poprzednio '+prior.from+' – '+prior.to
  const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:3})
  const metrics=[
    ['Wydruki',s=>s.rows.length,fmt],
    ['Nieudane',s=>s.failed,fmt],
    ['Zużycie',s=>Math.round(s.grams*100),n=>fmt(n/100)+' g'],
    ['Czas',s=>s.seconds,n=>fmt(n/3600)+' h'],
    ['Energia',s=>s.mwh,n=>fmt(n/1000)+' Wh'],
    ['Koszt energii',s=>s.power,money],
    ['Łączny koszt',s=>s.cents,money]
  ]
  let missing=false
  for(const [label,read,format] of metrics){
    const row=node('div','')
    const a=read(current),b=read(prior)
    row.append(node('b',label),node('strong',a===null?'Brak danych':format(a)),
      node('span','Poprzednio '+(b===null?'brak danych':format(b))))
    if(a!==null&&b!==null) row.append(node('span','Zmiana '+(a>b?'+':'')+format(a-b)))
    else missing=true
    panel.append(row)
  }
  $('#incomplete').textContent=missing?'Zmianę pokazujemy tylko dla miar z pełnymi danymi w obu okresach.':''
}

function drawHistory(){
  const view=analyze(jobs,{
    review:$('#planFilter').value,query:$('#query').value,printer:$('#machine').value,result:$('#result').value,
    from:$('#from').value,to:$('#to').value,star:$('#star').checked
  })
  const {current,prior,delta}=view
  visible=current?.rows??[]
  $('#csv').disabled=!visible.length
  $('#cost').replaceChildren()
  $('#jobs').replaceChildren()
  $('#comparison').hidden=!prior
  $('#prior').textContent=view.error??''
  $('#energyTotals').textContent=''
  if(view.error) return
  const metrics=[['Wydruki',visible.length],['Nieudane',current.failed],
    ['Zużycie',current.grams+' g'],['Koszt',current.cents===null?'Brak danych':money(current.cents)]]
  for(const [label,value] of metrics){
    const metric=node('div',label)
    metric.append(node('strong',value))
    $('#cost').append(metric)
  }
  if(visible.length){
    const fmt=value=>value.toLocaleString('pl-PL',{maximumFractionDigits:3})
    $('#energyTotals').textContent=[
      'Energia '+(current.mwh===null?'· brak pełnych danych':fmt(current.mwh/1000)+' Wh'),
      'Koszt energii '+(current.power===null?'· brak pełnych danych':money(current.power)),
      'Czas '+(current.seconds===null?'· brak pełnych danych':fmt(current.seconds/3600)+' h')
    ].join('   /   ')
  }
  if(prior){
    comparison(current,prior)
    $('#prior').textContent='Poprzedni okres '+prior.from+' – '+prior.to+
      (delta===null?' · Niepełne koszty':' · Zmiana kosztu '+(delta>0?'+':'')+money(delta))
  }
  if(!visible.length) $('#jobs').append(node('p',jobs.length?'Brak wyników dla tych filtrów.':'Tu pojawią się rozliczone wydruki.'))
  for (const j of visible) {
    const row = node('article','')
    row.append(node('small',(j.favorite?'★ ':'')+(j.creationOnly?'Utworzono ':'')+date(j)+' · '+(j.failed?'Nieudany':'Udany')),node('h2',j.title),
      node('p',j.reel+' · '+j.grams+' g'),node('b',cost(j)===null?'Brak kosztu':money(cost(j))),
      node('p',cost(j)===null?'Niepełne dane':'Filament '+money(j.material_cost)+' · Energia '+money(j.power_cost)))
    if(j.platePlan){
      const {grams,plate,skipped,conflict,below}=j.platePlan
      row.append(node('p','Plan FTPS'+(plate?' · płyta '+plate:'')+' · '+grams.toLocaleString('pl-PL')+' g'+
        (conflict?' · sprzeczne odczyty':skipped?' · przed pominięciami':below?' · sprawdź niższe zużycie':'')))
    }
    if(j.legacyPlan){
      const {grams,file,below}=j.legacyPlan
      const plan=grams==null?'Brak masy planu':'Plan '+grams.toLocaleString('pl-PL')+' g'
      const archive=file==null?'':file?' · 3MF w dawnym archiwum':' · W kopii nie oznaczono 3MF'
      row.append(node('p',plan+archive))
      if(below) row.append(node('p','Zużycie niższe od planu o '+
        ((Math.round(grams*100)-Math.round(j.grams*100))/100).toLocaleString('pl-PL')+
        ' g. Sprawdź pominięte obiekty i ważenia.'))
    }
    if(j.energy){
      const e=j.energy
      const info=[e.seconds?(e.seconds/60).toLocaleString('pl-PL',{maximumFractionDigits:2})+' min':'',e.mwh!=null?e.mwh/1000+' Wh':'',
        e.watts?'Szacunek z '+e.watts+' W':'',e.tariff==='flat'?'Stała':e.tariff,
        e.tariff&&e.tariff!=='flat'?e.offpeak/60+' min w niższej strefie':'',
        e.rate!=null?e.rate/10000+(e.tariff==='flat'?'':' / '+e.reduced/10000)+' zł/kWh':'']
      row.append(node('p',info.filter(Boolean).join(' · ')))
    }
    if(j.usage.length){
      for(const u of j.usage) row.append(node('p','SP-'+u.reel_id+' · '+u.label+' · '+u.grams+' g'))
      const fix=node('button','Skoryguj zużycie')
      fix.onclick=()=>openForm('correct',j)
      if(j.usage.every(u=>u.editable)) row.append(fix)
      else row.append(node('p','Tylko podgląd rozliczenia. Brak zgodnych danych o koszcie w eksporcie.'))
    }
    if(!j.usage.length&&j.grams>0&&j.request_id?.startsWith('legacy-')) row.append(linkPanel(j))
    if(!j.failed&&j.usage.length) row.append(repeatPanel(j))
    if(j.printer) row.append(node('p',j.printer))
    if(j.note){
      const note=node('p',j.note)
      note.className='note'
      row.append(note)
    }
    const edit=node('button','Opis wydruku')
    edit.onclick=()=>openForm('annotate',j)
    row.append(edit)
    $('#jobs').append(row)
  }
}
async function refresh(){
  try {
    const response = await api('/state')
    if(!response.ok) throw Error()
    const state=await response.json()
    window.databaseEpoch??=state.epoch
    if(window.databaseEpoch!==state.epoch) return location.reload()
    ;({reels,jobs} = state)
    activeStation=showStations(state)
    dryingIds=new Set(state.drying.filter(d=>d.status==='running').map(d=>d.reel_id))
    showDefaults(state.defaults)
    drawPalette(state.palette)
    listDuplicates()
    supply.draw(state)
    service(state)
    splitPrint(state)
    const machine=$('#machine'), selected=machine.value
    const names=[...new Set(jobs.map(j=>j.printer).filter(Boolean))].sort()
    machine.replaceChildren(new Option('Wszystkie',''),...names.map(n=>new Option(n,n)))
    if(names.includes(selected)) machine.value=selected
    $('#error').textContent=''
    draw()
    return true
  } catch {$('#error').textContent='Nie można odczytać danych. Sprawdź serwer i odśwież stronę.'}
}
function matchesReel(r,q){
  if(/^sp-\d+$/.test(q)) return q==='sp-'+r.id
  return [r.name,r.material,r.subtype,r.shelf,r.slot,r.parked?.label,r.parked?.slot,r.color,r.colorTerms,r.barcode,'SP-'+r.id].join(' ').toLowerCase().includes(q)
}

const profileFields=['name','material','subtype','color','tare','diameter','density','flow','pa','nominal','barcode']
function drawPalette(colors){
  const grid=$('#swatches')
  grid.replaceChildren()
  for(const entry of colors){
    const button=node('button','')
    button.type='button'
    const chip=node('span','')
    chip.className='swatch'
    chip.style.backgroundColor=entry.color
    button.append(chip,node('b',entry.label),node('small',entry.material+' '+entry.subtype+' · '+entry.color))
    button.onclick=()=>{
      for(const field of ['material','subtype','color','name']) fields[field].value=entry[field]
      $('#palette').open=false
      fields.name.focus()
    }
    grid.append(button)
  }
}
function fillProfile(r){
  for(const key of profileFields) fields[key].value=r[key]??''
  fields.price.value=r.price/100
}
const templates=$('#templateReel')
function chosenProfile(){
  return reels.find(r=>String(r.id)===templates.value)
}
function describeProfile(){
  const r=chosenProfile()
  for(const b of document.querySelectorAll('#catalogue button')) b.disabled=!r
  $('#profileDescription').textContent=r?
    [r.color,'Tara '+r.tare+' g',r.nominal!=null?'Etykieta '+r.nominal+' g':'',r.barcode].filter(Boolean).join(' · '):
    'Brak pasujących szpul.'
}
function filterTemplates(){
  const q=$('#findProfile').value.trim().toLowerCase()
  templates.replaceChildren(...reels.filter(r=>matchesReel(r,q)).map(r=>
    new Option('SP-'+r.id+' · '+r.material+' · '+r.name+(r.archived?' (archiwum)':''),r.id)))
  describeProfile()
}
$('#findProfile').oninput=filterTemplates
$('#findProfile').onkeydown=e=>{if(e.key==='Enter') e.preventDefault()}
templates.onchange=describeProfile
$('#copyColor').onclick=()=>{fields.color.value=chosenProfile().color}
$('#copyCore').onclick=()=>{
  fields.tare.value=chosenProfile().tare
  fields.tare.oninput()
}
$('#copyProfile').onclick=()=>{
  const r=chosenProfile()
  fillProfile(r)
  resetCalibration()
  $('#gross').value=''
  fields.grams.value=r.nominal??''
  $('#catalogue').open=false
  fields.name.focus()
}
const rateKeys=['tariff','rate','reduced','nightStart','nightEnd','extraStart','extraEnd','watts']
const costForm=$('#costForm')
let defaults={},costDirty=false
function showDefaults(data){
  defaults=data
  if(costDirty) return
  for(const key of ['price','rate','watts']) costForm.elements[key].value=data[key]??''
  costForm.dataset.revision=data.revision
}
costForm.oninput=()=>{
  costDirty=true
  $('#costStatus').textContent=''
}
costForm.onsubmit=async event=>{
  event.preventDefault()
  const button=costForm.querySelector('button')
  button.disabled=true
  const data={...Object.fromEntries(new FormData(costForm)),revision:costForm.dataset.revision}
  try{
    await postJSON('/cost-defaults',data)
    costDirty=false
    await refresh()
    $('#costStatus').textContent='Zapisano ustawienia kosztów.'
  }catch(e){$('#costStatus').textContent=e.message}
  finally{button.disabled=false}
}
function loadRates(){
  for(const key of ['rate','watts']) if(defaults[key]!=null) fields[key].value=defaults[key]
  try{
    const rates=JSON.parse(localStorage.getItem('electricity'))
    if(rates){
      for(const k of rateKeys) if(typeof rates[k]==='string') fields[k].value=rates[k]
      $('#rememberRates').checked=true
    }
  }catch{}
  previewEnergy()
}
function saveRates(){
  try{
    if($('#rememberRates').checked)
      localStorage.setItem('electricity',JSON.stringify(Object.fromEntries(rateKeys.map(k=>[k,fields[k].value]))))
    else localStorage.removeItem('electricity')
  }catch{}
}
let observedEnd=null
function splitMinutes(){
  return lowMinutes(observedEnd??Date.now(),fields.minutes.valueAsNumber,fields.tariff.value,
    [[fields.nightStart.value,fields.nightEnd.value],[fields.extraStart.value,fields.extraEnd.value]])
}
function previewEnergy(){
  const timed=fields.tariff.value!=='flat',estimate=fields.estimatePower.checked
  fields.minutes.min=timed||estimate?1:0
  fields.wh.parentNode.hidden=fields.wh.disabled=estimate
  fields.watts.parentNode.hidden=fields.watts.disabled=!estimate
  $('#zones').hidden=$('#zones').disabled=!timed
  const minutes=fields.minutes.valueAsNumber
  const output=$('#energyPreview')
  if(![...$('#job').querySelectorAll('input')].every(i=>i.validity.valid||!i.willValidate)){
    output.textContent='Sprawdź czas, moc lub energię i stawki.'
    return
  }
  const low=timed?splitMinutes():0
  const wh=estimate?Math.round(fields.watts.valueAsNumber*minutes*1000/60)/1000:fields.wh.valueAsNumber
  const rate=fields.rate.valueAsNumber
  const average=timed?(rate*(minutes-low)+fields.reduced.valueAsNumber*low)/minutes:rate
  output.textContent=wh.toLocaleString('pl-PL')+' Wh · około '+money(Math.round(average*wh/10))+
    (timed?' · '+low+' min w niższej strefie. Koniec '+(observedEnd?new Date(observedEnd).toLocaleString('pl-PL'):'w chwili zapisu')+', czas lokalny.':'')
}
$('#job').oninput=previewEnergy
function openForm(mode,r={},run=null){
  form.reset()
  $('#editConflict').hidden=true
  resetCalibration()
  $('#calibration').open=false
  $('#palette').hidden=mode!=='add'
  $('#palette').open=false
  $('#catalogue').hidden=mode!=='add'||!reels.length
  $('#catalogue').open=false
  if(!$('#catalogue').hidden) filterTemplates()
  action=mode
  current={id:r.id,version:r.version,request_id:crypto.randomUUID()}
  const job=mode==='job', correction=mode==='correct'
  if(job) fields.printer.value=activeStation?.label??''
  const editing=mode==='annotate'
  $('#annotations').hidden=$('#annotations').disabled=!(job||editing)
  if(editing){
    current.revision=r.revision
    fields.note.value=r.note
    fields.printer.value=r.printer
    fields.favorite.checked=Boolean(r.favorite)
  }
  $('#weighLabel').hidden=mode!=='edit'
  $('#extras').hidden=!(job||correction)
  $('#extras').open=correction
  $('#extras summary').textContent=correction?'Zużycie poszczególnych szpul':'Inne szpule w tym wydruku'
  $('#amounts').replaceChildren()
  fields.grams.disabled=fields.grams.parentNode.hidden=correction||editing
  const lines=correction?r.usage:job?reels.filter(x=>!x.archived&&x.id!==r.id && (x.grams>0||run?.protected.includes(x.id))):[]
  for(const u of lines){
    const id=correction?u.reel_id:u.id
    const name=correction?u.label:u.name+' · '+u.material
    const note=correction?(u.removed?'usunięta, tylko historia':u.weighed?'po ważeniu, tylko historia':u.history_only?'tylko historia':'aktualizuje stan'):run?.protected.includes(id)?'po ważeniu, tylko historia':u.grams+' g dostępne'
    const label=node('label','SP-'+id+' · '+name+' ('+note+')')
    const input=node('input','')
    input.type='number'
    input.step='0.01'
    input.min=0
    input.max=correction||run?.protected.includes(id)?10000000:u.grams
    input.required=correction
    input.placeholder='Zużycie (g)'
    input.value=correction?u.grams:''
    input.dataset.id=id
    input.dataset.version=correction?u.revision:u.version
    label.append(input)
    $('#amounts').append(label)
  }
  $('#job').hidden=$('#job').disabled=!job
  observedEnd=run?.finished?Date.parse(run.finished.replace(' ','T')+'Z'):null
  if(job) loadRates()
  if(mode==='add'&&defaults.price!=null) fields.price.value=defaults.price
  $('#reel').hidden=$('#reel').disabled=job||correction||editing
  $('#remove').hidden=mode!=='edit'
  $('#warning').textContent=''
  $('dialog h2').textContent=job?'Rozlicz · '+r.name:mode==='edit'?'Edytuj szpulę':'Nowa szpula'
  const historyOnly=run?.protected.includes(r.id)
  $('#mass').textContent=historyOnly?'Zużycie (g), po ważeniu tylko historia':job?'Zużycie (g), dostępne '+r.grams+' g':'Pozostało netto (g)'
  fields.grams.min=job?0.01:0
  fields.grams.max=job&&!historyOnly?r.grams:10000000
  fields.grams.value=job?(estimate(r,options())?.grams??''):1000
  if(mode==='edit'){
    fillProfile(r)
    for(const key of ['shelf','slot','grams','memo']) fields[key].value=r[key]??''
  }
  fields.locked.checked=Boolean(r.locked)
  fields.slot.disabled=Boolean(r.parked)
  if(r.parked) $('#warning').textContent='Szpula w drukarce '+r.parked.label+' · '+r.parked.slot+'. Zmień profil, aby zwolnić podajnik.'
  fields.forgetTag.parentNode.hidden=!r.tagged
  fields.slot.onchange()
  if(correction) $('dialog h2').textContent='Korekta · '+r.title
  if(editing) $('dialog h2').textContent=r.title
  if(mode==='edit'){
    editBase={...r}
    originalForm=Object.fromEntries(new FormData(form))
  }
  modal.showModal()
}
fields.slot.onchange=()=>{
  fields.locked.disabled=!fields.slot.value
  if(fields.locked.disabled) fields.locked.checked=false
}
let editBase,originalForm
const profileLabels={name:'Nazwa',shelf:'Lokalizacja',memo:'Notatka',barcode:'EAN',
  price:'Cena za kg (zł)',color:'Kolor',material:'Materiał',subtype:'Wariant',
  diameter:'Średnica (mm)',density:'Gęstość (g/cm³)',nominal:'Netto z etykiety (g)',
  flow:'Flow Ratio',pa:'PA K'}
function displayValue(reel,key){
  return key==='price'?String(reel.price/100):String(reel[key]??'')
}
function comparableValue(key,value){
  if(key==='color') return value.toLowerCase()
  if(fields[key].type==='number'&&value!=='') return String(Number(value))
  return value.trim()
}
function changedProfile(data){
  if(data.weighed||data.forgetTag||data.locked!==Boolean(editBase.locked)) return
  const patch={}
  for(const [key,value] of Object.entries(Object.fromEntries(new FormData(form)))){
    if(value===originalForm[key]) continue
    if(!Object.hasOwn(profileLabels,key)) return
    patch[key]={before:displayValue(editBase,key),after:value}
  }
  return {id:data.id,patch}
}
async function resolveProfileConflict(payload,editor){
  const response=await api('/state')
  if(!response.ok) throw Error('Nie można pobrać zmian.')
  const state=await response.json()
  if(current!==editor||!modal.open) return
  if(state.epoch!==window.databaseEpoch) throw Error('Baza została zastąpiona. Odśwież stronę.')
  const latest=state.reels.find(r=>r.id===payload.id&&!r.archived)
  if(!latest) throw Error('Brak aktywnej szpuli.')
  if(JSON.stringify(payload)!==JSON.stringify(changedProfile({
    id:editor.id,weighed:$('#gross').value!==''||$('#weighed').checked,
    forgetTag:fields.forgetTag.checked,locked:fields.locked.checked
  })))
    throw Error('Szkic zmienił się podczas porównywania. Zapisz ponownie.')
  const area=$('#conflictValues')
  area.replaceChildren()
  for(const [key,pair] of Object.entries(payload.patch)){
    const value=displayValue(latest,key)
    const actual=comparableValue(key,value)
    if(actual===comparableValue(key,pair.before)||actual===comparableValue(key,pair.after)) continue
    area.append(node('strong',profileLabels[key]),node('p','Serwer · '+(value||'—')),
      node('p','Twój szkic · '+(pair.after||'—')))
  }
  if(!area.childElementCount) throw Error('Stan ponownie się zmienił. Spróbuj zapisać jeszcze raz.')
  $('#useServer').onclick=()=>openForm('edit',latest)
  $('#useMine').onclick=()=>{
    openForm('edit',latest)
    for(const [key,pair] of Object.entries(payload.patch)) fields[key].value=pair.after
    $('#warning').textContent='Przywrócono szkic na aktualnych danych. Sprawdź formularz i wybierz Zapisz.'
    modal.scrollTop=0
  }
  $('#warning').textContent='Ktoś zmienił te same pola. Wybierz wersję.'
  $('#editConflict').hidden=false
  $('#editConflict').scrollIntoView({block:'nearest'})
}
form.addEventListener('input',()=>{$('#editConflict').hidden=true})
async function save(mode){
  const editor=current
  $('#editConflict').hidden=true
  try {
    const data={...current,...Object.fromEntries(new FormData(form))}
    if(mode==='edit'||mode==='add'){
      data.locked=fields.locked.checked
      data.forgetTag=fields.forgetTag.checked
    }
    if(mode==='job'&&data.tariff!=='flat') data.lowMinutes=splitMinutes()
    if(mode==='edit'||mode==='add') data.weighed=$('#gross').value!=='' || $('#weighed').checked
    if(mode==='job'||mode==='correct'){
      data.usage=mode==='job'?[{id:data.id,version:data.version,grams:data.grams}]:[]
      for(const input of document.querySelectorAll('#amounts input')){
        if(mode==='correct'||Number(input.value)>0)
          data.usage.push({id:input.dataset.id,grams:input.value,[mode==='correct'?'revision':'version']:input.dataset.version})
      }
    }
    if(mode==='job'&&data.plannedBasis){
      for(const row of data.usage){
        const component=data.plannedBasis[row.id]
        if(component) row.basis=component
      }
      delete data.plannedBasis
    }
    const payload=(mode==='edit'&&changedProfile(data))||data
    if(payload.patch&&!Object.keys(payload.patch).length){
      modal.close()
      return refresh()
    }
    const response=await api('/'+mode,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    if(!response.ok){
      const {error}=await response.json()
      if(payload.patch&&error==='Konflikt edycji szpuli'){
        await resolveProfileConflict(payload,editor)
        return
      }
      throw Error(error)
    }
    if(current!==editor||!modal.open) return refresh()
    if(mode==='job') saveRates()
    if(data.cloud) resetCloud()
    modal.close()
    await refresh()
  } catch(e){if(current===editor) $('#warning').textContent=e.message}
}
form.onsubmit=e=>{e.preventDefault();save(action)}
function resetCalibration(){
  $('#isFull').checked=false
  $('#setTare').disabled=true
  $('#tareResult').textContent=''
}
function netFromScale(){
  if($('#gross').value==='') return
  const gross=Math.round($('#gross').valueAsNumber*100)
  const core=Math.round(fields.tare.valueAsNumber*100)
  fields.grams.value=Number.isFinite(core)?(gross-core)/100:''
}
$('#isFull').onchange=()=>{$('#setTare').disabled=!$('#isFull').checked}
$('#setTare').onclick=()=>{
  if(!$('#isFull').checked) return
  try{
    const core=calibrateCore($('#gross').valueAsNumber,fields.nominal.valueAsNumber)
    fields.tare.value=core
    netFromScale()
    resetCalibration()
    $('#tareResult').textContent='Szacowana tara '+core+' g · netto '+fields.grams.value+' g. Sprawdź przed zapisem.'
  }catch(error){$('#tareResult').textContent=error.message}
}
fields.nominal.oninput=resetCalibration
$('#gross').oninput=fields.tare.oninput=()=>{resetCalibration();netFromScale()}
fields.grams.oninput=()=>{resetCalibration();$('#gross').value=''}
$('#remove').onclick=()=>{if(confirm('Usunąć szpulę? Historia wydruków pozostanie.'))save('delete')}
$('#add').onclick=()=>openForm('add')
$('#cancel').onclick=()=>modal.close()
const views={stock:'#inventory',plan:'#inventory',log:'#history',workTab:'#workshop',settings:'#preferences'}
for(const button of document.querySelectorAll('nav button')){
  button.onclick=()=>{
    const view=button.id
    document.body.dataset.view=view
    $('nav [aria-current]').removeAttribute('aria-current')
    button.setAttribute('aria-current','page')
    for(const panel of new Set(Object.values(views))) $(panel).hidden=panel!==views[view]
    $('#inventory h1').textContent=view==='plan'?'Planer wydruku':'Szpule'
    window.scrollTo(0,0)
    if(view==='stock'||view==='plan'||view==='log') refresh()
  }
}
const theme=$('#theme')
const systemDark=matchMedia('(prefers-color-scheme: dark)')
function setTheme(){
  document.documentElement.dataset.theme=theme.value==='auto'?(systemDark.matches?'dark':'light'):theme.value
}
systemDark.addEventListener('change',setTheme)
try {
  const saved=localStorage.getItem('theme')
  if(['light','dark'].includes(saved)) theme.value=saved
} catch {}
setTheme()
theme.onchange=()=>{
  setTheme()
  try {localStorage.setItem('theme',theme.value)} catch {}
}
$('#archived').onchange=()=>{shelfFilter=null;draw()}
$('.filters').oninput=event=>{
  if(event.target.id==='search'&&/^sp-\d+$/i.test(event.target.value.trim())) shelfFilter=null
  draw()
}
$('#selection').oninput=drawHistory
for(const button of document.querySelectorAll('#dateRanges button')){
  button.onclick=()=>{
    const range=dateRange(button.dataset.period)
    $('#from').value=range.from
    $('#to').value=range.to
    drawHistory()
  }
}
$('#clear').onclick=()=>{
  for(const control of document.querySelectorAll('#selection input,#selection select')){
    if(control.type==='checkbox') control.checked=false
    else control.value=''
  }
  drawHistory()
}
$('#csv').onclick=()=>{
  if(mobile) return mobile.saveCsv(exportCSV(visible))
  const a=node('a','')
  a.href=URL.createObjectURL(new Blob([exportCSV(visible)],{type:'text/csv'}))
  a.download='wydruki.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
const combineForm=$('#combineForm'), keepReel=$('#keepReel'), otherReel=$('#otherReel')
const combineReport=$('#combineReport'), combineApply=$('#combineApply')
let pendingMerge=null
function clearMerge(){
  pendingMerge=null
  combineReport.textContent=''
  combineApply.hidden=true
}
function listDuplicates(){
  const active=reels.filter(r=>!r.archived)
  $('#combine').hidden=active.length<2
  clearMerge()
  for(const select of [keepReel,otherReel]){
    const previous=select.value
    select.replaceChildren(new Option('Wybierz szpulę',''))
    for(const r of active){
      const label=['SP-'+r.id,r.name,r.material,r.subtype,r.color,r.slot,r.shelf,r.grams+' g','tara '+r.tare+' g'].filter(Boolean).join(' · ')
      select.add(new Option(label,r.id))
    }
    if(active.some(r=>String(r.id)===previous)) select.value=previous
  }
  $('#combineGross').value=''
}
combineForm.oninput=clearMerge
combineForm.onsubmit=async event=>{
  event.preventDefault()
  clearMerge()
  const ref=select=>{
    const {id,version}=reels.find(r=>r.id===Number(select.value))
    return {id,version}
  }
  const draft={keep:ref(keepReel),duplicate:ref(otherReel),gross:$('#combineGross').value}
  pendingMerge=draft
  try{
    const result=await postJSON('/combine-preview',draft)
    if(pendingMerge!==draft) return
    draft.token=result.token
    combineReport.textContent=['Pozostanie SP-'+draft.keep.id+' · '+result.net.toLocaleString('pl-PL')+' g netto',
      'Podajnik: '+(result.slot||'brak'),result.locked?'Blokada przypisania':'',result.tagged?'Powiązanie RFID':'',
      'Przeniesione wydruki: '+result.jobs,'Zostaną połączone notatki. Zachowasz cenę, tarę i parametry pierwszego wpisu.',
      'Etykieta SP-'+draft.duplicate.id+' straci ważność.'].filter(Boolean).join(' · ')
    combineApply.hidden=false
  }catch(error){if(pendingMerge===draft) combineReport.textContent=error.message}
}
combineApply.onclick=async()=>{
  const draft=pendingMerge
  if(!draft?.token||!confirm('To ta sama fizyczna szpula? Usunąć wpis SP-'+draft.duplicate.id+' i zapisać ważenie dla SP-'+draft.keep.id+'?')) return
  combineApply.disabled=true
  for(const field of combineForm.elements) field.disabled=true
  try{
    await postJSON('/combine-apply',{...draft,confirmed:true})
    selectedReels.delete(draft.duplicate.id)
    await refresh()
    $('#batchStatus').textContent='Połączono wpisy. Zachowano SP-'+draft.keep.id+'.'
  }catch(error){clearMerge();combineReport.textContent=error.message}
  finally{
    combineApply.disabled=false
    for(const field of combineForm.elements) field.disabled=false
  }
}

refresh()

const scale=$('#scale'), reading=$('#reading')
let queue=[], index=0, measured=0, pending=false
$('#batch').onclick=()=>{
  queue=candidates.slice()
  index=measured=0
  $('#batchStatus').textContent=''
  showReading()
}
function showReading(){
  if(index===queue.length) return scale.close()
  const r=queue[index]
  $('#position').textContent='Szpula '+(index+1)+' z '+queue.length+' · zapisano '+measured
  $('#scaleReel').textContent=['SP-'+r.id,r.material,r.name,r.shelf,r.slot].filter(Boolean).join(' · ')
  $('#baseline').textContent='Tara '+r.tare+' g · w magazynie '+r.grams+' g netto'
  const ref=r.reference
  $('#reference').textContent=ref?
    'Ostatni zapis masy '+ref.grams+' g ('+ref.created+' UTC) · późniejsze wydruki '+ref.used+' g':
    r.guardUntil?'Niepełna data ważenia z 20.0.3. Sprawdź masę na wadze.':
    r.legacyWeighed?'Data ważenia z 20.0.3 · '+new Date(r.legacyWeighed).toLocaleString('pl-PL')+' · brak masy odniesienia':
    'Brak wcześniejszego pomiaru. Sprawdź masę na wadze.'
  reading.min=r.tare
  reading.max=r.tare+10000000
  reading.value=''
  $('#difference').textContent=$('#scaleError').textContent=''
  if(!scale.open) scale.showModal()
  reading.focus()
}
reading.oninput=()=>{
  const r=queue[index]
  const net=Math.round(reading.valueAsNumber*100)-Math.round(r.tare*100)
  const ref=r.reference
  const expected=ref?Math.round(ref.grams*100)-Math.round(ref.used*100):Math.round(r.grams*100)
  const diff=net-expected
  $('#difference').textContent=reading.validity.valid?
    'Netto '+net/100+' g · '+(ref?'odchylenie od prognozy ':'różnica względem magazynu ')+(diff>0?'+':'')+diff/100+' g':
    'Sprawdź masę brutto i tarę.'
}
function lockScale(locked){
  pending=locked
  for(const control of scale.querySelectorAll('input,button')) control.disabled=locked
}
scale.oncancel=e=>{if(pending) e.preventDefault()}
$('#stopScale').onclick=()=>scale.close()
$('#skipScale').onclick=()=>{index++;showReading()}
scale.onclose=()=>{
  $('#batchStatus').textContent='Ważenie zakończone. Zapisano '+measured+' z '+queue.length+' pomiarów.'
  queue=[]
  refresh()
}
$('#scale form').onsubmit=async e=>{
  e.preventDefault()
  if(pending) return
  const {id,version}=queue[index]
  lockScale(true)
  try {
    const response=await api('/weigh',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id,version,gross:reading.value})})
    if(!response.ok) throw Error((await response.json()).error)
    measured++
    index++
  } catch(error) {
    $('#scaleError').textContent=error.message
    return
  } finally {lockScale(false)}
  showReading()
}

const tagOptions=$('#tagOptions'),tagStatus=$('#tagStatus')
async function postJSON(path,data){
  const response=await api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
  const result=await response.json()
  if(!response.ok) throw Error(result.error)
  return result
}
function proposal(row){
  const panel=node('form','')
  const shade=row.colorName?(row.exactColor?'':'≈ ')+row.colorName:''
  panel.append(node('b',[row.slot,row.material,shade,row.color?'#'+row.color:'',row.current?'SP-'+row.current:''].filter(Boolean).join(' · ')))
  if(!row.action){
    panel.append(node('p',row.reason))
    return panel
  }
  if(row.action==='create'){
    panel.append(node('p',row.name+' · Sprawdź szacowaną masę i wpisz cenę oraz tarę.'))
    for(const [name,title,value] of [['grams','Netto (g)',row.grams],['tare','Tara (g)',''],['price','Cena za kg (zł)',defaults.price??'']]){
      const label=node('label',title)
      const input=node('input','')
      input.type='number'
      input.min='0'
      input.step='.01'
      input.required=true
      input.name=name
      input.value=value
      label.append(input)
      panel.append(label)
    }
  }else panel.append(node('p','SP-'+row.id+' · '+row.name+(row.previous?' · z '+row.previous:'')))
  const caption={create:'Dodaj nową szpulę',bind:'Powiąż RFID',match:'Przypisz szpulę'}[row.action]
  const button=node('button',caption+' · '+row.slot)
  panel.append(button)
  panel.onsubmit=async e=>{
    e.preventDefault()
    if(!confirm(caption+' · '+row.slot+' · '+row.name+'?')) return
    button.disabled=true
    try{
      const data={token:row.token,...Object.fromEntries(new FormData(panel))}
      const result=await postJSON('/ams-apply',data)
      tagOptions.replaceChildren()
      tagStatus.textContent='Zapisano '+result.slot+' · SP-'+result.id
      await refresh()
    }catch(error){tagStatus.textContent=error.message}
    finally{button.disabled=false}
  }
  return panel
}
$('#previewTags').onclick=async()=>{
  tagOptions.replaceChildren()
  tagStatus.textContent=''
  try{
    const {changes}=await postJSON('/ams-preview',{})
    tagOptions.replaceChildren(...changes.map(proposal))
  }catch(error){tagStatus.textContent=error.message}
}
