"use strict";
(()=>{
const PAGE="hotspots", colors={water:"#2577b5",road:"#a76520",drainage:"#6a5acd",streetlight:"#c9a400",garbage:"#4f8a3c",electricity:"#b24941"};
labels[PAGE]="Recurring hotspots";adminPages.add(PAGE);
const original=navigate;
navigate=async next=>{
  if(next!==PAGE)return original(next);
  clearVoice();page=PAGE;$("crumb").textContent=labels[PAGE];
  document.querySelectorAll("[data-page]").forEach(b=>b.classList.toggle("active",b.dataset.page===PAGE));
  try{if(!await refreshRole()){renderLogin(PAGE);return}render(await api("/api/hotspots"))}catch(e){notify(e.message,true)}
};
function timeline(h){
  const cases=h.incidents.flatMap(i=>i.cases), t=d=>Date.parse(d), start=Math.min(...cases.map(c=>t(c.date))),
    span=Math.max(Math.max(...cases.map(c=>t(c.date)))-start,864e5*30), x=d=>20+560*(t(d)-start)/span;
  const bands=h.incidents.map((i,n)=>'<rect x="'+(x(i.first)-9)+'" y="8" width="'+(x(i.last)-x(i.first)+18)+'" height="28" rx="14" fill="#087f7422"/><text x="'+x(i.first)+'" y="52" font-size="11" text-anchor="middle" fill="currentColor">#'+(n+1)+'</text>').join("");
  const dots=cases.map((c,n)=>'<circle cx="'+x(c.date)+'" cy="'+(16+(n%3)*6)+'" r="5" fill="'+colors[c.family]+'"><title>'+esc(c.id+" · "+c.date+" · "+c.family)+'</title></circle>').join("");
  return '<svg viewBox="0 0 600 58" width="100%" role="img" aria-label="'+h.incident_count+' report clusters over time"><line x1="10" x2="590" y1="22" y2="22" stroke="#9ab"/>'+bands+dots+'</svg>';
}
function repairLabel(c){
  if(c.confirmed_repair)return "Citizen confirmed · "+c.confirmed_repair;
  const labels={awaiting_confirmation:"Officer reported; awaiting citizen",disputed:"Disputed / reopened",
    historical_reported:"Historical record only",not_recorded:"Not confirmed"};
  return (labels[c.repair_status]||"Not confirmed")+(c.reported_repair?" · "+c.reported_repair:"");
}
function evidence(h){return '<details><summary>Cited cases ('+h.report_count+')</summary><div class="tablewrap"><table><thead><tr><th>Report cluster</th><th>Case ID</th><th>Date</th><th>Location</th><th>Type</th><th>Repair evidence</th></tr></thead><tbody>'+
  h.incidents.flatMap((i,n)=>i.cases.map(c=>'<tr><td>#'+(n+1)+'</td><td class="id">'+esc(c.id)+(c.source==="history"?" (history)":"")+'</td><td>'+esc(c.date)+'</td><td>'+esc(c.locality)+'</td><td>'+esc(c.family)+'</td><td>'+esc(repairLabel(c))+'</td></tr>')).join("")+'</tbody></table></div></details>'}
function card(h,n){
  const persistent=h.classification==="persistent_or_unverified";
  const tag=h.recurring?(h.confidence==="High"?"red":"amber"):persistent?"amber":"green";
  const state=h.recurring?"Recurrence signal · "+h.confidence+" evidence":persistent?"Repair unverified":"Not recurring";
  let body='<div class="sectionhead"><h2>'+esc(h.area)+' — '+esc(h.title)+'</h2><span class="tag '+tag+'">'+esc(state)+'</span></div><p><strong>'+h.report_count+' reports → '+h.incident_count+' report cluster(s).</strong> '+esc(h.why)+'</p>'+timeline(h);
  if(h.recurring){
    const p=h.proposal;
    if((h.return_evidence||[]).length)body+='<p><strong>Return after confirmed closure</strong></p><ul>'+h.return_evidence.map(r=>'<li>'+esc(r.earlier_id+' · citizen confirmed '+r.confirmed_on+' → '+r.later_id+' · reported '+r.reported_on+' ('+r.family+')')+'</li>').join("")+'</ul>';
    body+='<p><strong>Proposed preventive inspection:</strong> '+esc(p.department)+' — '+esc(p.action)+' By '+esc(p.inspect_by)+'.</p>';
    if(h.new_evidence)body+='<p class="tag red">Evidence changed since your last decision</p>';
    body+=h.review?'<p class="tag green">Inspection '+esc(h.review.decision)+'</p>':'<p><button data-review="'+n+'" data-decision="approved">Approve inspection</button> <button class="linkbutton" data-review="'+n+'" data-decision="dismissed">Dismiss</button></p>';
  }else if(persistent){
    body+='<p><strong>Officer follow-up:</strong> Check whether the original issue was repaired and whether these reports refer to the same site. Recurrence is not established.</p>';
  }
  if((h.uncertainty||[]).length)body+='<p><strong>Uncertainty</strong></p><ul>'+h.uncertainty.map(u=>'<li>'+esc(u)+'</li>').join("")+'</ul>';
  return '<div class="card section" style="padding:20px">'+body+evidence(h)+'</div>';
}
function badge(n){const b=document.querySelector('[data-page="hotspots"] .hotcount');if(b)b.textContent=n?" ("+n+")":""}
function render(data){
  if(page!==PAGE)return;badge(data.pending);
  const persistent=data.not_recurring.filter(h=>h.classification==="persistent_or_unverified"), repeats=data.not_recurring.filter(h=>h.classification!=="persistent_or_unverified");
  root.innerHTML=heading("Recurring hotspots","Citizen-confirmed closure separates verified return signals from unverified reports. Inspection review only; no real department is contacted.",'<button id="hotdemo">Load demo comparison</button>')+
    '<div class="grid three">'+kpi(data.hotspots.length,"Recurring patterns",data.pending+" awaiting review")+kpi(repeats.length,"Repeat reports","One likely incident")+kpi(persistent.length,"Persistent or unverified","No confirmed return")+'</div>'+
    (data.hotspots.map(card).join("")||'<div class="card empty">No recurring pattern detected.</div>')+repeats.map(h=>card(h)).join("")+persistent.map(h=>card(h)).join("")+(data.too_broad?'<p class="muted">'+data.too_broad+' live report(s) excluded: locality too broad.</p>':"")+footer();
  $("hotdemo").onclick=()=>clickTask(async()=>render(await api("/api/hotspots/demo","POST",{})));
  root.querySelectorAll("[data-review]").forEach(b=>b.onclick=()=>clickTask(async()=>{const h=data.hotspots[b.dataset.review];
    render(await api("/api/hotspots/review","POST",{key:h.key,signature:h.signature,decision:b.dataset.decision}));}));
}
document.querySelector('[data-page="hotspots"]').onclick=()=>navigate(PAGE);
async function poll(){try{const r=await fetch("/api/hotspots");if(!r.ok)return badge(0);const d=await r.json();badge(d.pending);
  if(page===PAGE&&!root.querySelector("details[open]"))render(d)}catch{}}
poll();setInterval(poll,60000);
})();
