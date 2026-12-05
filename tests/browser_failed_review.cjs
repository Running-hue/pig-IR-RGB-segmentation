// All APIs are mocked. Never writes real user results.
const assert=require('node:assert/strict');
const path=require('node:path');const os=require('node:os');const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'));
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:600}}),errors=[],unexpected=[],writes=[];
  page.on('pageerror',e=>errors.push(e.message));
  const png=Buffer.from(await page.evaluate(()=>{const c=document.createElement('canvas');c.width=1080;c.height=1920;return c.toDataURL('image/png').split(',')[1]}),'base64');
  const rows=['646','571'].map((pig,i)=>({id:'failed'+i,pig_id:pig,capture_id:'portrait_'+i,relative_dir:'itof/captures/pig_'+pig+'/portrait_'+i,status:'failed',reviewed:false,revision:0,decision:'pending',head_side:'unknown',notes:''}));
  const error='原始 RGB 尺寸与实际彩色流 profile 不符：文件 1080×1920，采集记录 1920×1080；宽高互换且旋转方式未记录，不能推断旋转方向';
  function meta(row){return {...row,input_mode:'rgb',geometry_review_only:true,width:1080,height:1920,segmentation_error:error,stats:{warnings:[error]},geometry:{status:'unverified',pointcloud_ready:false,review_only:true,review_error:error},reference_available:false,depth_available:false}}
  await page.route('**/api/**',async route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.pathname==='/api/captures')return route.fulfill({json:{frames:rows,pigs:2,source:'C:/fixture/raw',output:'C:/fixture/results',dataset_id:'failed-review',input_mode:'rgb',backend:'sam2',sam_ready:true,job:null,export_job:null,segmentation_failures:rows.map(r=>({...r,error})),startup_warning:''}});
   if(url.pathname==='/api/job')return route.fulfill({json:{job:null,export_job:null}});
   if(url.pathname==='/api/frame')return route.fulfill({json:meta(rows.find(r=>r.id===url.searchParams.get('id')))});
   if(url.pathname==='/api/image')return route.fulfill({contentType:'image/png',body:png});
   if(url.pathname==='/api/decide'){
    const p=req.postDataJSON();writes.push(p);const r=rows.find(r=>r.id===p.id);
    assert.equal(p.revision,r.revision);assert.equal(p.dataset_id,'failed-review');
    Object.assign(r,{decision:p.decision,notes:p.notes,head_side:p.head_side,revision:r.revision+1});
    return route.fulfill({json:meta(r)});
   }
   unexpected.push(req.method()+' '+url.pathname);return route.fulfill({status:400,json:{error:'Unexpected request'}});
  });
  await page.goto(process.argv[2]||'http://127.0.0.1:8768');
  await page.waitForFunction(()=>state.current?.id==='failed0'&&!state.busy);
  assert.equal(await page.locator('#base').getAttribute('width'),'1080');
  assert.equal(await page.locator('#base').getAttribute('height'),'1920');
  assert.match(await page.locator('#geometryNote').textContent(),/可保存保留／淘汰／待定/);
  for(const id of ['save','approve','quickKeepLeft','restore','samPredict','samClear','finishPoly','undo','redo'])assert(await page.locator('#'+id).isDisabled(),id+' should be disabled');
  for(const id of ['keepResult','rejectResult','unsureResult'])assert(await page.locator('#'+id).isEnabled(),id+' should be enabled');
  await page.locator('#rejectResult').click();assert.equal(writes.length,0);
  assert.match(await page.locator('#message').textContent(),/淘汰原因/);
  await page.locator('#head input[value=up]').check();await page.locator('#notes').fill('原图完整，分割几何待核对');
  await page.locator('#keepResult').click();await page.waitForFunction(()=>!state.busy&&state.meta.decision==='keep');
  assert.equal(writes[0].head_side,'up');assert.equal(await page.evaluate(()=>state.dirty),false);
  await page.locator('#next').click();await page.waitForFunction(()=>state.current?.id==='failed1'&&!state.busy);
  await page.locator('#notes').fill('图像方向记录缺失');
  await page.locator('#rejectResult').click();await page.waitForFunction(()=>!state.busy&&state.meta.decision==='reject');
  await page.locator('#prev').click();await page.waitForFunction(()=>state.current?.id==='failed0'&&!state.busy);
  assert.equal(await page.locator('#notes').inputValue(),'原图完整，分割几何待核对');
  assert.equal(await page.locator('#head input:checked').inputValue(),'up');
  await page.locator('#unsureResult').click();await page.waitForFunction(()=>!state.busy&&state.meta.decision==='unsure');
  await page.locator('#filter').selectOption('failed');assert.equal(await page.locator('#list .frame').count(),2);
  assert.match(await page.locator('#segmentationDetail').textContent(),/失败 2/);
  await page.reload();await page.waitForFunction(()=>state.meta&&!state.busy);
  assert.equal(await page.evaluate(()=>state.meta.decision),'unsure');
  const fit=await page.locator('.right').evaluate(el=>el.scrollHeight<=el.clientHeight+1);assert(fit,'Sidebar overflow at 1280x600');
  const artifacts=process.env.BROWSER_ARTIFACTS;
  if(artifacts){fs.mkdirSync(artifacts,{recursive:true});await page.screenshot({path:path.join(artifacts,'failed_rgb_review_1280x600.png')})}
  assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
  console.log('PASS: two portrait RGB failures, original-size preview, mask controls disabled, all decisions saved, direction/notes restored, failed filter and compact layout. All data mocked.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
