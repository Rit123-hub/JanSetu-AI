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
ctx.f={ticket_id:"JS-test",status:"Awaiting review",category_id:"C001",priority:"HIGH",department:"Mock Public Works",submitted_at:"2026-12-22T06:00:00+00:00",due_at:"2026-12-27T06:00:00+00:00",sla_days:5,elapsed_days:.1,remaining_hours:117.6,band:"high_risk",predicted_total_days:8.51,breach_score:.727,reason:"Threshold reached",recommendation:"Review only."};
ctx.data={monitored:1,review_excluded:1,verification_pending:0,runs:1,as_of:"2026-12-22T06:00:00+00:00",counts:{overdue:0,due_soon:0,high_risk:1,monitor:0,unscored:0},forecasts:[ctx.f],
model:{ready:true,risk_threshold:.7,evaluation:{train:346,test:87,purged:2,completed_usable:435,total_history:800,cutoff:"2026-03-27",metrics:{mae_days:3.4223,median_baseline_mae_days:3.2989,accuracy_at_0_5:.6782,majority_baseline_accuracy:.6322,roc_auc:.5778,brier_score:.2328,prevalence_baseline_brier:.2325}}}};
(async()=>{
 root.innerHTML=vm.runInContext("forecastPanel(ticket,true)",ctx);
 vm.runInContext("bindForecast(ticket)",ctx);
 ctx.fakeAPI=async(path,method)=>{assert.equal(path,"/api/predictive/tickets/JS-test/predict");assert.equal(method,"POST");return {run:{status:"predicted"},forecast:ctx.f};};
 vm.runInContext("api=fakeAPI",ctx);
 await nodes.predictSLA.onclick();
 assert(nodes.slaResult.innerHTML.includes("72.7%"));
 assert(nodes.slaResult.innerHTML.includes("8.51 days"));
 assert(nodes.slaResult.innerHTML.includes("High predicted risk"));
 ctx.ticket.policy.restricted=true;assert(!vm.runInContext("forecastPanel(ticket,true)",ctx).includes("predictSLA"));
 ctx.fakeAPI=async(path)=>{assert.equal(path,"/api/predictive/overview");return ctx.data;};
 vm.runInContext('api=fakeAPI;page="predictive"',ctx);await vm.runInContext("renderPredictive()",ctx);
 assert(root.innerHTML.includes("67.8%"));assert(root.innerHTML.includes("Median baseline: 3.30 days"));
 assert(root.innerHTML.includes("72.7%"));assert(root.innerHTML.includes("High predicted risk"));
 ctx.data.model={ready:false,risk_threshold:.7,message:"Model not trained."};
 await vm.runInContext("renderPredictive()",ctx);
 assert(root.innerHTML.includes(".\\.venv\\Scripts\\python.exe -m backend.agents.predictive_agent train"));
 console.log("Predictive UI mock checks passed: score, gate, model metrics, baseline comparison, training instructions.");
})().catch(e=>{console.error(e);process.exitCode=1});
