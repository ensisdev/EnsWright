const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:900}});const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const root=path.resolve(__dirname,'../verification/v0.9');
  await page.goto(pathToFileURL(path.join(root,'real-parallel/deep-report.html')).href);
  if(await page.locator('tbody tr').count()!==11)throw new Error('Missing jobs');
  await page.locator('#filter').fill('performance');
  if(await page.locator('tbody tr:visible').count()!==1)throw new Error('Filter failed');
  await page.locator('#filter').fill('');
  if(!(await page.locator('details').first().innerText()).includes('independently-reproduced'))throw new Error('Reproduction evidence absent');
  await page.screenshot({path:path.join(require('node:os').tmpdir(),'enswright09-deep-report.png'),fullPage:true});
  if(errors.length)throw new Error(errors.join('\n'));
  fs.writeFileSync(path.join(root,'browser.json'),JSON.stringify({passed:true,jobs:11,filter:true,independentReproduction:true,pageErrors:errors},null,2));
  console.log('DeepTest Chromium acceptance passed');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
