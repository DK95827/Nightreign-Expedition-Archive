/* Use the existing reviewer, card renderer and autosave for a live round. */
const liveReviewQuery=new URLSearchParams(location.search);
const connectedReviewContext=liveReviewQuery.has('connectedSteam')?{ids:liveReviewQuery.get('connectedSteam'),names:liveReviewQuery.get('connectedNames')||'[]'}:null;
const liveReviewContext=connectedReviewContext?{owner:'connections',matchId:connectedReviewContext.ids,seat:2,connected:true}:liveReviewQuery.has('liveOwner')&&liveReviewQuery.has('liveMatch')?{owner:liveReviewQuery.get('liveOwner'),matchId:liveReviewQuery.get('liveMatch'),seat:Number(liveReviewQuery.get('liveSeat')||2)}:null;
function liveReviewRoute(url,body){
 if(!liveReviewContext)return {url,body};
 if(connectedReviewContext&&url==='/api/bootstrap')return {url:'/api/live-assistant/connected-bootstrap?'+new URLSearchParams(connectedReviewContext),body};
 const q=new URLSearchParams({owner:liveReviewContext.owner,matchId:liveReviewContext.matchId});
 if(url.startsWith('/api/record-player-note')){if(body)return {url:'/api/record-player-note',body:{...body,liveOwner:liveReviewContext.owner,liveMatch:liveReviewContext.matchId}};return {url:url+'&liveOwner='+encodeURIComponent(liveReviewContext.owner)+'&liveMatch='+encodeURIComponent(liveReviewContext.matchId),body};}
 if(url==='/api/bootstrap')return {url:'/api/live-assistant/web-bootstrap?'+q,body};
 if(url.startsWith('/api/record?')){q.set('id',new URLSearchParams(url.split('?')[1]).get('id'));return {url:'/api/live-assistant/web-record?'+q,body};}
 if(url==='/api/review')return {url:'/api/live-assistant/web-review',body:{...liveReviewContext,review:body}};
 return {url,body};
}
let liveReviewConfigured=false;
function configureLiveReview(){
 if(!liveReviewContext||liveReviewConfigured)return;liveReviewConfigured=true;document.body.classList.add('live-review');
 for(const id of ['librarySelect','manageLibraries','syncRecent','configureSync','importSave','importHistory','import','exportKind','export','openDataManagement','recordActions','saveRecordSteam','clearRecordSteam']){const el=$(id);if(el)el.hidden=true;}
 $('recordSteamInput').readOnly=true;
 if(connectedReviewContext){document.body.classList.add('connected-review');for(const id of ['progress','reviewBadge','viewStatistics','openSaveAnalysis','checkCeConflicts','openCeLibrary','openPlayerLibrary'])if($(id))$(id).hidden=true;document.querySelector('.editor-title h2').textContent='玩家信息';for(const id of ['tagList','tagForm','resetTags','ceSection','next','notes','evidence'])$(id).hidden=true;document.querySelector('.notes-label[for=notes]').hidden=true;document.querySelector('.base-tags').hidden=true;document.querySelector('.view-switch').hidden=true;}
 const history=document.createElement('button');history.textContent='全部记录';history.onclick=()=>window.open('/','_blank');$('viewStatistics').before(history);

}
function startLiveReviewPolling(){
 if(!liveReviewContext||connectedReviewContext)return;let busy=false,last='';
 setInterval(async()=>{
  if($('effectiveDialog')?.open||$('ruleEditorDialog')?.open||busy||state.dirty||state.saving||state.navigating||playerNotePending()||document.hidden||document.activeElement?.closest('.editor'))return;
  busy=true;try{const q=new URLSearchParams({owner:liveReviewContext.owner,matchId:liveReviewContext.matchId});const check=await api('/api/live-assistant/web-revision?'+q);if(check.revision===state.liveRevision)return;const data=await api('/api/bootstrap');state.liveRevision=data.revision;const signature=JSON.stringify(data.records);if(signature===last)return;last=signature;
   if(!state.libraries?.length){setupLibrary(data);$('role').innerHTML='<option value="all">全部角色</option>'+data.roles.map(r=>`<option>${esc(r)}</option>`).join('');}
   const id=state.current?.id||liveReviewContext.matchId+':'+liveReviewContext.seat;state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));recordCache.clear();for(const row of data.records)recordCache.set(row.id,row);state.dataRevision=(state.dataRevision||0)+1;
   document.title='黑夜君临 · 战果记录 · '+data.libraryTitle;if(state.byId.has(id))await openRecord(id);else if(data.records.length)await openRecord(data.records[0].id);
  }catch(e){status(e.message,true)}finally{busy=false}
 },2500);
}
