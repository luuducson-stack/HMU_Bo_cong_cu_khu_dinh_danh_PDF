// Mở file hàng đợi không được ghi đè thư mục nhận kết quả của chế độ Hàng đợi bằng thư mục của phiên (ca local) cũ.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined? !classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...x){this.children.push(...x)},setAttribute(){},value:'',disabled:false,focus(){}}}
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){},alert(){}},
 document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return [...elements.values()]},createElement:element,createTextNode:t=>t},
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>({ok:true,json:async()=>({})})});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);
const review=()=>({job_id:'j1',revision:0,pages:[{page:1,reviewed:false,manual_rects:[],proposals:[]}],watermarks_removed:[]});
const dest=()=>elements.get('folderDestination').value;
(async()=>{
 // 1. Hàng đợi đã có thư mục đích (Data_Deidentified của workspace): mở file không được đổi nó thành thư mục của ca local.
 vm.runInContext("setMode('batch');$('folderDestination').value='E:/WS/Data_Deidentified'",ctx);
 vm.runInContext("acceptState({review:"+JSON.stringify(review())+",queue_id:'q1',session:{destination:'E:/ca_local/ket_qua'}})",ctx);
 assert.equal(dest(),'E:/WS/Data_Deidentified','opening a queue file must keep the queue destination');
 // 2. Quay lại chế độ local: thư mục local vẫn là của local, và thư mục hàng đợi được giữ riêng.
 vm.runInContext("queueId=null;data=null;setMode('local')",ctx);
 vm.runInContext("acceptState({review:"+JSON.stringify(review())+",session:{destination:'E:/ca_local/ket_qua'}})",ctx);
 assert.equal(dest(),'E:/ca_local/ket_qua','local case must still restore the session destination');
 vm.runInContext("setMode('batch')",ctx);
 assert.equal(dest(),'E:/WS/Data_Deidentified','queue destination must be remembered separately');
 // 3. Hàng đợi chưa có thư mục đích (vừa tải lại trang): vẫn khôi phục từ phiên như trước.
 vm.runInContext("queueId=null;data=null;folderDestinations.batch='';$('folderDestination').value=''",ctx);
 vm.runInContext("acceptState({review:"+JSON.stringify(review())+",queue_id:'q2',session:{destination:'E:/phien/xuat'}})",ctx);
 assert.equal(dest(),'E:/phien/xuat','empty queue destination is restored from the session');
 console.log('OK test_ui_queue_destination');
})().catch(e=>{console.error(e);process.exit(1)});
