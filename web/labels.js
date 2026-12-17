import {encode,decode} from './qr.mjs'

const $=s=>document.querySelector(s)
const svgNS='http://www.w3.org/2000/svg'
export function graphic(text){
  const qr=encode(0,'M')
  qr.addData(text,'Byte')
  qr.make()
  const n=qr.getModuleCount()
  const svg=document.createElementNS(svgNS,'svg')
  svg.setAttribute('viewBox','-4 -4 '+(n+8)+' '+(n+8))
  svg.setAttribute('shape-rendering','crispEdges')
  const background=document.createElementNS(svgNS,'rect')
  for(const key of ['x','y']) background.setAttribute(key,-4)
  for(const key of ['width','height']) background.setAttribute(key,n+8)
  background.setAttribute('fill','white')
  const path=document.createElementNS(svgNS,'path')
  let d=''
  for(let y=0;y<n;y++) for(let x=0;x<n;x++)
    if(qr.isDark(y,x)) d+='M'+x+' '+y+'h1v1h-1z'
  path.setAttribute('d',d)
  path.setAttribute('fill','black')
  svg.append(background,path)
  return svg
}

export async function readPhoto(file){
  if(!file || file.size>16*1024*1024) throw Error('Wybierz zdjęcie do 16 MiB.')
  const bitmap=await createImageBitmap(file)
  try{
    const scale=Math.min(1,1800/Math.max(bitmap.width,bitmap.height))
    const canvas=document.createElement('canvas')
    canvas.width=Math.max(1,Math.round(bitmap.width*scale))
    canvas.height=Math.max(1,Math.round(bitmap.height*scale))
    const ctx=canvas.getContext('2d')
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height)
    const pixels=ctx.getImageData(0,0,canvas.width,canvas.height)
    return decode(pixels.data,canvas.width,canvas.height)?.data??''
  }finally{bitmap.close()}
}

function makeLabel(reel){
  const code='SP-'+reel.id
  const tag=document.createElement('article')
  const info=document.createElement('div')
  for(const text of [code,reel.material,reel.name,reel.color]){
    const line=document.createElement('div')
    line.textContent=text
    info.append(line)
  }
  tag.append(graphic(code),info)
  return tag
}

function sheet(reels,roll){
  const doc=document.implementation.createHTMLDocument('SpoolPilot · etykiety')
  const charset=doc.createElement('meta')
  charset.setAttribute('charset','utf-8')
  doc.head.prepend(charset)
  const style=doc.createElement('style')
  style.textContent=`
    @page{size:${roll?'50mm 25mm':'A4'};margin:0}
    *{box-sizing:border-box}body{margin:0;color:#000;font:9pt/1.2 sans-serif}
    section{width:${roll?'50mm':'210mm'};padding:${roll?'0':'11mm 30mm'};
      display:grid;grid-template-columns:repeat(${roll?1:3},50mm);break-after:page}
    section:last-child{break-after:auto}
    article{width:50mm;height:25mm;display:flex;align-items:center;padding:1mm;overflow:hidden;
      break-inside:avoid;outline:${roll?'none':'0.15mm dashed #bbb'};outline-offset:-0.1mm}
    svg{width:22mm;height:22mm;flex:none}article>div{min-width:0;width:25mm}
    article>div>div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    article>div>div:first-child{font-size:11pt;font-weight:bold}
    article>div>div:nth-child(3){font-size:8pt;white-space:normal;overflow-wrap:anywhere;max-height:6.8mm}
    article>div>div:last-child{font-size:7pt}
  `
  doc.head.append(style)
  let page
  reels.forEach((reel,i)=>{
    if(i%(roll?1:33)===0){
      page=doc.createElement('section')
      doc.body.append(page)
    }
    page.append(makeLabel(reel))
  })
  return '<!doctype html>'+doc.documentElement.outerHTML
}

let chosen=[]
export function labels(list){
  chosen=list.slice(0,100)
  $('#labelsCount').textContent=list.length>100?'Zawęź wybór do 100 szpul.':'Etykiety dla wyników: '+list.length
  $('#downloadLabels').disabled=!list.length||list.length>100
  if($('#labels').open) preview()
}
function preview(){
  const target=$('#sample')
  target.replaceChildren()
  if(chosen.length) target.append(makeLabel(chosen[0]))
}
$('#labels').ontoggle=preview
$('#downloadLabels').onclick=()=>{
  const text=sheet(chosen,$('#paper').value==='roll')
  if(window.SpoolPilotMobile) return window.SpoolPilotMobile.saveLabels(text)
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([text],{type:'text/html;charset=utf-8'}))
  a.download='SpoolPilot-etykiety.html'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
$('#labelPhoto').onchange=async e=>{
  const result=$('#scanStatus')
  result.textContent='Odczyt zdjęcia…'
  try{
    const code=await readPhoto(e.target.files[0])
    if(!/^SP-[1-9]\d{0,14}$/.test(code)){
      result.textContent='Nie znaleziono kodu szpuli SP-.'
      return
    }
    $('#search').value=code
    $('#search').dispatchEvent(new Event('input',{bubbles:true}))
    result.textContent=chosen.length?'Odczytano '+code:'Brak '+code+' w tym widoku. Sprawdź archiwum.'
  }catch{result.textContent='Wybierz czytelne zdjęcie kodu do 16 MiB.'}
  finally{e.target.value=''}
}
