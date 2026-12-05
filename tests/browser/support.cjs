const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
let playwright;
if(process.env.PLAYWRIGHT_MODULE){
  playwright=require(process.env.PLAYWRIGHT_MODULE);
}else{
  try{playwright=require('playwright')}catch(error){
    if(error.code!=='MODULE_NOT_FOUND')throw error;
    playwright=require(path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'));
  }
}
const candidates=process.platform==='win32'
  ?['C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe']
  :process.platform==='darwin'?['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']:[];
const chromePath=process.env.CHROME_PATH||candidates.find(file=>fs.existsSync(file));
module.exports={chromium:playwright.chromium,chromePath};
