const el=id=>document.getElementById(id);
function node(tag,text,cls){const n=document.createElement(tag);n.textContent=String(text??'');if(cls)n.className=cls;return n;}
let payload,active,selected=null;
const groups=['introduced','persisting','resolved'];
function findings(){
 return active.documents.flatMap(d=>groups.flatMap(group=>(d.report[group]||[]).map((f,index)=>({group,path:d.path,f,key:d.path+'|'+group+'|'+index}))));
}
function sources(){
 const path=el('document').value;
 const base=active.baseline[path],current=active.current[path];
 el('same').textContent=base&&current&&base.sha256===current.sha256?'Source text is byte-identical between revisions. A target change can still create a finding.':'Source revisions differ. Numbered lines are the original fixture text.';
 const a=base?.text.split('\n')||[],b=current?.text.split('\n')||[];
 for(const [role,lines,other] of [['baseline',a,b],['current',b,a]]){
  const c=el(role);c.replaceChildren();
  if(!lines.length){c.append(node('p','No file in this revision.','empty'));continue;}
  const highlight=selected?.path===path&&(selected.group==='resolved'?'baseline':'current')===role?selected.f.lines:[];
  lines.forEach((line,i)=>{
   const row=node('div','','line'+(highlight?.includes(i+1)?' highlight':'')+(line!==other[i]?' changed':''));
   row.dataset.line=i+1;row.append(node('span',i+1,'num'),node('span',line||' '));c.append(row);
  });
  const first=c.querySelector('.highlight');if(first)c.scrollTop=Math.max(0,first.offsetTop-c.offsetTop-50);
 }
}
function describe(){
 const d=el('detail');d.replaceChildren();
 if(selected){
  const f=selected.f;const e=node('div','','detail');
  e.append(node('strong',selected.group[0].toUpperCase()+selected.group.slice(1)+': '+f.code),
   node('p','Source '+selected.path+' · '+(selected.group==='resolved'?'baseline':'current')+' line '+(f.lines||[]).join(', ')),
   node('p','Target '+f.target+(f['target-path']?' in '+f['target-path']:'')));
  for(const loc of f.locations||[])e.append(node('code',loc));
  d.append(e);
 }else d.append(node('p','No finding selected.','empty'));
}
function render(){
 const rows=findings(),filter=el('filter').value,visible=rows.filter(x=>filter==='all'||x.group===filter);
 for(const group of groups)el(group).textContent=rows.filter(r=>r.group===group).length;
 el('gate').textContent=active.result.exit?'Fail':'Pass';el('gate').classList.toggle('error',active.result.exit!==0);
 el('gateText').textContent='Native exit '+active.result.exit+' · '+(active.result.exit?'introduced reference findings':'no newly introduced findings');
 const list=el('findings');list.replaceChildren();
 if(!visible.some(x=>x.key===selected?.key))selected=visible[0]??null;
 if(selected)el('document').value=selected.path;
 for(const row of visible){
  const b=node('button','','finding '+row.group);b.type='button';b.dataset.finding=row.group;b.setAttribute('aria-pressed',String(row.key===selected?.key));
  b.append(node('span',row.group),node('strong',row.f.code+' · '+row.f.target),node('span',row.path+':'+(row.f.lines||[]).join(',')));
  b.onclick=()=>{selected=row;el('document').value=row.path;for(const child of list.querySelectorAll('button'))child.setAttribute('aria-pressed',String(child===b));describe();sources();};
  list.append(b);
 }
 if(!visible.length)list.append(node('p','No findings for this filter.','empty'));
 describe();sources();
}
function loadCase(){
 active=payload.cases.find(c=>c.key===el('case').value);
 el('document').replaceChildren();
 for(const path of new Set([...Object.keys(active.baseline),...Object.keys(active.current)])){
  const o=node('option',path);o.value=path;el('document').append(o);
 }
 selected=null;el('filter').value='all';render();
}
function download(name,raw){const u=URL.createObjectURL(new Blob([raw],{type:'application/json'}));const a=node('a','');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);}
async function start(){
 try{
  const r=await fetch('./evidence.json');if(!r.ok)throw new Error('Missing native evidence');
  payload=await r.json();if(payload.cases.length!==3)throw new Error('Incomplete native evidence');
  document.body.dataset.revision=payload.revision;el('revision').textContent='Source '+payload.revision.slice(0,12);
  for(const c of payload.cases){const o=node('option',c.title);o.value=c.key;el('case').append(o);}
  el('case').onchange=loadCase;el('filter').onchange=()=>{selected=null;render();};
  el('document').onchange=sources;
  el('download').onclick=()=>download(active.key+'-native.json',active.result.raw);
  el('evidence').onclick=()=>download(active.key+'-evidence.json',JSON.stringify({revision:payload.revision,...active},null,2)+'\n');
  loadCase();
 }catch(e){el('gate').textContent='Error';el('gateText').textContent=e.message;}
}
start();
