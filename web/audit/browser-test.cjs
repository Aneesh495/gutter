const fs=require('node:fs/promises'),assert=require('node:assert/strict'),http=require('node:http'),path=require('node:path'),crypto=require('node:crypto');
const {chromium}=require('playwright');
async function main(){
 let base=process.argv[2],server;const rev=process.argv[3];
 if(!base.startsWith('https://')){
  const root=path.resolve(base),types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.json':'application/json'};
  const files={'/':'index.html','/index.html':'index.html','/app.js':'app.js','/style.css':'style.css','/evidence.json':'evidence.json'};
  server=http.createServer(async(req,res)=>{const name=files[new URL(req.url,'http://localhost').pathname];if(!name){res.writeHead(404).end();return;}try{const b=await fs.readFile(path.join(root,name));res.writeHead(200,{'content-type':types[path.extname(name)]});res.end(b);}catch{res.writeHead(404).end();}});
  await new Promise(r=>server.listen(0,'127.0.0.1',r));base='http://127.0.0.1:'+server.address().port+'/';
 }
 const browser=await chromium.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:720},acceptDownloads:true}),errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>requests.push(r.url()));
  await page.goto(base);await page.waitForFunction(v=>document.body.dataset.revision===v,rev,{timeout:45000});
  const get=id=>page.locator('#'+id);
  assert.equal(await get('gate').innerText(),'Fail');
  assert.match(await get('detail').innerText(),/sync-clock/);
  assert.match(await get('current').locator('.highlight').innerText(),/xref linkend="sync-clock"/);
  await get('filter').selectOption('resolved');assert.match(await get('findings').innerText(),/No findings/);
  await get('case').selectOption('restore');assert.equal(await get('gate').innerText(),'Pass');assert.match(await get('baseline').locator('.highlight').innerText(),/xref/);assert.equal(await get('current').locator('.highlight').count(),0);
  await get('case').selectOption('corpus');assert.equal(await get('gate').innerText(),'Fail');assert.equal(await get('document').inputValue(),'intro.xml');assert.match(await get('same').innerText(),/byte-identical/);
  assert.match(await get('current').locator('.highlight').innerText(),/sync-clock/);
  await get('document').selectOption('chapters/setup.xml');assert.match(await get('current').innerText(),/clock-sync/);assert.match(await get('baseline').innerText(),/sync-clock/);
  const event=page.waitForEvent('download');await get('download').click();const raw=await fs.readFile(await (await event).path(),'utf8');const data=JSON.parse(raw);assert.ok(data.documents.some(d=>d.path==='intro.xml'&&d.report.introduced.some(f=>f.target==='sync-clock')));
  const event2=page.waitForEvent('download');await get('evidence').click();const info=JSON.parse(await fs.readFile(await (await event2).path(),'utf8'));assert.equal(info.revision,rev);assert.equal(crypto.createHash('sha256').update(raw).digest('hex'),info.result.sha256);
  await page.setViewportSize({width:390,height:844});await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth);
  assert.deepEqual(errors,[]);assert.ok(requests.every(url=>url.startsWith(base)||url.startsWith('blob:')));
  console.log('Actual native SaxonC forward/reverse and cross-file findings: source-line selection, byte-identical source, target rename, raw export hash and mobile verified.');
 }finally{await browser.close();if(server)await new Promise(r=>server.close(r));}
}
main().catch(e=>{console.error(e);process.exit(1);});
