const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const readline=require('node:readline');
const path=require('node:path');
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
(async()=>{
 const child=spawn(process.env.PYTHON||'python3',['-u',path.join(__dirname,'fixture.py')],{stdio:['pipe','pipe','inherit']});
 let browser;
 try{
  const lines=readline.createInterface({input:child.stdout});
  const config=JSON.parse((await once(lines,'line'))[0]);
  browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1280,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(config.url);await page.locator('#name').filter({hasText:'Browser acceptance fixture'}).waitFor();
  for(const view of ['Flame','Calls','Timings','Threads','Memory','Systems','Regions','Hooks','Events','Benchmarks','Compare','Notes']){
   await page.locator('#tabs button',{hasText:view}).click();await page.locator('#pane .panel').first().waitFor();
  }
  await page.locator('#pane textarea').fill('Browser note <safe>');await page.getByRole('button',{name:'Save note',exact:true}).click();await page.locator('.note',{hasText:'Browser note <safe>'}).waitFor();
  await page.locator('#package').fill('dev.ens.DB');await page.getByRole('button',{name:'Apply filters',exact:true}).click();
  await page.locator('#tabs button',{hasText:'Overview'}).click();
  if(await page.locator('body').evaluate(e=>e.scrollWidth>innerWidth))throw Error('Desktop horizontal overflow');
  await page.setViewportSize({width:390,height:844});await page.reload();await page.locator('#name').filter({hasText:'Browser acceptance fixture'}).waitFor();
  if(await page.locator('body').evaluate(e=>e.scrollWidth>innerWidth))throw Error('Mobile horizontal overflow');
  await page.goto(pathToFileURL(config.offline).href);await page.locator('#name').filter({hasText:'Browser acceptance fixture'}).waitFor();
  await page.locator('#tabs button',{hasText:'Flame'}).click();await page.locator('#flame').waitFor();
  if(errors.length)throw Error(errors.join('\n'));
  const result={passed:true,views:13,modes:['authenticated-loopback','offline-file'],desktop:true,mobile:true,annotation:true,console_errors:errors};
  const output=process.env.ENSWRIGHT_UI_RESULT||path.join(__dirname,'../verification/v0.6/browser.json');fs.mkdirSync(path.dirname(output),{recursive:true});fs.writeFileSync(output,JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{if(browser)await browser.close();child.stdin.end('\n');await once(child,'exit');}
})().catch(e=>{console.error(e);process.exitCode=1});
