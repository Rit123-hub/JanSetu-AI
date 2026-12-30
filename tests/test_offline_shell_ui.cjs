const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const handlers={},cached=new Map(),deleted=[];
let fetched=[],offline=false;
const context={URL,Request:class{constructor(url,options){this.url=url;this.options=options}},Response:{error:()=>"offline-error"},
 self:{location:{origin:"http://localhost:8000"},addEventListener:(name,fn)=>handlers[name]=fn,skipWaiting:async()=>{},clients:{claim:async()=>{}}},
 caches:{open:async name=>({add:async req=>{cached.set(req.url,"initial-shell")},put:async (key,val)=>cached.set(key,val)}),
 keys:async()=>["jansetu-offline-shell-v4","jansetu-offline-shell-v5","jansetu-offline-shell-v5-notifications","unrelated"],delete:async key=>deleted.push(key),match:async key=>cached.get(key)},
 fetch:async req=>{fetched.push(req.url);if(offline)throw Error("Network offline");return {ok:true,clone:()=>"new-shell"}}
};
vm.createContext(context);vm.runInContext(fs.readFileSync("frontend/sw.js","utf8"),context);
async function life(name){let promise;handlers[name]({waitUntil:p=>promise=p});await promise}
async function request(url,method="GET",mode="navigate"){let promise;handlers.fetch({request:{url,method,mode},respondWith:p=>promise=p});return promise?await promise:undefined}
(async()=>{
 await life("install");assert.equal(cached.get("/"),"initial-shell");await life("activate");assert.deepEqual(deleted,["jansetu-offline-shell-v4","jansetu-offline-shell-v5"]);
 assert((await request("http://localhost:8000/")).ok);assert.equal(cached.get("/"),"new-shell");
 offline=true;assert.equal(await request("http://localhost:8000/"),"new-shell");
 assert.equal(await request("http://localhost:8000/api/tickets","POST","cors"),undefined);
 assert.equal(await request("http://localhost:8000/api/tickets/JS-secret"),undefined);
 assert.equal(await request("http://localhost:8000/docs"),undefined);
 assert.equal(await request("https://elsewhere.invalid/"),undefined);
 assert.deepEqual(fetched,["http://localhost:8000/","http://localhost:8000/"]);
 console.log("Offline shell worker checks passed: shell cache only, network-first, offline fallback and no API caching.");
})().catch(e=>{console.error(e);process.exitCode=1});
