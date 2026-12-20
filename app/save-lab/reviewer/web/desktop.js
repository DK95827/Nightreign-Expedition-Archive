// Native controls are intentionally absent from ordinary browser sessions.
document.addEventListener('DOMContentLoaded',()=>{
 const bridge=window.chrome?.webview;
 if(!bridge)return;
 const get=id=>document.getElementById(id);
 const send=(action,extra={})=>bridge.postMessage({action,...extra});
 const btn=(id,text)=>'<button type="button" id="'+id+'">'+text+'</button>';
 const check=(key,name)=>'<label><input type="checkbox" data-pref="'+key+'">'+esc(name)+'</label>';
 const opts=items=>items.map(x=>'<option>'+esc(x)+'</option>').join('');
 const top=document.querySelector('header.top'),tools=top.querySelector('.tools');
 document.body.classList.add('desktop');
 const nav=document.createElement('nav');nav.className='deskNav';
 nav.innerHTML=btn('deskHome','战果记录')+btn('deskSettings','设置')+btn('deskAbout','关于');
 for(const id of ['viewStatistics','openRules','openDataManagement'])nav.insertBefore(get(id),nav.children[nav.children.length-2]);
 top.insertBefore(nav,tools);
 tools.classList.add('recordsBar');
 top.insertAdjacentHTML('beforeend','<div class="deskActions">'+btn('deskConnect','连接游戏')+btn('deskToggle','隐藏浮窗')+'</div>');
 document.body.insertAdjacentHTML('beforeend','<dialog id="desktopSettings"><div class="dialog-head"><h2>设置</h2>'+btn('deskClose','关闭')+'</div><div class="deskLayout"><aside></aside><div id="deskContent"></div></div><div id="deskNotice" role="status"></div></dialog>');
 document.body.insertAdjacentHTML('beforeend','<dialog id="deskAboutDialog"><div class="dialog-head"><h2>关于</h2>'+btn('deskAboutClose','关闭')+'</div><div id="aboutContent" class="about-content"></div></dialog>');
 const panel=get('desktopSettings'),content=get('deskContent'),aside=panel.querySelector('aside');
 const tabs=['常规与状态','存档与自动录入','游戏内浮窗','Steam 与网络'];
 let config,keysModified=false,noticeTimer;
 function note(text){
  if(!panel.open){toast(text);return}
  get('deskNotice').textContent=text;clearTimeout(noticeTimer);
  noticeTimer=setTimeout(()=>get('deskNotice').textContent='',4000);
 }
 function highlightTab(i){
  [...aside.children].forEach((x,j)=>x.classList.toggle('selected',i===j));
 }
 function select(i,smooth=true){
  highlightTab(i);
  const wrap=content.querySelector('.deskBody'),target=wrap?.children?.[i];
  if(target){
   if(i===0)content.scrollTo({top:0,behavior:smooth?'smooth':'auto'});
   else target.scrollIntoView({behavior:smooth?'smooth':'auto',block:'start'});
  }
  panel.querySelector('h2').textContent='设置';
 }
  function show(i){if(!panel.open)panel.showModal();select(i,false)}
  function applyArchiveScope(scope){
   const modes=scope?.modes||[],counts=scope?.playerCounts||[];
   for(const el of content.querySelectorAll('[data-archive-mode]'))el.checked=modes.includes(el.dataset.archiveMode);
   for(const el of content.querySelectorAll('[data-archive-count]'))el.checked=counts.includes(Number(el.dataset.archiveCount));
  }
  async function loadArchiveScope(){
   if(typeof api!=='function')return;
   try{applyArchiveScope((await api('/api/archive-config')).scope)}catch(e){note('自动录入范围读取失败：'+e.message)}
  }
  async function saveArchiveScope(){
   const scope={modes:[...content.querySelectorAll('[data-archive-mode]:checked')].map(x=>x.dataset.archiveMode),playerCounts:[...content.querySelectorAll('[data-archive-count]:checked')].map(x=>Number(x.dataset.archiveCount))};
   if(!scope.modes.length||!scope.playerCounts.length){note('自动录入至少选择一种模式和对局人数');await loadArchiveScope();return}
   try{applyArchiveScope((await api('/api/archive-config',{scope})).scope);note('自动录入范围已保存')}catch(e){note(e.message);await loadArchiveScope()}
  }
  function renderAbout(c){
   get('aboutContent').innerHTML=`<h2>黑夜君临 · 出击档案</h2><p>Nightreign Expedition Archive　v${esc(c?.info?.version||'')}</p>
    <p><a target="_blank" rel="noopener" href="https://github.com/DK95827/Nightreign-Expedition-Archive">GitHub 项目主页 ↗</a></p>
    <h3>致谢与第三方组件</h3><p>部分 Steam 连接识别、网络测量与浮窗绘制改编自 <a target="_blank" rel="noopener" href="https://github.com/tremwil/SteamP2PInfo">SteamP2PInfo</a>（MIT）。</p>
    <p>已获授权使用 <a target="_blank" rel="noopener" href="https://github.com/Smiunion/Omnitreign">Omnitreign</a> 的解码组件，感谢 Smillick 及项目贡献者。</p>
    <p>桌面窗口使用 Microsoft Edge WebView2。</p><p><button data-action="licenses">第三方说明与许可证</button></p>
    <h3>免责声明</h3><p>本软件为非官方社区工具，与游戏开发商、发行商及 Valve 无关联。仅供个人记录与学习交流。工具读取本地存档和 Steam 连接信息，不修改游戏存档，不自动操作游戏。</p><p>CE 标签来自规则推断或用户标记，可能误判或漏判，不代表官方认定。请勿据此骚扰或公开指控玩家。请遵守游戏与 Steam 的使用规则，妥善保管数据及 API Key。</p>`;
  }
 function build(c){
  config=c;keysModified=false;
  aside.innerHTML=tabs.map((x,i)=>btn('deskPage'+i,x)).join('');
  tabs.forEach((x,i)=>get('deskPage'+i).onclick=()=>select(i));
  const fields=names=>names.map(k=>check(k,c.fields[k])).join('');
  const status=keys=>keys.map(k=>'<p data-status="'+k+'"></p>').join('');
  const fieldBox=(key,name,min,max,step=1)=>'<label class="deskField"><span>'+name+'</span><input type="number" min="'+min+'" max="'+max+'" step="'+step+'" data-pref="'+key+'"></label>';
  const hotkeys=Object.entries(c.actions).map(([id,label])=>'<fieldset class="deskHotCard" data-hot="'+id+'"><legend>'+esc(label)+'</legend><div class="deskHotRow"><span class="deskHotLabel">键盘</span><div class="deskHotKb"><div class="deskHotMods">'+c.mods.map(x=>'<label><input type="checkbox" value="'+x+'">'+x+'</label>').join('')+'</div><span class="deskHotPlus" aria-hidden="true">+</span><select class="deskHotKey">'+opts(c.keys)+'</select></div></div><div class="deskHotRow"><span class="deskHotLabel">手柄</span><div class="deskHotPads">'+[0,1,2].map(()=>'<select>'+opts(['',...c.pads])+'</select>').join('<span class="deskHotPlus" aria-hidden="true">+</span>')+'</div></div></fieldset>').join('');
  content.innerHTML=`<div class="deskBody">
  <section class="deskBlock"><h3 class="deskBlockTitle">常规与状态</h3>
   <h4>界面与托盘</h4>
   <div class="deskRow"><label>界面主题 <select data-pref="desktopTheme"><option value="dark">深色</option><option value="light">浅色</option></select></label><label>配装布局 <select id="deskEquipLayout"><option value="1">布局1</option><option value="2">布局2</option></select></label></div>
   <div class="deskRow">${check('closeToTray','点击关闭时最小化到系统托盘')}</div>
   <p>按住 Ctrl 滚动鼠标滚轮可缩放整个界面。</p>
   <h4>运行状态</h4>
   ${status(['status','capture_status','audit_status','archive_status'])}
   <div class="deskRow"><button data-action="logs">打开网络日志</button></div>
  </section>
  <section class="deskBlock"><h3 class="deskBlockTitle">存档与自动录入</h3>
   <h4>游戏存档</h4>
   ${status(['steam_account_label','save_account_label','path_var'])}
   <div class="deskRow">${check('auto_save_account','跟随 Steam 登录账号自动切换存档')}<button data-action="browse">选择固定存档</button></div>
   <h4>自动检测与录入</h4>
   <div class="deskRow">${check('auto','存档变化时自动检测遗物')}${check('archive_auto','对局结束后自动录入战果记录')}</div>
   <div class="deskScopeGrid">
    <fieldset><legend>自动录入模式</legend><label><input type="checkbox" data-archive-mode="normal">普通</label><label><input type="checkbox" data-archive-mode="deep">深夜</label></fieldset>
    <fieldset><legend>自动录入对局人数</legend><label><input type="checkbox" data-archive-count="1">单人</label><label><input type="checkbox" data-archive-count="2">双人</label><label><input type="checkbox" data-archive-count="3">三人</label></fieldset>
   </div>
   <div class="deskRow"><label>自动录入至 <select data-pref="library_var"></select></label></div>
  </section>
  <section class="deskBlock"><h3 class="deskBlockTitle">游戏内浮窗</h3>
   <h4>外观与透明度</h4>
   <div class="deskRow">${check('hideOverlayOnFocus','主窗口在前台时暂时隐藏浮窗')}</div>
   <div class="deskAppearance">
    ${fieldBox('width_limit','最大宽度',320,1600)}${fieldBox('font_size','字体大小',10,32,.25)}
    ${fieldBox('text_percent','文字不透明度 %',0,100)}${fieldBox('bar_percent','颜色条不透明度 %',0,100)}${fieldBox('background_percent','背景不透明度 %',0,100)}
    ${fieldBox('outline_width','描边宽度',0,2,.05)}
   </div>
   <div class="deskRow">${check('outline_var','文字描边')}${check('colored_ping_var','彩色 Ping')}</div>
   <h4>显示内容</h4>
   <div class="deskRow">${fields(['styles','ce','playtime','etwPing','quality'])}</div>
   <div class="deskRow">${fields(['steam','encounters','historyCe','friends','notes'])}</div>
   <div class="deskRow"><button id="deskMode">显示全部</button></div>
   <p>点击“最近一场／进行中对局”打开本场战果；点击 Steam 昵称打开主页；点击“同场 N 次”查看该账号全部记录；拖动空白区域移动浮窗。</p>
   <h4>快捷键</h4>
   <div class="deskHotGrid">${hotkeys}</div>
   <div class="deskRow"><button class="primary" id="deskKeys">应用快捷键</button></div>
  </section>
  <section class="deskBlock"><h3 class="deskBlockTitle">Steam 与网络</h3>
   <h4>Steam 主页与 API Key</h4>
   <div class="deskRow"><label>打开 Steam 主页 <select data-pref="profileTarget" aria-label="打开 Steam 主页"><option value="auto">游戏内优先，其次 Steam 客户端、浏览器</option><option value="steam">Steam 客户端优先，其次浏览器</option><option value="browser">始终使用浏览器</option></select></label></div>
   <p>好友关系推测需要填写 Steam Web API Key，未发现关系时不显示。</p>
   <div class="deskApiRow"><input id="deskApi" type="text" autocomplete="off" maxlength="128" placeholder="粘贴 Steam Web API Key（自动保存，清空即清除）"></div>
   <h4>Ping 与连接质量说明</h4>
   <p>Ping 是数据发到对方再返回本机所需的时间，单位为毫秒，显示最近一次有效测量值。</p>
   <p>连接质量 = 1 ÷ (1 + 0.01 × √[(10 × ΣPing² − (ΣPing)²) ÷ 100])，使用最近 10 次有效 Ping，以小数显示。</p>
  </section>
  </div>`;
  content.onscroll=()=>{
   const blocks=[...content.querySelectorAll('.deskBlock')];
   let active=0;
   const top=content.scrollTop+36;
   blocks.forEach((b,idx)=>{if(b.offsetTop-content.offsetTop<=top)active=idx;});
   if(content.scrollTop+content.clientHeight>=content.scrollHeight-12)active=blocks.length-1;
   highlightTab(active);
  };
  highlightTab(0);
  get('deskEquipLayout').value=typeof getEquipmentLayout==='function'?getEquipmentLayout():'1';
  get('deskEquipLayout').onchange=e=>{if(typeof setEquipmentLayout==='function')setEquipmentLayout(e.target.value)};
  get('deskMode').onclick=()=>send('mode');
  let apiTimer=0,lastApiSent=null;
  const commitApi=()=>{
   clearTimeout(apiTimer);apiTimer=0;
   const val=get('deskApi').value.trim();
   if(val===lastApiSent)return;
   lastApiSent=val;send('key',{value:val});
  };
  get('deskApi').oninput=()=>{clearTimeout(apiTimer);apiTimer=setTimeout(commitApi,500);};
  get('deskApi').onchange=commitApi;
  get('deskApi').onblur=commitApi;
  get('deskKeys').onclick=()=>{
   const keyboard={},pads={};
   for(const el of content.querySelectorAll('[data-hot]')){
    const id=el.dataset.hot,[key,...parts]=el.querySelectorAll('select');
    keyboard[id]={modifiers:[...el.querySelectorAll('input:checked')].map(x=>x.value),key:key.value};
    pads[id]=parts.map(x=>x.value).filter(Boolean)
   }
   send('keys',{keyboard,pads});
  };
  loadArchiveScope();
  renderAbout(c);
 }
 let pendingPair=null;
 const pairBar=document.createElement('div');
 pairBar.style.cssText='display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:flex-end';
 function drawPair(){
  const c=pendingPair,ctx=liveReviewContext;
  pairBar.remove();
  if(!c||!ctx||ctx.connected||c.match!==ctx.owner+':'+ctx.matchId)return;
  pairBar.replaceChildren();
  const label=document.createElement('span');
  label.style.cssText='color:var(--gold);font-size:13px;overflow-wrap:anywhere';
  label.style.whiteSpace='pre-line';
  label.textContent='待确认\n'+c.seats.map(p=>p.name+' → '+(c.accounts[p.steamId]||'')+' '+p.steamId).join('\n');
  label.title=c.seats.map(p=>p.name+' → '+p.steamId).join(' / ');
  pairBar.append(label);
  for(const swap of [true,false]){
   const b=document.createElement('button');
   b.textContent=swap?'交换 SteamID':'确认 SteamID';
   b.title=swap?'交换两位队友的账号并确认保存':'按当前对应保存两位队友的账号';
   b.onclick=async()=>{
    if(state.records.some(r=>r.identity==='队友'&&r.steamId)){toast('已有账号关联，请刷新后核对');return}
    const original=c.seats.map(p=>p.steamId);
    try{
     await flush();
     if(pendingPair?.match!==c.match||liveReviewContext!==ctx)return;
     parkedList=null;
     send('bind',{match:c.match,original,ids:swap?[...original].reverse():original})
    }catch(e){toast(e.message)}
   };
   pairBar.append(b)
  }
  const actions=get('evidence').parentElement;
  actions.style.flexWrap='wrap';
  pairBar.style.flexBasis='100%';
  actions.prepend(pairBar)
 }
 window.addEventListener('nea-route',drawPair);
 function update(v){
  document.body.classList.toggle('deskLight',v.theme==='light');
  const c=v.candidates;
  const proposal=c?.tentative?c:null;
  if(JSON.stringify(proposal)!==JSON.stringify(pendingPair)){pendingPair=proposal;drawPair()}
  get('deskConnect').textContent=v.connection;get('deskConnect').disabled=v.busy;
  get('deskToggle').textContent=v.visible?'隐藏浮窗':'显示浮窗';
  get('deskMode').textContent=v.allFields?'仅显示已选':'显示全部';
  const apiInput=get('deskApi');apiInput.placeholder=v.hasKey?'已保存，可直接修改或清空清除':'尚未填写，粘贴后自动保存';
  if(document.activeElement!==apiInput&&typeof v.apiKey==='string'){apiInput.value=v.apiKey;lastApiSent=v.apiKey.trim();}
  for(const el of content.querySelectorAll('[data-status]')){const k=el.dataset.status;el.textContent=k==='path_var'?(v[k]?'当前存档：'+v[k]:''):v[k];}
  for(const el of content.querySelectorAll('[data-pref]')){
   const k=el.dataset.pref;
   if(k==='library_var'&&el.dataset.items!==JSON.stringify(v.libraries)){
    el.innerHTML=opts(v.libraries);el.dataset.items=JSON.stringify(v.libraries);
   }
   if(el.type==='checkbox')el.checked=k in config.fields?v.fields.includes(k):v[k==='closeToTray'?'tray':k];
   else if(el!==document.activeElement)el.value=v[k==='desktopTheme'?'theme':k];
  }
  if(!keysModified)for(const el of content.querySelectorAll('[data-hot]')){
   const k=el.dataset.hot,[key,...pads]=el.querySelectorAll('select');
   for(const x of el.querySelectorAll('input'))x.checked=v.keyboard[k].modifiers.includes(x.value);
   key.value=v.keyboard[k].key;pads.forEach((x,i)=>x.value=v.pads[k][i]||'');
  }
 }
 content.onchange=e=>{
  const el=e.target,k=el.dataset.pref;if(el.closest('[data-hot]'))keysModified=true;
  if(!k)return;
  if(el.type==='number'&&(!el.value||!el.checkValidity())){el.reportValidity();return}
  send('change',{name:k,value:el.type==='checkbox'?el.checked:el.type==='number'?el.valueAsNumber:el.value})
 };
 content.addEventListener('change',e=>{if(e.target.matches?.('[data-archive-mode],[data-archive-count]'))saveArchiveScope()});
  content.onclick=e=>{if(e.target.dataset.action)send(e.target.dataset.action)};
  get('aboutContent').addEventListener('click',e=>{if(e.target.dataset.action)send(e.target.dataset.action)});
  get('deskClose').onclick=()=>panel.close();
  get('deskSettings').onclick=()=>show(0);get('deskAbout').onclick=()=>{if(panel.open)panel.close();get('deskAboutDialog').showModal()};
  get('deskAboutClose').onclick=()=>get('deskAboutDialog').close();
 get('deskConnect').onclick=()=>send('connect');get('deskToggle').onclick=()=>send('toggle');
 get('deskHome').onclick=()=>navigate('/?library=all');
 function navigate(path){
  routes=routes.then(async()=>{await reviewerReady;while(state.navigating||reviewerBusy||updating)await new Promise(r=>setTimeout(r,80));await reviewerNavigate(path)}).catch(e=>toast(e.message))
 }
 let pendingJsonFile=null;
 window.desktopChooseJsonFile=(title='选择 JSON 文件')=>new Promise((resolve,reject)=>{
  if(pendingJsonFile){pendingJsonFile.resolve(null);pendingJsonFile=null;}
  pendingJsonFile={resolve,reject};
  send('chooseJsonFile',{title});
 });
 bridge.addEventListener('message',async({data:m})=>{
  if(m.jsonFile&&pendingJsonFile){const p=pendingJsonFile;pendingJsonFile=null;p.resolve(m.jsonFile)}
  if(m.jsonFileCancelled&&pendingJsonFile){const p=pendingJsonFile;pendingJsonFile=null;p.resolve(null)}
  if(m.jsonFileError&&pendingJsonFile){const p=pendingJsonFile;pendingJsonFile=null;p.reject(new Error(m.jsonFileError))}
  if(m.config)build(m.config);
  if(m.status&&config)update(m.status);
  if(m.path)navigate(m.path);
  if(m.message){if(m.message==='已保存本场队友对应')toast(m.message);if(m.message==='已应用快捷键')keysModified=false;note(m.message)}
  if(m.quit){
   try{await flush();send('exit')}catch(e){note(e.message)}
  }
 });
 // Reuse the same editors and close handlers on every section.
 for(const [id,active,close] of [['details','viewStatistics','closeDetails'],['ruleEditorDialog','openRules','closeRuleEditor'],['dataManagementDialog','openDataManagement','closeDataManagement'],['desktopSettings','deskSettings','deskClose'],['deskAboutDialog','deskAbout','deskAboutClose']]){
  const dialog=get(id),head=dialog.querySelector('.dialog-head');
  const bar=document.createElement('nav');bar.className='deskSections';
  for(const el of nav.children){
   const b=document.createElement('button');b.textContent=el.textContent;
   b.dataset.target=el.id;
   b.onclick=()=>{
    if(dialog===panel&&['deskSettings','deskAbout'].includes(el.id)){el.click();return}
    if(el.id===active)return;
    get(close).click();
    if(!dialog.open&&el.id!=='deskHome')el.click();
   };
   bar.append(b)
  }
  head.insertBefore(bar,head.lastElementChild);
  const paint=()=>{
   for(const b of bar.children){
    const el=get(b.dataset.target);
    b.hidden=el.hidden;
    b.classList.toggle('selected',el.id===active)
   }
  };
  new MutationObserver(paint).observe(dialog,{attributes:true,attributeFilter:['open']});
  if(dialog===panel)new MutationObserver(paint).observe(head.querySelector('h2'),{childList:true});
 }
 send('ready');
});
