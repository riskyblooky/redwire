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

/* ===== "at or below" view: ?ceiling=<level> drops every portion marked above
   that level before anything renders, and recomputes the banner, counts and
   figures from what is left. The hidden portions are still inside the file. ===== */
const CEIL=(function(){
 let want=''; try{ want=new URLSearchParams(location.search).get('ceiling')||''; }catch(e){}
 const M=R.marking||{}, L=M.levels||[]; if(!want||!L.length) return null;
 const rank=Object.fromEntries(L.map(l=>[l[0],l[2]])), topR=Math.max(...L.map(l=>l[2]));
 if(!(want in rank)) return null;
 const cr=rank[want], rk=lv=>lv==null?-1:(lv in rank?rank[lv]:topR+1);
 const ok=o=>rk(o&&o.lv)<=cr;
 const hid={findings:0,evidence:0,testcases:0,cleanup:0,sections:0};
 const F=(R.findings||[]).filter(f=>ok(f)||(hid.findings++,false));
 F.forEach(f=>{ f.ev=(f.ev||[]).filter(e=>ok(e)||(hid.evidence++,false)); });
 const fids=new Set(F.map(f=>f.id));
 const T=(R.testcases||[]).filter(t=>ok(t)||(hid.testcases++,false));
 T.forEach(t=>{ t.ev=(t.ev||[]).filter(e=>ok(e)||(hid.evidence++,false)); });
 const tids=new Set(T.map(t=>t.id));
 T.forEach(t=>{ t.finds=(t.finds||[]).filter(x=>fids.has(x)); if(t.parent&&!tids.has(t.parent)) t.parent=null; });
 const C=(R.cleanup||[]).filter(c=>ok(c)||(hid.cleanup++,false));
 // a layout with no findings block carries counts only: rows above the ceiling go too
 if(Array.isArray(R.tally)) R.tally=R.tally.filter(x=>ok(x)||(hid.findings+=x.n,false));
 C.forEach(c=>{ c.findings=(c.findings||[]).filter(x=>fids.has(x)); });
 R.pages=(R.pages||[]).map(pg=>ok(pg)?pg:(hid.sections++,null));
 if(R.summary&&!ok(R.summary)){ R.summary=null; hid.sections++; }
 const vids=new Set((R.chainVault||[]).map(v=>v.id));
 R.chain=(R.chain||[]).filter(c=>[c.s,c.t].every(x=>fids.has(x)||tids.has(x)||vids.has(x)));
 const atype=Object.fromEntries((R.assets||[]).map(a=>[a.n,a.type])), am={};
 F.forEach(f=>f.assets.forEach(n=>{ const d=am[n]=am[n]||{n,type:atype[n]||'',sevs:{}}; d.sevs[f.sev]=(d.sevs[f.sev]||0)+1; }));
 R.findings=F; R.testcases=T; R.cleanup=C; R.assets=Object.values(am);
 const order=['critical','high','medium','low','info'], top1=order.find(k=>F.some(f=>f.sev===k));
 const numeric=F.filter(f=>f.num!==false&&f.cvss);
 R.risk={rating:top1?top1.toUpperCase():null, score:numeric.length?Math.max(...numeric.map(f=>f.cvss)):null,
   model:numeric.length?(R.risk||{}).model:null, n:F.length};
 if(R.tcStats){ const cnt=fn=>T.filter(fn).length;
   R.tcStats={...R.tcStats,total:T.length,executed:cnt(t=>t.ex),passed:cnt(t=>t.st==='pass'),failed:cnt(t=>t.st==='fail'),
     detected:cnt(t=>t.dout==='detected'),partial:cnt(t=>t.dout==='partial'),missed:cnt(t=>t.dout==='missed')}; }
 // banner: the highest level still shown, never below the engagement default
 const lvls=[M.floor].concat(F.map(f=>f.lv),(R.tally||[]).map(x=>x.lv),F.flatMap(f=>f.ev.map(e=>e.lv)),T.map(t=>t.lv),T.flatMap(t=>(t.ev||[]).map(e=>e.lv)),C.map(c=>c.lv),
   R.pages.filter(Boolean).map(x=>x.lv),R.summary?[R.summary.lv]:[]).filter(Boolean);
 const issued=M.banner;
 const best=lvls.reduce((a,b)=>rk(b)>rk(a)?b:a,lvls[0]), entry=L.find(l=>l[0]===best);
 if(entry){ M.banner=entry[1]; M.bg=entry[3]; M.fg=entry[4]; }
 if(F.length){ const hi=F.reduce((a,b)=>rk(b.lv)>rk(a.lv)?b:a); M.agg={mark:hi.mark,mc:hi.mc,lv:hi.lv}; }
 ((R.meta||{}).fields||[]).forEach(f=>{ if(f[0]==='Findings') f[1]=String(F.length); if(f[0]==='Classification'){ f[1]=M.banner; f[2]=M.bg; } });
 return {abbr:want,name:(L.find(l=>l[0]===want)||[])[1]||want,hid,issued};
})();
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

/* ===== blocks printed from the PDF's view model (key facts, detection results,
   ATT&CK coverage, retest results, document control ...): a list of parts.
   Every value is text and goes through esc(); 'html' is markdown sanitised
   server-side; a figure is an SVG data: URI shown as an image. ===== */
const TONE={'out-detected':'good','out-partial':'warn','out-missed':'bad','out-not_assessed':'mute',
 'tc-pass':'bad','tc-fail':'good','tc-exec':'info','tc-none':'mute',
 'ret-fixed':'good','ret-open':'bad','ret-partial':'warn','ret-accepted':'acc','ret-removed':'mute','ret-new':'info'};
const sevOf=t=>{const k=String(t||'').startsWith('sev-')?t.slice(4):''; return SEV[k]?k:'';};
const toneVar=t=>{const k=sevOf(t); if(k) return `var(--sev-${k})`;
 return {good:'var(--ok)',bad:'var(--sev-critical)',warn:'var(--warn)',mute:'var(--ink-muted)',acc:'var(--ink-muted)',info:'var(--sev-low)'}[TONE[t]]||'var(--brand-ink)';};
function bcell(c,col){ if(!c) return '<td></td>';
 const k=sevOf(c.tone), cls=[col&&col.num?'num':'', c.muted?'bmute':''].filter(Boolean).join(' ');
 let main=c.code?`<span class="mono bcode">${esc(c.code)}</span>${c.text?' ':''}`:'';
 if(c.ref&&FMAP[c.ref]&&c.code) main=`<span class="tc-find" role="button" tabindex="0" style="color:var(--sev-${esc(FMAP[c.ref].sev)})" data-open="${esc(c.ref)}">${esc(c.code)}</span>${c.text?' ':''}`;
 const text=k?`<span class="chip ${k}">${esc(c.text)}</span>`:(c.tone&&TONE[c.tone]?`<span class="tone-${TONE[c.tone]}">${esc(c.text)}</span>`:esc(c.text));
 const subs=(c.sub||[]).filter(Boolean).map(x=>`<div class="bsub">${esc(x)}</div>`).join('');
 return `<td${cls?` class="${cls}"`:''}>${pm(c)}${main}${text}${subs}${c.html?`<div class="md bmd">${c.html}</div>`:''}</td>`; }
function partsHTML(parts){ return (parts||[]).map(p=>{
 if(p.t==='p') return `<p class="bp${p.s?' b-'+esc(p.s):''}">${esc(p.text)}</p>`;
 if(p.t==='h') return `<h3 class="bh">${pm(p)}${p.tone&&TONE[p.tone]?`<span class="tone-${TONE[p.tone]}">${esc(p.text)}</span>`:esc(p.text)}</h3>`;
 if(p.t==='md') return `<div class="md">${p.html||''}</div>`;
 if(p.t==='tiles') return `<div class="bmark">${pm(p)}</div><div class="tiles btiles">${(p.items||[]).map(t=>`<div class="tile" style="--sev:${toneVar(t.tone)}"><div class="n tnum">${esc(t.value)}</div><div class="l">${esc(t.label)}</div>${t.note?`<div class="bsub">${esc(t.note)}</div>`:''}</div>`).join('')}</div>`;
 if(p.t==='kv') return `<div class="tbl-wrap btbl"><table class="data bkv"><tbody>${(p.rows||[]).map((r,i)=>`<tr><th scope="row">${i?'':pm(p)}${esc(r[0])}</th><td>${esc(r[1])}</td></tr>`).join('')}</tbody></table></div>`;
 if(p.t==='table'){ const cols=p.cols||[];
   const head=cols.map((c,i)=>`<th scope="col"${c.num?' class="num"':''}>${i?'':pm(p)}${esc(c.label)}</th>`).join('');
   const body=(p.rows||[]).map(r=>r.group!=null?`<tr class="bgrp"><td colspan="${cols.length}">${esc(r.group)}${r.sub?` <span class="bsubi mono">${esc(r.sub)}</span>`:''}</td></tr>`
     :`<tr>${(r.cells||[]).map((c,i)=>bcell(c,cols[i])).join('')}</tr>`).join('');
   return `<div class="tbl-wrap btbl"><table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>${p.caption?`<p class="bp b-muted bcap">${esc(p.caption)}</p>`:''}`; }
 if(p.t==='heatmap'){ const cols=p.cols||[];
   const body=(p.rows||[]).map(r=>`<tr>${r.map(c=>c?`<td class="bheat" style="--tone:${toneVar(c.tone)}">${pm(c)}<span class="mono">${esc(c.id)}</span>${c.name?`<span class="bhn">${esc(c.name)}</span>`:''}<span class="bho">${esc(c.label)}</span></td>`:'<td></td>').join('')}</tr>`).join('');
   return `<div class="tbl-wrap btbl"><table class="data bheatmap"><thead><tr>${cols.map((c,i)=>`<th scope="col">${i?'':pm(p)}${esc(c)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div><p class="bp b-muted bcap">${(p.legend||[]).map(([t,l])=>`<span class="bkey" style="--tone:${toneVar(t)}"></span>${esc(l)}`).join(' ')}</p>`; }
 if(p.t==='figure'&&/^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(p.src||'')) return `<figure class="bfig"><img src="${p.src}" alt="${esc(p.alt)}">${p.caption||p.mark?`<figcaption>${pm(p)}${esc(p.caption)}</figcaption>`:''}</figure>`;
 return '';
}).join(''); }

/* ===== which views this report has: the layout's order, with the findings-derived
   views (attack graph, assets, evidence) right after the findings ===== */
const ALL_EV=FINDINGS.flatMap(f=>(f.ev||[]).map((e,i)=>({e,f,i}))), IMAGES=ALL_EV.filter(x=>x.e.img);
const VIEWS=[{view:'overview',title:'Overview',icon:'layout-dashboard'}];
TOC.forEach(t=>{
 if(t.view==='findings'){
   VIEWS.push({view:'findings',title:t.title||'Findings',icon:'bug',count:FINDINGS.length,mark:t});
   if(FINDINGS.length&&TH.graph!==false&&(TC.length||ASSETS.length||CHAIN.length)) VIEWS.push({view:'attack',title:'Attack Narrative',icon:'share-2',mark:MK.agg});
   if(ASSETS.length) VIEWS.push({view:'assets',title:'Assets',icon:'server',count:ASSETS.length,mark:MK.agg});
   if(ALL_EV.length) VIEWS.push({view:'evidence',title:'Evidence',icon:'image',count:ALL_EV.length,mark:MK.agg});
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
 TC.forEach(t=>nodes.push({id:t.id,type:'testcase',label:t.label,status:t.status,st:t.st,finds:t.finds||[]}));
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
 // the attack narrative block's "Unlinked findings": group (default), show each, or hide
 const UNLINKED=TH.unlinked||'group';
 const loose={}; FINDINGS.forEach(f=>{ if(!tied.has(f.id)) f.assets.forEach(an=>{ if(aid[an]) (loose[an]=loose[an]||[]).push(f); }); });
 const grouped=new Set();
 if(UNLINKED==='hide') Object.entries(loose).forEach(([an,fs])=>fs.forEach(f=>grouped.add(f.id+'>'+an)));
 Object.entries(loose).forEach(([an,fs])=>{ if(UNLINKED!=='group'||fs.length<=GROUP_AT) return;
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
const gIcon=n=>(n.type==='finding'||n.type==='group')?`var(--sev-${n.sev})`:n.type==='testcase'?(n.st==='pass'?'var(--sev-critical)':n.st==='fail'?'var(--ok)':n.st==='exec'?'var(--ink-muted)':'var(--ink-faint)'):n.type==='asset'?'var(--ent-asset)':n.type==='vault'?'var(--ent-vault)':'var(--ent-cleanup)';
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
   if(t)nodes.push({id:t.id,type:'testcase',label:t.label,status:t.status,st:t.st,finds:t.finds||[]});
   else if(f)nodes.push({id:f.id,type:'finding',label:f.title,sev:f.sev,score:scoreTxt(f),model:f.model,cat:f.cat,slabel:f.slabel});
   else if(v)nodes.push({id:v.id,type:'vault',label:v.label,vtype:v.itype});});
 CHAIN.forEach(c=>{if(comp.has(c.s)&&comp.has(c.t))edges.push({s:c.s,t:c.t,kind:'chain',note:c.note});});
 return {nodes,edges};}
function findingSubgraph(fid){const comp=chainComponent(fid); if(comp)return chainSubgraph(comp);
 const f=FMAP[fid],nodes=[],edges=[],seen=new Set();
 TC.filter(t=>(t.finds||[]).includes(fid)).forEach(t=>{edges.push({s:t.id,t:fid,kind:'discovered'}); let cur=t;
   while(cur){ if(!seen.has(cur.id)){seen.add(cur.id); nodes.push({id:cur.id,type:'testcase',label:cur.label,status:cur.status,st:cur.st,finds:cur.finds||[]});}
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
 // theme table header colours; the finding cards' severity bar can be off
 if(TH.th&&safeColor(TH.th.bg)&&safeColor(TH.th.fg)){ root.style.setProperty('--th-bg',TH.th.bg); root.style.setProperty('--th-fg',TH.th.fg); }
 if(TH.sevbar===false) document.body.classList.add('nosevbar');
 // a draft copy says so: a banner on screen, and on paper a watermark on every page
 if(META.draft){ $('#main').insertAdjacentHTML('afterbegin','<div class="draftbar" role="note"><b>DRAFT</b> This is a draft of the report, not the issued version.</div>');
   document.body.insertAdjacentHTML('beforeend','<div class="draftmark" aria-hidden="true">DRAFT</div>'); }
 const icon=$('link[rel="icon"]'); $('#hdlogo').src=(TH.logo&&/^data:image\//.test(TH.logo))?TH.logo:(icon?icon.href:'');
 document.title=(META.draft?'DRAFT — ':'')+(META.title||'Report')+(META.client?(' — '+META.client):'');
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
 const parts=[META.draft?'<b>DRAFT</b>':'', `Generated ${esc(META.date||'')} with RedWire${META.version?' '+esc(META.version):''}`, esc(META.ref||''), esc(META.footer||'')].filter(Boolean);
 $('#footer').innerHTML=parts.map(p=>`<span>${p}</span>`).join('<span aria-hidden="true">·</span>');
 $('#printcover').innerHTML=`${MK.banner?`<div class="eyebrow">${esc(MK.banner)}</div>`:''}${META.draft?'<div class="draftbar"><b>DRAFT</b> Not the issued version of this report.</div>':''}<div class="pc-title">${esc(META.title||'Report')}</div><div class="pc-meta">${esc([META.client,META.engagement,META.date,META.ref].filter(Boolean).join(' · '))}</div>${(MK.legend||[]).length?`<div class="mlegend" style="margin-top:10px">${MK.legend.map(([l,bg,fg])=>`<span class="lv" style="background:${safeColor(bg)||'#e2e8f0'};color:${safeColor(fg)||'#0f172a'}">${esc(l)}</span>`).join('')}</div>`:''}${MK.dist?`<div class="dist-block">${esc(MK.dist)}</div>`:''}`;

 // printed table of contents: the document's sections in order
 $('#printcover').insertAdjacentHTML('beforeend',`<div class="pc-toc"><div class="eyebrow">Contents</div><ol>${VIEWS.filter(v=>!['about','evidence'].includes(v.view)).map(v=>`<li>${esc(v.title)}</li>`).join('')}</ol></div>`);
 // text pages and the other blocks from the layout
 $('#pages').outerHTML=PAGES.map((p,i)=>!p?'':`<section class="view" id="page-${i}" aria-labelledby="h-page-${i}"><div class="eyebrow">Section</div><h2 class="page-h" id="h-page-${i}">${pm(p)}${esc(p.title)}</h2><div class="card pad">${p.parts?`<div class="blk">${partsHTML(p.parts)}</div>`:`<div class="md">${p.html}</div>`}</div></section>`).join('');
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
 // no findings block, but the layout asks for the overview: it is drawn from
 // counts alone (R.tally: severity and status of every finding picked, never
 // a finding), without the asset, top-risk and status charts
 if(!HAS.has('findings')&&Array.isArray(R.tally)&&TH.overview!==false){
   const n=R.tally.reduce((a,x)=>a+x.n,0), c={critical:0,high:0,medium:0,low:0,info:0};
   R.tally.forEach(x=>{ if(x.sev in c) c[x.sev]+=x.n; });
   const fixedN=R.tally.filter(x=>x.st==='remediated').reduce((a,x)=>a+x.n,0), top=SEV_ORDER.find(k=>c[k]), rw=$('.risk-word');
   ['#ov-charts','#toprisk-card'].forEach(s=>{ const el=$(s); if(el) el.remove(); });
   $('#ov-sub').textContent=`${plural(n,'finding')} counted in this report.`;
   if(top){ rw.textContent=top.toUpperCase(); rw.style.color=`var(--sev-${top})`; $('#riskcard').style.setProperty('--rc',`var(--sev-${top})`);
     $('.risk-cap').textContent=`Highest severity among ${plural(n,'finding')}`; }
   else { rw.textContent='No findings'; rw.style.color='var(--ok)'; $('.risk-cap').textContent='Nothing was reported in this engagement.'; }
   $('#riskscore').innerHTML='';
   $('#sevbar').setAttribute('role','img'); $('#sevbar').setAttribute('aria-label','Severity mix: '+SEV_ORDER.filter(k=>c[k]).map(k=>c[k]+' '+k).join(', '));
   $('#sevbar').innerHTML=SEV_ORDER.filter(k=>c[k]).map(k=>`<span style="width:${c[k]/n*100}%;background:var(--sev-${k})" title="${c[k]} ${k}"></span>`).join('');
   $('#sevlegend').innerHTML=SEV_ORDER.filter(k=>c[k]).map(k=>`<span class="sl"><i style="background:var(--sev-${k})"></i>${cap1(k)} <b>${c[k]}</b></span>`).join('');
   const ts=R.tcStats, metrics=[['Findings',n,'var(--ink)']].concat(ts?[['Tests executed',ts.executed,'var(--ent-testcase)']]:[]).concat([['Remediated',fixedN,'var(--ok)']]).concat(R.repeat!=null?[['Repeat findings',R.repeat,'var(--warn)']]:[]);
   $('#risk-metrics').innerHTML=metrics.map(([l,v,col])=>`<div><div class="rm-n" style="color:${col}">${v}</div><div class="rm-l">${l}</div></div>`).join('');
   $('#tiles').innerHTML=Object.entries(c).map(([k,v])=>`<div class="tile" style="--sev:var(--sev-${k});cursor:default"><div class="n tnum">${v}</div><div class="l">${cap1(k)}</div></div>`).join('');
   return;
 }
 // no findings in the layout, or the theme turns the risk overview off:
 // the engagement facts and summary only, without the charts
 if(!HAS.has('findings')||TH.overview===false){
   $('#riskcard').remove(); $('#hero').classList.add('solo'); ['#tiles','#ov-charts','#toprisk-card'].forEach(s=>$(s).remove());
   $('#ov-sub').textContent=HAS.has('findings')?`${plural(total,'finding')} in this report${ASSETS.length?`, across ${plural(ASSETS.length,'asset')}`:''}.`
     :TC.length?`${plural(TC.length,'test case')} in this report.`:'';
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
   .concat(ts?[['Tests executed',ts.executed,'var(--ent-testcase)']]:[]).concat([['Remediated',fixed,'var(--ok)']]).concat(R.repeat!=null?[['Repeat findings',R.repeat,'var(--warn)']]:[]);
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
 // severity × status: every finding counted once; a cell lists its findings
 const GL={open:'Open',progress:'In progress',remediated:'Remediated',accepted:'Risk accepted'};
 const cols=STATUS_GROUPS.filter(g=>g!=='accepted'||FINDINGS.some(f=>f.status===g));
 const cell=(sev,g)=>FINDINGS.filter(f=>f.sev===sev&&f.status===g).length;
 const matrix=`<div class="card pad" id="matrix-card"><div class="ch-h"><h3>${agg}Severity by status</h3><span class="hint">select a number to list those findings</span></div>
  <div class="tbl-wrap"><table class="data matrix"><thead><tr><th scope="col">Severity</th>${cols.map(g=>`<th scope="col" class="num">${GL[g]}</th>`).join('')}<th scope="col" class="num">Total</th></tr></thead><tbody>
  ${SEV_ORDER.filter(k=>counts[k]).map(k=>`<tr><th scope="row"><span class="chip ${k}">${k}</span></th>${cols.map(g=>{const n=cell(k,g);
     return `<td class="num">${n?`<button type="button" class="mcell" data-msev="${k}" data-mst="${g}" aria-label="${n} ${k} ${GL[g].toLowerCase()}">${n}</button>`:'<span class="zero" aria-label="none">·</span>'}</td>`;}).join('')}<td class="num"><b>${counts[k]}</b></td></tr>`).join('')}
  </tbody></table></div></div>`;
 const ts2=R.tcStats, assessed=ts2?(ts2.detected+ts2.partial+ts2.missed):0;
 const detect=ts2&&ts2.detection&&assessed?`<div class="card pad"><div class="ch-h"><h3>${agg}Detection</h3><span class="hint">${assessed} of ${plural(ts2.total,'test case')} assessed</span></div>
  <div class="bars">${[['Detected',ts2.detected,'var(--ok)'],['Partially detected',ts2.partial,'var(--warn)'],['Missed',ts2.missed,'var(--sev-critical)']]
    .map(([l,n,c])=>bar(l,n,assessed,c,`${n} · ${Math.round(100*n/assessed)}%`)).join('')}</div>
  <p class="sub" style="margin:10px 0 0">Whether the client's defences noticed each executed test.</p></div>`:'';
 $('#ov-charts').insertAdjacentHTML('afterend',detect?`<div class="two" style="margin-top:16px">${matrix}${detect}</div>`:`<div style="margin-top:16px">${matrix}</div>`);
})();
(function ceilingControl(){
 // levels below the engagement default would hide everything yet leave the
 // banner at the default (the document's own headings carry it): not offered
 const all=MK.levels||[], fl=(all.find(l=>l[0]===MK.floor)||[])[2], L=all.filter(l=>fl==null||l[2]>=fl);
 if(!L.length||!$('#classif-card')||location.protocol==='blob:') return;
 $('#classif-card').hidden=false;
 $('#classif-card').insertAdjacentHTML('beforeend',`<label class="ceilctl">Show portions at or below <select class="selct" id="ceilsel"><option value="">Everything, as issued</option>${L.map(l=>`<option value="${esc(l[0])}"${CEIL&&CEIL.abbr===l[0]?' selected':''}>${esc(l[1])}</option>`).join('')}</select></label>
   <p class="sub" style="margin:8px 0 0">Hides higher-classified portions on screen and in print, and recomputes the banner. Everything stays inside this file, so this does not make the file releasable at a lower level.</p>`);
 $('#ceilsel').onchange=e=>{ try{ const u=new URL(location.href); if(e.target.value) u.searchParams.set('ceiling',e.target.value); else u.searchParams.delete('ceiling'); location.href=u.href; }catch(err){} };
})();
if(CEIL){ const h=CEIL.hid, parts=[[h.findings,'finding'],[h.evidence,'evidence file'],[h.testcases,'test case'],[h.cleanup,'cleanup artifact'],[h.sections,'section']].filter(x=>x[0]).map(x=>plural(x[0],x[1]));
 $('#main').insertAdjacentHTML('afterbegin',`<div class="ceilnote" role="note"><b>Showing portions at or below ${esc(CEIL.name)}.</b> ${parts.length?`Hidden: ${esc(parts.join(', '))}. They are still inside this file, so the file itself remains ${esc(CEIL.issued||'as issued')}.`:'Nothing is hidden at this level.'} <a href="#" id="ceiloff">Show everything</a></div>`);
 $('#ceiloff').addEventListener('click',e=>{ e.preventDefault(); e.stopPropagation(); try{ const u=new URL(location.href); u.searchParams.delete('ceiling'); location.href=u.href; }catch(err){} }, true); }

/* ===== findings: built once, filtered and re-ordered in place ===== */
let sevFilter=new Set(), openOnly=false, sortBy='id', q='', stFilter=null, cmpOnly=false;
const TRACK_STATES=[['','Not started'],['progress','In progress'],['fixed','Fixed, ready for retest'],['accepted','Risk accepted'],['disputed','Disputed']];
const TRACK={}, CHG={};
function findingHTML(f){
 const secs=[];
 if(f.prev&&f.prev.length) secs.push(`<div class="fsec fprev"><span class="lbl">Seen before</span>${f.prev.map(l=>`<p class="fprev-line">${pm(f)}${esc(l)}</p>`).join('')}</div>`);
 if(f.desc) secs.push(`<div class="fsec"><span class="lbl">Description</span><div class="md">${f.desc}</div></div>`);
 if(f.impact) secs.push(`<div class="fsec"><span class="lbl">Impact</span><div class="md">${f.impact}</div></div>`);
 if(f.assets&&f.assets.length) secs.push(`<div class="fsec"><span class="lbl">Affected assets</span><div class="assettags">${f.assets.map(a=>`<span class="atag">${esc(a)}</span>`).join('')}</div></div>`);
 if(HAS.has('attack')&&(TC.some(t=>(t.finds||[]).includes(f.id))||CHAIN.some(c=>c.s===f.id||c.t===f.id))) secs.push(`<div class="fsec"><span class="lbl">Attack path — how this was reached</span><div class="graphwrap fpath" data-fpath="${esc(f.id)}"></div></div>`);
 if(f.cvss||f.outcome||(f.vec&&f.vec!=='—')) secs.push(`<div class="fsec depth-tech"><span class="lbl">${esc(f.model||'Score')} · ${esc(scoreTxt(f))}${f.cat?' · '+esc(f.cat):''}</span>${cvssBreak(f.vec)}</div>`);
 if(f.steps) secs.push(`<div class="fsec depth-tech"><span class="lbl">Steps to reproduce</span><div class="md">${f.steps}</div></div>`);
 if(f.tech) secs.push(`<div class="fsec depth-tech"><span class="lbl">Technical detail</span><div class="md">${f.tech}</div></div>`);
 {const evi=(f.ev||[]).map((e,i)=>({...e,_i:i})).filter(e=>e.img), evf=(f.ev||[]).filter(e=>!e.img);
 if(evi.length) secs.push(`<div class="fsec"><span class="lbl">Evidence</span><div class="ev-thumbs">${evi.map(e=>`<figure class="ev-thumb" role="button" tabindex="0" data-ev data-fid="${esc(f.id)}" data-ei="${e._i}" style="margin:0"><img src="${e.th||e.img}" alt="${esc(e.cap||'Evidence')}"><figcaption class="cap">${pm(e)}${esc(e.cap||f.id)}${e.fn?`<br><span class="mono">${esc(e.fn)}</span>`:''}</figcaption></figure>`).join('')}</div></div>`);
 if(evf.length) secs.push(`<div class="fsec"><span class="lbl">Attached files</span><div class="assettags">${evf.map(e=>`<span class="atag">${pm(e)}${esc(e.file)}${e.cap&&e.cap!==e.file?' — '+esc(e.cap):''}</span>`).join('')}</div></div>`);}
 if(f.remed) secs.push(`<div class="fsec remed"><span class="lbl" style="color:var(--ok)">Remediation</span><div class="md">${f.remed}</div></div>`);
 if(f.verify) secs.push(`<div class="fsec"><span class="lbl">How to confirm the fix</span><div class="md">${f.verify}</div></div>`);
 if(f.refs_html) secs.push(`<div class="fsec"><span class="lbl">References</span><div class="md">${f.refs_html}</div></div>`);
 (f.custom||[]).forEach(r=>secs.push(`<div class="fsec"><span class="lbl">${esc(r[0])}</span><div>${esc(r[1])}</div></div>`));
 const body='fb-'+esc(f.id);
 return `<article class="finding" id="f-${esc(f.id)}" data-id="${esc(f.id)}" style="--sev:var(--sev-${f.sev})">
   <h3 class="f-h" style="margin:0;font:inherit"><button type="button" class="f-head" aria-expanded="false" aria-controls="${body}"><span class="f-id">${esc(f.id)}</span><span class="chip ${f.sev}">${f.sev}</span>
     <span class="f-title">${pm(f)}${esc(f.title)}</span>
     <span class="pill ${pillClass(f.status)}">${esc(f.slabel||cap1(f.status))}</span>
     <span class="f-cvss tnum">${esc(scoreTxt(f))}</span>
     <span class="f-caret">${svgIcon('chevron-right','width="16" height="16"')}</span></button></h3>
   <div class="f-body" id="${body}"><div class="f-sections">${secs.join('')}</div>
     <div class="ffoot">
       <div class="trk" data-track="${esc(f.id)}"><span class="lbl">Your remediation tracking <span class="hint">kept in this tab only; export to keep it</span></span>
         <div class="trow"><label>Status <select class="selct" data-tk="st">${TRACK_STATES.map(([v,l])=>`<option value="${v}">${l}</option>`).join('')}</select></label>
           <label>Owner <input type="text" data-tk="owner" maxlength="120" autocomplete="off"></label></div>
         <label class="tnote">Note <textarea data-tk="note" rows="2" maxlength="2000"></textarea></label></div>
       <div class="trk-print" hidden></div>
       <div class="fnav"><button type="button" class="btn" data-step="-1">← Previous</button><button type="button" class="btn" data-handoff="${esc(f.id)}">Copy for a ticket</button><button type="button" class="btn" data-step="1">Next →</button></div>
     </div></div></article>`;
}
/* findings summary: one row per finding in report order, each linking to it */
(function findingsSummary(){ const bar=$('#findings .toolbar'); if(!bar||!FINDINGS.length) return;
 const link=(f,t)=>`<a href="#findings/${esc(f.id)}">${t}</a>`;
 const rows=FINDINGS.map(f=>`<tr><td class="mono">${link(f,`<b>${esc(f.id)}</b>`)}</td><td>${pm(f)}${link(f,esc(f.title))}</td>
   <td><span class="chip ${SEV[f.sev]?f.sev:''}">${esc(f.sev)}</span></td><td class="num tnum">${esc(scoreTxt(f))}</td>
   <td><span class="pill ${pillClass(f.status)}">${esc(f.slabel||cap1(f.status))}</span></td></tr>`).join('');
 bar.insertAdjacentHTML('beforebegin',`<div class="card pad fsum" id="fsummary"><div class="ch-h"><h3>${pm(MK.agg)}Findings summary</h3><span class="hint">select a finding to open it</span></div>
  <div class="tbl-wrap"><table class="data"><thead><tr><th scope="col">Ref</th><th scope="col">Title</th><th scope="col">Severity</th><th scope="col" class="num">Score</th><th scope="col">Status</th></tr></thead>
  <tbody>${rows}</tbody></table></div></div>`);
})();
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
   let ok=!(sevFilter.size&&!sevFilter.has(f.sev)) && !(openOnly&&(f.status==='remediated'||f.status==='accepted')) && !(stFilter&&f.status!==stFilter) && !(cmpOnly&&!CHG[f.id]);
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
 $('#tc-tiles').innerHTML=[['Total',ts.total,'var(--ink-muted)'],['Executed',ts.executed,'var(--sev-low)'],['Attack succeeded',ts.passed,'var(--sev-critical)'],['Attack blocked',ts.failed,'var(--ok)']]
   .concat(HAS.has('findings')?[['Findings linked',found,'var(--brand)']]:[]).concat(det?[['Detected',ts.detected,'var(--ent-testcase)']]:[])
   .map(([l,n,c])=>`<div class="tile" style="--sev:${c}; cursor:default"><div class="n tnum">${n}</div><div class="l">${l}</div></div>`).join('');
 const kids=pid=>TC.filter(t=>t.parent===pid);
 // By the stored verdict (t.st); the label comes from the report (t.status).
 const sm={pass:'pass',fail:'fail',exec:'exec',none:'notrun'};
 const row=(t,depth)=>{const cls=sm[t.st]||'notrun', lab=t.status;
   const finds=(t.finds||[]).filter(fid=>FMAP[fid]).map(fid=>`<span class="tc-find" role="button" tabindex="0" style="color:var(--sev-${FMAP[fid].sev})" data-open="${esc(fid)}">${svgIcon('bug','width="12" height="12"')} ${esc(fid)}</span>`).join('');
   const blk=(l,h)=>h?`<div class="tcd"><span class="tcd-l">${l}</span><div class="md">${h}</div></div>`:'';
   const pair=(t.expected||t.actual)?`<div class="tcd-2col">${blk('Expected result',t.expected||'—')}${blk('Actual result',t.actual||'—')}</div>`:'';
   const evi=(t.ev||[]).filter(e=>e.img), evf=(t.ev||[]).filter(e=>!e.img);
   const ev=(evi.length?`<div class="tcd"><span class="tcd-l">Evidence</span><div class="ev-thumbs">${evi.map(e=>`<figure class="ev-thumb" style="margin:0"><img src="${e.img}" alt="${esc(e.cap||'Evidence')}"><figcaption class="cap">${pm(e)}${esc(e.cap||t.label)}${e.fn?`<br><span class="mono">${esc(e.fn)}</span>`:''}</figcaption></figure>`).join('')}</div></div>`:'')
     +(evf.length?`<div class="tcd"><span class="tcd-l">Attached files</span><div class="assettags">${evf.map(e=>`<span class="atag">${pm(e)}${esc(e.file)}${e.cap&&e.cap!==e.file?' — '+esc(e.cap):''}</span>`).join('')}</div></div>`:'');
   const inner=blk('Steps performed',t.steps)+pair+blk('Operator notes',t.notes)+ev;
   const detail=inner?`<div class="tc-detail depth-tech">${inner}</div>`:'';
   const meta=[t.num?('#'+t.num):'',t.cat||'',(t.assets||[]).join(', ')].filter(Boolean).map(esc).join(' · ');
   return `<div class="tc-item" id="tc-${esc(t.id)}" style="margin-left:${Math.min(depth,6)*24}px"><span class="tcstat ${cls}">${esc(lab)}</span>
     <div style="flex:1;min-width:0"><div class="tc-title">${pm(t)}${esc(t.label)}${t.detect?` <span class="tc-detect ${esc(t.dout)}">${esc(t.detect)}</span>`:''}</div>${meta?`<div class="tc-meta">${meta}</div>`:''}<div class="tc-desc md">${t.desc||''}</div>${finds?`<div class="tc-finds">${finds}</div>`:''}${detail}</div></div>`
     + kids(t.id).map(c=>row(c,depth+1)).join('');};
 $('#tclist').innerHTML=TC.filter(t=>!t.parent).map(t=>row(t,0)).join('')||'<div class="sub" style="margin:0">No test cases.</div>';
})();

/* ===== evidence gallery ===== */
if($('#gallery')) $('#gallery').innerHTML=IMAGES.map(({e,f,i})=>`<figure class="gcard" role="button" tabindex="0" data-ev data-fid="${esc(f.id)}" data-ei="${i}" style="margin:0"><img src="${e.th||e.img}" alt="${esc(e.cap||'Evidence')}"><figcaption class="gm"><div class="gt">${pm(e)}${esc(f.id)}</div><div class="gs">${esc(e.cap||f.title)}</div></figcaption></figure>`).join('');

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
   if(v==='findings'){ const el=FNODES[id]; if(el){ if(el.hidden){sevFilter.clear(); openOnly=false; q=''; stFilter=null; cmpOnly=false; syncFilterUI(); $('#fsearch').value=''; $$('#fchips .fchip').forEach(c=>c.setAttribute('aria-pressed','false')); renderFindings();}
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
let lbReturn=null, lbSet=[], lbAt=0;
function evOf(fig){ const f=FMAP[fig.dataset.fid]; return f?{f,e:(f.ev||[])[+fig.dataset.ei]}:null; }
function lbShow(k){ lbAt=(k+lbSet.length)%lbSet.length; const fig=lbSet[lbAt], im=fig.querySelector('img'), x=evOf(fig);
 const big=document.createElement('img'); big.src=(x&&x.e&&x.e.img)||im.getAttribute('src'); big.alt=im.alt; big.title='Select to zoom'; $('#lbimg').replaceChildren(big);
 $('#lightbox').classList.remove('zoom');
 const e=x&&x.e, f=x&&x.f;
 $('#lbcap').innerHTML=e?`<div>${pm(e)}${esc(e.cap||f.id)}</div><div class="lb-meta">${e.fn?`<span class="mono">${esc(e.fn)}</span>`:''}${e.sz!=null?`<span>${esc(fmtBytes(e.sz))}</span>`:''}${e.sha?`<span class="mono" title="SHA-256 ${esc(e.sha)}">SHA-256 ${esc(e.sha.slice(0,16))}…</span>`:''}<span>Used in <button type="button" class="lb-link" data-open="${esc(f.id)}">${esc(f.id)} · ${esc(f.title)}</button></span></div>`
   :esc(im.alt);
 $('#lbcount').textContent=lbSet.length>1?`${lbAt+1} / ${lbSet.length}`:'';
 $('#lbprev').hidden=$('#lbnext').hidden=lbSet.length<2; }
function openLightbox(fig){ if(!fig.querySelector('img'))return; lbReturn=fig;
 lbSet=[...fig.parentElement.querySelectorAll('[data-ev]')].filter(x=>x.querySelector('img')); lbShow(Math.max(0,lbSet.indexOf(fig)));
 $('#lightbox').classList.add('show'); $('#lbclose').focus(); }
function closeLightbox(){ if(!$('#lightbox').classList.contains('show'))return; $('#lightbox').classList.remove('show','zoom'); if(lbReturn&&document.contains(lbReturn))lbReturn.focus(); lbReturn=null; }
document.addEventListener('click',e=>{
 const a=e.target.closest('a[href^="#"]'); if(a){ e.preventDefault(); nav(decodeURIComponent(a.getAttribute('href').slice(1))); return; }
 if(e.target.closest('#lightbox [data-open]')) closeLightbox();
 const mc=e.target.closest('[data-msev]'); if(mc){ nav('findings'); sevFilter=new Set([mc.dataset.msev]); openOnly=false; q=''; $('#fsearch').value=''; stFilter=mc.dataset.mst; cmpOnly=false; syncFilterUI(); renderFindings(); return; }
 const stp=e.target.closest('[data-step]'); if(stp){ stepFinding(stp.closest('.finding'),+stp.dataset.step); return; }
 const ho=e.target.closest('[data-handoff]'); if(ho){ openHandoff(FMAP[ho.dataset.handoff],ho); return; }
 const jump=e.target.closest('[data-jump]'); if(jump){nav('findings'); setSevFilter(jump.dataset.jump); return;}
 const ja=e.target.closest('[data-jump-asset]'); if(ja){nav('assets/'+encodeURIComponent(ja.dataset.jumpAsset)); return;}
 const open=e.target.closest('[data-open]'); if(open){nav('findings/'+open.dataset.open); return;}
 const head=e.target.closest('.f-head'); if(head){const fin=head.closest('.finding'); setOpen(fin,!fin.classList.contains('open')); return;}
 const evc=e.target.closest('[data-ev]'); if(evc){openLightbox(evc); return;}
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){ if(!$('#qj').hidden){ closeQJ(); return; } if($('#mdl').classList.contains('show')){ closeHandoff(); return; } closeLightbox(); hidePop(); return; }
 const lb=$('#lightbox').classList.contains('show');
 if(lb&&(e.key==='ArrowLeft'||e.key==='ArrowRight')&&lbSet.length>1){ e.preventDefault(); lbShow(lbAt+(e.key==='ArrowLeft'?-1:1)); return; }
 for(const box of [lb?$('#lightbox'):null, $('#mdl').classList.contains('show')?$('#mdl'):null, $('#qj').hidden?null:$('#qj')]){
   if(box&&e.key==='Tab'){ trapTab(box,e); return; } }
 if(e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.target.closest('input,textarea,select,[contenteditable]')&&!lb){ e.preventDefault(); openQJ(); return; }
 if((e.key==='Enter'||e.key===' ')&&e.target.matches&&e.target.matches('[role=button]:not(button)')){ e.preventDefault(); e.target.dispatchEvent(new MouseEvent('click',{bubbles:true})); }
});
$('#lbclose').onclick=closeLightbox;
$('#lightbox').onclick=e=>{if(e.target.id==='lightbox')closeLightbox();};

if($('#fsearch')){
 $('#fsearch').oninput=e=>{q=e.target.value.trim().toLowerCase(); renderFindings();};
 $('#fsort').onchange=e=>{sortBy=e.target.value; renderFindings();};
 $$('#fchips .fchip').forEach(c=>c.onclick=()=>{
  if(c.dataset.sev){const k=c.dataset.sev; const on=c.getAttribute('aria-pressed')==='true'; if(on)sevFilter.delete(k);else sevFilter.add(k); c.setAttribute('aria-pressed',!on);}
  else if(c.dataset.status){openOnly=!openOnly; c.setAttribute('aria-pressed',openOnly);}
  else return;
  stFilter=null; syncFilterUI();
  renderFindings();
 });
}

/* audience lens: how much technical depth is shown on screen (print shows all) */
const LENSES=['exec','security','dev'];
function urlParam(k){ try{ return new URLSearchParams(location.search).get(k)||''; }catch(e){ return ''; } }
// Rewrites the query in place (no reload) so the link and a reload keep the
// lens; refused at an opaque origin (the app's preview), where it's skipped.
function setUrlParam(k,v){ try{ const u=new URL(location.href); if(v) u.searchParams.set(k,v); else u.searchParams.delete(k); history.replaceState(history.state,'',u.href); }catch(e){} }
function setAud(a,remember){ if(!LENSES.includes(a)) a='exec'; if(remember) setUrlParam('lens',a==='exec'?'':a);
 document.body.dataset.audience=a; $$('.aud button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.aud===a));
 const note=$('#lensnote'); if(!note) return; const n=$$('#flist .depth-tech').length;
 note.hidden=!(a==='exec'&&n);
 note.innerHTML=`The Executive view hides technical detail: ${plural(n,'section')} (scores, steps to reproduce, technical notes). <button type="button" class="linkbtn" data-aud-set="security">Show everything</button>. Printing always includes it.`;}
$$('.aud button').forEach(b=>b.onclick=()=>setAud(b.dataset.aud,true));
setAud(urlParam('lens'));
$('#themebtn').onclick=()=>{const r=document.documentElement; r.dataset.reportTheme=r.dataset.reportTheme==='light'?'dark':'light';};

/* print: every finding's attack path drawn (they are otherwise drawn on first open) */
function preparePrint(){ Object.values(FNODES).forEach(ensureFpath);
 // paper gets the full images, not the tile thumbnails
 document.querySelectorAll('[data-ev]').forEach(fig=>{ const x=evOf(fig), im=fig.querySelector('img'); if(x&&x.e&&x.e.img&&im&&im.getAttribute('src')!==x.e.img) im.src=x.e.img; }); document.querySelectorAll('details.gtext').forEach(d=>d.open=true); }
window.addEventListener('beforeprint',preparePrint);
try{ matchMedia('print').addEventListener('change',m=>{ if(m.matches) preparePrint(); }); }catch(e){}

/* ===== injected chrome: quick jump, hand-off dialog, toast, lightbox controls, findings tools ===== */
document.body.insertAdjacentHTML('beforeend',`
 <div class="qj" id="qj" role="dialog" aria-modal="true" aria-label="Jump to" hidden><div class="qj-in">
   <input id="qjin" type="text" role="combobox" aria-expanded="true" aria-controls="qjlist" aria-autocomplete="list" autocomplete="off" placeholder="Jump to a finding, test case, asset or section…">
   <ul id="qjlist" role="listbox" aria-label="Matches"></ul><div class="qj-hint">↑ ↓ to choose · Enter to open · Esc to close</div></div></div>
 <div class="mdl" id="mdl" role="dialog" aria-modal="true" aria-labelledby="mdlh"><div class="mdl-in">
   <div class="mdl-top"><h3 id="mdlh">Copy for a ticket</h3><button type="button" class="lb-close mdl-x" id="mdlclose" aria-label="Close">✕</button></div>
   <p class="sub" style="margin:0 0 8px">Markdown for an issue tracker. Check what it contains before pasting it into a system outside the engagement.</p>
   <textarea id="mdltext" class="mono" readonly spellcheck="false"></textarea>
   <div class="mdl-btns"><button type="button" class="btn" id="mdlcopy">Copy</button><button type="button" class="btn" id="mdldl">Download .md</button></div></div></div>
 <div class="toast" id="toast" role="status" aria-live="polite" hidden></div>`);
$('#lightbox .lb-in').insertAdjacentHTML('beforeend','<div class="lb-nav"><button type="button" class="btn" id="lbprev" aria-label="Previous image">← Previous</button><span id="lbcount" class="mono"></span><button type="button" class="btn" id="lbnext" aria-label="Next image">Next →</button></div>');
$('#lbprev').onclick=()=>lbShow(lbAt-1); $('#lbnext').onclick=()=>lbShow(lbAt+1);
$('#lbimg').addEventListener('click',()=>$('#lightbox').classList.toggle('zoom'));
$('#themebtn').insertAdjacentHTML('beforebegin','<button type="button" class="iconbtn" id="qjbtn" title="Jump to… (/)" aria-label="Jump to (shortcut: /)"><i data-ic="search"></i></button>');
$('#qjbtn').onclick=()=>openQJ();
function trapTab(box,e){ const f=[...box.querySelectorAll('button,input,select,textarea,a[href]')].filter(x=>!x.hidden&&x.offsetParent!==null);
 if(!f.length) return; const i=f.indexOf(document.activeElement); e.preventDefault();
 f[(i<0?0:(i+(e.shiftKey?-1:1)+f.length)%f.length)].focus(); }
let toastT=0;
function toast(msg){ const t=$('#toast'); t.textContent=msg; t.hidden=false; clearTimeout(toastT); toastT=setTimeout(()=>t.hidden=true,4200); }
function download(name,type,text){ const a=document.createElement('a'); a.href=URL.createObjectURL(new Blob([text],{type})); a.download=name;
 document.body.appendChild(a); a.click(); setTimeout(()=>{ URL.revokeObjectURL(a.href); a.remove(); },1500); }
const fileStem=()=>String(META.client||META.title||'report').replace(/[^\w.-]+/g,'_').slice(0,60);

/* quick jump ("/"): findings, test cases, assets and sections by id or words */
let qjItems=null, qjSel=0, qjReturn=null;
function qjBuild(){ const out=VIEWS.filter(v=>v.view!=='about').map(v=>({k:'Section',t:v.title,h:v.view}));
 FINDINGS.forEach(f=>out.push({k:f.sev,t:f.id+' '+f.title,h:'findings/'+f.id,id:f.id}));
 if(HAS.has('testcases')) TC.forEach(t=>out.push({k:'Test case',t:(t.num?('T'+t.num+' '):'')+t.label,h:'testcases/'+t.id,id:t.id}));
 if(HAS.has('assets')) ASSETS.forEach(a=>out.push({k:'Asset',t:a.n,h:'assets/'+a.n}));
 out.push({k:'Section',t:'About this file',h:'about'});
 return out.map(x=>({...x,hay:x.t.toLowerCase()})); }
function qjRender(){ const q2=$('#qjin').value.trim().toLowerCase(), words=q2.split(/\s+/).filter(Boolean);
 const hits=(qjItems||[]).filter(x=>words.every(w=>x.hay.includes(w)))
   .sort((a,b)=>((b.id&&b.id.toLowerCase()===q2)-(a.id&&a.id.toLowerCase()===q2))||(b.hay.startsWith(q2)-a.hay.startsWith(q2))).slice(0,12);
 qjSel=Math.min(qjSel,Math.max(0,hits.length-1));
 $('#qjlist').innerHTML=hits.length?hits.map((x,i)=>`<li role="option" id="qj-${i}" aria-selected="${i===qjSel}" data-qh="${esc(x.h)}"><span class="qk ${SEV[x.k]?'chip '+esc(x.k):''}">${esc(x.k)}</span><span class="qt">${esc(x.t)}</span></li>`).join('')
   :'<li class="qj-none">No matches.</li>';
 $('#qjin').setAttribute('aria-activedescendant',hits.length?'qj-'+qjSel:''); }
function openQJ(){ qjItems=qjItems||qjBuild(); qjReturn=document.activeElement; $('#qj').hidden=false; $('#qjin').value=''; qjSel=0; qjRender(); $('#qjin').focus(); }
function closeQJ(go){ $('#qj').hidden=true; if(go) nav(go); else if(qjReturn&&qjReturn.focus) qjReturn.focus(); }
$('#qjin').addEventListener('input',()=>{ qjSel=0; qjRender(); });
$('#qjin').addEventListener('keydown',e=>{ const n=$$('#qjlist [data-qh]').length;
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){ e.preventDefault(); if(n){ qjSel=(qjSel+(e.key==='ArrowDown'?1:-1)+n)%n; qjRender(); } }
 else if(e.key==='Enter'){ e.preventDefault(); const li=$('#qj-'+qjSel); if(li) closeQJ(li.dataset.qh); } });
$('#qjlist').addEventListener('click',e=>{ const li=e.target.closest('[data-qh]'); if(li) closeQJ(li.dataset.qh); });
$('#qj').addEventListener('click',e=>{ if(e.target.id==='qj') closeQJ(); });

/* previous / next finding, in the list's current order and filter */
function stepFinding(cur,dir){ const vis=$$('#flist .finding').filter(x=>!x.hidden), i=vis.indexOf(cur), nx=vis[i+dir];
 if(!nx){ toast(dir<0?'This is the first finding shown.':'This is the last finding shown.'); return; }
 setOpen(cur,false); nav('findings/'+nx.dataset.id); }

/* filter chips that the matrix and comparison drive */
function syncFilterUI(){ $$('#fchips .fchip[data-sev]').forEach(c=>c.setAttribute('aria-pressed',sevFilter.has(c.dataset.sev)));
 const oc=$('#fchips .fchip[data-status]'); if(oc) oc.setAttribute('aria-pressed',openOnly);
 const sc=$('#stchip'); if(sc){ sc.hidden=!stFilter; sc.textContent=stFilter?`Status: ${({open:'Open',progress:'In progress',remediated:'Remediated',accepted:'Risk accepted'})[stFilter]||stFilter} ✕`:''; }
 const cc=$('#cmpchip'); if(cc) cc.setAttribute('aria-pressed',cmpOnly); }

/* developer hand-off: one finding as Markdown */
function toMd(root){
 const walk=n=>{ if(n.nodeType===3) return n.nodeValue.replace(/\s+/g,' '); if(n.nodeType!==1) return '';
  const t=n.tagName.toLowerCase(), kids=()=>[...n.childNodes].map(walk).join('');
  if(t==='br') return '\n'; if(t==='p'||t==='div') return kids().trim()+'\n\n';
  if(t==='strong'||t==='b') return '**'+kids()+'**'; if(t==='em'||t==='i') return '_'+kids()+'_'; if(t==='del'||t==='s') return '~~'+kids()+'~~';
  if(t==='code') return n.closest('pre')?n.textContent:'`'+n.textContent+'`';
  if(t==='pre') return '\n```\n'+n.textContent.replace(/\n$/,'')+'\n```\n\n';
  if(t==='a'){ const h=n.getAttribute('href')||'', tx=kids(); return /^(https?:|mailto:)/i.test(h)?`[${tx}](${h})`:tx; }
  if(t==='ul'||t==='ol') return [...n.children].map((li,i)=>(t==='ol'?(i+1)+'. ':'- ')+walk(li).trim().replace(/\n+/g,'\n   ')).join('\n')+'\n\n';
  if(/^h[1-6]$/.test(t)) return '#### '+kids().trim()+'\n\n';
  if(t==='img') return '[image: '+(n.getAttribute('alt')||'evidence')+']';
  if(t==='table') return [...n.rows].map((r,ri)=>'| '+[...r.cells].map(c=>walk(c).trim().replace(/\|/g,'\\|')).join(' | ')+' |'+(ri===0?'\n|'+[...r.cells].map(()=>' --- |').join(''):'')).join('\n')+'\n\n';
  if(t==='blockquote') return kids().trim().split('\n').map(l=>'> '+l).join('\n')+'\n\n';
  return kids(); };
 return walk(root).replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n').trim(); }
const htmlMd=h=>h?toMd(new DOMParser().parseFromString(h,'text/html').body):'';
function handoffMd(f){ const L=[];
 if(f.mark) L.push('**'+f.mark+'**','');
 L.push('## '+f.id+': '+f.title,''); // plain text: it goes into a textarea's value
 L.push(`**Severity:** ${cap1(f.sev)}${f.num===false?(f.outcome?' ('+f.outcome+')':''):(f.cvss?` (${f.model||'Score'} ${scoreTxt(f)})`:'')} · **Status:** ${f.slabel||cap1(f.status)}${f.cat?' · **Category:** '+f.cat:''}`);
 if(f.assets.length) L.push(`**Affected assets:** ${f.assets.join(', ')}`);
 (f.prev||[]).forEach(l=>L.push(`_${l}_`));
 [['Description',f.desc],['Impact',f.impact],['Steps to reproduce',f.steps],['Technical detail',f.tech],['Remediation',f.remed],['How to confirm the fix',f.verify],['References',f.refs_html]]
   .forEach(([h,v])=>{ const md=htmlMd(v); if(md) L.push('',`### ${h}`,'',md); });
 L.push('','---',`_From "${META.title||'Report'}"${META.client?' for '+META.client:''}, ${META.date||''}${MANIFEST?', report '+MANIFEST.report_id:''}._`);
 return L.join('\n'); }
let mdlReturn=null, mdlName='';
function openHandoff(f,btn){ if(!f) return; mdlReturn=btn; mdlName=`${f.id}-${fileStem()}.md`; $('#mdltext').value=handoffMd(f);
 $('#mdl').classList.add('show'); $('#mdltext').focus(); $('#mdltext').select(); }
function closeHandoff(){ $('#mdl').classList.remove('show'); if(mdlReturn) mdlReturn.focus(); mdlReturn=null; }
$('#mdlclose').onclick=closeHandoff; $('#mdl').addEventListener('click',e=>{ if(e.target.id==='mdl') closeHandoff(); });
$('#mdldl').onclick=()=>download(mdlName,'text/markdown',$('#mdltext').value);
$('#mdlcopy').onclick=()=>{ const ta=$('#mdltext'), txt=ta.value, fallback=()=>{ ta.focus(); ta.select(); let ok=false; try{ ok=document.execCommand('copy'); }catch(e){} toast(ok?'Copied.':'Selected: press Ctrl+C (⌘C) to copy.'); };
 try{ navigator.clipboard.writeText(txt).then(()=>toast('Copied.'),fallback); }catch(e){ fallback(); } };

/* remediation tracking: in memory, exported and imported as files */
let trackDirty=false;
function trackRow(id){ return TRACK[id]||(TRACK[id]={st:'',owner:'',note:'',updated:''}); }
function trackFilled(t){ return !!(t&&(t.st||t.owner||t.note)); }
function paintTrack(id){ const el=FNODES[id]; if(!el) return; const t=TRACK[id]||{}, box=el.querySelector('.trk');
 $$('[data-tk]',box).forEach(inp=>{ if(document.activeElement!==inp) inp.value=t[inp.dataset.tk]||''; });
 const pr=el.querySelector('.trk-print'), lab=(TRACK_STATES.find(s2=>s2[0]===t.st)||[])[1];
 pr.hidden=!trackFilled(t); pr.textContent=trackFilled(t)?`Tracking: ${[t.st?lab:'',t.owner?'owner '+t.owner:'',t.note].filter(Boolean).join(' · ')}`:'';
 el.classList.toggle('tracked',trackFilled(t)); }
function trackSummary(){ const n=Object.values(TRACK).filter(trackFilled).length, st=$('#trackstat'); if(!st) return;
 st.textContent=n?`${plural(n,'finding')} tracked${trackDirty?', not exported yet':''}.`:'Track status, owner and notes per finding, then export them.'; }
document.addEventListener('input',e=>{ const inp=e.target.closest&&e.target.closest('[data-tk]'); if(!inp) return;
 const id=inp.closest('[data-track]').dataset.track, t=trackRow(id); t[inp.dataset.tk]=inp.value; t.updated=new Date().toISOString().slice(0,19)+'Z';
 trackDirty=true; paintTrack(id); trackSummary(); });
window.addEventListener('beforeunload',e=>{ if(trackDirty){ e.preventDefault(); e.returnValue=''; } });
function exportRows(){ return FINDINGS.map(f=>{ const t=TRACK[f.id]; return {id:f.id,uid:f.uid||'',title:f.title,severity:f.sev,report_status:f.slabel||f.status,status_group:f.status,
   tracking:trackFilled(t)?{status:t.st,owner:t.owner,note:t.note,updated:t.updated}:null}; }); }
function exportJSON(){ const M=MANIFEST||{};
 download(`remediation-${fileStem()}.json`,'application/json',JSON.stringify({format:'redwire-remediation/1',report_id:M.report_id||'',payload_sha256:M.payload_sha256||'',
   report_generated_at:M.generated_at||'',exported_at:new Date().toISOString().slice(0,19)+'Z',engagement:M.engagement||'',client:META.client||'',findings:exportRows()},null,2));
 trackDirty=false; trackSummary(); }
function exportCSV(){ const cellv=v=>{ let x=String(v??''); if(/^[=+\-@\t\r]/.test(x)) x="'"+x; return '"'+x.replace(/"/g,'""')+'"'; };
 const head=['Finding','Title','Severity','Report status','Tracking status','Owner','Note','Updated'];
 const rows=exportRows().map(r=>[r.id,r.title,r.severity,r.report_status,r.tracking?((TRACK_STATES.find(s2=>s2[0]===r.tracking.status)||[])[1]||''):'',r.tracking?r.tracking.owner:'',r.tracking?r.tracking.note:'',r.tracking?r.tracking.updated:'']);
 download(`remediation-${fileStem()}.csv`,'text/csv','﻿'+[head].concat(rows).map(r=>r.map(cellv).join(',')).join('\r\n'));
 trackDirty=false; trackSummary(); }
let PRIOR=null;
function importTracking(text){ let d; try{ d=JSON.parse(text); }catch(e){ toast('That file is not JSON.'); return; }
 if(!d||d.format!=='redwire-remediation/1'||!Array.isArray(d.findings)){ toast('That is not a RedWire remediation export.'); return; }
 // F-numbers are reassigned between reports; uid (the finding's id in RedWire) is stable
 const byUid=Object.fromEntries(FINDINGS.filter(f=>f.uid).map(f=>[f.uid,f])), seen=new Set();
 let loaded=0;
 d.findings.forEach(x=>{ const f=(x.uid&&byUid[x.uid])||null; if(!f) return; seen.add(f.id);
   if(x.tracking&&typeof x.tracking==='object'){ TRACK[f.id]={st:String(x.tracking.status||''),owner:String(x.tracking.owner||''),note:String(x.tracking.note||''),updated:String(x.tracking.updated||'')};
     if(!TRACK_STATES.some(s2=>s2[0]===TRACK[f.id].st)) TRACK[f.id].st=''; loaded++; } });
 FINDINGS.forEach(f=>paintTrack(f.id)); trackDirty=false; trackSummary();
 if(MANIFEST&&d.report_id===MANIFEST.report_id){ PRIOR=null; clearCompare(); toast(`Loaded tracking for ${plural(loaded,'finding')}.`); return; }
 // an export of another report: what changed since then
 const prior=Object.fromEntries(d.findings.filter(x=>x.uid).map(x=>[x.uid,x]));
 Object.keys(CHG).forEach(k=>delete CHG[k]);
 FINDINGS.forEach(f=>{ const x=f.uid&&prior[f.uid];
   if(!x) CHG[f.id]={kind:'new'};
   else if(x.report_status!==(f.slabel||f.status)||x.severity!==f.sev) CHG[f.id]={kind:'changed',from:x}; });
 PRIOR={when:String(d.report_generated_at||d.exported_at||''),gone:d.findings.filter(x=>!x.uid||!byUid[x.uid])};
 paintCompare(); toast(`Compared with an earlier report; loaded tracking for ${plural(loaded,'finding')}.`); }
function clearCompare(){ Object.keys(CHG).forEach(k=>delete CHG[k]); cmpOnly=false; PRIOR=null; paintCompare(); syncFilterUI(); renderFindings(); }
function paintCompare(){ $$('#flist .cmpb').forEach(b=>b.remove()); const bar=$('#cmpbar'); if(!bar) return;
 if(!PRIOR){ bar.hidden=true; $('#cmpchip').hidden=true; return; }
 FINDINGS.forEach(f=>{ const c=CHG[f.id]; if(!c) return;
   const txt=c.kind==='new'?'New':`Was ${c.from.severity!==f.sev?cap1(c.from.severity)+', ':''}${c.from.report_status}`;
   FNODES[f.id].querySelector('.f-title').insertAdjacentHTML('afterend',`<span class="cmpb ${c.kind}">${esc(txt)}</span>`); });
 const nNew=Object.values(CHG).filter(c=>c.kind==='new').length, nCh=Object.values(CHG).length-nNew, gone=PRIOR.gone;
 bar.hidden=false; $('#cmpchip').hidden=false;
 bar.innerHTML=`<div><b>Compared with the report from ${esc((PRIOR.when||'an earlier date').slice(0,10))}:</b> ${plural(nCh,'finding')} changed, ${nNew} new, ${gone.length} no longer reported.
   <button type="button" class="linkbtn" id="cmpclear">Clear comparison</button></div>
   ${gone.length?`<details><summary>No longer in this report (${gone.length})</summary><ul>${gone.map(x=>`<li><span class="mono">${esc(x.id)}</span> ${esc(x.title)} <span class="sub">(was ${esc(cap1(x.severity))}, ${esc(x.report_status)})</span></li>`).join('')}</ul></details>`:''}`;
 $('#cmpclear').onclick=clearCompare; renderFindings(); }

if($('#fchips')){
 $('#fchips').insertAdjacentHTML('beforeend',`<button type="button" class="fchip" id="stchip" hidden aria-label="Remove status filter"></button><button type="button" class="fchip" id="cmpchip" aria-pressed="false" hidden>Changed or new only</button>`);
 $('#stchip').onclick=()=>{ stFilter=null; syncFilterUI(); renderFindings(); };
 $('#cmpchip').onclick=()=>{ cmpOnly=!cmpOnly; syncFilterUI(); renderFindings(); };
 $('#fchips').insertAdjacentHTML('afterend',`<p class="lensnote" id="lensnote" hidden></p>
  <div class="cmpbar card pad" id="cmpbar" hidden></div>
  <div class="trackbar" id="trackbar"><span id="trackstat"></span><span class="tb-btns"><button type="button" class="btn" id="tx-csv">Export CSV</button><button type="button" class="btn" id="tx-json">Export JSON</button><button type="button" class="btn" id="tx-imp">Import…</button><input type="file" id="tx-file" accept=".json,application/json" hidden></span></div>`);
 $('#tx-csv').onclick=exportCSV; $('#tx-json').onclick=exportJSON; $('#tx-imp').onclick=()=>$('#tx-file').click();
 $('#tx-file').onchange=e=>{ const fl=e.target.files&&e.target.files[0]; if(!fl) return; const rd=new FileReader(); rd.onload=()=>importTracking(String(rd.result)); rd.readAsText(fl); e.target.value=''; };
 $('#lensnote').addEventListener('click',e=>{ const b=e.target.closest('[data-aud-set]'); if(b) setAud(b.dataset.audSet,true); });
 trackSummary(); setAud(document.body.dataset.audience||'exec');
}

/* evidence view: files that are not images, with size */
if($('#gallery')){ const files=ALL_EV.filter(x=>!x.e.img);
 if(!IMAGES.length) $('#gallery').remove();
 $('#evidence .sub').textContent=IMAGES.length?'Evidence attached to the findings in this report. Select an image to enlarge; use the arrow keys to move between images.':'Evidence attached to the findings in this report.';
 if(files.length) $('#evidence').insertAdjacentHTML('beforeend',`<h3 class="ev-files-h">${pm(MK.agg)}Attached files</h3><p class="sub">Listed by name. These files are not included in this report; ask the sender for them.</p><div class="tbl-wrap"><table class="data"><thead><tr><th>Finding</th><th>File</th><th>Description</th><th class="num">Size</th></tr></thead><tbody>${files.map(({e,f})=>`<tr><td><button type="button" class="lb-link mono" data-open="${esc(f.id)}">${esc(f.id)}</button></td><td>${pm(e)}<span class="mono">${esc(e.file)}</span></td><td>${e.cap&&e.cap!==e.file?esc(e.cap):''}</td><td class="num">${esc(fmtBytes(e.sz))}</td></tr>`).join('')}</tbody></table></div>`); }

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
