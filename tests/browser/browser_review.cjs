// Mixed cameras, automatic navigation, durable errors and compact layouts.
const path=require('node:path');
const os=require('node:os');
let chromium;
try{({chromium}=require('playwright'))}catch{
  ({chromium}=require(path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')));
}
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const root=process.argv[2],url=process.argv[3]||'http://127.0.0.1:8795';assert(root);
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true,args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1366,height:768}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(url);await page.waitForFunction(()=>workspaceData&&!flowBusy);
  if(!await page.evaluate(()=>workspaceData.output)){
   await page.locator('#openResults').click();await page.locator('#resultFolder').fill(path.join(root,'results'));await page.locator('#loadResults').click();
  }
  await page.waitForFunction(()=>state.meta&&!state.busy);
  assert.equal(await page.locator('#list .frame').count(),5);
  assert.equal(await page.locator('#itofMaskProgressText').textContent(),'iToF：0 / 1 头，0 / 2 条');
  assert.equal(await page.locator('#stereoMaskProgressText').textContent(),'双目：0 / 1 头，0 / 2 条');
  assert.equal(await page.locator('#unknownMaskProgressText').textContent(),'未识别：0 / 0 头，0 / 0 条');
  assert.equal(await page.locator('#maskProgressText').textContent(),'0 / 4');
  assert.equal(await page.locator('#cameraFilter option[value="unknown"]').count(),1);
  // Heads are deduplicated per camera and complete only when all their generated masks are confirmed.
  const partial=await page.evaluate(()=>{
   const original=state.rows;
   try{
    state.rows=[{pig_id:'7',camera_type:'itof',status:'draft'},{pig_id:'7',camera_type:'itof',status:'reviewed',reviewed:true},
     {pig_id:'8',camera_type:'itof',status:'reviewed',reviewed:true},{pig_id:'9',camera_type:'itof',status:'failed'},
     {pig_id:'7',camera_type:'stereo',status:'corrected',reviewed:true},{pig_id:'8',camera_type:'stereo',status:'pending'}];
    renderMaskProgress();
    return {itof:$('itofMaskProgressText').textContent,stereo:$('stereoMaskProgressText').textContent,total:$('maskProgressText').textContent,
     itofValue:$('itofMaskProgress').value,itofMax:$('itofMaskProgress').max,stereoValue:$('stereoMaskProgress').value,stereoMax:$('stereoMaskProgress').max,
     unknownHidden:$('cameraFilter').querySelector('[value="unknown"]').hidden};
   }finally{state.rows=original;renderMaskProgress()}
  });
  assert.deepEqual(partial,{itof:'iToF：1 / 2 头，2 / 3 条',stereo:'双目：1 / 1 头，1 / 1 条',total:'3 / 4',itofValue:2,itofMax:3,stereoValue:1,stereoMax:1,unknownHidden:true});
  const empty=await page.evaluate(()=>{
   const original=state.rows;
   try{
    state.rows=[];renderMaskProgress();
    return {itof:$('itofMaskProgressText').textContent,stereo:$('stereoMaskProgressText').textContent,
     value:$('itofMaskProgress').value,max:$('itofMaskProgress').max,total:$('maskProgressText').textContent};
   }finally{state.rows=original;renderMaskProgress()}
  });
  assert.deepEqual(empty,{itof:'iToF：0 / 0 头，0 / 0 条',stereo:'双目：0 / 0 头，0 / 0 条',value:0,max:1,total:'0 / 0'});
  const expandedListHeight=await page.locator('#list').evaluate(el=>el.clientHeight);
  await page.locator('#filterToggle').click();
  assert(await page.locator('#listFilterPanel').isHidden());
  assert.equal(await page.locator('#filterToggle').innerText(),'展开筛选');
  const collapsedListHeight=await page.locator('#list').evaluate(el=>el.clientHeight);
  assert(collapsedListHeight>expandedListHeight,'Collapsing filters increases list space: '+JSON.stringify({expandedListHeight,collapsedListHeight}));
  await page.locator('#filterToggle').click();
  assert(await page.locator('#listFilterPanel').isVisible());
  assert.equal(await page.locator('#filterToggle').innerText(),'收起筛选');
  assert((await page.locator('#capture').innerText()).includes('iToF'));
  fs.mkdirSync(process.env.BROWSER_ARTIFACTS||path.join(__dirname,'..','artifacts'),{recursive:true});
  for(const [w,h] of [[1440,900],[1366,768],[1280,720],[1024,768]]){
   await page.setViewportSize({width:w,height:h});await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   const dims=await page.evaluate(()=>({w:document.documentElement.scrollWidth,h:document.documentElement.scrollHeight,side:document.querySelector('.right').scrollHeight-document.querySelector('.right').clientHeight,view:$('viewport').clientHeight,tools:$('viewport').getBoundingClientRect().top-document.querySelector('main').getBoundingClientRect().top,approve:$('approve').getBoundingClientRect().bottom}));
   assert(dims.w<=w&&dims.h<=h,JSON.stringify({w,h,dims}));assert(dims.side<=1&&dims.approve<=h,JSON.stringify({w,h,dims}));
   assert(await page.locator('#list').evaluate(el=>el.clientHeight>=120),'Capture list remains usable');
   assert(await page.locator('.left').evaluate(el=>el.scrollWidth<=el.clientWidth),'Sidebar has no horizontal overflow');
   if(w>=1280)assert(dims.tools<=160&&dims.view>=h*.5,JSON.stringify({w,h,dims}));
   await page.screenshot({path:path.join(process.env.BROWSER_ARTIFACTS||path.join(__dirname,'..','artifacts'),`review_compact_${w}.png`)});
  }
  await page.setViewportSize({width:1366,height:768});
  await page.locator('#cameraFilter').selectOption('itof');assert.equal(await page.locator('#list .frame').count(),2);
  assert.equal(await page.locator('#visibleCount').innerText(),'2 / 2 条');
  await page.locator('#search').fill('no-match');assert.equal(await page.locator('#list .frame').count(),0);
  assert.equal(await page.locator('#itofMaskProgress').evaluate(el=>el.value),0); // Mask review stays global when filtering.
  await page.locator('#search').fill('');
  await page.locator('#filter').selectOption('draft');await page.locator('#list .frame').first().click();
  await page.waitForFunction(()=>state.current.camera_type==='itof'&&!state.busy);
  const first=await page.evaluate(()=>state.current.id);
  assert.equal(await page.locator('#head').inputValue(),'left');
  // Enter keeps text input, selectors and preview dialogs local to that control.
  let saveRequests=0;page.on('request',request=>{if(request.url().endsWith('/api/save'))saveRequests++});
  await page.locator('#notes').focus();await page.keyboard.press('Enter');
  await page.locator('#head').focus();await page.keyboard.press('Enter');await page.keyboard.press('Escape');
  await page.locator('#search').focus();await page.keyboard.press('Enter');
  await page.locator('#rgbBtn').click();await page.evaluate(()=>document.activeElement.blur());await page.keyboard.press('Enter');await page.locator('#closePreview').click();
  await page.evaluate(()=>{document.activeElement.blur();document.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',repeat:true,bubbles:true}));document.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}))});
  await page.keyboard.press('Control+Enter');
  assert.equal(saveRequests,0);
  // A polygon consumes the first Enter; confirming the frame requires another press.
  await page.evaluate(()=>{tool('polyAdd');state.points=[{x:80,y:55},{x:82,y:55},{x:81,y:57}]});
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(()=>state.points.length),0);
  assert.equal(saveRequests,0);
  await page.evaluate(()=>{undo();tool('brush')});
  await page.locator('#autoNext').check();await page.evaluate(()=>document.activeElement.blur());await page.keyboard.press('Enter');
  await page.waitForFunction(id=>state.current.id!==id&&!state.busy,first);
  assert.equal(saveRequests,1);
  const firstSaved=JSON.parse(fs.readFileSync(path.join(root,'results',await page.evaluate(id=>state.rows.find(r=>r.id===id).relative_dir,first),'segmentation.json'),'utf8'));
  assert.equal(firstSaved.head_side,'left');assert.equal(firstSaved.reviewed,true);
  assert.equal(firstSaved.decision,'keep');assert.equal(firstSaved.decision_source,'manual');
  assert.equal(await page.locator('#itofMaskProgressText').textContent(),'iToF：0 / 1 头，1 / 2 条');
  assert.equal(await page.locator('#itofMaskProgress').evaluate(el=>el.value),1);
  assert.equal(await page.evaluate(()=>state.current.camera_type),'itof');const second=await page.evaluate(()=>state.current.id);
  assert.equal(await page.locator('#head').inputValue(),'left');
  await page.route('**/api/save',route=>route.fulfill({status:400,json:{error:'测试保存失败'}}));
  await page.locator('#approve').click();await page.waitForFunction(()=>!state.busy&&$('message').textContent.includes('测试保存失败'));
  assert.equal(await page.evaluate(()=>state.current.id),second);
  await page.unroute('**/api/save');
  await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&!state.dirty);
  assert.equal(await page.evaluate(()=>state.current.id),second); // ordinary save never advances
  await page.locator('#filter').selectOption('all');
  await page.locator('#approve').click();await page.waitForFunction(()=>!state.busy&&state.meta.reviewed);
  assert.equal(await page.locator('#list .frame.current .pill').innerText(),'已保留 · 已确认');
  assert.equal(await page.evaluate(()=>state.current.id),second);assert((await page.locator('#message').innerText()).includes('最后一张'));
  assert.equal(await page.locator('#itofMaskProgressText').textContent(),'iToF：1 / 1 头，2 / 2 条');
  await page.reload();await page.waitForFunction(()=>state.meta&&!state.busy);assert(await page.locator('#autoNext').isChecked());
  assert.equal(await page.locator('#list .frame.current .pill').innerText(),'已保留 · 已确认');
  await page.locator('#autoNext').uncheck();await page.locator('#cameraFilter').selectOption('stereo');
  await page.locator('#list .frame').first().click();await page.waitForFunction(()=>state.current.camera_type==='stereo'&&!state.busy);
  const stereo=await page.evaluate(()=>state.current.id);await page.locator('#head').selectOption('right');await page.evaluate(()=>document.activeElement.blur());await page.keyboard.press('Enter');await page.waitForFunction(()=>!state.busy&&state.meta.reviewed);
  await page.evaluate(()=>openFrame(state.current));await page.waitForFunction(()=>state.meta&&!state.busy);
  assert.equal(await page.locator('#head').inputValue(),'right');
  assert.equal(await page.locator('#list .frame.current .pill').innerText(),'已保留 · 已确认');
  assert.equal(await page.locator('#stereoMaskProgressText').textContent(),'双目：0 / 1 头，1 / 2 条');
  assert.equal(await page.evaluate(()=>state.current.id),stereo);
  await page.locator('#recordsOpen').click();await page.waitForFunction(()=>$('recordsDialog').open);
  await page.locator('#recordsFilter').selectOption('failed');assert((await page.locator('#recordsBody').innerText()).includes('模型未找到猪体'));
  await page.locator('#recordsClose').click();await page.locator('#keepResult').click();await page.waitForFunction(()=>!state.busy&&state.meta.decision==='keep');
  const csvUrl=await page.locator('#csvExport').getAttribute('href');const csv=await (await page.request.get(url+csvUrl)).text();
  assert(csv.includes('模型未找到猪体')&&csv.includes('相机')&&csv.includes('failed'));
  await page.locator('#exportOpen').click();await page.locator('#exportParent').fill(path.join(root,'exports'));await page.locator('#exportName').fill('reviewed');
  assert((await page.locator('#exportSummary').innerText()).includes('失败记录 1 条'));
  await page.locator('#exportStart').click();await page.waitForFunction(()=>currentExport?.status==='completed');
  const dest=path.join(root,'exports/reviewed');assert(fs.existsSync(path.join(dest,'分割失败记录.csv')));
  assert(fs.readFileSync(path.join(dest,'筛选记录.csv'),'utf8').includes('否（仅失败记录）'));
  assert.equal(JSON.parse(fs.readFileSync(path.join(dest,'dataset.json'))).frames.length,3);
  await page.locator('#exportClose').click();await page.locator('#openResults').click();await page.locator('#resultFolder').fill(dest);await page.locator('#loadResults').click();
  await page.waitForFunction(()=>state.rows.length===3&&!state.busy&&$('workflow').hidden);
  await page.locator('#recordsOpen').click();assert((await page.locator('#recordsBody').innerText()).includes('模型未找到猪体'));await page.locator('#recordsClose').click();
  // A failed image load clears the previous canvas and leaves manual navigation usable.
  await page.route('**/api/frame?*',route=>route.fulfill({status:400,json:{error:'测试原始目录不存在'}}));
  await page.locator('#list .frame').first().click();await page.waitForFunction(()=>!state.busy&&state.meta===null);
  assert.equal(await page.evaluate(()=>bc.getImageData(0,0,1,1).data[3]),0);
  assert(await page.locator('#next').isEnabled());
  await page.unroute('**/api/frame?*');
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);console.log('PASS: left default and saved right direction, Enter confirms with auto-next, polygon/input/dialog/repeat/composition guards, mixed camera labels/filter, compact desktop/mobile layouts, auto-next persistence/filter/end/failure, ordinary save stays, failure CSV/export/reopen, empty failed-load canvas');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
