'use strict';
const importSelectionState={busy:false,reading:false,imported:false,awaitingSteam:false,autoSyncRequested:false,autoImportAfterRead:false,previews:[],matches:new Map(),selected:new Set(),reports:[],parseErrors:[],syncResultText:'',refreshed:false,startError:'',failedChunks:0,session:'',duplicateFiles:0,originalSaveCount:0,syncInitialMatches:0,syncInitialPlayers:0};
const importNativePreviews=new Map();
let importSteamTimer=0;
let importSteamGeneration=0;
const IMPORT_ACTIVE_STATES=new Set(['starting','preparing','waiting-server','waiting-game','waiting-cookie','processing','draining']);

function importNewSession(){
 try{return crypto.randomUUID().replace(/-/g,'');}catch{}
 const parts=[];for(let i=0;i<2;i++)parts.push(Math.floor(Math.random()*0x100000000).toString(16).padStart(8,'0'));
 return parts.join('');
}
function importReleasePreviews(session=importSelectionState.session){
 if(!session)return;
 fetch('/api/import-preview/release',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session})}).catch(()=>{});
}
function importIncludeDeleted(){return !(($('importExcludeDeleted')?.checked)??true);}
function importDataImportable(row){return Boolean(row&&(row.newPeople||row.newVersions||(importIncludeDeleted()&&row.excluded)));}
function importAutoSteamChecked(){return Boolean($('autoImportSteamSync')?.checked);}
function importRowSelectable(row){if(!row)return false;if(!importIncludeDeleted()&&row.excluded&&!row.newPeople&&!row.newVersions)return false;return Boolean(importDataImportable(row)||(importAutoSteamChecked()&&row.needsSteamSync));}
function importSelectAllRows(){importSelectionState.selected=new Set([...importSelectionState.matches.values()].filter(importRowSelectable).map(row=>row.matchId));}
function importSyncOnly(row){return Boolean(row&&!importDataImportable(row)&&row.needsSteamSync);}
function importExpectedNewPeople(row){
 if(!row)return 0;
 const base=Number(row.newPeople||0);
 if(!importIncludeDeleted()||!row.excluded)return base;
 return Math.max(base,(row.players||[]).filter(player=>player.isNew||player.excluded).length);
}
function importIsLocked(){return Boolean(importSelectionState.busy);}
function importPrepareSteamWorker(){
 if(!window.chrome?.webview)return;
 fetch('/api/import-steam-sync/prepare',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',cache:'no-store'}).catch(()=>{});
}
function importModeName(value){return ({normal:'普通',deep:'深夜'})[value]||String(value);}
function importCountName(value){return ({1:'单人',2:'双人',3:'三人'})[Number(value)]||String(value)+'人';}
function importScopeLabel(scope){
 const modes=(scope?.modes||[]).map(importModeName),counts=(scope?.playerCounts||[]).map(importCountName);
 return modes.length&&counts.length?`当前范围：${modes.join('、')} · ${counts.join('、')}`:'';
}
function steamSyncSessionLabel(worker,ready,failed){
 if(failed)return ready?'游戏会话：已就绪':'游戏会话：未取得';
 if(ready)return '游戏会话：已就绪';
 const state=String(worker?.state||''),error=String(worker?.lastError||'');
 if(state==='waiting-game'||error.includes('等待游戏运行'))return '游戏会话：等待游戏运行';
 if(state==='waiting-cookie'||error.includes('等待游戏发出'))return '游戏会话：等待游戏请求';
 return '游戏会话：正在获取';
}
function steamSyncProgressDetail(initialMatches,initialPlayers,pendingMatches,pendingPlayers,worker,{ready=false,failed=false,done=false}={}){
 const live=worker?.liveProgress||{};
 const total=Math.max(0,Number(initialMatches)||0)||Math.max(0,Number(live.jobInitialMatches)||0);
 const players=Math.max(0,Number(initialPlayers)||0)||Math.max(0,Number(live.jobInitialPlayers)||0);
 const left=Math.max(0,Number(pendingMatches)||0);
 if(total>0){
  if(done)return `本次处理：${total} / ${total} 场`;
  const processed=Math.max(0,Math.min(total,total-left));
  if(ready||failed)return `已处理：${processed} / ${total} 场（剩余 ${left} 场）`;
  return `待补全：${total} 场${players>0?` · ${players} 名队友`:''}`;
 }
 if(left>0)return `待补全：${left} 场${Math.max(0,Number(pendingPlayers)||0)>0?` · ${Number(pendingPlayers)} 名队友`:''}`;
 return '';
}
function importUpdateScope(){
 const node=$('importCurrentScope');if(!node)return;
 const text=importScopeLabel(state.importScope);
 node.textContent=text;node.hidden=!text;
}
function importSetSummary(text,stateName=''){
 const node=$('importSelectionSummary');if(!node)return;
 node.textContent=text;
 if(stateName)node.dataset.state=stateName;
 else delete node.dataset.state;
}
function importCompletedSummary(){
 const totals=importSelectionState.reports.reduce((acc,r)=>({
  addedMatches:acc.addedMatches+Number(r?.addedMatches||0),
  addedPeople:acc.addedPeople+Number(r?.addedPeople||0),
  loadoutUpdates:acc.loadoutUpdates+Number(r?.loadoutUpdates||0)
 }),{addedMatches:0,addedPeople:0,loadoutUpdates:0});
 const target=state.importTargetName||'当前库';
 const detail=[];
 if(totals.addedMatches||totals.addedPeople)detail.push(`新增 ${totals.addedMatches} 场／${totals.addedPeople} 人`);
 if(totals.loadoutUpdates)detail.push(`补充 ${totals.loadoutUpdates} 人配装版本`);
 const detailText=detail.length?`（${detail.join('，')}）`:`（本次已处理 ${importSelectionState.selected.size} 场）`;
 if(importSelectionState.failedChunks){
  return {state:'warn',text:`导入已完成，但有 ${importSelectionState.failedChunks} 个批次失败${detailText}；详细记录可在“导入历史”查看。`};
 }
 if(importSelectionState.awaitingSteam){
  return {state:'progress',text:`对局已导入到：${target}${detailText}，正在补全队友 SteamID（请保持游戏联机在线）…`};
 }
 return {state:'done',text:`✓ 导入成功！已导入到：${target}${detailText}；详细记录可在“导入历史”查看。`};
}
function importUpdateSummary(){
 if(importSelectionState.imported){
  const done=importCompletedSummary();
  importSetSummary(done.text,done.state);
  return;
 }
 if(importSelectionState.busy&&!importSelectionState.previews.length)return;
 const parts=[];
 if(state.importTargetName)parts.push('导入到：'+state.importTargetName);
  if(importSelectionState.previews.length)parts.push(`实际需读取 ${importSelectionState.previews.length} 个；共 ${importSelectionState.matches.size} 场`);
 else if(importSelectionState.duplicateFiles)parts.push(`已跳过 ${importSelectionState.duplicateFiles} 个内容完全相同的存档`);
 else parts.push('尚未读取存档');
 if(importSelectionState.parseErrors.length)parts.push(`${importSelectionState.parseErrors.length} 份存档读取失败`);
 importSetSummary(parts.join('；'));
}
function importUpdateStatusCounts(){
 const node=$('importSelectionStatus');
 if(!importSelectionState.previews.length){if(node)node.textContent='';return;}
 const sum=importSelectionState.previews.reduce((total,preview)=>{const r=preview.report||{};return {notDeep:total.notDeep+Number(r.notDeep||0),notThreePlayers:total.notThreePlayers+Number(r.notThreePlayers||0)}},{notDeep:0,notThreePlayers:0});
 const valid=new Set(importSelectionState.matches.keys()),invalid=new Set();let unknownInvalid=0;
 for(const preview of importSelectionState.previews){
  const report=preview.report||{};
  if(Array.isArray(report.invalidIds))for(const id of report.invalidIds){if(!valid.has(id))invalid.add(id);}
  else unknownInvalid+=Number(report.skippedInvalid||0);
 }
 if(node)node.textContent=`模式不符合 ${sum.notDeep} 场；人数不符合 ${sum.notThreePlayers} 场；无效 ${invalid.size+unknownInvalid} 场。`;
}
function importUpdateSelectionCount(){
 const selected=[...importSelectionState.matches.values()].filter(row=>importSelectionState.selected.has(row.matchId));
 const syncOnly=selected.filter(importSyncOnly).length;
 const node=$('importSelectionCount');
 const newPeople=selected.reduce((sum,row)=>sum+importExpectedNewPeople(row),0),newVersions=selected.reduce((sum,row)=>sum+(row.newVersions||0),0);
 if(node)node.textContent=`已选 ${selected.length} 场，预计新增 ${newPeople} 条人员记录${newVersions?`，补充 ${newVersions} 人的配装版本`:''}${syncOnly?`；其中 ${syncOnly} 场仅补 SteamID`:''}`;
 const confirm=$('confirmSelectedImport');
  if(confirm)confirm.disabled=importIsLocked()||importSelectionState.imported||!selected.length;
}
function importUpdateGuide(){
 const hasActivity=Boolean(importSelectionState.previews.length||importSelectionState.busy||importSelectionState.imported);
 const guide=$('importEmptyGuide');if(guide)guide.hidden=hasActivity;
 const bar=$('importActionBar');if(bar)bar.hidden=!hasActivity;
}
function importUpdateControls(){
 const locked=importIsLocked(),disabled=locked||importSelectionState.imported;
 const optionsLocked=(locked&&!importSelectionState.reading)||importSelectionState.imported;
 const finish=$('finishImportSelection'),closeAllowed=!locked||importSelectionState.imported;
 if(finish){finish.disabled=!closeAllowed;finish.title=closeAllowed?(locked&&importSelectionState.imported?'导入已完成；自动补全仍在后台继续，关闭后可在导入存档中查看进度':''):'正在导入或补全 SteamID，完成后才能关闭';}
 const menu=$('addMoreSavesMenu');
 if(menu){menu.hidden=disabled;if(disabled)menu.open=false;}
 const auto=$('autoImportSteamSync');if(auto)auto.disabled=optionsLocked;
 const excludeDeleted=$('importExcludeDeleted');if(excludeDeleted)excludeDeleted.disabled=optionsLocked;
 const autoRead=$('autoImportAfterRead'),autoReadOption=$('autoImportAfterReadOption');
 if(autoReadOption)autoReadOption.hidden=!importSelectionState.reading;
 if(autoRead){autoRead.disabled=!importSelectionState.reading||importSelectionState.imported;autoRead.checked=Boolean(importSelectionState.autoImportAfterRead);}
 for(const id of ['selectAllImportMatches','clearImportMatches'])if($(id))$(id).disabled=disabled;
 for(const id of ['addMoreSavesFiles','addMoreSavesFolder','importPickFiles','importPickFolder'])if($(id))$(id).disabled=disabled;
 importUpdateGuide();
 const confirm=$('confirmSelectedImport');if(confirm)confirm.disabled=disabled||!importSelectionState.selected.size;
 for(const input of $('importMatchChecklist')?.querySelectorAll('input[type=checkbox]')||[]){
  const row=importSelectionState.matches.get(input.dataset.match);
  input.disabled=disabled||!row||!importRowSelectable(row);
  input.checked=Boolean(row&&importSelectionState.selected.has(row.matchId));
 }
 importUpdateGuide();
}
function importClearSteamPoll(){
 clearTimeout(importSteamTimer);importSteamTimer=0;importSteamGeneration++;
}
function importResetSession(){
 importClearSteamPoll();
 importSelectionState.busy=false;importSelectionState.reading=false;importSelectionState.imported=false;importSelectionState.awaitingSteam=false;
 importSelectionState.autoSyncRequested=false;importSelectionState.previews=[];importSelectionState.matches=new Map();
 importSelectionState.selected=new Set();importSelectionState.reports=[];importSelectionState.parseErrors=[];
  importSelectionState.syncResultText='';importSelectionState.refreshed=false;importSelectionState.startError='';importSelectionState.failedChunks=0;
  importSelectionState.syncInitialMatches=0;importSelectionState.syncInitialPlayers=0;
 importSelectionState.autoImportAfterRead=false;
 if($('autoImportAfterRead'))$('autoImportAfterRead').checked=false;
 if($('importExcludeDeleted'))$('importExcludeDeleted').checked=true;
 importSelectionState.session=importNewSession();importSelectionState.duplicateFiles=0;importSelectionState.originalSaveCount=0;
 if($('importMatchChecklist'))$('importMatchChecklist').innerHTML='';
 if($('importSelectionCount'))$('importSelectionCount').textContent='';
 if($('importSelectionStatus'))$('importSelectionStatus').textContent='';
 if($('importSteamProgress'))$('importSteamProgress').hidden=true;
 if($('importSteamRetry'))$('importSteamRetry').hidden=true;
 const menu=$('addMoreSavesMenu');if(menu)menu.open=false;
 const emptyMenu=$('importEmptyMenu');if(emptyMenu)emptyMenu.open=false;
 importUpdateGuide();
 importUpdateScope();importUpdateSummary();importUpdateStatusCounts();importUpdateControls();
}
async function importEnsureContext(){
 if(!state.importTarget||!state.importTargetName||!state.importScope){
  const config=await api('/api/import-config');
  if(!state.importTarget){
   const selected=typeof selectedLibraryIds==='function'?selectedLibraryIds():[];
   state.importTarget=selected.length?selected[0]:config.targetLibrary;
  }
  if(!state.importTargetName)state.importTargetName=(config.libraries||[]).find(item=>item.id===state.importTarget)?.name||config.targetLibraryName;
  if(!state.importScope)state.importScope=config.scope;
 }
 importUpdateScope();return state.importTarget;
}
async function importOpenSelection(){
 if(importIsLocked()){toast('正在导入，请稍候');return;}
 try{await importEnsureContext();}catch(error){toast(error.message);return;}
 importResetSession();
 if(!$('importSelectionDialog').open)$('importSelectionDialog').showModal();
 importPrepareSteamWorker();
}
window.importOpenSelection=importOpenSelection;
function importMergePreviews(){
 const previous=importSelectionState.matches,previousSelected=importSelectionState.selected;
 const merged=new Map();
 for(const preview of importSelectionState.previews){
  for(const match of preview.matches||[]){
   let row=merged.get(match.matchId);
   if(!row){
    row={...match,_sources:new Set(),_playerMap:new Map(),_sourceNeedsSync:false,_sourceMissing:0,_sourceExcluded:false};
    merged.set(match.matchId,row);
   }
   row._sources.add(preview.token);
   if(match.status==='此前已排除')row._sourceExcluded=true;
   if(match.needsSteamSync)row._sourceNeedsSync=true;
   row._sourceMissing=Math.max(row._sourceMissing,Number(match.missingSteamIds||0));
   for(const player of match.players||[]){
    const key=player.id??`${match.matchId}:${player.name}:${player.role}:${player.identity}`;
    let current=row._playerMap.get(key);
    if(!current){current={...player};row._playerMap.set(key,current);}
    else{current.isNew=Boolean(current.isNew||player.isNew);current.isNewVersion=Boolean(current.isNewVersion||player.isNewVersion);current.excluded=Boolean(current.excluded||player.excluded);}
   }
  }
 }
 for(const row of merged.values()){
  row.players=[...row._playerMap.values()];
  row.newPeople=row.players.filter(player=>player.isNew).length;
  row.newVersions=row.players.filter(player=>player.isNewVersion).length;
  row.excluded=Boolean(row._sourceExcluded||row.players.some(player=>player.excluded));
  row.needsSteamSync=!(row.newPeople||row.newVersions)&&row._sourceNeedsSync;
  row.missingSteamIds=row._sourceMissing;
  row.status=row.newPeople?'可导入':row.newVersions?'可补充配装版本':row.excluded?'此前已排除':'库中已存在';
  delete row._playerMap;
 }
 const rows=[...merged.values()].sort((a,b)=>String(b.date||'').localeCompare(String(a.date||''))||String(b.matchId||'').localeCompare(String(a.matchId||'')));
 const selected=new Set();
 for(const row of rows){
  const prev=previous.get(row.matchId),selectable=importRowSelectable(row);
  if(!selectable)continue;
  if(!prev||!importRowSelectable(prev)||previousSelected.has(row.matchId))selected.add(row.matchId);
 }
 importSelectionState.matches=new Map(rows.map(row=>[row.matchId,row]));
 importSelectionState.selected=selected;
}
function importRenderMatches(){
 const rows=[...importSelectionState.matches.values()];
 if(!rows.length){
  $('importMatchChecklist').innerHTML=importSelectionState.busy?'<p class="hint">正在读取存档…</p>':'<p class="hint">当前没有符合当前模式／人数范围的对局。</p>';
  importUpdateSelectionCount();importUpdateControls();return;
 }
 $('importMatchChecklist').innerHTML=rows.map(row=>{
  const selectable=importRowSelectable(row);
  const status=row.status==='此前已排除'&&importIncludeDeleted()?'可重新导入':row.status;
  const newPeople=importExpectedNewPeople(row);
   return `<label class="import-match-row ${selectable?'':'disabled'}"><input type="checkbox" data-match="${esc(row.matchId)}" ${selectable?'':'disabled'} ${importSelectionState.selected.has(row.matchId)?'checked':''}><span><strong>${esc(row.date)} · ${esc(row.boss)} · ${esc(row.modeName||'深夜')}${row.depth?' '+esc(row.depth):''} · ${esc(row.playerCount||row.players.length)}人 · ${row.minutes<12?'中断':row.win?'胜':'败'}</strong><small>${row.players.map(player=>esc(player.identity+' '+player.name+'（'+player.role+'）')).join(' ／ ')}</small><small>${esc(status)}${newPeople?' · 新增 '+newPeople+' 条人员记录':''}${row.newVersions?' · 补充 '+row.newVersions+' 人的配装版本':''}${row.needsSteamSync?' · 缺 '+Number(row.missingSteamIds||0)+' 名队友 SteamID':''}</small></span></label>`;
 }).join('');
 importUpdateSelectionCount();importUpdateControls();
}
function importChooseFiles(){
 if(window.chrome?.webview)window.chrome.webview.postMessage({action:'chooseSaves'});
 else $('saveFiles').click();
}
function importChooseFolder(){
 if(window.chrome?.webview)window.chrome.webview.postMessage({action:'chooseSavesFolder'});
 else $('saveFolderFiles').click();
}
window.importChooseFiles=importChooseFiles;
window.importChooseFolder=importChooseFolder;

function previewNativeSave(token,target){
 return new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{importNativePreviews.delete(token);reject(Error('预览超时，请重新选择存档'));},190000);
  importNativePreviews.set(token,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:error=>{clearTimeout(timer);reject(error);}});
  window.chrome.webview.postMessage({action:'previewSave',token,target,session:importSelectionState.session});
 });
}
async function previewBrowserSave(file,target){
 const headers={'Content-Type':'application/octet-stream','X-Save-Name':encodeURIComponent(file.name),'X-Save-Path':encodeURIComponent(file.webkitRelativePath||file.name),'X-Target-Library':target};
 if(importSelectionState.session)headers['X-Import-Session']=importSelectionState.session;
 const response=await fetch('/api/import-preview',{method:'POST',headers,body:file});
 let preview;try{preview=await response.json();}catch{throw Error('本地服务暂未响应');}
 if(!response.ok)throw Error(preview.error||'预览失败');
 return preview;
}
function importPreviewFile(file,target){return file.nativeToken?previewNativeSave(file.nativeToken,target):previewBrowserSave(file,target);}

function steamSyncRenderFailures(id,items,total=0){
 const node=$(id);if(!node)return;
 const list=Array.isArray(items)?items.filter(x=>x&&typeof x==='object'):[];
 if(!list.length){node.hidden=true;node.innerHTML='';return;}
 const shown=list.length,all=Math.max(shown,Number(total)||0);
 const head=`失败对局（共 ${all} 场${all>shown?`，当前显示前 ${shown} 场`:''}）`;
 const rows=list.map(item=>{
  const parts=[];
  if(item.date)parts.push(String(item.date).slice(0,19));
  if(item.boss)parts.push(String(item.boss));
  if(item.mode!==undefined&&item.mode!==null){
   const modeText=Number(item.mode)===2?('深夜'+(Number(item.depth)>0?' '+item.depth:'')):'普通';
   parts.push(modeText);
  }
  const title=parts.length?parts.join(' · '):String(item.matchId||'未知对局');
  const reason=String(item.reason||'查询失败');
  return `<li><strong>${esc(title)}</strong><span>${esc(reason)}</span></li>`;
 }).join('');
 node.innerHTML=`<details open><summary>${esc(head)}</summary><ul class="import-steam-failure-list">${rows}</ul></details>`;
 node.hidden=false;
}
function importSetProgress(session,phase,detail='',stateName='active',failures=null,failureTotal=0){
 const box=$('importSteamProgress');if(!box)return;
 box.hidden=false;box.dataset.state=stateName;
 $('importSessionPhase').textContent=session||'';$('importSessionPhase').hidden=!session;
 $('importSteamPhase').textContent=phase||'';
 $('importSteamDetail').textContent=detail||'';
 const stop=$('importSteamStop');if(stop){stop.hidden=stateName!=='active';stop.disabled=false;}
 steamSyncRenderFailures('importSteamFailures',failures,failureTotal);
}
function importHideProgress(){const box=$('importSteamProgress');if(box)box.hidden=true;const retry=$('importSteamRetry');if(retry)retry.hidden=true;const stop=$('importSteamStop');if(stop)stop.hidden=true;steamSyncRenderFailures('importSteamFailures',[]);}
function importShowCompleted(detail='',session=''){
 importSetProgress(session,'SteamID 补全：已全部完成',detail,'done');
 const retry=$('importSteamRetry');if(retry)retry.hidden=true;
 importSelectionState.syncResultText='SteamID 补全：已全部完成';
}
async function importRefreshMain(){
 if(importSelectionState.refreshed)return;
 for(let attempt=0;attempt<3;attempt++){
  try{await reviewerNavigate(location.href,true,true);importSelectionState.refreshed=true;return;}
  catch(error){if(attempt===2){toast('导入完成，但自动刷新失败：'+error.message);return;}await new Promise(resolve=>setTimeout(resolve,300));}
 }
}
async function importFinishWork(){
 if(!importSelectionState.busy)return;
 clearTimeout(importSteamTimer);importSteamTimer=0;importSteamGeneration++;
 importSelectionState.awaitingSteam=false;
 await importRefreshMain();
 importSelectionState.busy=false;
 importUpdateSummary();
 importUpdateControls();
}
async function importAfterCommits(){
 const auto=importSelectionState.autoSyncRequested;
 if(!auto){importHideProgress();await importFinishWork();return;}
 if(!importSelectionState.awaitingSteam){
  if(importSelectionState.startError||importSelectionState.failedChunks){
   importSetProgress('','SteamID 补全：未全部完成',importSelectionState.startError||'部分导入请求失败，未启动 SteamID 补全；失败批次的对局可能已录入但缺少 SteamID，请重新导入同一批存档补齐。','error');
   importSelectionState.syncResultText='SteamID 补全：未全部完成';
   await importFinishWork();return;
  }
  importShowCompleted('本次所选对局无需补全。');
  await importFinishWork();return;
 }
 importStartSteamMonitor();
}
function importStartSteamMonitor(){
 clearTimeout(importSteamTimer);importSteamTimer=0;
 const generation=++importSteamGeneration;
 const initial=importSelectionState.syncInitialMatches,players=importSelectionState.syncInitialPlayers;
 importSetProgress('游戏会话：正在获取','SteamID 补全：正在进行中',steamSyncProgressDetail(initial,players,initial,players,{}, {ready:false}));
 importPollSteam(generation);
}
async function importPollSteam(generation){
 if(generation!==importSteamGeneration)return;
 try{
  const response=await fetch('/api/import-steam-sync/status',{cache:'no-store'});
  if(!response.ok)throw Error('状态读取失败');
  const data=await response.json();
  if(generation!==importSteamGeneration)return;
   const worker=data.worker||{},pending=Number(data.pendingJobs||0),pendingMatches=Number(data.pendingMatches??data.pendingJobs??0),pendingPlayers=Number(data.pendingPlayers||0),active=IMPORT_ACTIVE_STATES.has(worker.state||'');
  const retry=$('importSteamRetry'),startFailed=!worker.state&&Boolean(importSelectionState.startError),failed=worker.state==='error'||worker.state==='stopped'||startFailed,ready=Boolean(worker.cookieReady),idleFailed=!active&&pending===0&&Boolean(worker.lastError);
  const initial=importSelectionState.syncInitialMatches,players=importSelectionState.syncInitialPlayers;
  if(failed||idleFailed){
   const progress=steamSyncProgressDetail(initial,players,pendingMatches,pendingPlayers,worker,{ready,failed:true});
   const error=worker.lastError||worker.error||importSelectionState.startError||'自动补全后台已停止。';
   importSetProgress(steamSyncSessionLabel(worker,ready,true),'SteamID 补全：未全部完成',[progress,error].filter(Boolean).join('；'),'error',worker.failedMatches,worker.failedTotal);
   importSelectionState.syncResultText='SteamID 补全：未全部完成';
   if(retry){retry.hidden=pending<=0;retry.disabled=true;}
   await importFinishWork();
   if(retry)retry.disabled=false;
   return;
  }
  if(active||pending>0){
   const session=steamSyncSessionLabel(worker,ready,false);
   const phase='SteamID 补全：正在进行中';
   const detail=steamSyncProgressDetail(initial,players,pendingMatches,pendingPlayers,worker,{ready})||(ready?'正在查询缺失的队友 SteamID。':'');
   importSetProgress(session,phase,detail,failed?'error':'active');
   if(retry){retry.hidden=!failed;retry.disabled=false;}
   importSteamTimer=setTimeout(()=>importPollSteam(generation),1000);
   return;
  }
  if(retry)retry.hidden=true;
  if(importSelectionState.failedChunks){
   const progress=steamSyncProgressDetail(initial,players,0,0,worker,{ready,failed:true});
   importSetProgress(steamSyncSessionLabel(worker,ready,false),'SteamID 补全：未全部完成',[progress,'部分导入请求失败；失败批次的对局可能已录入但缺少 SteamID，请重新导入同一批存档补齐。'].filter(Boolean).join('；'),'error');
   importSelectionState.syncResultText='SteamID 补全：未全部完成';
  }else{
   const detail=steamSyncProgressDetail(initial,players,0,0,worker,{ready,done:true});
   importShowCompleted(detail,steamSyncSessionLabel(worker,ready,false));
  }
  await importFinishWork();
 }catch(error){
  if(generation!==importSteamGeneration)return;
  const initial=importSelectionState.syncInitialMatches,players=importSelectionState.syncInitialPlayers;
  const progress=steamSyncProgressDetail(initial,players,initial,players,{}, {ready:false});
  importSetProgress('游戏会话：正在获取','SteamID 补全：正在进行中',[progress,'状态读取失败：'+error.message].filter(Boolean).join('；'),'active');
  importSteamTimer=setTimeout(()=>importPollSteam(generation),1500);
 }
}
async function importSelectedMatches(){
 if(importIsLocked()||importSelectionState.imported||!importSelectionState.selected.size)return;
 const auto=importAutoSteamChecked(),selected=new Set(importSelectionState.selected);
  importSelectionState.busy=true;importSelectionState.autoSyncRequested=auto;importSelectionState.reports=[];importSelectionState.refreshed=false;importSelectionState.startError='';importSelectionState.failedChunks=0;
 importUpdateControls();
 let anyQueued=false;
 try{
  const totalSources=importSelectionState.previews.length;let sourceIndex=0;
  for(const preview of importSelectionState.previews){
   const ids=(preview.matches||[]).map(match=>match.matchId).filter(matchId=>selected.has(matchId));
   if(!ids.length)continue;
   sourceIndex++;
   const origSaves=Math.max(importSelectionState.originalSaveCount||0,totalSources);
   importSetSummary(`${origSaves} 个存档实际需读取 ${totalSources} 个；正在导入（${sourceIndex}/${totalSources}）…`);
   for(let start=0;start<ids.length;start+=100){
    const chunk=ids.slice(start,start+100);
    const payload={token:preview.token,matchIds:chunk,includeDeleted:importIncludeDeleted()};
    try{
     const report=await api('/api/import-selection',payload);importSelectionState.reports.push(report);
    }catch(error){
     importSelectionState.failedChunks++;
     importSelectionState.reports.push({filename:preview.filename||'存档',targetLibrary:state.importTarget,targetLibraryName:state.importTargetName,issues:[{slot:'—',reason:error.message}]});
     toast('导入对局失败：'+error.message);
    }
   }
  }
  importUpdateSummary();
  if(auto&&selected.size){
   importSetSummary('导入完成，正在准备 SteamID 补全…');
   try{
    const syncResult=await api('/api/import-selection/sync',{session:importSelectionState.session,matchIds:[...selected]});
    const sync=syncResult?.steamSync||{};
    if(sync.queued){
     anyQueued=true;
     importSelectionState.syncInitialMatches=Number(sync.pendingMatches||0);
     importSelectionState.syncInitialPlayers=Number(sync.pendingPlayers||0);
     if(sync.error)importSelectionState.startError=sync.error;
     if(sync.worker?.state==='error')importSelectionState.startError=sync.worker.error||sync.worker.message||'自动补全启动失败';
    }else if(sync.error)importSelectionState.startError=sync.error;
   }catch(error){importSelectionState.startError=error.message;}
   importUpdateSummary();
  }
  importReleasePreviews();
  importSelectionState.imported=true;importSelectionState.awaitingSteam=Boolean(auto&&anyQueued);
  importUpdateSummary();
  await importAfterCommits();
 }catch(error){
  toast('导入对局失败：'+error.message);
  importSelectionState.awaitingSteam=false;await importFinishWork();
 }
}
async function importRetrySteam(){
 const button=$('importSteamRetry');if(!button||button.disabled)return;
 button.disabled=true;
 try{
  const data=await api('/api/import-steam-sync/retry',{});
  if(data.requested===false){button.hidden=true;button.disabled=false;return;}
  const worker=data.worker||{};
  importSelectionState.busy=true;importSelectionState.awaitingSteam=true;importSelectionState.refreshed=false;
  importSelectionState.startError=worker.state==='error'?(worker.error||worker.message||'自动补全启动失败'):'';
  importSelectionState.syncResultText='';
  button.hidden=true;
  importUpdateControls();
  importStartSteamMonitor();
 }catch(error){button.disabled=false;toast('重试自动补全失败：'+error.message);}
}

function importFinishSession(){
 if(importIsLocked()&&!importSelectionState.imported)return;
 const imported=importSelectionState.imported,refreshed=importSelectionState.refreshed,session=importSelectionState.session;
 importClearSteamPoll();
 $('importSelectionDialog').close();
 importResetSession();
 importReleasePreviews(session);
 if(imported&&!refreshed)reviewerNavigate(location.href,true,true).catch(error=>toast('导入完成，但自动刷新失败：'+error.message));
}

async function importSaveFiles(files,coverStats=null){
 if(!Array.isArray(files)||!files.length)return;
 if(importIsLocked()){toast('正在读取存档，请稍候');return;}
 if(importSelectionState.imported){toast('本轮导入已结束，请关闭后重新打开');return;}
 const starting=!$('importSelectionDialog').open;
 try{await importEnsureContext();}catch(error){toast(error.message);return;}
 if(starting){importResetSession();$('importSelectionDialog').showModal();importPrepareSteamWorker();}
 if(!importSelectionState.session)importSelectionState.session=importNewSession();
 const batchTotal=Number(coverStats?.total||files.length);
 importSelectionState.originalSaveCount+=batchTotal;
 files=[...files].sort((a,b)=>(Number(b.lastModified)||0)-(Number(a.lastModified)||0));
 importSelectionState.busy=true;importSelectionState.reading=true;importSelectionState.autoSyncRequested=importAutoSteamChecked();
 importUpdateControls();importRenderMatches();
 const total=files.length;
 for(let index=0;index<total;index++){
  importSetSummary(`已识别 ${batchTotal} 个存档，实际需读取 ${total} 个；正在读取 ${index+1}/${total}…`);
  try{
   const preview=await importPreviewFile(files[index],state.importTarget);
   if(preview?.duplicate){importSelectionState.duplicateFiles++;continue;}
   if(!preview?.token)throw Error('存档预览没有返回有效结果');
   importSelectionState.previews.push(preview);
   if(preview.targetLibraryName)state.importTargetName=preview.targetLibraryName;
  }catch(error){
   const name=files[index]?.name||'存档';
   importSelectionState.parseErrors.push({name,message:error.message});
   toast(name+' 读取失败：'+error.message);
  }
 }
 const autoRun=importSelectionState.autoImportAfterRead;
 importSelectionState.busy=false;importSelectionState.reading=false;importSelectionState.autoImportAfterRead=false;
 importMergePreviews();importRenderMatches();importUpdateSummary();importUpdateStatusCounts();importUpdateScope();importUpdateControls();
 if(autoRun){
  importSelectAllRows();importRenderMatches();importUpdateSelectionCount();importUpdateControls();
  if(importSelectionState.selected.size){await importSelectedMatches();return;}
  toast('当前范围内没有可导入的对局');
 }
}

$('importSelectionDialog').addEventListener('cancel',event=>{event.preventDefault();if(!importIsLocked()||importSelectionState.imported)importFinishSession();});
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&$('importSelectionDialog')?.open&&importIsLocked()&&!importSelectionState.imported){event.preventDefault();event.stopImmediatePropagation();}
},true);
$('finishImportSelection').onclick=importFinishSession;
$('selectAllImportMatches').onclick=()=>{if(importIsLocked()||importSelectionState.imported)return;importSelectAllRows();importRenderMatches();};
$('autoImportAfterRead').addEventListener('change',event=>{
 if(!importSelectionState.reading||importSelectionState.imported)return;
 importSelectionState.autoImportAfterRead=Boolean(event.target.checked);
});
$('clearImportMatches').onclick=()=>{if(importIsLocked()||importSelectionState.imported)return;importSelectionState.selected.clear();importRenderMatches();};
$('importMatchChecklist').addEventListener('change',event=>{
 const input=event.target.closest('input[data-match]');if(!input||importIsLocked()||importSelectionState.imported)return;
 if(input.checked)importSelectionState.selected.add(input.dataset.match);else importSelectionState.selected.delete(input.dataset.match);
 importUpdateSelectionCount();importUpdateControls();
});
$('autoImportSteamSync').addEventListener('change',()=>{
 if((importIsLocked()&&!importSelectionState.reading)||importSelectionState.imported)return;
 const auto=importAutoSteamChecked();
 for(const row of importSelectionState.matches.values()){
  if(!importRowSelectable(row))importSelectionState.selected.delete(row.matchId);
  else if(auto&&row.needsSteamSync)importSelectionState.selected.add(row.matchId);
 }
 if(!importSelectionState.reading)importRenderMatches();
});
$('importExcludeDeleted').addEventListener('change',()=>{
 if((importIsLocked()&&!importSelectionState.reading)||importSelectionState.imported)return;
 for(const row of importSelectionState.matches.values()){
  if(!importRowSelectable(row))importSelectionState.selected.delete(row.matchId);
 }
 if(!importSelectionState.reading)importRenderMatches();
});
async function importStopSteam(){
 const stop=$('importSteamStop');if(stop)stop.disabled=true;
 clearTimeout(importSteamTimer);importSteamTimer=0;importSteamGeneration++;
 try{await api('/api/import-steam-sync/stop',{});}catch(_){}
 importSetProgress('','SteamID 补全：已手动停止','已导入的对局和已补全的 SteamID 均已保留；后续可在“导入存档 → 自动补全SteamID”继续补全。','done');
 importSelectionState.syncResultText='SteamID 补全：已手动停止';
 await importFinishWork();
}
$('confirmSelectedImport').onclick=()=>importSelectedMatches();
$('importSteamRetry').onclick=importRetrySteam;
if($('importSteamStop'))$('importSteamStop').onclick=importStopSteam;
for(const id of ['addMoreSavesFiles','addMoreSavesFolder','importPickFiles','importPickFolder']){
 const button=$(id);if(!button)continue;
 button.onclick=()=>{for(const mid of ['addMoreSavesMenu','importEmptyMenu']){const m=$(mid);if(m)m.open=false;}((id==='addMoreSavesFiles'||id==='importPickFiles')?importChooseFiles:importChooseFolder)();};
}

const syncAutoState={timer:0,generation:0,busy:false,initialMatches:0,initialPlayers:0};
function syncAutoStopPolling(){clearTimeout(syncAutoState.timer);syncAutoState.timer=0;syncAutoState.generation++;}
function syncAutoSetControls(running){
 const auto=$('autoSteamSyncAll'),semi=$('openSteamSync');
 if(auto)auto.disabled=running;
 if(semi)semi.disabled=running;
}
function syncAutoHideProgress(){const box=$('syncAutoProgress');if(box)box.hidden=true;const stop=$('syncAutoStop');if(stop)stop.hidden=true;steamSyncRenderFailures('syncAutoFailures',[]);}
function syncAutoSetProgress(session,phase,detail,stateName='active',failures=null,failureTotal=0){
 const box=$('syncAutoProgress');if(!box)return;
 box.hidden=false;box.dataset.state=stateName;
 $('syncAutoSession').textContent=session||'';$('syncAutoSession').hidden=!session;
 $('syncAutoPhase').textContent=phase||'';
 $('syncAutoDetail').textContent=detail||'';
 const stop=$('syncAutoStop');if(stop){stop.hidden=stateName!=='active';stop.disabled=false;}
 steamSyncRenderFailures('syncAutoFailures',failures,failureTotal);
}
if($('syncAutoStop'))$('syncAutoStop').onclick=async()=>{
 const stop=$('syncAutoStop');if(stop)stop.disabled=true;
 syncAutoStopPolling();
 try{await api('/api/import-steam-sync/stop',{});}catch(_){}
 syncAutoSetProgress('','SteamID 补全：已手动停止','已补全的 SteamID 均已保留；可随时再次点击“自动补全SteamID”继续。','done');
 syncAutoState.busy=false;syncAutoSetControls(false);
 reviewerNavigate(location.href,true,true).catch(()=>{});
};
function syncAutoInitialFromResponse(result){
 if(!result?.queued)return;
 syncAutoState.initialMatches=Number(result.pendingMatches||0);
 syncAutoState.initialPlayers=Number(result.pendingPlayers||0);
}
function syncAutoApplyStart(result){
 const worker=result?.worker||{},ready=Boolean(worker.cookieReady),initial=syncAutoState.initialMatches,players=syncAutoState.initialPlayers;
 const detail=steamSyncProgressDetail(initial,players,initial,players,worker,{ready})||'';
 syncAutoSetProgress(steamSyncSessionLabel(worker,ready,false),'SteamID 补全：正在进行中',detail);
}
async function syncAutoPoll(generation){
 if(generation!==syncAutoState.generation)return;
 if(!$('syncDialog')?.open){syncAutoState.timer=0;return;}
 try{
  const response=await fetch('/api/import-steam-sync/status',{cache:'no-store'});
  if(!response.ok)throw Error('状态读取失败');
  const data=await response.json();
  if(generation!==syncAutoState.generation)return;
  const worker=data.worker||{},pending=Number(data.pendingJobs||0),pendingMatches=Number(data.pendingMatches??data.pendingJobs??0),pendingPlayers=Number(data.pendingPlayers||0);
  const active=IMPORT_ACTIVE_STATES.has(worker.state||''),ready=Boolean(worker.cookieReady),failed=worker.state==='error'||worker.state==='stopped',idleFailed=!active&&pending===0&&Boolean(worker.lastError);
  const initial=syncAutoState.initialMatches,players=syncAutoState.initialPlayers;
  if(failed||idleFailed){
   const progress=steamSyncProgressDetail(initial,players,pendingMatches,pendingPlayers,worker,{ready,failed:true});
   const error=worker.lastError||worker.error||'自动补全后台已停止。';
   syncAutoSetProgress(steamSyncSessionLabel(worker,ready,true),'SteamID 补全：未全部完成',[progress,error].filter(Boolean).join('；'),'error',worker.failedMatches,worker.failedTotal);
   syncAutoState.busy=false;syncAutoSetControls(false);
   return;
  }
  if(active||pending>0){
   const detail=steamSyncProgressDetail(initial,players,pendingMatches,pendingPlayers,worker,{ready})||(ready?'正在查询缺失的队友 SteamID。':'');
   syncAutoSetProgress(steamSyncSessionLabel(worker,ready,false),'SteamID 补全：正在进行中',detail);
   syncAutoState.busy=true;syncAutoSetControls(true);
   syncAutoState.timer=setTimeout(()=>syncAutoPoll(generation),1000);
   return;
  }
  const detail=steamSyncProgressDetail(initial,players,0,0,worker,{ready,done:true});
  syncAutoSetProgress(steamSyncSessionLabel(worker,ready,false),'SteamID 补全：已全部完成',detail,'done');
  syncAutoState.busy=false;syncAutoSetControls(false);
  reviewerNavigate(location.href,true,true).catch(()=>{});
 }catch(error){
  if(generation!==syncAutoState.generation)return;
  const initial=syncAutoState.initialMatches,players=syncAutoState.initialPlayers;
  const detail=steamSyncProgressDetail(initial,players,initial,players,{}, {ready:false});
  syncAutoSetProgress('游戏会话：正在获取','SteamID 补全：正在进行中',[detail,'状态读取失败：'+error.message].filter(Boolean).join('；'),'active');
  syncAutoState.timer=setTimeout(()=>syncAutoPoll(generation),1500);
 }
}
async function syncAutoStart(){
 if(syncAutoState.busy)return;
 syncAutoState.busy=true;syncAutoSetControls(true);syncAutoStopPolling();
 syncAutoState.initialMatches=0;syncAutoState.initialPlayers=0;
 syncAutoSetProgress('游戏会话：正在获取','SteamID 补全：正在进行中','正在扫描全部库的待补全对局…');
 try{
  const result=await api('/api/import-steam-sync/all',{});
  if(result.worker?.state==='error'){
   const error=result.worker.error||result.worker.message||'管理员授权被取消';
   const initial=syncAutoState.initialMatches,players=syncAutoState.initialPlayers;
   const progress=steamSyncProgressDetail(initial,players,Number(result.pendingMatches||0),Number(result.pendingPlayers||0),result.worker,{});
   syncAutoSetProgress('游戏会话：未取得','SteamID 补全：未启动',[progress,error].filter(Boolean).join('；'),'error');
   syncAutoState.busy=false;syncAutoSetControls(false);return;
  }
  if(!result.queued&&!result.alreadyQueued){
   if(result.error)throw Error(result.error);
   syncAutoSetProgress('游戏会话：未开始','SteamID 补全：没有任务',result.message||'所有库中都没有缺少队友 SteamID 的对局。','done');
   syncAutoState.busy=false;syncAutoSetControls(false);return;
  }
  if(result.queued)syncAutoInitialFromResponse(result);
  else if(!syncAutoState.initialMatches){syncAutoState.initialMatches=Number(result.pendingMatches||0);syncAutoState.initialPlayers=Number(result.pendingPlayers||0);}
  syncAutoApplyStart(result);
  const generation=++syncAutoState.generation;
  syncAutoPoll(generation);
 }catch(error){
  syncAutoSetProgress('游戏会话：未开始','SteamID 补全：未启动',error.message,'error');
  syncAutoState.busy=false;syncAutoSetControls(false);
 }
}
async function syncAutoResume(){
 if(!$('syncDialog')?.open)return;
 try{
  const response=await fetch('/api/import-steam-sync/status',{cache:'no-store'});
  if(!response.ok)return;
  const data=await response.json();
  const worker=data.worker||{},pending=Number(data.pendingJobs||0),active=IMPORT_ACTIVE_STATES.has(worker.state||'');
  syncAutoStopPolling();
  if(!active){
   syncAutoState.busy=false;syncAutoSetControls(false);syncAutoHideProgress();return;
  }
  syncAutoState.busy=true;syncAutoSetControls(true);
  if(!syncAutoState.initialMatches){syncAutoState.initialMatches=Number(data.pendingMatches||0);syncAutoState.initialPlayers=Number(data.pendingPlayers||0);}
  const initial=syncAutoState.initialMatches,players=syncAutoState.initialPlayers,ready=Boolean(worker.cookieReady);
  const detail=steamSyncProgressDetail(initial,players,Number(data.pendingMatches??pending),Number(data.pendingPlayers||0),worker,{ready})||'';
  syncAutoSetProgress(steamSyncSessionLabel(worker,ready,false),'SteamID 补全：正在进行中',detail);
  const generation=++syncAutoState.generation;
  syncAutoPoll(generation);
 }catch(error){
  syncAutoState.busy=false;syncAutoSetControls(false);
 }
}
window.syncAutoResume=syncAutoResume;
$('autoSteamSyncAll').onclick=()=>syncAutoStart();
$('syncDialog').addEventListener('close',()=>{
 syncAutoStopPolling();syncAutoState.busy=false;syncAutoSetControls(false);
});
window.chrome?.webview?.addEventListener('message',({data})=>{
 if(typeof data?.saveScanStatus==='string'){
  if(data.saveScanStatus){
   if(!$('importSelectionDialog').open){importResetSession();$('importSelectionDialog').showModal();importPrepareSteamWorker();}
   importSelectionState.busy=true;importSelectionState.reading=true;importUpdateControls();
   if($('importEmptyGuide'))$('importEmptyGuide').hidden=true;
   importSetSummary(data.saveScanStatus);
  }else if(!data?.saveFiles?.length){
   importSelectionState.busy=false;importSelectionState.reading=false;importSelectionState.autoImportAfterRead=false;importUpdateControls();importUpdateSummary();
  }
 }
 if(data?.saveFiles?.length){
  importSelectionState.busy=false;
  importSaveFiles(data.saveFiles,data.saveCoverStats||null).catch(error=>toast(error.message));
 }
 if(data?.saveFilesMessage)toast(data.saveFilesMessage);
 const pending=importNativePreviews.get(data?.token);if(!pending)return;
 importNativePreviews.delete(data.token);
 if(data.saveError)pending.reject(Error(data.saveError));else pending.resolve(data.savePreview);
});
