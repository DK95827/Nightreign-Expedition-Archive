/* Uses the shared import/save setting; never sends game input. */
(()=>{
 const el=id=>document.getElementById(id),dialog=el('steamSyncDialog');let timer=null,busy=false;
 const escaped=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 async function call(path,body){const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw Error(data.error||'操作失败');return data;}
 async function refresh(){
  if(busy)return;busy=true;
  try{
   const data=await call('/api/steam-sync');
   el('steamSyncSave').textContent='默认存档：'+(data.savePath||data.defaultSavePath||'尚未设置');
   const running=['starting','listening','draining'].includes(data.state);el('startSteamSync').disabled=running;el('stopSteamSync').disabled=!['starting','listening'].includes(data.state);
   const phase=data.state==='listening'?'已连接':data.state==='draining'?'已断开，后台写入中':data.state==='starting'?'正在连接，等待管理员授权':'未连接';
   el('steamSyncStatus').textContent=phase+' · '+(Number.isInteger(data.pendingMatches)?'待读取 '+data.pendingMatches+' 场（'+data.pendingPlayers+' 条账号）':'待开始后读取存档')+' · 后台写入 '+(data.syncPendingPlayers||0)+' 条 · 已写入 '+(data.storedPlayers??data.written??0)+' 条'+(data.syncFailedPlayers?' · 写入失败 '+data.syncFailedPlayers+' 条':'')+(data.error?' · '+data.error:'');
   const empty=Number.isInteger(data.pendingMatches)?(data.syncPendingPlayers?'账号已全部读取，正在后台写入网页。':data.syncFailedPlayers?'账号已全部读取，部分写入失败；可重试，无需重新浏览战果。':'当前存档内的账号已全部读取并写入网页。'):'连接游戏后显示当前存档中尚未读取账号的对局。';
   el('steamSyncPending').innerHTML=(data.pending||[]).map(row=>`<div class="steam-sync-row"><span>${escaped(row.date.slice(0,19))}</span><span>${escaped(row.boss)} · 深度 ${row.depth}</span><span>${escaped([...new Set(row.missing.map(p=>p.name))].join('、'))}</span></div>`).join('')||'<p class="hint">'+empty+'</p>';
   const failed=(data.syncFailures||[]);if(failed.length)el('steamSyncPending').innerHTML+='<h3>写入失败</h3>'+failed.map(p=>`<div class="steam-sync-row"><span>${escaped(p.name)}</span><span>${escaped(p.id)}</span><span>${escaped(p.error)}</span></div>`).join('');
   el('retrySteamSync').hidden=!data.syncFailedPlayers;el('retrySteamSync').disabled=!['starting','listening','draining'].includes(data.state);

  }catch(error){el('steamSyncStatus').textContent=error.message;}finally{busy=false;}
 }
 window.showSteamSyncPanel=async()=>{dialog.showModal();await refresh();clearInterval(timer);timer=setInterval(refresh,500);};
 el('openSteamSync').onclick=async()=>{try{await saveUnifiedSyncSettings();el('syncDialog').close();await window.showSteamSyncPanel();}catch(error){el('syncConfigStatus').textContent=error.message;}};
 el('closeSteamSync').onclick=()=>dialog.close();dialog.addEventListener('close',()=>{clearInterval(timer);timer=null;});
 for(const [id,action] of [['startSteamSync','start'],['stopSteamSync','stop'],['toggleSteamSync','toggle'],['retrySteamSync','retry']])el(id).onclick=async()=>{el(id).disabled=true;try{await call('/api/steam-sync/'+action,{});await refresh();}catch(error){el('steamSyncStatus').textContent=error.message;}finally{if(id==='toggleSteamSync'||id==='retrySteamSync')el(id).disabled=false;}};
})();
