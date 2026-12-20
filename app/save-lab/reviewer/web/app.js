'use strict';

const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const state={records:[],byId:new Map(),current:null,draft:null,dirty:false,saving:null,timer:null,navigating:false,filters:{identity:'all',role:'all',status:'all',ceFilter:'all',excludeCe:'all',modeFilter:'all',playerCountFilter:'all',depthFilter:'all',resultFilter:'all',ceConflictKey:'all',style:'all',excludeStyle:'all',tagCount:'all',encounterFilter:'all',search:'',relicKeyword:'',equipmentKeyword:'',relicMode:'include',equipmentMode:'include',weaponKeyword:'',weaponMode:'include'}};
const reviewSaveLanes=new Map();
let battleQueue=[];
Object.assign(state,{fullDataReady:true,fullDataLoading:false,fullDataError:null,fullDataPromise:null,recordCount:0,dataMutationVersion:0});

let libraryParams=typeof location!=='undefined'?new URLSearchParams(location.search):new URLSearchParams();

let librarySubset=libraryParams.get('libraries')||'';

let libraryMode=librarySubset?'selection':libraryParams.get('library')||'current';

function libraryUrl(url){return libraryMode==='current'?url:url+(url.includes('?')?'&':'?')+(librarySubset?'libraries='+encodeURIComponent(librarySubset):'library='+encodeURIComponent(libraryMode));}

function selectedLibraryIds(){return state.selectedLibraryIds||(librarySubset?librarySubset.split(','):libraryMode==='all'?(state.libraries||[{id:'current'},{id:'legacy'}]).filter(x=>x.id!=='all').map(x=>x.id):[libraryMode]);}

function isMultiLibraryView(){return selectedLibraryIds().length>1;}

function wireRecordId(library,id){return isMultiLibraryView()&&library!=='current'?library+'::'+id:id;}

function receivesLibrary(library){return selectedLibraryIds().includes(library);}

function mergeImportedRecords(reports){

 const visible=[];const ids=selectedLibraryIds();

 const matchOf=r=>r.matchId||r.id.split('::').pop().replace(/:[123]$/,'');

 for(const raw of reports.flatMap(r=>r.recentRecords||[])){

  const library=raw.library||'current';if(!receivesLibrary(library))continue;

  const matching=state.records.filter(r=>r.id.split('::').pop()===raw.id&&r.library!==library);

  if(isMultiLibraryView()&&matching.some(r=>ids.indexOf(r.library)<ids.indexOf(library)))continue;

  if(isMultiLibraryView()&&matching.length){const removed=new Set(matching.map(r=>r.id));state.records=state.records.filter(r=>!removed.has(r.id));for(const id of removed){state.byId.delete(id);recordCache.delete(id)}}

  const row={...raw,id:wireRecordId(library,raw.id)},old=state.byId.get(row.id);if(old)Object.assign(old,row);else{state.records.push(row);state.byId.set(row.id,row)}recordCache.set(row.id,row);visible.push(row.id);

 }

 state.records.sort((a,b)=>b.date.localeCompare(a.date)||String(b.matchId||b.id).localeCompare(String(a.matchId||a.id))||(Number(a.seat)||0)-(Number(b.seat)||0)||a.id.localeCompare(b.id));

 const role=$('role'),previous=role.value;role.innerHTML='<option value="all">全部角色</option>'+[...new Set(state.records.map(r=>r.role))].map(r=>`<option>${esc(r)}</option>`).join('');role.value=previous||'all';

 return visible;

}

const legacyStorageKey=key=>libraryMode==='current'?key:(librarySubset?'selection:'+librarySubset:libraryMode)+':'+key;

const storageKey=key=>typeof liveReviewContext!=='undefined'&&liveReviewContext?'live:'+liveReviewContext.owner+':'+liveReviewContext.matchId+':'+key:key.startsWith('nr-draft-')&&state.portableSessionId?'session:'+state.portableSessionId+':'+legacyStorageKey(key):key==='nr-review-filters'?'nr-review-filters-shared-v1':legacyStorageKey(key);

let toastTimer;

function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,6000)}

async function api(url,body){if(body&&typeof parkedList!=='undefined'&&url!=='/api/portable/preferences')parkedList=null;if(typeof liveReviewRoute==='function'){const mapped=liveReviewRoute(url,body);url=mapped.url;body=mapped.body;}const r=await fetch(libraryUrl(url),body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});let data;try{data=await r.json()}catch{throw Error('本地服务暂未响应，请重新运行“启动配装审核”')}if(!r.ok){const error=Error(data.error||'操作失败');error.status=r.status;throw error}if(body&&!/^\/api\/(?:portable\/preferences|reviewer-open|player-library\/resolve|sync-config)(?:\?|$)/.test(url))state.dataMutationVersion=(state.dataMutationVersion||0)+1;return data}

function status(text,error=false){$('saveStatus').textContent=text;$('saveStatus').classList.toggle('error',error)}

const saveRequestWaiting=[];let saveRequestsActive=0;
function withSaveSlot(task){
 return new Promise((resolve,reject)=>{saveRequestWaiting.push({task,resolve,reject});pumpSaveRequests()});
}
function pumpSaveRequests(){
 while(saveRequestsActive<2&&saveRequestWaiting.length){
  const job=saveRequestWaiting.shift();saveRequestsActive++;
  Promise.resolve().then(job.task).then(job.resolve,job.reject).finally(()=>{saveRequestsActive--;pumpSaveRequests()});
 }
}

let preferenceQueue=Promise.resolve();

function store(key,value){const storedKey=storageKey(key),text=JSON.stringify(value);try{localStorage.setItem(storedKey,text)}catch{}if(state.persistentPreferences&&!state.portableSealed&&!key.startsWith('nr-draft-'))preferenceQueue=preferenceQueue.catch(()=>{}).then(()=>api('/api/portable/preferences',{key:storedKey,value:text}));}

async function loadPersistentPreferences(){try{const p=await api('/api/portable/preferences');state.persistentPreferences=p.enabled;state.portable=p.portable;document.body.classList.toggle('portable-mode',Boolean(p.portable));state.portableSessionId=p.sessionId;state.portableSealed=p.sealed;document.body.classList.toggle('portable-readonly',Boolean(p.sealed));for(const [key,value] of Object.entries(p.values||{}))localStorage.setItem(key,value);}catch{}}



function readStore(key,fallback){try{let saved=localStorage.getItem(storageKey(key));if(saved===null&&key==='nr-review-filters'&&!(typeof liveReviewContext!=='undefined'&&liveReviewContext))saved=localStorage.getItem(legacyStorageKey(key))??localStorage.getItem(key);return JSON.parse(saved)??fallback}catch{return fallback}}

function keywordText(text){return String(text||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'')}

const searchTextCache=new WeakMap();

function matchesKeyword(record,field,query,mode='include'){

 if(!query)return true;

 let cache=searchTextCache.get(record);if(!cache){cache={};searchTextCache.set(record,cache);}

 const text=record[field]||'';if(cache[field]?.text!==text)cache[field]={text,terms:text.split(/\r?\n/).map(keywordText),counts:new Map()};

 const entry=cache[field];if(!entry.counts.has(query))entry.counts.set(query,entry.terms.reduce((n,t)=>n+Number(t.includes(query)),0));

 const count=entry.counts.get(query);return mode==='exclude'?count===0:count>=(mode==='twice'?2:1);

}

function ceLocked(record){return Boolean(record?.illegalCe||record?.darkModifiedCe)}

function ceState(record){return record.ceStatus||(record.ce?'ce':'unknown')}

function ceCategoryMatches(record,f){if(f==='all'||!f)return true;if(f==='ce')return Boolean(record.ce||record.perfectCe||record.suspectedCe||record.illegalCe||record.darkModifiedCe);if(f==='perfect_dark')return Boolean(record.perfectCe&&record.darkModifiedCe);if(f==='perfect')return Boolean(record.perfectCe);if(f==='illegal')return Boolean(record.illegalCe);if(f==='dark')return Boolean(record.darkModifiedCe);if(f==='suspected'||f==='manual')return Boolean(record.suspectedCe);if(['blank','clean','unknown'].includes(f))return !ceCategoryMatches(record,'ce');return false;}

function ceMatches(record){return ceCategoryMatches(record,state.filters.ceFilter)&&(!state.filters.excludeCe||state.filters.excludeCe==='all'||!ceCategoryMatches(record,state.filters.excludeCe));}

function modeMatches(record){const mode=record.mode===undefined?(record.depth>0?'deep':'normal'):(Number(record.mode)===2?'deep':'normal');return (!state.filters.modeFilter||state.filters.modeFilter==='all'||state.filters.modeFilter===mode)&&(!state.filters.playerCountFilter||state.filters.playerCountFilter==='all'||Number(state.filters.playerCountFilter)===Number(record.playerCount||3));}

function depthMatches(record){const filter=state.filters.depthFilter||'all';return filter==='all'||Number(record.depth||0)===Number(filter);}

function resultMatches(record){const filter=state.filters.resultFilter||'all';if(filter==='all')return true;if(record.livePending)return false;return (record.interrupted?'interrupted':record.win?'win':'loss')===filter;}



function conflictMatches(record){

 const key=state.filters.ceConflictKey;if(!key||key==='all')return true;

 if(record.identity!=='队友')return false;

 return key.startsWith('steam:')?record.steamId===key.slice(6):key.startsWith('name:')?record.name.trim()===key.slice(5):false;

}

function selectedReviewTag(){

 if(state.filters.style==='__none__')return null;

 const selected=state.filters.style&&state.filters.style!=='all'?state.filters.style:null;if(selected)return selected;

 const query=state.filters.search.trim();if(!query)return null;

 const key=query+':'+(state.dataRevision||0);

 if(state.scopeQueryKey!==key){state.scopeQueryTag=state.records.some(r=>r.tags.includes(query))?query:null;state.scopeQueryKey=key;}

 return state.scopeQueryTag;

}

function confirmationScope(tags){

 const selected=selectedReviewTag();return selected?tags.includes(selected)?[selected]:[]:tags;

}

function reviewMatches(){return true;}

function syncDraftReview(){

 const d=state.draft;if(!d)return;

 d.ceStatus=ceState(d);d.ce=d.ceStatus==='ce';

 d.confirmedTags=[...new Set(d.confirmedTags||[])].filter(t=>d.tags.includes(t));

 d.reviewed=d.tags.length>0&&d.confirmedTags.length===d.tags.length;d.partial=d.confirmedTags.length>0&&!d.reviewed;

}

const ROLE_ALIAS={复仇者:'蜗',隐士:'隐',执行者:'执',追踪者:'追',女爵:'爵',学者:'学',送葬者:'修',无赖:'赖',守护者:'鹰',铁之眼:'眼'};
function recordStyleTags(r){
 const out=new Set(r.tags||[]);
 const alias=r.alias||ROLE_ALIAS[r.role]||'';
 const cat=state.styleCatalog||{};
 const magic=cat.magic||[],incant=cat.incantation||[];
 if(alias&&(magic.length||incant.length)){
  for(const tag of r.tags||[]){
   const plain=tag.endsWith(alias)?tag.slice(0,-alias.length):tag;
   if(magic.includes(plain))out.add('法'+alias);
   if(incant.includes(plain))out.add('祷'+alias);
  }
 }
 return out;
}
function filtered(ignoreStyle=false,ignoreExcluded=false,ignoreReviewStatus=false){const f=state.filters,q=f.search.trim().toLowerCase(),relic=keywordText(f.relicKeyword),equipment=keywordText(f.equipmentKeyword),weapon=keywordText(f.weaponKeyword);return state.records.filter(r=>{const styleSet=(!ignoreStyle&&f.style&&f.style!=='all'&&f.style!=='__none__')||(!ignoreExcluded&&f.excludeStyle&&f.excludeStyle!=='all')?recordStyleTags(r):null;return (f.identity==='all'||r.identity===f.identity)&&(f.role==='all'||r.role===f.role)&&(ignoreReviewStatus||reviewMatches(r))&&ceMatches(r)&&(!f.encounterFilter||f.encounterFilter==='all'||r.identity!=='本人'&&Boolean(r.steamId)&&Number(r.encounterCount??r.matchCount)>1)&&modeMatches(r)&&depthMatches(r)&&resultMatches(r)&&conflictMatches(r)&&(!f.tagCount||f.tagCount==='all'||f.tagCount==='modified'&&r.modified||f.tagCount==='unmodified'&&!r.modified||f.tagCount==='multiple'&&new Set(r.tags).size>2||f.tagCount==='two'&&new Set(r.tags).size===2||f.tagCount==='single'&&new Set(r.tags).size===1)&&(ignoreStyle||!f.style||f.style==='all'||(f.style==='__none__'?r.tags.length===0:styleSet.has(f.style)))&&(ignoreExcluded||!f.excludeStyle||f.excludeStyle==='all'||!styleSet.has(f.excludeStyle))&&matchesKeyword(r,'relicSearch',relic,f.relicMode)&&matchesKeyword(r,'equipmentSearch',equipment,f.equipmentMode)&&matchesKeyword(r,'weaponSearch',weapon,f.weaponMode)&&(!q||(/^7656119\d{10}$/.test(q)?String(r.steamId)===q:[r.name,r.steamId,r.steamName,r.role,r.date,r.boss,r.approvalId,...r.tags].join(' ').toLowerCase().includes(q)));})}

function styleCounts(){

 const counts=new Map();

 // Each option previews selecting that tag, including its own approval state.

 for(const r of filtered(true,false,true)){if(!r.tags.length)counts.set('__none__',(counts.get('__none__')||0)+1);for(const tag of recordStyleTags(r))if(reviewMatches(r,tag))counts.set(tag,(counts.get(tag)||0)+1);}

 return counts;

}

function renderStyleFilter(){

 const counts=styleCounts();

 const selected=state.filters.style||'all',styles=[...counts].filter(([tag])=>tag!=='__none__').sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],'zh-CN'));

 if(selected!=='all'&&selected!=='__none__'&&!counts.has(selected))styles.push([selected,0]);

 $('style').innerHTML='<option value="all">全部流派</option><option value="__none__">无流派（'+(counts.get('__none__')||0)+'）</option>'+styles.map(([tag,n])=>`<option value="${esc(tag)}">${esc(tag)}（${n}）</option>`).join('');$('style').value=selected;

 const excludedCounts=new Map();for(const r of filtered(false,true))for(const tag of recordStyleTags(r))excludedCounts.set(tag,(excludedCounts.get(tag)||0)+1);

 const excluded=state.filters.excludeStyle||'all',excludedStyles=[...excludedCounts].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],'zh-CN'));

 if(excluded!=='all'&&!excludedCounts.has(excluded))excludedStyles.push([excluded,0]);

 $('excludeStyle').innerHTML='<option value="all">不排除流派</option>'+excludedStyles.map(([tag,n])=>`<option value="${esc(tag)}">${esc(tag)}（${n}）</option>`).join('');$('excludeStyle').value=excluded;

}

function renderFilterSummary(){

 const labels=[];

 for(const [key,value] of Object.entries(state.filters)){

  if(!value||value==='all'||key==='search')continue;

  if(key==='relicMode'||key==='equipmentMode'||key==='weaponMode')continue;

  if(key==='ceConflictKey'){labels.push('CE复核：'+value.replace(/^(steam|name):/,''));continue;}

  if(key==='excludeStyle'){labels.push('排除流派：'+value);continue;}

  if(key==='relicKeyword'){labels.push('遗物'+(state.filters.relicMode==='exclude'?'不包含':state.filters.relicMode==='twice'?'至少2条匹配':'包含')+'：'+value);continue;}

  if(key==='weaponKeyword'){labels.push('武器'+(state.filters.weaponMode==='exclude'?'不包含':'包含')+'：'+value);continue;}

  if(key==='equipmentKeyword'){labels.push('装备'+(state.filters.equipmentMode==='exclude'?'不包含':state.filters.equipmentMode==='twice'?'至少2条匹配':'包含')+'：'+value);continue;}

  const control=$(key),option=Array.from(control.options||[]).find(o=>o.value===value);

  labels.push(option?.textContent||value);

 }

 $('filterCount').textContent=labels.length?'已选 '+labels.length+' 项':'';

 $('activeFilters').textContent=labels.join(' · ');$('activeFilters').title=labels.join(' · ');$('activeFilters').hidden=!labels.length;

}

function adjacentBattle(direction=1,list=filtered()){

 const current=state.current;if(!current)return;

 const matchKey=r=>r.matchId||r.id.replace(/:\d+$/,''),key=matchKey(current);

 const groups=new Map();for(const r of list){const k=matchKey(r);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(r);}

 const keys=[...groups.keys()];let at=keys.indexOf(key),target;

 if(at>=0)target=keys[at+direction];

 else {const full=[...new Set(state.records.map(matchKey))],anchor=full.indexOf(key);if(anchor<0)return;for(let i=anchor+direction;i>=0&&i<full.length;i+=direction)if(groups.has(full[i])){target=full[i];break;}}

 if(!target)return;

 const own=groups.get(key),ordinal=own?own.findIndex(r=>r.id===current.id):-1,people=groups.get(target);

 return (people[ordinal>=0?ordinal:0]||people.at(-1))?.id;

}

async function navigateBattle(direction){
 if(!state.current)return;
 if(state.navigating){if(battleQueue.length<8)battleQueue.push(direction);return}
 try{const target=adjacentBattle(direction);if(target)await openRecord(target)}catch(e){toast(e.message)}
 finally{if(battleQueue.length)Promise.resolve().then(()=>navigateBattle(battleQueue.shift()))}
}

function adjacentMatch(direction=1,list=filtered()){

 const id=state.current?.id,at=list.findIndex(r=>r.id===id);

 if(at>=0)return list[at+direction]?.id;

 // A saved edit can remove the current record from the filtered list.

 // Retain its position in the full queue rather than treating -1 as the start.

 const anchor=state.records.findIndex(r=>r.id===id);if(anchor<0)return;

 const matching=new Set(list.map(r=>r.id));

 for(let i=anchor+direction;i>=0&&i<state.records.length;i+=direction)if(matching.has(state.records[i].id))return state.records[i].id;

}

function renderCeQuickActions(){

 const toggle=$('showCeQuickActions');if(!toggle)return;

 const enabled=readStore('nr-show-ce-quick-actions',false);toggle.checked=enabled;

 for(const id of ['quickCe','quickClean','quickPerfect']){const button=$(id);if(button){button.hidden=!enabled||id==='quickCe';button.disabled=!state.current||state.current.identity!=='队友';}}

}

function ceQueueLabel(r){if(r.illegalCe)return '非法CE';if(r.perfectCe&&r.darkModifiedCe)return '完美CE';if(r.darkModifiedCe)return '暗改CE';if(r.perfectCe)return '完美遗物';if(r.suspectedCe)return '疑似CE';return ceState(r)==='ce'?'疑似CE':'';}

function revealCurrentQueueRecord(){

 const list=$('recordList'),item=list.querySelector('.record-item.current');if(!item)return false;

 const box=list.getBoundingClientRect(),row=item.getBoundingClientRect(),heading=item.closest('.queue-match-group')?.querySelector('.queue-match-heading'),offset=heading?.getBoundingClientRect().height||0;

 if(row.top<box.top+offset||row.height>box.height-offset)list.scrollTop+=row.top-box.top-offset;

 else if(row.bottom>box.bottom)list.scrollTop+=row.bottom-box.bottom;

 return true;

}

function encounterRowsHtml(data){

 return `<div class="encounter-toolbar"><button class="primary" data-expand-player="${esc(data.steamId)}">在主列表查看此玩家</button><span class="hint">全部库 · 按SteamID筛选</span></div>`+(data.matches.map(m=>`<section class="encounter-match"><header><time>${esc(m.date)}</time><strong>${esc(m.boss)}</strong>${Number(m.depth)>0?`<span class="depth">深度 ${esc(m.depth)}</span>`:''}<span>${m.interrupted?'中断':m.win?'胜利':'失败'}</span></header><div>${m.people.map(p=>{const ce=ceQueueLabel(p),note=String(p.accountNotes||'').trim();return `<a class="encounter-player ${String(p.steamId)===String(data.steamId)?'encounter-peer':''}" href="/?library=${encodeURIComponent(p.library)}&record=${encodeURIComponent(p.id)}" target="_blank" rel="noopener"><div class="encounter-identity"><span>${esc(p.color||'')} · ${esc(p.name)} · ${esc(p.role)}${p.identity==='本人'?' · 本人':''}</span>${note?`<span class="encounter-note" title="${esc(note)}">${esc(note)}</span>`:''}</div><div class="encounter-extra"><small>${esc((p.tags||[]).join('、'))}</small>${ce?`<span class="ce-marker">${esc(ce)}</span>`:''}</div></a>`;}).join('')}</div></section>`).join('')||'<p>没有已保存的同场对局。</p>');

}

async function openEncounters(sid){

 try{const data=await api('/api/encounters?steamId='+encodeURIComponent(sid));showDetails('同场对局 · '+data.matchCount+' 场',encounterRowsHtml(data));}catch(e){toast(e.message)}

}

async function expandEncounterPlayer(sid){

 try{if(libraryMode!=='all'||typeof liveReviewContext!=='undefined'&&liveReviewContext){$('details').close();await reviewerNavigate('/?library=all&playerSteam='+encodeURIComponent(sid));return;}

 $('details').close();state.filters=clearedFilters();state.filters.search=sid;updateFilterControls();await applyFilters();}catch(e){toast(e.message)}

}



function queueRowHtml(r){

 const note=String(r.accountNotes||'').replace(/\s+/g,' ').trim(),ce=ceQueueLabel(r),count=Number(r.encounterCount??r.matchCount)||0,showCount=r.identity!=='本人'&&Boolean(r.steamId)&&count>1;

 return `<button class="record-item ${r.id===state.current?.id?'current':''}" data-id="${esc(r.id)}"><span class="list-title"><strong title="${esc(r.name)}">${esc(r.name)}</strong>${note?`<span class="queue-player-note" title="${esc(r.accountNotes)}">${esc(note)}</span>`:''}</span><small class="queue-player-meta"><span class="queue-player-basics">${r.liveConnection?'已连接':esc(r.role)+' · '+r.identity+' · '+r.date.slice(5,10)}</span>${showCount?`<span class="queue-encounters">同场 ${count} 次</span>`:''}</small><span class="queue-tag-line"><span class="queue-tags ${new Set(r.tags).size>1?'multiple-tags':''}" title="${esc(r.tags.join('、'))}">${r.tags.map(tag=>`<span data-queue-tag>${esc(tag)}</span>`).join('')}<span class="queue-tags-more" hidden></span></span>${ce?`<span class="ce-marker">${ce}</span>`:''}</span></button>`;

}

function queueMatchKey(r){return r.liveConnection?'connected':r.matchId||r.id.split('::').pop().replace(/:[123]$/,'');}

function queueMatchHeaderHtml(r){

 if(r.liveConnection)return '<header class="queue-match-heading"><span>出击前</span></header>';

 const outcome=r.livePending?'进行中':r.interrupted?'中断':r.win?'胜利':'失败',outcomeClass=r.livePending?'pending-match':r.interrupted?'interrupted':r.win?'win':'loss';

 return `<header class="queue-match-heading" title="${esc(r.boss||'')} · ${esc(r.date||'')} · ${outcome}"><span class="queue-match-boss">${esc(r.boss||'夜王未记录')}</span>${Number(r.depth)>0?`<span class="depth">${esc(r.depth)}</span>`:''}<span class="${outcomeClass}">${outcome}</span><time>${esc((r.date||'').slice(5,16))}</time></header>`;

}

function queueHasActiveFilters(){

 return Object.entries(state.filters).some(([key,value])=>!['relicMode','equipmentMode','weaponMode'].includes(key)&&value!==null&&value!==undefined&&String(value).trim()!==''&&value!=='all');

}

function queueGroupsHtml(records){

 const groups=[];

 for(const r of records){const key=queueMatchKey(r),last=groups[groups.length-1];if(last?.key===key)last.rows.push(r);else groups.push({key,rows:[r]});}

 const showHeading=!queueHasActiveFilters();

 return groups.map(group=>`<section class="queue-match-group" data-match-id="${esc(group.key)}">${showHeading?queueMatchHeaderHtml(group.rows[0]):''}${group.rows.map(queueRowHtml).join('')}</section>`).join('');

}

function queueWholeMatchRange(list,start,end){

 while(start>0&&queueMatchKey(list[start])===queueMatchKey(list[start-1]))start--;

 while(end<list.length&&end>0&&queueMatchKey(list[end])===queueMatchKey(list[end-1]))end++;

 return {start,end};

}

function fitQueueTags(root=$('recordList')){

 for(const container of root.querySelectorAll('.queue-tags')){

  const tags=[...container.querySelectorAll('[data-queue-tag]')],more=container.querySelector('.queue-tags-more');if(!more||!tags.length)continue;

  tags.forEach(tag=>tag.hidden=false);more.hidden=true;

  const available=container.clientWidth,gap=4,widths=tags.map(tag=>tag.getBoundingClientRect().width);

  if(widths.reduce((a,b)=>a+b,0)+gap*(tags.length-1)<=available)continue;

  more.textContent='+'+tags.length;more.hidden=false;const badge=more.getBoundingClientRect().width;

  let used=0,shown=0;for(const width of widths){if(used+width+gap+badge>available)break;used+=width+gap;shown++;}

  tags.forEach((tag,i)=>tag.hidden=i>=shown);more.textContent='+'+(tags.length-shown);more.title='全部流派：'+tags.map(tag=>tag.textContent).join('、');

 }

}

// Full scrollbar range with only the visible matches and a small buffer mounted.
function queueOffsets(list){
 const offsets=[0],headers=!queueHasActiveFilters();
 let previous;
 for(let i=0;i<list.length;i++){
  const key=queueMatchKey(list[i]),first=i===0||key!==previous;
  // 80px per player, 2px gap, 10px per group, optional 25px heading + 2px gap.
  offsets.push(offsets[i]+80+(first?10+(headers?27:0):2));
  previous=key;
 }
 return offsets;
}
function queueIndex(offsets,y){
 let lo=0,hi=offsets.length-1;
 while(lo<hi){const mid=(lo+hi+1)>>1;if(offsets[mid]<=y)lo=mid;else hi=mid-1}
 return lo;
}
function paintQueueWindow(list,start,end,preserve=false,offsets=queueOffsets(list)){
 ({start,end}=queueWholeMatchRange(list,start,end));
 const box=$('recordList'),scroll=box.scrollTop;
 const spacer=h=>'<div aria-hidden="true" style="flex:0 0 '+h+'px"></div>';
 box.innerHTML=spacer(offsets[start])+queueGroupsHtml(list.slice(start,end))+spacer(offsets[list.length]-offsets[end]);
 state.queueWindow={list,start,end,offsets,filterKey:state.renderedFilterKey,filters:JSON.stringify(state.filters)};
 if(preserve)box.scrollTop=scroll;
 fitQueueTags(box);
}
let queueScrollScheduled=false;
function syncQueueViewport(){
 if(queueScrollScheduled)return;queueScrollScheduled=true;
 requestAnimationFrame(()=>{
  queueScrollScheduled=false;
  const box=$('recordList'),w=state.queueWindow;
  if(!w||w.filterKey!==state.renderedFilterKey||!w.list.length)return;
  const first=queueIndex(w.offsets,box.scrollTop),last=queueIndex(w.offsets,box.scrollTop+box.clientHeight);
  if((w.start===0||first>=w.start+5)&&(w.end===w.list.length||last<w.end-5))return;
  paintQueueWindow(w.list,Math.max(0,first-18),Math.min(w.list.length,last+19),true,w.offsets);
 });
}
$('recordList').addEventListener('scroll',syncQueueViewport,{passive:true});
if(typeof ResizeObserver!=='undefined'){
 let width=0;new ResizeObserver(()=>{const next=$('recordList').clientWidth;if(next!==width){width=next;fitQueueTags();}syncQueueViewport()}).observe($('recordList'));
}

function renderQueue(){

 $('exitConflictReview').hidden=!state.filters.ceConflictKey||state.filters.ceConflictKey==='all';

 const filterKey=JSON.stringify(state.filters)+':'+(state.dataRevision||0);

 if(state.renderedFilterKey!==filterKey){renderStyleFilter();renderFilterSummary();state.renderedFilterKey=filterKey;}

 const list=filtered(),at=list.findIndex(r=>r.id===state.current?.id);$('resultCount').textContent=list.length;

 const queueKey=filterKey+':'+(state.current?.id||'');if(state.renderedQueueKey!==queueKey){

  const w=state.queueWindow,sameFilters=w?.filters===JSON.stringify(state.filters);

  const retain=sameFilters&&(at<0||at>=w.start&&at<w.end||state.queueVisibleKey===JSON.stringify(state.filters)+':'+(state.current?.id||''));

  const start=retain?Math.min(w.start,Math.max(0,list.length-1)):Math.max(0,at-15),end=Math.min(list.length,retain?Math.max(start+60,w.end):start+60);

  paintQueueWindow(list,start,end,Boolean(retain));state.renderedQueueKey=queueKey;syncQueueViewport();

 }

 const visibleKey=JSON.stringify(state.filters)+':'+(state.current?.id||'');if(state.queueVisibleKey!==visibleKey&&revealCurrentQueueRecord())state.queueVisibleKey=visibleKey;

 const countLabel=`当前 ${at>=0?at+1:'—'} / ${list.length}`,approvalId=state.current?.approvalId?'　'+state.current.approvalId:'';
 $('position').textContent=list.length?(state.fullDataLoading?`${countLabel}　全部记录加载中${approvalId}`:state.fullDataError?`${countLabel}　全部记录加载失败，点击重试`:countLabel+approvalId):(state.fullDataLoading?'全部记录加载中':state.fullDataError?'全部记录加载失败，点击重试':'当前筛选无记录');

 renderCeQuickActions();

}

function renderTags(){syncDraftReview();const d=state.draft;if(!d)return;

 $('tagList').innerHTML=d.tags.map((t,i)=>`<span class="tag-group"><span class="tag">${esc(t)}</span><button class="tag-remove" data-remove="${i}" aria-label="移除 ${esc(t)}">×</button></span>`).join('')||'<span class="hint">暂无流派</span>';

 $('baseTags').textContent=state.current.baseTags.join('、')||'未匹配流派';

 $('ceStatus').value=d.perfectCe?'perfect':(d.ceStatus==='ce'?'suspected':'unknown');$('systemCeLabel').textContent=(d.illegalCe||d.darkModifiedCe)?ceQueueLabel(d):'';

 const choices=[...new Set(state.records.filter(r=>r.role===state.current.role).flatMap(r=>r.tags))];$('tagChoices').innerHTML=choices.map(t=>`<option value="${esc(t)}"></option>`).join('');}



function effects(item){return [...item.positive.map(t=>`<p class="effect">${esc(t)}</p>`),...item.negative.map(t=>`<p class="effect negative">${esc(t)}</p>`)].join('')}

function weaponBody(w){return `${w.skill&&w.skill!=='无战技'?`<p class="skill">战技：${esc(w.skill)}</p>`:''}${effects(w)}${w.spells.map(t=>`<p class="spell">法术：${esc(t)}</p>`).join('')}`}

function relicBody(r){

 if(r.unavailable)return '<p class="skill">此记录的遗物未完整解析</p>';if(r.empty)return '';

 if(Array.isArray(r.displayEffects))return r.displayEffects.map(e=>`<p class="effect ${e.negative===true?'negative':e.negative===null?'unknown-effect':''}" title="原始${e.source==='positive'?'正面':'负面'}槽${e.slot} · 效果ID ${e.effectId}">${esc(e.text)}</p>`).join('')||'<p class="skill">无已解析词条</p>';

 return effects(r)||'<p class="skill">无已解析词条</p>';

}

function officialRelicMarker(record,relic){return record.relicAudit?.items?.some(q=>q.slot===relic.slot&&q.status==='official')?'<small class="official-relic">官方遗物</small>':''}

function applyEquipmentView(legacy){
 const buttons=[...document.querySelectorAll('.view-switch [data-view]')];
 const view=legacy?'weapons':readStore('nr-equipment-view','all');
 $('equipment').dataset.view=view;
 for(const button of buttons){button.hidden=legacy&&button.dataset.view!=='weapons';button.classList.toggle('selected',button.dataset.view===view)}
 $('legacyInfo').hidden=!legacy;
}

function renderRecord(){

 const r=state.current,d=state.draft,legacy=Boolean(r?.legacyResult);if(typeof renderRecordSteam==='function')renderRecordSteam();document.body.classList.toggle('no-record',!r);$('emptyState').hidden=!!r;if(!r){$('evidence').hidden=false;$('legacyInfo').hidden=true;renderCeReviewNotice();renderQueue();return}
 $('evidence').hidden=legacy;applyEquipmentView(legacy);

  $('recordMeta').textContent=`${r.libraryName||'默认库'}　/　${r.identity}　/　${r.role}　/　等级 ${r.level}　/　${r.color||'未知'}色队员${r.steamId?'　/　'+(r.steamName||'昵称暂未获取')+' · '+r.steamId:''}`;$('personName').textContent=r.name;

 $('matchMeta').innerHTML=`<span>${esc(r.date.slice(0,19))}</span><span>${esc(r.boss)}</span><span class="depth">${Number(r.depth)>0?'深度 '+r.depth:esc(r.modeName||'普通')}</span><span class="${r.livePending?'pending-match':r.interrupted?'interrupted':r.win?'win':'loss'}">${r.livePending?'进行中':r.interrupted?'中断':r.win?'胜利':'失败'}</span>${r.livePending?'':`<span>${Number(r.minutes).toFixed(1)} 分钟</span>`}`;

 if((r.loadoutVersions||[]).length>1)$('matchMeta').innerHTML+=`<span class="loadout-version-switch" title="同一人员记录的不同配装；统计只计一次">${r.loadoutVersions.map((v,i)=>`<button class="quiet ${v.key===r.loadoutVersionKey?'selected':''}" data-loadout="${esc(v.key)}">配装 ${i+1}</button>`).join('')}</span>`;


 if(r.liveConnection){$('recordMeta').textContent='出击前 · '+(r.steamName||r.steamId);$('matchMeta').textContent=r.connectionSummary||'暂无记录';}

 $('weaponGrid').innerHTML=r.weapons.map((w,i)=>`<article class="gear-card ${w.empty?'empty':''}"><div class="card-head"><strong><small>${w.slot}　</small>${esc(w.name)}</strong></div><div class="card-body">${weaponBody(w)}</div></article>`).join('');

 const relicCard=x=>`<article class="gear-card ${x.empty||x.unavailable?'empty':''}"><div class="card-head"><strong>遗物 ${x.slot} <small>${esc(x.kind)}</small> ${officialRelicMarker(r,x)}</strong></div><div class="card-body">${relicBody(x)}</div></article>`;
 const isDeep=r.mode===undefined?Number(r.depth)>0:Number(r.mode)===2;
 $('equipment').classList.toggle('normal-mode',!isDeep);
 $('normalRelicGrid').innerHTML=r.relics.filter(x=>x.slot<=3).map(relicCard).join('');
 $('deepRelicGrid').innerHTML=isDeep?r.relics.filter(x=>x.slot>3).map(relicCard).join(''):'';

 $('talismanCount').textContent=r.talismans.length;const tHtml='<span>护符</span>'+ (r.talismans.map((t,i)=>`<button data-talisman="${i}" title="点击查看详细效果">${esc(t.name)}</button>`).join('')||'<span>无</span>');$('talismanStrip').innerHTML=tHtml;if($('talismanStrip2'))$('talismanStrip2').innerHTML=tHtml;

 $('talismanCards').innerHTML=Array.from({length:2},(_,i)=>{const t=r.talismans[i];return `<article class="gear-card talisman-card ${t?'':'empty'}"><div class="card-head"><strong><small>护符 ${i+1}　</small>${esc(t?.name||'空槽')}</strong></div><div class="card-body">${t?`<p class="effect">${esc(t.text).replace(/\n/g,'<br>')}</p>`:''}</div></article>`}).join('');

 $('ceStatus').value=d.perfectCe?'perfect':(d.ceStatus==='ce'?'suspected':'unknown');$('systemCeLabel').textContent=(d.illegalCe||d.darkModifiedCe)?ceQueueLabel(d):'';$('ceStatus').disabled=false;$('ceSection').classList.remove('own');$('notes').value=d.notes;

 $('relicAuditDetails').hidden=true;renderCeReviewNotice();

 renderTags();renderQueue();

}

function markDirty(mode='text'){
 if(!state.current)return;
 syncDraftReview();
 const current=state.current,id=current.id;
 let lane=reviewSaveLanes.get(id);
 if(!lane){
  lane={id,baseVersion:Number.isInteger(current.version)?current.version:0,localSeq:0,ackedSeq:0,latestDraft:null,latestMeta:null,pending:null,inFlightSeq:null,running:false,timer:null,retryTimer:null,retries:0,error:'',structural:mode!=='text',autoAdvance:true};
  reviewSaveLanes.set(id,lane);
 }
 if(!Number.isInteger(lane.baseVersion))lane.baseVersion=Number.isInteger(current.version)?current.version:0;
 lane.localSeq++;
 lane.latestDraft=cloneReviewDraft(state.draft);
 lane.latestMeta=reviewMeta(current);
 lane.autoAdvance=true;
 if(mode!=='text')lane.structural=true;
 if(lane.retryTimer){clearTimeout(lane.retryTimer);lane.retryTimer=null;}
 if(lane.error){lane.error='';lane.retries=0;}
 if(lane.timer){clearTimeout(lane.timer);lane.timer=null;}
 state.dirty=true;
 applyReviewDraftLocal(id,lane.latestDraft);
 store('nr-draft-'+id,state.draft);
 if(mode==='text'){
  lane.timer=setTimeout(()=>{lane.timer=null;enqueueReviewLane(id)},450);
 }else{
  state.dataRevision=(state.dataRevision||0)+1;
  renderQueue();
  enqueueReviewLane(id);
 }
 refreshSaveStatus();
}

function applyLoadoutSync(sync){

 if(!sync)return '';
 const changedIds=[];

 for(const row of sync.records||[]){

  if(!receivesLibrary(row.library))continue;

  const id=wireRecordId(row.library,row.id);

  const existing=state.byId.get(id);if(existing&&existing.version>row.version)continue;

  if(existing){Object.assign(existing,row,{id});changedIds.push(id)}
  recordCache.delete(id);

 }

 if((sync.records||[]).length)state.dataRevision=(state.dataRevision||0)+1;
 for(const id of changedIds)if(typeof refreshMountedRecordRow==='function')refreshMountedRecordRow(id);

 return `；同步流派 ${sync.tagsUpdated} 条、CE ${sync.ceUpdated} 条（人工保护：流派 ${sync.protectedTags} 条、CE ${sync.protectedCe} 条）`;

}

function reviewMeta(record){
 const meta={};
 if(record&&record.liveRecordVersion!==undefined)meta.liveRecordVersion=record.liveRecordVersion;
 if(record&&record.liveBase!==undefined)meta.liveBase=JSON.parse(JSON.stringify(record.liveBase));
 return meta;
}
function cloneReviewDraft(draft){return JSON.parse(JSON.stringify(draft||{}))}
function applyReviewDraftLocal(id,draft){
 const targets=[state.current?.id===id?state.current:null,recordCache.get(id),state.byId.get(id)];
 const seen=new Set();
 for(const record of targets){
  if(!record||seen.has(record))continue;seen.add(record);
  record.tags=[...(draft.tags||[])];
  record.notes=draft.notes||'';
  record.confirmedTags=[...(draft.confirmedTags||[])];
  record.reviewed=Boolean(draft.reviewed);
  record.partial=Boolean(draft.partial);
  record.reviewStatus=record.reviewed?'complete':record.partial?'partial':'pending';
  record.ceStatus=draft.ceStatus||'unknown';record.ce=record.ceStatus==='ce';
  record.manualCeStatus=record.ceStatus;
  record.manualPerfectCe=Boolean(record.ce&&draft.perfectCe);
  record.manualSuspectedCe=Boolean(record.ce&&!record.manualPerfectCe);
  record.perfectCe=record.manualPerfectCe;
  record.suspectedCe=Boolean(record.ce&&!record.perfectCe&&!record.illegalCe&&!record.darkModifiedCe);
  const base=new Set(record.baseTags||[]),current=new Set(record.tags);
  record.modified=[...current].some(t=>!base.has(t))||[...base].some(t=>!current.has(t));
 }
}
function reviewLaneFor(id,record){
 let lane=reviewSaveLanes.get(id);
 if(!lane){
  lane={id,baseVersion:Number.isInteger(record?.version)?record.version:0,localSeq:0,ackedSeq:0,latestDraft:null,latestMeta:{},pending:null,inFlightSeq:null,running:false,timer:null,retryTimer:null,retries:0,error:'',structural:false,autoAdvance:true};
  reviewSaveLanes.set(id,lane);
 }
 return lane;
}
function reviewLaneError(lane){
 if(!lane||!lane.error)return '';
 return lane.error||'保存失败';
}
function reviewSavePending(){
 if(state.dirty)return true;
 for(const lane of reviewSaveLanes.values())if(lane.localSeq>lane.ackedSeq||lane.running||lane.pending||lane.timer||lane.retryTimer)return true;
 return false;
}
function playerNoteErrorText(){return typeof playerNoteError==='function'?playerNoteError():''}
function playerNoteWorkPending(){return typeof playerNotePending==='function'&&playerNotePending()}
function saveWorkError(){for(const lane of reviewSaveLanes.values()){const error=reviewLaneError(lane);if(error)return error}return playerNoteErrorText()}
function saveWorkPending(){return reviewSavePending()||playerNoteWorkPending()}
function refreshSaveStatus(){
 const node=$('saveStatus');if(!node)return;
 const error=saveWorkError();
 if(error){
  status('未保存：'+error,true);node.title='点击重试';node.style.cursor='pointer';
 }else if(saveWorkPending()){
  status('正在保存到电脑…');node.title='';node.style.cursor='';
 }else{
  status('已保存到电脑');node.title='';node.style.cursor='';
 }
}
function reviewPendingLatest(lane){
 if(!lane||lane.localSeq<=lane.ackedSeq||!lane.latestDraft)return null;
 return {draft:cloneReviewDraft(lane.latestDraft),seq:lane.localSeq,structural:Boolean(lane.structural)};
}
function enqueueReviewLane(id,options={}){
 const lane=reviewSaveLanes.get(id);if(!lane)return;
 if(lane.timer){clearTimeout(lane.timer);lane.timer=null}
 if(options.reset){
  if(lane.retryTimer){clearTimeout(lane.retryTimer);lane.retryTimer=null}
  lane.error='';lane.retries=0;
 }
 const latest=reviewPendingLatest(lane);if(!latest)return;
 if(lane.inFlightSeq===latest.seq)return;
 if(lane.error||lane.retryTimer){
  if(!lane.pending||lane.pending.seq<latest.seq)lane.pending=latest;
  return;
 }
 if(!lane.pending||lane.pending.seq<latest.seq)lane.pending=latest;
 if(!lane.running)startReviewLane(lane);
}
function queueActiveReview(){
 if(!state.current)return;
 const id=state.current.id;let lane=reviewSaveLanes.get(id);
 if(!lane){
  if(!state.dirty)return;
  lane=reviewLaneFor(id,state.current);
  lane.localSeq=Math.max(1,lane.localSeq);
  lane.latestDraft=cloneReviewDraft(state.draft);
  lane.latestMeta=reviewMeta(state.current);
  applyReviewDraftLocal(id,lane.latestDraft);
  lane.structural=true;
 }
 if(!lane.latestDraft&&state.dirty){
  lane.localSeq=Math.max(1,lane.localSeq);
  lane.latestDraft=cloneReviewDraft(state.draft);
  lane.latestMeta=reviewMeta(state.current);
 }
 enqueueReviewLane(id);
}
function retryReviewLane(lane){
 if(!lane||lane.localSeq<=lane.ackedSeq)return;
 if(lane.retryTimer){clearTimeout(lane.retryTimer);lane.retryTimer=null}
 if(!lane.pending)lane.pending=reviewPendingLatest(lane);
 if(!lane.running)startReviewLane(lane);
}
function scheduleReviewRetry(lane,error){
 if(error&&(error.status===400||error.status===409))return;
 if(lane.retries>=3)return;
 const delays=[800,1800,3500];const delay=delays[Math.min(lane.retries,delays.length-1)];lane.retries++;
 lane.retryTimer=setTimeout(()=>{lane.retryTimer=null;retryReviewLane(lane)},delay);
}
function reviewSavedMeta(lane,saved){
 if(saved&&saved.liveRecordVersion!==undefined)lane.latestMeta.liveRecordVersion=saved.liveRecordVersion;
 if(saved&&saved.liveBase!==undefined)lane.latestMeta.liveBase=saved.liveBase===null?null:JSON.parse(JSON.stringify(saved.liveBase));
}
const REVIEW_RESULT_FIELDS=['effectiveAudit','liveBase','liveRecordVersion','tags','ce','ceStatus','perfectCe','manualPerfectCe','manualSuspectedCe','automaticPerfectCe','rulePerfectCe','ruleSuspectedCe','ceDerived','manualCeStatus','ceLibraryMatches','ceVerdictReasons','illegalCe','darkModifiedCe','suspectedCe','ceKinds','notes','reviewed','partial','confirmedTags','autoConfirmedTags','reviewStatus','modified','updated','version'];
function applySavedReviewState(id,saved,adoptDraft){
 const current=state.current?.id===id?state.current:null;
 const targets=[current,recordCache.get(id),state.byId.get(id)].filter(Boolean);
 const seen=new Set();
 for(const target of targets){
  if(seen.has(target))continue;seen.add(target);
  target.version=saved.version;target.updated=saved.updated;
  if(saved.liveRecordVersion!==undefined)target.liveRecordVersion=saved.liveRecordVersion;
  if(saved.liveBase!==undefined)target.liveBase=saved.liveBase;
  if(adoptDraft)for(const key of REVIEW_RESULT_FIELDS)if(key in saved)target[key]=saved[key];
 }
 if(adoptDraft&&current&&state.draft){
  state.draft.tags=[...(saved.tags||[])];
  state.draft.confirmedTags=[...(saved.confirmedTags||[])];
  state.draft.ceStatus=saved.manualCeStatus||saved.ceStatus||'unknown';
  state.draft.ce=Boolean(saved.ce);state.draft.perfectCe=Boolean(saved.manualPerfectCe??saved.perfectCe);
  state.draft.notes=saved.notes||'';state.draft.ceExplicit=false;syncDraftReview();
 }
}
function refreshMountedRecordRow(id){
 const list=$('recordList');if(!list)return;
 const row=[...list.querySelectorAll('.record-item')].find(item=>item.dataset.id===id);
 const record=state.byId.get(id);if(!row||!record)return;
 const holder=document.createElement('div');holder.innerHTML=queueRowHtml(record);
 const replacement=holder.firstElementChild;if(!replacement)return;
 row.className=replacement.className;row.innerHTML=replacement.innerHTML;
 fitQueueTags(list);
}
function reviewSaveFailed(lane,error){
 lane.error=(error&&error.message)||'保存失败';
 if(!lane.pending)lane.pending=reviewPendingLatest(lane);
 lane.retryTimer&&clearTimeout(lane.retryTimer);lane.retryTimer=null;
 scheduleReviewRetry(lane,error);
 refreshSaveStatus();
}
async function startReviewLane(lane){
 if(lane.running)return;
 lane.running=true;
 try{
  while(lane.pending){
   const job=lane.pending;lane.pending=null;lane.inFlightSeq=job.seq;
   const payload={id:lane.id,version:lane.baseVersion,...JSON.parse(JSON.stringify(lane.latestMeta)),...job.draft,syncTags:false,perfectOnly:true};
   let saved;
   try{
    saved=await withSaveSlot(()=>api('/api/review',payload));
   }catch(error){lane.inFlightSeq=null;reviewSaveFailed(lane,error);break}
   lane.inFlightSeq=null;lane.baseVersion=saved.version;lane.ackedSeq=Math.max(lane.ackedSeq,job.seq);lane.error='';lane.retries=0;
   if(lane.retryTimer){clearTimeout(lane.retryTimer);lane.retryTimer=null}
   reviewSavedMeta(lane,saved);
   const newer=lane.localSeq>job.seq;
   applySavedReviewState(lane.id,saved,!newer);
   if(saved.loadoutSync)applyLoadoutSync(saved.loadoutSync);
   if(state.current?.id===lane.id){
    if(!newer){
     state.dirty=false;
     if(job.structural){renderTags();renderCeReviewNotice()}
    }
   }
   if(job.structural||saved.loadoutSync)refreshMountedRecordRow(lane.id);
   if(!newer){
    try{localStorage.removeItem(storageKey('nr-draft-'+lane.id))}catch{}
   }
   if(!newer&&lane.localSeq<=lane.ackedSeq&&!lane.pending&&!lane.timer){
    reviewSaveLanes.delete(lane.id);
    refreshSaveStatus();
    if(saved.ceLibraryChanged){toast('共享CE遗物库已更新');refreshDerivedCeState().catch(e=>toast(e.message))}
    if(state.current?.id===lane.id&&!state.navigating&&!filtered().some(r=>r.id===lane.id)){
     const next=adjacentMatch();
     if(next)openRecord(next);else toast('已保存，当前筛选已到末尾');
    }
    break;
   }
   refreshSaveStatus();
   if(newer&&!lane.pending&&!lane.timer&&!lane.error){
    const latest=reviewPendingLatest(lane);if(latest)lane.pending=latest;
   }
  }
 }finally{
  lane.running=false;lane.inFlightSeq=null;
  if(reviewSaveLanes.get(lane.id)===lane&&lane.pending&&!lane.timer&&!lane.retryTimer&&!lane.error)startReviewLane(lane);
 }
}
function retryFailedSaves(){
 for(const lane of reviewSaveLanes.values()){
  if(lane.error||lane.retryTimer||lane.localSeq>lane.ackedSeq){
   if(lane.retryTimer){clearTimeout(lane.retryTimer);lane.retryTimer=null}
   lane.error='';lane.retries=0;
   if(lane.localSeq>lane.ackedSeq){if(!lane.pending)lane.pending=reviewPendingLatest(lane);if(lane.pending&&!lane.running)startReviewLane(lane)}
  }
 }
 if(typeof retryPlayerNotes==='function')retryPlayerNotes();
 refreshSaveStatus();
}
async function waitForReviewSaves(){
 queueActiveReview();
 for(const lane of reviewSaveLanes.values())if(lane.timer){clearTimeout(lane.timer);lane.timer=null;enqueueReviewLane(lane.id)}
 for(;;){
  const lanes=[...reviewSaveLanes.values()];
  const blocked=lanes.find(lane=>lane.error&&!lane.running&&!lane.retryTimer&&!lane.timer);
  if(blocked)throw Error(blocked.error);
  const work=lanes.some(lane=>lane.localSeq>lane.ackedSeq||lane.running||lane.pending||lane.timer||lane.retryTimer)||state.dirty;
  if(!work)return;
  await new Promise(resolve=>setTimeout(resolve,25));
 }
}
async function flush(advance=false){
 const id=state.current?.id;
 queueActiveReview();
 if(typeof queueActivePlayerNote==='function')queueActivePlayerNote();
 if(typeof flushPlayerNote==='function')await flushPlayerNote();
 await waitForReviewSaves();
 if(advance&&id&&state.current?.id===id&&!state.navigating&&!filtered().some(r=>r.id===id)){
  const next=adjacentMatch();
  if(next)await openRecord(next);else toast('已保存，当前筛选已到末尾');
 }
}
$('saveStatus').addEventListener('click',()=>{if(saveWorkError())retryFailedSaves()});

const recordCache=new Map(),recordRequests=new Map();

function mergeRecordDetail(detail,summary){return {...detail,...summary,effectiveAudit:summary?.effectiveAudit??detail.effectiveAudit};}

function adoptFetchedRecord(id,r){
 const generation=state.pageGeneration,cached=recordCache.get(id),old=state.byId.get(id),lane=reviewSaveLanes.get(id);
 const known=Number(cached?.version)||0,incoming=Number(r?.version)||0;
 if(cached&&known>incoming)return mergeRecordDetail(cached,old);
 if(cached&&known===incoming&&lane&&lane.localSeq>lane.ackedSeq)return mergeRecordDetail(cached,old);
 if(generation!==state.pageGeneration)return r;
 recordCache.set(id,r);
 if(old&&incoming>Number(old.version||0)){
  for(const key of ['tags','confirmedTags','autoConfirmedTags','reviewed','partial','reviewStatus','version','ce','ceStatus','effectiveAudit','perfectCe','manualPerfectCe','manualSuspectedCe','automaticPerfectCe','rulePerfectCe','ruleSuspectedCe','manualCeStatus','ceDerived','ceLibraryMatches','ceVerdictReasons','notes','updated','modified'])old[key]=r[key];
  state.dataRevision=(state.dataRevision||0)+1;
 }
 if(lane&&lane.latestDraft&&lane.localSeq>lane.ackedSeq)applyReviewDraftLocal(id,lane.latestDraft);
 return r;
}

async function getRecord(id){

 if(recordCache.has(id))return mergeRecordDetail(recordCache.get(id),state.byId.get(id));

 const generation=state.pageGeneration;if(!recordRequests.has(id))recordRequests.set(id,api('/api/record?id='+encodeURIComponent(id)).then(r=>adoptFetchedRecord(id,r)).finally(()=>{if(generation===state.pageGeneration)recordRequests.delete(id)}));

 const r=await recordRequests.get(id);return mergeRecordDetail(r,state.byId.get(id));

}

function prefetchRecords(){

 const list=filtered(),at=list.findIndex(r=>r.id===state.current?.id);

 for(const r of list.slice(Math.max(0,at-1),at+5))if(r.id!==state.current?.id)getRecord(r.id).catch(()=>{});

}

let recordOpenTicket=0;
async function openRecord(id){
 const ticket=++recordOpenTicket;
 queueActiveReview();
 if(typeof queueActivePlayerNote==='function')queueActivePlayerNote();
 state.navigating=true;
 try{
  const r=await getRecord(id);
  if(ticket!==recordOpenTicket)return;
  const lane=reviewSaveLanes.get(id);
  const base={tags:[...r.tags],ce:r.ce,ceStatus:r.manualCeStatus||ceState(r),perfectCe:Boolean(r.manualPerfectCe??r.perfectCe),notes:r.notes,reviewed:r.reviewed,confirmedTags:[...(r.confirmedTags||[])],ceExplicit:false};
  state.current=r;
  let restored=false;
  if(lane&&lane.latestDraft){
   state.draft={...base,...cloneReviewDraft(lane.latestDraft)};
   state.current.version=Math.max(Number(state.current.version)||0,Number(lane.baseVersion)||0);
   applyReviewDraftLocal(id,state.draft);
  }else{
   state.draft=base;
   const recovered=readStore('nr-draft-'+id,null);
   if(recovered&&!recovered.ceStatus)recovered.ceStatus=recovered.ce?'ce':ceState(r);
   if(recovered&&JSON.stringify(recovered)!==JSON.stringify(state.draft)){
    state.draft={ceExplicit:false,...recovered};restored=true;
   }
  }
  state.dirty=Boolean(lane&&lane.localSeq>lane.ackedSeq)||restored;
  if(typeof applyPendingPlayerNote==='function')applyPendingPlayerNote(state.current);
  syncDraftReview();
  if(restored){status('已恢复未保存修改，确认后继续');toast('已恢复上次未保存的修改')}
  else if(!saveWorkPending())status(r.updated?'已保存到电脑':'');
  store('nr-last-record',id);renderRecord();prefetchRecords();
  if(saveWorkPending()||saveWorkError())refreshSaveStatus();
 }catch(e){if(ticket===recordOpenTicket)toast(e.message)}
 finally{
  if(ticket===recordOpenTicket){state.navigating=false;renderQueue()}
 }
}

async function navigate(action){

 if(!state.current)return;if(state.current.liveConnection&&['confirm','remove','ce','clean','perfect'].includes(action)){toast('出征后可确认本场流派及CE；现在可以填写玩家标注');return;}if(state.portableSealed&&['confirm','remove','ce','clean','perfect'].includes(action)){toast('已保存到U盘，此会话只读');return;}if(['ce','clean','perfect'].includes(action)&&state.current.identity!=='队友'){state.actionQueue=[];toast('CE判断只用于队友');return;}if(state.navigating){if(['previous','confirm','remove','ce','clean','perfect','skip'].includes(action))(state.actionQueue||=[]).push(action);return;}const target=adjacentMatch(action==='previous'?-1:1);

 if(action==='remove'){

  const selected=selectedReviewTag(),remaining=state.draft.tags.filter(t=>t!==selected);

  if(!selected||!state.draft.tags.includes(selected))return;

  if(!remaining.length&&selected==='通用'+state.current.alias){toast('请先添加替代流派');state.actionQueue=[];return;}

  state.draft.tags=remaining.length?remaining:['通用'+state.current.alias];markDirty('tags');renderTags();

 }

  if(['clean','perfect'].includes(action)){state.draft.ceExplicit=true;state.draft.ceStatus=action==='perfect'?'ce':'unknown';state.draft.perfectCe=action==='perfect';state.draft.ce=action!=='clean';markDirty('ce');renderTags();}



 state.navigating=true;renderQueue();

 let advanced=false;

 try{

  queueActiveReview();
  if(typeof queueActivePlayerNote==='function')queueActivePlayerNote();
  state.navigating=false;

  // Synchronization may remove the preselected next record from this filter.

  const matches=filtered(),nextTarget=target&&matches.some(r=>r.id===target)?target:adjacentMatch(action==='previous'?-1:1,matches);

  if(nextTarget){await openRecord(nextTarget);advanced=state.current?.id===nextTarget;}

  else{if(!matches.length){state.current=null;state.draft=null;renderRecord();}toast('当前筛选中的记录已核对到末尾');}

 }catch(e){state.actionQueue=[];toast(e.message)}finally{state.navigating=false;renderQueue();if(advanced&&state.actionQueue?.length){const nextAction=state.actionQueue.shift();Promise.resolve().then(()=>navigate(nextAction));}else state.actionQueue=[];}

}

function filterControlValues(){return Object.fromEntries(Object.keys(state.filters).map(key=>[key,typeof $(key).value==='string'?$(key).value:state.filters[key]]));}

async function applyFilters(){if(!state.fullDataReady){toast('全部记录加载中，筛选暂不可用');return}state.actionQueue=[];battleQueue=[];const selected=filterControlValues();try{state.filters=selected;store('nr-review-filters',state.filters);const list=filtered();if(!list.some(r=>r.id===state.current?.id)){renderQueue();if(list.length)await openRecord(list[0].id);else{state.current=null;state.draft=null;renderRecord()}}else{renderQueue();renderTags();prefetchRecords()}}catch(e){toast(e.message)}}

function showDetails(title,body){$('details').classList.remove('statistics-dialog');$('detailTitle').textContent=title;$('detailBody').innerHTML=body;$('details').showModal()}

function importIssueTime(issue){
  if(issue?.date)return String(issue.date).replace('T',' ').slice(0,19);
  const match=/^(\d+)-(\d+)$/.exec(String(issue?.matchId||''));
  if(!match)return '';
  try{
    const date=new Date(Number(BigInt(match[1])/10000n)-11644473600000);
    return Number.isNaN(date.getTime())?'':date.toISOString().slice(0,19).replace('T',' ');
  }catch{return '';}
}
function formatImportTime(value){
 if(!value)return '';
 const d=new Date(value);if(Number.isNaN(d.getTime()))return String(value);
 const pad=n=>String(n).padStart(2,'0');
 return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
function importSummary(reports){

  return reports.map(r=>`<section class="detail-section"><h3>${esc(r.sourcePath||r.filename||'存档')}${r.created?` <small class="hint">${esc(formatImportTime(r.created))}</small>`:''}</h3>${r.targetLibraryName?`<p>导入到：<a href="/?library=${encodeURIComponent(r.targetLibrary)}">${esc(r.targetLibraryName)}</a></p>`:''}${r.loadoutUpdates?`<p>补充 ${r.loadoutUpdates} 人的配装版本，其中 ${r.loadoutImprovements||0} 人采用更完整配装。</p>`:''}<p>新增 ${r.addedMatches||0} 场／${r.addedPeople||0} 人；已有对局 ${r.duplicateMatches||0} 场。${r.alreadyImported?'这份文件已导入过。':''}</p>${r.selectedMatches!==undefined?`<p>本次勾选 ${r.selectedMatches} 场；未选 ${r.notSelectedMatches||0} 场（含未勾选的已有或排除记录）。</p>`:''}${r.classificationVersion&&r.classificationEligiblePeople!==0?`<p>自动识别 ${r.recognizedPeople||0} 人；未识别 ${r.unclassifiedPeople||0} 人；规则 ${esc(r.classificationVersion)}。可点“查看判定依据”核对。</p>`:''}<p class="hint">模式不符合 ${r.notDeep||0} 场；人数不符合 ${r.notThreePlayers||0} 场；无效 ${r.skippedInvalid||0} 场；不支持版本 ${r.unsupportedSummary||0} 场；此前排除 ${r.previouslyExcluded||0} 场。</p>${r.issues?.length?`<details><summary>跳过原因（${r.issues.length}）</summary>${r.issues.map(x=>`<p>槽 ${x.slot??x.resultSlot??'—'}${importIssueTime(x)?' '+esc(importIssueTime(x)):''}：${esc(x.reason)}</p>`).join('')}</details>`:''}</section>`).join('');

}

function statisticsUrl(path,range=readStore('nr-statistics-range',{})){

 const q=new URLSearchParams();if(range.from)q.set('dateFrom',range.from);if(range.to)q.set('dateTo',range.to);

 return libraryUrl(path+(q.size?'?'+q.toString():''));

}

function projectStatisticsTable(sheet,options){

 const di=sheet.headers.indexOf('深度'),ii=sheet.headers.indexOf('身份'),count=['总场次／人次','总人次','总场次','同场次数'].map(h=>sheet.headers.indexOf(h)).find(i=>i>=0)??-1;

 const rows=sheet.rows.filter(row=>(di<0||(options.layered?options.depths.includes(Number(row[di])):row[di]==='全部'))&&(ii<0||options.identities.includes(row[ii]))&&(!sheet.name.includes('流派')||count<0||row[count]>=Math.max(0,options.minStyle||0)));

 const primary=sheet.name==='重复队友'?'同场次数':['非CE胜率','无CE对局胜率','CE率','胜率','总场次／人次','总人次','总场次'].find(h=>sheet.headers.includes(h));

 if(primary){const pi=sheet.headers.indexOf(primary);rows.sort((a,b)=>(b[pi]??-1)-(a[pi]??-1)||(count>=0?b[count]-a[count]:0));}

 return {name:sheet.name,headers:sheet.headers,rows};

}

async function openStatistics(){

 await flush();const saved=readStore('nr-statistics-range',{}),options=readStore('nr-statistics-options',{depths:[1,2,3,4,5],identities:['本人','队友','合计'],layered:false,minStyle:0}),scopeText=selectedLibraryIds().map(id=>(state.libraries||[]).find(x=>x.id===id)?.name||id).join('、')||'当前所选库';

 showDetails('统计',`<p class="hint" id="statisticsLibraryScope">统计范围：${esc(scopeText)}（跟随主页面所选的库；可多选，多个库合并统计）。</p><div class="statistics-date-range"><label>开始日期 <input id="statisticsDateFrom" type="date" value="${esc(saved.from||'')}"></label><label>结束日期（含当天） <input id="statisticsDateTo" type="date" value="${esc(saved.to||'')}"></label><button id="applyStatisticsDates">应用时间范围</button><button id="clearStatisticsDates">全部时间</button></div><p id="statisticsSummary">正在计算…</p><div class="stat-options"><span>深度：</span>${[1,2,3,4,5].map(d=>`<label><input type="checkbox" data-stat-depth="${d}" ${options.depths.includes(d)?'checked':''}>${d}</label>`).join('')}<label><input id="statisticsLayered" type="checkbox" ${options.layered?'checked':''}>分别显示各深度</label></div><div class="stat-options"><span>身份：</span>${['本人','队友','合计'].map(x=>`<label><input type="checkbox" data-stat-identity="${x}" ${options.identities.includes(x)?'checked':''}>${x}</label>`).join('')}<label>流派至少出现 <input id="statisticsMinStyle" type="number" min="0" step="1" value="${options.minStyle||0}">次</label></div><div class="stat-options"><label>查看表格 <select id="statisticsSheet"></select></label><button id="downloadWorkbook">导出当前显示的表 Excel</button><button id="downloadAllStatistics">导出完整统计 Excel</button><button id="downloadStatisticsDetails">完整统计＋人员明细 ZIP</button></div><div id="statisticsTable" class="statistics-table-wrap"></div><details><summary>统计口径</summary><div id="statisticsNotes"></div></details>`);

 $('details').classList.add('statistics-dialog');let tables=[],serial=0,appliedKey='',appliedSummary='',visible=null;const pendingReports=new Map();

 const depths=()=>[...document.querySelectorAll('[data-stat-depth]:checked')].map(x=>Number(x.dataset.statDepth));

 const identities=()=>[...document.querySelectorAll('[data-stat-identity]:checked')].map(x=>x.dataset.statIdentity);

 const range=()=>({from:$('statisticsDateFrom').value,to:$('statisticsDateTo').value});

 const saveOptions=()=>store('nr-statistics-options',{depths:depths(),identities:identities(),layered:$('statisticsLayered').checked,minStyle:Number($('statisticsMinStyle').value)||0});

 const render=()=>{

  saveOptions();const sheet=tables[Number($('statisticsSheet').value)];if(!sheet)return;

  visible=projectStatisticsTable(sheet,{depths:depths(),identities:identities(),layered:$('statisticsLayered').checked,minStyle:Number($('statisticsMinStyle').value)||0});

  const rows=visible.rows;

  $('statisticsTable').innerHTML=`<p class="hint">显示 ${rows.length} 行；Excel仅导出下面这些行。身份选择用于带“身份”列的表；角色CE率表只统计队友。</p><table class="statistics-table"><thead><tr>${sheet.headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map((v,i)=>`<td>${v===null?'—':typeof v==='number'&&sheet.headers[i].includes('率')?esc((100*v).toFixed(2)+'%'):esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;

 };

 const refresh=async(allowCached=true)=>{

  const dates=range(),ds=depths();if(!ds.length)throw Error('至少选择一个深度');if(dates.from&&dates.to&&dates.from>dates.to)throw Error('开始日期不能晚于结束日期');

  const key=JSON.stringify({dates,ds});if(allowCached&&key===appliedKey){serial++;$('statisticsSummary').textContent=appliedSummary;render();return;}

  const ticket=++serial;$('statisticsSummary').textContent='正在按时间与深度计算…';const reportUrl=statisticsUrl('/api/statistics-report',dates);if(!pendingReports.has(key))pendingReports.set(key,api(reportUrl+(reportUrl.includes('?')?'&':'?')+'depths='+ds.join(',')).finally(()=>pendingReports.delete(key)));const report=await pendingReports.get(key);if(ticket!==serial||!$('statisticsSummary'))return;

  appliedKey=key;store('nr-statistics-range',dates);const old=$('statisticsSheet').value;tables=report.tables||report.sheets;

  $('statisticsSheet').innerHTML=tables.map((table,i)=>`<option value="${i}">${esc(table.name)}</option>`).join('');if(old&&Number(old)<tables.length)$('statisticsSheet').value=old;

  $('statisticsSummary').textContent=appliedSummary=`${dates.from||'不限'} 至 ${dates.to||'不限'}；深度 ${ds.join('、')}；${report.matches} 场（中断 ${report.interruptedMatches||0} 场不计胜负），${report.people} 人次。`;

  $('statisticsNotes').innerHTML=report.notes.map(x=>`<p class="hint">${esc(x)}</p>`).join('');render();

 };

 $('statisticsSheet').onchange=$('statisticsLayered').onchange=render;$('statisticsMinStyle').oninput=render;

 for(const node of document.querySelectorAll('[data-stat-identity]'))node.onchange=render;

 for(const node of document.querySelectorAll('[data-stat-depth]'))node.onchange=()=>refresh(false).catch(e=>toast(e.message));

 $('applyStatisticsDates').onclick=()=>refresh(false).catch(e=>toast(e.message));$('clearStatisticsDates').onclick=()=>{$('statisticsDateFrom').value='';$('statisticsDateTo').value='';refresh(false).catch(e=>toast(e.message))};

 $('downloadWorkbook').onclick=async()=>{try{await refresh();if(!visible)throw Error('没有可导出的表');const response=await fetch(libraryUrl('/api/statistics-view-workbook'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({table:visible})});if(!response.ok)throw Error((await response.json()).error||'导出失败');const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download=visible.name+'.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){toast(e.message)}};

 const exportAll=async format=>{try{await refresh();const options={depths:depths(),identities:identities(),layered:$('statisticsLayered').checked,minStyle:Number($('statisticsMinStyle').value)||0};const dates=range();const response=await fetch(libraryUrl('/api/statistics-complete'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...options,dateFrom:dates.from,dateTo:dates.to,depths:options.depths.join(','),tables:tables.map(t=>projectStatisticsTable(t,options)),format})});if(!response.ok)throw Error((await response.json()).error||'导出失败');const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download=format==='zip'?'完整统计与人员明细.zip':'完整统计.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){toast(e.message)}};

 $('downloadAllStatistics').onclick=()=>exportAll('xlsx');$('downloadStatisticsDetails').onclick=()=>exportAll('zip');

 await refresh();

}



async function configureDefaultSave(){
 await flush();const config=await api('/api/import-config');
 $('syncTargetLibrary').innerHTML=(config.libraries||[]).map(x=>`<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('');$('syncTargetLibrary').value=config.targetLibrary;for(const box of document.querySelectorAll('[data-import-mode]'))box.checked=(config.scope?.modes||['normal','deep']).includes(box.dataset.importMode);for(const box of document.querySelectorAll('[data-import-count]'))box.checked=(config.scope?.playerCounts||[1,2,3]).includes(Number(box.dataset.importCount));
   $('syncConfigStatus').textContent='';state.importTarget=config.targetLibrary;state.importTargetName=config.targetLibraryName;state.importScope=config.scope;$('syncDialog').showModal();window.syncAutoResume?.();
}
$('closeSyncDialog').onclick=()=>$('syncDialog').close();
async function saveImportSettings(){
 const scope={modes:[...document.querySelectorAll('[data-import-mode]:checked')].map(x=>x.dataset.importMode),playerCounts:[...document.querySelectorAll('[data-import-count]:checked')].map(x=>Number(x.dataset.importCount))};
 if(!scope.modes.length||!scope.playerCounts.length)throw Error('至少选择一种导入模式和一种对局人数');
 const result=await api('/api/import-config',{targetLibrary:$('syncTargetLibrary').value,scope});
  $('syncConfigStatus').textContent='已保存';state.importTarget=result.targetLibrary;state.importTargetName=result.targetLibraryName;state.importScope=result.scope;return result;
}
$('saveDefaultPath').onclick=()=>saveImportSettings().catch(e=>$('syncConfigStatus').textContent=e.message);
for(const [id,pick] of [['syncPickFiles','files'],['syncPickFolder','folder']]){const btn=$(id);if(btn)btn.onclick=async()=>{const menu=$('syncPickMenu');if(menu)menu.open=false;try{await saveImportSettings();$('syncDialog').close();if(pick==='files')window.importChooseFiles?.();else window.importChooseFolder?.();}catch(e){$('syncConfigStatus').textContent=e.message}};}
async function openImportHistory(){try{const data=await api('/api/import-history');showDetails('导入历史',importSummary(data.imports)||'<p>尚未导入存档。</p>');}catch(e){toast(e.message)}}
$('openImportHistory').onclick=()=>{$('syncDialog').close();openImportHistory()};



async function openCeConflicts(){

 await flush();const report=await api('/api/ce-conflicts'),labels={ce:'CE',clean:'非CE',unknown:'未判断'};

 const intro=`<p class="hint">同Steam账号冲突 ${report.accountConflicts} 组。${report.verifiedAccountRecords}条队友记录有Steam链接；仅按链接对应的Steam账号分组，不按昵称合并，没有链接的记录不参与。未判断不触发冲突。隐藏会保存；同账号有新记录时重新显示，Player不参与核对。</p>`;

 const groups=report.groups.map(g=>`<details class="ce-conflict-group"><summary>${g.kind==='account'?'同Steam账号':'同名疑似'}：${esc(g.label)}${g.steamName?' · '+esc(g.steamId):''}　CE ${g.ce}／非CE ${g.clean}${g.unknown?'／未判断 '+g.unknown:''}${g.newRecords?' · 新增 '+g.newRecords+' 条，需重新核对':''}</summary><p><button data-conflict-key="${esc(g.key)}">查看该组全部对局</button> <button data-dismiss-conflict="${esc(g.key)}">已核对，隐藏此组</button></p>${g.kind==='name'?'<p class="hint">以下仅按完全相同的游戏昵称归组，可能包含重名玩家。</p>':''}<div class="conflict-table-wrap"><table class="conflict-table"><thead><tr><th>时间</th><th>角色</th><th>夜王／深度</th><th>判断</th><th></th></tr></thead><tbody>${g.records.map(r=>`<tr><td>${esc(r.date.slice(0,19))}</td><td>${esc(r.role)}</td><td>${esc(r.boss)}／${r.depth}</td><td class="${r.ceStatus==='ce'?'ce-text':r.ceStatus==='clean'?'clean-text':''}">${esc(ceQueueLabel(r))}</td><td><button data-conflict-key="${esc(g.key)}" data-conflict-record="${esc(r.id)}">查看配装</button></td></tr>`).join('')}</tbody></table></div></details>`).join('');

 const dismissed=(report.dismissedGroups||[]).map(g=>`<p>${esc(g.label)} <button data-restore-conflict="${esc(g.key)}">重新显示</button></p>`).join('');

 showDetails('玩家CE标记核对',intro+(groups||'<p>当前没有需要检查的冲突。</p>')+(dismissed?`<details><summary>已隐藏（${report.dismissedGroups.length}）</summary>${dismissed}</details>`:''));

}

function updateFilterControls(save=true){for(const k of ['ceFilter','excludeCe']){if(state.filters[k]==='order')state.filters[k]='illegal';if(!['all','ce','illegal','dark','perfect','suspected'].includes(state.filters[k]))state.filters[k]='all';}if(state.filters.ceFilter==='illegalConflict')state.filters.ceFilter='illegal';if(!['all','1','2','3','4','5'].includes(state.filters.depthFilter))state.filters.depthFilter='all';if(!['all','win','loss','interrupted'].includes(state.filters.resultFilter))state.filters.resultFilter='all';const role=state.filters.role;if(role&&role!=='all'&&![...($('role').options||[])].some(o=>o.value===role))$('role').innerHTML+=`<option value="${esc(role)}">${esc(role)}（当前库无记录）</option>`;for(const [key,value] of Object.entries(state.filters))$(key).value=value;if(save)store('nr-review-filters',state.filters);}

function clearedFilters(){return Object.fromEntries(Object.keys(state.filters).map(key=>[key,key.endsWith('Mode')?'include':key==='search'||key.endsWith('Keyword')?'':'all']));}

async function clearAllFilters(){clearTimeout(searchTimer);state.actionQueue=[];state.filters=clearedFilters();store('nr-ce-conflict-return',null);updateFilterControls();await applyFilters();}

$('clearFilters').addEventListener('click',e=>e.stopPropagation());$('clearFilters').onclick=()=>clearAllFilters().catch(e=>toast(e.message));

async function startConflictReview(key,recordId){

 if(state.navigating){toast('正在切换记录，请稍后再打开');return;}

 await flush();state.actionQueue=[];

 if(!state.filters.ceConflictKey||state.filters.ceConflictKey==='all')store('nr-before-conflict-filters',state.filters);

 $('details').close();state.filters={...clearedFilters(),identity:'队友',ceConflictKey:key};updateFilterControls();

 const list=filtered(),target=list.find(r=>r.id===recordId)||list[0];

 if(target)await openRecord(target.id);else{state.current=null;state.draft=null;renderRecord();}

}

async function exitConflictReview(){

 await flush();state.actionQueue=[];const previous=readStore('nr-before-conflict-filters',{}),defaults=clearedFilters();

 state.filters=Object.fromEntries(Object.keys(defaults).map(key=>[key,typeof previous[key]==='string'?previous[key]:defaults[key]]));state.filters.ceConflictKey='all';updateFilterControls();

 const list=filtered(),target=list.find(r=>r.id===state.current?.id)||list[0];if(target)await openRecord(target.id);else{state.current=null;state.draft=null;renderRecord();}

}

let recordHoverTimer=null,recordHoverId='';
$('recordList').addEventListener('pointerover',e=>{
 const row=e.target.closest?.('.record-item'),id=row?.dataset.id;
 if(!id||id===recordHoverId)return;
 recordHoverId=id;clearTimeout(recordHoverTimer);
 if(recordCache.has(id)||recordRequests.has(id))return;
 recordHoverTimer=setTimeout(()=>{
  if(recordHoverId===id&&!recordCache.has(id)&&!recordRequests.has(id))getRecord(id).catch(()=>{});
 },90);
});
$('recordList').addEventListener('pointerleave',()=>{recordHoverId='';clearTimeout(recordHoverTimer)});
document.addEventListener('pointerdown',e=>{
 if(e.button!==0)return;
 const row=e.target.closest?.('.record-item'),id=row?.dataset.id;
 if(id&&!recordCache.has(id)&&!recordRequests.has(id))getRecord(id).catch(()=>{});
},true);

document.addEventListener('click',e=>{

 const encounter=e.target.closest('[data-encounter-steam]');if(encounter){e.preventDefault();openEncounters(encounter.dataset.encounterSteam);return;}

 const target=e.target.closest('button');if(!target)return;

 if(target.dataset.expandPlayer){expandEncounterPlayer(target.dataset.expandPlayer);return;}

 if(target.dataset.dismissConflict!==undefined||target.dataset.restoreConflict!==undefined){const dismiss=target.dataset.dismissConflict!==undefined;target.disabled=true;api('/api/ce-conflicts/dismiss',{key:dismiss?target.dataset.dismissConflict:target.dataset.restoreConflict,dismiss}).then(()=>openCeConflicts()).catch(e=>{target.disabled=false;toast(e.message)});return;}

 if(target.dataset.conflictKey!==undefined){startConflictReview(target.dataset.conflictKey,target.dataset.conflictRecord).catch(e=>toast(e.message));return;}

 if(target.dataset.id)return openRecord(target.dataset.id);



  if(target.dataset.remove!==undefined){state.draft.tags.splice(Number(target.dataset.remove),1);markDirty('tags');renderTags()}

 if(target.dataset.weapon!==undefined){const w=state.current.weapons[Number(target.dataset.weapon)];showDetails(w.name,weaponBody(w))}

 if(target.dataset.relic!==undefined){const r=state.current.relics[Number(target.dataset.relic)];showDetails('遗物 '+r.slot+' · '+r.kind+(officialRelicMarker(state.current,r)?' · 官方遗物':''),relicBody(r))}

 if(target.dataset.talisman!==undefined){const t=state.current.talismans[Number(target.dataset.talisman)];showDetails(t.name,`<p>${esc(t.text)}</p>`)}

  if(target.dataset.view){if(state.current?.legacyResult&&target.dataset.view!=='weapons')return;if(!state.current?.legacyResult)store('nr-equipment-view',target.dataset.view);$('equipment').dataset.view=target.dataset.view;document.querySelectorAll('[data-view].selected').forEach(x=>x.classList.remove('selected'));target.classList.add('selected')}

});

 $('tagForm').addEventListener('submit',e=>{e.preventDefault();if(!state.current)return;const text=$('tagInput').value.trim(),alias=state.current.alias;if(!text)return;const tags=text.split(/[\n、,，;；]+/).map(t=>t.trim()).filter(Boolean).map(t=>t.endsWith(alias)?t:t+alias);if(tags.some(t=>t.length>40))return toast('流派名称过长');state.draft.tags=[...new Set([...state.draft.tags,...tags])];$('tagInput').value='';markDirty('tags');renderTags()});

 $('resetTags').onclick=()=>{state.draft.tags=[...state.current.baseTags];state.draft.confirmedTags=[];markDirty('tags');renderTags();renderCeReviewNotice()};

function renderCeReviewNotice(){const node=$('suspectedCeNotice');if(node)node.hidden=true;const audit=state.current?.effectiveAudit,title=audit?'非官方遗物三词条全有效：'+(audit.fullEffectiveRelics??'—')+'颗':'';const c1=$('relicEffectiveCount');if(c1){c1.hidden=!audit||!audit.total;c1.textContent=audit?.total?'有效 '+audit.effective+'/'+audit.total:'';c1.title=title;}const c2=$('relicEffectiveCount2');if(c2){c2.hidden=!audit||!audit.total;c2.textContent=audit?.total?'遗物有效 '+audit.effective+'/'+audit.total:'';c2.title=title;}}

 $('ceStatus').onchange=()=>{state.draft.ceExplicit=true;state.draft.perfectCe=$('ceStatus').value==='perfect';state.draft.ceStatus=$('ceStatus').value==='unknown'?'unknown':'ce';state.draft.ce=state.draft.ceStatus==='ce';markDirty('ce');renderTags();renderCeReviewNotice()};

$('notes').oninput=()=>{state.draft.notes=$('notes').value;markDirty()};





$('exitConflictReview').onclick=()=>exitConflictReview().catch(e=>toast(e.message));

$('importSave').onclick=()=>configureDefaultSave().catch(e=>toast(e.message));
$('saveFiles').onchange=e=>{const files=Array.from(e.target.files);e.target.value='';if(files.length)importSaveFiles(files).catch(e=>toast(e.message))};
$('saveFolderFiles').onchange=e=>{const files=Array.from(e.target.files).filter(f=>/\.(sl2|sl2\.bak)$/i.test(f.name||''));e.target.value='';if(!files.length){toast('所选文件夹及其子文件夹中没有找到 .sl2 或 .sl2.bak 存档');return}importSaveFiles(files).catch(e=>toast(e.message))};

$('viewStatistics').onclick=()=>openStatistics().catch(e=>toast(e.message));

for(const key of ['identity','role','status','ceFilter','excludeCe','modeFilter','playerCountFilter','depthFilter','resultFilter','style','excludeStyle','tagCount','encounterFilter','relicMode','equipmentMode','weaponMode'])$(key).onchange=applyFilters;let searchTimer;for(const key of ['search','relicKeyword','equipmentKeyword','weaponKeyword'])$(key).oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(applyFilters,180)};

$('talismans').onclick=()=>showDetails('护符',state.current.talismans.map(t=>`<section class="detail-section"><h3>${esc(t.name)}</h3><p>${esc(t.text)}</p></section>`).join('')||'<p>无护符记录。</p>');

function relicViolationHtml(v){

 if(v.presentation?.show===false)return '';

 if(v.code==='positive_order'){

  const expected=String(v.message||'').split('；应为：')[1];

  const lines=expected?expected.split(' → '):(v.expectedEffectIds||[]).map(id=>'词条 ['+id+']');

  const message='词条顺序异常，正确顺序：\n'+lines.join('\n');const formatted=(v.presentation?.explanation||'{message}').replace(/\{message\}/g,message);return `<p class="relic-violation">${esc(formatted).replace(/\n/g,'<br>')}</p>`;

 }

 const text=String(v.message||'');

 const formatted=(v.presentation?.explanation||'{message}').replace(/\{message\}/g,text);return formatted?`<p class="relic-violation">${esc(formatted).replace(/\n/g,'<br>')}</p>`:'';

}

function effectiveEvidenceHtml(record){

 const r=record.effectiveAudit;return r&&(record.perfectCe||record.suspectedCe)?`<h2>遗物有效数 ${r.effective}/${r.total}</h2><p>三有效遗物 ${r.fullEffectiveRelics??'—'} 颗；疑似CE至少 ${r.suspectedMinFullRelics??0} 颗，允许缺口 ${r.suspectedMissing??1} 条。</p>`:'';

}

function relicEvidenceHtml(record,includeEffective=true){

 const audit=record.relicAudit,occ=record.effectiveAudit?.occurrences||[],stones=record.relics||[];

 const slots=[...new Set([...(audit?.items||[]).map(q=>q.slot),...stones.filter(q=>!q.empty).map(q=>q.slot)])].sort((a,b)=>a-b);

 return (includeEffective?effectiveEvidenceHtml(record):'')+slots.map(slot=>{

  const q=(audit?.items||[]).find(q=>q.slot===slot)||{},stone=stones.find(q=>q.slot===slot)||{},official=['official','official_exempt'].includes(q.status),label=official?'官方遗物':q.ceKinds?.includes('非法CE')?'非法CE':q.ceKinds?.length?'暗改CE':'';

  const terms=occ.filter(o=>o.slot===slot).sort((a,b)=>a.order-b.order);

  const positives=terms.length?terms.map(o=>`<p class="${o.effective?'':'effective-invalid'}">${o.effective?'✓':'×'} ${esc(o.name)}${!o.official&&o.matchedStyles?.length?' · '+esc(o.matchedStyles.join('、')):''}${!o.official&&o.matchedConditions?.length?' · 搭配：'+esc(o.matchedConditions.join('、')):''}${o.reasons?.length?' · '+esc(o.reasons.join('；')):''}</p>`).join(''):(stone.positive||[]).map(t=>`<p>${esc(t)}</p>`).join('');

  return `<section class="detail-section judgment-relic"><h3>遗物 ${slot} · ${esc(q.name||stone.name||'')}${label?' · '+label:''}</h3>${positives}${(stone.negative||[]).map(t=>`<p class="negative">${esc(t)}</p>`).join('')}${q.itemId!==undefined?`<p class="hint">遗物ID ${esc(q.itemId)}</p>`:''}${(q.violations||[]).some(v=>relicViolationHtml(v))?'<div class="relic-violations">'+(q.violations||[]).map(relicViolationHtml).join('')+'</div>':''}</section>`;

 }).join('');

}

function showJudgmentEvidence(){

 if(!state.current)return;

 queueActiveReview();
 const record=state.current;
 const styles=(record.evidence||[]).map(e=>`<section class="detail-section"><h3>${esc(e.tag)}</h3><p>${esc(e.rule)}</p><pre>${esc(e.text)}</pre></section>`).join('');

 const relics=relicEvidenceHtml(record,false);

 showDetails('判定依据',`<h2>流派</h2>${styles||'<p>'+esc((record.tags||[]).join('、')||'无流派')+'</p>'}${effectiveEvidenceHtml(record)}${relics}`);

}

$('relicAuditDetails').onclick=showJudgmentEvidence;

$('evidence').onclick=showJudgmentEvidence;

$('closeDetails').onclick=()=>$('details').close();$('details').onclick=e=>{if(e.target===$('details')){const r=$('details').getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)$('details').close()}};

function shortcutTyping(e){return Boolean(e.target?.closest?.('textarea,select,[contenteditable],input:not([type=checkbox]):not([type=radio])'));}

function shortcutDialogOpen(){return Boolean($('desktopSettings')?.open||$('deskAboutDialog')?.open||$('steamSyncDialog')?.open||$('dataManagementDialog')?.open||$('syncDialog')?.open||$('ruleEditorDialog')?.open||$('importSelectionDialog')?.open||$('details')?.open||$('ceLibraryDialog')?.open||$('playerLibraryDialog')?.open||$('libraryManagerDialog')?.open||$('matchActionsDialog')?.open);}

function scrollableY(node){if(!node||node.nodeType!==1)return false;const style=window.getComputedStyle(node);if(!/(?:auto|scroll|overlay)/.test(style.overflowY)||node.scrollHeight<=node.clientHeight+1)return false;return true;}

function wheelScroller(target){for(let node=target&&target.nodeType===1?target:target?.parentElement;node&&node!==document.body&&node!==document.documentElement;node=node.parentElement){if(scrollableY(node))return node;}return null;}

let wheelRecordLock=0;

document.addEventListener('wheel',e=>{
 if(e.defaultPrevented||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||Math.abs(e.deltaY)<1||Math.abs(e.deltaX)>Math.abs(e.deltaY))return;
 if(!state.current||state.navigating||shortcutDialogOpen()||shortcutTyping(e))return;
 const target=e.target?.nodeType===1?e.target:e.target?.parentElement;if(!target)return;
 if(target.closest?.('button,a,summary,label'))return;
 const card=target.closest?.('.gear-card');
 if(card){
  const body=card.querySelector('.card-body');
  if(body&&scrollableY(body)){
   if(!body.contains(target)){e.preventDefault();const step=e.deltaMode===1?16:e.deltaMode===2?body.clientHeight:1;body.scrollTop+=e.deltaY*step;}
   return;
  }
 }
 if(wheelScroller(target))return;
 const direction=e.deltaY>0?1:-1;if(!adjacentMatch(direction))return;
 const now=performance.now();if(now<wheelRecordLock)return;
 wheelRecordLock=now+450;e.preventDefault();
 if(direction>0)navigate('confirm');else navigate('previous');
},{passive:false});

document.addEventListener('keydown',e=>{if(shortcutDialogOpen())return;const typing=e.target?.closest?.('textarea,select,[contenteditable],input:not([type=checkbox]):not([type=radio])');if(typing||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||e.repeat)return;if(e.key==='ArrowUp'){e.preventDefault();navigate('previous')}else if(e.key==='ArrowDown'){e.preventDefault();navigate('confirm')}else if(e.key==='ArrowLeft'){e.preventDefault();navigateBattle(-1)}else if(e.key==='ArrowRight'){e.preventDefault();navigateBattle(1)}});

window.addEventListener('beforeunload',e=>{if(saveWorkPending()||saveWorkError()){e.preventDefault();e.returnValue=''}});

function setupLibrary(data){

 state.libraries=data.libraries||[{id:'current',name:'默认库'}];if(!['all','selection'].includes(libraryMode)&&!state.libraries.some(x=>x.id===libraryMode)){location.replace('/?library='+encodeURIComponent(data.selectedLibraryIds?.[0]||state.libraries[0].id));return;}state.selectedLibraryIds=data.selectedLibraryIds||(librarySubset?librarySubset.split(','):libraryMode==='all'?state.libraries.filter(x=>x.id!=='all').map(x=>x.id):[libraryMode]);

 const select=$('librarySelect');if(!select)return;

 select.innerHTML=state.libraries.map(x=>`<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('')+(libraryMode==='selection'?`<option value="selection">自选库（${state.selectedLibraryIds.length}个）</option>`:'')+'<option value="choose">勾选多个库…</option>';select.value=libraryMode;

 document.title='黑夜君临 · 战果记录 · '+(data.libraryTitle||'默认库');

 select.onchange=async()=>{const chosen=select.value;if(chosen==='choose'){select.value=libraryMode;return openLibraryManager()}select.disabled=true;try{await flush();clearTimeout(searchTimer);store('nr-review-filters',filterControlValues());location.href='/?library='+encodeURIComponent(chosen);}catch(e){toast(e.message);select.value=libraryMode;select.disabled=false}};

 $('importSave').disabled=false;

}

const ceLibraryState={entries:[],effects:[],allEffects:[],presets:[],settings:{},editing:null,busy:false};

function ceEffectInput(value=''){return `<input class="ce-library-effect" list="ceLibraryEffectChoices" value="${esc(value)}" placeholder="选择正面词条或填写效果ID" aria-label="遗物正面词条">`}

function ceEffectValue(id){const e=ceLibraryState.effects.find(e=>e.id===Number(id));return e?`${e.name} [${e.id}]`:String(id)}

function resetCeRelicEditor(entry=null){

 ceLibraryState.editing=entry?.key||null;$('ceRelicEditorTitle').textContent=entry?'编辑遗物':'新增遗物';

 $('ceRelicEffects').innerHTML=Array.from({length:3},(_,i)=>ceEffectInput(entry?.positiveEffectIds?.[i]!==undefined?ceEffectValue(entry.positiveEffectIds[i]):'')).join('');

 $('ceAddEffect').hidden=$('ceRelicEffects').children.length>=3;$('ceRelicEnabled').checked=entry?.enabled!==false;$('ceRelicNotes').value=entry?.notes||'';

}

function renderCeLibrary(){

 const query=$('ceLibrarySearch').value.trim().toLowerCase();

 const review=$('ceLibraryReviewFilter').value;const rows=ceLibraryState.entries.filter(e=>(review==='all'||(review==='enabled'?e.enabled:!e.enabled))&&(!query||[...(e.positive||[]),e.notes||'',...(e.positiveEffectIds||[])].join(' ').toLowerCase().includes(query)));

 $('ceLibraryStatus').textContent=`${ceLibraryState.entries.length} 个正面组合；已启用 ${ceLibraryState.entries.filter(e=>e.enabled).length} 个；当前显示 ${rows.length} 个。无需逐颗确认。`;

 $('ceLibraryList').innerHTML=rows.map(e=>`<article class="ce-library-card ${e.enabled?'':'disabled'}" data-key="${esc(e.key)}"><div class="ce-library-card-head"><strong>${e.enabled?'已启用':'已停用'}</strong><small>来源 ${Number(e.sourceCount||0)} 条</small></div><div class="ce-library-terms">${(e.positive||e.positiveEffectIds||[]).map(t=>`<p>${esc(t)}</p>`).join('')}</div>${e.notes?`<p class="hint">${esc(e.notes)}</p>`:''}${e.sources?.length?`<details class="hint"><summary>查看来源记录</summary>${e.sources.map(q=>`<p>${esc(q.label)}<br><small>${esc(q.sourceId)}</small>${q.positive?.length?'<br>'+q.positive.map(esc).join(' → '):''}</p>`).join('')}</details>`:''}<div class="ce-library-actions"><button data-ce-action="edit">编辑</button><button data-ce-action="toggle">${e.enabled?'停用':'启用'}</button><button data-ce-action="delete" class="quiet">删除</button></div></article>`).join('')||'<p class="hint ce-library-empty">暂无匹配的遗物。</p>';

}

async function loadCeLibrary(){

 const data=await api('/api/ce-library');ceLibraryState.entries=data.entries||[];ceLibraryState.settings=data.settings||{};

 ceLibraryState.presets=data.presets||[];

 for(const [id,key] of [['ceUseIllegal','useIllegal'],['ceUseLibrary','useLibrary'],['ceUsePresets','usePresets'],['ceCollect','collectCe']])$(id).checked=ceLibraryState.settings[key]!==false;

 renderCeLibrary();if(typeof renderBuildPresets==='function')renderBuildPresets();

}

async function refreshCeLibraryRecords(){

 const currentId=state.current?.id;const data=await api('/api/bootstrap');state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));if(data.styleCatalog)state.styleCatalog=data.styleCatalog;

 state.dataRevision=(state.dataRevision||0)+1;recordCache.clear();state.actionQueue=[];

 const list=filtered(),id=list.some(r=>r.id===currentId)?currentId:adjacentMatch(1,list)||adjacentMatch(-1,list)||list[0]?.id;

 if(id)await openRecord(id);else{state.current=null;state.draft=null;renderRecord()}

}

async function refreshDerivedCeState(){

 const data=await api('/api/bootstrap'),keys=['ce','ceStatus','effectiveAudit','perfectCe','manualPerfectCe','manualSuspectedCe','automaticPerfectCe','rulePerfectCe','ruleSuspectedCe','manualCeStatus','ceDerived','ceLibraryMatches','ceVerdictReasons','illegalCe','darkModifiedCe','suspectedCe','ceKinds'];

 for(const incoming of data.records){const row=state.byId.get(incoming.id);if(row)for(const key of keys)row[key]=incoming[key]}

 state.dataRevision=(state.dataRevision||0)+1;recordCache.clear();

 const current=state.byId.get(state.current?.id);

 if(current){const detail=await getRecord(current.id);state.current=mergeRecordDetail(detail,current);

  if(!saveWorkPending()&&state.draft){state.draft.ceStatus=current.ceStatus;state.draft.ce=current.ce;state.draft.perfectCe=Boolean(current.manualPerfectCe??current.perfectCe);$('ceStatus').value=state.draft.perfectCe?'perfect':'unknown'}

 }

 renderQueue();renderTags();renderCeReviewNotice();

}

async function ceLibraryChange(action,success){

 if(ceLibraryState.busy)return;

 ceLibraryState.busy=true;for(const button of $('ceLibraryDialog').querySelectorAll('button:not(#closeCeLibrary)'))button.disabled=true;

 try{await flush();await action();await loadCeLibrary();await refreshCeLibraryRecords();toast(success)}

 catch(e){toast(e.message);$('ceLibraryStatus').textContent=e.message}

 finally{ceLibraryState.busy=false;for(const button of $('ceLibraryDialog').querySelectorAll('button'))button.disabled=false}

}

if($('openCeLibrary'))$('openCeLibrary').onclick=async()=>{

 try{await flush();$('ceLibraryDialog').showModal();$('ceLibraryStatus').textContent='正在读取共享遗物库…';

  if(!ceLibraryState.effects.length){const data=await api('/api/ce-library/effects');ceLibraryState.allEffects=data.effects||[];ceLibraryState.effects=ceLibraryState.allEffects.filter(e=>!e.debuff);

   $('ceLibraryEffectChoices').innerHTML=ceLibraryState.effects.map(e=>`<option value="${esc(e.name)} [${e.id}]"></option>`).join('');}

  await loadCeLibrary();resetCeRelicEditor();

 }catch(e){toast(e.message);$('ceLibraryStatus').textContent=e.message}

};

$('closeCeLibrary').onclick=()=>$('ceLibraryDialog').close();

$('ceLibrarySearch').oninput=renderCeLibrary;$('ceLibraryReviewFilter').onchange=renderCeLibrary;

$('newCeRelic').onclick=()=>{resetCeRelicEditor();$('ceRelicEffects').querySelector('input').focus()};

$('cancelCeRelic').onclick=()=>resetCeRelicEditor();

$('ceAddEffect').onclick=()=>{if($('ceRelicEffects').children.length>=3)return;$('ceRelicEffects').insertAdjacentHTML('beforeend',ceEffectInput());$('ceAddEffect').hidden=$('ceRelicEffects').children.length>=3;};

$('ceLibrarySettings').onsubmit=e=>{

 e.preventDefault();

 ceLibraryChange(()=>api('/api/ce-library/settings',{useIllegal:$('ceUseIllegal').checked,useLibrary:$('ceUseLibrary').checked,usePresets:$('ceUsePresets').checked,collectCe:$('ceCollect').checked}),'共享判定设置已保存');

};

$('ceRelicForm').onsubmit=e=>{

 e.preventDefault();const selected=[...$('ceRelicEffects').querySelectorAll('input')].map(x=>x.value.trim()).filter(Boolean),positiveEffectIds=[];

 for(const value of selected){const m=value.match(/(?:^|\[)(\d+)\]?$/),id=m?Number(m[1]):ceLibraryState.effects.find(e=>e.name===value)?.id;

  if(id===undefined||!ceLibraryState.effects.some(e=>e.id===id)&&!ceLibraryState.entries.find(e=>e.key===ceLibraryState.editing)?.positiveEffectIds.includes(id)){toast('请从列表选择正面词条，或填写有效效果ID：'+value);return;}positiveEffectIds.push(id);}

 if(positiveEffectIds.length!==3){toast('遗物库必须恰好3条正面词条');return;}

 const body={positiveEffectIds,enabled:$('ceRelicEnabled').checked,notes:$('ceRelicNotes').value};if(ceLibraryState.editing)body.key=ceLibraryState.editing;

 ceLibraryChange(async()=>{await api('/api/ce-library/entry',body);resetCeRelicEditor()},'遗物已保存到共享库');

};

$('ceLibraryList').onclick=e=>{

 const button=e.target.closest('button[data-ce-action]'),card=button?.closest('[data-key]');if(!card)return;

 const entry=ceLibraryState.entries.find(e=>e.key===card.dataset.key);if(!entry)return;

 if(button.dataset.ceAction==='edit'){resetCeRelicEditor(entry);return;}

 if(button.dataset.ceAction==='toggle'){ceLibraryChange(()=>api('/api/ce-library/entry',{key:entry.key,positiveEffectIds:entry.positiveEffectIds,enabled:!entry.enabled,notes:entry.notes||''}),'遗物启用状态已更新');return;}

 if(button.dataset.ceAction==='delete'){libraryConfirmAction({title:'删除遗物',message:'删除这颗遗物？\n'+(entry.positive||[]).join('\n')+'\n删除后自动收集不会把它加回来。',confirmText:'确认删除',danger:true}).then(ok=>{if(ok)ceLibraryChange(()=>api('/api/ce-library/delete',{key:entry.key}),'遗物已从共享库删除');});}

};

$('rebuildCeLibrary').onclick=()=>ceLibraryChange(()=>api('/api/ce-library/rebuild',{}),'已按手动完美遗物记录更新遗物库');

function migrateReviewerEntryPoint(){

 // Keep old tabs useful without terminating a running reviewer service.

 const params=new URLSearchParams(location.hash.slice(1));

 if(params.has('nrPrefs')){

  try{for(const [key,value] of JSON.parse(params.get('nrPrefs')))if(typeof key==='string'&&/^(?:[A-Za-z0-9_,:-]+:)?nr-/.test(key)&&typeof value==='string')localStorage.setItem(key,value)}catch{}

  history.replaceState(null,'',location.pathname+location.search+(params.get('nrView')==='players'?'#players':''));

 }

 if(['127.0.0.1','localhost'].includes(location.hostname)&&['8769','8770','8772','8773','8774','8775','8776','8777','8778','8779','8780','8781','8782','8783','8784'].includes(location.port)){

  const target=new URL(location.href);target.port='8785';

  try{const prefs=Object.keys(localStorage).filter(k=>/^(?:[A-Za-z0-9_,:-]+:)?nr-/.test(k)).map(k=>[k,localStorage.getItem(k)]);target.hash=new URLSearchParams({nrPrefs:JSON.stringify(prefs),nrView:location.hash==='#players'?'players':''}).toString()}catch{target.hash=''}

  location.replace(target.href);return true;

 }

 return false;

}

function applySavedFilterPreferences(){
 state.filters=clearedFilters();
 const savedFilters=readStore('nr-review-filters',{});
 for(const k of Object.keys(state.filters))if(typeof savedFilters[k]==='string')state.filters[k]=savedFilters[k];
 state.filters.status='all';state.filters.ceConflictKey='all';
 state.filters.ceFilter=({yes:'ce',clean:'all',unknown:'all',illegalConflict:'illegal'})[state.filters.ceFilter]||state.filters.ceFilter;
 for(const k of ['style','excludeStyle','search'])state.filters[k]=({'毒弓眼':'弓眼','冻弓眼':'弓眼'})[state.filters[k]]||state.filters[k];
 for(const k of ['style','excludeStyle'])if(state.filters[k]==='镰刀爵')state.filters[k]='all';
}
const FULL_DATA_LOCK_SELECTORS='.top .tools,#search,#filterPanel,#openPlayerLibrary,#openSteamSync,#autoSteamSyncAll';
function lockFullDataControls(locked){
 for(const node of document.querySelectorAll(FULL_DATA_LOCK_SELECTORS))node.inert=Boolean(locked);
 document.body.classList.toggle('full-data-loading',Boolean(locked));
}
async function applyFullDataBootstrap(data){
 const currentId=state.current?.id;
 state.records=data.records;
 if(data.styleCatalog)state.styleCatalog=data.styleCatalog;
 state.byId=new Map(data.records.map(r=>[r.id,r]));
 state.recordCount=Number.isFinite(data.recordCount)?data.recordCount:data.records.length;
 state.dataRevision=(state.dataRevision||0)+1;
 recordCache.clear();
 $('role').innerHTML='<option value="all">全部角色</option>'+(data.roles||[]).map(r=>`<option>${esc(r)}</option>`).join('');
 updateFilterControls(false);
 state.fullDataReady=true;state.fullDataLoading=false;state.fullDataError=null;
 lockFullDataControls(false);
 if(!state.current||!state.byId.has(currentId)){
  const list=filtered();
  if(list.length)return openRecord(list[0].id);
  state.current=null;state.draft=null;renderRecord();return;
 }
 renderQueue();
}
async function loadFullData(){
 if(state.fullDataPromise&&state.fullDataLoading)return state.fullDataPromise;
 state.fullDataLoading=true;state.fullDataError=null;
 lockFullDataControls(true);renderQueue();
 let data=null,last=null,fetchError=null;
 try{
  for(let attempt=0;attempt<6;attempt++){
   const version=state.dataMutationVersion||0;
   try{last=await api('/api/bootstrap')}catch(error){fetchError=error;last=null;break}
   if((state.dataMutationVersion||0)===version&&!saveWorkPending()){data=last;break}
   if(attempt<5)await new Promise(resolve=>setTimeout(resolve,200));
  }
  if(!data)data=last;
  if(!data)throw fetchError||Error('全部记录加载失败');
  await applyFullDataBootstrap(data);
 }catch(error){
  state.fullDataLoading=false;state.fullDataError=(error&&error.message)||'全部记录加载失败';
  renderQueue();
 }
}
async function boot(){if(migrateReviewerEntryPoint())return;if(typeof configureLiveReview==='function')configureLiveReview();const stagedInitial=!(libraryParams.get('record')||libraryParams.get('playerSteam')||location.hash||(typeof liveReviewContext!=='undefined'&&liveReviewContext));const initialData=api(stagedInitial?'/api/bootstrap?limit=50':'/api/bootstrap');initialData.catch(()=>{});await loadPersistentPreferences();try{const data=await initialData;state.liveRevision=data.revision;if(data.styleCatalog)state.styleCatalog=data.styleCatalog;setupLibrary(data);if(typeof configureLiveReview==='function')configureLiveReview();state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));state.recordCount=Number.isFinite(data.recordCount)?data.recordCount:data.records.length;state.fullDataReady=!stagedInitial||state.recordCount<=data.records.length;state.fullDataLoading=!state.fullDataReady;state.fullDataError=null;if(!state.fullDataReady)lockFullDataControls(true);if(typeof liveReviewContext!=='undefined'&&liveReviewContext)for(const record of data.records)recordCache.set(record.id,record);$('role').innerHTML='<option value="all">全部角色</option>'+data.roles.map(r=>`<option>${esc(r)}</option>`).join('');if(stagedInitial){state.filters=clearedFilters();updateFilterControls(false)}else{applySavedFilterPreferences();if(libraryParams.get('record'))state.filters=clearedFilters();if(/^7656119\d{10}$/.test(libraryParams.get('playerSteam')||'')){state.filters=clearedFilters();state.filters.search=libraryParams.get('playerSteam');}updateFilterControls();}const v=readStore('nr-equipment-view','all');$('equipment').dataset.view=v;document.querySelectorAll('.view-switch button').forEach(b=>b.classList.toggle('selected',b.dataset.view===v));const list=filtered(),last=libraryParams.get('record')|| (typeof liveReviewContext!=='undefined'&&liveReviewContext?liveReviewContext.matchId+':'+liveReviewContext.seat:readStore('nr-last-record',''));if(list.length)await openRecord(list.some(r=>r.id===last)?last:list[0].id);else renderRecord();if(!state.fullDataReady)state.fullDataPromise=loadFullData()}catch(e){$('personName').textContent='本地数据读取失败';status(e.message,true);toast(e.message)}}

const reviewerReady=boot().then(()=>state.fullDataPromise||null).then(()=>{if(location.hash==='#import')configureDefaultSave().catch(e=>toast(e.message));if(location.hash==='#steam-sync')window.showSteamSyncPanel?.();if(typeof startLiveReviewPolling==='function')startLiveReviewPolling();});
$('position').addEventListener('click',()=>{if(state.fullDataError&&!state.fullDataLoading){state.fullDataPromise=loadFullData();}});



$('matchMeta').addEventListener('click',async event=>{const button=event.target.closest('[data-loadout]');if(!button||!state.current)return;const id=state.current.id;try{await flush();const record=await api('/api/record?id='+encodeURIComponent(id)+'&loadout='+encodeURIComponent(button.dataset.loadout));if(state.current?.id!==id)return;state.current=record;renderRecord()}catch(error){toast(error.message)}});



 $('openDataManagement').onclick=async()=>{try{await flush();$('dataManagementStatus').textContent='';$('dataLocations').textContent='正在读取…';$('dataManagementDialog').showModal();const data=await api('/api/data-locations');$('dataLocationInstruction').textContent=data.instruction;$('dataLocations').innerHTML=data.locations.map(row=>`<p><strong>${esc(row.label)}</strong><code>${esc(row.path)}</code></p>`).join('');}catch(e){$('dataManagementStatus').textContent=e.message}};

$('closeDataManagement').onclick=()=>$('dataManagementDialog').close();



document.addEventListener('keydown',e=>{const node=e.target.closest?.('[data-encounter-steam]');if(node&&['Enter',' '].includes(e.key)){e.preventDefault();e.stopPropagation();openEncounters(node.dataset.encounterSteam);}},true);


$('migrateOldData').onclick=async()=>{try{await flush();$('dataManagementStatus').textContent='';await api('/api/migrate-data',{});}catch(e){$('dataManagementStatus').textContent=e.message}};


/* Switchable equipment layout (1 or 2) and draggable column splitter. */
(()=>{
 const equipment=$('equipment'),splitter=$('equipmentSplitter');
 if(!equipment||!splitter)return;
 const layoutKey='nr-equipment-layout';
 const setEquipmentLayout=mode=>{
  const m=mode==='2'?'2':'1';
  equipment.dataset.layout=m;
  document.body.dataset.equipLayout=m;
  try{localStorage.setItem(layoutKey,m)}catch{}
  if(typeof renderCeReviewNotice==='function')renderCeReviewNotice();
 };
 window.setEquipmentLayout=setEquipmentLayout;
 window.getEquipmentLayout=()=>equipment.dataset.layout||'1';
 try{setEquipmentLayout(localStorage.getItem(layoutKey)==='2'?'2':'1')}catch{setEquipmentLayout('1')}
 const cfg=()=>{
  if(equipment.dataset.layout==='2')return {key:'nr-equipment-split-2',prop:'--equipment-split-2',min:50,max:82,def:70.5};
  if(equipment.classList.contains('normal-mode'))return {key:'nr-equipment-split-1-normal',prop:'--equipment-split-1-normal',min:35,max:82,def:62.3};
  return {key:'nr-equipment-split-1-deep',prop:'--equipment-split-1-deep',min:25,max:70,def:44.1};
 };
 for(const c of [
  {key:'nr-equipment-split-1-deep',prop:'--equipment-split-1-deep',min:25,max:70},
  {key:'nr-equipment-split-1-normal',prop:'--equipment-split-1-normal',min:35,max:82},
  {key:'nr-equipment-split-2',prop:'--equipment-split-2',min:50,max:82},
 ]){
  try{const saved=Number(localStorage.getItem(c.key));if(Number.isFinite(saved)&&saved>=c.min&&saved<=c.max)equipment.style.setProperty(c.prop,saved+'%')}catch{}
 }
 let dragging=false;
 const apply=x=>{const c=cfg(),rect=equipment.getBoundingClientRect();if(!rect.width)return;const pct=Math.max(c.min,Math.min(c.max,(x-rect.left)/rect.width*100));equipment.style.setProperty(c.prop,pct+'%');try{localStorage.setItem(c.key,pct.toFixed(1))}catch{}};
 splitter.addEventListener('pointerdown',e=>{if(equipment.dataset.view!=='all'||(equipment.dataset.layout==='2'&&equipment.classList.contains('normal-mode'))||window.matchMedia('(max-width:900px)').matches)return;dragging=true;equipment.classList.add('resizing');splitter.setPointerCapture(e.pointerId);e.preventDefault();});
 splitter.addEventListener('pointermove',e=>{if(dragging)apply(e.clientX)});
 const stop=()=>{dragging=false;equipment.classList.remove('resizing')};
 splitter.addEventListener('pointerup',stop);splitter.addEventListener('pointercancel',stop);
 splitter.addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight'].includes(e.key))return;e.preventDefault();const c=cfg(),rect=equipment.getBoundingClientRect();const current=parseFloat(getComputedStyle(equipment).getPropertyValue(c.prop))||c.def;apply(rect.left+(current+(e.key==='ArrowRight'?2:-2))/100*rect.width)});
})();
