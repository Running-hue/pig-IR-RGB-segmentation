const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
let chromium;
try{({chromium}=require('playwright'))}catch{
 ({chromium}=require(path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')));
}
(async()=>{
 const root=process.argv[2];assert(root,'Pass the synthetic fixture root');
 const url='http://127.0.0.1:8797';
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[],posts=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.method()==='POST')posts.push(new URL(r.url()).pathname)});
  await page.goto(url);await page.waitForFunction(()=>workspaceData&&!flowBusy);
  await page.locator('#batchSource').fill(path.join(root,'raw'));
  await page.locator('#batchParent').fill(path.join(root,'results'));
  await page.locator('#batchName').fill('pause-resume-check');
  await page.locator('#batchAutomatic').uncheck();
  await page.locator('#startBatch').click();
  await page.waitForFunction(()=>currentJob?.status==='running');
  const jobId=await page.evaluate(()=>currentJob.id);
  async function confirmClick(selector,accept,phrase){
   const dialogPromise=page.waitForEvent('dialog');
   const clickPromise=page.locator(selector).click();
   const dialog=await dialogPromise;
   assert.equal(dialog.type(),'confirm');assert(dialog.message().includes(phrase));
   await (accept?dialog.accept():dialog.dismiss());await clickPromise;
  }
  await confirmClick('#pauseBatch',false,'确定暂停任务');
  assert(!posts.includes('/api/batch/pause'),'Cancel pause must send no control request');
  await confirmClick('#pauseBatch',true,'确定暂停任务');
  await page.waitForFunction(()=>currentJob?.status==='paused');
  assert.equal(await page.locator('#pauseBatch').innerText(),'继续任务');
  assert.equal(await page.locator('#jobRemaining').innerText(),'已暂停');
  const paused=await page.evaluate(()=>({id:currentJob.id,done:currentJob.done,elapsed:$('jobElapsed').textContent}));
  await page.waitForTimeout(1800);
  assert.deepEqual(await page.evaluate(()=>({id:currentJob.id,done:currentJob.done,elapsed:$('jobElapsed').textContent})),paused,'Paused progress and processing elapsed time stay fixed');
  await page.reload();await page.waitForFunction(()=>currentJob?.status==='paused');
  assert(await page.locator('#pauseBatch').isEnabled());
  assert(await page.locator('#newBatch').isDisabled(),'Paused jobs keep conflicting operations locked');
  await confirmClick('#stopBatch',false,'无法继续');
  assert(!posts.includes('/api/batch/stop'),'Cancel stop must send no control request');
  assert.equal(await page.evaluate(()=>currentJob.status),'paused');
  const artifacts=path.join(__dirname,'..','artifacts','job-control');fs.mkdirSync(artifacts,{recursive:true});
  for(const [width,height]of [[1440,900],[390,844]]){
   await page.setViewportSize({width,height});
   assert(await page.locator('#pauseBatch').isVisible());
   assert(await page.locator('#stopBatch').isVisible());
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No horizontal overflow');
   await page.screenshot({path:path.join(artifacts,`paused_${width}.png`),fullPage:true});
  }
  await page.setViewportSize({width:1440,height:900});
  await page.locator('#pauseBatch').click();
  await page.waitForFunction(done=>currentJob?.status==='running'&&currentJob.done>done,paused.done);
  assert.equal(await page.evaluate(()=>currentJob.id),jobId,'Resume keeps the original task');
  await confirmClick('#pauseBatch',true,'确定暂停任务');
  await page.waitForFunction(()=>currentJob?.status==='paused');
  const secondDone=await page.evaluate(()=>currentJob.done);
  const stale=await page.evaluate(async()=>{try{await api('/api/batch/resume',{job_id:'obsolete'});return ''}catch(e){return e.message}});
  assert(stale.includes('已经切换'),'Stale job controls are rejected');
  await confirmClick('#stopBatch',true,'无法继续');
  await page.waitForFunction(()=>currentJob?.status==='stopped'&&!state.jobActive);
  assert.equal(await page.evaluate(()=>currentJob.done),secondDone,'Stopping a paused task processes no new capture');
  const resumeError=await page.evaluate(async()=>{try{await api('/api/batch/resume',{job_id:currentJob.id});return ''}catch(e){return e.message}});
  assert(resumeError.includes('不能继续'));
  assert(await page.locator('#pauseBatch').isHidden());
  assert(await page.locator('#newBatch').isEnabled());
  assert.deepEqual(errors,[]);
  console.log('PASS: pause/stop confirmation accept and cancel, frozen progress/time, reload, resume same job, paused stop, permanent stop, stale controls, desktop/mobile layout');
 }finally{
  await browser.close();
  await fetch(url+'/__test_shutdown');
 }
})().catch(e=>{console.error(e);process.exitCode=1});
