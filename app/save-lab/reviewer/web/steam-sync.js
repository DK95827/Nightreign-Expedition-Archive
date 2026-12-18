/* Uses the shared import/save setting; never sends game input. */
(()=>{
 const el=id=>document.getElementById(id),dialog=el('steamSyncDialog');let timer=null,busy=false,starting=false,ending=false,startError='';
 const bridge=window.chrome?.webview;
 bridge?.addEventListener('message',e=>{
  if(!e.data?.steamStart)return;
  starting=false;startError=e.data.steamStart.error;refresh();
 });
 const escaped=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 async function call(path,body){const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw Error(data.error||'操作失败');return data;}
 async function refresh(){
  if(busy)return;busy=true;
  try{
   const data=await call('/api/steam-sync');
   el('steamSyncSave').textContent='固定存档：'+(data.savePath||data.defaultSavePath||'尚未设置');
   const pending=starting||data.reloading||['starting','draining'].includes(data.state);
   el('reloadSteamSync').disabled=!!pending;
   const phase=data.reloading?'正在刷新待录入列表':starting?'正在读取存档':data.state==='listening'?'已连接':data.state==='draining'?'后台写入中':data.state==='starting'?'正在连接':'未连接';
   const pendingText=Number.isInteger(data.pendingMatches)?'待录入 '+data.pendingMatches+' 场（'+data.pendingPlayers+' 条账号）':'待开始后读取存档';
   const error=startError||data.reloadError||data.error;
   el('steamSyncStatus').textContent=phase+' · '+pendingText+(error?' · '+error:data.refreshedAt?' · 已刷新 '+new Date(data.refreshedAt*1000).toLocaleTimeString():'')+(data.state==='stopped'&&!error?' · 监听已停止；重新打开游戏后点“刷新待录入列表”重新连接':'');
   if(!error&&data.state==='listening'&&data.pendingMatches){
    if(data.calibrated===false)el('steamSyncStatus').textContent+=' · 当前游戏版本尚未验证队员对应关系，已暂停写入新账号';
    else if(data.unmatchedResponses)el('steamSyncStatus').textContent+=' · 有 '+data.unmatchedResponses+' 条响应无法对应当前存档，换档后请刷新待录入列表';
    else if(data.waitingForResponse)el('steamSyncStatus').textContent+=' · 尚未收到战果响应；请在战果记录中选中一条本次启动游戏后尚未选中过的多人模式记录（无需进入详情）';
   }
   const empty=Number.isInteger(data.pendingMatches)?(data.syncPendingPlayers?'账号已全部读取，正在后台写入主窗口。':data.syncFailedPlayers?'账号已全部读取，部分写入失败；可重试，无需重新浏览战果。':'当前存档内的账号已全部读取并写入主窗口。'):'连接游戏后显示当前存档中尚未读取账号的对局。';
   el('steamSyncPending').innerHTML=(data.pending||[]).map(row=>`<div class="steam-sync-row"><span>${escaped(row.date.slice(0,19))}</span><span>${escaped(row.boss)} · 深度 ${row.depth}</span><span>${escaped([...new Set(row.missing.map(p=>p.name))].join('、'))}</span>${data.matchIssues?.[row.matchId]?'<small style="grid-column:1/-1;color:var(--gold)">'+escaped(data.matchIssues[row.matchId])+'</small>':''}</div>`).join('')||'<p class="hint">'+empty+'</p>';
   const failed=(data.syncFailures||[]);if(failed.length)el('steamSyncPending').innerHTML+='<h3>写入失败</h3>'+failed.map(p=>`<div class="steam-sync-row"><span>${escaped(p.name)}</span><span>${escaped(p.id)}</span><span>${escaped(p.error)}</span></div>`).join('');
   el('retrySteamSync').hidden=!data.syncFailedPlayers;el('retrySteamSync').disabled=!['starting','listening','draining'].includes(data.state);
   return data;

  }catch(error){el('steamSyncStatus').textContent=error.message;}finally{busy=false;}
 }
 async function loadList(reload){
  if(starting)return;
  startError='';el('reloadSteamSync').disabled=true;
  try{
   const data=await call('/api/steam-sync');
   if(data.state==='listening'){

    if(reload)await call('/api/steam-sync/reload',{});
   }else if(!['starting','draining'].includes(data.state)){
    if(bridge){starting=true;bridge.postMessage({action:'steamSync'})}
    else await call('/api/steam-sync/start',{});
   }
  }catch(e){starting=false;startError=e.message}
  await refresh();
 }
 window.showSteamSyncPanel=async()=>{
  if(!dialog.open)dialog.showModal();
  clearInterval(timer);timer=setInterval(refresh,500);
  await loadList(false);
 };
 el('reloadSteamSync').onclick=()=>loadList(true);
 el('openSteamSync').onclick=async()=>{
   try{el('syncDialog').close();await window.showSteamSyncPanel()}
  catch(error){el('syncConfigStatus').textContent=error.message;if(typeof toast==='function')toast(error.message)}
 };
  async function endSync(){
   if(ending)return;
   ending=true;
   const button=el('endSteamSync');if(button){button.disabled=true;button.textContent='正在结束…';}
   clearInterval(timer);timer=null;
   let close=true;
   try{
    await call('/api/steam-sync/stop',{});
    const deadline=Date.now()+12000;
    do{
     const data=await call('/api/steam-sync');
     if(!['starting','listening','draining'].includes(data.state))break;
     await new Promise(resolve=>setTimeout(resolve,200));
    }while(Date.now()<deadline);
   }catch(error){
    close=false;startError=error.message;
    if(typeof toast==='function')toast(error.message);else await refresh();
   }finally{
    ending=false;
    if(button){button.disabled=false;button.textContent='结束同步';}
   }
   if(close)dialog.close();
   else{timer=setInterval(refresh,500);await refresh();}
  }
  el('endSteamSync').onclick=endSync;dialog.addEventListener('close',()=>{clearInterval(timer);timer=null;});
  el('retrySteamSync').onclick=async()=>{el('retrySteamSync').disabled=true;try{await call('/api/steam-sync/retry',{});await refresh();}catch(error){el('steamSyncStatus').textContent=error.message;}finally{el('retrySteamSync').disabled=false;}};
})();
