const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("frontend/index.html","utf8"),source=html.split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const nodes={},storage=new Map(),requests=[];
function element(){let markup="";const n={hidden:false,textContent:"",value:"",classList:{toggle(){}},style:{},focus(){},querySelectorAll:()=>[],querySelector:()=>null};
 Object.defineProperty(n,"innerHTML",{get:()=>markup,set:v=>{markup=v;for(const m of v.matchAll(/\bid="([^"]+)"/g))nodes[m[1]]=element()}});
 return n;
}
const root=element();
for(const id of ["workspaceShell","workspaceSidebar","citizenNav","officerNav","officerDocs","entryBrand","workspaceCrumb","roleButton","workspaceLabel","crumb","toast"])nodes[id]=element();
let authenticated=false,officerViews=0;
const ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},
 localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 navigator:{onLine:true},window:{scrollTo(){},addEventListener(){}},setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console,
 fetch:async(path,opts)=>{requests.push({path,opts});let data={},ok=true,status=200;
  if(path==="/api/auth/status")data={authenticated,configured:true};
  else if(path==="/api/citizen/auth/status")data={authenticated:false,account:null};
  else if(path==="/api/auth/login"){if(JSON.parse(opts.body).password==="demo-password"){authenticated=true;data={authenticated:true}}else{ok=false;status=401;data={detail:"Incorrect officer password."}}}
  else if(path==="/api/auth/logout"){authenticated=false;data={authenticated:false}}
  else if(path==="/api/overview"){assert(authenticated);assert.equal(opts.credentials,"same-origin");officerViews++;data={}}
  else if(path==="/api/tickets/JS-test"){assert.equal(opts.credentials,"omit");data={id:"JS-test",events:[]}}
  else if(path==="/api/intake/status"){assert.equal(opts.credentials,"omit");data={configured:false}}
  else throw Error(path);
  return {ok,status,json:async()=>data};
 }};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
run('clearVoice=()=>{};renderOfficer=async()=>{await api("/api/overview");root.innerHTML="Officer dashboard"};renderHome=async()=>{root.innerHTML="Citizen overview"};renderTrack=async()=>{root.innerHTML="Citizen tracking"};loadChat=async()=>{root.innerHTML="Offline or online report form"}');
(async()=>{
 assert(html.includes('id="workspaceSidebar" hidden')&&html.includes('navigate("welcome");'));
 await run('navigate("welcome")');
 assert(nodes.workspaceSidebar.hidden&&nodes.citizenNav.hidden&&nodes.officerNav.hidden);
 assert(root.innerHTML.includes("Continue as Citizen")&&root.innerHTML.includes("Officer sign in"));
 assert.equal(requests.length,0);
 await nodes.chooseOfficer.onclick();
 assert(root.innerHTML.includes("Officer access"));assert(nodes.workspaceSidebar.hidden&&nodes.officerNav.hidden);assert.equal(officerViews,0);
 nodes.officerPassword.value="wrong";await nodes.officerLogin.onsubmit({preventDefault(){}}); // handler schedules clickTask
 await new Promise(setImmediate);
 assert(nodes.loginStatus.textContent.includes("Incorrect officer password"));assert.equal(officerViews,0);
 nodes.officerPassword.value="demo-password";nodes.officerLogin.onsubmit({preventDefault(){}});await new Promise(setImmediate);
 assert.equal(officerViews,1);assert(!nodes.workspaceSidebar.hidden&&!nodes.officerNav.hidden&&nodes.citizenNav.hidden);
 assert.equal(nodes.roleButton.textContent,"Officer · Sign out");
 // Entry page after a reload may have a cookie, but choosing citizen must revoke it.
 await run('navigate("welcome")');assert(authenticated);
 storage.set("jansetu-case-ids",'["JS-test"]');storage.set("jansetu-verify-JS-test","private-test-code");
 await nodes.chooseCitizen.onclick();await nodes.guestAccess.onclick();
 assert(!authenticated);assert(!nodes.citizenNav.hidden&&nodes.officerNav.hidden);assert.equal(nodes.roleButton.textContent,"Switch workspace");
 assert.equal(storage.get("jansetu-verify-JS-test"),"private-test-code");
 // Even if another tab signs in, citizen calls omit the officer cookie.
 authenticated=true;await run('api("/api/tickets/JS-test")');
 assert.equal(requests.at(-1).opts.credentials,"omit");
 await run('toggleRole()');assert(nodes.workspaceSidebar.hidden&&root.innerHTML.includes("Continue as Citizen"));
 await nodes.chooseOfficer.onclick();assert(!nodes.officerNav.hidden);
 await run('navigate("track","JS-test")');assert(!authenticated);assert(nodes.officerNav.hidden&&!nodes.citizenNav.hidden);assert.equal(run("currentTicket.id"),"JS-test");
 await run('navigate("welcome")');
 // Offline entry still works with no server or officer-only call.
 ctx.navigator.onLine=false;await nodes.chooseCitizen.onclick();await nodes.guestAccess.onclick();assert(!nodes.citizenNav.hidden&&nodes.officerNav.hidden);
 assert.equal(run("citizenSessionReady"),false);
 ctx.navigator.onLine=true;await run('api("/api/intake/status")');assert.equal(run("citizenSessionReady"),true);
 await run('navigate("welcome")');await nodes.chooseOfficer.onclick();
 assert(nodes.officerNav.hidden);assert(root.innerHTML.includes("Officer access"));
 console.log("Role portal UI checks passed: entry, authentication, separate navigation, sign-out, anonymous citizen API requests, saved verification, demo tracking and offline access.");
})().catch(e=>{console.error(e);process.exitCode=1});
