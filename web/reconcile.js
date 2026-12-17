import {allocate} from './ledger.mjs'
const $=s=>document.querySelector(s)
function node(tag,text=''){
  const el=document.createElement(tag)
  el.textContent=text
  return el
}
const val=id=>$(id).valueAsNumber
const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:4})
function input(title,type,value,max){
  const label=node('label',title)
  const field=node('input')
  field.type='number'
  field.min=type==='start'?1:0
  field.max=max
  field.value=value
  field.className=type
  label.append(field)
  return label
}
export function reconcile(openDraft){
  const panel=$('#split'), rows=$('#segments'), result=$('#estimateResult'), review=$('#reviewUsage')
  let reels=[],source=null
  function selectReels(select){
    const value=select.value
    select.replaceChildren(new Option('Wybierz szpulę',''))
    for(const r of reels) select.add(new Option(['SP-'+r.id,r.slot,r.material,r.name,r.grams+' g'].filter(Boolean).join(' · '),r.id))
    select.value=value
  }
  function segment(tool,start=1){
    const row=node('div')
    row.dataset.tool=tool
    const label=node('label','T'+tool+' · szpula')
    const select=node('select')
    selectReels(select)
    label.append(select)
    const remove=node('button','Usuń zmianę')
    remove.hidden=start===1
    remove.onclick=()=>{row.remove();calculate()}
    row.append(label,input('Od warstwy','start',start,100000),input('Zmiany AMS','changes',0,100000),remove)
    row.querySelector('.start').disabled=start===1
    rows.append(row)
  }
  function reset(file){
    source=file
    const details=file?.extrusion.length>0
    const layers=file?.layers||1
    $('#sourceName').textContent=file?file.name+' · '+(details?'Podział według ekstruzji':'Szacunek liniowy'):'Ręczne dane jednego narzędzia · szacunek liniowy'
    $('#manualSplit').hidden=!file
    $('#fullMass').parentNode.hidden=!!file
    $('#layerTotal').disabled=!!file?.layers
    $('#layerTotal').value=$('#stopAt').value=layers
    $('#progressPct').parentNode.hidden=details
    $('#progressPct').value=0
    $('#includeStop').checked=true
    rows.replaceChildren()
    const buttons=$('#newSegment')
    buttons.replaceChildren()
    const masses=file?.tools??[null]
    masses.forEach((g,tool)=>{
      if(g===0) return
      segment(tool)
      const add=node('button','Dodaj zmianę szpuli T'+tool)
      add.onclick=()=>{
        if(rows.children.length>=100) return
        const starts=[...rows.querySelectorAll('[data-tool="'+tool+'"] .start')].map(i=>Number(i.value))
        segment(tool,Math.max(...starts)+1)
        calculate()
      }
      buttons.append(add)
    })
    calculate()
  }
  function calculate(){
    review.disabled=true
    result.replaceChildren()
    if(!panel.open) return
    try{
      const data={...source,tools:source?.tools??[val('#fullMass')],layers:val('#layerTotal')}
      if(!data.tools.some(g=>g>0)) throw Error('Podaj masę całego wydruku.')
      const segments=[...rows.children].map(row=>({
        tool:Number(row.dataset.tool),start:row.querySelector('.start').valueAsNumber,
        changes:row.querySelector('.changes').valueAsNumber,
        reel:reels.find(r=>r.id===Number(row.querySelector('select').value))
      }))
      const options={stop:val('#stopAt'),include:$('#includeStop').checked,
        waste:val('#allowance'),startup:val('#startup'),loss:val('#purge'),
        progress:source?.extrusion.length?0:val('#progressPct')}
      const plan=allocate(data,segments,options)
      if(options.progress===0&&(options.stop<data.layers||!options.include)){
        const other=allocate(data,segments,{...options,include:!options.include})
        const [low,high]=options.include?[other.total,plan.total]:[plan.total,other.total]
        result.append(node('p','Zakres przy zatrzymaniu na warstwie '+options.stop+' · '+fmt(low)+'–'+fmt(high)+' g'))
      }
      const partial=options.progress>0?options.progress<100:options.stop<data.layers||!options.include
      const summary=options.progress>0?'Postęp '+options.progress+'%':
        'Warstwy '+(options.stop-(options.include?0:1))+'/'+data.layers
      const sourceLabel=source?.extrusion.length?'Ekstruzja':'Szacunek liniowy'
      result.append(node('b',summary+' · '+fmt(plan.total)+' g'))
      const notes=[sourceLabel+' · '+summary]
      for(const row of plan.rows){
        const text='T'+row.tool+' · SP-'+row.reel.id+' · '+row.start+'–'+row.end+
          ' · '+fmt(row.base)+' g × '+fmt(row.ratio)+' + zapas '+fmt(row.waste)+
          ' g + start '+fmt(row.startup)+' g + AMS '+fmt(row.purge)+' g → '+fmt(row.grams)+' g'
        notes.push(text)
        result.append(node('p',text))
      }
      if(!plan.usage.length) return
      for(const u of plan.usage){
        if(u.grams>reels.find(r=>r.id===u.id).grams){
          result.append(node('p','Za mało filamentu na SP-'+u.id+'. Sprawdź odczyt i podział.'))
          return
        }
      }
      review.disabled=false
      const note=notes.join('\n')
      review.onclick=()=>openDraft(plan.usage,partial,note.length<=1000?note:notes[0],source?.name)
    }catch(error){result.append(node('p',error.message))}
  }
  $('#manualSplit').onclick=()=>reset(null)
  $('#layerTotal').oninput=()=>{$('#stopAt').value=$('#layerTotal').value}
  panel.oninput=calculate
  panel.ontoggle=calculate
  document.addEventListener('plateCleared',()=>{
    if(source) reset(null)
  })
  document.addEventListener('plateSelected',e=>{
    reset(e.detail)
    panel.open=true
    calculate()
    panel.scrollIntoView({block:'start'})
  })
  reset(null)
  return state=>{
    reels=state.reels.filter(r=>!r.archived&&r.grams>0)
    for(const select of rows.querySelectorAll('select')) selectReels(select)
    calculate()
  }
}
