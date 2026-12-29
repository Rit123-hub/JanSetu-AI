const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const s=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={};
function el(){let html="";const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}};
 Object.defineProperty(n,"innerHTML",{get:()=>html,set:v=>{html=v;for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g))nodes[m[3]]=el();}});
 return n;
}
const root=el(),ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},window:{addEventListener(){},confirm:()=>true},navigator:{},setTimeout,clearTimeout,setInterval,clearInterval,console};
vm.createContext(ctx);vm.runInContext(s,ctx);
nodes.toast=el();
ctx.fakeAPI=async path=>{
 if(path==="/api/datasets/status")return {loaded:true,categories:40,departments:28,historical_cases:800,message:"Synthetic"};
 if(path==="/api/policy/status")return {confidence_threshold:.85};
 if(path==="/api/policy/updates")return {active_version:"V2",open_cases:{missing_details:1,human_review:1,overdue:1},log:[{version:"V3",outcome:"rejected",message:"row <script> invalid",created:"2026-12-29T10:00:00Z"}]};
 if(path==="/api/categories")return [];
 throw Error(path)
};
ctx.ticket={id:"JS-test",status:"Awaiting review",policy:{policy_version:"V4",category:{responsible_department:"Road Inspection Cell"},restricted:false,due_at:"2026-12-27T09:00:00+00:00",evidence_mode:"before_after",escalation_hours:[12,6],missing_fields:[{field_id:"landmark",prompt:"Nearest public landmark",type:"text",constraint:""},{field_id:"access_blocked",prompt:"Is access blocked?",type:"boolean",constraint:""}]}};
(async()=>{
 vm.runInContext('api=fakeAPI;page="policy"',ctx);
 await vm.runInContext("renderPolicy()",ctx);
 assert(root.innerHTML.includes("Active V2"));assert(root.innerHTML.includes("Invalid V3"));assert(root.innerHTML.includes("Overdue open cases"));
 assert(root.innerHTML.includes("&lt;script&gt;"));assert(!root.innerHTML.includes("<script>"));
 const markup=vm.runInContext("livePolicyPanel(ticket,false)",ctx);
 assert(markup.includes("Road Inspection Cell"));assert(markup.includes("Before and after photos"));
 assert(markup.includes("Nearest public landmark"));assert(markup.includes("Is access blocked?"));assert(markup.includes("Private verification code"));
 ctx.ticket.policy.restricted=true;
 assert.equal(vm.runInContext("livePolicyPanel(ticket,false)",ctx),"");
 console.log("Live policy UI checks passed: version history, invalid update, effective owner/deadline, missing fields and protected view.");
})().catch(err=>{console.error(err);process.exitCode=1});
