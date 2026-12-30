const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={},storage=new Map();
function el(){
 let html="";
 const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},querySelectorAll(){return []},querySelector(){return null}};
 Object.defineProperty(n,"innerHTML",{get:()=>html,set:v=>{html=v;for(const m of v.matchAll(/\bid="([^"]+)"/g))nodes[m[1]]=el()}});
 return n;
}
const root=el();nodes.crumb=el();nodes.toast=el();
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 window:{addEventListener(){},scrollTo(){}},navigator:{onLine:true},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
const ticket="JS-demo";
const responsibility={level:"Supervisor",owner:"Water Supply — Supervisor (demo)",submitted_at:"2026-12-20T08:00:00+00:00",
 original_due_at:"2026-12-21T08:00:00+00:00",policy_due_at:"2026-12-21T08:00:00+00:00",due_at:"2026-12-22T08:00:00+00:00",
 clock:"2026-12-21T08:00:00+00:00",simulated_clock:true,human_attention:false,paused:false};
const detail={ticket_id:ticket,status:"Reopened",responsibility,deadline_revision:1,
 timeline:[{kind:"citizen_dispute",created_at:"2026-12-21T08:00:00+00:00",reason:"Demo <script>alert(1)</script>",from_owner:"Duty officer",to_owner:responsibility.owner,previous_due_at:responsibility.original_due_at,next_due_at:responsibility.due_at,policy_version:"V4",notify_owner:responsibility.owner}],
 case_history:[{actor:"Citizen",created:"2026-12-20 08:00:00",note:"Complaint submitted"}],evidence:[{id:"EV-OLD",created_at:"2026-12-20T09:00:00+00:00",review_state:"approved"}]};
const overview={items:[{ticket_id:ticket,status:"Reopened",...responsibility}],notifications:[{seq:1,ticket,notify_owner:responsibility.owner,kind:"citizen_dispute",created_at:responsibility.clock,acknowledged_at:null}],unread:1};
let seen=[];
ctx.fakeAPI=async(path,method,body)=>{
 seen.push({path,method,body});
 if(path==="/api/accountability")return overview;
 if(path==="/api/accountability/tickets/"+ticket)return detail;
 if(path==="/api/accountability/demo/"+ticket+"/advance")return detail;
 if(path==="/api/accountability/demo")return {...detail,verification_code:"demo-private-token"};
 if(path==="/api/tickets/"+ticket)return {id:ticket,locality:"Demo Ward",complaint:"Fictional issue",status:"Awaiting confirmation",resolution_anchor:71,events:[],responsibility};
 throw Error("Unexpected API "+path);
};
(async()=>{
 run("api=fakeAPI;refreshRole=async()=>true;clearVoice=()=>{};accountabilityTicket='JS-demo';page='accountability'");
 assert(run('adminPages.has("accountability")'));
 await run('renderAccountability()');
 assert(root.innerHTML.includes("Complete case and escalation timeline"));
 assert(root.innerHTML.includes("Owner notification inbox"));
 assert(root.innerHTML.includes("Supervisor"));
 assert(root.innerHTML.includes("Advance past current deadline"));
 assert(root.innerHTML.includes("Previous deadline"));
 assert(root.innerHTML.includes("Retained field evidence"));
 assert(!root.innerHTML.includes("<script>alert(1)</script>"));
 await nodes.advanceEscalation.onclick();
 const advance=seen.find(x=>x.path.endsWith("/advance"));
 assert.equal(advance.body.deadline_revision,1);
 await nodes.newEscalationDemo.onclick();
 assert.equal(storage.get("jansetu-verify-"+ticket),"demo-private-token");
 assert(!root.innerHTML.includes("demo-private-token"));
 ctx.caseFixture={id:ticket,locality:"Demo",complaint:"Fictional",status:"Awaiting confirmation",policy:null,events:[],resolution_anchor:71,responsibility};
 const citizen=run('detail(caseFixture,"citizen")');
 assert(citizen.includes("Still unresolved")&&citizen.includes("disputeNote"));
 assert(citizen.includes("Case accountability"));
 assert(!citizen.includes("advanceEscalation"));
 assert(source.includes("resolution_anchor:ticket.resolution_anchor"));
 detail.responsibility={...responsibility,level:"Senior officer",human_attention:true};
 await run("renderAccountability()");
 assert(root.innerHTML.includes("Human intervention required"));
 assert(/id="advanceEscalation" disabled/.test(root.innerHTML));
 console.log("Accountability UI checks passed: responsibility, timeline, simulated clock revision, notification inbox, dispute form, retained evidence and escaping.");
})().catch(e=>{console.error(e);process.exitCode=1});
