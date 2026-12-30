const CACHE="jansetu-offline-shell-v10-citizen-accounts";
self.addEventListener("install",event=>{
    event.waitUntil((async()=>{
        const cache=await caches.open(CACHE);
        await cache.add(new Request("/",{cache:"reload",credentials:"omit"}));
        await cache.add(new Request("/hotspots.js",{cache:"reload",credentials:"omit"}));
        await self.skipWaiting();
    })());
});
self.addEventListener("activate",event=>{
    event.waitUntil((async()=>{
        for(const name of await caches.keys())if(name.startsWith("jansetu-offline-shell-")&&name!==CACHE)await caches.delete(name);
        await self.clients.claim();
    })());
});
self.addEventListener("fetch",event=>{
    const req=event.request, url=new URL(req.url);
    if(req.method!=="GET"||url.origin!==self.location.origin)return;
    // Only the public HTML shell and its static hotspots module; never API responses.
    if(url.pathname!=="/"&&url.pathname!=="/hotspots.js")return;
    if(url.pathname==="/"&&req.mode!=="navigate")return;
    if(url.pathname==="/hotspots.js"&&req.destination!=="script")return;
    const key=url.pathname;
    event.respondWith((async()=>{
        try{
            const response=await fetch(req);
            if(response.ok){
                try{const cache=await caches.open(CACHE);await cache.put(key,response.clone());}catch{}
                return response;
            }
            throw new Error("Shell unavailable");
        }catch(error){
            const saved=await caches.match(key);
            return saved||Response.error();
        }
    })());
});
