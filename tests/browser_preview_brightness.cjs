// Preview adjustments use mocked APIs; no source files or actual results are saved.
const assert=require('node:assert/strict');const path=require('node:path');const os=require('node:os');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'));
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:720}}),errors=[],unexpected=[],saves=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{if(!sessionStorage.getItem('previewTestInitialized')){localStorage.removeItem('reviewInfraredBrightness');sessionStorage.setItem('previewTestInitialized','yes')}});
  const images=await page.evaluate(()=>{
   function png(color){const c=document.createElement('canvas');c.width=32;c.height=24;const x=c.getContext('2d');x.fillStyle=color;x.fillRect(0,0,32,24);return c.toDataURL('image/png').split(',')[1]}
   return {ir:png('#404040'),rgb:png('#305090'),mask:png('white')};
  });
  let mode='infrared',reference=true;
  const row={id:'preview',pig_id:'0001',capture_id:'fixture',relative_dir:'itof/pig_0001/fixture',status:'draft',reviewed:false,revision:0,decision:'pending',head_side:'left',notes:''};
  function meta(){return {...row,width:32,height:24,input_mode:mode,stats:{area_px:768,valid_depth_ratio:1,warnings:[]},geometry:{status:'verified',pointcloud_ready:true},reference_available:reference,depth_available:false}}
  await page.route('**/api/**',async route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.pathname==='/api/captures')return route.fulfill({json:{frames:[row],pigs:1,source:'C:/fixture/raw',output:'C:/fixture/results',dataset_id:'preview-fixture',input_mode:mode,backend:'sam2',sam_ready:false,job:null,export_job:null,startup_warning:''}});
   if(url.pathname==='/api/job')return route.fulfill({json:{job:null,export_job:null}});
   if(url.pathname==='/api/frame')return route.fulfill({json:meta()});
   if(url.pathname==='/api/image'){
    const kind=url.searchParams.get('kind');let value=images.mask;
    if(kind==='base')value=mode==='rgb'?images.rgb:images.ir;
    if(kind==='reference')value=mode==='rgb'?images.ir:images.rgb;
    return route.fulfill({contentType:'image/png',body:Buffer.from(value,'base64')});
   }
   if(url.pathname==='/api/save'){
    const payload=req.postDataJSON();saves.push(payload);
    Object.assign(row,{revision:row.revision+1,status:'corrected',notes:payload.notes});
    return route.fulfill({json:meta()});
   }
   unexpected.push(req.method()+' '+url.pathname);return route.fulfill({status:400,json:{error:'Unexpected fixture request'}});
  });
  async function ready(){await page.waitForFunction(()=>state.meta&&!state.busy)}
  async function brightness(value){await page.locator('#irBrightness').evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}))},value);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))}
  async function screenPixel(selector){
   const clip=await page.locator(selector).evaluate(el=>{const r=el.getBoundingClientRect();return{x:Math.floor(r.x+r.width/2),y:Math.floor(r.y+r.height/2),width:1,height:1}});
   const png=await page.screenshot({clip});
   return page.evaluate(async encoded=>{const img=new Image();img.src='data:image/png;base64,'+encoded;await img.decode();const c=document.createElement('canvas');c.width=c.height=1;const ctx=c.getContext('2d');ctx.drawImage(img,0,0);return Array.from(ctx.getImageData(0,0,1,1).data)},png.toString('base64'));
  }
  await page.goto(process.argv[2]||'http://127.0.0.1:8768');await ready();
  assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement).colorScheme),'light');
  assert.equal(await page.locator('#irBrightness').inputValue(),'140');
  await page.locator('[data-view=original]').click();
  const baseBefore=await page.locator('#base').evaluate(c=>c.toDataURL());
  const maskBefore=await page.locator('#mask').evaluate(c=>c.toDataURL());
  await brightness(100);const original=await screenPixel('#base');
  await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&state.meta.revision===1);
  await brightness(180);const enhanced=await screenPixel('#base');
  assert(enhanced[0]>original[0]+15,'Dark IR pixels should be visibly brighter');
  assert(enhanced[0]<255,'Dark details should not be clipped to white');
  assert.equal(await page.evaluate(()=>state.dirty),false,'Changing brightness is not a mask edit');
  assert.equal(await page.locator('#base').evaluate(c=>c.toDataURL()),baseBefore,'Original pixel buffer changed');
  assert.equal(await page.locator('#mask').evaluate(c=>c.toDataURL()),maskBefore,'Mask pixels changed');
  await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&state.meta.revision===2);
  assert.equal(saves[0].mask,saves[1].mask,'Saved mask must be independent of preview brightness');
  await page.reload();await ready();assert.equal(await page.locator('#irBrightness').inputValue(),'180');
  mode='rgb';await page.reload();await ready();await page.locator('[data-view=original]').click();
  await brightness(100);const rgbOriginal=await screenPixel('#base');
  await brightness(180);const rgbEnhanced=await screenPixel('#base');
  assert.deepEqual(rgbEnhanced,rgbOriginal,'RGB colors must be unchanged');
  assert.equal(await page.locator('#base').evaluate(el=>getComputedStyle(el).filter),'none');
  await brightness(100);await page.locator('#rgbBtn').click();await page.locator('#largePreview').evaluate(el=>el.decode());const refOriginal=await screenPixel('#largePreview');
  await page.locator('#closePreview').click();await brightness(180);await page.locator('#rgbBtn').click();await page.locator('#largePreview').evaluate(el=>el.decode());const refEnhanced=await screenPixel('#largePreview');
  assert(refEnhanced[0]>refOriginal[0]+15,'Enlarged infrared reference should follow the same brightness');
  await page.locator('#closePreview').click();reference=false;
  await page.reload();await ready();assert(await page.locator('#irBrightnessControl').isHidden());
  assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
  console.log('PASS: light UI; IR screen pixel '+original[0]+' -> '+enhanced[0]+'; unchanged original pixels, mask and save payload; remembered brightness; unchanged RGB colors; enlarged IR reference. Mock data only.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
