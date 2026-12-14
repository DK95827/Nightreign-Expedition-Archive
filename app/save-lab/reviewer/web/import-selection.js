'use strict';
const importSelectionState={busy:false,committing:false,preview:null,selected:new Set(),resolve:null};
function renderImportSelectionCount(){const rows=importSelectionState.preview?.matches||[],selected=rows.filter(r=>importSelectionState.selected.has(r.matchId));$('importSelectionCount').textContent=`已选 ${selected.length} 场，预计新增 ${selected.reduce((sum,r)=>sum+r.newPeople,0)} 条人员记录，补充 ${selected.reduce((sum,r)=>sum+(r.newVersions||0),0)} 人的配装版本`;$('confirmSelectedImport').disabled=!selected.length;}
function renderImportMatches(){
 const rows=importSelectionState.preview?.matches||[];
 $('importMatchChecklist').innerHTML=rows.map(r=>`<label class="import-match-row ${r.newPeople||r.newVersions?'':'disabled'}"><input type="checkbox" data-match="${esc(r.matchId)}" ${r.newPeople||r.newVersions?'':'disabled'} ${importSelectionState.selected.has(r.matchId)?'checked':''}><span><strong>${esc(r.date)} · ${esc(r.boss)} · ${esc(r.modeName||'深夜')}${r.depth?' '+r.depth:''} · ${r.playerCount||r.players.length}人 · ${r.minutes<5?'中断':r.win?'胜':'败'}</strong><small>${r.players.map(p=>esc(p.identity+' '+p.name+'（'+p.role+'）')).join(' ／ ')}</small><small>${esc(r.status)}${r.newPeople?' · 新增 '+r.newPeople+' 条人员记录':r.newVersions?' · 补充 '+r.newVersions+' 人的配装版本':''}</small></span></label>`).join('')||'<p class="hint">这份存档没有符合当前模式／人数设置的可导入对局；请查看下方解析说明。</p>';
 renderImportSelectionCount();
}
function settleImportSelection(action){if(importSelectionState.committing)return;const resolve=importSelectionState.resolve;importSelectionState.resolve=null;if(resolve)resolve({action,matchIds:[...importSelectionState.selected]});else importSelectionState.pendingAction=action;}
$('importMatchChecklist').onchange=e=>{const id=e.target.dataset.match;if(!id||importSelectionState.committing)return;e.target.checked?importSelectionState.selected.add(id):importSelectionState.selected.delete(id);renderImportSelectionCount()};
$('selectAllImportMatches').onclick=()=>{if(importSelectionState.committing)return;importSelectionState.selected=new Set((importSelectionState.preview?.matches||[]).filter(r=>r.newPeople||r.newVersions).map(r=>r.matchId));renderImportMatches()};
$('clearImportMatches').onclick=()=>{if(importSelectionState.committing)return;importSelectionState.selected.clear();renderImportMatches()};
$('confirmSelectedImport').onclick=()=>settleImportSelection('import');$('skipImportSelection').onclick=()=>settleImportSelection('skip');$('finishImportSelection').onclick=()=>settleImportSelection('finish');$('importSelectionDialog').oncancel=e=>{e.preventDefault();settleImportSelection('finish')};
const nativePreviews=new Map();
window.chrome?.webview?.addEventListener('message',({data})=>{
 if(data?.saveFiles?.length)importSaveFiles(data.saveFiles);
 const pending=nativePreviews.get(data?.token);
 if(!pending)return;
 nativePreviews.delete(data.token);
 if(data.saveError)pending.reject(Error(data.saveError));else pending.resolve(data.savePreview);
});
function previewNativeSave(token,target){
 return new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{nativePreviews.delete(token);reject(Error('预览超时，请重新选择存档'))},190000);
  nativePreviews.set(token,{resolve:v=>{clearTimeout(timer);resolve(v)},reject:e=>{clearTimeout(timer);reject(e)}});
  window.chrome.webview.postMessage({action:'previewSave',token,target});
 });
}
async function importSaveFiles(files){
 if(!files.length||importSelectionState.busy)return;await flush();importSelectionState.busy=true;$('importSave').disabled=true;
 const reports=[],target=state.importTarget||selectedLibraryIds()[0];
 try{
  for(const [index,file] of files.entries()){
   importSelectionState.pendingAction=null;importSelectionState.preview=null;importSelectionState.selected=new Set();$('importMatchChecklist').innerHTML='';$('importSelectionCount').textContent='';$('importSelectionStatus').textContent='正在只读解析存档…';$('importSelectionSummary').textContent=`文件 ${index+1}/${files.length}：${file.name}`;$('confirmSelectedImport').disabled=true;
   if(!$('importSelectionDialog').open)$('importSelectionDialog').showModal();
   try{
    let preview;if(file.nativeToken)preview=await previewNativeSave(file.nativeToken,target);else{const response=await fetch('/api/import-preview',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Save-Name':encodeURIComponent(file.name),'X-Target-Library':target},body:file});preview=await response.json();if(!response.ok)throw Error(preview.error||'预览失败');}
    importSelectionState.preview=preview;importSelectionState.selected=new Set(preview.matches.filter(r=>r.newPeople||r.newVersions).map(r=>r.matchId));
    $('importSelectionSummary').textContent=`文件 ${index+1}/${files.length}：${file.name} → ${preview.targetLibraryName}；共 ${preview.matches.length} 场符合导入范围的可解析对局`;
    const r=preview.report;$('importSelectionStatus').textContent=`模式不符合 ${r.notDeep||0} 场；人数不符合 ${r.notThreePlayers||0} 场；无效或遗物不完整 ${r.skippedInvalid||0} 场。`+(r.issues||[]).slice(0,5).map(q=>` 槽${q.slot}：${q.reason}`).join('');renderImportMatches();
   }catch(error){$('importSelectionStatus').textContent=error.message;}
   const choice=importSelectionState.pendingAction?{action:importSelectionState.pendingAction}:await new Promise(resolve=>{importSelectionState.resolve=resolve});if(choice.action==='finish')break;if(choice.action==='skip')continue;
   if(!importSelectionState.preview||!choice.matchIds.length)continue;
   importSelectionState.committing=true;for(const id of ['confirmSelectedImport','skipImportSelection','finishImportSelection','selectAllImportMatches','clearImportMatches'])$(id).disabled=true;$('importSelectionStatus').textContent='正在导入勾选场次…';for(const input of $('importMatchChecklist').querySelectorAll('input'))input.disabled=true;
   try{const report=await api('/api/import-selection',{token:importSelectionState.preview.token,matchIds:choice.matchIds});reports.push(report)}
   catch(error){reports.push({filename:file.name,issues:[{slot:'—',reason:error.message}]});toast(error.message)}
   finally{importSelectionState.committing=false;for(const id of ['skipImportSelection','finishImportSelection','selectAllImportMatches','clearImportMatches'])$(id).disabled=false;}
  }
 }finally{
  $('importSelectionDialog').close();importSelectionState.busy=false;importSelectionState.resolve=null;$('importSave').disabled=false;$('saveFiles').value='';
  const added=mergeImportedRecords(reports);
  if(added.length){state.dataRevision=(state.dataRevision||0)+1;state.filters=clearedFilters();updateFilterControls();await openRecord(added[0]);}
  if(reports.length)showDetails('存档导入结果',`<p>仅处理勾选的对局；已有流派、CE判断和手动Steam链接保持原样。新增记录按当前规则识别。</p>${importSummary(reports)}`);
  status(reports.length?'所选对局导入完成':'已结束，本次未导入对局');
 }
}
