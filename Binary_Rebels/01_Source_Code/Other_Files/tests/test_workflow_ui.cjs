const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const s=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={};
function el(){let content="";const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}};
 Object.defineProperty(n,"innerHTML",{get:()=>content,set:v=>{content=v;for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g))nodes[m[3]]=el();}});
 return n;
}
const root=el(),ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},window:{addEventListener(){},confirm:()=>true},navigator:{},setTimeout,clearTimeout,setInterval,clearInterval,console};
vm.createContext(ctx);vm.runInContext(s,ctx);
nodes.toast=el();
ctx.ticket={id:"JS-test",status:"Awaiting review",policy:{eligible:true,restricted:false}};
ctx.run={run_id:"WF-demo-0001",ticket_id:"JS-demo",state:"completed",message:"Advisory analysis complete",execute_mock:false,queued_at:"2026-12-22T14:00:00Z",started_ns:"1000000000",ended_ns:"3000000000",steps:[
 {agent:1,status:"complete",detail:"Citizen-confirmed registration",started_ns:"1000000000",ended_ns:"1100000000"},
 {agent:2,status:"complete",detail:"Current policy approved",started_ns:"1100000000",ended_ns:"1200000000"},
 {agent:3,status:"complete",detail:"Retrieved <script>bad</script>",started_ns:"1200000000",ended_ns:"1800000000"},
 {agent:4,status:"complete",detail:"No duplicate candidates",started_ns:"1800000000",ended_ns:"2100000000"},
 {agent:5,status:"complete",detail:"Deadline evaluated",started_ns:"2100000000",ended_ns:"2800000000"},
 {agent:6,status:"waiting",detail:"Officer must authorize",started_ns:"2900000000",ended_ns:"3000000000"}],export_state:"not_sent"};
ctx.monitor={worker_enabled:true,interval_seconds:60,cycles:[{monitored:2,counts:{overdue:1,due_soon:0,high_risk:1},created:"2026-12-22",state:"ok"}],export:{enabled:false,counts:{not_sent:1}}};
ctx.ticket={id:"JS-demo",status:"Awaiting review"};
(async()=>{
 const html=vm.runInContext("workflowHtml(run)",ctx);
 assert(html.includes("Officer must authorize"));assert(html.includes("&lt;script&gt;"));assert(!html.includes("<script>"));
 assert(html.includes("100 ms"));assert(html.includes("Advisory analysis"));
 assert(vm.runInContext("workflowPanel(ticket)",ctx).includes("Run + mock resolution"));assert(vm.runInContext("workflowPanel(ticket)",ctx).includes("Enroll autonomous workflow"));
 vm.runInContext('saveCode(ticket.id,"demo-private-verification")',ctx);
 assert.equal(vm.runInContext("savedCode(ticket.id)",ctx),"demo-private-verification");
 assert(vm.runInContext("verificationPanel(ticket)",ctx).includes("Copy verification code"));
 ctx.fakeAPI=async path=>{if(path==="/api/workflows/overview")return {counts:{completed:1},runs:[ctx.run]};if(path==="/api/workflows/monitor")return ctx.monitor;throw Error(path)};
 vm.runInContext('api=fakeAPI;page="workflows"',ctx);
 await vm.runInContext("renderWorkflows()",ctx);
 assert(root.innerHTML.includes("Autonomous mock actions: Disabled"));assert(root.innerHTML.includes("Background SLA monitoring"));
 assert(root.innerHTML.includes("Langfuse observability"));
 assert(root.innerHTML.includes("Local audit only"));
 assert(root.innerHTML.includes("Officer must authorize"));
 console.log("Workflow UI mock checks passed: stages, timing, escaped metadata, verification code and monitor/export status.");
})().catch(e=>{console.error(e);process.exitCode=1});
