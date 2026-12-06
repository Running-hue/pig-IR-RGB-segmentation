// Read-only timing and layout regression against browser_review_fixture.py.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
let chromium;
try{({chromium}=require('playwright'))}catch{
 ({chromium}=require(path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')));
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(process.argv[2]||'http://127.0.0.1:8795');
  await page.waitForFunction(()=>state.meta&&!state.busy);
  const values=await page.evaluate(()=>{
   const now=Date.parse('2026-12-05T13:00:00Z');
   const base={status:'running',started_at:new Date(now-300000).toISOString(),done:25,total:495,success:19,failed:6};
   return {
    running:jobTiming(base,now),
    loading:jobTiming({...base,done:0},now),
    stopping:jobTiming({...base,status:'stopping'},now),
    pausing:jobTiming({...base,status:'pausing'},now),
    paused:jobTiming({...base,status:'paused',paused_at:new Date(now-120000).toISOString(),paused_seconds:60},now+3600000),
    resumed:jobTiming({...base,paused_seconds:120},now),
    stoppedAfterPause:jobTiming({...base,status:'stopped',finished_at:new Date(now-120000).toISOString(),paused_seconds:60},now),
    finishing:jobTiming({...base,done:495},now),
    completed:jobTiming({...base,status:'completed',finished_at:new Date(now-120000).toISOString()},now+3600000),
    stopped:jobTiming({...base,status:'stopped',finished_at:new Date(now-240000).toISOString()},now),
    interrupted:jobTiming({...base,status:'interrupted'},now),
    missing:jobTiming({...base,started_at:undefined},now),
    invalid:jobTiming({...base,started_at:'bad timestamp',done:NaN,total:0},now),
    future:jobTiming({...base,started_at:new Date(now+60000).toISOString()},now),
    none:jobTiming(null,now)
   };
  });
  assert.deepEqual(values,{
   running:{elapsed:'5分00秒',remaining:'1小时34分00秒'},
   loading:{elapsed:'5分00秒',remaining:'估算中'},
   stopping:{elapsed:'5分00秒',remaining:'停止中'},
   pausing:{elapsed:'5分00秒',remaining:'暂停中'},
   paused:{elapsed:'2分00秒',remaining:'已暂停'},
   resumed:{elapsed:'3分00秒',remaining:'56分24秒'},
   stoppedAfterPause:{elapsed:'2分00秒',remaining:'已停止'},
   finishing:{elapsed:'5分00秒',remaining:'收尾中'},
   completed:{elapsed:'3分00秒',remaining:'0秒'},
   stopped:{elapsed:'1分00秒',remaining:'已停止'},
   interrupted:{elapsed:'—',remaining:'已中断'},
   missing:{elapsed:'—',remaining:'估算中'},
   invalid:{elapsed:'—',remaining:'估算中'},
   future:{elapsed:'0秒',remaining:'估算中'},
   none:{elapsed:'—',remaining:'—'}
  });
  const data=await page.evaluate(()=>workspaceData);
  const job={id:'timing-regression',status:'running',done:25,total:495,success:25,failed:0,
   current:'猪 533 / 20261108_155201_211',started_at:new Date(Date.now()-300000).toISOString(),errors:[],
   screening:{keep:19,unsure:6,reject:0,refined:1}};
  await page.route('**/api/job',route=>route.fulfill({json:{job,export_job:null}}));
  await page.route('**/api/captures',route=>route.fulfill({json:{...data,job}}));
  await page.evaluate(async job=>{await adoptWorkspace({...workspaceData,job},{loadFirst:false});$('workflow').hidden=true},job);
  assert(await page.locator('#jobPanel').isVisible());
  assert((await page.locator('#jobElapsed').innerText()).startsWith('5分'));
  assert((await page.locator('#jobRemaining').innerText()).startsWith('1小时34分'));
  const elapsed=await page.locator('#jobElapsed').innerText();
  await page.waitForFunction(value=>$('jobElapsed').textContent!==value,elapsed,{timeout:5000});
  await page.reload();await page.waitForFunction(()=>state.jobActive&&currentJob?.id==='timing-regression');
  assert((await page.locator('#jobElapsed').innerText()).startsWith('5分'),'Reload keeps the original job start');
  const artifacts=process.env.BROWSER_ARTIFACTS||path.join(__dirname,'..','artifacts','job-timing');
  fs.mkdirSync(artifacts,{recursive:true});
  for(const [width,height]of [[1440,900],[1024,768],[390,844]]){
   await page.setViewportSize({width,height});
   assert(await page.locator('#jobTiming').isVisible());
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No horizontal overflow');
   await page.locator('#jobPanel').screenshot({path:path.join(artifacts,`job_timing_${width}.png`)});
  }
  const stopped={...job,status:'stopped',finished_at:new Date(Date.parse(job.started_at)+120000).toISOString()};
  await page.evaluate(job=>showJob(job),stopped);
  assert.equal(await page.locator('#jobElapsed').textContent(),'2分00秒');
  assert.equal(await page.locator('#jobRemaining').textContent(),'已停止');
  assert.deepEqual(errors,[]);
  console.log('PASS: elapsed/ETA states, first-frame estimate, terminal freeze, missing timestamps, 1s updates, reload continuity, desktop/mobile layout');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
