// Same-origin windows, copied sessionStorage, refresh, images, CSV and export.
const assert=require('node:assert/strict');
const path=require('node:path');
const os=require('node:os');
const fs=require('node:fs');
let chromium;
try{({chromium}=require('playwright'))}catch{
  ({chromium}=require(path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')));
}
(async()=>{
  const [root,url]=process.argv.slice(2);assert(root&&url,'Pass fixture root and URL');
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
  const errors=[];
  try{
    const context=await browser.newContext();
    context.on('page',page=>page.on('pageerror',error=>errors.push(error.message)));
    const first=await context.newPage(),second=await context.newPage();
    const loaded=page=>page.waitForFunction(()=>workspaceData&&!flowBusy);
    await first.goto(url);await loaded(first);
    assert.equal(await first.evaluate(()=>WINDOW_SESSIONS_SUPPORTED),true);
    assert.equal(await first.locator('#serviceNotice').isVisible(),false);
    await second.goto(url);await loaded(second);
    const firstId=await first.evaluate(()=>workspaceId),secondId=await second.evaluate(()=>workspaceId);
    assert.notEqual(firstId,secondId);
    assert.equal(await second.evaluate(()=>workspaceData.output),null);
    for(const [page,name] of [[first,'first-window'],[second,'second-window']]){
      await page.locator('#batchSource').fill(path.join(root,'raw'));
      await page.locator('#batchParent').fill(path.join(root,'results'));
      await page.locator('#batchName').fill(name);
      await page.locator('#batchAutomatic').uncheck();
    }
    await first.locator('#startBatch').click();
    await first.waitForFunction(()=>state.jobActive);
    assert.equal(await second.evaluate(()=>state.jobActive),false);
    await first.evaluate(async()=>{showJob((await api('/api/batch/pause',{job_id:currentJob.id})).job)});
    await first.waitForFunction(()=>currentJob?.status==='paused');
    await second.locator('#startBatch').click();
    await second.waitForFunction(()=>state.meta&&!state.busy&&!state.jobActive);
    assert.equal(await first.evaluate(()=>currentJob.status),'paused');
    await first.reload();await loaded(first);
    assert.equal(await first.evaluate(()=>workspaceId),firstId);
    assert.equal(await first.evaluate(()=>currentJob.status),'paused');
    // window.open copies the opener's sessionStorage; the live-window lock must split it.
    const popupPromise=context.waitForEvent('page');
    await first.evaluate(url=>window.open(url,'_blank'),url);
    const copied=await popupPromise;await loaded(copied);
    assert.notEqual(await copied.evaluate(()=>workspaceId),firstId);
    assert.equal(await copied.evaluate(()=>workspaceData.output),null);
    await copied.close();
    await first.evaluate(async()=>{showJob((await api('/api/batch/resume',{job_id:currentJob.id})).job)});
    await first.waitForFunction(()=>state.meta&&!state.busy&&!state.jobActive);
    assert.equal(await first.evaluate(()=>workspaceData.output),path.join(root,'results','first-window'));
    assert.equal(await second.evaluate(()=>workspaceData.output),path.join(root,'results','second-window'));
    await first.locator('#notes').fill('first-window-only');
    await first.locator('#keepResult').click();
    await first.waitForFunction(()=>state.meta?.decision==='keep'&&!state.busy);
    await second.locator('#notes').fill('second-window-only');
    await second.locator('#unsureResult').click();
    await second.waitForFunction(()=>state.meta?.decision==='unsure'&&!state.busy);
    for(const [page,own,other] of [[first,'first-window-only','second-window-only'],[second,'second-window-only','first-window-only']]){
      const csv=await context.request.get(new URL(await page.locator('#csvExport').getAttribute('href'),url).href);
      assert(csv.ok());const text=await csv.text();assert(text.includes(own));assert(!text.includes(other));
      const image=await context.request.get(new URL(await page.evaluate(()=>imageURL(state.current.id,'base')),url).href);
      assert(image.ok());assert((await image.body()).subarray(0,4).equals(Buffer.from([137,80,78,71])));
    }
    await first.evaluate(async root=>{
      const result=await api('/api/export',{parent:root,name:'first-export',scope:'all'});
      showExportJob(result.export_job);
    },path.join(root,'results'));
    await first.waitForFunction(()=>currentExport?.status==='completed');
    assert.equal(await second.evaluate(()=>currentExport),null);
    await first.reload();await first.waitForFunction(()=>state.meta&&!state.busy);
    await second.reload();await second.waitForFunction(()=>state.meta&&!state.busy);
    assert.equal(await first.evaluate(()=>workspaceId),firstId);
    assert.equal(await second.evaluate(()=>workspaceId),secondId);
    assert.equal(await first.locator('#notes').inputValue(),'first-window-only');
    assert.equal(await second.locator('#notes').inputValue(),'second-window-only');
    const recovery=await context.newPage();
    await recovery.goto(url);await loaded(recovery);
    await recovery.locator('#batchSource').fill(path.join(root,'raw'));
    await recovery.locator('#batchParent').fill(path.join(root,'results'));
    await recovery.locator('#batchName').fill('recover-window');
    await recovery.locator('#batchAutomatic').uncheck();
    await recovery.locator('#startBatch').click();
    await recovery.waitForFunction(()=>currentJob?.status==='failed'&&!state.busy);
    assert.equal(await recovery.evaluate(()=>currentJob.done),2);
    assert.equal(await recovery.locator('#retryBatch').isVisible(),true);
    const saved=await recovery.evaluate(()=>state.rows.filter(row=>row.status==='draft').map(row=>row.relative_dir));
    const originals=saved.map(relative=>{const file=path.join(root,'results','recover-window',relative,'trunk_mask_draft.png');return {file,mtime:fs.statSync(file).mtimeMs,data:fs.readFileSync(file)}});
    await recovery.locator('#retryBatch').click();
    await recovery.waitForFunction(()=>currentJob?.status==='completed'&&!state.busy);
    assert.equal(await recovery.evaluate(()=>currentJob.initial_done),2);
    assert.equal(await recovery.evaluate(()=>currentJob.done),8);
    for(const original of originals){assert.equal(fs.statSync(original.file).mtimeMs,original.mtime);assert(fs.readFileSync(original.file).equals(original.data))}
    await recovery.close();
    // An old Python process can serve updated files without replacing the new
    // protocol placeholder. It must show the warning and refuse a shared batch.
    const stale=await context.newPage();
    await stale.route(url+'/',async route=>{
      const response=await route.fetch();
      await route.fulfill({response,body:(await response.text()).replace('content="window-sessions-v1"','content="__WORKSPACE_PROTOCOL__"')});
    });
    await stale.goto(url);await loaded(stale);
    assert.equal(await stale.evaluate(()=>WINDOW_SESSIONS_SUPPORTED),false);
    assert.equal(await stale.locator('#serviceNotice').isVisible(),true);
    const staleError=await stale.evaluate(async()=>{
      try{await api('/api/batch/start',{source:'unused'});return null}catch(error){return error.message}
    });
    assert(staleError.includes('旧版服务仍在运行'));
    await stale.close();
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({pass:true,checks:['same URL in same browser context','new window starts empty','independent jobs','paused window does not block another','refresh preserves session','copied tab gets fresh session','separate decisions','scoped images and CSV','independent export','saved notes survive refresh','progress write failure exits as failed','retry remaining captures preserves saved masks','stale backend protocol warning and shared batch blocked']}));
  }finally{
    await browser.close();
    await fetch(url+'/__test_shutdown');
  }
})().catch(error=>{console.error(error);process.exitCode=1});
