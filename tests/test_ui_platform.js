// Run with Node's standard library: node tests/test_ui_platform.js
// The page is written for Windows; /state says which OS the server runs on and only on 'linux' the texts change
// (heading, path examples, the launcher named in the offline messages). Windows and a missing platform keep the page as it is.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','ui','review.html'),'utf8');
const staticText=(id,attr)=>html.match(new RegExp('id="'+id+'"[^>]*?'+attr+'="([^"]*)"'))?.[1];
const WINDOWS={heading:'Windows 11 Desktop Workspace',batchPaths:'E:\\HoSo\\Dot01',localPath:'E:\\HoSo\\CaBenh',folderDestination:'E:\\KetQua',launcher:'MO_CONG_CU.bat'};
const LINUX={heading:'NixOS Desktop Workspace',batchPaths:'/home/<user>/HoSo/Dot01',localPath:'/home/<user>/HoSo/CaBenh',folderDestination:'/home/<user>/KetQua',launcher:'bash mo_cong_cu.sh'};

function page(fetchStub,boot,userAgent){
 const elements=new Map();
 function element(){const classes=new Set();return {children:[],textContent:'',placeholder:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...x){this.children.push(...x)},setAttribute(){},value:'',disabled:false,focus(){}}}
 const el=id=>{if(!elements.has(id))elements.set(id,element());return elements.get(id)};
 // the placeholders the static page carries (the heading text is checked against the file below)
 for(const id of ['batchPaths','localPath','folderDestination'])el(id).placeholder=staticText(id,'placeholder');
 el('workspaceHeading').textContent=WINDOWS.heading;
 const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},...(userAgent?{navigator:{userAgent}}:{}),
  document:{getElementById:el,querySelectorAll(){return []},createElement:element,createTextNode:t=>t},
  setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:fetchStub});
 let script=require('./ui_source.js')();
 if(!boot)script=script.slice(0,script.lastIndexOf("fetch('/state')"));
 vm.runInContext(script,ctx);
 return {ctx,el,run:code=>vm.runInContext(code,ctx)};
}
const offline=async()=>{throw new TypeError('Failed to fetch')};
const seen=p=>({heading:p.el('workspaceHeading').textContent,batchPaths:p.el('batchPaths').placeholder,localPath:p.el('localPath').placeholder,folderDestination:p.el('folderDestination').placeholder});

(async()=>{
 // 0. the static page is the Windows page, byte for byte as before
 assert.equal(html.match(/<h2 id="workspaceHeading">([^<]*)<\/h2>/)[1],WINDOWS.heading);
 for(const id of ['batchPaths','localPath','folderDestination'])assert.equal(staticText(id,'placeholder'),WINDOWS[id],id+' static placeholder');

 // 1. linux: heading, the three placeholders and the offline messages read the Linux texts
 let p=page(offline);
 p.run("applyPlatform('linux')");
 assert.deepEqual(seen(p),{heading:LINUX.heading,batchPaths:LINUX.batchPaths,localPath:LINUX.localPath,folderDestination:LINUX.folderDestination});
 for(const text of [LINUX.batchPaths,LINUX.localPath,LINUX.folderDestination])assert.ok(text.startsWith('/'),'a path typed as shown must be absolute: '+text);
 await p.run('refreshBatch()');
 const linuxMessage='Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+LINUX.launcher;
 assert.equal(p.el('batchStatus').textContent,linuxMessage);
 assert.equal(p.el('offlineMessage').textContent,linuxMessage);
 assert.equal(p.el('toastContainer').children.at(-1).textContent,'Mất kết nối tới máy chủ HMU! Vui lòng bật lại '+LINUX.launcher+' để tiếp tục.');
 assert.ok(!linuxMessage.includes('.bat'));

 // 2. windows, and a missing or unknown platform (an older server): the Windows texts, untouched
 for(const given of ['windows',undefined,null,'darwin']){
  p=page(offline);
  p.run('applyPlatform('+JSON.stringify(given)+')');
  assert.deepEqual(seen(p),{heading:WINDOWS.heading,batchPaths:WINDOWS.batchPaths,localPath:WINDOWS.localPath,folderDestination:WINDOWS.folderDestination},'platform '+given);
  await p.run('refreshBatch()');
  const message='Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+WINDOWS.launcher;
  assert.equal(p.el('batchStatus').textContent,message,'platform '+given);
  assert.equal(p.el('offlineMessage').textContent,message,'platform '+given);
  assert.equal(p.el('toastContainer').children.at(-1).textContent,'Mất kết nối tới máy chủ HMU! Vui lòng bật lại MO_CONG_CU.bat để tiếp tục.','platform '+given);
 }

 // 3. the boot code passes /state.platform on: the whole script runs against a server that says it is Linux
 const state=platform=>async url=>({ok:true,json:async()=>url==='/state'?{token:'t',platform,review:null,files:[],session:{}}:{}});
 for(const [platform,want] of [['linux',LINUX],['windows',WINDOWS],[undefined,WINDOWS]]){
  p=page(state(platform),true);
  for(let i=0;i<10;i++)await new Promise(r=>setImmediate(r));
  assert.deepEqual(seen(p),{heading:want.heading,batchPaths:want.batchPaths,localPath:want.localPath,folderDestination:want.folderDestination},'boot with platform '+platform);
 }

 // 3b. /state never answered (the boot failed), so the platform is unknown: a Linux browser (not Android) picks the Linux launcher
 const UA={linux:'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36',
  windows:'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36',
  android:'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36'};
 const bootMessage=async(agent,platformGiven)=>{
  p=page(offline,true,agent);
  for(let i=0;i<10;i++)await new Promise(r=>setImmediate(r));
  if(platformGiven!==undefined)p.run('applyPlatform('+JSON.stringify(platformGiven)+')');
  await p.run('refreshBatch()');
  return [p.el('offlineMessage').textContent,p.el('batchStatus').textContent];
 };
 assert.deepEqual(await bootMessage(UA.linux),['Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+LINUX.launcher,'Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+LINUX.launcher],'unknown platform, Linux browser');
 for(const [name,agent] of [['windows',UA.windows],['android',UA.android],['no navigator',undefined]]){
  const [modal,batch]=await bootMessage(agent);
  assert.equal(modal,'Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+WINDOWS.launcher,'unknown platform, '+name);
  assert.equal(batch,modal,'unknown platform, '+name);
 }
 for(const [agent,want] of [[UA.linux,LINUX.launcher],[UA.windows,WINDOWS.launcher]]){
  p=page(url=>url==='/state'?offline():new Promise(()=>{}),true,agent); // only /state fails, the queue poll never answers
  for(let i=0;i<10;i++)await new Promise(r=>setImmediate(r));
  assert.equal(p.el('offlineMessage').textContent,'Không kết nối được máy chủ HMU. Hãy bật '+want,'the boot message itself');
 }
 // once /state has answered, it wins over the browser
 assert.equal((await bootMessage(UA.linux,'windows'))[0],'Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+WINDOWS.launcher,'server says windows');
 assert.equal((await bootMessage(UA.windows,'linux'))[0],'Mất kết nối máy chủ (Failed to fetch). Hãy bật lại '+LINUX.launcher,'server says linux');

 // 4. error text: a POSIX path to the private working copy is hidden just like the Windows one
 p=page(offline);
 const clean=(text,name,category)=>p.run('cleanErrorText('+JSON.stringify(text)+','+JSON.stringify(name)+','+JSON.stringify(category||'FILE_ERROR')+')');
 assert.equal(clean("cannot open file '/home/bs/HMU_JOBS/20261222/job1/source_private.pdf'",'phieu_1.pdf'),'cannot open file «phieu_1.pdf»');
 assert.equal(clean('Không đọc được /home/bs/Hồ sơ/job1/source_private.pending xong','phieu_1.pdf'),'Không đọc được «phieu_1.pdf» xong');
 assert.equal(clean('Đã hỏng: /tmp/x/source_private.PDF',''),'Đã hỏng: file nguồn');
 assert.equal(clean('FileDataError: không mở được "/srv/a b/source_private.pdf"','x.pdf'),'không mở được "«x.pdf»"');
 // other POSIX paths stay (the reviewer may need them), and so does a '/' that is only part of a word
 assert.equal(clean('Không ghi được /home/bs/KetQua/phieu_1.pdf','phieu_1.pdf'),'Không ghi được /home/bs/KetQua/phieu_1.pdf');
 assert.equal(clean('lỗi a/b rồi mở /home/bs/job/source_private.pdf','n.pdf'),'lỗi a/b rồi mở «n.pdf»');
 // the Windows rule is unchanged
 assert.equal(clean("cannot open 'C:\\\\Users\\\\bs\\\\HMU_JOBS\\\\j\\\\source_private.pdf'",'phieu_1.pdf'),'cannot open «phieu_1.pdf»');
 assert.equal(clean('Lỗi C:/Users/bs/j/source_private.pending','phieu_1.pdf'),'Lỗi «phieu_1.pdf»');
 // 5. the update box names the branch the server follows (nixos/port on NixOS); an older server says nothing: dev-2.0
 p=page(offline);
 const box=check=>{p.run('renderComparisonStatus('+JSON.stringify(check)+')');return p.el('updateComparisonStatus').textContent};
 assert.equal(box({update_available:true,latest_short_commit:'abc1234',branch:'nixos/port'}),'⭐ Có bản mới abc1234 trên nhánh nixos/port.');
 assert.equal(box({update_available:true,latest_short_commit:'abc1234'}),'⭐ Có bản mới abc1234 trên nhánh dev-2.0.');
 console.log('OK test_ui_platform');
})().catch(e=>{console.error(e);process.exit(1)});
