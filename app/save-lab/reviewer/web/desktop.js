// Native controls are intentionally absent from ordinary browser sessions.
document.addEventListener('DOMContentLoaded',()=>{
 const bridge=window.chrome?.webview;
 if(!bridge)return;
 const get=id=>document.getElementById(id);
 const send=(action,extra={})=>bridge.postMessage({action,...extra});
 const btn=(id,text)=>'<button type="button" id="'+id+'">'+text+'</button>';
 const check=(key,name)=>'<label><input type="checkbox" data-pref="'+key+'">'+esc(name)+'</label>';
 const number=(key,name,min,max,step=1)=>'<label>'+name+' <input type="number" min="'+min+'" max="'+max+'" step="'+step+'" data-pref="'+key+'"></label>';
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
 const panel=get('desktopSettings'),content=get('deskContent'),aside=panel.querySelector('aside');
 const tabs=['常规','游戏与存档','浮窗','快捷键','网络与 Steam','关于'];
 let config,keysModified=false,noticeTimer;
 function note(text){
  if(!panel.open){toast(text);return}
  get('deskNotice').textContent=text;clearTimeout(noticeTimer);
  noticeTimer=setTimeout(()=>get('deskNotice').textContent='',4000);
 }
 function select(i){
  [...content.children].forEach((x,j)=>x.hidden=i!==j);
  [...aside.children].forEach((x,j)=>x.classList.toggle('selected',i===j));
  panel.querySelector('h2').textContent=i===5?'关于':'设置';content.scrollTop=0;
 }
 function show(i){select(i);if(!panel.open)panel.showModal()}
 function build(c){
  config=c;keysModified=false;
  aside.innerHTML=tabs.map((x,i)=>btn('deskPage'+i,x)).join('');
  tabs.forEach((x,i)=>get('deskPage'+i).onclick=()=>select(i));
  const fields=names=>names.map(k=>check(k,c.fields[k])).join('');
  const status=keys=>keys.map(k=>'<p data-status="'+k+'"></p>').join('');
  const hotkeys=Object.entries(c.actions).map(([id,label])=>'<fieldset data-hot="'+id+'"><legend>'+esc(label)+'</legend><div>键盘 '+c.mods.map(x=>'<label><input type="checkbox" value="'+x+'">'+x+'</label>').join(' + ')+' + <select>'+opts(c.keys)+'</select></div><div>手柄 '+[0,1,2].map(()=>'<select>'+opts(['',...c.pads])+'</select>').join(' + ')+'</div></fieldset>').join('');
  content.innerHTML=`
  <section><h3>窗口</h3><label>界面主题 <select data-pref="desktopTheme"><option value="dark">深色</option><option value="light">浅色</option></select></label>
   ${check('closeToTray','点击关闭时最小化到系统托盘')}
   <h3>使用提示</h3><p>启动缩放为 80%。按住 Ctrl 滚动鼠标滚轮可缩放整个界面。拖动左侧滚动条可直接跳到任意位置，顶部是最新记录。</p><h3>运行状态</h3>${status(['status','capture_status','audit_status','archive_status'])}
   <button data-action="quit">退出出击档案</button>
  </section>
  <section hidden><h3>账号与存档</h3>${status(['steam_account_label','save_account_label','path_var'])}
   ${check('auto_save_account','跟随 Steam 登录账号自动切换存档')}<button data-action="browse">选择固定存档</button>
   <h3>归档设置</h3>${check('auto','存档变化时自动检测遗物')}${check('archive_auto','对局结束后自动归档')}
   <p><label>默认归档库 <select data-pref="library_var"></select></label> <button id="deskImport">导入与同步设置</button></p>
   ${status(['archive_status'])}<div id="deskBind"></div><button data-action="swap">交换本局队友 Steam 顺序</button>
  </section>
  <section hidden><h3>外观</h3><p>${check('hideOverlayOnFocus','主窗口在前台时暂时隐藏浮窗')}</p><div class="deskGrid">
   ${number('width_limit','最大宽度',320,1600)}${number('font_size','字体大小',10,32,.25)}
   ${number('text_percent','文字不透明度 %',0,100)}${number('bar_percent','颜色条不透明度 %',0,100)}${number('background_percent','背景不透明度 %',0,100)}
   ${check('outline_var','文字描边')}${number('outline_width','描边宽度',0,2,.05)}${check('colored_ping_var','彩色 Ping')}
   </div><p><button id="deskMode">显示全部</button></p><h3>已选项目 · 第一行</h3>${fields(['styles','ce','playtime','etwPing','quality'])}
   <h3>第二行</h3>${fields(['steam','encounters','historyCe','friends','notes'])}
   <h3>浮窗操作</h3><p>点击“最近一场／进行中对局”打开本场战果。点击 Steam 昵称打开玩家主页。点击“同场 N 次”查看该账号的全部记录。拖动空白区域移动浮窗。</p>
  </section>
  <section hidden>${hotkeys}<button class="primary" id="deskKeys">应用快捷键</button></section>
  <section hidden><h3>打开 Steam 主页</h3><select data-pref="profileTarget" aria-label="打开 Steam 主页"><option value="auto">游戏内优先，其次 Steam 客户端、浏览器</option><option value="steam">Steam 客户端优先，其次浏览器</option><option value="browser">始终使用浏览器</option></select><h3>Steam Web API Key</h3><p>好友关系推测需要 API Key。未发现关系时不显示。</p>
   <input id="deskApi" type="password" autocomplete="off" maxlength="128"> <button id="deskSaveApi">保存并查询</button> <button id="deskClearApi">清除</button>
   <h3>网络指标</h3><p>Ping 是数据发到对方再返回本机所需的时间，单位为毫秒，显示最近一次有效测量值。</p>
   <p>连接质量 = 1 ÷ (1 + 0.01 × √[(10 × ΣPing² − (ΣPing)²) ÷ 100])</p>
   <p>使用最近 10 次有效 Ping，以小数显示。</p><button data-action="logs">打开网络日志</button>
  </section>
  <section hidden><h2>黑夜君临 · 出击档案</h2><p>Nightreign Expedition Archive　v${esc(c.info.version)}</p>
   <a target="_blank" rel="noopener" href="https://github.com/DK95827/Nightreign-Expedition-Archive">GitHub 项目主页 ↗</a>
   <h3>致谢与第三方组件</h3><p>部分 Steam 连接识别、网络测量与浮窗绘制参考或改编自 <a target="_blank" href="https://github.com/tremwil/SteamP2PInfo">SteamP2PInfo</a>（MIT）。<br>© 2022 William Tremblay · © 2026 HiKi</p>
   <p>游戏内消息解码使用了 <a target="_blank" rel="noopener" href="https://github.com/Smiunion/Omnitreign">Omnitreign</a> 的解码组件，感谢 Smillick 及项目贡献者。</p>
   <p>桌面窗口使用 Microsoft Edge WebView2。</p><button data-action="licenses">第三方说明与许可证</button>
   <h3>免责声明</h3><p>本软件为非官方社区工具，与游戏开发商、发行商及 Valve 无关联。仅供个人记录与学习交流。工具读取本地存档和 Steam 连接信息，不修改游戏存档，不自动操作游戏。</p><p>CE 标签来自规则推断或用户标记，可能误判或漏判，不代表官方认定。请勿据此骚扰或公开指控玩家。请遵守游戏与 Steam 的使用规则，妥善保管数据及 API Key。</p>
  </section>`;
  get('deskMode').onclick=()=>send('mode');
  get('deskImport').onclick=()=>{panel.close();get('importSave').click()};
  get('deskSaveApi').onclick=()=>{if(get('deskApi').value.trim()){send('key',{value:get('deskApi').value});get('deskApi').value=''}};
  get('deskClearApi').onclick=()=>{if(confirm('清除保存的 Steam Web API Key？'))send('key',{value:''})};
  get('deskKeys').onclick=()=>{
   const keyboard={},pads={};
   for(const el of content.querySelectorAll('[data-hot]')){
    const id=el.dataset.hot,[key,...parts]=el.querySelectorAll('select');
    keyboard[id]={modifiers:[...el.querySelectorAll('input:checked')].map(x=>x.value),key:key.value};
    pads[id]=parts.map(x=>x.value).filter(Boolean)
   }
   send('keys',{keyboard,pads});
  };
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
  const box=get('deskBind'),c=v.candidates;
  const proposal=c?.tentative?c:null;
  if(JSON.stringify(proposal)!==JSON.stringify(pendingPair)){pendingPair=proposal;drawPair()}
  if(box.dataset.key!==JSON.stringify(c)){
   box.dataset.key=JSON.stringify(c);box.replaceChildren();
   if(c&&!c.tentative){
    const ids=Object.keys(c.accounts);
    const name=p=>p.color+'色 · '+p.name;
    const account=id=>c.accounts[id]+' '+id;
    box.innerHTML='<h3>本场队友对应</h3><p>未取得队员编号，请先核对游戏内主页。</p>';
    const label=document.createElement('label'),sel=document.createElement('select');
    label.textContent=name(c.seats[0]);label.append(sel);box.append(label);
    sel.add(new Option('选择 Steam 账号',''));
    for(const id of ids)sel.add(new Option(account(id),id));
    const b=document.createElement('button');b.textContent='确认两位队友';box.append(b);
    b.onclick=()=>{
     if(!sel.value)return;
     const pair=[sel.value,ids.find(x=>x!==sel.value)];
     if(confirm(c.seats.map((p,i)=>name(p)+' → '+account(pair[i])).join('\n')))send('bind',{match:c.match,ids:pair})
    }
   }
  }
  get('deskConnect').textContent=v.connection;get('deskConnect').disabled=v.busy;
  get('deskToggle').textContent=v.visible?'隐藏浮窗':'显示浮窗';
  get('deskMode').textContent=v.allFields?'仅显示已选':'显示全部';
  get('deskApi').placeholder=v.hasKey?'已保存，可输入新密钥替换':'尚未填写';
  for(const el of content.querySelectorAll('[data-status]'))el.textContent=v[el.dataset.status];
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
 content.onclick=e=>{if(e.target.dataset.action)send(e.target.dataset.action)};
 get('deskClose').onclick=()=>panel.close();
 get('deskSettings').onclick=()=>show(0);get('deskAbout').onclick=()=>show(5);
 get('deskConnect').onclick=()=>send('connect');get('deskToggle').onclick=()=>send('toggle');
 get('deskHome').onclick=()=>navigate('/?library=all');
 function navigate(path){
  if(get('ruleEditorDialog').open&&!confirm('离开当前规则编辑页面？未保存的修改会丢失。'))return;
  routes=routes.then(async()=>{await reviewerReady;while(state.navigating||reviewerBusy||updating)await new Promise(r=>setTimeout(r,80));await reviewerNavigate(path)}).catch(e=>toast(e.message))
 }
 bridge.addEventListener('message',async({data:m})=>{
  if(m.config)build(m.config);
  if(m.status&&config)update(m.status);
  if(m.path)navigate(m.path);
  if(m.message){if(m.message==='已保存本场队友对应')toast(m.message);if(m.message==='已应用快捷键')keysModified=false;note(m.message)}
  if(m.quit){
   if(get('ruleEditorDialog').open&&!confirm('退出将放弃尚未保存的规则修改，继续退出？'))return;
   try{await flush();send('exit')}catch(e){note(e.message)}
  }
 });
 // Reuse the same editors and close handlers on every section.
 for(const [id,active,close] of [['details','viewStatistics','closeDetails'],['ruleEditorDialog','openRules','closeRuleEditor'],['dataManagementDialog','openDataManagement','closeDataManagement'],['desktopSettings','deskSettings','deskClose']]){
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
    b.classList.toggle('selected',el.id===(dialog===panel&&panel.querySelector('h2').textContent==='关于'?'deskAbout':active))
   }
  };
  new MutationObserver(paint).observe(dialog,{attributes:true,attributeFilter:['open']});
  if(dialog===panel)new MutationObserver(paint).observe(head.querySelector('h2'),{childList:true});
 }
 send('ready');
});
