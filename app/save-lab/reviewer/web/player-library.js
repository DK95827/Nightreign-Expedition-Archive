'use strict';
const playerListState={players:[],path:'',busy:false};
function renderPlayerList(){
 const query=$('playerSearch').value.trim().toLowerCase(),kind=$('playerStatusFilter').value;
 const rows=playerListState.players.filter(p=>(kind==='all'||(p.ceKind||p.status)===kind||kind==='illegal'&&(p.ceKind||p.status)==='order')&&[p.steamId,p.steamName,p.name,p.notes].join(' ').toLowerCase().includes(query));
 $('playerLibraryList').innerHTML=rows.map(p=>`<article class="player-library-card ${p.enabled?'':'disabled'}" data-id="${esc(p.steamId)}"><strong class="${p.status==='illegal'?'illegal':''}">${esc(p.label||({illegal:'非法CE',perfect_dark:'完美CE',perfect:'完美遗物',ce:'疑似CE',dark:'暗改CE'})[p.ceKind||p.status]||'玩家标注')} · ${p.enabled?'已启用':'已停用'}${p.name?' · '+esc(p.name):''}</strong><p><a href="${esc(p.profileUrl)}" target="_blank" rel="noopener noreferrer">${p.steamName?esc(p.steamName)+' · ':''}${esc(p.steamId)}</a></p>${p.notes?'<p>'+esc(p.notes)+'</p>':''}${p.sourceCount?'<details><summary>来自 '+p.sourceCount+' 条对局记录</summary>'+p.sourceRecords.map(r=>'<p>'+esc(r.date)+' · '+esc(r.name)+' · '+esc(r.libraryName)+' · '+esc(({illegal:'非法CE',perfect_dark:'完美CE',perfect:'完美遗物',ce:'疑似CE',dark:'暗改CE'})[r.ceKind])+'</p>').join('')+'</details>':''}<div class="actions"><button data-player-action="edit">编辑</button><button data-player-action="toggle">${p.enabled?'停用':'启用'}</button><button data-player-action="delete">删除</button></div></article>`).join('')||'<p class="hint">没有匹配的账号。</p>';
 $('playerLibraryMessage').textContent=`显示 ${rows.length}／${playerListState.players.length} 人；助手会自动读取更新。文件：${playerListState.path}`;
}
function resetPlayerEditor(row){
 playerListState.editing=row||null;
 $('playerEditorTitle').textContent=row?'编辑账号':'新增账号';$('playerSteamId').value=row?.steamId||'';$('playerSteamId').readOnly=Boolean(row);
 $('resolvePlayer').disabled=Boolean(row);$('playerName').value=row?.name||'';$('playerStatus').value=row?(row.ceKind||''):'ce';$('playerEnabled').checked=row?.enabled!==false;$('playerNotes').value=row?.notes||'';
}
async function loadPlayerList(){const data=await api('/api/player-library');playerListState.players=data.players;playerListState.path=data.path;renderPlayerList();}
async function openPlayerLibrary(){await flush();if($('dataManagementDialog')?.open)$('dataManagementDialog').close();$('playerLibraryDialog').showModal();resetPlayerEditor();try{await loadPlayerList()}catch(e){$('playerLibraryMessage').textContent=e.message}}
$('openPlayerLibrary').onclick=()=>openPlayerLibrary().catch(e=>toast(e.message));$('closePlayerLibrary').onclick=()=>$('playerLibraryDialog').close();
$('playerSearch').oninput=renderPlayerList;$('playerStatusFilter').onchange=renderPlayerList;$('newPlayerEntry').onclick=()=>resetPlayerEditor();
$('resolvePlayer').onclick=async()=>{const button=$('resolvePlayer');button.disabled=true;$('playerLibraryMessage').textContent='正在解析Steam账号…';try{const p=await api('/api/player-library/resolve',{value:$('playerSteamId').value});$('playerSteamId').value=p.steamId;if(p.name&&!$('playerName').value)$('playerName').value=p.name;renderPlayerList()}catch(e){$('playerLibraryMessage').textContent=e.message}finally{button.disabled=false}};
$('playerLibraryForm').onsubmit=async e=>{
 e.preventDefault();if(playerListState.busy)return;playerListState.busy=true;$('savePlayerEntry').disabled=true;
 try{await api('/api/player-library/save',{steamId:$('playerSteamId').value,name:$('playerName').value,status:$('playerStatus').value,ceKind:$('playerStatus').value,preferencesOnly:Boolean(playerListState.editing&&$('playerStatus').value===(playerListState.editing.ceKind||playerListState.editing.status)),enabled:$('playerEnabled').checked,notes:$('playerNotes').value});await loadPlayerList();resetPlayerEditor();toast('玩家账号已保存，下次玩家连接时生效')}catch(err){$('playerLibraryMessage').textContent=err.message}finally{playerListState.busy=false;$('savePlayerEntry').disabled=false}
};
$('playerLibraryList').onclick=async e=>{
 const button=e.target.closest('[data-player-action]');if(!button||playerListState.busy)return;
 const id=button.closest('[data-id]').dataset.id,p=playerListState.players.find(p=>p.steamId===id);if(!p)return;
 if(button.dataset.playerAction==='edit'){resetPlayerEditor(p);return}
 if(button.dataset.playerAction==='delete'&&!confirm('从玩家库删除 '+id+'？'))return;
 playerListState.busy=true;button.disabled=true;
 try{if(button.dataset.playerAction==='delete')await api('/api/player-library/delete',{steamId:id});else await api('/api/player-library/save',{...p,enabled:!p.enabled,preferencesOnly:true});await loadPlayerList();resetPlayerEditor()}catch(err){$('playerLibraryMessage').textContent=err.message}finally{playerListState.busy=false;button.disabled=false}
};
$('exportPlayerLibrary').onclick=async()=>{try{await loadPlayerList();const blob=new Blob([JSON.stringify({schemaVersion:2,players:playerListState.players.filter(p=>playerKinds(p).length||p.notes?.trim())},null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='Nightreign-玩家记录与标注.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){$('playerLibraryMessage').textContent=e.message}};
function playerKinds(p){return [...new Set([...(Array.isArray(p.ceKinds)?p.ceKinds:[]),p.ceKind||p.status,...(p.sourceRecords||[]).map(r=>r.ceKind||r.status)].map(k=>k==='order'?'illegal':k).filter(k=>['illegal','perfect','dark','ce'].includes(k)))]}
const playerImportState={rows:[],files:[]};
function selectedPlayerImport(){return {ceKinds:[...$('playerImportKinds').querySelectorAll('input:checked')].map(e=>e.value),notes:[...$('playerImportNotes').querySelectorAll('input:checked')].map(e=>e.value)}}
function updatePlayerImportPreview(){const selected=selectedPlayerImport(),kinds=new Set(selected.ceKinds),notes=new Set(selected.notes),matches=playerImportState.rows.filter(p=>playerKinds(p).some(k=>kinds.has(k))||(p.notes||'').split(/\s+/).some(t=>notes.has(t)));$('playerImportPreview').textContent=`将合并 ${new Set(matches.map(p=>p.steamId)).size} 个账号的所选内容；未勾选的标签和标注不会导入，本库已有内容保留。`;$('confirmPlayerImport').disabled=!matches.length}
$('importPlayerLibrary').onclick=()=>$('playerLibraryFile').click();
$('playerLibraryFile').onchange=async e=>{try{const files=[...e.target.files];if(!files.length)return;if(files.length>100)throw Error('一次最多选择100个文件');let rows=[];
 for(const file of files){let data;try{data=JSON.parse(await file.text())}catch{throw Error(file.name+'：不是有效JSON文件')};let list=Array.isArray(data.players)?data.players:data.players&&typeof data.players==='object'?Object.values(data.players):null;if(!list)throw Error(file.name+'：没有玩家记录列表');
 list=list.map(p=>({...p,notes:data.accountPreferences?.[p.steamId]?.notes??p.notes??''}));
 for(const [steamId,prefs] of Object.entries(data.accountPreferences||{}))if(!list.some(p=>p.steamId===steamId)&&prefs.notes?.trim())list.push({steamId,name:prefs.name||'',notes:prefs.notes,ceKind:'',status:''});rows.push(...list);
 }
 if(rows.length>50000)throw Error('一次最多处理50000条记录');playerImportState.rows=rows;playerImportState.files=files.map(f=>f.name);
 const kinds=new Set(rows.flatMap(playerKinds)),notes=[...new Set(rows.flatMap(p=>(p.notes||'').split(/\s+/).filter(Boolean)))].sort((a,b)=>a.localeCompare(b,'zh-CN'));
 const option=(value,label)=>`<label class="player-import-option"><input type="checkbox" value="${esc(value)}" checked><span>${esc(label)}</span></label>`;
 $('playerImportKinds').innerHTML=[['illegal','非法CE'],['perfect_dark','完美CE'],['perfect','完美遗物'],['dark','暗改CE'],['ce','疑似CE']].filter(([k])=>kinds.has(k)).map(([k,v])=>option(k,v)).join('')||'<span class="hint">无CE标签</span>';
 $('playerImportNotes').innerHTML=notes.map(n=>option(n,n)).join('')||'<span class="hint">无自定义标注</span>';
 $('playerImportSummary').textContent=`已读取 ${files.length} 个文件、${rows.length} 条账号记录。相同SteamID自动合并，CE显示优先级最高的一项，不同标注用空格连接。`;
 updatePlayerImportPreview();$('playerImportDialog').showModal();
 }catch(err){$('playerLibraryMessage').textContent=err.message}finally{e.target.value=''}};
$('playerImportKinds').onchange=$('playerImportNotes').onchange=updatePlayerImportPreview;
$('playerImportAll').onclick=()=>{document.querySelectorAll('#playerImportDialog input[type=checkbox]').forEach(e=>e.checked=true);updatePlayerImportPreview()};
$('playerImportNone').onclick=()=>{document.querySelectorAll('#playerImportDialog input[type=checkbox]').forEach(e=>e.checked=false);updatePlayerImportPreview()};
$('closePlayerImport').onclick=()=>$('playerImportDialog').close();
$('confirmPlayerImport').onclick=async()=>{const button=$('confirmPlayerImport');button.disabled=true;try{const result=await api('/api/player-library/import',{players:playerImportState.rows,selection:selectedPlayerImport()});$('playerImportDialog').close();await loadPlayerList();resetPlayerEditor();toast(`新增 ${result.added} 个账号，合并 ${result.merged} 个账号`)}catch(e){$('playerImportPreview').textContent=e.message;button.disabled=false}};
if(location.hash==='#players')openPlayerLibrary().catch(e=>toast(e.message));

function renderRecordSteam(){
 const r=state.current,input=$('recordSteamInput');if(!input)return;renderPlayerNote();
 input.value=r?.steamProfileUrl||(r?.steamId?'https://steamcommunity.com/profiles/'+r.steamId+'/':'');
 $('saveRecordSteam').disabled=!r;$('clearRecordSteam').disabled=!r?.steamId;
 const link=$('recordSteamProfile');link.textContent=r?.steamName?'Steam：'+r.steamName:'打开Steam主页';const encounters=$('recordSteamEncounters');encounters.hidden=!(r?.steamId&&r.identity==='队友'&&Number(r.encounterCount)>1);encounters.textContent=encounters.hidden?'':'同场 '+(Number(r.encounterCount)||0)+' 次';encounters.dataset.encounterSteam=r?.steamId||'';encounters.setAttribute('role','link');encounters.tabIndex=0;encounters.title='查看同场对局';link.hidden=!r?.steamId;if(r?.steamId)link.href='https://steamcommunity.com/profiles/'+r.steamId+'/';else link.removeAttribute('href');
 $('recordSteamHint').textContent=r?.liveConnection?'按Steam账号保存玩家标注，出征后再读取配装与确认流派。':r?.steamLinkManual?'手动关联当前这条玩家记录；符合条件的CE记录已自动汇总至Steam玩家库。':'只关联当前这条玩家记录，不按昵称推断；CE判断自动汇总至Steam玩家库。';
}
async function saveRecordSteam(clear=false){
 if(!state.current)return;const id=state.current.id,value=clear?'':$('recordSteamInput').value;
 if(!clear&&!value.trim()){toast('请填写Steam链接或SteamID');return}
 $('saveRecordSteam').disabled=true;$('clearRecordSteam').disabled=true;
 try{await flush();const result=await api('/api/record-steam',{id,value});const row=result.record;recordCache.set(id,row);Object.assign(state.byId.get(id),{steamId:row.steamId,steamName:row.steamName,steamProfileUrl:row.steamProfileUrl,steamLinkManual:row.steamLinkManual,accountNotes:row.accountNotes,encounterCount:row.encounterCount});if(state.current?.id===id)Object.assign(state.current,{steamId:row.steamId,steamName:row.steamName,steamProfileUrl:row.steamProfileUrl,steamLinkManual:row.steamLinkManual,accountNotes:row.accountNotes,encounterCount:row.encounterCount});state.dataRevision=(state.dataRevision||0)+1;playerNoteState.loaded=false;renderRecordSteam();renderQueue();toast(clear?'已清除链接，玩家标注已保留':'Steam链接已保存，玩家库已按CE优先级更新')}
 catch(e){toast(e.message)}finally{renderRecordSteam()}
}
$('saveRecordSteam').onclick=()=>saveRecordSteam();$('clearRecordSteam').onclick=()=>saveRecordSteam(true);

// Account-wide annotations use a separate queue and never alter CE decisions.
const playerNoteState={sid:'',base:'',value:'',loaded:false,dirty:false,timer:null,saving:null,request:0};
let playerNoteChannel=null;
document.addEventListener('DOMContentLoaded',()=>{
 if(typeof BroadcastChannel==='undefined')return;playerNoteChannel=new BroadcastChannel('nr-account-notes');
 playerNoteChannel.onmessage=event=>{
 const {sid,notes}=event.data||{};if(!/^\d{17}$/.test(String(sid))||typeof notes!=='string'||notes.length>4000)return;
 updateQueueAccountNote(sid,notes,false);
 if(playerNoteState.sid===sid&&playerNoteState.loaded){
  if(playerNotePending()){$('accountNoteStatus').textContent='此账号标注已在其他页面更新，当前输入已保留';return;}
  Object.assign(playerNoteState,{base:notes,value:notes});$('accountNote').value=notes;
 }
 };
});
function updateQueueAccountNote(sid,notes,broadcast=true){
 if(String(sid).startsWith('@record:')){const id=String(sid).slice(8);const row=state.byId.get(id);if(row)row.accountNotes=notes;if(recordCache.has(id))recordCache.get(id).accountNotes=notes;if(state.current?.id===id)state.current.accountNotes=notes;state.dataRevision=(state.dataRevision||0)+1;state.renderedQueueKey=null;renderQueue();return;}
 let changed=false;
 for(const row of state.records)if(String(row.steamId||'')===String(sid)&&row.accountNotes!==notes){row.accountNotes=notes;changed=true;}
 for(const row of recordCache.values())if(String(row.steamId||'')===String(sid))row.accountNotes=notes;
 if(String(state.current?.steamId||'')===String(sid))state.current.accountNotes=notes;
 if(changed){state.dataRevision=(state.dataRevision||0)+1;state.renderedQueueKey=null;renderQueue();if(broadcast&&playerNoteChannel)playerNoteChannel.postMessage({sid:String(sid),notes});}
}
function playerNotePending(){return playerNoteState.dirty||Boolean(playerNoteState.saving);}
function renderPlayerNote(){
 const input=$('accountNote'),hint=$('accountNoteStatus');if(!input)return;
 const sid=state.current?.steamId||(state.current?.id?'@record:'+state.current.id:'');if(playerNoteState.sid===sid&&playerNoteState.loaded)return;
 const token=++playerNoteState.request;Object.assign(playerNoteState,{sid,base:'',value:'',loaded:false,dirty:false});
 input.value='';input.disabled=true;hint.textContent='';input.title='';
 if(!sid)return;
 api(sid.startsWith('@record:')?'/api/record-player-note?id='+encodeURIComponent(sid.slice(8)):'/api/player-library/account-note?steamId='+encodeURIComponent(sid)).then(data=>{
  if(token!==playerNoteState.request)return;Object.assign(playerNoteState,{base:data.notes,value:data.notes,loaded:true});input.value=data.notes;input.disabled=Boolean(state.portableSealed);hint.textContent='';updateQueueAccountNote(sid,data.notes);
 }).catch(e=>{if(token===playerNoteState.request)hint.textContent=e.message});
}
async function flushPlayerNote(){
 clearTimeout(playerNoteState.timer);
 if(playerNoteState.saving){await playerNoteState.saving;if(playerNoteState.dirty)return flushPlayerNote();return;}
 if(!playerNoteState.dirty||!playerNoteState.sid)return;
 const sid=playerNoteState.sid,value=playerNoteState.value,base=playerNoteState.base;
 playerNoteState.dirty=false;
 playerNoteState.saving=(async()=>{
  try{const pending=sid.startsWith('@record:');const saved=await api(pending?'/api/record-player-note':'/api/player-library/account-note',pending?{id:sid.slice(8),notes:value,baseNotes:base,unlinked:true}:{steamId:sid,notes:value,baseNotes:base});
   updateQueueAccountNote(sid,saved.notes);
   if(playerNoteState.sid===sid){playerNoteState.base=saved.notes;$('accountNoteStatus').textContent='';status(playerNoteState.dirty?'正在保存到电脑…':'已保存到电脑');}
  }catch(e){playerNoteState.dirty=true;$('accountNoteStatus').textContent='未保存：'+e.message;throw e;}
 })();
 try{await playerNoteState.saving}finally{playerNoteState.saving=null}
 if(playerNoteState.dirty)return flushPlayerNote();
}
$('accountNote').addEventListener('input',()=>{
 if(!playerNoteState.loaded)return;playerNoteState.value=$('accountNote').value;playerNoteState.dirty=true;$('accountNoteStatus').textContent='';status('正在保存到电脑…');
 clearTimeout(playerNoteState.timer);playerNoteState.timer=setTimeout(()=>flushPlayerNote().catch(e=>toast(e.message)),450);
});
$('accountNote').addEventListener('blur',()=>flushPlayerNote().catch(e=>toast(e.message)));
window.addEventListener('beforeunload',e=>{if(playerNotePending()){e.preventDefault();e.returnValue='';}});
