const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict"),crypto=require("node:crypto").webcrypto;
const source=fs.readFileSync("frontend/index.html","utf8").split("<script>",2)[1].split('document.querySelectorAll("[data-page]").forEach(btn=>btn.onclick=')[0];
const store=new Map(),nodes={};
function el(){let html="";const n={value:"",checked:false,disabled:false,isConnected:true,textContent:"",style:{},classList:{toggle(){}},focus(){},pause(){},removeAttribute(){}};
 Object.defineProperty(n,"innerHTML",{get:()=>html,set:v=>{html=v;for(const m of v.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g))nodes[m[3]]=el();}});
 return n;
}
const root=el(),ctx={document:{getElementById:id=>id==="main"?root:nodes[id]||null,querySelectorAll:()=>[]},
 localStorage:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)},
 window:{addEventListener(){},confirm:()=>true},navigator:{onLine:false},crypto,Uint8Array,
 setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,clearInterval(){},console};
vm.createContext(ctx);vm.runInContext(source,ctx);nodes.toast=el();
const run=s=>vm.runInContext(s,ctx);
(async()=>{
 run('chat.description="Fictional pipe leak";chat.step=1;chat.messages.push({role:"user",text:"Fictional pipe leak"});chat.unsent="Public ward";persistDraft()');
 assert(store.has("jansetu-draft-v1"));
 run('resetChat();draftLoaded=false;restoreDraft()');
 assert.equal(run('chat.description'),"Fictional pipe leak");assert.equal(run("chat.unsent"),"Public ward");
 const key=run('queueSubmission({locality:"Public ward",complaint:"Fictional pipe leak",policy_consent:false}).key');
 assert.match(key,/^[a-f0-9]{64}$/);
 assert.equal(run('queueSubmission({locality:"elsewhere",complaint:"Different complaint"}).key'),key);
 assert(run('pendingMarkup(currentPending())').includes("Pending submission"));
 let requests=0;
 ctx.fakeAPI=async (path,method,body,headers)=>{requests++;assert.equal(headers["Idempotency-Key"],key);assert.equal(body.locality,"Public ward");throw new Error("Lost response")};
 run('api=fakeAPI;page="home"');
 await run('retryPending()');assert.equal(requests,0);
 ctx.navigator.onLine=true;await run('retryPending()');assert.equal(requests,1);assert.equal(run('currentPending().key'),key);
 ctx.fakeAPI=async(path,method,body,headers)=>{assert.equal(headers["Idempotency-Key"],key);return {id:"JS-"+"a".repeat(32),verification_code:"private-test-code",status:"Awaiting review"}};
 run('api=fakeAPI');await run('retryPending()');
 assert.equal(run('currentPending()'),null);
 assert(store.has("jansetu-verify-JS-"+"a".repeat(32)));
 assert(!store.has("jansetu-draft-v1"));
 ctx.ticket={followup:{kind:"confirmation",reminders:1,attention_required:true,last_reminder:"2026-12-29T00:00:00Z"}};
 const html=run('followupPanel(ticket,false)');assert(html.includes("Human attention required"));assert(html.includes("Silence never confirms resolution"));
 assert(run('adminPages.has("followups")'));
 ctx.fakeAPI=async path=>{assert.equal(path,"/api/followups/overview");return {settings:{reminder_seconds:60,urgent_seconds:10,attention_seconds:90,max_reminders:2},counts:{waiting:1,reminded:1,attention:1},items:[{ticket_id:"JS-"+"a".repeat(32),kind:"confirmation",priority:"HIGH",urgent:true,waiting_since:"2026-12-29T00:00:00Z",reminders:1,attention_required:true}]}};
 run('api=fakeAPI;page="followups"');await run("renderFollowupCenter()");
 assert(root.innerHTML.includes("Outstanding replies"));assert(root.innerHTML.includes("Review now"));
 console.log("Citizen continuity UI checks passed: draft recovery, persistent key, offline no-send, retry, receipt and follow-up queue.");
})().catch(e=>{console.error(e);process.exitCode=1});
