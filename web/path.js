const palette=['#65e3cb','#fbb35f','#bba6ff','#ff839a','#79caff','#d6eb73']
const TAU=Math.PI*2
const fmt=n=>n.toLocaleString('pl-PL',{maximumFractionDigits:2})
function node(tag,text=''){
  const item=document.createElement(tag)
  item.textContent=text
  return item
}
function arc([,x,y,a,b,cx,cy,clockwise]){
  const start=Math.atan2(y-cy,x-cx)
  const end=Math.atan2(b-cy,a-cx)
  const span=(clockwise?start-end:end-start)+TAU
  return {cx,cy,r:Math.hypot(x-cx,y-cy),start,sweep:(clockwise?-1:1)*(span%TAU||TAU)}
}
function draw(canvas,segments,travel){
  const ctx=canvas.getContext('2d')
  ctx.setTransform(1,0,0,1,0,0)
  ctx.fillStyle='#102b2d'
  ctx.fillRect(0,0,canvas.width,canvas.height)
  let left=Infinity,right=-Infinity,bottom=Infinity,top=-Infinity
  function include(x,y){
    left=Math.min(x,left)
    bottom=Math.min(y,bottom)
    top=Math.max(y,top)
    right=Math.max(x,right)
  }
  const visible=segments.filter(s=>travel||s[0]>=0)
  for(const s of visible){
    include(s[1],s[2])
    include(s[3],s[4])
    if(s.length>5){
      const {cx,cy,r,start,sweep}=arc(s)
      for(let i=1;i<32;i++){
        const angle=start+sweep*i/32
        include(cx+r*Math.cos(angle),cy+r*Math.sin(angle))
      }
    }
  }
  if(!visible.length) return 'Brak widocznych ścieżek. Sprawdź przejazdy i numer warstwy.'
  const scale=Math.min((canvas.width-72)/Math.max(right-left,.01),(canvas.height-72)/Math.max(top-bottom,.01))
  ctx.translate(canvas.width/2,canvas.height/2)
  ctx.scale(scale,-scale)
  ctx.translate(-(left+right)/2,-(bottom+top)/2)
  const pitch=10**Math.ceil(Math.log10(42/scale))
  ctx.strokeStyle='#244448'
  ctx.lineWidth=1/scale
  ctx.beginPath()
  for(let i=Math.floor(left/pitch);i<=Math.ceil(right/pitch);i++){
    ctx.moveTo(i*pitch,bottom-30/scale)
    ctx.lineTo(i*pitch,top+30/scale)
  }
  for(let j=Math.floor(bottom/pitch);j<=Math.ceil(top/pitch);j++){
    ctx.moveTo(left-30/scale,j*pitch)
    ctx.lineTo(right+30/scale,j*pitch)
  }
  ctx.stroke()
  ctx.lineCap='round'
  for(const s of visible){
    const [tool,x,y,a,b]=s
    ctx.beginPath()
    ctx.moveTo(x,y)
    if(s.length===5) ctx.lineTo(a,b)
    else{
      const {cx,cy,r,start,sweep}=arc(s)
      ctx.arc(cx,cy,r,start,start+sweep,sweep<0)
    }
    ctx.lineWidth=(tool<0?1.5:3)/scale
    ctx.strokeStyle=tool<0?'#84a2a3':palette[tool%palette.length]
    ctx.stroke()
  }
  return 'Zakres XY · '+fmt(right-left)+' × '+fmt(top-bottom)+' mm · siatka '+fmt(pitch)+' mm'
}

export function preview(data,open,inspect){
  const panel=node('details')
  panel.className='toolpath'
  panel.append(node('summary','Podgląd ścieżek XY · warstwa '+data.path.layer))
  const label=node('label','Warstwa do wyświetlenia')
  const layer=node('input')
  layer.type='number'
  layer.min=1
  layer.max=Math.min(data.layers||100000,100000)
  layer.required=true
  layer.value=data.path.layer
  label.append(layer)
  const load=node('button','Pokaż warstwę')
  load.onclick=()=>{
    if(layer.reportValidity()) inspect(layer.valueAsNumber)
  }
  const travel=node('input')
  travel.type='checkbox'
  const toggle=node('label')
  toggle.append(travel,' Pokaż przejazdy bez ekstruzji')
  const canvas=node('canvas')
  canvas.width=900
  canvas.height=540
  canvas.setAttribute('role','img')
  canvas.setAttribute('aria-label','Rzut XY warstwy '+data.path.layer)
  const desc=node('p')
  const legend=node('div')
  const {segments,omitted}=data.path
  for(const tool of new Set(segments.map(s=>s[0]).filter(t=>t>=0))){
    const chip=node('span','T'+tool)
    const swatch=node('canvas')
    swatch.width=swatch.height=12
    const ctx=swatch.getContext('2d')
    ctx.fillStyle=palette[tool%palette.length]
    ctx.fillRect(0,0,12,12)
    chip.prepend(swatch)
    legend.append(chip)
  }
  function paint(){desc.textContent=draw(canvas,segments,travel.checked)}
  travel.onchange=paint
  panel.ontoggle=()=>{if(panel.open) paint()}
  panel.append(label,load,canvas,legend,toggle,desc)
  if(omitted) panel.append(node('p','Niepełny widok. Pominięte ruchy: '+omitted+'.'))
  if(data.path.uncertain) panel.append(node('p','Niepewny odczyt ekstruzji. Sprawdź ścieżki w slicerze.'))
  panel.append(node('p','Kolory oznaczają narzędzia. Podgląd nie sprawdza kolizji.'))
  panel.open=open
  return panel
}
