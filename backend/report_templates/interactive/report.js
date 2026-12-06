/* ===== lucide icons (same set the RedWire app uses), inlined for offline use ===== */
const IC={
 'layout-dashboard':'<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
 'bug':'<path d="m8 2 1.88 1.88"/><path d="M14.12 3.88 16 2"/><path d="M9 7.13v-1a3.003 3.003 0 1 1 6 0v1"/><path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6"/><path d="M12 20v-9"/><path d="M6.53 9C4.6 8.8 3 7.1 3 5"/><path d="M6 13H2"/><path d="M3 21c0-2.1 1.7-3.9 3.8-4"/><path d="M20.97 5c0 2.1-1.6 3.8-3.5 4"/><path d="M22 13h-4"/><path d="M17.2 17c2.1.1 3.8 1.9 3.8 4"/>',
 'share-2':'<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" x2="15.42" y1="13.51" y2="17.49"/><line x1="15.41" x2="8.59" y1="6.51" y2="10.49"/>',
 'server':'<rect width="20" height="8" x="2" y="2" rx="2"/><rect width="20" height="8" x="2" y="14" rx="2"/><line x1="6" x2="6.01" y1="6" y2="6"/><line x1="6" x2="6.01" y1="18" y2="18"/>',
 'key':'<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
 'image':'<rect width="18" height="18" x="3" y="3" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
 'trash-2':'<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/>',
 'file-text':'<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>',
 'bar-chart':'<path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
 'shield':'<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
 'code':'<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
 'moon':'<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
 'sun':'<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
 'search':'<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
 'check':'<path d="M20 6 9 17l-5-5"/>',
 'check-square':'<path d="m9 11 3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
 'chevron-right':'<path d="m9 18 6-6-6-6"/>',
 'info':'<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>'
};
const svgIcon=(n,extra='')=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${IC[n]||''}</svg>`;
function stampIcons(root=document){root.querySelectorAll('[data-ic]').forEach(el=>{el.innerHTML=svgIcon(el.dataset.ic);});}

/* ===== data ===== */
const SEV={critical:{r:4},high:{r:3},medium:{r:2},low:{r:1},info:{r:0}};
const SEV_ORDER=['critical','high','medium','low','info'];
const R=window.__REPORT__||{};
// The script's own text: the manifest's payload hash is checked against it.
const SRC=(document.currentScript&&document.currentScript.textContent)||'';
const MANIFEST=window.__MANIFEST__||null;
{ const bf=document.getElementById('bootfail'); if(bf) bf.remove(); }
// Every report string is author- or scanner-controlled; anything interpolated
// into innerHTML / an attribute must go through esc(). Pre-rendered markdown
// (*_html, desc, steps, …) is sanitised server-side and inserted as is.
const esc=s=>String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
const safeColor=c=>/^#[0-9a-fA-F]{3,8}$/.test(c||'')?c:'';
// Portion mark chip: {mark, mc} → '(S//NF)' outlined in the level colour.
const pm=o=>(o&&o.mark)?`<span class="pmark"${safeColor(o.mc)?` style="--mc:${o.mc}"`:''}>${esc(o.mark)}</span>`:'';
const cap1=s=>s?s[0].toUpperCase()+s.slice(1):'';
const plural=(n,w)=>`${n} ${w}${n===1?'':'s'}`;
const FINDINGS=R.findings||[], CLEANUP=R.cleanup||[], ASSETS=R.assets||[], CHAIN=R.chain||[], CHAIN_VAULT=R.chainVault||[];
const TC=R.testcases||[], META=R.meta||{}, MK=R.marking||{}, TH=R.theme||{}, RISK=R.risk||{}, TOC=R.toc||[], PAGES=R.pages||[];
// Display score: numeric models show the number; categorical ones (num:false) carry
// only a nominal sort key in cvss, so show their outcome label instead.
const scoreTxt=f=>(f.num===false)?(f.outcome||'—'):(f.cvss?(+f.cvss).toFixed(1):'—');
const VMAP=Object.fromEntries(CHAIN_VAULT.map(v=>[v.id,v]));
const TCMAP=Object.fromEntries(TC.map(t=>[t.id,t]));
const FMAP=Object.fromEntries(FINDINGS.map(f=>[f.id,f]));
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const STATUS_GROUPS=['open','progress','remediated','accepted'];
const pillClass=g=>STATUS_GROUPS.includes(g)?g:'other';

/* ===== which views this report has: the layout's order, with the findings-derived
   views (attack graph, assets, evidence) right after the findings ===== */
const IMAGES=FINDINGS.flatMap(f=>(f.ev||[]).filter(e=>e.img).map(e=>({e,f})));
const VIEWS=[{view:'overview',title:'Overview',icon:'layout-dashboard'}];
TOC.forEach(t=>{
 if(t.view==='findings'){
   VIEWS.push({view:'findings',title:t.title||'Findings',icon:'bug',count:FINDINGS.length,mark:t});
   if(FINDINGS.length&&TH.graph!==false&&(TC.length||ASSETS.length||CHAIN.length)) VIEWS.push({view:'attack',title:'Attack Narrative',icon:'share-2',mark:MK.agg});
   if(ASSETS.length) VIEWS.push({view:'assets',title:'Assets',icon:'server',count:ASSETS.length,mark:MK.agg});
   if(IMAGES.length) VIEWS.push({view:'evidence',title:'Evidence',icon:'image',count:IMAGES.length,mark:MK.agg});
 } else if(t.view==='testcases') VIEWS.push({view:'testcases',title:t.title||'Test Cases',icon:'check-square',count:TC.length,mark:t});
 else if(t.view==='cleanup') VIEWS.push({view:'cleanup',title:t.title||'Cleanup',icon:'trash-2',count:CLEANUP.length,mark:t});
 else if(t.view.startsWith('page-')){const p=PAGES[+t.view.slice(5)]; if(p) VIEWS.push({view:t.view,title:p.title,icon:'file-text',mark:p,page:p});}
});
VIEWS.push({view:'about',title:'About this file',icon:'info'});
const HAS=new Set(VIEWS.map(v=>v.view));

/* ===== attack graph — same node/edge shape as GET /{eng}/attack-graph ===== */
/* Scanner imports bring dozens of findings tied to an asset and nothing
   else. An asset with more than GROUP_AT such "loose" findings shows them as
   one group node ("12 findings") instead of a column of boxes. */
const GROUP_AT=3;
function buildGraph(){
 const nodes=[], edges=[], aid={};
 TC.forEach(t=>nodes.push({id:t.id,type:'testcase',label:t.label,status:t.status,finds:t.finds||[]}));
 FINDINGS.forEach(f=>nodes.push({id:f.id,type:'finding',label:f.title,sev:f.sev,score:scoreTxt(f),model:f.model,cat:f.cat,slabel:f.slabel}));
 ASSETS.forEach((a,i)=>{aid[a.n]='A'+i; nodes.push({id:'A'+i,type:'asset',label:a.n,atype:a.type});});
 CLEANUP.forEach((c,i)=>{const src=(c.assets||[]).map(a=>aid[a]).filter(Boolean).concat((c.findings||[]).filter(x=>FMAP[x]));
   if(!src.length) return; nodes.push({id:'C'+i,type:'cleanup',label:c.t,cstatus:c.status,csys:c.sys,ci:i});
   src.forEach(s=>edges.push({s,t:'C'+i,kind:'cleanup'}));});
 TC.forEach(t=>{ if(t.parent) edges.push({s:t.parent,t:t.id,kind:'subtest'}); (t.finds||[]).forEach(fid=>edges.push({s:t.id,t:fid,kind:'discovered'})); });
 CHAIN_VAULT.forEach(v=>nodes.push({id:v.id,type:'vault',label:v.label,vtype:v.itype}));
 if(CHAIN.length){const cd=new Set(CHAIN.map(c=>c.s+'>'+c.t));
   for(let i=edges.length-1;i>=0;i--){const e=edges[i]; if(e.kind==='discovered'&&cd.has(e.s+'>'+e.t))edges.splice(i,1);}}
 CHAIN.forEach(c=>edges.push({s:c.s,t:c.t,kind:'chain',note:c.note}));
 // findings connected to something other than their assets keep their own node
 const tied=new Set(edges.flatMap(e=>[e.s,e.t]));
 const loose={}; FINDINGS.forEach(f=>{ if(!tied.has(f.id)) f.assets.forEach(an=>{ if(aid[an]) (loose[an]=loose[an]||[]).push(f); }); });
 const grouped=new Set();
 Object.entries(loose).forEach(([an,fs])=>{ if(fs.length<=GROUP_AT) return;
   const id='G-'+aid[an], sevs={}; fs.forEach(f=>{sevs[f.sev]=(sevs[f.sev]||0)+1; grouped.add(f.id+'>'+an);});
   const top=SEV_ORDER.find(k=>sevs[k]);
   nodes.push({id,type:'group',label:plural(fs.length,'finding'),sev:top,sevs,asset:an,ids:fs.map(f=>f.id)});
   edges.push({s:id,t:aid[an],kind:'impacts'}); });
 FINDINGS.forEach(f=>f.assets.forEach(an=>{ if(aid[an]&&!grouped.has(f.id+'>'+an)) edges.push({s:f.id,t:aid[an],kind:'impacts'}); }));
 // a picture of connections: nodes with none are left out (they are all on their own pages)
 const ids=new Set(nodes.map(n=>n.id)), live=edges.filter(e=>ids.has(e.s)&&ids.has(e.t));
 const linked=new Set(live.flatMap(e=>[e.s,e.t]));
 return {nodes:nodes.filter(n=>linked.has(n.id)),edges:live};
}
const gType=n=>(n.type==='finding'||n.type==='group')?`var(--sev-${n.sev})`:n.type==='testcase'?'var(--ent-testcase)':n.type==='asset'?'var(--ent-asset)':n.type==='vault'?'var(--ent-vault)':'var(--ent-cleanup)';
const gIcon=n=>(n.type==='finding'||n.type==='group')?`var(--sev-${n.sev})`:n.type==='testcase'?(n.status==='Fail'?'var(--sev-critical)':n.status==='Pass'?'var(--ok)':n.status==='Executed'?'var(--ink-muted)':'var(--ink-faint)'):n.type==='asset'?'var(--ent-asset)':n.type==='vault'?'var(--ent-vault)':'var(--ent-cleanup)';
const EDGE_STYLE={subtest:'stroke:var(--ink-faint);stroke-width:1',discovered:'stroke:var(--brand);stroke-width:2.25',impacts:'stroke:var(--sev-low);stroke-width:1.5;stroke-dasharray:4 4',cleanup:'stroke:var(--warn);stroke-width:1.5;stroke-dasharray:2 4',chain:'stroke:#818cf8;stroke-width:3'};
function renderGraph(el,g,compact){
 const NW=compact?150:176, NH=compact?38:46, COLW=NW+(compact?48:66), ROWH=NH+(compact?14:20);
 const byId=Object.fromEntries(g.nodes.map(n=>[n.id,n]));
 const outA={},inD={}; g.nodes.forEach(n=>{outA[n.id]=[];inD[n.id]=0;});
 g.edges.forEach(e=>{ if(byId[e.s]&&byId[e.t]){outA[e.s].push(e.t);inD[e.t]++;} });
 const layer={}; g.nodes.forEach(n=>layer[n.id]=0);
 const ind={...inD}; const q=g.nodes.filter(n=>ind[n.id]===0).map(n=>n.id);
 while(q.length){const id=q.shift(); outA[id].forEach(t=>{layer[t]=Math.max(layer[t],layer[id]+1); if(--ind[t]===0)q.push(t);});}
 const cols={}; g.nodes.forEach(n=>{(cols[layer[n.id]]=cols[layer[n.id]]||[]).push(n);});
 const maxLayer=Math.max(0,...g.nodes.map(n=>layer[n.id]));
 const maxRows=Math.max(1,...Object.values(cols).map(c=>c.length));
 const H=maxRows*ROWH+16, W=(maxLayer+1)*COLW+20, pos={};
 for(let L=0;L<=maxLayer;L++){const c=cols[L]||[]; const startY=(H-c.length*ROWH)/2+ROWH/2; c.forEach((n,i)=>pos[n.id]={x:L*COLW+16,y:startY+i*ROWH-NH/2});}
 const epaths=g.edges.map(e=>{const a=pos[e.s],b=pos[e.t]; if(!a||!b)return''; const sx=a.x+NW,sy=a.y+NH/2,tx=b.x,ty=b.y+NH/2,mx=(sx+tx)/2;
   return `<path d="M${sx},${sy} C${mx},${sy} ${mx},${ty} ${tx},${ty}" fill="none" style="${EDGE_STYLE[e.kind]}" data-s="${esc(e.s)}" data-t="${esc(e.t)}" class="gedge"/>`;}).join('');
 const max=compact?20:24;
 const gn=g.nodes.map(n=>{const p=pos[n.id]; const lbl=n.label.length>max?n.label.slice(0,max-1)+'…':n.label;
   const sub=n.type==='finding'?(n.sev.toUpperCase()+' · '+n.id):n.type==='group'?SEV_ORDER.filter(k=>n.sevs[k]).map(k=>n.sevs[k]+' '+k).join(' · '):n.type==='testcase'?n.status:n.type==='vault'?(n.vtype||'Vault item'):n.type;
   const icn=(n.type==='finding'||n.type==='group')?'bug':n.type==='testcase'?'check-square':n.type==='asset'?'server':n.type==='vault'?'key':'trash-2';
   return `<g transform="translate(${p.x},${p.y})" class="gnode gnode-${n.type}" data-id="${esc(n.id)}" tabindex="0" role="button" aria-label="${esc(n.type+': '+n.label)}"><title>${esc(n.label)}</title>
     <rect width="${NW}" height="${NH}" rx="9" class="gbox"/><rect width="4" height="${NH}" rx="2" fill="${gType(n)}"/>
     <svg x="13" y="${NH/2-8}" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="${gIcon(n)}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${IC[icn]}</svg>
     <text x="37" y="${NH/2-2}" class="gn-t">${esc(lbl)}</text><text x="37" y="${NH/2+12}" class="gn-s">${esc(sub)}</text></g>`;}).join('');
 el.innerHTML=`<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" class="agraph" role="group" aria-label="Attack graph: ${g.nodes.length} nodes, ${g.edges.length} connections" data-w="${W}" data-h="${H}">${epaths}${gn}</svg>`;
 const nmap=Object.fromEntries(g.nodes.map(n=>[n.id,n]));
 el.querySelectorAll('.gnode').forEach(nd=>{const n=nmap[nd.dataset.id];
   nd.onmouseenter=ev=>{hiGraph(el,nd.dataset.id); showTip(n,ev.clientX,ev.clientY);};
   nd.onmousemove=ev=>positionTip(ev.clientX,ev.clientY);
   nd.onmouseleave=()=>{hiGraph(el,null); hideTip();};
   nd.onfocus=()=>hiGraph(el,nd.dataset.id);
   nd.onblur=()=>hiGraph(el,null);
   nd.onclick=ev=>{ev.stopPropagation(); hideTip(); showPop(n,nd);};
 });
 enablePan(el.closest('.graphwrap')||el);
}
function hiGraph(el,id){const E=[...el.querySelectorAll('.gedge')],N=[...el.querySelectorAll('.gnode')];
 if(!id){E.forEach(e=>e.classList.remove('dim','on'));N.forEach(n=>n.classList.remove('dim'));return;}
 const near=new Set([id]); E.forEach(e=>{if(e.dataset.s===id||e.dataset.t===id){near.add(e.dataset.s);near.add(e.dataset.t);}});
 E.forEach(e=>{const on=e.dataset.s===id||e.dataset.t===id; e.classList.toggle('on',on); e.classList.toggle('dim',!on);});
 N.forEach(n=>n.classList.toggle('dim',!near.has(n.dataset.id)));}
function chainComponent(fid){ if(!CHAIN.length)return null;
 const adj={}; CHAIN.forEach(c=>{(adj[c.s]=adj[c.s]||[]).push(c.t);(adj[c.t]=adj[c.t]||[]).push(c.s);});
 if(!adj[fid])return null; const seen=new Set([fid]),st=[fid];
 while(st.length){const n=st.pop();(adj[n]||[]).forEach(m=>{if(!seen.has(m)){seen.add(m);st.push(m);}});}
 return seen;}
function chainSubgraph(comp){const nodes=[],edges=[];
 comp.forEach(id=>{const t=TCMAP[id],f=FMAP[id],v=VMAP[id];
   if(t)nodes.push({id:t.id,type:'testcase',label:t.label,status:t.status,finds:t.finds||[]});
   else if(f)nodes.push({id:f.id,type:'finding',label:f.title,sev:f.sev,score:scoreTxt(f),model:f.model,cat:f.cat,slabel:f.slabel});
   else if(v)nodes.push({id:v.id,type:'vault',label:v.label,vtype:v.itype});});
 CHAIN.forEach(c=>{if(comp.has(c.s)&&comp.has(c.t))edges.push({s:c.s,t:c.t,kind:'chain',note:c.note});});
 return {nodes,edges};}
function findingSubgraph(fid){const comp=chainComponent(fid); if(comp)return chainSubgraph(comp);
 const f=FMAP[fid],nodes=[],edges=[],seen=new Set();
 TC.filter(t=>(t.finds||[]).includes(fid)).forEach(t=>{edges.push({s:t.id,t:fid,kind:'discovered'}); let cur=t;
   while(cur){ if(!seen.has(cur.id)){seen.add(cur.id); nodes.push({id:cur.id,type:'testcase',label:cur.label,status:cur.status,finds:cur.finds||[]});}
     if(cur.parent){edges.push({s:cur.parent,t:cur.id,kind:'subtest'}); cur=TCMAP[cur.parent];} else cur=null; } });
 nodes.push({id:fid,type:'finding',label:f.title,sev:f.sev,score:scoreTxt(f),model:f.model,cat:f.cat,slabel:f.slabel});
 f.assets.forEach(an=>{const at=(ASSETS.find(a=>a.n===an)||{}).type; nodes.push({id:'a-'+an,type:'asset',label:an,atype:at}); edges.push({s:fid,t:'a-'+an,kind:'impacts'});});
 CLEANUP.forEach((c,i)=>{ if((c.findings||[]).includes(fid)){nodes.push({id:'sC'+i,type:'cleanup',label:c.t,cstatus:c.status,csys:c.sys,ci:i});
   const a=(c.assets||[]).find(x=>f.assets.includes(x)); edges.push({s:a?'a-'+a:fid,t:'sC'+i,kind:'cleanup'});} });
 return {nodes,edges};}

/* graph node tooltip (hover) + popup (click / Enter) + drag-to-pan */
function nodeInfo(n){
 if(n.type==='finding') return {icon:'bug',color:`var(--sev-${n.sev})`,title:n.label,tag:n.id+' · finding',
   rows:[['Severity',n.sev.toUpperCase()],[n.model||'Score',n.score||'—'],['Category',n.cat||'—'],['Status',n.slabel||'—']],
   action:{label:'Open finding →',hash:'findings/'+n.id}};
 if(n.type==='testcase') return {icon:'check-square',color:'var(--ent-testcase)',title:n.label,tag:'Test case',
   rows:[['Result',n.status]].concat(TCMAP[n.id]&&TCMAP[n.id].detect?[['Detection',TCMAP[n.id].detect]]:[]).concat((n.finds&&n.finds.length)?[['Discovered',n.finds.join(', ')]]:[]),
   action:HAS.has('testcases')?{label:'Open test case →',hash:'testcases/'+n.id}:null};
 if(n.type==='asset'){const cnt=FINDINGS.filter(f=>f.assets.includes(n.label)).length;
   return {icon:'server',color:'var(--ent-asset)',title:n.label,tag:'Asset',rows:[['Type',n.atype||'—'],['Findings',cnt+' affecting']],
     action:{label:'Open asset →',hash:'assets/'+encodeURIComponent(n.label)}};}
 if(n.type==='group') return {icon:'bug',color:`var(--sev-${n.sev})`,title:n.label+' on '+n.asset,tag:'Findings linked only to this asset',
   rows:SEV_ORDER.filter(k=>n.sevs[k]).map(k=>[cap1(k),n.sevs[k]]).concat([['Findings',n.ids.slice(0,8).join(', ')+(n.ids.length>8?' …':'')]]),
   action:{label:'Open asset →',hash:'assets/'+encodeURIComponent(n.asset)}};
 if(n.type==='vault') return {icon:'key',color:'var(--ent-vault)',title:n.label,tag:'Vault item',rows:[['Type',n.vtype||'—']],action:null};
 return {icon:'trash-2',color:'var(--ent-cleanup)',title:n.label,tag:'Cleanup artifact',rows:[['Status',n.cstatus||'—'],['Location',n.csys||'—']],
   action:{label:'Go to cleanup →',hash:'cleanup/'+n.ci}};
}
let gtip, gpop, popReturn=null;
function ensureTP(){ if(gtip)return; gtip=document.getElementById('gtip'); gpop=document.getElementById('gpop');
 gpop.addEventListener('click',e=>{ e.stopPropagation(); if(e.target.closest('.gp-close')){hidePop();return;}
   const b=e.target.closest('[data-ghash]'); if(b){hidePop(); nav(b.dataset.ghash);} });
 document.addEventListener('click',e=>{ if(!gpop.hidden && !e.target.closest('#gpop') && !e.target.closest('.gnode')) hidePop(); });
}
function showTip(n,x,y){ensureTP(); const info=nodeInfo(n);
 gtip.innerHTML=`<div class="tt-h">${svgIcon(info.icon,`width="14" height="14" style="color:${info.color}"`)}<span>${esc(info.title)}</span></div><div class="tt-tag">${esc(info.tag)}</div>${info.rows[0]?`<div class="tt-r">${esc(info.rows[0][0])}: <b style="color:var(--ink)">${esc(String(info.rows[0][1]))}</b></div>`:''}`;
 gtip.hidden=false; positionTip(x,y);}
function positionTip(x,y){ensureTP(); if(gtip.hidden)return; const r=gtip.getBoundingClientRect(); let nx=x+14,ny=y+16;
 if(nx+r.width>innerWidth-8)nx=x-r.width-14; if(ny+r.height>innerHeight-8)ny=y-r.height-16; gtip.style.left=Math.max(8,nx)+'px'; gtip.style.top=Math.max(8,ny)+'px';}
function hideTip(){ensureTP(); gtip.hidden=true;}
function showPop(n,anchor){ensureTP(); const info=nodeInfo(n);
 const rows=info.rows.map(r=>`<div class="gp-row"><span class="k">${esc(r[0])}</span><span class="v">${esc(String(r[1]))}</span></div>`).join('');
 const a=info.action;
 gpop.innerHTML=`<button type="button" class="gp-close" aria-label="Close">✕</button><div class="gp-h"><div class="gp-ic" style="background:color-mix(in srgb,${info.color} 16%,transparent); color:${info.color}">${svgIcon(info.icon)}</div><div><div class="gp-t">${esc(info.title)}</div><div class="gp-tag">${esc(info.tag)}</div></div></div><div class="gp-rows">${rows}</div>${a?`<button type="button" class="gp-btn" data-ghash="${esc(a.hash)}">${esc(a.label)}</button>`:''}`;
 gpop.hidden=false; popReturn=anchor; const rc=anchor.getBoundingClientRect(), pr=gpop.getBoundingClientRect();
 let nx=rc.left, ny=rc.bottom+8; if(nx+pr.width>innerWidth-8)nx=innerWidth-pr.width-8; if(ny+pr.height>innerHeight-8)ny=rc.top-pr.height-8;
 gpop.style.left=Math.max(8,nx)+'px'; gpop.style.top=Math.max(8,ny)+'px';
 (gpop.querySelector('.gp-btn')||gpop.querySelector('.gp-close')).focus();}
function hidePop(){ensureTP(); if(gpop.hidden)return; gpop.hidden=true; if(popReturn&&popReturn.focus)popReturn.focus(); popReturn=null;}
function enablePan(el){ if(!el||el.dataset.pan)return; el.dataset.pan='1'; let down=false,moved=false,sx,sy,sl,st;
 el.addEventListener('pointerdown',e=>{ if(e.pointerType==='touch'||e.button!==0)return; down=true;moved=false;sx=e.clientX;sy=e.clientY;sl=el.scrollLeft;st=el.scrollTop; });
 window.addEventListener('pointermove',e=>{ if(!down)return; const dx=e.clientX-sx,dy=e.clientY-sy;
   if(!moved&&Math.abs(dx)+Math.abs(dy)>4){moved=true; el.classList.add('grabbing'); hideTip();}
   if(moved){el.scrollLeft=sl-dx; el.scrollTop=st-dy;} });
 window.addEventListener('pointerup',()=>{ if(down){down=false; el.classList.remove('grabbing'); if(moved){el._noclick=1; setTimeout(()=>el._noclick=0,40);}} });
 el.addEventListener('click',e=>{ if(el._noclick){e.stopPropagation(); e.preventDefault();} },true);
 // keyboard: arrows pan the focused graph, + / - zoom, 0 fits
 el.addEventListener('keydown',e=>{ if(e.target!==el)return; const k=e.key, step=80;
   if(k==='ArrowLeft'){el.scrollLeft-=step;} else if(k==='ArrowRight'){el.scrollLeft+=step;}
   else if(k==='ArrowUp'){el.scrollTop-=step;} else if(k==='ArrowDown'){el.scrollTop+=step;}
   else if(k==='+'||k==='='){zoomGraph(el,1.25);} else if(k==='-'){zoomGraph(el,0.8);} else if(k==='0'){zoomGraph(el,0);} else return;
   e.preventDefault(); });
 // ctrl/cmd + wheel zooms (plain wheel scrolls as usual)
 el.addEventListener('wheel',e=>{ if(!(e.ctrlKey||e.metaKey))return; e.preventDefault(); zoomGraph(el,e.deltaY<0?1.15:0.87); },{passive:false});
}
/* zoom: factor multiplies the current scale; 0 fits the graph to the box */
function zoomGraph(wrap,factor){ const svg=wrap.querySelector('svg.agraph'); if(!svg)return;
 const W=+svg.dataset.w, H=+svg.dataset.h, cur=+(svg.dataset.z||1);
 const fit=Math.min(1,(wrap.clientWidth-20)/W);
 const z=factor===0?fit:Math.max(Math.min(fit,0.2),Math.min(3,cur*factor));
 const cx=(wrap.scrollLeft+wrap.clientWidth/2)/cur, cy=(wrap.scrollTop+wrap.clientHeight/2)/cur;
 svg.dataset.z=z; svg.setAttribute('width',Math.round(W*z)); svg.setAttribute('height',Math.round(H*z));
 wrap.scrollLeft=cx*z-wrap.clientWidth/2; wrap.scrollTop=cy*z-wrap.clientHeight/2;
 const lbl=wrap.parentElement.querySelector('.gz-level'); if(lbl) lbl.textContent=Math.round(z*100)+'%';
}
/* the same connections as text, for screen readers and for checking by eye */
function graphText(g){ const byId=Object.fromEntries(g.nodes.map(n=>[n.id,n]));
 const name=id=>{const n=byId[id]; if(!n)return id; return n.type==='finding'?n.id+' '+n.label:n.type==='group'?n.label+' ('+n.ids.join(', ')+')':n.label;}; // escaped by the caller
 const verb={subtest:'has subtest',discovered:'discovered',impacts:'affects',cleanup:'left cleanup artifact',chain:'led to'};
 return g.edges.map(e=>`<li>${esc(name(e.s))} <b>${verb[e.kind]||e.kind}</b> ${esc(name(e.t))}${e.note?` — ${esc(e.note)}`:''}</li>`).join('');
}

function cvssBreak(vec){ if(!vec||vec==='—') return ''; const map={AV:'Attack Vector',AC:'Complexity',PR:'Privileges',UI:'User Interaction',S:'Scope',C:'Confidentiality',I:'Integrity',A:'Availability'};
  return '<div class="cvss-vec">'+vec.split('/').filter(p=>p.includes(':')).map(p=>{const[k,v]=p.split(':');return `<span class="cvm" title="${esc(map[k]||k)}">${esc(k)}:<b>${esc(v)}</b></span>`}).join('')+'</div>'; }

/* ===== shell: theme, banner, header, nav, footer ===== */
(function shell(){
 const root=document.documentElement;
 try{ if(window.matchMedia&&matchMedia('(prefers-color-scheme: light)').matches) root.dataset.reportTheme='light'; }catch(e){}
 if(safeColor(TH.brand)){ root.style.setProperty('--brand',TH.brand); root.style.setProperty('--brand-ink',TH.brand);
   const h=TH.brand.slice(1), f=h.length===3?h.split('').map(c=>c+c).join(''):h.slice(0,6);
   root.style.setProperty('--brand-rgb',[0,2,4].map(i=>parseInt(f.slice(i,i+2),16)).join(',')); }
 Object.entries(TH.sev||{}).forEach(([k,c])=>{ if(SEV[k]&&safeColor(c)) root.style.setProperty('--sev-'+k,c); });
 const icon=$('link[rel="icon"]'); $('#hdlogo').src=(TH.logo&&/^data:image\//.test(TH.logo))?TH.logo:(icon?icon.href:'');
 document.title=(META.title||'Report')+(META.client?(' — '+META.client):'');
 $('.brand .t1').textContent=META.client||META.title||'Report';
 $('.brand .t2').textContent=META.subtitle||META.title||'';

 if(MK.banner){
   if(safeColor(MK.bg)) root.style.setProperty('--banner-bg',MK.bg);
   if(safeColor(MK.fg)) root.style.setProperty('--banner-fg',MK.fg);
   const top=$('#banner-top'), bot=$('#banner-bottom');
   top.innerHTML=`<b>${esc(MK.banner)}</b>${MK.dist?` &nbsp;·&nbsp; <span class="dist">${esc(MK.dist)}</span>`:''}`;
   bot.innerHTML=`<b>${esc(MK.banner)}</b>`; top.hidden=false; bot.hidden=false;
   $$('.tlp-print').forEach(b=>b.innerHTML=`<b>${esc(MK.banner)}</b>`);
   const legend=MK.legend||[];
   if(legend.length||MK.dist){ $('#classif-card').hidden=false;
     $('#mlegend').innerHTML=legend.map(([l,bg,fg])=>`<span class="lv" style="background:${safeColor(bg)||'var(--surface-2)'};color:${safeColor(fg)||'var(--ink)'}">${esc(l)}</span>`).join('');
     $('#mdist').textContent=MK.dist||''; }
 }
 // Printed pages: the banner in every page's top and bottom margin, and page
 // numbers (CSS page-margin boxes; the in-flow banner covers other browsers).
 { const cssStr=t=>'"'+String(t).replace(/[\\"]/g,'\\$&').replace(/[\r\n]+/g,' ')+'"';
   const band=MK.banner?`content:${cssStr(MK.banner)};background:${safeColor(MK.bg)||'#64748b'};color:${safeColor(MK.fg)||'#fff'};font:700 8.5pt monospace;letter-spacing:.08em;`:'';
   const st=document.createElement('style');
   st.textContent=`@page{${band?`@top-center{${band}} @bottom-center{${band}}`:''} @bottom-right{content:counter(page) " / " counter(pages);font:8pt sans-serif;color:#475569}}`;
   document.head.appendChild(st); }
 const parts=[`Generated ${esc(META.date||'')} with RedWire${META.version?' '+esc(META.version):''}`, esc(META.ref||''), esc(META.footer||'')].filter(Boolean);
 $('#footer').innerHTML=parts.map(p=>`<span>${p}</span>`).join('<span aria-hidden="true">·</span>');
 $('#printcover').innerHTML=`${MK.banner?`<div class="eyebrow">${esc(MK.banner)}</div>`:''}<div class="pc-title">${esc(META.title||'Report')}</div><div class="pc-meta">${esc([META.client,META.engagement,META.date,META.ref].filter(Boolean).join(' · '))}</div>${(MK.legend||[]).length?`<div class="mlegend" style="margin-top:10px">${MK.legend.map(([l,bg,fg])=>`<span class="lv" style="background:${safeColor(bg)||'#e2e8f0'};color:${safeColor(fg)||'#0f172a'}">${esc(l)}</span>`).join('')}</div>`:''}${MK.dist?`<div class="dist-block">${esc(MK.dist)}</div>`:''}`;

 // text pages from the layout
 $('#pages').outerHTML=PAGES.map((p,i)=>`<section class="view" id="page-${i}" aria-labelledby="h-page-${i}"><div class="eyebrow">Section</div><h2 class="page-h" id="h-page-${i}">${pm(p)}${esc(p.title)}</h2><div class="card pad"><div class="md">${p.html}</div></div></section>`).join('');
 // drop views this report doesn't have; order the rest as the nav (print follows DOM order)
 const main=$('#main');
 $$('.view').forEach(v=>{ if(!HAS.has(v.id)) v.remove(); });
 VIEWS.forEach(v=>{ const el=document.getElementById(v.view); if(el) main.appendChild(el);
   const h=el&&el.querySelector('.page-h'); if(h&&v.view!=='overview'&&!v.page){ h.innerHTML=pm(v.mark)+esc(v.title); } });
 $('#sidenav').innerHTML='<div class="eyebrow">Contents</div>'+VIEWS.map(v=>`<a class="nav" href="#${v.view}" data-view="${v.view}">${svgIcon(v.icon)}<span>${esc(v.title)}</span>${v.count!=null?`<span class="ct" aria-label="${v.count} items">${v.count}</span>`:''}</a>`).join('');
})();

/* ===== overview ===== */
(function overview(){
 const total=FINDINGS.length, counts={critical:0,high:0,medium:0,low:0,info:0}; FINDINGS.forEach(f=>counts[f.sev]++);
 const agg=pm(MK.agg);
 $('#metagrid').innerHTML=(META.fields||[]).map(f=>`<div><div class="k">${esc(f[0])}</div><div class="v">${safeColor(f[2])?`<span class="mlegend"><span class="lv" style="background:${f[2]};color:${safeColor(MK.fg)||'#fff'}">${esc(f[1])}</span></span>`:esc(f[1])}</div></div>`).join('');
 const sum=R.summary; const os=$('#ov-summary');
 if(sum){ os.innerHTML=`<h3 style="font-size:15px;margin-bottom:6px">${pm(sum)}${esc(sum.title)}</h3>${sum.html}`; } else os.remove();
 if(!HAS.has('findings')){
   $('#riskcard').remove(); $('#hero').classList.add('solo'); ['#tiles','#ov-charts','#toprisk-card'].forEach(s=>$(s).remove());
   $('#ov-sub').textContent=TC.length?`${plural(TC.length,'test case')} in this report.`:'';
   if(sum){ const c=document.createElement('div'); c.className='card pad'; c.style.marginBottom='16px'; c.innerHTML=os.outerHTML; $('#hero').before(c); }
   return;
 }
 $('#ov-sub').textContent=`${plural(total,'finding')} in this report${ASSETS.length?`, across ${plural(ASSETS.length,'asset')}`:''}.`;
 const rating=(RISK.rating||'').toLowerCase(), rw=$('.risk-word');
 if(rating){ rw.textContent=RISK.rating; rw.style.color=`var(--sev-${rating})`; $('#riskcard').style.setProperty('--rc',`var(--sev-${rating})`);
   $('.risk-cap').textContent=`Highest severity among ${plural(total,'finding')}`; }
 else { rw.textContent='No findings'; rw.style.color='var(--ok)'; $('.risk-cap').textContent='Nothing was reported in this engagement.'; }
 $('#riskscore').innerHTML=RISK.score!=null?`${esc(RISK.model||'Score')} up to <b>${(+RISK.score).toFixed(1)}</b>`:'';
 $('#sevbar').setAttribute('role','img'); $('#sevbar').setAttribute('aria-label','Severity mix: '+SEV_ORDER.filter(k=>counts[k]).map(k=>counts[k]+' '+k).join(', '));
 $('#sevbar').innerHTML=SEV_ORDER.filter(k=>counts[k]).map(k=>`<span style="width:${counts[k]/total*100}%;background:var(--sev-${k})" title="${counts[k]} ${k}"></span>`).join('');
 $('#sevlegend').innerHTML=SEV_ORDER.filter(k=>counts[k]).map(k=>`<span class="sl"><i style="background:var(--sev-${k})"></i>${cap1(k)} <b>${counts[k]}</b></span>`).join('');
 const fixed=FINDINGS.filter(f=>f.status==='remediated').length, ts=R.tcStats;
 const metrics=[['Findings',total,'var(--ink)'],['Assets affected',ASSETS.length,'var(--ent-asset)']]
   .concat(ts?[['Tests executed',ts.executed,'var(--ent-testcase)']]:[]).concat([['Remediated',fixed,'var(--ok)']]);
 $('#risk-metrics').innerHTML=metrics.map(([l,n,c])=>`<div><div class="rm-n" style="color:${c}">${n}</div><div class="rm-l">${l}</div></div>`).join('');
 $('#tiles').innerHTML=Object.entries(counts).map(([k,v])=>`<button type="button" class="tile" data-jump="${k}" style="--sev:var(--sev-${k})" aria-label="${v} ${k} — show these findings"><div class="n tnum">${v}</div><div class="l">${cap1(k)}</div></button>`).join('');
 // aggregates carry the highest mark of what they summarise
 $$('#ov-charts h3, #toprisk-card h3').forEach(h=>h.insertAdjacentHTML('afterbegin',agg));
 const rows=ASSETS.map(a=>({n:a.n,total:Object.values(a.sevs).reduce((x,y)=>x+y,0),sevs:a.sevs})).sort((x,y)=>y.total-x.total).slice(0,12);
 const max=Math.max(1,...rows.map(r=>r.total));
 $('#assetbars').innerHTML=rows.length?rows.map(r=>`<div class="abar" role="button" tabindex="0" data-jump-asset="${esc(r.n)}"><div class="ab-top"><span class="ab-name mono">${esc(r.n)}</span><span class="ab-ct tnum">${plural(r.total,'finding')}</span></div><span class="sr-only">${esc(SEV_ORDER.filter(k=>r.sevs[k]).map(k=>r.sevs[k]+' '+k).join(', '))}</span><div class="ab-track" aria-hidden="true">${SEV_ORDER.filter(k=>r.sevs[k]).map(k=>`<span style="width:${r.sevs[k]/max*100}%;background:var(--sev-${k})" title="${r.sevs[k]} ${k}"></span>`).join('')}</div></div>`).join(''):'<div class="sub" style="margin:0">No assets are linked to these findings.</div>';
 const bar=(label,n,of,color,txt,lc)=>`<div class="bar"><span class="bl"${lc?` style="color:${lc}"`:''}>${label}</span><div class="track"><div class="fill" style="width:${of?Math.round(100*n/of):0}%;background:${color}"></div></div><span class="bv tnum">${txt}</span></div>`;
 const pct=n=>total?Math.round(100*n/total):0, by=g=>FINDINGS.filter(f=>f.status===g).length;
 const prog=by('progress'), acc=by('accepted'), open=total-fixed-prog-acc;
 $('#remedhint').textContent=`${fixed} of ${total} remediated`;
 $('#remedbars').innerHTML=[['Remediated',fixed,'var(--ok)'],['In progress',prog,'var(--warn)'],['Open',open,'var(--open)']].concat(acc?[['Risk accepted',acc,'var(--ink-muted)']]:[])
   .map(([l,n,c])=>bar(l,n,total,c,`${n} · ${pct(n)}%`)).join('');
 $('#retestbars').innerHTML=SEV_ORDER.map(sev=>{const all=FINDINGS.filter(f=>f.sev===sev); if(!all.length) return '';
   const done=all.filter(f=>f.status==='remediated').length;
   return bar(cap1(sev),done,all.length,`var(--sev-${sev})`,`${done} / ${all.length}`,`var(--sev-${sev})`);}).join('')||'<div class="sub" style="margin:0">No findings.</div>';
 const top=[...FINDINGS].filter(f=>f.sev!=='info').sort((a,b)=>SEV[b.sev].r-SEV[a.sev].r||b.cvss-a.cvss).slice(0,5);
 if(top.length) $('#toprisk').innerHTML=top.map((f,i)=>`<div class="tr" role="button" tabindex="0" data-open="${esc(f.id)}"><span class="rank tnum">${i+1}</span><span class="chip ${f.sev}">${f.sev}</span><span class="tr-t">${pm(f)}${esc(f.title)}</span><span class="cv tnum">${esc(scoreTxt(f))}</span></div>`).join('');
 else $('#toprisk-card').remove();
})();

/* ===== findings: built once, filtered and re-ordered in place ===== */
let sevFilter=new Set(), openOnly=false, sortBy='id', q='';
function findingHTML(f){
 const secs=[];
 if(f.desc) secs.push(`<div class="fsec"><span class="lbl">Description</span><div class="md">${f.desc}</div></div>`);
 if(f.impact) secs.push(`<div class="fsec"><span class="lbl">Impact</span><div class="md">${f.impact}</div></div>`);
 if(f.assets&&f.assets.length) secs.push(`<div class="fsec"><span class="lbl">Affected assets</span><div class="assettags">${f.assets.map(a=>`<span class="atag">${esc(a)}</span>`).join('')}</div></div>`);
 if(HAS.has('attack')&&(TC.some(t=>(t.finds||[]).includes(f.id))||CHAIN.some(c=>c.s===f.id||c.t===f.id))) secs.push(`<div class="fsec"><span class="lbl">Attack path — how this was reached</span><div class="graphwrap fpath" data-fpath="${esc(f.id)}"></div></div>`);
 if(f.cvss||f.outcome||(f.vec&&f.vec!=='—')) secs.push(`<div class="fsec depth-tech"><span class="lbl">${esc(f.model||'Score')} · ${esc(scoreTxt(f))}${f.cat?' · '+esc(f.cat):''}</span>${cvssBreak(f.vec)}</div>`);
 if(f.steps) secs.push(`<div class="fsec depth-tech"><span class="lbl">Steps to reproduce</span><div class="md">${f.steps}</div></div>`);
 if(f.tech) secs.push(`<div class="fsec depth-tech"><span class="lbl">Technical detail</span><div class="md">${f.tech}</div></div>`);
 {const evi=(f.ev||[]).filter(e=>e.img), evf=(f.ev||[]).filter(e=>!e.img);
 if(evi.length) secs.push(`<div class="fsec"><span class="lbl">Evidence</span><div class="ev-thumbs">${evi.map(e=>`<figure class="ev-thumb" role="button" tabindex="0" data-ev style="margin:0"><img src="${e.img}" alt="${esc(e.cap||'Evidence')}"><figcaption class="cap">${pm(e)}${esc(e.cap||f.id)}${e.fn?`<br><span class="mono">${esc(e.fn)}</span>`:''}</figcaption></figure>`).join('')}</div></div>`);
 if(evf.length) secs.push(`<div class="fsec"><span class="lbl">Attached files</span><div class="assettags">${evf.map(e=>`<span class="atag">${pm(e)}${esc(e.file)}${e.cap&&e.cap!==e.file?' — '+esc(e.cap):''}</span>`).join('')}</div></div>`);}
 if(f.remed) secs.push(`<div class="fsec remed"><span class="lbl" style="color:var(--ok)">Remediation</span><div class="md">${f.remed}</div></div>`);
 if(f.refs_html) secs.push(`<div class="fsec"><span class="lbl">References</span><div class="md">${f.refs_html}</div></div>`);
 (f.custom||[]).forEach(r=>secs.push(`<div class="fsec"><span class="lbl">${esc(r[0])}</span><div>${esc(r[1])}</div></div>`));
 const body='fb-'+esc(f.id);
 return `<article class="finding" id="f-${esc(f.id)}" data-id="${esc(f.id)}" style="--sev:var(--sev-${f.sev})">
   <h3 class="f-h" style="margin:0;font:inherit"><button type="button" class="f-head" aria-expanded="false" aria-controls="${body}"><span class="f-id">${esc(f.id)}</span><span class="chip ${f.sev}">${f.sev}</span>
     <span class="f-title">${pm(f)}${esc(f.title)}</span>
     <span class="pill ${pillClass(f.status)}">${esc(f.slabel||cap1(f.status))}</span>
     <span class="f-cvss tnum">${esc(scoreTxt(f))}</span>
     <span class="f-caret">${svgIcon('chevron-right','width="16" height="16"')}</span></button></h3>
   <div class="f-body" id="${body}"><div class="f-sections">${secs.join('')}</div></div></article>`;
}
const FNODES={};
(function(){ const box=$('#flist'); if(!box) return;
 box.innerHTML=FINDINGS.map(findingHTML).join('')+'<div class="card pad" id="fempty" style="text-align:center;color:var(--ink-muted)" hidden>No findings match those filters.</div>';
 FINDINGS.forEach(f=>FNODES[f.id]=document.getElementById('f-'+f.id));
})();
function renderFindings(){
 const box=$('#flist'); if(!box) return;
 const order=FINDINGS.map(f=>f.id), idx=Object.fromEntries(order.map((id,i)=>[id,i]));
 const by={id:(a,b)=>idx[a.id]-idx[b.id], sev:(a,b)=>SEV[b.sev].r-SEV[a.sev].r||idx[a.id]-idx[b.id], cvss:(a,b)=>b.cvss-a.cvss||idx[a.id]-idx[b.id],
   status:(a,b)=>STATUS_GROUPS.indexOf(a.status)-STATUS_GROUPS.indexOf(b.status)||idx[a.id]-idx[b.id]}[sortBy];
 let shown=0;
 [...FINDINGS].sort(by).forEach(f=>{const el=FNODES[f.id];
   let ok=!(sevFilter.size&&!sevFilter.has(f.sev)) && !(openOnly&&(f.status==='remediated'||f.status==='accepted'));
   if(ok&&q){const hay=(f.id+' '+f.title+' '+f.assets.join(' ')+' '+(f.cat||'')+' '+(f.slabel||'')).toLowerCase(); ok=hay.includes(q);}
   el.hidden=!ok; if(ok)shown++; box.appendChild(el);});
 const empty=$('#fempty'); box.appendChild(empty); empty.hidden=shown>0;
 $('#fcount').textContent=`${shown} of ${FINDINGS.length} findings shown`;
}
function setSevFilter(k){sevFilter=new Set([k]); openOnly=false; $$('#fchips .fchip').forEach(c=>c.setAttribute('aria-pressed',c.dataset.sev===k)); renderFindings();}
renderFindings();
function ensureFpath(fin){const box=fin&&fin.querySelector('[data-fpath]'); if(box&&!box.dataset.done){renderGraph(box,findingSubgraph(box.dataset.fpath),true); box.dataset.done='1';}}
function setOpen(fin,open){fin.classList.toggle('open',open); fin.querySelector('.f-head').setAttribute('aria-expanded',open); if(open)ensureFpath(fin);}

/* ===== cleanup ===== */
if($('#cleantable')) $('#cleantable').innerHTML=`<thead><tr><th>${pm(MK.agg)}Artifact</th><th>Type</th><th>Location</th><th>Linked to</th><th>Status</th></tr></thead><tbody>${CLEANUP.map((c,i)=>`<tr id="cleanup-${i}"><td><div style="font-weight:600">${pm(c)}${esc(c.t)}</div>${c.note?`<div class="md" style="color:var(--ink-muted);font-size:12.5px">${c.note}</div>`:''}${c.notes?`<div class="md" style="color:var(--ink-muted);font-size:12.5px;margin-top:6px"><b>Cleanup notes</b>${c.notes}</div>`:''}</td><td>${esc(c.type)}</td><td class="mono" style="font-size:12.5px">${esc(c.sys)}</td><td>${(c.findings||[]).map(x=>`<span class="tc-find" role="button" tabindex="0" style="color:var(--sev-${esc((FMAP[x]||{}).sev||'info')})" data-open="${esc(x)}">${esc(x)}</span>`).join(' ')}${(c.assets||[]).length?`<div class="mono" style="font-size:12px;margin-top:4px">${(c.assets||[]).map(esc).join(', ')}</div>`:''}</td><td><span class="pill ${['remediated','progress'].includes(c.group)?c.group:'open'}">${esc(c.status)}</span></td></tr>`).join('')}</tbody>`;

/* ===== assets ===== */
if($('#assettable')) $('#assettable').innerHTML=`<thead><tr><th>${pm(MK.agg)}Asset</th><th>Type</th><th>Findings by severity</th><th>Highest</th></tr></thead><tbody>${ASSETS.map(a=>{const hi=SEV_ORDER.find(k=>a.sevs[k]);return `<tr data-asset="${esc(a.n)}"><td class="mono" style="font-weight:600">${esc(a.n)}</td><td>${esc(a.type)}</td><td><div style="display:flex;gap:5px;flex-wrap:wrap">${SEV_ORDER.filter(k=>a.sevs[k]).map(k=>`<span class="chip ${k}">${a.sevs[k]} ${k}</span>`).join('')}</div></td><td><span class="chip ${hi}">${hi}</span></td></tr>`;}).join('')}</tbody>`;

/* ===== test cases (hierarchical) ===== */
(function(){ if(!$('#tclist')) return;
 const ts=R.tcStats||{total:TC.length,executed:0,passed:0,failed:0,detected:0}, found=new Set(TC.flatMap(t=>t.finds||[])).size;
 const det=TC.some(t=>t.detect);
 $('#tc-tiles').innerHTML=[['Total',ts.total,'var(--ink-muted)'],['Executed',ts.executed,'var(--sev-low)'],['Passed',ts.passed,'var(--ok)'],['Failed',ts.failed,'var(--sev-critical)']]
   .concat(HAS.has('findings')?[['Findings linked',found,'var(--brand)']]:[]).concat(det?[['Detected',ts.detected,'var(--ent-testcase)']]:[])
   .map(([l,n,c])=>`<div class="tile" style="--sev:${c}; cursor:default"><div class="n tnum">${n}</div><div class="l">${l}</div></div>`).join('');
 const kids=pid=>TC.filter(t=>t.parent===pid);
 const sm={Pass:['pass','Pass'],Fail:['fail','Fail'],Executed:['exec','Executed'],'Not Executed':['notrun','Not run']};
 const row=(t,depth)=>{const[cls,lab]=sm[t.status]||['notrun',t.status];
   const finds=(t.finds||[]).filter(fid=>FMAP[fid]).map(fid=>`<span class="tc-find" role="button" tabindex="0" style="color:var(--sev-${FMAP[fid].sev})" data-open="${esc(fid)}">${svgIcon('bug','width="12" height="12"')} ${esc(fid)}</span>`).join('');
   const blk=(l,h)=>h?`<div class="tcd"><span class="tcd-l">${l}</span><div class="md">${h}</div></div>`:'';
   const pair=(t.expected||t.actual)?`<div class="tcd-2col">${blk('Expected result',t.expected||'—')}${blk('Actual result',t.actual||'—')}</div>`:'';
   const inner=blk('Steps performed',t.steps)+pair+blk('Operator notes',t.notes);
   const detail=inner?`<div class="tc-detail depth-tech">${inner}</div>`:'';
   const meta=[t.num?('#'+t.num):'',t.cat||'',(t.assets||[]).join(', ')].filter(Boolean).map(esc).join(' · ');
   return `<div class="tc-item" id="tc-${esc(t.id)}" style="margin-left:${Math.min(depth,6)*24}px"><span class="tcstat ${cls}">${esc(lab)}</span>
     <div style="flex:1;min-width:0"><div class="tc-title">${pm(t)}${esc(t.label)}${t.detect?` <span class="tc-detect ${esc(t.dout)}">${esc(t.detect)}</span>`:''}</div>${meta?`<div class="tc-meta">${meta}</div>`:''}<div class="tc-desc md">${t.desc||''}</div>${finds?`<div class="tc-finds">${finds}</div>`:''}${detail}</div></div>`
     + kids(t.id).map(c=>row(c,depth+1)).join('');};
 $('#tclist').innerHTML=TC.filter(t=>!t.parent).map(t=>row(t,0)).join('')||'<div class="sub" style="margin:0">No test cases.</div>';
})();

/* ===== evidence gallery ===== */
if($('#gallery')) $('#gallery').innerHTML=IMAGES.map(({e,f})=>`<figure class="gcard" role="button" tabindex="0" data-ev style="margin:0"><img src="${e.img}" alt="${esc(e.cap||'Evidence')}"><figcaption class="gm"><div class="gt">${pm(e)}${esc(f.id)}</div><div class="gs">${esc(e.cap||f.title)}</div></figcaption></figure>`).join('');

/* ===== attack narrative ===== */
if(HAS.has('attack')){
 const G=buildGraph();
 if(G.edges.length){ renderGraph($('#agraph-full'),G,false);
   const wrap=$('#agraph-full').closest('.graphwrap');
   wrap.insertAdjacentHTML('beforebegin',`<div class="gzoom" role="group" aria-label="Zoom"><button type="button" data-z="0.8" aria-label="Zoom out">−</button><span class="gz-level" aria-live="polite">100%</span><button type="button" data-z="1.25" aria-label="Zoom in">+</button><button type="button" data-z="0">Fit</button><button type="button" data-z="reset">100%</button><span class="hint">drag, arrow keys or ctrl+wheel</span></div>`);
   wrap.previousElementSibling.addEventListener('click',e=>{const b=e.target.closest('[data-z]'); if(!b)return; const svg=wrap.querySelector('svg.agraph');
     if(b.dataset.z==='reset') zoomGraph(wrap,1/(+(svg.dataset.z||1))); else zoomGraph(wrap,+b.dataset.z);});
   if(G.nodes.length>40) requestAnimationFrame(()=>zoomGraph(wrap,0));
   $('#chain-h').insertAdjacentHTML('beforebegin',`<details class="gtext"><summary>The graph as text (${plural(G.edges.length,'connection')})</summary><ul>${graphText(G)}</ul></details>`); }
 else { const w=$('#agraph-full').closest('.graphwrap'); w.outerHTML='<div class="card pad sub" style="margin:0">No connections between test cases, findings and assets are recorded for this engagement.</div>'; $$('#attack .glegend').forEach(x=>x.remove()); }
 if(!CHAIN.length){ $('#chain-card').remove(); $('#chain-h').remove(); }
 else {
   const chainLabel=id=>{const f=FMAP[id]; if(f) return f.id+' · '+f.title; const t=TCMAP[id]; if(t) return t.label; const v=VMAP[id]; return v?v.label:id;};
   $('#chain').innerHTML=CHAIN.map((s,i)=>{const fs=[s.s,s.t].map(id=>FMAP[id]).filter(Boolean);
     return `<li class="step"><div class="step-n"><div class="step-dot" aria-hidden="true">${i+1}</div><div class="step-line"></div></div><div class="step-c"><h4>${esc(chainLabel(s.s))} → ${esc(chainLabel(s.t))}</h4>${s.note?`<p class="st-x">${esc(s.note)}</p>`:''}<div class="st-meta">${fs.map(f=>`<span class="chip ${esc(f.sev)}" role="button" tabindex="0" style="cursor:pointer" data-open="${esc(f.id)}">${esc(f.id)}</span>`).join('')}</div></div></li>`;}).join('');
 }
}

/* ===== about this file: build facts, what the file can do, integrity ===== */
// SHA-256 without crypto.subtle (absent at a null origin, e.g. a sandboxed preview).
function sha256js(m){
 const K=new Uint32Array([0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
 const l=m.length, nb=((l+72)>>6)<<6, buf=new Uint8Array(nb); buf.set(m); buf[l]=0x80;
 const dv=new DataView(buf.buffer), bits=l*8; dv.setUint32(nb-4,bits>>>0); dv.setUint32(nb-8,Math.floor(bits/4294967296));
 const H=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]), W=new Uint32Array(64);
 const rr=(x,n)=>(x>>>n)|(x<<(32-n));
 for(let o=0;o<nb;o+=64){
  for(let i=0;i<16;i++) W[i]=dv.getUint32(o+i*4);
  for(let i=16;i<64;i++){const x=W[i-15],y=W[i-2]; W[i]=W[i-16]+(rr(x,7)^rr(x,18)^(x>>>3))+W[i-7]+(rr(y,17)^rr(y,19)^(y>>>10));}
  let a=H[0],b=H[1],c=H[2],d=H[3],e=H[4],f=H[5],g=H[6],h=H[7];
  for(let i=0;i<64;i++){const t1=(h+(rr(e,6)^rr(e,11)^rr(e,25))+((e&f)^(~e&g))+K[i]+W[i])|0, t2=((rr(a,2)^rr(a,13)^rr(a,22))+((a&b)^(a&c)^(b&c)))|0;
   h=g; g=f; f=e; e=(d+t1)|0; d=c; c=b; b=a; a=(t1+t2)|0;}
  H[0]+=a; H[1]+=b; H[2]+=c; H[3]+=d; H[4]+=e; H[5]+=f; H[6]+=g; H[7]+=h;
 }
 return [...H].map(x=>x.toString(16).padStart(8,'0')).join('');
}
async function sha256hex(text){ const bytes=new TextEncoder().encode(text);
 try{ if(window.crypto&&crypto.subtle&&window.isSecureContext){ const d=await crypto.subtle.digest('SHA-256',bytes); return [...new Uint8Array(d)].map(x=>x.toString(16).padStart(2,'0')).join(''); } }catch(e){}
 return sha256js(bytes); }
function payloadText(){ const a='window.__REPORT__ = ', b=';\nwindow.__MANIFEST__ = ';
 const i=SRC.indexOf(a), j=SRC.indexOf(b); return (i<0||j<i)?null:SRC.slice(i+a.length,j); }
const fmtBytes=n=>n==null?'—':n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB';
let aboutDone=false;
function renderAbout(){ if(aboutDone||!$('#about-body'))return; aboutDone=true; const M=MANIFEST||{};
 const csp=($('meta[http-equiv="Content-Security-Policy"]')||{}).content||'';
 const sig=$('meta[name="redwire-signature"]'), kid=sig?(sig.content.split(' ')[1]||''):'';
 const c=M.counts||{};
 const facts=[['Report id',M.report_id],['Generated',M.generated_at?M.generated_at.replace('T',' ').replace('Z',' UTC'):META.date],['Generator',M.generator||('RedWire '+(META.version||''))],
   ['Engagement',M.engagement],['Client',M.client],['Layout',M.layout],['Theme',M.theme],['Marking profile',M.marking_profile],
   ['Contents',[plural(c.findings||0,'finding'),plural(c.testcases||0,'test case'),plural(c.cleanup||0,'cleanup artifact'),plural(c.evidence||0,'evidence file')].join(' · ')]]
   .filter(r=>r[1]);
 const ev=(M.evidence||[]);
 $('#about-body').innerHTML=`
  <h3>What this file can do</h3>
  <p>Everything in this report is inside this one file: text, images and fonts. It makes no network requests and loads nothing from anywhere else. The only code it runs is RedWire's viewer, and the file's own security policy pins that code by hash, so the browser refuses any other script, including anything hidden in the report's text.</p>
  <p class="sub">Content-Security-Policy in this file:</p><pre class="mono about-csp">${esc(csp||'(missing — this file was changed after it was generated)')}</pre>
  <h3>Build</h3><div class="about-kv">${facts.map(r=>`<div class="k">${esc(r[0])}</div><div class="v">${esc(r[1])}</div>`).join('')}</div>
  <h3>Integrity</h3>
  <p id="about-check" role="status">${MANIFEST?'Checking the report data against its manifest…':'This file has no manifest (it predates RedWire 2.2, or was altered).'}</p>
  <p class="sub">This check catches damage and partial edits. Someone who deliberately edits the file can also edit its manifest, so it does not prove where the file came from.</p>
  ${kid?`<p><b>Signed</b> by key <span class="mono">${esc(kid)}</span>. The signature covers every byte of this file. To check it, run <span class="mono">python3 verify_html_report.py &lt;this file&gt; --key &lt;public key&gt;</span>. Ask the sender for the script and for the public key from their RedWire instance.</p>`
     :`<p><b>Not signed.</b> To confirm this is the file the sender produced, ask them for its SHA-256 (RedWire records it when a report is generated) and compare it with <span class="mono">sha256sum</span>, or <span class="mono">Get-FileHash</span> on Windows.</p>`}
  ${ev.length?`<h3>Evidence files</h3><div class="tbl-wrap"><table class="data"><thead><tr><th>Finding</th><th>File</th><th>Size</th><th>SHA-256</th></tr></thead><tbody>${ev.map(e=>`<tr><td class="mono">${esc(e.finding)}</td><td>${esc(e.name||'—')}</td><td class="tnum">${fmtBytes(e.bytes)}</td><td class="mono about-hash">${e.sha256?esc(e.sha256):`<span class="sub">${e.embedded?'—':'listed only, not in this file'}</span>`}</td></tr>`).join('')}</tbody></table></div>`:''}`;
 if(!MANIFEST) return;
 const txt=payloadText(), out=$('#about-check');
 if(txt==null){ out.innerHTML='<b class="bad">Report data not found where the manifest expects it.</b> The file was changed after it was generated.'; return; }
 sha256hex(txt).then(h=>{ out.innerHTML=h===M.payload_sha256
   ?`<b class="good">✓ Report data matches its manifest.</b> <span class="sub">SHA-256 <span class="mono about-hash">${esc(h)}</span></span>`
   :`<b class="bad">✗ Report data does not match its manifest.</b> The file was changed or damaged after it was generated. Ask the sender for a fresh copy.`; });
}

/* ===== routing: #view, #findings/F07, #testcases/T3, #assets/<name>, #cleanup/<i> ===== */
function show(view){ if(!HAS.has(view)) view='overview'; if(view==='about') renderAbout();
 $$('.view').forEach(v=>v.classList.toggle('active',v.id===view));
 $$('.side .nav').forEach(n=>{const on=n.dataset.view===view; n.classList.toggle('active',on); if(on)n.setAttribute('aria-current','page'); else n.removeAttribute('aria-current');});
 return view; }
function flash(el){ if(!el)return; el.scrollIntoView({behavior:'smooth',block:'center'}); el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); }
let lastRoute=null;
function readHash(){ try{ return decodeURIComponent((location.hash||'').slice(1)); }catch(e){ return ''; } }
function route(h){
 if(h===undefined) h=readHash(); lastRoute=h;
 const [view,...rest]=h.split('/'); const id=rest.join('/');
 // an in-page anchor (footnotes) rather than a view
 if(view&&!HAS.has(view)){ const el=document.getElementById(view); if(el){ el.scrollIntoView({behavior:'smooth',block:'center'}); return; } }
 const v=show(view||'overview');
 if(!id){ window.scrollTo(0,0); requestAnimationFrame(()=>window.scrollTo(0,0)); return; }
 setTimeout(()=>{
   if(v==='findings'){ const el=FNODES[id]; if(el){ if(el.hidden){sevFilter.clear(); openOnly=false; q=''; $('#fsearch').value=''; $$('#fchips .fchip').forEach(c=>c.setAttribute('aria-pressed','false')); renderFindings();}
       setOpen(el,true); el.scrollIntoView({behavior:'smooth',block:'start'}); el.querySelector('.f-head').focus({preventScroll:true}); } }
   else if(v==='testcases') flash(document.getElementById('tc-'+id));
   else if(v==='cleanup') flash(document.getElementById('cleanup-'+id));
   else if(v==='assets') flash($$('#assettable tr[data-asset]').find(r=>r.dataset.asset===id));
 },40);
}
// Route directly; the hash is kept for deep links and reloads but not relied
// on (a sandboxed preview frame may not deliver hashchange).
// (In the app's blob: preview a hash change is a refused navigation.)
const CAN_HASH=location.protocol!=='blob:';
function nav(hash){ if(CAN_HASH){ try{ if(readHash()!==hash) location.hash=hash; }catch(e){} } if(lastRoute!==hash) route(hash); }
window.addEventListener('hashchange',()=>{ const h=readHash(); if(h!==lastRoute) route(h); });

/* ===== interactions ===== */
let lbReturn=null;
function openLightbox(fig){ const im=fig.querySelector('img'); if(!im)return; lbReturn=fig;
 const big=document.createElement('img'); big.src=im.getAttribute('src'); big.alt=im.alt; $('#lbimg').replaceChildren(big);
 $('#lbcap').innerHTML=(fig.querySelector('figcaption')||{}).innerHTML||esc(im.alt);
 $('#lightbox').classList.add('show'); $('#lbclose').focus(); }
function closeLightbox(){ if(!$('#lightbox').classList.contains('show'))return; $('#lightbox').classList.remove('show'); if(lbReturn)lbReturn.focus(); lbReturn=null; }
document.addEventListener('click',e=>{
 const a=e.target.closest('a[href^="#"]'); if(a){ e.preventDefault(); nav(decodeURIComponent(a.getAttribute('href').slice(1))); return; }
 const jump=e.target.closest('[data-jump]'); if(jump){nav('findings'); setSevFilter(jump.dataset.jump); return;}
 const ja=e.target.closest('[data-jump-asset]'); if(ja){nav('assets/'+encodeURIComponent(ja.dataset.jumpAsset)); return;}
 const open=e.target.closest('[data-open]'); if(open){nav('findings/'+open.dataset.open); return;}
 const head=e.target.closest('.f-head'); if(head){const fin=head.closest('.finding'); setOpen(fin,!fin.classList.contains('open')); return;}
 const evc=e.target.closest('[data-ev]'); if(evc){openLightbox(evc); return;}
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){ closeLightbox(); hidePop(); return; }
 if($('#lightbox').classList.contains('show')&&e.key==='Tab'){ e.preventDefault(); $('#lbclose').focus(); return; }
 if((e.key==='Enter'||e.key===' ')&&e.target.matches&&e.target.matches('[role=button]:not(button)')){ e.preventDefault(); e.target.dispatchEvent(new MouseEvent('click',{bubbles:true})); }
});
$('#lbclose').onclick=closeLightbox;
$('#lightbox').onclick=e=>{if(e.target.id==='lightbox')closeLightbox();};

if($('#fsearch')){
 $('#fsearch').oninput=e=>{q=e.target.value.trim().toLowerCase(); renderFindings();};
 $('#fsort').onchange=e=>{sortBy=e.target.value; renderFindings();};
 $$('#fchips .fchip').forEach(c=>c.onclick=()=>{
  if(c.dataset.sev){const k=c.dataset.sev; const on=c.getAttribute('aria-pressed')==='true'; if(on)sevFilter.delete(k);else sevFilter.add(k); c.setAttribute('aria-pressed',!on);}
  else{openOnly=!openOnly; c.setAttribute('aria-pressed',openOnly);}
  renderFindings();
 });
}

/* audience lens: how much technical depth is shown on screen (print shows all) */
function setAud(a){document.body.dataset.audience=a; $$('.aud button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.aud===a));}
$$('.aud button').forEach(b=>b.onclick=()=>setAud(b.dataset.aud));
setAud('exec');
$('#themebtn').onclick=()=>{const r=document.documentElement; r.dataset.reportTheme=r.dataset.reportTheme==='light'?'dark':'light';};

/* print: every finding's attack path drawn (they are otherwise drawn on first open) */
function preparePrint(){ Object.values(FNODES).forEach(ensureFpath); document.querySelectorAll('details.gtext').forEach(d=>d.open=true); }
window.addEventListener('beforeprint',preparePrint);
try{ matchMedia('print').addEventListener('change',e=>{ if(e.matches) preparePrint(); }); }catch(e){}
try{ matchMedia('print').addEventListener('change',m=>{ if(m.matches) preparePrint(); }); }catch(e){}

stampIcons();

/* sticky offsets from the real banner / bottom bar heights */
function sizeChrome(){const r=document.documentElement, top=$('#banner-top'), bb=$('#bottombar');
 r.style.setProperty('--banner-h',(top&&!top.hidden?top.offsetHeight:0)+'px');
 r.style.setProperty('--botbar',(getComputedStyle(bb).position==='fixed'?bb.offsetHeight:0)+'px');}
sizeChrome(); window.addEventListener('resize',sizeChrome);
if(document.fonts&&document.fonts.ready) document.fonts.ready.then(sizeChrome);
route();
// the browser's own jump to an element whose id matches the hash comes after
// load; a view hash should open at the top of that view instead
window.addEventListener('load',()=>{ if(!(location.hash||'').includes('/')) window.scrollTo(0,0); });
