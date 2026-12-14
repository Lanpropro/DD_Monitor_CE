const $=id=>document.getElementById(id)
const root=document.documentElement
const svg=(s,view='0 0 24 24')=>'<svg class="icon" viewBox="'+view+'" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+s+'</svg>'
const paths={
  tv:'M3 6h18v14H3zM8 2l4 4 4-4',
  follow:'M12 21 3.5 12.5C-2 6 7 0 12 7c5-7 14-1 8.5 5.5Z',
  clear:'M5 6l1 15h12l1-15M10 10v7M14 10v7M3 6h18M9 6V3h6v3',
  replay:'M3 11a9 9 0 1 1 2 7M3 5v6h6m2-3v8l6-4z',
  notice:'M5 16v-6a7 7 0 0 1 14 0v6l2 2H3zM10 21h4',
  theme:'M19 16A9 9 0 0 1 8 4a9 9 0 1 0 11 12Z',
  back:'m14 6-6 6 6 6',next:'m9 6 6 6-6 6',close:'m6 6 12 12M18 6 6 18',
  reset:'M4 5v5h5M4 10a8 8 0 1 1 1.5 7',plus:'M12 5v14M5 12h14',
  pause:'M9 6v12M15 6v12',play:'M7 4v16l12-8Z',
  volume:'M3 9h4l5-5v16l-5-5H3zM16 8q4 4 0 8M19 5q7 7 0 14',
  mute:'M3 9h4l5-5v16l-5-5H3zM16 10l5 5m0-5-5 5',
  full:'M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6',
  live:'M8 8a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14',
  down:'m5 9 7 7 7-7',tick:'m5 12 4 4 10-10',move:'M4 8h16m-4-4 4 4-4 4m4 4H4m4-4-4 4 4 4'
}
const rect=(x,y,w,h)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="2"/>'
const draw={
  functions:[3,14].map(x=>[3,14].map(y=>rect(x,y,7,7)).join('')).join(''),
  pip:rect(2,4,20,16)+rect(11,11,8,6),layout:rect(3,3,18,18)+'<path d="M14 3v18M14 12h7"/>',
  global:rect(2,4,20,16)+'<path d="M6 10h12M6 15h12M9 8v4M15 13v4"/>',
  monitor:rect(3,5,18,14)+'<path d="M5 12h4l2-4 3 8 2-4h3"/>',
  settings:'<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
  search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',
  more:[5,12,19].map(x=>'<circle cx="'+x+'" cy="12" r=".8"/>').join(''),
  all:rect(3,7,18,14)+'<path d="M6 3h12m-8 8 5 3-5 3Z"/>'
}
const icon=k=>svg(draw[k]||'<path d="'+paths[k]+'"/>')
const btn=(key,text,cls='flat')=>'<button class="'+cls+'" data-do="'+key+'">'+text+'</button>'
const actors={star:'蓝灰发助手-DD星夜图标-B站小电视-v1.png',pink:'粉发助手-DD星夜贴纸-B站小电视-v1.png',blue:'蓝灰发助手-DD休闲装Q版小人-v2.png',scene:'蓝灰发助手-DD休闲装比耶场景-v2.png'}
const labels={welcome:'欢迎使用',login:'登录 B 站',import:'导入关注',invite:'导览邀请',end:'教学完成',home:'退出后的示例画面'}
const groups=[['follow','functions'],['layout','clear','global','replay','pip'],['monitor','notice','theme','settings']]
const options={
  skin:['界面主题',{light:'浅色',dark:'深色'}],progress:['导览进度',{number:'数字',dots:'圆点',bars:'分段'}],
  fill:['气泡材质',{solid:'纯色',trans:'半透明',glass:'毛玻璃'}],halo:['目标高亮',{edge:'描边',glow:'发光',wash:'填充'}],
  speed:['演示速度',{0.5:'0.5×',1:'1×',1.5:'1.5×'}]
}
const defaults={skin:'light',progress:'dots',fill:'trans',halo:'edge',speed:'1',actor:'star',shade:35}
let prefs={...defaults}, page='welcome', imported=[], chosen=new Set([0,1]), run
const lesson=id=>lessons.find(s=>s.id===id)
const name=i=>'主播 '+String.fromCharCode(65+i)
const colors=[['#77cced','#435ab4'],['#ffb58c','#ef607d'],['#77d7bb','#1b887c'],['#aea2ea','#7851bc'],['#e4bf7f','#ba7748'],['#98a4b2','#516072']]
const avatar=i=>'<span class="avatar '+(i<4?'live':'')+'" style="--a:'+colors[i][0]+';--b:'+colors[i][1]+'">'+name(i).slice(-1)+'</span>'
function buildControls(){
  $('page').innerHTML=stages.map(id=>{
    const s=lesson(id)
    return '<option value="'+id+'">'+(s?'第 '+s.chapter+' 章 · '+s.title:labels[id])+'</option>'
  }).join('')
  $('options').innerHTML=Object.entries(options).map(([key,[title,choices]])=>
    '<label>'+title+'</label><div class="segments" role="group" aria-label="'+title+'">'+Object.entries(choices).sort(([a],[b])=>key==='speed'?+a- +b:0).map(([k,v])=>
      '<button data-key="'+key+'" data-value="'+k+'">'+v+'</button>').join('')+'</div>').join('')
  const compact=matchMedia('(max-width:1060px)')
  $('controls').hidden=compact.matches
  compact.addEventListener('change',e=>{
    if(e.matches){$('controls').hidden=true;applyPrefs()}
  })
  $('page').onchange=e=>{
    if(compact.matches)$('controls').hidden=true
    go(e.target.value)
  }
  $('actor').onchange=e=>{prefs.actor=e.target.value;applyPrefs();if(['welcome','login','end'].includes(page))sheet()}
  $('shade').oninput=e=>{prefs.shade=+e.target.value;applyPrefs()}
}
function applyPrefs(){
  root.classList.toggle('dark',prefs.skin==='dark')
  root.dataset.fill=prefs.fill
  root.dataset.halo=prefs.halo
  root.style.setProperty('--veil',prefs.shade/100)
  root.style.setProperty('--speed',prefs.speed)
  $('amount').textContent=prefs.shade+'%'
  $('shade').value=prefs.shade
  $('actor').value=prefs.actor
  $('toggle').innerHTML=icon('settings')+($('controls').hidden?'设计预览':'收起面板')
  document.querySelectorAll('[data-key]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.value===prefs[b.dataset.key]))
  document.querySelectorAll('[data-go]').forEach(b=>b.setAttribute('aria-current',b.dataset.go===page))
}
function buildApp(){
  $('rail').innerHTML=groups.map((items,i)=>'<div id="area'+(i+1)+'">'+items.map(id=>'<div id="'+id+'" class="tool '+(id==='follow'?'active':'')+'">'+icon(id)+'</div>').join('')+'</div>').join('')
  const sample=page!=='home'
  const rooms=sample?[0,1,2,3,4,5]:imported
  $('list').innerHTML='<div class="row"><h2>关注</h2><small>'+rooms.filter(i=>i<4).length+' / '+rooms.length+'</small><span class="grow"></span><span id="add">'+icon('plus')+'</span>'+icon('more')+'</div>'+
    '<div class="search">'+icon('search')+'搜索主播或房间号</div><div class="tools">'+icon('all')+icon('live')+'<span class="grow"></span>'+icon('reset')+icon('down')+'</div>'+
    '<div class="section">'+icon('down')+' 默认关注 <span class="grow"></span>'+rooms.length+'</div>'+
    rooms.map(i=>'<div class="person" id="room'+i+'">'+avatar(i)+'<div>'+name(i)+'<small>'+(i<4?'直播中':'未开播')+'</small></div>'+icon('more')+'</div>').join('')
  const s=lesson(page)
  if(s)$(s.id)?.classList.add('current')
  const layout=s?.chapter>4
  const active=page==='double'||page==='home'?[]:page==='drag'?[0]:page==='add'?[0]:s?.chapter>=4||page==='end'?[0,1]:[0,1,2,3]
  if(s?.chapter>=6||page==='divider')active.reverse()
  wall(active,layout)
}
function skyline(){
  const towers=Array.from({length:30},(_,j)=>{
    const x=j*24,y=165+(j*61)%110
    return '<rect x="'+x+'" y="'+y+'" width="25" height="200" fill="url(#tower)"/>'+
      '<rect x="'+(x+10)+'" y="'+(y-7)+'" width="3" height="10" fill="#603a62"/>'
  }).join('')
  return '<pattern id="tower" width="15" height="22" patternUnits="userSpaceOnUse">'+
    '<rect width="15" height="22" fill="#493157"/><path d="M4 5h4m-4 5h4m4 6h2" stroke="#ffce8e" opacity=".65" stroke-width="2"/></pattern>'+
    '<path fill="#985878" d="M0 183H92V154h54v65h105v-39h20v-27h18v56h54v-38h50v30h79v-46h47v53h121v120H0Z"/>'+
    towers+'<path fill="#2c213f" d="M0 311h155v-31h106v43h210v-29h169v85H0Z"/>'+
    '<path stroke="#2c213f" stroke-width="5" fill="none" d="M-20 190Q217 322 450 204T700 196M450 362V122m-28 20h56"/>'
}
function scene(i,mini=false){
  const palettes=[['#2b6ca0','#a1dadf','#fff6cf','#4f91aa','#285878','#153a59'],['#735693','#eda89c','#ffe8aa','#bd777b','#864867','#36264d'],['#1b3955','#74a69f','#c9e8c2','#558788','#29565d','#193342'],['#393464','#aba3e3','#fff9db','#8577ba','#574e8b','#29264e']]
  const [sky,low,sun,far,near,front]=palettes[i%4]
  const x=[356,252,383,308][i%4]
  const gid=(mini?'miniSky':'sky')+i
  const trees=Array.from({length:21},(_,j)=>{
    const a=14+j*31, h=16+((j*57+i*7)%64),y=315-Math.abs(a-316)*.17
    return '<path fill="'+front+'" d="M'+a+' '+(y-h)+'l-'+h*.22+' '+h+'h'+h*.44+'Z"/>'
  }).join('')
  return '<div class="scene"><svg viewBox="0 0 640 360" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">'+
    '<defs><linearGradient id="'+gid+'" x2="0" y2="1"><stop stop-color="'+sky+'"/><stop offset=".66" stop-color="'+low+'"/><stop offset="1" stop-color="'+sky+'"/></linearGradient></defs>'+
    '<rect width="640" height="360" fill="url(#'+gid+')"/><circle cx="'+x+'" cy="118" r="75" fill="'+sun+'" opacity=".09"/><circle cx="'+x+'" cy="118" r="40" fill="'+sun+'"/>'+
    '<g class="drift" fill="white" opacity=".32"><path d="M43 102 Q77 88 99 93 Q141 65 172 94 Q204 94 219 102Z M364 75 Q386 69 404 70 Q437 47 464 68 Q493 65 528 75Z"/></g>'+
    (i===1?skyline().replaceAll('tower',gid+'Tower'):
    '<path fill="'+far+'" d="M0 180L70 134 107 159 196 94 288 171 329 145 392 191 482 130 544 159 606 106 640 121V220H0Z"/>'+
    '<path fill="#edf6ff" opacity=".6" d="M152 126L196 94 230 123 199 112 191 118 186 110Z M568 138L606 106 639 121 607 117 599 127 596 119Z"/>'+
    '<path fill="'+near+'" d="M0 140Q151 158 227 211L289 226H0Z M640 148Q542 162 470 204L407 218H640Z"/>'+
    '<path stroke="'+sun+'" opacity=".46" stroke-width="3" d="M'+(x-29)+' 227h71m-84 9h32m-18 12h68m-52 12h53m-96 16h125"/>'+
    '<path fill="'+front+'" d="M0 248Q201 289 321 312Q414 278 640 244V360H0Z"/>'+trees+
    (i===2?'<g class="drift" fill="#fdd790"><path d="M282 99a30 30 0 1 1 52 0l-19 25h-14z"/><path d="M306 120q-27-66 3-66t2 66" fill="#ec7c58"/><path d="M302 128h12l-2 8h-8Z" fill="#382e50"/></g>':''))+'</svg></div>'
}
function content(i,n){
  if(i==null)return '<span class="empty">'+icon('plus')+'添加直播间</span>'
  const target=n===0
  return scene(i)+'<div class="livebar"><i></i>'+name(i)+'</div><div class="ctl"><span '+(target?'id="pause"':'')+'>'+icon('pause')+icon('reset')+'</span><span '+(target?'id="volume"':'')+'>'+icon('volume')+'<em></em></span><b '+(target?'id="chat"':'')+'>弹</b><span class="grow"></span><span class="secondary">录制</span><span '+(target?'id="full"':'')+'>'+icon('full')+icon('close')+'</span></div>'
}
function wall(rooms,split=false){
  $('wall').className=split?'split':''
  $('wall').style.removeProperty('--first')
  $('wall').innerHTML=Array.from({length:split?2:6},(_,n)=>'<div class="tile '+(n===0||split?'large':'')+'" id="tile'+n+'">'+content(rooms[n],n)+'</div>').join('')+(split?'<div id="divide"></div>':'')
}
function sheet(){
  let art=actors[prefs.actor],tag='',title='',copy='',actions='',extra=''
  switch(page){
    case 'welcome':
      tag='新手导览';title='欢迎来到<br>DD 监控室 CE'
      copy='把喜欢的主播放在同一面画面墙上。先添加关注，或直接看看怎么用。'
      actions=btn('login','快速设置 '+icon('next'),'primary')+btn('invite','跳过设置');break
    case 'login':
      tag='快速设置 · 1 / 2';title='登录 B 站账号'
      copy='登录后可以选择要导入的关注。这里仅模拟流程，不需要扫码或填写账号。'
      actions=btn('connect','模拟登录','primary')+btn('invite','暂不登录');break
    case 'import':
      art=null;tag='快速设置 · 2 / 2';title='导入关注'
      copy='勾选想添加的示例主播，稍后也可以自己添加。'
      extra=[0,1,2].map(i=>'<label class="pick">'+avatar(i)+name(i)+'<input type="checkbox" value="'+i+'" '+(chosen.has(i)?'checked':'')+'></label>').join('')
      actions=btn('save','导入已选','primary')+btn('invite','跳过');break
    case 'invite':
      art=null;tag='准备就绪';title='要看看怎么用吗？'
      copy='七个小章节带你认识监控室。用示例直播演示，不需要跟着操作，随时可以跳过。'
      actions=btn('start','开始导览 '+icon('next'),'primary')+btn('home','自己探索');break
    case 'end':
      tag='新手导览 · 完成';title='准备好开始观看了！'
      copy='更多进阶教学和实用技巧，可以随时在「设置 → 使用指南」中查看。'
      actions=btn('home','开始使用','primary');break
    default:$('dialog').replaceChildren();return
  }
  $('dialog').innerHTML='<article class="sheet '+(!art?'noart':'')+'">'+(art?'<div class="art '+(prefs.actor==='scene'?'sceneart':'')+'"><img alt="导览助手" src="../character-concepts/'+art+'"></div>':'')+
    '<div class="copy"><div class="overline">'+icon(page==='end'?'tick':'tv')+tag+'</div><h1>'+title+'</h1><p>'+copy+'</p>'+extra+'<div class="actions">'+actions+'</div></div></article>'
}

function bubble(s){
  const inChapter=lessons.filter(item=>item.chapter===s.chapter)
  const dots=prefs.progress==='number'?'':'<div class="progress '+prefs.progress+'">'+chapters.map((_,i)=>'<i class="'+(i<s.chapter?'passed':'')+'"></i>').join('')+'</div>'
  const sub=inChapter.length>1?' · '+(inChapter.indexOf(s)+1)+'/'+inChapter.length:''
  $('dialog').innerHTML='<article class="bubble" id="bubble"><div class="overline">'+
    '<button data-do="prev" aria-label="上一步">'+icon('back')+'</button>'+chapters[s.chapter-1]+sub+'<span class="grow"></span>'+
    (prefs.progress==='dots'?dots:'第 '+s.chapter+' / 7 章')+'</div>'+(prefs.progress==='bars'?dots:'')+
    '<h2>'+s.title+'</h2><p>'+s.body+'</p><div class="actions">'+btn('skip','跳过 '+icon('down'))+
    '<span class="grow"></span>'+btn('repeat',icon('reset')+'重看')+btn('next',s===lessons.at(-1)?'完成':'下一步','primary')+'</div>'+
    '<div id="skipMenu" hidden>'+btn('chapter','跳过当前章节')+btn('home','结束全部导览')+'</div></article>'
}
function rectOf(el){
  const r=el.getBoundingClientRect(), base=$('mask').getBoundingClientRect()
  return {x:r.x-base.x,y:r.y-base.y,w:r.width,h:r.height}
}
const clamp=(x,a,b)=>Math.max(a,Math.min(x,b))
function spotlight(){
  const s=lesson(page), W=$('mask').clientWidth,H=$('mask').clientHeight
  const targets=page==='overview'?['rail','list','wall']:s?s.target.split(','):[]
  // 和 WorkspaceControls.toggle_popup 一样从按钮右侧展开，提前给弹窗留位。
  let center
  if(page==='functions'){
    const anchor=rectOf($('functions'))
    const left=anchor.x+anchor.w+7
    const height=240
    center={left,top:clamp(anchor.y,8,H-height-8),width:Math.min(352,W-left-8),height}
    if($('mock'))Object.assign($('mock').style,{
      left:left+'px',top:center.top+'px',width:center.width+'px',height:height+'px'
    })
  }
  if($('mock'))targets.push('mock')
  const areas=targets.map($).filter(Boolean).map(el=>{
    const r=rectOf(el)
    const pad=el.classList.contains('tile')?-1:el.id==='wall'?-5:3
    return {x:r.x-pad,y:r.y-pad,w:r.w+pad*2,h:r.h+pad*2}
  })
  const cut=areas.map(r=>'<rect x="'+r.x+'" y="'+r.y+'" width="'+r.w+'" height="'+r.h+'" rx="11" fill="black"/>').join('')
  const shade='<svg width="100%" height="100%"><defs><mask id="cut"><rect width="100%" height="100%" fill="white"/>'+cut+'</mask></defs><rect width="100%" height="100%" mask="url(#cut)" fill="#050b17" style="opacity:var(--veil)"/></svg>'
  const rings=areas.map(r=>'<div class="ring" style="left:'+r.x+'px;top:'+r.y+'px;width:'+r.w+'px;height:'+r.h+'px"></div>').join('')
  $('mask').innerHTML=page==='home'?'':shade+rings
  if(!s)return
  const b=$('bubble'), w=b.offsetWidth,h=b.offsetHeight, r=areas[0]
  let x=r.x+r.w+20,y=r.y+(r.h-h)/2
  if(page==='overview'){
    areas.forEach((a,i)=>{
      const tag=document.createElement('div')
      tag.className='overviewLabel'
      tag.textContent=['① 功能栏','② 关注列表','③ 画面墙'][i]
      $('mask').append(tag)
      tag.style.left=Math.max(3,a.x+(a.w-tag.offsetWidth)/2)+'px'
      tag.style.top='16%'
    })
    x=(W-w)/2;y=H*.62
  }else if(center){
    x=center.left+center.width+22;y=center.top
    if(x+w>W-10){x=(W-w)/2;y=center.top+center.height+18}
  }else if($('mock')){
    const m=areas.at(-1)
    x=m.x+m.w+22
    if(x+w>W-10){
      x=(W-w)/2
      $('mock').style.top=Math.max(8,(H-h-m.h)/2)+'px'
      $('mock').style.transform='none'
      y=H-h-10
      const g=rectOf($('mock'))
      const hole=$('cut').lastElementChild,ring=$('mask').lastElementChild
      hole.setAttribute('y',g.y-3)
      ring.style.top=g.y-3+'px'
    }else y=m.y+(m.h-h)/2
  }else if(['drag','double'].includes(page)){
    x=W-w-24;y=H-h-34
  }else if(page==='divider'||page==='swap'){
    x=16;y=18
  }else if(s.chapter>=6){
    x=page==='panel'?18:r.x+r.w+22
    y=page==='panel'?H*.22:H-h-100
  }else if(page==='follow'){x=areas[1].x+areas[1].w+18;y=30}
  b.style.left=clamp(x,10,W-w-10)+'px'
  b.style.top=clamp(y,10,H-h-10)+'px'
}
const row=(a,b)=>'<div class="mockrow">'+a+'<strong>'+b+'</strong></div>'
const action=text=>'<span class="mockbtn" id="confirm">'+text+'</span>'
const mockRoom=i=>'<div class="pick" id="pick'+i+'">'+avatar(i)+name(i)+'<span class="grow"></span><span class="check">○</span></div>'
function layouts(){
  const boxes=['M12 2v20','M2 12h20','M12 2v20M2 12h20']
  return '<div class="layouts">'+boxes.map((lines,i)=>'<div id="option'+i+'">'+svg(rect(2,2,20,20)+'<path d="'+lines+'"/>')+['左右两分','上下两分','四分'][i]+'</div>').join('')+'</div>'
}
function popup(title,html){
  $('demo').innerHTML='<section class="mock" id="mock"><h3>'+title+'</h3>'+html+'</section>'
  if(page==='functions')$('mock').classList.add('center')
  spotlight()
}
function popContent(id){
  switch(id){
    case 'functions':return '<div class="search">'+icon('search')+'搜索功能、插件</div>'+
      '<p class="small">1 / 1 个功能 · 可固定常用入口到侧栏</p>'+
      row('示例插件','固定为常用')+action('插件商店 / 管理插件')
    case 'layout':case 'split':return layouts()
    case 'global':return row('整体音量','━━━●━━ 60%')+row('画质','自动')+row('弹幕','开启')
    case 'replay':return mockRoom(0)+row('缓存时长','5 分钟')+action('开始缓存')
    case 'monitor':return row('主播 A','监控中')+row('主播 B','录制中　00:08:16')+action('主播监控设置')
    case 'notice':return row('主播 A 开播了','刚刚')+row('关注列表已更新','2 分钟前')
    case 'settings':return row('常规','外观')+row('播放与声音','画面墙')+row('弹幕','录制')+row('快捷键','菜单管理')+action('使用指南')
    case 'add':return '<p class="small">粘贴房间号或分享链接，可输入多行</p><div class="mockfield" id="ids"></div>'+action('添加直播间')
    case 'pip':return mockRoom(0)+mockRoom(1)+layouts()+action('开启画中画')
  }
}
function stop(){
  if(run)run.abort()
  $('effects').replaceChildren()
  $('demo').replaceChildren()
  $('wall').getAnimations({subtree:true}).forEach(a=>a.cancel())
}
function play(id){
  run=new AbortController()
  const signal=run.signal
  const speed=+prefs.speed
  const later=(t,fn)=>{
    const handle=setTimeout(()=>{if(!signal.aborted)fn()},t/speed)
    signal.addEventListener('abort',()=>clearTimeout(handle),{once:true})
  }
  const pointer=document.createElement('div')
  pointer.id='cursor'
  pointer.innerHTML='<svg viewBox="0 0 24 29"><path d="M2 2L21 16H12L17 25L12 27L8 18L2 23Z" fill="#17202b" stroke="white" stroke-linejoin="round" stroke-width="2"/></svg>'
  function point(target,fx=.5,fy=.5){
    const r=rectOf($(target))
    return [r.x+r.w*fx,r.y+r.h*fy]
  }
  function move(target,t=440,fx=.5,fy=.5){
    if(!pointer.isConnected){
      $('effects').append(pointer)
      pointer.style.left='45%';pointer.style.top='42%'
      pointer.getBoundingClientRect()
    }
    const [x,y]=point(target,fx,fy)
    for(const el of [pointer,$('ghost')].filter(Boolean)){
      el.style.transition='left '+t/speed+'ms cubic-bezier(.25,.74,.25,1),top '+t/speed+'ms cubic-bezier(.25,.74,.25,1)'
      el.style.left=x+'px'; el.style.top=y+'px'
    }
  }
  function click(){
    const el=document.createElement('i')
    el.className='pulse'
    el.style.left=pointer.style.left;el.style.top=pointer.style.top
    $('effects').append(el)
    pointer.animate([{transform:'scale(1)'},{transform:'scale(.78)'},{transform:'scale(1)'}],{duration:260/speed})
    later(650,()=>el.remove())
  }
  function select(target,t,fn){
    later(t,()=>move(target))
    later(t+470,()=>{click();fn()})
  }
  function pick(i){
    $('pick'+i).classList.add('picked')
    $('pick'+i).querySelector('.check').textContent='✓'
  }
  const finish=t=>later(t,()=>pointer.remove())
  const pop=popContent(id)
  if(id==='functions'){
    later(1400,()=>move(id,650))
    later(2300,()=>{
      click()
      $('follow').classList.remove('active')
      popup(lesson(id).title,pop)
    })
    finish(2900)
  }else if(pop){
    select(id==='split'?'layout':id,800,()=>popup(lesson(id).title,pop))
    if(id==='pip'){
      select('pick0',1780,()=>pick(0))
      select('pick1',2530,()=>pick(1))
      select('option0',3280,()=>$('option0').classList.add('chosen'))
      select('confirm',4080,()=>popup('画中画 · 置顶','<div id="mini">'+scene(0,true)+scene(1,true)+'</div>'+action('关闭小窗')))
      select('confirm',6350,()=>{$('demo').replaceChildren();spotlight()})
      finish(7200)
    }else if(id==='split'){
      select('option0',2040,()=>$('option0').classList.add('chosen'))
      later(3050,()=>{$('demo').replaceChildren();wall([0,1],true);spotlight()})
      finish(3100)
    }else if(id==='add'){
      later(1750,()=>$('ids').textContent='10001')
      later(2200,()=>$('ids').textContent+='\n10002')
      select('confirm',2670,()=>$('confirm').textContent='已添加 2 个示例直播间')
      finish(3350)
    }else finish(1570)
  }else if(id==='clear'){
    select('clear',800,()=>wall([]));finish(1750)
  }else if(id==='theme'){
    select('theme',800,()=>root.classList.toggle('dark'));finish(1750)
    later(3200,applyPrefs)
  }else if(id==='double'){
    select('room0',800,()=>later(170,()=>{click();wall([0]);spotlight()}));finish(1850)
  }else if(id==='drag'||id==='swap'){
    const start=id==='drag'?'room1':'tile0'
    later(800,()=>move(start))
    later(1350,()=>{
      click()
      const [x,y]=point(start)
      const i=id==='drag'?1:0
      $('effects').insertAdjacentHTML('afterbegin','<div id="ghost" style="left:'+x+'px;top:'+y+'px">'+avatar(i)+name(i)+'</div>')
    })
    later(1660,()=>move('tile1',1180))
    later(2940,()=>{click();$('ghost').remove();wall(id==='drag'?[0,1]:[1,0],id==='swap');spotlight()})
    finish(3380)
  }else if(id==='divider'){
    select('divide',800,()=>{
      $('wall').animate([{gridTemplateColumns:'50% 1fr'},{gridTemplateColumns:'65% 1fr'}],{duration:980/speed,fill:'forwards'})
      $('wall').style.setProperty('--first','65%')
      move('divide',980);spotlight()
    });finish(2600)
  }else if(id==='volume'){
    select('volume',800,()=>$('volume').innerHTML=icon('mute')+'<small>静音</small>');finish(1750)
  }else if(id==='pause'){
    select('pause',800,()=>{$('pause').innerHTML=icon('play')+icon('reset');$('tile0').querySelector('.drift').style.animationPlayState='paused'});finish(1750)
  }else if(id==='full'){
    later(800,()=>move('tile0'))
    later(1300,()=>{click();later(160,()=>{click();$('tile0').style.gridColumn='1/3';$('tile1').hidden=true;$('tile1').style.display='none';spotlight()})})
    later(2900,()=>{wall([1,0],true);spotlight()});finish(3100)
  }else if(id==='chat'){
    select('chat',800,()=>{
      $('chat').style.color='#56d9ff'
      $('tile0').insertAdjacentHTML('beforeend','<span class="chatline" style="top:19%">今天的晚霞好漂亮！</span><span class="chatline" style="top:28%;animation-delay:-2s">一起看直播</span>')
    });finish(1700)
  }else if(id==='panel'){
    select('tile1',800,()=>$('tile1').innerHTML='<div id="toChat" class="mockbtn">切换为弹幕</div>')
    select('toChat',1820,()=>$('tile1').innerHTML='<div class="panel"><h3>选择弹幕来源</h3>'+mockRoom(1)+'</div>')
    select('pick1',2730,()=>$('tile1').innerHTML='<div class="panel"><div class="tags">'+avatar(1)+' 主播 B 的弹幕</div>'+row('小星','晚上好！')+row('小海','今天的晚霞好漂亮')+'</div>')
    finish(3700)
  }
}
function go(id){
  if(!stages.includes(id))return
  stop()
  page=id
  $('page').value=id
  $('mode').textContent=id==='home'?'预览已结束':lesson(id)?'教学演示 · 示例数据':'首次使用预览'
  $('again').hidden=id!=='home'
  applyPrefs()
  buildApp()
  const s=lesson(id)
  if(s)bubble(s)
  else sheet()
  spotlight()
  if(s)play(id)
}
function act(key){
  switch(key){
    case 'tools':$('controls').hidden=!$('controls').hidden;applyPrefs();break
    case 'repeat':go(page);break
    case 'prev':go(stages[stages.indexOf(page)-1]);break
    case 'next':go(stages[stages.indexOf(page)+1]);break
    case 'start':go('overview');break
    case 'connect':go('import');break
    case 'save':imported=Array.from(chosen);go('invite');break
    case 'skip':$('skipMenu').hidden=!$('skipMenu').hidden;break
    case 'chapter':go(afterChapter(page));break
    case 'reset':prefs={...defaults};go(page);break
    case 'showActor':go('welcome');break
    default:go(key)
  }
}
document.addEventListener('change',e=>{
  if(e.target.matches('.pick input'))chosen[e.target.checked?'add':'delete'](+e.target.value)
})
document.addEventListener('click',e=>{
  const b=e.target.closest('button')
  if($('skipMenu')&&b?.dataset.do!=='skip')$('skipMenu').hidden=true
  if(!b)return
  if(b.dataset.key){
    const k=b.dataset.key
    prefs[k]=b.dataset.value
    if(k==='speed')go(page)
    else {
      applyPrefs()
      if(k==='progress'&&lesson(page))bubble(lesson(page))
      spotlight()
    }
  }else if(b.dataset.go)go(b.dataset.go)
  else act(b.dataset.do)
  if(innerWidth<=1060&&b.closest('#controls')&&!b.dataset.key&&b.dataset.do!=='tools'){
    $('controls').hidden=true;applyPrefs()
  }
})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){
    if($('skipMenu')&&!$('skipMenu').hidden)$('skipMenu').hidden=true
    else if(innerWidth<=1060&&!$('controls').hidden)act('tools')
    else go('home')
    return
  }
  if(!lesson(page)||e.ctrlKey||e.altKey||e.metaKey||e.target.matches('input,select'))return
  if(e.target.matches('button')&&['Enter',' '].includes(e.key))return
  const k={ArrowLeft:'prev',ArrowRight:'next',' ':'repeat',Enter:'next'}[e.key]
  if(k){e.preventDefault();act(k)}
})
new ResizeObserver(()=>{if($('app').childElementCount)spotlight()}).observe($('stage'))
buildControls()
go('welcome')
