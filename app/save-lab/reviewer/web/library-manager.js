'use strict';
const libraryManagerState={libraries:[],busy:false,matches:[],matchLibrary:'',matchLibraries:[],matchLibraryName:'',matchFilterIds:null,matchSelected:new Set(),matchBusy:false,deleteLibrary:null,matchDelete:null};
let libraryConfirmResolve=null,libraryConfirmResult=false;
function libraryConfirmAction({title='确认操作',message='',confirmText='确认',danger=false}={}){
 if(libraryConfirmResolve)libraryConfirmResolve(false);
 $('libraryConfirmTitle').textContent=title;
 $('libraryConfirmMessage').textContent=message;
 const ok=$('libraryConfirmOk');ok.textContent=confirmText;ok.className=danger?'danger':'primary';
 libraryConfirmResult=false;
 return new Promise(resolve=>{libraryConfirmResolve=resolve;$('libraryConfirmDialog').showModal();});
}
$('libraryConfirmOk').onclick=()=>{libraryConfirmResult=true;$('libraryConfirmDialog').close();};
$('libraryConfirmCancel').onclick=()=>{libraryConfirmResult=false;$('libraryConfirmDialog').close();};
$('libraryConfirmDialog').addEventListener('close',()=>{
 const resolve=libraryConfirmResolve,result=libraryConfirmResult;libraryConfirmResolve=null;libraryConfirmResult=false;
 if(resolve)resolve(result);
});
let renameLibraryResolve=null,renameLibraryResult=null;
function libraryPromptRename(currentName=''){
 if(renameLibraryResolve)renameLibraryResolve(null);
 const input=$('renameLibraryInput');input.value=currentName;
 renameLibraryResult=null;
 return new Promise(resolve=>{renameLibraryResolve=resolve;$('renameLibraryDialog').showModal();input.focus();input.select();});
}
$('renameLibraryForm').onsubmit=e=>{e.preventDefault();renameLibraryResult=$('renameLibraryInput').value;$('renameLibraryDialog').close();};
$('renameLibraryCancel').onclick=()=>{renameLibraryResult=null;$('renameLibraryDialog').close();};
$('renameLibraryDialog').addEventListener('close',()=>{
 const resolve=renameLibraryResolve,result=renameLibraryResult;renameLibraryResolve=null;renameLibraryResult=null;
 if(resolve)resolve(result);
});
async function loadLibraryCatalogue(checked=selectedLibraryIds()){
 const data=await api('/api/libraries');libraryManagerState.libraries=data.libraries;
 $('libraryChecklist').innerHTML=data.libraries.map(l=>{
  const disabled=l.deletable===false?' disabled title="默认库不可删除"':'';
  return `<div class="library-manager-row"><label class="library-choice"><input type="checkbox" value="${esc(l.id)}" ${checked.includes(l.id)?'checked':''}><span>${esc(l.name)}<small>${Number(l.people)}条人员记录 · ${Number(l.matches)}场</small></span></label><button type="button" data-manage-library="${esc(l.id)}">对局管理</button><button type="button" data-rename-library="${esc(l.id)}">改名</button><button type="button" class="danger" data-delete-library="${esc(l.id)}"${disabled}>删除库</button></div>`;
 }).join('');
 return data.libraries;
}
async function openLibraryManager(){await flush();$('libraryManagerDialog').showModal();$('libraryManagerStatus').textContent='正在读取…';try{await loadLibraryCatalogue();$('libraryManagerStatus').textContent=''}catch(e){$('libraryManagerStatus').textContent=e.message}}
$('manageLibraries').onclick=()=>openLibraryManager().catch(e=>toast(e.message));$('closeLibraryManager').onclick=()=>$('libraryManagerDialog').close();
$('selectAllLibraries').onclick=()=>{for(const input of $('libraryChecklist').querySelectorAll('input'))input.checked=true};
$('applyLibrarySelection').onclick=async()=>{const ids=[...$('libraryChecklist').querySelectorAll('input:checked')].map(x=>x.value);if(!ids.length){$('libraryManagerStatus').textContent='请至少选择一个库';return}try{await flush();clearTimeout(searchTimer);store('nr-review-filters',filterControlValues());location.href=ids.length===1?'/?library='+encodeURIComponent(ids[0]):'/?libraries='+encodeURIComponent(ids.join(','))}catch(e){$('libraryManagerStatus').textContent=e.message}};
$('createLibraryForm').onsubmit=async e=>{
 e.preventDefault();if(libraryManagerState.busy)return;libraryManagerState.busy=true;$('createLibraryButton').disabled=true;
 const checked=[...$('libraryChecklist').querySelectorAll('input:checked')].map(x=>x.value);
 try{const row=await api('/api/libraries/create',{name:$('newLibraryName').value});await loadLibraryCatalogue([...checked,row.id]);$('newLibraryName').value='';$('libraryManagerStatus').textContent='已创建“'+row.name+'”；可勾选查看或导入存档。'}catch(err){$('libraryManagerStatus').textContent=err.message}finally{libraryManagerState.busy=false;$('createLibraryButton').disabled=false}
};

function libraryMatchResult(match){return match.interrupted?'中断':match.win?'胜':'败'}
function renderLibraryMatches(){
 const matches=libraryManagerState.matches,selected=libraryManagerState.matchSelected;
 $('matchActionsSummary').textContent=`共 ${matches.length} 场对局`;
 $('libraryMatchList').innerHTML=matches.length?matches.map(match=>`<label class="import-match-row"><input type="checkbox" data-match="${esc(match.matchId)}" ${selected.has(match.matchId)?'checked':''}><span><strong>${esc(match.date)} · ${esc(match.boss)} · ${esc(match.modeName||'深夜')}${match.depth?' '+esc(match.depth):''} · ${esc(match.playerCount||match.players.length)}人 · ${libraryMatchResult(match)}</strong><small>${match.players.map(player=>esc(player.identity+' '+player.name+'（'+player.role+'）')).join(' ／ ')}</small></span></label>`).join(''):'<p class="hint">此库暂无对局</p>';
 updateLibraryMatchControls();
}
function updateLibraryMatchControls(){
 const count=libraryManagerState.matchSelected.size,locked=libraryManagerState.matchBusy,target=Boolean($('moveMatchTarget').options.length);
 $('batchSelectedCount').textContent=`已选 ${count} / ${libraryManagerState.matches.length} 场`;
 $('batchSelectAll').disabled=locked||!libraryManagerState.matches.length;
 $('batchClear').disabled=locked||!count;
 $('moveMatchTarget').disabled=locked||!target;
 $('copyMatchButton').disabled=locked||!count||!target;
 $('moveMatchButton').disabled=locked||!count||!target;
 $('deleteMatchButton').disabled=locked||!count;
}
async function openLibraryMatchManager(libraryId){
 const [catalog,data]=await Promise.all([api('/api/libraries'),api('/api/library-matches?id='+encodeURIComponent(libraryId))]);
 const library=catalog.libraries.find(l=>l.id===libraryId);if(!library)throw Error('数据库不存在');
 libraryManagerState.libraries=catalog.libraries;libraryManagerState.matchLibrary=libraryId;libraryManagerState.matchLibraries=[libraryId];libraryManagerState.matchLibraryName=library.name;libraryManagerState.matchFilterIds=null;
 libraryManagerState.matches=data.matches||[];libraryManagerState.matchSelected=new Set();libraryManagerState.matchBusy=false;
 $('matchActionsTitle').textContent='对局管理 · '+library.name;
 $('moveMatchTarget').innerHTML=catalog.libraries.filter(l=>l.id!==libraryId).map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 $('matchActionStatus').textContent='';
 $('libraryManagerDialog').close();renderLibraryMatches();$('matchActionsDialog').showModal();
}
async function fetchFilteredLibraryMatches(libs,filterIds){
 const responses=await Promise.all(libs.map(id=>api('/api/library-matches?id='+encodeURIComponent(id))));
 const byId=new Map();
 for(const data of responses){
  for(const m of (data.matches||[])){
   if(filterIds&&!filterIds.has(m.matchId))continue;
   if(!byId.has(m.matchId))byId.set(m.matchId,m);
  }
 }
 return [...byId.values()].sort((a,b)=>String(b.date||'').localeCompare(String(a.date||''))||String(b.matchId||'').localeCompare(String(a.matchId||'')));
}
async function openFilteredMatchManager(){
 const ids=new Set((typeof filtered==='function'?filtered():[]).filter(r=>!r.livePending&&r.matchId).map(r=>r.matchId));
 if(!ids.size){$('libraryManagerStatus').textContent='当前筛选列表中没有可管理的对局';return;}
 const catalog=await api('/api/libraries');
 const visible=selectedLibraryIds().filter(id=>id!=='all'&&catalog.libraries.some(l=>l.id===id));
 const libs=visible.length?visible:[catalog.libraries[0]?.id].filter(Boolean);
 if(!libs.length)throw Error('未找到可操作的数据库');
 const matches=await fetchFilteredLibraryMatches(libs,ids);
 if(!matches.length){$('libraryManagerStatus').textContent='当前筛选列表中没有可管理的对局';return;}
 libraryManagerState.libraries=catalog.libraries;
 libraryManagerState.matchLibraries=libs;
 libraryManagerState.matchFilterIds=ids;
 if(libs.length===1){
  const lib=catalog.libraries.find(l=>l.id===libs[0]);
  libraryManagerState.matchLibrary=libs[0];libraryManagerState.matchLibraryName=lib?.name||libs[0];
  $('matchActionsTitle').textContent=`对局管理 · ${libraryManagerState.matchLibraryName}（当前筛选）`;
  $('moveMatchTarget').innerHTML=catalog.libraries.filter(l=>l.id!==libs[0]).map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 }else{
  libraryManagerState.matchLibrary='__multi__';libraryManagerState.matchLibraryName='当前显示的多个库';
  $('matchActionsTitle').textContent='对局管理 · 当前筛选对局';
  $('moveMatchTarget').innerHTML=catalog.libraries.map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 }
 libraryManagerState.matches=matches;libraryManagerState.matchSelected=new Set();libraryManagerState.matchBusy=false;
 $('matchActionStatus').textContent='';
 $('libraryManagerDialog').close();renderLibraryMatches();$('matchActionsDialog').showModal();
}
if($('manageFilteredMatches'))$('manageFilteredMatches').onclick=()=>openFilteredMatchManager().catch(e=>{$('libraryManagerStatus').textContent=e.message});
async function reloadAfterLibraryOperation(previous,next){
 state.actionQueue=[];recordCache.clear();recordRequests.clear();const data=await api('/api/bootstrap');setupLibrary(data);state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));state.dataRevision=(state.dataRevision||0)+1;
 const list=filtered(),target=list.find(r=>r.id===next)||list.find(r=>r.id===previous)||list[0];
 if(target)await openRecord(target.id);else{state.current=null;state.draft=null;state.dirty=false;renderRecord();renderQueue()}
}
async function loadLibraryMatches(){
 if(libraryManagerState.matchLibrary==='__multi__'){
  libraryManagerState.matches=await fetchFilteredLibraryMatches(libraryManagerState.matchLibraries,libraryManagerState.matchFilterIds);
 }else{
  const data=await api('/api/library-matches?id='+encodeURIComponent(libraryManagerState.matchLibrary));
  const rows=data.matches||[];
  libraryManagerState.matches=libraryManagerState.matchFilterIds?rows.filter(m=>libraryManagerState.matchFilterIds.has(m.matchId)):rows;
 }
 libraryManagerState.matchSelected=new Set();renderLibraryMatches();
}
function deleteMatchesUniqueAction(){return document.querySelector('input[name="deleteMatchesUniqueAction"]:checked')?.value||'move';}
function openDeleteMatchesDialog(){
 const ids=[...libraryManagerState.matchSelected];if(!ids.length){$('matchActionStatus').textContent='请先勾选对局';return}
 const wanted=new Set(ids),rows=libraryManagerState.matches.filter(match=>wanted.has(match.matchId));
 const library=libraryManagerState.matchLibrary,libs=new Set(libraryManagerState.matchLibraries||[library]),sourceName=libraryManagerState.matchLibraryName;
 const unique=rows.filter(match=>Array.isArray(match.libraries)&&match.libraries.length&&match.libraries.every(id=>libs.has(id))).length;
 const shared=rows.length-unique;
 const includesCurrent=library==='current'||libs.has('current');
 libraryManagerState.matchDelete={ids,unique,shared,includesCurrent};
 $('deleteMatchesStatus').textContent='';
 $('deleteMatchesTitle').textContent=library==='current'?(unique?'从默认库删除对局':'从默认库移出对局'):'删除对局';
 if(includesCurrent){
  $('deleteMatchesUniqueOptions').hidden=true;
  $('confirmDeleteMatches').textContent=unique?'确认删除':'确认移出';
  let summary=unique
   ?`选中的 ${ids.length} 场对局中，有 ${unique} 场只属于当前所选库，确认后会删除这些对局的本地数据库记录，仅保留对局编号用于识别；导入时默认跳过。删除前会自动备份。`
   :`选中的 ${ids.length} 场对局都还在其他库中，确认后只会从当前所选库移出，其他库保留，不会删除数据。`;
  if(unique&&shared)summary+=` 其余 ${shared} 场仍在其他库中，只会从当前所选库移出，其他库保留。`;
  $('deleteMatchesSummary').textContent=summary;
 }else if(unique){
  $('deleteMatchesUniqueOptions').hidden=false;
  $('confirmDeleteMatches').textContent='确认删除';
  document.querySelector('input[name="deleteMatchesUniqueAction"][value="move"]').checked=true;
  let summary=`选中的 ${ids.length} 场对局中，有 ${unique} 场只属于“${sourceName}”；请选择将它们放入默认库，或直接删除这些对局的本地数据库记录。`;
  if(shared)summary+=` 其余 ${shared} 场仍在其他库中，确认后只从“${sourceName}”移出。`;
  $('deleteMatchesSummary').textContent=summary;
 }else{
  $('deleteMatchesUniqueOptions').hidden=true;
  $('confirmDeleteMatches').textContent='确认移出';
  $('deleteMatchesSummary').textContent=`选中的 ${ids.length} 场对局都还在其他库中，确认后只会从“${sourceName}”移出，其他库保留，不会删除数据。`;
 }
 $('deleteMatchesDialog').showModal();
}
async function runLibraryMatchOperation(operation,options={}){
 if(libraryManagerState.matchBusy)return false;
 const ids=[...libraryManagerState.matchSelected];if(!ids.length){$('matchActionStatus').textContent='请先勾选对局';return false}
 if(operation==='delete'&&!options.confirmed){openDeleteMatchesDialog();return false}
 const target=$('moveMatchTarget').value,targetName=$('moveMatchTarget').selectedOptions[0]?.textContent||'',sourceName=libraryManagerState.matchLibraryName;
 if(operation!=='delete'&&!target){$('matchActionStatus').textContent='请先选择目标库';return false}
 if(operation!=='delete'){
  const message=operation==='copy'
   ?`复制选中的 ${ids.length} 场对局到“${targetName}”？\n原库和其他库中的同一场对局保留。`
   :`移动选中的 ${ids.length} 场对局到“${targetName}”？\n将从“${sourceName}”移出；其他库中的同一场对局保留。`;
  if(!await libraryConfirmAction({title:operation==='copy'?'复制对局':'移动对局',message,confirmText:operation==='copy'?'确认复制':'确认移动'}))return false;
 }
 if(options.dialogStatus)options.dialogStatus.textContent='正在处理…';
 libraryManagerState.matchBusy=true;updateLibraryMatchControls();$('matchActionStatus').textContent='正在处理…';
 let result=null;
 try{
  if(libraryManagerState.matchLibrary==='__multi__'){
   const wanted=new Set(ids),rows=libraryManagerState.matches.filter(m=>wanted.has(m.matchId));
   const libs=[...(libraryManagerState.matchLibraries||[])];
   let processed=0,deletedUnique=0,movedUnique=0;
   if(operation==='copy'){
    const bySrc=new Map();
    for(const m of rows){
     const mLibs=Array.isArray(m.libraries)?m.libraries:[];
     if(mLibs.includes(target))continue;
     const src=mLibs.find(id=>libs.includes(id))||mLibs[0];
     if(!src)continue;
     if(!bySrc.has(src))bySrc.set(src,[]);
     bySrc.get(src).push(m.matchId);
    }
    for(const [src,mids] of bySrc){
     const r=await api('/api/libraries/match-operation',{library:src,operation:'copy',matchIds:mids,targetLibrary:target,uniqueAction:''});
     processed+=r.processedMatches||0;
    }
   }else if(operation==='move'){
    for(const src of libs){
     if(src===target)continue;
     const mids=rows.filter(m=>(m.libraries||[]).includes(src)).map(m=>m.matchId);
     if(!mids.length)continue;
     const r=await api('/api/libraries/match-operation',{library:src,operation:'move',matchIds:mids,targetLibrary:target,uniqueAction:''});
     processed+=r.processedMatches||0;
    }
   }else{
    const ordered=[...libs.filter(id=>id!=='current'),...libs.filter(id=>id==='current')];
    for(const src of ordered){
     const mids=rows.filter(m=>(m.libraries||[]).includes(src)).map(m=>m.matchId);
     if(!mids.length)continue;
     const act=src==='current'?'delete':(options.uniqueAction||'delete');
     const r=await api('/api/libraries/match-operation',{library:src,operation:'delete',matchIds:mids,targetLibrary:'',uniqueAction:act});
     processed+=r.processedMatches||0;deletedUnique+=r.deletedUniqueMatches||0;movedUnique+=r.movedUniqueMatches||0;
    }
   }
   result={processedMatches:processed,deletedUniqueMatches:deletedUnique,movedUniqueMatches:movedUnique};
  }else{
   result=await api('/api/libraries/match-operation',{library:libraryManagerState.matchLibrary,operation,matchIds:ids,targetLibrary:operation==='delete'?'':target,uniqueAction:options.uniqueAction||''});
  }
  await loadLibraryMatches();
  if(operation==='delete'&&$('deleteMatchesDialog').open)$('deleteMatchesDialog').close();
  try{await reloadAfterLibraryOperation(state.current?.id,adjacentMatch())}catch(error){$('matchActionStatus').textContent='对局已处理，但主列表刷新失败：'+error.message;return true}
  const action=operation==='delete'
   ?(result.deletedUniqueMatches?`已删除 ${result.deletedUniqueMatches} 场对局的本地数据库数据（仅保留对局编号），并从“${sourceName}”移出 ${result.processedMatches} 场`
    :result.movedUniqueMatches?`已将 ${result.movedUniqueMatches} 场对局放入默认库，并从“${sourceName}”移出 ${result.processedMatches} 场`
    :`已从“${sourceName}”移出 ${result.processedMatches} 场对局`)
   :operation==='copy'?`已复制 ${ids.length} 场对局到“${targetName}”`:`已移动 ${ids.length} 场对局到“${targetName}”`;
  $('matchActionStatus').textContent=action;toast(action);
  return true;
 }catch(error){$('matchActionStatus').textContent=error.message;if(options.dialogStatus)options.dialogStatus.textContent=error.message;return false}
 finally{libraryManagerState.matchBusy=false;updateLibraryMatchControls();$('confirmDeleteMatches').disabled=false}
}
$('closeMatchActions').onclick=()=>$('matchActionsDialog').close();
$('libraryMatchList').addEventListener('change',e=>{const id=e.target.dataset.match;if(!id||libraryManagerState.matchBusy)return;e.target.checked?libraryManagerState.matchSelected.add(id):libraryManagerState.matchSelected.delete(id);updateLibraryMatchControls()});
$('batchSelectAll').onclick=()=>{if(libraryManagerState.matchBusy)return;libraryManagerState.matchSelected=new Set(libraryManagerState.matches.map(m=>m.matchId));renderLibraryMatches()};
$('batchClear').onclick=()=>{if(libraryManagerState.matchBusy)return;libraryManagerState.matchSelected.clear();renderLibraryMatches()};
$('moveMatchTarget').onchange=updateLibraryMatchControls;
$('copyMatchButton').onclick=()=>runLibraryMatchOperation('copy');
$('moveMatchButton').onclick=()=>runLibraryMatchOperation('move');
$('deleteMatchButton').onclick=()=>runLibraryMatchOperation('delete');
$('closeDeleteMatches').onclick=()=>$('deleteMatchesDialog').close();
$('deleteMatchesDialog').addEventListener('close',()=>{libraryManagerState.matchDelete=null});
$('confirmDeleteMatches').onclick=async()=>{
 if(libraryManagerState.matchBusy)return;
 const info=libraryManagerState.matchDelete;
 const action=(info?.includesCurrent||!info?.unique)?'delete':deleteMatchesUniqueAction();
 $('confirmDeleteMatches').disabled=true;
 $('deleteMatchesStatus').textContent='正在处理…';
 const ok=await runLibraryMatchOperation('delete',{confirmed:true,uniqueAction:action,dialogStatus:$('deleteMatchesStatus')});
 if(!ok)$('confirmDeleteMatches').disabled=false;
};

function deleteUniqueAction(){return document.querySelector('input[name="deleteUniqueAction"]:checked')?.value||'move'}
function updateDeleteLibraryTarget(){$('deleteLibraryTarget').disabled=deleteUniqueAction()==='delete'||!$('deleteLibraryTarget').options.length}
function openDeleteLibraryDialog(row){
 libraryManagerState.deleteLibrary=row;
 $('deleteLibraryTitle').textContent='删除库 · '+row.name;
 $('deleteLibrarySummary').textContent=`只属于“${row.name}”的对局有 ${Number(row.uniqueMatches||0)} 场。仍在其他库中的对局会保留，只从本库移除标签。`;
 const targets=libraryManagerState.libraries.filter(l=>l.id!==row.id);
 $('deleteLibraryTarget').innerHTML=targets.map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 if(targets.some(l=>l.id==='current'))$('deleteLibraryTarget').value='current';
 document.querySelector('input[name="deleteUniqueAction"][value="move"]').checked=true;
 $('deleteLibraryStatus').textContent='';$('confirmDeleteLibrary').disabled=false;updateDeleteLibraryTarget();$('deleteLibraryDialog').showModal();
}
async function deleteLibraryNow(row,uniqueAction,targetLibrary){
 if(libraryManagerState.busy)return;
 libraryManagerState.busy=true;$('confirmDeleteLibrary').disabled=true;
 const statusEl=$('deleteLibraryDialog').open?$('deleteLibraryStatus'):$('libraryManagerStatus');
 statusEl.textContent='正在删除并备份…';
 try{
  await flush();
  const result=await api('/api/libraries/delete',{library:row.id,name:row.name,uniqueAction:uniqueAction||undefined,targetLibrary:targetLibrary||undefined});
  const remaining=selectedLibraryIds().filter(id=>result.remainingLibraries.includes(id));
  const ids=remaining.length?remaining:[result.remainingLibraries[0]];
  location.href=libraryMode==='all'?'/?library=all':ids.length===1?'/?library='+encodeURIComponent(ids[0]):'/?libraries='+encodeURIComponent(ids.join(','));
 }catch(error){statusEl.textContent=error.message;$('confirmDeleteLibrary').disabled=false}
 finally{libraryManagerState.busy=false}
}
$('closeDeleteLibrary').onclick=()=>{$('deleteLibraryDialog').close();libraryManagerState.deleteLibrary=null};
document.querySelectorAll('input[name="deleteUniqueAction"]').forEach(radio=>radio.addEventListener('change',updateDeleteLibraryTarget));
$('confirmDeleteLibrary').onclick=async()=>{
 const row=libraryManagerState.deleteLibrary;if(!row||libraryManagerState.busy)return;
 const action=deleteUniqueAction(),target=action==='move'?$('deleteLibraryTarget').value:'';
 if(action==='move'&&!target){$('deleteLibraryStatus').textContent='请选择要归入的库';return}
 await deleteLibraryNow(row,action,target);
};

$('libraryChecklist').addEventListener('click',async e=>{
 const manage=e.target.closest('[data-manage-library]');if(manage){if(libraryManagerState.busy)return;libraryManagerState.busy=true;openLibraryMatchManager(manage.dataset.manageLibrary).catch(error=>$('libraryManagerStatus').textContent=error.message).finally(()=>libraryManagerState.busy=false);return}
 const rename=e.target.closest('[data-rename-library]');if(rename){if(libraryManagerState.busy)return;const row=libraryManagerState.libraries.find(r=>r.id===rename.dataset.renameLibrary),name=await libraryPromptRename(row.name);if(name===null||name.trim()===row.name)return;libraryManagerState.busy=true;try{await flush();await api('/api/libraries/rename',{library:row.id,name});await loadLibraryCatalogue();const catalog=libraryManagerState.libraries;for(const option of $('librarySelect').options){const known=catalog.find(l=>l.id===option.value);if(known)option.textContent=known.name}for(const record of state.records){const known=catalog.find(l=>l.id===record.library);if(known)record.libraryName=known.name}recordCache.clear();renderRecord();$('libraryManagerStatus').textContent='库名已更新'}catch(error){$('libraryManagerStatus').textContent=error.message}finally{libraryManagerState.busy=false}return;}
  const button=e.target.closest('[data-delete-library]');if(!button||libraryManagerState.busy)return;
   const row=libraryManagerState.libraries.find(r=>r.id===button.dataset.deleteLibrary);if(!row)return;
   if(Number(row.uniqueMatches||0)>0){openDeleteLibraryDialog(row);return}
   const detail=Number(row.matches)>0?`本库的 ${row.matches} 场对局都仍在其他库中，只会移除本库标签，其他库保留。`:'本库没有对局。';
  if(!await libraryConfirmAction({title:'删除库',message:`删除库“${row.name}”？\n${detail}\n删除前自动备份。`,confirmText:'确认删除',danger:true}))return;
  await deleteLibraryNow(row,null,'');
});
