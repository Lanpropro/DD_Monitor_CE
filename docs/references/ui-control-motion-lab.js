// Qt BezierSpline controls use time as x, not the curve parameter.
function motionLabBezier(time, x1, y1, x2, y2) {
  if (time === 0 || time === 1) return time;
  const cubic = (s, a, b) => 3*s*(1-s)*((1-s)*a+s*b)+s*s*s;
  let lo = 0, hi = 1;
  for (let i=0; i<16; i++) {
    const mid = (lo+hi)/2;
    if (cubic(mid,x1,x2) < time) lo = mid;
    else hi = mid;
  }
  return cubic((lo+hi)/2,y1,y2);
}

(() => {
  const root = document.getElementById('motion-lab');
  const get = name => root.querySelector('#ml-'+name);
  const stage = root.querySelector('.ml-stage');
  const preview = motionLabRenderer(stage.querySelector('canvas'));
  const plot = root.querySelector('.ml-curve canvas').getContext('2d');
  const duration = (ms, label='时长') => [label,ms,0,1600,10,'ms'];
  const distance = px => ['位移',px,0,100,1,'px'];
  const effects = [];
  function add(group, id, name, symbol, source, curve, note, controls, rows) {
    effects.push({ group, id, name, symbol, source, curve, note, controls, rows });
  }
  add('窗口与页面','genie','设置神灯','settings','settings_genie.py','linear',
    '设置页从左下角齿轮展开。展开时长取实装上限，软件会按预热耗时缩短。试试在中途反向。',{
      ms:duration(220,'展开'), close:['收起',208,0,1600,1,'ms'],
      lag:['边缘延迟',20,0,75,1,'%'],bend:['弯曲强度',32,0,100,1,'%']});
  add('窗口与页面','theme','主题波纹','circle','theme_transition.py','wave',
    '从切换点向最远角扩散，拖动起点观察覆盖范围。',{ms:duration(360),origin:['横向起点',76,0,100,1,'%']});
  add('窗口与页面','page','设置切页','panel','motion.py','cubic',
    '标题和侧栏保持原位，正文从 75% 不透明度开始轻移。',{ms:duration(150),distance:distance(8)});
  add('窗口与页面','tabs','标签切换','display','motion.py','cubic',
    '演示 SlidingTabs 的横向位移。观察切换时页面的落点。',{ms:duration(160),distance:distance(16)});
  add('窗口与页面','dialog','对话框上移','box','motion.py','cubic',
    '弹窗从目标位置下方移入。',{ms:duration(160),distance:distance(20)});
  add('窗口与页面','menu','菜单入场','more','motion.py','cubic',
    '取菜单下方空间充足时的偏移量。Qt 会按屏幕边界选择方向。',{ms:duration(160),distance:distance(8)});
  add('窗口与页面','rail','设置侧栏','panel','settings_navigation.py','wave',
    '侧栏从 58 展开到 224 像素，右侧内容跟随移动。',{ms:duration(200),width:['展开宽度',224,100,300,1,'px']});
  add('窗口与页面','tools','绘制工具抽屉','panel','free_layout_tools.py','wave',
    '以横屏下的纵向展开为例。软件按可用空间和内容计算高度。',{ms:duration(250),height:['示例高度',120,50,180,1,'px']});
  add('交互反馈','switch','开关回弹','update','motion.py','switch',
    '沿开关切换的贝塞尔曲线越过终点后回落。',{ms:duration(250)});
  add('交互反馈','segment','滑动分段','panel','motion.py','spring',
    '复用控件库的弹簧步进，观察响应时间和阻尼对回弹的影响。',{ms:duration(800,'观察时长')});
  add('交互反馈','rows','关注卡片重排','display','row_motion.py','cubic',
    '按关注栏的位移动画重排，叠加提起拖影的 5.5% 放大示意。',{ms:duration(150),lift:['提起放大',5.5,0,20,.5,'%']});
  add('交互反馈','swap','画面换位','fullscreen','motion.py','spring',
    '沿用图鉴换位试样的双轴弹簧。点击播放看两个画面交换位置，调低阻尼增加回弹。',{
      ms:duration(800,'观察时长')});
  add('交互反馈','follow','关注图标','pin','dock_feedback.py','linear',
    '按功能栏爱心的三段姿态缩放与转动，按钮热区保持不动。',{ms:duration(280),amplitude:['动作幅度',100,0,200,5,'%']});
  add('交互反馈','refresh','刷新旋转','refresh','plugin_action_ui.py','linear',
    '按日常版 #401 模拟。默认每 50 毫秒转动 30°，一圈 12 步。',{ms:duration(600,'一圈时长'),steps:['每圈步数',12,4,60,1,'步']});
  add('交互反馈','palette','色板选中环','circle','ui/color_dialog.py','wave',
    '选中环在两个色块之间滑动。位移由示例色块间距决定。',{ms:duration(150),gap:['色块间距',62,48,82,1,'px']});
  add('交互反馈','stepper','步进器悬停','plus','ui/stepper.py','wave',
    '悬停时控件轻微提亮。网页使用近似色，可增大幅度对照。',{ms:duration(160),light:['提亮幅度',6,0,40,1,'%']});
  add('交互反馈','plus','添加按钮旋转','plus','sidebar_navigation.py','wave',
    '鼠标打开添加关注面板时，加号转为关闭图标。',{ms:duration(160),angle:['旋转角度',45,0,180,1,'°']});
  add('交互反馈','press','播放控件按压','play','playback_controls.py','wave',
    '指针按下时图标缩小到 97%，反向观察松开。',{ms:duration(120),scale:['按下缩放',97,65,100,1,'%']});
  add('交互反馈','picker','弹幕来源展开','chat','pane_source_picker.py','wave',
    '来源按钮从锚点向左展开。实装按剩余距离缩短时长。',{ms:duration(180),gap:['按钮间距',30,26,60,1,'px']});
  add('交互反馈','bar','全屏控制栏','fullscreen','tile_widgets.py','cubic',
    '预览全屏画面底部的控制栏入场。位移为示例栏高。',{ms:duration(180),height:['示例栏高',50,36,80,1,'px']});
  add('交互反馈','reload','画面刷新','refresh','playback_controls.py','linear',
    '画面刷新按钮连续旋转。与插件的分步刷新对照，预览为单圈。',{ms:duration(1000,'一圈时长')});
  add('交互反馈','cache','缓存清理进度','refresh','cache_settings.py','linear',
    '清理缓存期间旋转的圆弧，预览为单圈。',{ms:duration(850,'一圈时长'),arc:['圆弧角度',260,30,350,1,'°']});
  add('消息与提醒','drawer','醒目留言抽屉','chat','super_chat_drawer.py','cubic',
    '拖到收回阈值后松开，抽屉高度从当前值缩到零。',{ms:duration(200),height:['示例起始高度',140,60,210,1,'px']});
  add('消息与提醒','alert','开播水滴','bell','live_alert.py','linear',
    '水滴下落、涟漪弹出、气泡停留、淡出。四段时长分别调整。',{
      drop:duration(460,'下落'),pop:duration(340,'弹出'),hold:['停留',2000,0,5000,50,'ms'],fade:duration(320,'淡出')});
  add('消息与提醒','sc','醒目留言','chat','super_chat_animation.py','wave',
    '醒目留言随透明度上升，向上移动到目标位置。',{ms:duration(180),distance:distance(6)});
  add('消息与提醒','dismiss','消息移除','close','notification_center.py','wave',
    '首条消息逐渐淡出，下一条同时向上补位。',{ms:duration(180),gap:['卡片间距',12,0,40,1,'px']});
  add('消息与提醒','paper','纸张收起','folder','motion.py','wave',
    '消息向右下方收拢，最后三分之一逐渐透明。',{ms:duration(240),inset:['右侧留距',12,0,180,1,'px']});
  add('消息与提醒','notice','更新通知','info','update_notice.py','cubic',
    '通知从左侧滑入并渐显。反向播放使用收起时长。',{ms:duration(240,'滑入'),close:duration(180,'收起'),distance:distance(24)});
  // panel_motion._PROFILES, in Qt logical pixels and percentages.
  for (const [id,name,symbol,up,down,width,height,rows] of [
    ['layout','布局预设','display',200,160,48,34,['等比十六格','自定义九格','自定义十六格']],
    ['functions','功能中心','box',160,120,100,100,['主播监控','录制与切片','插件商店']],
    ['notifications','消息中心','bell',180,140,88,88,['开播提醒','录制完成','软件更新']],
    ['monitor','主播监控','circle',180,140,88,88,['直播状态','监控记录','开播提醒']],
    ['add','添加关注','plus',160,120,96,96,['输入房间号','搜索主播','批量导入']],
    ['remove','移除画面','minus',160,120,89,89,['移除当前画面','移除未开播','清空画面墙']],
    ['replace','格内替换','refresh',140,100,100,100,['关注列表','搜索直播间','输入房间号']],
    ['pip','画中画','display',180,140,78,78,['当前画面','选择来源','窗口置顶']],
    ['replay','直播回放','play',180,140,78,78,['当前画面','全部画面','缓存设置']]
  ]) {
    const controls = {ms:duration(up,'展开'),close:duration(down,'收起'),
      width:['初始宽度',width,10,100,1,'%'],height:['初始高度',height,10,100,1,'%']};
    if (id==='functions'||id==='add') controls.offset = distance(8);
    add('面板开合',id,name,symbol,'panel_motion.py','cubic',
      '按面板实际开合参数模拟。锚点固定在左下角，内容使用示例数据。',controls,rows);
  }

  const curves = {linear:'线性', cubic:'OutCubic', smooth:'平滑步进', wave:'Bezier (.23, 1, .32, 1)',
    switch:'Bezier (.34, 1.3, .64, 1)', spring:'阻尼弹簧'};
  const spring = {response:['响应时间',gallerySpringDefaults.duration*1000,100,1000,10,'ms'],
    damping:['阻尼比',1-gallerySpringDefaults.bounce,.15,1.5,.01,'']};
  let scene, values, time = 0, reverse = false, looping = false, frame = 0, last = 0, wait = 0;
  const curve = () => get('ease').value === 'native' ? scene.curve : get('ease').value;
  const length = () => scene.id === 'alert' ? values.drop+values.pop+values.hold+values.fade :
    reverse && values.close !== undefined ? values.close : values.ms;
  function progress(t) {
    switch (curve()) {
      case 'linear': return t;
      case 'cubic': return 1-(1-t)**3;
      case 'smooth': return t*t*(3-2*t);
      case 'wave': return motionLabBezier(t,.23,1,.32,1);
      case 'switch': return motionLabBezier(t,.34,1.3,.64,1);
      case 'spring': {
        if (!t || !values.ms) return t;
        const state = {position:0,velocity:0};
        gallerySpringStep(state,1,{duration:values.response/1000,bounce:1-values.damping},t*values.ms/1000);
        return state.position;
      }
    }
  }
  function paint() {
    const p = progress(time);
    preview(scene,p,values,stage.dataset.theme);
    get('time').value = Math.round(time*1000);
    get('time').style.setProperty('--fill',time*100+'%');
    get('clock').textContent = Math.round(time*length())+' / '+length()+' ms';
    get('status').textContent = (frame ? '播放中' : '已暂停')+'   ·   '+Math.round(time*100)+'%';
    const c = plot;
    c.setTransform(2,0,0,2,0,0);
    c.clearRect(0,0,240,92);
    c.lineWidth = 1;
    c.strokeStyle = '#dce6f3';
    c.beginPath();
    for (let i=0;i<=4;i++) {
      c.moveTo(12+i*54,8); c.lineTo(12+i*54,82);
      c.moveTo(12,82-i*14); c.lineTo(228,82-i*14);
    }
    c.stroke();
    c.strokeStyle = '#356fdb';
    c.lineWidth = 2;
    c.beginPath();
    for (let i=0;i<=108;i++) c.lineTo(12+i*2,82-56*progress(i/108));
    c.stroke();
    c.beginPath();
    c.arc(12+216*time,82-56*p,4,0,2*Math.PI);
    c.fillStyle = '#244eac';
    c.fill();
  }
  function pressed(name,flag) { get(name).setAttribute('aria-pressed',flag); }
  function pause() {
    cancelAnimationFrame(frame);
    frame = 0;
    get('play').innerHTML = icon('play');
    get('play').setAttribute('aria-label','播放');
    paint();
  }
  function tick(now) {
    const delta = (now-last)*Number(get('speed').value);
    last = now;
    if (wait > 0) {
      wait -= delta;
      if (wait <= 0) {
        reverse = !reverse;
        pressed('back',reverse);
      }
    } else {
      time = length() ? galleryClamp(time+(reverse?-1:1)*delta/length(),0,1) : Number(!reverse);
      if (time === Number(!reverse)) {
        if (!looping || !length()) return pause();
        wait = 360;
      }
    }
    frame = requestAnimationFrame(tick);
    paint();
  }
  function play() {
    if (root.hidden || document.hidden) return;
    cancelAnimationFrame(frame);
    wait = 0;
    if (time === Number(!reverse)) time = Number(reverse);
    last = performance.now();
    get('play').innerHTML = icon('pause');
    get('play').setAttribute('aria-label','暂停');
    frame = requestAnimationFrame(tick);
    paint();
  }
  function controls() {
    if (curve()!=='spring') return scene.controls;
    const damping = scene.id==='swap' ? ['阻尼比',.92,.15,1.5,.01,''] : spring.damping;
    return {...scene.controls,...spring,damping};
  }
  function sliders() {
    get('params').replaceChildren();
    for (const [key,[title,initial,min,max,step,unit]] of Object.entries(controls())) {
      values[key] ??= initial;
      const row = document.createElement('label');
      row.className = 'ml-setting';
      row.innerHTML = '<span>'+title+'<output></output></span><input type="range" aria-label="'+title+'">';
      const input = row.querySelector('input');
      Object.assign(input,{min,max,step,value:values[key]});
      const update = () => {
        values[key] = Number(input.value);
        input.style.setProperty('--fill',100*(input.value-min)/(max-min)+'%');
        row.querySelector('output').value = input.value+' '+unit;
      };
      update();
      input.oninput = () => { update(); edited(); };
      get('params').append(row);
    }
    get('formula').textContent = curves[curve()];
  }
  function edited() {
    get('copy').textContent = '复制动效参数';
    root.querySelector('textarea').hidden = true;
    if (!frame && (time===0 || time===1) && !galleryReducedMotion.matches) play();
    else paint();
  }
  function select(next) {
    scene = next;
    values = {};
    get('ease').value = 'native';
    get('ease').disabled = scene.id==='alert';
    get('title').textContent = scene.name;
    get('note').textContent = scene.note;
    get('source').textContent = 'Qt 参考   ddm/'+scene.source;
    root.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.scene===scene.id));
    get('copy').textContent = '复制动效参数';
    root.querySelector('textarea').hidden = true;
    reverse = false;
    pressed('back',false);
    sliders();
    time = 0;
    if (galleryReducedMotion.matches && !['paper','drawer'].includes(scene.id)) {
      time = scene.id==='alert' ? .4 : 1;
    }
    pause();
    if (!galleryReducedMotion.matches) play();
  }
  let group;
  for (const item of effects) {
    const nav = root.querySelector('nav');
    if (group !== item.group) {
      group = item.group;
      const title = document.createElement('h3');
      title.textContent = group;
      nav.append(title);
    }
    const b = document.createElement('button');
    b.dataset.scene = item.id;
    b.innerHTML = icon(item.symbol)+item.name;
    b.onclick = () => select(item);
    nav.append(b);
  }
  get('count').textContent = effects.length;
  get('ease').onchange = () => { sliders(); edited(); };
  get('reset').onclick = () => select(scene);
  get('play').onclick = stage.onclick = () => frame ? pause() : play();
  get('start').onclick = () => { time=0; reverse=false; pressed('back',false); pause(); };
  get('time').oninput = event => { time=Number(event.target.value)/1000; pause(); };
  get('back').onclick = () => { reverse=!reverse; pressed('back',reverse); play(); };
  get('loop').onclick = () => {
    looping=!looping;
    pressed('loop',looping);
    if (looping && !frame) play();
    else if (!looping && wait>0) pause();
  };
  for (const mode of ['light','dark']) get(mode).onclick = () => {
    stage.dataset.theme = mode;
    pressed('light',mode==='light');
    pressed('dark',mode==='dark');
    paint();
  };
  get('copy').onclick = async () => {
    const parameters = Object.fromEntries(Object.keys(controls()).map(key=>[key,values[key]]));
    const value = JSON.stringify({scene:scene.id,source:'ddm/'+scene.source,curve:curve(),parameters},null,2);
    try {
      await navigator.clipboard.writeText(value);
      get('copy').textContent = '已复制';
    } catch {
      const area = root.querySelector('textarea');
      area.value = value;
      area.hidden = false;
      area.select();
      get('copy').textContent = '请按 Ctrl+C 复制';
    }
  };
  function route() {
    if (location.hash==='#motion-lab') {
      setTab(document.getElementById('tab-motion'));
      window.scrollTo(0,0);
    } else if (!root.hidden) setTab(document.getElementById('tab-overview'));
  }
  window.addEventListener('hashchange',route);
  const heading = document.querySelector('.intro h1');
  const summary = heading.nextElementSibling;
  const original = [heading.textContent,summary.textContent];
  let previousHash = '';
  new MutationObserver(() => {
    heading.textContent = root.hidden ? original[0] : '动效实验室';
    summary.textContent = root.hidden ? original[1] : '选择动效，拖动时间轴逐帧查看，调整参数后复制给开发者。';
    if (root.hidden) {
      pause();
      if (location.hash==='#motion-lab') history.replaceState(null,'',location.pathname+location.search+previousHash);
    } else {
      if (location.hash!=='#motion-lab') {
        previousHash = location.hash;
        history.replaceState(null,'','#motion-lab');
      }
      if (!galleryReducedMotion.matches) play();
    }
  }).observe(root,{attributes:true,attributeFilter:['hidden']});
  window.addEventListener('load',()=>{ if (!root.hidden) window.scrollTo(0,0); });
  document.addEventListener('visibilitychange',()=>{ if (document.hidden) pause(); });
  galleryReducedMotion.addEventListener('change',()=>{ if (galleryReducedMotion.matches) pause(); });
  select(effects[0]);
  route();
})();
