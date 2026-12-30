const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("frontend/index.html","utf8"),source=html.split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={},storage=new Map(),calls=[];
function element(){
 let markup="";const n={hidden:false,textContent:"",value:"",classList:{toggle(){}},style:{},focus(){},querySelectorAll:()=>[],querySelector:()=>null};
 Object.defineProperty(n,"innerHTML",{get:()=>markup,set:v=>{markup=v;for(const m of v.matchAll(/\bid="([^"]+)"/g))nodes[m[1]]=element()}});
 return n;
}
const root=element();
for(const id of ["workspaceShell","workspaceSidebar","citizenNav","officerNav","officerDocs","entryBrand","workspaceCrumb","roleButton","workspaceLabel","crumb","toast"])nodes[id]=element();
let user=null,officer=false;
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 navigator:{onLine:true},window:{scrollTo(){},addEventListener(){}},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console,
 fetch:async(path,opts)=>{
  calls.push({path,opts});let data={},status=200,ok=true;
  if(path==="/api/auth/status")data={authenticated:officer,configured:true};
  else if(path==="/api/auth/logout")officer=false;
  else if(path==="/api/citizen/auth/status")data={authenticated:!!user,account:user};
  else if(path==="/api/citizen/auth/register"||path==="/api/citizen/auth/login"){
   const body=JSON.parse(opts.body);user={id:"CIT-"+body.username,username:body.username,full_name:body.full_name||body.username,role:"citizen"};officer=false;data={authenticated:true,account:user};
  }else if(path==="/api/citizen/auth/logout"){
   if(opts.headers["X-JanSetu-Citizen"]!==user.id){status=401;ok=false;data={detail:"Citizen session changed"}}else{user=null;data={authenticated:false}}
  }else if(path==="/api/citizen/tickets"){
   assert.equal(opts.credentials,"same-origin");
   if(!user||opts.headers["X-JanSetu-Citizen"]!==user.id){status=401;ok=false;data={detail:"Citizen session changed"}}
   else data=[{id:"JS-"+user.username,status:"Awaiting review",locality:"Demo ward"}];
  }else throw Error("unexpected "+path);
  return {ok,status,json:async()=>data};
 }};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
(async()=>{
 run('clearVoice=()=>{};loadChat=async()=>{root.innerHTML="Saved report"}');
 storage.set("jansetu-case-ids",'["JS-legacy"]');
 await run('navigate("welcome")');await nodes.chooseCitizen.onclick();
 assert(root.innerHTML.includes("Citizen sign in"));assert(nodes.workspaceSidebar.hidden);
 await nodes.accountToggle.onclick();assert(root.innerHTML.includes("Create a citizen account"));
 nodes.accountName.value="<b>Alice</b>";nodes.accountUsername.value="alice";nodes.accountEmail.value="alice@example.test";
 nodes.accountPassword.value="test-password-123";nodes.accountConfirm.value="not-same";
 await nodes.citizenAuthForm.onsubmit({preventDefault(){}});assert(nodes.citizenAuthStatus.textContent.includes("do not match"));
 nodes.accountConfirm.value="test-password-123";
 await nodes.citizenAuthForm.onsubmit({preventDefault(){}});
 assert(root.innerHTML.includes("Welcome, &lt;b&gt;Alice&lt;/b&gt;"));assert(root.innerHTML.includes("My grievances"));assert(!root.innerHTML.includes("JS-legacy"));
 assert.equal(nodes.roleButton.textContent,"Citizen · Sign out");assert(nodes.officerNav.hidden);assert(!nodes.citizenNav.hidden);
 assert.equal(calls.find(x=>x.path==="/api/citizen/tickets").opts.headers["X-JanSetu-Citizen"],"CIT-alice");
 run('writeLocal(DRAFT_STORAGE,{version:1,owner:"alice"});saveCode("JS-alice","test-secret");remember("JS-alice")');
 assert(storage.has("jansetu-draft-v1-CIT-alice"));assert(!storage.has("jansetu-draft-v1"));
 assert(run('verificationPanel({id:"JS-alice",account_owned:true})').includes("Account verified grievance"));
 await run('toggleRole()');assert.equal(user,null);assert.equal(run("citizenAccount"),null);assert(storage.has("jansetu-draft-v1-CIT-alice"));
 await nodes.chooseCitizen.onclick();nodes.accountUsername.value="bob";nodes.accountPassword.value="test-password-123";
 await nodes.citizenAuthForm.onsubmit({preventDefault(){}});
 assert(root.innerHTML.includes("Welcome, bob"));assert(!root.innerHTML.includes("JS-alice"));
 assert.equal(run('readLocal(DRAFT_STORAGE)'),null);assert.equal(run('savedCode("JS-alice")'),"");
 assert(!run('saved().includes("JS-legacy")'));
 // Switching accounts in another tab must not let a stale page send requests as that account.
 user={id:"CIT-alice",username:"alice",full_name:"Alice",role:"citizen"};
 await assert.rejects(run('api("/api/citizen/tickets")'),/Citizen session changed/);
 await run('toggleRole()'); // server would reject mismatched logout; fake must simulate that.
 assert(storage.has("jansetu-case-ids"));assert(!root.innerHTML.includes("Welcome, bob"));
 console.log("Citizen accounts UI passed: registration, password confirmation, personalized account list, safe rendering, scoped drafts, session header and sign-out.");
})().catch(e=>{console.error(e);process.exitCode=1});
