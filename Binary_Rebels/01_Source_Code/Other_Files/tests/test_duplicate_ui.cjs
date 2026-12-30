const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const s=fs.readFileSync('frontend/index.html','utf8').split('<script>',2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
let nodes={},html="";
function el(){const node={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}};let content="";
 Object.defineProperty(node,"innerHTML",{get(){return content},set(v){
  content=v;
  for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)){const [,tag,attrs,id]=m;nodes[id]=el();}
 }});
 return node;
}
const root=el();
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},window:{addEventListener(){},confirm:()=>true},navigator:{},setTimeout,clearTimeout,setInterval,clearInterval,console};
vm.createContext(ctx);vm.runInContext(s,ctx);
ctx.ticket={id:"JS-source",locality:"Demo Ward 04",complaint:"Fictional potholes",status:"Awaiting review",events:[],policy:{eligible:true,restricted:false}};
ctx.scan={run:{run_id:"DUP-test",status:"matches",decision:"Possible matches",compared:1,latency_ms:25,ticket_id:"JS-source",timestamp:"2026-12-22T06:00:00Z"},candidates:[{ticket_id:"JS-target",broad_locality:"Demo Ward 04",complaint:"<script>bad</script>",status:"Awaiting review",submitted_at:"2026-12-22 06:00:00",score:.98,semantic:.96,locality:1,temporal:1,gap_hours:.01}]};
ctx.group={group_id:"INC-demo",members:[{ticket_id:"JS-source",locality:"Demo Ward 04",status:"Awaiting review"},{ticket_id:"JS-target",locality:"Demo Ward 04",status:"Awaiting review"}],category_id:"C001",representative_id:"JS-source",review_required:false};
nodes.toast=el();
(async()=>{
 root.innerHTML=vm.runInContext('duplicatePanel(ticket,true)',ctx);
 vm.runInContext('bindDuplicate(ticket)',ctx);
 assert(nodes.scanDuplicate);
 assert(!vm.runInContext('duplicatePanel(ticket,false)',ctx).includes('scanDuplicate'));
 let confirmed=false;
 ctx.fakeAPI=async(path,method,body)=>{
  if(path.endsWith("/scan")){assert.equal(path,"/api/duplicates/tickets/JS-source/scan");assert.equal(method,"POST");return ctx.scan;}
  assert.equal(path,"/api/duplicates/tickets/JS-source/confirm");
  assert.equal(body.confirm,true);assert.equal(body.run_id,"DUP-test");assert.equal(body.candidate_id,"JS-target");
  confirmed=true;return ctx.group;
 };
 vm.runInContext('api=fakeAPI',ctx);
 await nodes.scanDuplicate.onclick();
 assert(nodes.duplicateResults.innerHTML.includes("0.980"));
 assert(nodes.duplicateResults.innerHTML.includes("&lt;script&gt;"));
 assert(!nodes.duplicateResults.innerHTML.includes("<script>"));
 ctx.window.confirm=()=>false;await nodes.confirmDuplicate0.onclick();assert(!confirmed);
 ctx.window.confirm=()=>true;await nodes.confirmDuplicate0.onclick();assert(confirmed);
 assert(nodes.duplicateResults.innerHTML.includes("INC-demo"));
 ctx.ticket.policy.restricted=true;
 assert(!vm.runInContext('duplicatePanel(ticket,true)',ctx).includes("scanDuplicate"));
 ctx.fakeAPI=async(path)=>{
  if(path.endsWith("/status"))return {runs:1,semantic_min:.8,locality_min:.75,window_days:7,combined_min:.8,review_minutes:30};
  if(path.endsWith("/alerts"))return [ctx.scan];
  if(path.endsWith("/groups"))return {groups:[ctx.group],withheld:0,message:"All tickets preserved."};
  throw Error("Unexpected endpoint: "+path);
 };
 vm.runInContext('api=fakeAPI;page="duplicates"',ctx);await vm.runInContext('renderDuplicates()',ctx);
 assert(root.innerHTML.includes("Confirmed incident groups"));
 assert(root.innerHTML.includes("JS-target"));assert(root.innerHTML.includes("Dissolve mistaken group"));
 ctx.scan.run.status="grouped";ctx.scan.run.decision="Automatically grouped at score 0.9620.";ctx.scan.candidates=[];
 const grouped=vm.runInContext("renderDuplicateResult(scan)",ctx);
 assert(grouped.includes("Automatically grouped"));assert(!grouped.includes("confirmDuplicate"));
 console.log("Duplicate UI mock checks passed: gated scan, escaped candidate, explicit confirmation, persistent group page.");
})().catch(e=>{console.error(e);process.exitCode=1});
