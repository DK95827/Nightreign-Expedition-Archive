'use strict';
const libraryManagerState={libraries:[],busy:false,record:null};
async function loadLibraryCatalogue(checked=selectedLibraryIds()){
 const data=await api('/api/libraries');libraryManagerState.libraries=data.libraries;
 $('libraryChecklist').innerHTML=data.libraries.map(l=>`<div class="library-manager-row"><label class="library-choice"><input type="checkbox" value="${esc(l.id)}" ${checked.includes(l.id)?'checked':''}><span>${esc(l.name)}<small>${Number(l.people)}条人员记录 · ${Number(l.matches)}场</small></span></label><button data-rename-library="${esc(l.id)}">改名</button><button class="danger" data-delete-library="${esc(l.id)}" ${data.libraries.length<2?'disabled title="至少保留一个库，可先新建空库"':''}>删除库</button></div>`).join('');
 return data.libraries;
}
async function openLibraryManager(){await flush();$('libraryManagerDialog').showModal();$('libraryManagerStatus').textContent='正在读取…';try{await loadLibraryCatalogue();$('libraryManagerStatus').textContent=''}catch(e){$('libraryManagerStatus').textContent=e.message}}
$('manageLibraries').onclick=()=>openLibraryManager().catch(e=>toast(e.message));$('closeLibraryManager').onclick=()=>$('libraryManagerDialog').close();
$('selectAllLibraries').onclick=()=>{for(const input of $('libraryChecklist').querySelectorAll('input'))input.checked=true};
$('applyLibrarySelection').onclick=async()=>{const ids=[...$('libraryChecklist').querySelectorAll('input:checked')].map(x=>x.value);if(!ids.length){$('libraryManagerStatus').textContent='请至少选择一个库';return}try{await flush();clearTimeout(searchTimer);store('nr-review-filters',filterControlValues());location.href=ids.length===1?'/?library='+encodeURIComponent(ids[0]):'/?libraries='+encodeURIComponent(ids.join(','))}catch(e){$('libraryManagerStatus').textContent=e.message}};
$('createLibraryForm').onsubmit=async e=>{
 e.preventDefault();if(libraryManagerState.busy)return;libraryManagerState.busy=true;$('createLibraryButton').disabled=true;
 const checked=[...$('libraryChecklist').querySelectorAll('input:checked')].map(x=>x.value);
 try{const row=await api('/api/libraries/create',{name:$('newLibraryName').value,format:$('newLibraryFormat').value});await loadLibraryCatalogue([...checked,row.id]);$('newLibraryName').value='';$('libraryManagerStatus').textContent='已创建“'+row.name+'”；可勾选查看或导入存档。'}catch(err){$('libraryManagerStatus').textContent=err.message}finally{libraryManagerState.busy=false;$('createLibraryButton').disabled=false}
};
async function chooseImportLibrary(){
 await flush();const data=await api('/api/libraries');libraryManagerState.libraries=data.libraries;
 $('importTargetLibrary').innerHTML=data.libraries.map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 const old=readStore('nr-import-target',selectedLibraryIds()[0]);if(data.libraries.some(l=>l.id===old))$('importTargetLibrary').value=old;
 $('importTargetDialog').showModal();
}
$('closeImportTarget').onclick=()=>$('importTargetDialog').close();$('confirmImportTarget').onclick=()=>{state.importTarget=$('importTargetLibrary').value;store('nr-import-target',state.importTarget);$('importTargetDialog').close();$('saveFiles').click()};
async function openMatchActions(){
 if(!state.current){toast('请先选择一条记录');return}
 await flush();libraryManagerState.record={...state.current};const r=libraryManagerState.record;
 libraryManagerState.batch=false;libraryManagerState.selected=new Set([r.id]);libraryManagerState.candidates=filtered().map(row=>({...row}));$('batchRecordsPanel').hidden=true;$('matchActionSummary').hidden=false;$('toggleBatchRecords').textContent='批量选择记录';$('matchActionScope').options[0].textContent='当前人员这一条';$('matchActionScope').options[1].textContent='本场在来源库中的全部人员';$('matchActionScope').value='record';$('matchActionStatus').textContent='';
 $('matchActionSummary').innerHTML=`<p><strong>${esc(r.name)}</strong> · ${esc(r.role)} · ${esc(r.libraryName)}</p><p>${esc(r.date)} · ${esc(r.boss)} · 深度${Number(r.depth)}</p>`;
 const data=await api('/api/libraries');libraryManagerState.libraries=data.libraries;$('moveMatchTarget').innerHTML=data.libraries.filter(l=>l.id!==r.library).map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');$('moveMatchButton').disabled=!$('moveMatchTarget').options.length;
 $('matchActionsDialog').showModal();
}
$('recordActions').onclick=()=>openMatchActions().catch(e=>toast(e.message));$('closeMatchActions').onclick=()=>$('matchActionsDialog').close();
async function reloadAfterLibraryOperation(previous,next){
 state.actionQueue=[];recordCache.clear();recordRequests.clear();const data=await api('/api/bootstrap');setupLibrary(data);state.records=data.records;state.byId=new Map(data.records.map(r=>[r.id,r]));state.dataRevision=(state.dataRevision||0)+1;
 const list=filtered(),target=list.find(r=>r.id===next)||list.find(r=>r.id===previous)||list[0];
 if(target)await openRecord(target.id);else{state.current=null;state.draft=null;state.dirty=false;renderRecord();renderQueue()}
}
async function runRecordOperation(kind){
 if(libraryManagerState.batch)return runBatchRecordOperation(kind);
 if(libraryManagerState.busy)return;const r=libraryManagerState.record;if(!r)return;
 const scope=$('matchActionScope').value,label=scope==='match'?'本场在来源库中的全部人员记录':'当前这一条人员记录';
 if(!confirm(kind==='delete'?`删除${label}？\n${r.date} · ${r.name}\n其他范围的记录不变；删除项不会被普通导入自动加回本库。`:`移动${label}到“${$('moveMatchTarget').selectedOptions[0]?.textContent}”？\n流派、确认状态、CE判断和备注一并保留。`))return;
 libraryManagerState.busy=true;$('deleteMatchButton').disabled=true;$('moveMatchButton').disabled=true;const next=adjacentMatch();$('matchActionStatus').textContent='正在处理并备份…';
 try{
  const response=await api('/api/libraries/'+(kind==='delete'?'delete-match':'move-match'),{sourceLibrary:r.library,recordId:r.id.split('::').pop(),matchId:r.matchId,targetLibrary:$('moveMatchTarget').value,scope});
  $('matchActionsDialog').close();await reloadAfterLibraryOperation(r.id,next);toast((kind==='delete'?'已删除 ':'已移动 ')+(response.deletedPeople||response.movedPeople)+' 条人员记录');
 }catch(e){$('matchActionStatus').textContent=e.message}finally{libraryManagerState.busy=false;$('deleteMatchButton').disabled=false;$('moveMatchButton').disabled=!$('moveMatchTarget').options.length}
}
$('deleteMatchButton').onclick=()=>runRecordOperation('delete');$('moveMatchButton').onclick=()=>runRecordOperation('move');

function renderBatchRecords(){
 const rows=libraryManagerState.candidates||[],selected=libraryManagerState.selected;
 $('batchSelectedCount').textContent=`已选 ${selected.size} / ${rows.length} 条`;
 $('batchRecordList').innerHTML=rows.map(r=>`<label class="batch-record"><input type="checkbox" data-record="${esc(r.id)}" ${selected.has(r.id)?'checked':''}><span><strong>${esc(r.name)}</strong> · ${esc(r.role)}<small>${esc(r.date)} · ${esc(r.boss)} · ${esc(r.libraryName)} · ${esc((r.tags||[]).join('、'))}</small></span></label>`).join('');
}
$('toggleBatchRecords').onclick=()=>{
 if(libraryManagerState.busy)return;
 libraryManagerState.batch=!libraryManagerState.batch;const batch=libraryManagerState.batch;
 $('batchRecordsPanel').hidden=!batch;$('toggleBatchRecords').textContent=batch?'返回单条管理':'批量选择记录';
 $('matchActionScope').options[0].textContent=batch?'仅勾选的人员记录':'当前人员这一条';
 $('matchActionScope').options[1].textContent=batch?'勾选记录各自所在场次的全部人员':'本场在来源库中的全部人员';$('matchActionSummary').hidden=batch;
 $('moveMatchTarget').innerHTML=libraryManagerState.libraries.filter(l=>batch||l.id!==libraryManagerState.record.library).map(l=>`<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('');
 $('moveMatchButton').disabled=!$('moveMatchTarget').options.length;
 if(batch)renderBatchRecords();
};
$('batchRecordList').onchange=e=>{const id=e.target.dataset.record;if(!id||libraryManagerState.busy)return;e.target.checked?libraryManagerState.selected.add(id):libraryManagerState.selected.delete(id);$('batchSelectedCount').textContent=`已选 ${libraryManagerState.selected.size} / ${libraryManagerState.candidates.length} 条`};
$('batchSelectAll').onclick=()=>{if(libraryManagerState.busy)return;libraryManagerState.selected=new Set(libraryManagerState.candidates.map(r=>r.id));renderBatchRecords()};
$('batchClear').onclick=()=>{if(libraryManagerState.busy)return;libraryManagerState.selected.clear();renderBatchRecords()};
async function runBatchRecordOperation(kind){
 if(libraryManagerState.busy)return;
 const rows=libraryManagerState.candidates.filter(r=>libraryManagerState.selected.has(r.id));if(!rows.length){$('matchActionStatus').textContent='请先勾选记录';return}
 const scope=$('matchActionScope').value,target=$('moveMatchTarget').value;
 if(kind==='move'&&rows.some(r=>r.library===target)){$('matchActionStatus').textContent='选中记录包含目标库中的记录，请取消勾选这些记录';return}
 const label=scope==='match'?`这 ${rows.length} 条记录各自所在场次在来源库中的全部人员记录`:`勾选的 ${rows.length} 条人员记录`;
 if(!confirm(`确认${kind==='move'?'移动':'删除'}${label}？`+(kind==='move'?`\n目标：${$('moveMatchTarget').selectedOptions[0]?.textContent}；保留审核结果与备注。`:'\n操作前自动备份。')))return;
 libraryManagerState.busy=true;$('moveMatchButton').disabled=true;$('deleteMatchButton').disabled=true;$('matchActionStatus').textContent='正在批量处理并备份…';
 try{const result=await api('/api/libraries/batch',{kind,scope,targetLibrary:target,records:rows.map(r=>({library:r.library,id:r.id.split('::').pop()}))});$('matchActionsDialog').close();await reloadAfterLibraryOperation(state.current?.id,adjacentMatch());toast(`已${kind==='move'?'移动':'删除'} ${result.processedPeople} 条人员记录`)}
 catch(e){$('matchActionStatus').textContent=e.message;await reloadAfterLibraryOperation(state.current?.id)}
 finally{libraryManagerState.busy=false;$('deleteMatchButton').disabled=false;$('moveMatchButton').disabled=!$('moveMatchTarget').options.length}
}

$('libraryChecklist').addEventListener('click',async e=>{
 const rename=e.target.closest('[data-rename-library]');if(rename){if(libraryManagerState.busy)return;const row=libraryManagerState.libraries.find(r=>r.id===rename.dataset.renameLibrary),name=prompt('修改库名',row.name);if(name===null||name.trim()===row.name)return;libraryManagerState.busy=true;try{await flush();await api('/api/libraries/rename',{library:row.id,name});await loadLibraryCatalogue();const catalog=libraryManagerState.libraries;for(const option of $('librarySelect').options){const known=catalog.find(l=>l.id===option.value);if(known)option.textContent=known.name}for(const record of state.records){const known=catalog.find(l=>l.id===record.library);if(known)record.libraryName=known.name}recordCache.clear();renderRecord();$('libraryManagerStatus').textContent='库名已更新'}catch(error){$('libraryManagerStatus').textContent=error.message}finally{libraryManagerState.busy=false}return;}
 const button=e.target.closest('[data-delete-library]');if(!button||libraryManagerState.busy)return;
 const row=libraryManagerState.libraries.find(r=>r.id===button.dataset.deleteLibrary);if(!row)return;
 if(!confirm(`删除库“${row.name}”？\n包含 ${row.matches} 场、${row.people} 条人员记录。\n将从查看、统计、导入和同步选项中移除，删除前自动备份。`))return;
 libraryManagerState.busy=true;button.disabled=true;
 try{await flush();const result=await api('/api/libraries/delete',{library:row.id,name:row.name});const remaining=selectedLibraryIds().filter(id=>result.remainingLibraries.includes(id));const ids=remaining.length?remaining:[result.remainingLibraries[0]];location.href=libraryMode==='all'?'/?library=all':ids.length===1?'/?library='+encodeURIComponent(ids[0]):'/?libraries='+encodeURIComponent(ids.join(','))}
 catch(error){$('libraryManagerStatus').textContent=error.message;button.disabled=false}
 finally{libraryManagerState.busy=false}
});
