// Logical coordinates match the 640 × 410 stage. Qt samples are drawn at 2×.
function motionLabRenderer(canvas) {
  const screen = canvas.getContext('2d');
  const sheet = document.createElement('canvas');
  sheet.width = 800;
  sheet.height = 520;
  const card = sheet.getContext('2d');
  const clamp = v => galleryClamp(v, 0, 1);
  const palettes = {
    dark: ['#1b2639', '#26344c', '#f4f7ff', '#aabbd6', '#92baff', '#364866', '#38588c'],
    light: ['#f4f7fd', '#ffffff', '#172940', '#596f8d', '#245fcc', '#dce5f2', '#d8e8ff']
  };
  let bg, surface, ink, muted, accent, line, tint;
  function palette(mode) {
    [bg, surface, ink, muted, accent, line, tint] = palettes[mode];
  }
  function box(c, x, y, w, h, r, color, border) {
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.fillStyle = color;
    c.fill();
    if (border) {
      c.strokeStyle = border;
      c.stroke();
    }
  }
  function label(c, value, x, y, size = 14, color = ink, weight = 500) {
    c.font = weight + ' ' + size + 'px "Segoe UI","Microsoft YaHei UI",sans-serif';
    c.fillStyle = color;
    c.fillText(value, x, y);
  }
  function toggle(c, x, y, t) {
    box(c, x, y, 38, 22, 11, t > .5 ? '#447ef0' : line);
    box(c, x + 3 + 16 * t, y + 3, 16, 16, 8, '#fff');
  }
  function settings(shift = 0, alpha = 1) {
    const c = card;
    c.clearRect(0, 0, 400, 260);
    box(c, 1, 1, 398, 258, 16, bg, line);
    label(c, 'DD 监控室    /    设置', 20, 28, 13, muted);
    label(c, '—     ×', 334, 28, 16, muted);
    box(c, 1, 42, 398, 1, 0, line);
    ['常规', '播放', '外观', '弹幕', '插件'].forEach((s, i) => {
      if (i === 2) box(c, 12, 58 + 36*i, 84, 32, 8, tint);
      label(c, s, 30, 79 + 36*i, 14, i === 2 ? accent : muted, 600);
    });
    label(c, '外观', 118, 81, 21, ink, 700);
    c.save();
    c.translate(0, shift);
    c.globalAlpha = clamp(alpha);
    box(c, 116, 98, 265, 141, 12, surface, line);
    label(c, '视觉效果', 132, 126, 15, accent, 650);
    ['功能栏视觉效果','实时毛玻璃'].forEach((s,i) => {
      box(c, 132, 137 + 46*i, 232, 1, 0, line);
      label(c, s, 132, 166 + 46*i);
      toggle(c, 325, 150 + 46*i, 1 - i);
    });
    c.restore();
  }
  // settings_genie._edge: the edge nearest the icon leaves last.
  function genie(t, a) {
    const c = screen;
    box(c, 44, 310, 48, 48, 14, tint, line);
    label(c, '⚙', 54, 343, 27, accent);
    settings();
    const edge = u => {
      const lag = a.lag / 100 * (1 - u) ** 2;
      const f = clamp((t - lag) / (.96 - lag));
      const q = f * f * (3 - 2 * f);
      const start = 68 + (u - .5) * 24;
      const h = 16 * (1 - q) + 260 * q * (1 - a.bend / 100 * .8 * (1 - q));
      return [start + (140 + 400*u - start) * q,
        334 - 132*q - a.bend / 100 * .52 * 260 * q * (1 - q) - h/2, h];
    };
    // Vertical strips follow both the top and bottom of the sheet.
    if (t >= .96) return c.drawImage(sheet, 140, 72, 400, 260);
    let [x,y,h] = edge(0);
    for (let i=1; i<=200; i++) {
      const next = edge(i/200);
      c.drawImage(sheet, (i-1)*4, 0, 4, 520, x, y, Math.max(.5, next[0]-x+.5), h);
      [x,y,h] = next;
    }
  }
  function panel(scene, t, a) {
    const c = screen;
    const sx = 1 - (1 - a.width/100) * (1 - t);
    const sy = 1 - (1 - a.height/100) * (1 - t);
    box(c, 132, 300, 44, 44, 12, tint, line);
    label(c, '⊞', 143, 330, 24, accent);
    c.translate(154 - (a.offset || 0)*(1-t), 322 + (a.offset || 0)*(1-t));
    c.scale(sx, sy);
    c.globalAlpha = clamp(t);
    box(c, 0, -236, 332, 224, 15, bg, line);
    label(c, scene.name, 20, -200, 18, ink, 700);
    scene.rows.forEach((s,i) => {
      const y = -182 + i*54;
      box(c, 16, y, 300, 46, 9, i ? surface : tint);
      label(c, '0'+(i+1), 32, y+28, 14, accent, 700);
      label(c, s, 66, y+29, 15);
      label(c, i ? '›' : '✓', 284, y+29, 17, accent);
    });
  }
  function message(c, x, y, title, detail) {
    box(c, x, y, 360, 98, 14, surface, line);
    box(c, x+18, y+23, 48, 48, 16, '#376fe1');
    label(c, 'DD', x+28, y+53, 18, '#fff', 700);
    label(c, title, x+83, y+41, 17, ink, 650);
    label(c, detail, x+83, y+66, 14, muted);
  }
  function paper(t, a) {
    card.clearRect(0, 0, 400, 260);
    message(card, 1, 1, '录制完成', '已保存至本地录像库');
    screen.globalAlpha = clamp((1-t)*3);
    for (let i=0; i<100; i++) {
      const bend = t * (.5+.5*i/100);
      screen.drawImage(sheet, 0, 2*i, 724, 2, 139+(362-a.inset)*bend,
        155+i+(96-i)*t, 362*(1-bend), 1.15-t);
    }
  }
  function alert(t,a) {
    const c = screen;
    const time = (a.drop+a.pop+a.hold+a.fade)*t;
    box(c, 210, 252, 220, 40, 10, surface, line);
    label(c, '开播提醒', 290, 278, 15, ink, 600);
    if (time < a.drop) {
      const fall = (time/a.drop)**2;
      const y = 252-42*(1-fall);
      const r = 4.8*(.7+.4*fall);
      c.fillStyle = accent;
      c.beginPath();
      c.arc(320, y, r, 0, Math.PI*2);
      c.moveTo(320-r*.8, y);
      c.lineTo(320, y-r*2.2*(1+.85*fall));
      c.lineTo(320+r*.8, y);
      c.fill();
      return;
    }
    const pop = a.pop ? clamp((time-a.drop)/a.pop) : 1;
    c.strokeStyle = accent;
    c.globalAlpha = 1-pop;
    c.beginPath();
    c.ellipse(320,252,60*pop,10*pop,0,0,Math.PI*2);
    c.stroke();
    c.globalAlpha = a.fade ? clamp(((1-t)*(a.drop+a.pop+a.hold+a.fade))/a.fade) : Number(t < 1);
    const zoom = pop < .62 ? .34+.75*pop/.62 : 1.09-.09*(pop-.62)/.38;
    c.translate(320,252);
    c.scale(zoom,zoom);
    message(c,-180,-119,'关注的主播开播了','点击查看直播间');
  }
  function controls(id,t,a) {
    const c = screen;
    if (id === 'segment') {
      box(c,125,173,390,64,16,bg,line);
      box(c,131+252*t,179,126,52,11,tint);
      ['全部','直播中','未开播'].forEach((s,i) => {
        c.textAlign = 'center';
        label(c,s,194+i*126,211,17,Math.round(2*t)===i ? accent : muted,650);
      });
    } else if (id === 'swap') {
      for (const i of [1,2,3,0]) {
        const u = i===0 ? t : i===3 ? 1-t : i%2;
        const v = i===0 || i===3 ? u : 1-u;
        const x = 79+247*u, y = 64+147*v;
        box(c,x,y,235,135,13,[tint,bg,surface,'#316e75'][i],line);
        label(c,'画面  0'+(i+1),x+18,y+111,15,i===3?'white':ink,600);
        box(c,x+18,y+18,10,10,5,'#68d9ba');
      }
    } else if (id === 'switch') {
      box(c,138,158,364,94,15,surface,line);
      label(c,'功能栏视觉效果',164,212,19,ink,650);
      c.translate(410,188);
      c.scale(1.55,1.55);
      toggle(c,0,0,t);
    } else if (id === 'refresh') {
      box(c,211,173,218,64,13,tint,line);
      label(c,'刷新中…',305,212,18,ink,650);
      c.translate(273,205);
      c.rotate(Math.floor(t*a.steps)*2*Math.PI/a.steps);
      c.strokeStyle = accent;
      c.lineWidth = 2;
      c.scale(1.35,1.35);
      c.translate(-12,-12);
      c.stroke(new Path2D('M20 10a8 8 0 1 0-.8 6M20 4v6h-6'));
    } else if (id === 'follow') {
      const poses = [[0,1,0],[.3,1.2,10],[.62,.96,-5],[1,1,0]];
      const i = t<=.3 ? 1 : t<=.62 ? 2 : 3;
      const [k,s,r] = poses[i-1], [end,size,angle] = poses[i];
      const q = motionLabBezier(clamp((t-k)/(end-k)),.23,1,.32,1);
      box(c,265,150,110,110,24,surface,line);
      c.translate(320,205);
      c.rotate((r+(angle-r)*q)*Math.PI/180*a.amplitude/100);
      const scale = 1+(s-1+(size-s)*q)*a.amplitude/100;
      c.scale(scale,scale);
      c.fillStyle = '#f27b9d';
      c.fill(new Path2D('M0 25 C-54 -9 -20 -38 0 -16 C20 -38 54 -9 0 25Z'));
    } else {
      ['夏日放映室','星空电台','夜间自习室'].forEach((name,i) => {
        const y = 93 + i*78 + (i===2 ? -2 : 1)*78*t;
        c.save();
        c.translate(320,y+36);
        const lift = i===2 ? 1+a.lift/100*Math.sin(t*Math.PI) : 1;
        c.scale(lift,lift);
        box(c,-164,-33,328,66,12,i===2?tint:surface,line);
        box(c,-146,-18,36,36,18,['#697fd8','#499995','#d58362'][i]);
        label(c,name[0],-136,6,17,'white',700);
        label(c,name,-96,6,16,ink,600);
        label(c,'直播中',82,5,14,accent);
        c.restore();
      });
    }
  }
  function detail(id,t,a) {
    const c = screen;
    if (id === 'rail') {
      const w = 58+(a.width-58)*t;
      box(c,70,82,500,246,16,bg,line);
      box(c,70+w,82,500-w,246,16,surface,line);
      label(c,'常规设置',94+w,128,20,ink,650);
      box(c,94+w,152,450-w,46,9,bg);
      toggle(c,468,164,1);
      c.beginPath();
      c.rect(70,82,w,246);
      c.clip();
      ['常规','播放','外观','弹幕'].forEach((s,i)=>{
        if (!i) box(c,78,102,w-16,42,8,tint);
        box(c,91,115+i*52,16,16,5,i ? muted : accent);
        label(c,s,132,129+i*52,16,i ? ink : accent);
      });
    } else if (id==='tools' || id==='drawer' || id==='bar') {
      box(c,90,70,460,270,14,bg,line);
      label(c,id==='tools'?'自由布局':'直播画面',113,109,16,muted);
      c.beginPath();
      c.roundRect(90,70,460,270,14);
      c.clip();
      c.translate(90,340-a.height*clamp(id==='drawer'?1-t:t));
      if (id==='bar') c.globalAlpha = clamp(t);
      box(c,0,0,460,a.height,0,surface,line);
      if (id==='drawer') {
        box(c,206,9,48,4,2,line);
        message(c,50,24,'醒目留言    ¥ 30','今晚也一起看直播！');
      } else if (id==='tools') {
        ['选择','绘制','分割','吸附'].forEach((s,i)=>{
          box(c,24+i*106,9,94,32,8,i===1?tint:bg);
          label(c,s,54+i*106,31,15,ink);
        });
        label(c,'网格间距      16 px',30,76,15,muted);
      } else {
        label(c,'Ⅱ      ↻       直播中',20,a.height/2+5,16,ink);
        label(c,'原画      弹幕      全屏',273,a.height/2+5,15,accent);
      }
    } else if (id==='palette') {
      const x = 320-2*a.gap;
      box(c,94,149,452,112,16,surface,line);
      ['#407bf2','#34aeac','#e7ae49','#ed7184','#966ae6'].forEach((color,i)=>{
        box(c,x+i*a.gap-17,188,34,34,17,color);
      });
      c.lineWidth = 3;
      box(c,x+4*a.gap*t-22,183,44,44,22,'transparent',ink);
    } else if (id==='stepper') {
      box(c,193,163,254,84,17,surface,line);
      const light = clamp(t)*a.light/100;
      c.globalAlpha = light;
      box(c,193,163,254,84,17,surface==='#ffffff' ? tint : '#fff');
      c.globalAlpha = 1;
      c.lineWidth = 2;
      label(c,'−',223,214,26,accent);
      label(c,'24',305,214,24,ink,650);
      label(c,'+',394,214,26,accent);
    } else if (id==='picker') {
      box(c,119,172,402,66,15,surface,line);
      label(c,'弹幕来源',141,211,16,ink);
      for (let i=4;i>=0;i--) {
        const x=475-i*a.gap*t;
        box(c,x,192,26,26,13,['#4379dd','#469386','#a87348','#8b68b5','#be6d85'][i]);
        label(c,String(i+1),x+9,210,14,'#fff',600);
      }
    } else {
      c.translate(320,205);
      if (id==='press') {
        const s=1-(1-a.scale/100)*t;
        c.scale(s,s);
      }
      box(c,-55,-55,110,110,22,tint,line);
      c.lineWidth = 5;
      c.lineCap = 'round';
      c.strokeStyle = accent;
      if (id==='press') {
        c.fillStyle = accent;
        c.fill(new Path2D('M-13 -24 L24 0 L-13 24 Z'));
      } else if (id==='plus') {
        c.rotate(a.angle*t*Math.PI/180);
        c.stroke(new Path2D('M-24 0H24 M0 -24V24'));
      } else {
        c.rotate(t*2*Math.PI);
        c.beginPath();
        if (id==='cache') c.arc(0,0,26,-a.arc*Math.PI/180,0);
        else {
          c.arc(0,0,26,.35,Math.PI*1.8);
          c.lineTo(21,-31);
          c.moveTo(21,-15);
          c.lineTo(5,-15);
        }
        c.stroke();
      }
    }
  }
  return (scene, progress, values, mode) => {
    const c = screen;
    palette(mode);
    c.setTransform(2,0,0,2,0,0);
    card.setTransform(2,0,0,2,0,0);
    c.clearRect(0,0,640,410);
    c.save();
    const {id} = scene, t = progress, a = values;
    if (scene.rows) panel(scene,t,a);
    else if (id === 'genie') genie(clamp(t),a);
    else if (id === 'paper') paper(clamp(t),a);
    else if (id === 'alert') alert(clamp(t),a);
    else if (id === 'theme') {
      settings();
      c.drawImage(sheet,120,75,400,260);
      palette(mode==='dark'?'light':'dark');
      settings();
      const x = a.origin*4;
      c.beginPath();
      c.arc(120+x,205,Math.hypot(Math.max(x,400-x),130)*clamp(t),0,2*Math.PI);
      c.clip();
      c.drawImage(sheet,120,75,400,260);
    } else if (id === 'page' || id === 'tabs') {
      settings(id==='page'?a.distance*(1-t):0, id==='page'?.75+.25*t:1);
      c.drawImage(sheet,120+(id==='tabs'?a.distance*(1-t):0),75,400,260);
    } else if (id === 'menu') {
      c.translate(208,118+a.distance*(1-t));
      box(c,0,0,224,174,14,bg,line);
      ['切换画质','画中画','刷新画面','移除画面'].forEach((s,i) => {
        if (!i) box(c,8,9,208,38,8,tint);
        label(c,s,24,34+i*40,15,i===3?'#e87989':ink);
      });
    } else if (id === 'dialog') {
      c.translate(144,112+a.distance*(1-t));
      box(c,0,0,352,186,16,bg,line);
      label(c,'关闭监控室',24,44,20,ink,700);
      label(c,'最小化到托盘，继续在后台运行？',24,82,15,muted);
      box(c,24,121,146,40,9,surface,line);
      box(c,182,121,146,40,9,'#386fdb');
      label(c,'取消',81,147,15);
      label(c,'最小化',233,147,15,'white');
    } else if (id === 'dismiss') {
      c.globalAlpha = clamp(1-t);
      message(c,140,100,'更新完成','插件已更新至最新版本');
      c.globalAlpha = 1;
      message(c,140,100+(98+a.gap)*(1-t),'主播开播了','查看直播间');
    } else if (id === 'sc' || id === 'notice') {
      c.globalAlpha = clamp(t);
      if (id === 'sc') message(c,140,156+a.distance*(1-t),'醒目留言    ¥ 30','今晚也一起看直播！');
      else message(c,140-a.distance*(1-t),156,'发现新版本','点击查看更新说明');
    } else if (['segment','swap','switch','refresh','follow','rows'].includes(id)) controls(id,t,a);
    else detail(id,t,a);
    c.restore();
  };
}
