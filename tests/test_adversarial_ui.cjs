const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("frontend/index.html","utf8");
const script=html.split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={};
function el(){
 let markup="";
 const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}};
 Object.defineProperty(n,"innerHTML",{get:()=>markup,set:v=>{markup=v;for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g))nodes[m[3]]=el();}});
 return n;
}
const root=el(),ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},window:{addEventListener(){},confirm:()=>true},navigator:{},setTimeout,clearTimeout,setInterval,clearInterval,console};
vm.createContext(ctx);vm.runInContext(script,ctx);
ctx.fakeAPI=async path=>{
 assert.equal(path,"/api/security/overview");
 return {counts:{privilege_request:1,private_details_masked:1,officer_auth_required:1},
 recent:[{source:"citizen_report",reason:"privilege_request",occurrences:1,created:"2026-12-30 <script>"}]};
};
ctx.mockResult={run:{status:"no_match",quarantined_records:2,decision:"Withheld",brief_status:"not_requested"},evidence:[]};
(async()=>{
 assert(html.includes('data-page="security"'));
 assert(vm.runInContext('adminPages.has("security")',ctx));
 const notice=vm.runInContext('safetyNotice({instructions_blocked:true,private_details_masked:true})',ctx);
 assert(notice.includes("Instructions blocked"));assert(notice.includes("Permissions and case status are unchanged"));assert(notice.includes("private details were masked"));
 assert.equal(vm.runInContext('safetyNotice({instructions_blocked:false})',ctx),"");
 const memory=vm.runInContext("renderMemoryResults(mockResult)",ctx);
 assert(memory.includes("Untrusted history withheld"));assert(memory.includes("2 suspicious record(s)"));
 const masked=vm.runInContext('privateChatText("Name: Example Person, phone 9999999999, x@example.com")',ctx);
 for(const secret of ["Example Person","9999999999","x@example.com"])assert(!masked.includes(secret));
 vm.runInContext('api=fakeAPI;page="security"',ctx);
 await vm.runInContext("renderSecurity()",ctx);
 assert(root.innerHTML.includes("Security audit"));assert(root.innerHTML.includes("Unauthorized privilege request"));
 assert(root.innerHTML.includes("Metadata only"));assert(root.innerHTML.includes("&lt;script&gt;"));assert(!root.innerHTML.includes("<script>"));
 console.log("Adversarial UI checks passed: case warning, quarantine, private display masking, authenticated security navigation and escaped audit.");
})().catch(err=>{console.error(err);process.exitCode=1});
