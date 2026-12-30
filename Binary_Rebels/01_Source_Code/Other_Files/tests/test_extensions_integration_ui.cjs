const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={},hotNav={},badge={};
function el(){
 let html="";
 const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},querySelectorAll(){return []},querySelector(){return null}};
 Object.defineProperty(n,"innerHTML",{get:()=>html,set:v=>{html=v;for(const m of v.matchAll(/\bid="([^"]+)"/g))nodes[m[1]]=el()}});
 return n;
}
const root=el();nodes.crumb=el();nodes.toast=el();
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,
 querySelectorAll:()=>[],querySelector:s=>s.includes(".hotcount")?badge:hotNav},
 localStorage:{getItem:()=>null,setItem(){},removeItem(){}},
 window:{addEventListener(){},scrollTo(){}},navigator:{onLine:true},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console,
 fetch:async()=>({ok:false})};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
const incident={key:"demo",signature:"abc",area:"Demo Temple Street",title:"Repeated leakage",recurring:true,confidence:"Medium",why:"Two incidents",report_count:2,incident_count:2,uncertainty:["Location uncertain"],proposal:{department:"Water Supply",action:"Inspect pipe",inspect_by:"2027-01-03"},incidents:[{first:"2026-08-01",last:"2026-08-01",cases:[{id:"A",date:"2026-08-01",locality:"Demo Temple Street",family:"water",source:"live"}]},{first:"2026-12-01",last:"2026-12-01",cases:[{id:"B",date:"2026-12-01",locality:"Demo Temple Street",family:"water",source:"live"}]}]};
incident.classification="recurring";
incident.return_evidence=[{earlier_id:"A",confirmed_on:"2026-08-04",later_id:"B",reported_on:"2026-12-01",family:"water"}];
incident.incidents[0].cases[0].confirmed_repair="2026-08-04";
incident.incidents[0].cases[0].repair_status="citizen_confirmed";
const persistent={...incident,key:"pending",area:"Demo Market Lane",title:"Possible persistent or unverified repeat problem",
 classification:"persistent_or_unverified",recurring:false,return_evidence:[],proposal:undefined,
 incidents:[{first:"2026-08-01",last:"2026-08-01",cases:[{id:"C",date:"2026-08-01",locality:"Demo Market Lane",family:"water",source:"live",reported_repair:"2026-08-04",repair_status:"awaiting_confirmation"}]},incident.incidents[1]]};
ctx.hotData={hotspots:[incident],not_recurring:[persistent],too_broad:0,pending:1};
ctx.fakeAPI=async(path,method)=>{
 if(path==="/api/tasks/alerts")return [];
 if(path==="/api/tasks/departments")return ["Water Supply"];
 if(path==="/api/tasks/board")return [{id:"JS-test",locality:"Demo Ward",complaint:"Demo pipe",departments:["Water Supply","Public Works"],remaining:2}];
 if(path==="/api/hotspots")return ctx.hotData;
 if(path==="/api/tickets/JS-test/department-tasks")return {tasks:[{title:"Repair pipe",department:"Water Supply",deadline:"2027-01-01",waiting_on:[],state:"can_start"}]};
 throw Error("Unexpected API "+path);
};
(async()=>{
 run("api=fakeAPI;refreshRole=async()=>true;clearVoice=()=>{}");
 assert(run('["tasks","hotspots","followups"].every(p=>adminPages.has(p))'));
 assert(run("labels.followups")==="Citizen follow-up");
 await run('page="tasks";renderTasks()');
 assert(root.innerHTML.includes("Complaints needing several departments"));
 assert(root.innerHTML.includes("Create burst pipe demo"));
 nodes.citizenTasks=el();
 await run('bindCitizenTasks({id:"JS-test"})');
 assert(nodes.citizenTasks.innerHTML.includes("Repair pipe"));
 // Preserve the separate main-branch hotspot module and its route wrapper.
 vm.runInContext(fs.readFileSync("frontend/hotspots.js","utf8"),ctx);
 await run('navigate("hotspots")');
 assert(root.innerHTML.includes("Recurring hotspots"));
 assert(root.innerHTML.includes("Proposed preventive inspection"));
 assert(root.innerHTML.includes("Cited cases"));
 assert(root.innerHTML.includes("Return after confirmed closure"));
 assert(root.innerHTML.includes("Citizen confirmed · 2026-08-04"));
 assert(root.innerHTML.includes("Repair unverified"));
 assert(root.innerHTML.includes("Officer reported; awaiting citizen"));
 assert(root.innerHTML.includes("Recurrence is not established."));
 assert.equal((root.innerHTML.match(/Approve inspection/g)||[]).length,1);
 ctx.hotData={hotspots:[],not_recurring:[persistent],too_broad:0,pending:0};
 await run('navigate("hotspots")');
 assert(!root.innerHTML.includes("Approve inspection"));
 assert(root.innerHTML.includes("Persistent or unverified"));
 assert(run('notificationPanel({id:"JS-test",policy:{}},false)').includes("Manage reminders"));
 console.log("Merged UI checks passed: department task board, citizen task view, recurring hotspots, reminder preferences.");
})().catch(e=>{console.error(e);process.exitCode=1});
