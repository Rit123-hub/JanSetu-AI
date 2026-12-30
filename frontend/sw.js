const CACHE="jansetu-offline-shell-v5-notifications";
self.addEventListener("install",event=>{
    event.waitUntil((async()=>{
        const cache=await caches.open(CACHE);
        await cache.add(new Request("/",{cache:"reload",credentials:"omit"}));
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
    if(req.method!=="GET"||req.mode!=="navigate"||url.origin!==self.location.origin||url.pathname!=="/")return;
    event.respondWith((async()=>{
        try{
            const response=await fetch(req);
            if(response.ok){
                try{const cache=await caches.open(CACHE);await cache.put("/",response.clone());}catch{}
                return response;
            }
            throw new Error("Shell unavailable");
        }catch(error){
            const saved=await caches.match("/");
            return saved||Response.error();
        }
    })());
});
