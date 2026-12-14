/* Use the existing reviewer, card renderer and autosave for a live round. */
let liveReviewQuery=new URLSearchParams(location.search);
let connectedReviewContext=liveReviewQuery.has('connectedSteam')?{ids:liveReviewQuery.get('connectedSteam'),names:liveReviewQuery.get('connectedNames')||'[]'}:null;
let liveReviewContext=connectedReviewContext?{owner:'connections',matchId:connectedReviewContext.ids,seat:2,connected:true}:liveReviewQuery.has('liveOwner')&&liveReviewQuery.has('liveMatch')?{owner:liveReviewQuery.get('liveOwner'),matchId:liveReviewQuery.get('liveMatch'),seat:Number(liveReviewQuery.get('liveSeat')||2)}:null;
function liveReviewRoute(url,body){
 if(!liveReviewContext)return {url,body};
 if(connectedReviewContext&&url==='/api/bootstrap')return {url:'/api/live-assistant/connected-bootstrap?'+new URLSearchParams(connectedReviewContext),body};
 const q=new URLSearchParams({owner:liveReviewContext.owner,matchId:liveReviewContext.matchId});
 if(url==='/api/record-steam'&&!connectedReviewContext)return {url:'/api/live-assistant/record-steam',body:{...body,ownerSteamId:liveReviewContext.owner,matchId:liveReviewContext.matchId}};
 if(url.startsWith('/api/record-player-note')){if(body)return {url:'/api/record-player-note',body:{...body,liveOwner:liveReviewContext.owner,liveMatch:liveReviewContext.matchId}};return {url:url+'&liveOwner='+encodeURIComponent(liveReviewContext.owner)+'&liveMatch='+encodeURIComponent(liveReviewContext.matchId),body};}
 if(url==='/api/bootstrap')return {url:'/api/live-assistant/web-bootstrap?'+q,body};
 if(url.startsWith('/api/record?')){q.set('id',new URLSearchParams(url.split('?')[1]).get('id'));return {url:'/api/live-assistant/web-record?'+q,body};}
 if(url==='/api/review')return {url:'/api/live-assistant/web-review',body:{...liveReviewContext,review:body}};
 return {url,body};
}
let parkedList=null, restoreLiveUI=null, reviewerBusy=false, recentlyFocused=Date.now();
function configureLiveReview(){
 if(!liveReviewContext||restoreLiveUI)return;
 const previous=new Map(), heading=document.querySelector('.editor-title h2'), title=heading.textContent;
 function hide(el){if(el){previous.set(el,el.hidden);el.hidden=true}}
 document.body.classList.add('live-review');
 for(const id of ['librarySelect','manageLibraries','syncRecent','configureSync','importSave','importHistory','import','exportKind','export','openDataManagement','recordActions'])hide($(id));
 if(connectedReviewContext){
  document.body.classList.add('connected-review');
  for(const id of ['progress','reviewBadge','viewStatistics','openSaveAnalysis','checkCeConflicts','openCeLibrary','openPlayerLibrary','tagList','tagForm','resetTags','ceSection','next','notes','evidence'])hide($(id));
  for(const selector of ['.notes-label[for=notes]','.base-tags','.view-switch'])hide(document.querySelector(selector));
  heading.textContent='玩家信息';
 }
 const back=document.createElement('button');back.textContent='全部记录';if(document.body.classList.contains('desktop'))back.hidden=true;
 back.onclick=()=>reviewerNavigate('/?library=all').catch(e=>toast(e.message));$('refreshRecords').before(back);
 restoreLiveUI=()=>{back.remove();heading.textContent=title;for(const [el,hidden] of previous)el.hidden=hidden;document.body.classList.remove('live-review','connected-review');restoreLiveUI=null};
}
function reviewerIdle(){
 return !state.navigating&&!state.dirty&&!state.saving&&!playerNotePending()&&!document.querySelector('dialog[open]')&&!document.activeElement?.closest('.editor, .navigator input');
}
async function reviewerNavigate(path,refresh=false){
 if(reviewerBusy||state.navigating)throw Error('正在切换记录，请稍后重试');
 reviewerBusy=true;
 try{
  clearTimeout(searchTimer);await flush();
  const target=new URL(path,location.origin),q=target.searchParams;
  if(target.origin!==location.origin||target.pathname!=='/')throw Error('页面地址无效');
  const connected=q.has('connectedSteam')?{ids:q.get('connectedSteam'),names:q.get('connectedNames')||'[]'}:null;
  const live=connected?{owner:'connections',matchId:connected.ids,seat:2,connected:true}:q.has('liveMatch')&&q.has('liveOwner')?{owner:q.get('liveOwner'),matchId:q.get('liveMatch'),seat:Number(q.get('liveSeat')||2)}:null;
  const subset=q.get('libraries')||'',mode=subset?'selection':q.get('library')||'current';
  const reuse=!refresh&&!live&&!liveReviewContext&&libraryMode===mode&&librarySubset===subset&&state.libraries;
  const restore=!refresh&&!live&&parkedList&&parkedList.mode===mode&&parkedList.subset===subset&&Date.now()-parkedList.at<120000;
  let data=restore?parkedList.data:null;
  if(!reuse&&!restore){
   const endpoint=connected?'/api/live-assistant/connected-bootstrap?'+new URLSearchParams(connected):live?'/api/live-assistant/web-bootstrap?'+new URLSearchParams({owner:live.owner,matchId:live.matchId}):'/api/bootstrap?'+new URLSearchParams(subset?{libraries:subset}:{library:mode});
   const response=await fetch(endpoint);data=await response.json();
   if(!response.ok)throw Error(data.error||'加载记录失败');
  }
  if(refresh&&!reviewerIdle()&&document.activeElement?.closest('.editor'))return;
  if(state.navigating)throw Error('正在切换记录，请稍后重试');
  await flush();
  if(!refresh)for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();
  const current=state.current?.id;
  if(live&&!liveReviewContext&&state.libraries){
   parkedList={at:Date.now(),mode:libraryMode,subset:librarySubset,data:{
    records:state.records,roles:[...new Set(state.records.map(r=>r.role))],
    libraries:state.libraries,selectedLibraryIds:state.selectedLibraryIds,
    libraryTitle:document.title.split(' · ').slice(2).join(' · ')}};
  }
  if(!live)parkedList=null;
  restoreLiveUI?.();liveReviewContext=live;connectedReviewContext=connected;liveReviewQuery=libraryParams=q;
  libraryMode=mode;librarySubset=subset;
  history.replaceState(null,'',target.href);
  state.actionQueue=[];state.current=null;state.draft=null;state.queueWindow=null;
  if(data){
   state.pageGeneration=(state.pageGeneration||0)+1;recordRequests.clear();recordCache.clear();
   state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));
   state.liveRevision=data.revision;
   if(live)for(const row of data.records)recordCache.set(row.id,row);
   setupLibrary(data);$('role').innerHTML='<option value="all">全部角色</option>'+data.roles.map(r=>'<option>'+esc(r)+'</option>').join('');
  }
  configureLiveReview();
  if(!refresh){state.filters=clearedFilters();if(/^7656119\d{10}$/.test(q.get('playerSteam')||''))state.filters.search=q.get('playerSteam')}
  state.dataRevision=(state.dataRevision||0)+1;updateFilterControls();
  const list=filtered(),want=refresh?current:live?live.matchId+':'+live.seat:q.get('record')||readStore('nr-last-record','');
  if(list.length)await openRecord(list.some(r=>r.id===want)?want:list[0].id);else renderRecord();
  if(!refresh&&target.hash==='#import')await configureDefaultSave();
  if(!refresh&&q.get('rules'))await openRuleEditor(q.get('rules'));
 }finally{reviewerBusy=false}
}
async function mergeArchived(matches){
 if(!matches.length||liveReviewContext)return;
 const q=new URLSearchParams();for(const mid of matches)q.append('match',mid);
 const context=state.pageGeneration;
 const data=await api('/api/reviewer-delta?'+q);
 if(liveReviewContext||context!==state.pageGeneration){parkedList=null;return}if(!data.records.length)return;
 if(!reviewerIdle())throw Error('稍后更新');
 state.pageGeneration=(state.pageGeneration||0)+1;recordRequests.clear();
 const current=state.current?.id;
 const ids=mergeImportedRecords([{recentRecords:data.records}]);
 const counts=new Map(data.records.filter(r=>r.steamId&&r.identity==='队友').map(r=>[r.steamId,r.encounterCount]));
 for(const r of state.records)if(counts.has(r.steamId)&&r.identity==='队友')r.encounterCount=counts.get(r.steamId);
 for(const id of ids)recordCache.delete(id);
 state.dataRevision=(state.dataRevision||0)+1;
 updateFilterControls();
 const list=filtered();
 if(current&&list.some(r=>r.id===current)&&!ids.includes(current)){
  if(counts.has(state.current.steamId)){state.current.encounterCount=counts.get(state.current.steamId);renderRecordSteam()}
  renderQueue();
 }else if(list.length)await openRecord(list.some(r=>r.id===current)?current:list[0].id);
 else{state.current=state.draft=null;renderRecord()}
}
function startLiveReviewPolling(){
 $('refreshRecords').onclick=async function(){
  this.disabled=true;
  try{await reviewerNavigate(location.href,true);toast('已更新本地记录')}catch(e){toast(e.message)}finally{this.disabled=false}
 };
 setInterval(async()=>{
  if(!liveReviewContext||connectedReviewContext||reviewerBusy||document.hidden||!reviewerIdle())return;
  const context=liveReviewContext;
  try{
   const q=new URLSearchParams({owner:context.owner,matchId:context.matchId});
   const check=await api('/api/live-assistant/web-revision?'+q);
   if(context===liveReviewContext&&check.revision!==state.liveRevision&&reviewerIdle()&&!reviewerBusy)await reviewerNavigate(location.href,true);
  }catch(e){status(e.message,true)}
 },2500);
}
const reviewerPage=crypto.randomUUID?.()||String(Date.now())+'-'+Math.random();
let eventRequest;
addEventListener('focus',()=>{recentlyFocused=Date.now();eventRequest?.abort()});
document.addEventListener('visibilitychange',()=>eventRequest?.abort());
const archiveQueue=new Set();
let archiveReset=false,routes=Promise.resolve(),updating=false;
async function applyArchiveChanges(){
 if(updating||reviewerBusy||(!archiveReset&&!archiveQueue.size)||!reviewerIdle())return;
 updating=true;
 const reset=archiveReset, matches=[...archiveQueue];archiveReset=false;archiveQueue.clear();
 try{
  if(liveReviewContext){parkedList=null;return}
  if(reset||matches.length>128)await reviewerNavigate(location.href,true);
  else await mergeArchived(matches);
 }catch(e){archiveReset ||= reset;for(const mid of matches)archiveQueue.add(mid)}
 finally{updating=false}
}
addEventListener('load',()=>reviewerReady.then(()=>setInterval(applyArchiveChanges,500)));
async function reviewerListen(){
 let cursor=0;
 const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 while(true){
  try{
   const q=new URLSearchParams({page:reviewerPage,since:cursor,visible:document.hidden?0:1,focus:recentlyFocused});
   eventRequest=new AbortController();
   const response=await fetch('/api/reviewer-events?'+q,{headers:{'X-NEA':'1'},signal:eventRequest.signal});
   eventRequest=null;
   if(!response.ok)throw Error('本地服务暂不可用');
   const event=await response.json();
   if(!cursor&&!event.command){cursor=event.revision;continue}
   if(event.command){
    const ack=await fetch('/api/reviewer-events?page='+reviewerPage+'&ack='+event.command.key,{headers:{'X-NEA':'1'}});
    if(!(await ack.json()).ok)event.command=null;
   }
   if(event.reset||event.matches?.length){
    parkedList=null;
    archiveReset ||= event.reset;
    for(const mid of event.matches||[])archiveQueue.add(mid);
   }
   if(event.command){
    window.focus();
    routes=routes.then(async()=>{
     await reviewerReady;
     while(state.navigating||reviewerBusy||updating)await delay(80);
     await reviewerNavigate(event.command.path);
    }).catch(e=>toast(e.message));
   }
   cursor=event.revision;
  }catch(e){if(e.name!=='AbortError')await delay(1500)}
 }
}
reviewerListen();
