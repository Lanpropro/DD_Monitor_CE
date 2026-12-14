// node --test design/guide/test.mjs
// Set GUIDE_PLAYWRIGHT to the local Playwright package to run Chrome against preview.py.
import test from 'node:test'
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {readFileSync,existsSync} from 'node:fs'
import {chapters,lessons,stages,afterChapter} from './steps.js'

test('七章均能手动前进、跳章和到达完成页',()=>{
  assert.equal(chapters.length,7)
  assert.equal(new Set(stages).size,stages.length)
  assert.deepEqual([...new Set(lessons.map(s=>s.chapter))],[1,2,3,4,5,6,7])
  for(const step of lessons){
    assert.ok(step.title && step.body && step.target)
    const next=lessons.find(s=>s.id===afterChapter(step.id))
    if(step.chapter===7)assert.equal(afterChapter(step.id),'end')
    else assert.equal(next.chapter,step.chapter+1)
  }
  assert.ok(!JSON.stringify(lessons).includes('直播间组合'))
  assert.deepEqual(stages.slice(-2),['end','home'])
})
test('界面文件和已选的本地角色均存在',()=>{
  const script=readFileSync(new URL('guide.js',import.meta.url),'utf8')
  const art=script.match(/[^'"]+\.png(?=')/g)
  assert.equal(art.length,4)
  for(const path of ['index.html','guide.css','steps.js',...art.map(x=>'../character-concepts/'+x)])
    assert.ok(existsSync(new URL(path,import.meta.url)),path)
})

test('本地 Chrome 预览、模拟账号、逐页交互、取消动画及两种窗口尺寸',{
  skip:!process.env.GUIDE_PLAYWRIGHT,timeout:120000
}, async()=>{
  const {chromium}=createRequire(import.meta.url)(process.env.GUIDE_PLAYWRIGHT)
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking']})
  const errors=[]
  try{
    const p=await browser.newPage({viewport:{width:1440,height:900}})
    p.setDefaultTimeout(8000)
    const url='http://127.0.0.1:18764/'
    p.on('pageerror',e=>errors.push(e.message))
    p.on('console',e=>{if(e.type()==='error')errors.push(e.text())})
    p.on('request',r=>{if(!r.url().startsWith(url))errors.push(r.url())})
    await p.goto(url)
    const doAction=k=>p.click('[data-do="'+k+'"]')
    const jump=id=>p.selectOption('#page',id)
    const current=()=>p.inputValue('#page')
    for(const a of ['blue','scene','pink','star','none']){
      await p.selectOption('#actor',a)
      if(a==='none')assert.equal(await p.locator('.art').count(),0)
      else await p.locator('.art img').evaluate(img=>img.decode())
    }
    await p.click('[data-value="dark"]')
    await p.click('[data-value="glass"]')
    await p.click('[data-value="glow"]')
    await p.click('[data-value="1.5"]')
    for(const key of ['login','connect'])await doAction(key)
    await p.uncheck('.pick input[value="1"]')
    for(const key of ['save','start'])await doAction(key)
    for(const style of ['number','dots','bars']){
      await p.click('[data-value="'+style+'"]')
      assert.equal(await p.locator('.progress i').count(),style==='number'?0:7)
    }
    for(const s of lessons){
      assert.equal(await current(),s.id)
      assert.equal(await p.textContent('#bubble h2'),s.title)
      assert.ok(await p.locator('.ring').count()>0)
      await doAction('next')
    }
    assert.equal(await current(),'end')
    assert.equal(await p.locator('.sheet button').count(),1)
    await doAction('home')
    assert.equal(await p.locator('.person').count(),1)
    await p.click('#again')
    await doAction('invite')
    await doAction('start')
    await doAction('skip')
    await doAction('chapter')
    assert.equal(await current(),'add')
    await doAction('prev')
    assert.equal(await current(),'settings')
    await jump('drag')
    await p.waitForSelector('#ghost')
    await doAction('repeat')
    await p.waitForSelector('#tile1 .scene')
    await p.keyboard.press('ArrowRight')
    assert.equal(await current(),'split')
    await jump('pip')
    await p.waitForSelector('#mini')
    assert.equal(await p.locator('#mini .scene').count(),2)
    await p.waitForSelector('#mini',{state:'detached'})
    await jump('pip')
    await p.waitForSelector('#mock')
    await jump('panel')
    await p.waitForSelector('#tile1 .panel .tags')
    assert.equal(await p.locator('#mock').count(),0)
    await p.keyboard.press('Escape')
    assert.equal(await current(),'home')
    await p.setViewportSize({width:940,height:680})
    await p.waitForSelector('#controls',{state:'hidden'})
    await p.click('#toggle')
    await jump('drag')
    assert.equal(await p.isVisible('#controls'),false)
    await p.click('#toggle')
    await p.click('#controls [data-go="overview"]')
    assert.equal(await p.isVisible('#controls'),false)
    for(const s of lessons){
      assert.equal(await current(),s.id)
      const bounds=await p.locator('#bubble').boundingBox()
      assert.ok(bounds.x>=0 && bounds.y>=40 && bounds.x+bounds.width<=940 && bounds.y+bounds.height<=690,s.id)
      await p.keyboard.press('ArrowRight')
    }
    assert.equal(await current(),'end')
    await p.waitForTimeout(700)
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})
