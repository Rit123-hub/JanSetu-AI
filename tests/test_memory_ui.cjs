const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const s=fs.readFileSync('frontend/index.html','utf8').split('<script>',2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={};let html='';
function el(){return {value:'',checked:false,disabled:false,isConnected:true,textContent:'',style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}}}
const root=el();
Object.defineProperty(root,'innerHTML',{set(value){
 html=value;for(const id of Object.keys(nodes))delete nodes[id];
 for(const m of value.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)){
  const [,tag,attrs,id]=m;const n=nodes[id]=el();n.disabled=/(?:^|\s)disabled(?:\s|$)/.test(attrs);n.value=attrs.match(/\bvalue="([^"]*)"/)?.[1]||'';
  if(tag==='textarea')n.value=value.slice(m.index+m[0].length).split('</textarea>')[0];
 }
 nodes.toast=el();
}});
const ctx={document:{getElementById:id=>id==='main'?root:nodes[id]||null},window:{addEventListener(){},confirm:()=>true},navigator:{},setTimeout,clearTimeout,setInterval,clearInterval,console};
vm.createContext(ctx);vm.runInContext(s,ctx);
vm.runInContext('page="chat";intakeMode="gemini";consent=true;intakeStatus={configured:true,model:"test"};chat.draft={complaint:"Fictional streetlight",locality:"Demo ward",category_hint:"Streetlight",review:"Manual review required",missing_fields:[]};chat.ready=true;renderChat()',ctx);
assert(html.includes('id="policyConsent"'));assert(html.includes('Voice input'));assert(nodes.confirmDraft);
ctx.ticket={id:'JS-test',locality:'Demo ward',complaint:'Fictional streetlight',status:'Awaiting review',events:[],policy:{restricted:false,eligible:true,decision:'Eligible for automated workflow',reasoning:'Master routine.',actor:'AI_SYSTEM',rule_codes:['MASTER_ROUTINE_ELIGIBLE'],confidence:.96,category:{category_id:'C009',category:'Demo',subcategory:'Streetlight',sensitive:false,identity_hiding:false,auto_resolution_allowed:true,sla_days:5,default_priority:'MEDIUM',responsible_department:'Mock'}}};
ctx.result={run:{status:'success',decision:'Historical evidence only',search_engine:'FAISS IndexFlatIP',latency_ms:100,run_id:'MEM-test',brief_status:'generated'},evidence:[{grievance_id:'GRV-00001',status:'Resolved',similarity:.91,category_id:'C009',complaint:'<script>alert(1)</script>',resolution:'Recorded demo repair',resolution_actor:'AI_SYSTEM_DEMO',resolution_days:2,citizen_feedback:'Satisfied'}],brief:{summary:'Recorded repair.',citations:['GRV-00001']}};
(async()=>{
 vm.runInContext('root.innerHTML=detail(ticket,"officer");bindMemory(ticket)',ctx);
 assert(nodes.retrieveMemory);assert(nodes.memoryBriefConsent);
 let called=false;ctx.fakeAPI=async(path,method,body)=>{
  called=true;assert.equal(path,'/api/memory/tickets/JS-test');assert.equal(method,'POST');assert.equal(body.generate_brief,true);return ctx.result;
 };
 vm.runInContext('api=fakeAPI',ctx);
 nodes.memoryBriefConsent.checked=true;await nodes.retrieveMemory.onclick();
 assert(called);assert(nodes.memoryResults.innerHTML.includes('GRV-00001'));
 assert(nodes.memoryResults.innerHTML.includes('&lt;script&gt;'));
 assert(!nodes.memoryResults.innerHTML.includes('<script>'));
 assert(nodes.memoryResults.innerHTML.includes('Cosine similarity: 0.910'));
 ctx.ticket.policy.restricted=true;ctx.ticket.policy.eligible=false;
 assert(!vm.runInContext('detail(ticket,"officer")',ctx).includes('id="retrieveMemory"'));
 ctx.fakeAPI=async()=>({ready:false,indexed:0,total:800,excluded:127,dimension:384,model:'test',search_engine:'NumPy exact cosine',threshold:.75,top_k:5,message:'Build required'});
 vm.runInContext('page="memory";api=fakeAPI',ctx);
 await vm.runInContext('renderMemory()',ctx);
 assert(html.includes('.\\.venv\\Scripts\\python.exe -m backend.agents.memory_agent build'));
 console.log('Mock UI checks passed: consent, retrieval binding, escaped evidence, restricted gate, setup view.');
})().catch(err=>{console.error(err);process.exitCode=1});
