const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={},calls=[];
function el(){let html="";const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){}};
 Object.defineProperty(n,"innerHTML",{get:()=>html,set:v=>{html=v;for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g))nodes[m[3]]=el()}});
 return n;
}
const root=el();nodes.toast=el();
let active="V4",revision=3,available=["V1","V2","V3","V4"],allow=false,fail=false;
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},window:{confirm:()=>allow,addEventListener(){}},navigator:{},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console,
 fakeAPI:async(path,method,body)=>{
  if(path==="/api/datasets/status")return {loaded:true,categories:{V1:30,V2:40,V3:50,V4:60}[active],departments:28,historical_cases:800,message:"Synthetic"};
  if(path==="/api/policy/status")return {confidence_threshold:.85};
  if(path==="/api/categories")return [];
  if(path==="/api/policy/updates")return {active_version:active,revision,available_versions:available,open_cases:{},log:[{version:active,outcome:"switched",created:"2026-12-30",message:"safe <script>"}]};
  if(path==="/api/policy/switch"){
   calls.push({method,body});
   assert.equal(method,"POST");assert.equal(body.expected_version,active);assert.equal(body.expected_revision,revision);assert.equal(body.confirm,true);
   if(fail)throw Error("Active policy changed. Refresh and confirm again.");
   active=body.version;revision++;return {active_version:active,outcome:"switched",updated_cases:4};
  }
  throw Error(path);
 }};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
(async()=>{
 run('api=fakeAPI;page="policy"');
 await run("renderPolicy()");
 assert(root.innerHTML.includes("Active V4"));assert(root.innerHTML.includes("Switch active policy"));
 assert(root.innerHTML.includes("V1 — Original master"));assert(root.innerHTML.includes("Invalid V3"));
 assert.equal(nodes.switchPolicyVersion.value,"V4");assert(nodes.switchPolicy.disabled);
 nodes.switchPolicyVersion.value="V1";nodes.switchPolicyVersion.onchange();assert(!nodes.switchPolicy.disabled);
 await nodes.switchPolicy.onclick();assert.equal(calls.length,0);
 allow=true;await nodes.switchPolicy.onclick();assert.equal(calls.length,1);assert(root.innerHTML.includes("Active V1"));
 assert(root.innerHTML.includes("safe &lt;script&gt;"));assert(!root.innerHTML.includes("safe <script>"));
 nodes.switchPolicyVersion.value="V3";nodes.switchPolicyVersion.onchange();fail=true;
 await nodes.switchPolicy.onclick();assert.equal(calls.length,2);assert(root.innerHTML.includes("Active V1"));
 assert(nodes.toast.textContent.includes("Active policy changed"));
 available=["V1","V2"];active="V1";await run("renderPolicy()");
 assert(root.innerHTML.includes("V4 — Escalation windows (not imported)"));
 nodes.switchPolicyVersion.value="V4";nodes.switchPolicyVersion.onchange();assert(nodes.switchPolicy.disabled);
 await nodes.switchPolicy.onclick();assert.equal(calls.length,2);
 console.log("Policy switch UI passed: choices, confirmation, revision binding, stale rejection, unavailable snapshots and escaped history.");
})().catch(e=>{console.error(e);process.exitCode=1});
