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

let chosen=[],previewKey
export function labels(list){
  chosen=list.slice(0,100)
  $('#labelsCount').textContent=list.length>100?'Zawęź wybór do 100 szpul.':'Etykiety dla wyników: '+list.length
  $('#downloadLabels').disabled=!list.length||list.length>100
  if($('#labels').open) preview()
}
function preview(){
  const target=$('#sample')
  const first=chosen[0]
  const key=first?JSON.stringify([first.id,first.material,first.name,first.color]):null
  // The queued details toggle can follow a search input event. Preserve
  // the existing QR when both render the same reel.
  if(key===previewKey) return
  target.replaceChildren()
  if(first) target.append(makeLabel(first))
  previewKey=key
}
$('#labels').ontoggle=()=>{preview();if(!$('#labels').open) stopCamera()}
$('#downloadLabels').onclick=()=>{
  const text=sheet(chosen,$('#paper').value==='roll')
  if(window.SpoolPilotMobile) return window.SpoolPilotMobile.saveLabels(text)
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([text],{type:'text/html;charset=utf-8'}))
  a.download='SpoolPilot-etykiety.html'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
const result=$('#scanStatus')
function filterCode(code){
  $('#search').value=code
  $('#search').dispatchEvent(new Event('input',{bubbles:true}))
  result.textContent=chosen.length?'Odczytano '+code:'Brak '+code+' w tym widoku. Sprawdź archiwum.'
}

const stopCamera=attachScanner({
  camera:$('#scanCamera'),video:$('#finder'),photo:$('#labelPhoto'),result,
  valid:code=>/^SP-[1-9]\d{0,14}$/.test(code),accept:filterCode,
  invalid:'To nie jest etykieta SP-. Pokaż kod szpuli.'
})

export function attachScanner({camera,video,photo,result,valid,accept,invalid,reset=()=>{}}){
  let generation=0,timer,deadline
  function stopCamera(message=''){
    generation++
    if(camera.getAttribute('aria-pressed')!=='true') return
    clearTimeout(timer)
    clearTimeout(deadline)
    video.srcObject?.getTracks().forEach(track=>track.stop())
    video.srcObject=null
    video.hidden=true
    camera.textContent='Skanuj aparatem'
    camera.setAttribute('aria-pressed','false')
    result.textContent=message
  }
  camera.hidden=!navigator.mediaDevices?.getUserMedia
  camera.onclick=async()=>{
    if(camera.getAttribute('aria-pressed')==='true') return stopCamera()
    reset()
    const token=++generation
    camera.setAttribute('aria-pressed','true')
    camera.textContent='Zatrzymaj aparat'
    result.textContent='Zezwól na dostęp do aparatu.'
    deadline=setTimeout(()=>stopCamera('Upłynęła minuta. Spróbuj ponownie lub wybierz zdjęcie.'),60000)
    try{
      const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false})
      if(token!==generation){
        stream.getTracks().forEach(track=>track.stop())
        return
      }
      const fail=()=>{if(token===generation) stopCamera('Przerwano odczyt. Wybierz zdjęcie lub spróbuj ponownie.')}
      stream.getVideoTracks()[0].onended=fail
      video.srcObject=stream
      video.hidden=false
      await video.play()
      if(token!==generation) return
      result.textContent='Pokaż cały kod QR w kadrze.'
      const frame=document.createElement('canvas')
      const ctx=frame.getContext('2d',{willReadFrequently:true})
      function scan(){
        if(token!==generation) return
        try{
          if(video.readyState>=2 && video.videoWidth && video.videoHeight){
            const scale=Math.min(1,960/Math.max(video.videoWidth,video.videoHeight))
            const w=frame.width=Math.max(1,Math.round(video.videoWidth*scale))
            const h=frame.height=Math.max(1,Math.round(video.videoHeight*scale))
            ctx.drawImage(video,0,0,w,h)
            const code=decode(ctx.getImageData(0,0,w,h).data,w,h)?.data
            if(valid(code)){
              stopCamera()
              accept(code)
              return
            }
            if(code) result.textContent=invalid
          }
          timer=setTimeout(scan,240)
        }catch{fail()}
      }
      scan()
    }catch{
      if(token===generation) stopCamera('Brak dostępu do aparatu. Sprawdź uprawnienia lub wybierz zdjęcie.')
    }
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden) stopCamera()})
  window.addEventListener('pagehide',()=>stopCamera())
  new MutationObserver(()=>stopCamera()).observe(document.body,{attributes:true,attributeFilter:['data-view']})

  photo.onchange=async e=>{
    stopCamera()
    reset()
    const token=++generation
    result.textContent='Odczyt zdjęcia…'
    try{
      const code=await readPhoto(e.target.files[0])
      if(token!==generation) return
      if(valid(code)) accept(code)
      else result.textContent=invalid
    }catch{if(token===generation) result.textContent='Wybierz czytelne zdjęcie kodu do 16 MiB.'}
    finally{e.target.value=''}
  }
  return stopCamera
}
