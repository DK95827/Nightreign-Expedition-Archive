/* Structured rules editor. No code evaluation; previews operate on copies. */
const RULE_CATEGORIES=[['magic','魔法'],['incantation','祷告'],['weapon','武器'],['other','其他']];
const ruleEditor={config:null,etag:'',selected:'',tab:'styles',busy:false,foundTypes:[],jobChangeTerms:{}};
const ruleLines=value=>String(value||'').split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
function ruleSelect(options,value,cls){return `<select class="${cls}">${options.map(([id,label])=>`<option value="${esc(id)}" ${value===id?'selected':''}>${esc(label)}</option>`).join('')}</select>`;}
function emptyCondition(kind='terms'){
 if(kind==='found')return {kind:'found',name:'',minimum:1,foundType:(ruleEditor.foundTypes||[])[0]||''};
 if(kind==='weapon')return {kind:'weapon',name:'',minimum:1,nameContains:'',skill:'',weaponType:''};
 return {kind:'terms',name:'',minimum:1,source:'遗物',mode:'total',words:[]};
}
function keywordOnlyConditions(config){
 for(const group of Object.values(config.styles||{}))for(const branch of group.branches||[])for(const c of branch.conditions||[]){
  if(c.kind!=='terms')continue;const converted=(c.specials||[]).map(k=>({direct_hp:'提升血量上限',physical_dr2:'物理减伤率+2'})[k]).filter(Boolean);c.words=[...new Set([...(c.words||[]),...converted])];delete c.specials;
 }
 return config;
}
function styleCategoryOf(label){
 const catalog=ruleEditor.config?.styleCatalog||{};
 return (catalog.magic||[]).includes(label)?'magic':(catalog.incantation||[]).includes(label)?'incantation':(catalog.weapon||[]).includes(label)?'weapon':'other';
}
function compareKeys(a,b){for(let i=0;i<Math.max(a.length,b.length);i++){const d=(Number(a[i])||0)-(Number(b[i])||0);if(d)return d;}return 0;}
function branchSortKey(branch,index=0){return [branch.onlyEmpty?1:0,Number(branch.order)||0,index];}
function styleSortKey(group){const branches=(group.branches||[]).map((branch,index)=>branchSortKey(branch,index));return branches.length?branches.sort(compareKeys)[0]:[1,0,0];}
function orderedStyleGroups(){
 return Object.values(ruleEditor.config.styles||{}).sort((a,b)=>RULE_CATEGORIES.findIndex(([key])=>key===styleCategoryOf(a.label))-RULE_CATEGORIES.findIndex(([key])=>key===styleCategoryOf(b.label))||compareKeys(styleSortKey(a),styleSortKey(b))||a.label.localeCompare(b.label,'zh-CN')||a.id.localeCompare(b.id));
}
function styleRowsHtml(){
 const groups=orderedStyleGroups(),byCategory={magic:[],incantation:[],weapon:[],other:[]};for(const group of groups)byCategory[styleCategoryOf(group.label)].push(group);
 const sections=[[...byCategory.magic,...byCategory.incantation],byCategory.weapon,byCategory.other];
 let html='';
 for(const list of sections){
  if(!list.length)continue;
  html+='<div class="rule-display-group">';
  for(const group of list){
   const branches=group.branches||[],enabled=branches.some(branch=>branch.enabled);
   html+=`<button class="rule-list-row ${group.id===ruleEditor.selected?'selected':''}" data-rule-id="${esc(group.id)}"><span>${enabled?'●':'○'} ${esc(group.id)}</span><strong>${esc(group.label)}</strong><small>${branches.length} 个判定分支</small></button>`;
  }
  html+='</div>';
 }
 return html;
}
function foundTypeChoices(current){
 const names=[...(ruleEditor.foundTypes||[])];if(current&&!names.includes(current))names.unshift(current);
 if(!names.length)return '<option value="">未配置找到类武器类别</option>';
  return names.map(name=>`<option value="${esc(name)}" ${name===current?'selected':''}>${esc(name)}</option>`).join('');
}
function ruleCondition(c,i){
 const kind=c.kind||'terms';
 const minimum=kind==='found'?'':`<label>至少<input class="condition-min" type="number" min="1" max="99" value="${esc(c.minimum??1)}"></label>`;
 const fields=kind==='terms'
  ?`<div class="rule-field-row">${ruleSelect(['全部','遗物','武器','护符','装备'].map(v=>[v,v==='装备'?'武器＋护符':v]),c.source||'遗物','condition-source')}${ruleSelect([['total','多个关键词合计次数'],['any','任一关键词单独达到次数']],c.mode||'total','condition-mode')}</div><label>关键词（每行一个；同一词条仅计一次）<textarea class="condition-words" aria-label="关键词（每行一个；同一词条仅计一次）" rows="3">${esc((c.words||[]).join('\n'))}</textarea></label>`
  :kind==='weapon'
   ?`<label>同一把武器名称包含<input class="condition-weapon-name" value="${esc(c.nameContains||'')}"></label><label>同一把武器的战技（精确匹配）<input class="condition-skill" value="${esc(c.skill||'')}"></label><label>武器类型${ruleSelect([['','不限定'],...(ruleEditor.foundTypes||['大剑']).map(t=>[t,t])],c.weaponType||'','condition-type')}</label>`
   :`<label>找到的武器类别<select class="condition-found">${foundTypeChoices(c.foundType||'')}</select></label><p class="hint">只使用遗物中最早出现的找到类词条。</p>`;
 return `<fieldset class="rule-condition" data-index="${i}"><legend>条件 ${i+1}</legend><div class="rule-field-row">${ruleSelect([['terms','正面词条'],['weapon','武器名称／战技／类型'],['found','找到类武器']],kind,'condition-kind')}${minimum}<button type="button" class="remove-condition">删除条件</button></div><label>条件说明名称<input class="condition-name" value="${esc(c.name||'')}" placeholder="用于解释中的条件名称"></label>${fields}</fieldset>`;
}
function roleJobChangeHtml(branch,roles){
 const requirements=branch.jobChangeRequirements||{};
 const blocks=ruleEditor.roles.map(role=>{
  const terms=(ruleEditor.jobChangeTerms||{})[role]||[];
  if(!terms.length)return '';
  const selected=new Set(requirements[role]||[]);
  const options=terms.map(term=>{
   const label=term.startsWith('【'+role+'】')?term.slice(role.length+2):term;
   return `<label title="${esc(term)}"><input type="checkbox" class="role-job-term" value="${esc(term)}" ${selected.has(term)?'checked':''}>${esc(label)}</label>`;
  }).join('');
  return `<div class="role-job-change" data-role="${esc(role)}" ${roles.has(role)?'':'hidden'}><div class="role-job-change-title">${esc(role)}</div><div class="rule-roles">${options}</div></div>`;
 }).filter(Boolean).join('');
 return `<div class="role-job-change-panel"><div class="role-job-change-heading">转职词条要求（可选）</div><p class="hint">只对已勾选角色生效；请先勾选角色，再选择该角色必须的转职词条（可勾 1～2 条，勾选的词条均需具备；不勾选表示不额外要求）。</p>${blocks}</div>`;
}
function branchHtml(branch,index){
 const roles=new Set(branch.roles||[]),conditions=(branch.conditions||[]).map(ruleCondition).join('');
 return `<fieldset class="rule-branch" data-index="${index}"><legend>判定分支 ${index+1}</legend><div class="rule-field-row"><label><input class="branch-enabled" type="checkbox" ${branch.enabled?'checked':''}>启用</label><label><input class="branch-only-empty" type="checkbox" ${branch.onlyEmpty?'checked':''}>仅补空</label><label>执行顺序<input class="branch-order" type="number" min="-100000" max="100000" value="${esc(branch.order)}"></label><button type="button" class="branch-remove">删除分支</button></div><label>角色范围（不勾选表示全部）</label><div class="rule-roles branch-roles">${ruleEditor.roles.map(role=>`<label><input type="checkbox" class="branch-role" value="${esc(role)}" ${roles.has(role)?'checked':''}>${esc(role)}</label>`).join('')}</div>${roleJobChangeHtml(branch,roles)}<label>条件关系${ruleSelect([['all','所有条件同时满足（和）'],['any','任意条件满足（或）']],branch.join||'all','branch-join')}</label><div class="branch-conditions">${conditions}</div><button type="button" class="branch-add-condition">＋ 添加条件</button><details class="rule-restrictions"><summary>排除流派</summary><label>已存在以下流派名或完整标签时不触发（每行一个；只填流派名时匹配该流派的任意角色）<textarea class="branch-excludes" rows="2">${esc((branch.excludeTags||[]).join('\n'))}</textarea></label></details><label>判断依据说明<textarea class="branch-description" aria-label="判断依据说明" rows="3" placeholder="留空则按条件和实际命中数自动生成">${esc(humanTemplate(branch.description||''))}</textarea></label></fieldset>`;
}
function styleFormHtml(row){
 return `<div class="rule-field-row"><label>流派编号<input id="ruleId" value="${esc(row.id)}"></label><label>流派名称<input id="ruleLabel" value="${esc(row.label)}"></label></div><p class="hint">同名流派已合并。每个判定分支独立设置角色、条件、启用、执行顺序和仅补空；任一分支满足即输出该流派。</p><div id="ruleBranches" class="rule-branches">${(row.branches||[]).map(branchHtml).join('')}</div><button type="button" id="ruleAddBranch">＋ 添加判定分支</button><p class="hint">执行顺序和“仅补空”写在分支上。左侧“流派名录”决定列表的分组；改名后要换组，请在左侧名录中增删名称。说明留空会自动列出条件和命中次数，可用【完整条件】、【角色】、【武器类别】、【条件1命中次数】等变量。</p>`;
}
function defaultBranch(){
 const orders=Object.values(ruleEditor.config.styles||{}).flatMap(group=>(group.branches||[]).map(branch=>Number(branch.order)||0));
 return {enabled:true,order:Math.min(99999,Math.max(0,...orders)+10),onlyEmpty:false,roles:[],jobChangeRequirements:{},excludeTags:[],join:'all',conditions:[emptyCondition('terms')],description:''};
}
function uniqueStyleLabel(base='新流派'){
 const labels=new Set(Object.values(ruleEditor.config.styles||{}).map(group=>group.label));let label=base,n=1;
 while(labels.has(label))label=base+(++n);return label;
}
function newStyleId(){let id='U'+Date.now().toString(36),n=1;while(ruleEditor.config.styles[id])id='U'+Date.now().toString(36)+(++n);return id;}
function renderRuleEditor(){
 const config=ruleEditor.config,dialog=$('ruleEditorDialog'),effective=ruleEditor.tab==='effective';
 if(!config)return;
 for(const el of [...dialog.children]){if(el.classList.contains('dialog-head')||el.querySelector('[data-rule-tab]'))continue;el.hidden=effective?el.id!=='effectivePanel':el.id==='effectivePanel';}
 document.querySelectorAll('[data-rule-tab]').forEach(button=>button.classList.toggle('selected',button.dataset.ruleTab===ruleEditor.tab));
 if(effective)return;
 const layout=dialog.querySelector('.rule-editor-layout');
 renderCePolicyControls('ruleAutoControls',ruleEditor.tab==='styles'?['styles']:[],layout);
 $('ruleRecalculate').hidden=ruleEditor.tab!=='styles';
 $('ruleAdd').hidden=ruleEditor.tab!=='styles';$('ruleDelete').hidden=ruleEditor.tab!=='styles';
 $('styleCatalogMagic').value=((config.styleCatalog||{}).magic||[]).join('\n');
 $('styleCatalogIncantation').value=((config.styleCatalog||{}).incantation||[]).join('\n');
 $('styleCatalogWeapon').value=((config.styleCatalog||{}).weapon||[]).join('\n');
 if(!config.styles?.[ruleEditor.selected])ruleEditor.selected=orderedStyleGroups()[0]?.id||'';
 $('ruleRows').innerHTML=styleRowsHtml();const row=config.styles?.[ruleEditor.selected];if(!row){$('ruleForm').innerHTML='暂无流派';return;}
 $('ruleForm').innerHTML=styleFormHtml(row);
}
function collectRuleForm(){
 if(!ruleEditor.config||ruleEditor.tab==='effective')return;
 if(ruleEditor.tab!=='styles')return;
 const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;
 const styleCatalog=ruleEditor.config.styleCatalog||(ruleEditor.config.styleCatalog={magic:[],incantation:[],weapon:[]});
 styleCatalog.magic=ruleLines($('styleCatalogMagic').value);styleCatalog.incantation=ruleLines($('styleCatalogIncantation').value);styleCatalog.weapon=ruleLines($('styleCatalogWeapon').value);
 const nextId=$('ruleId').value.trim();if(!/^[A-Za-z0-9_-]{1,50}$/.test(nextId))throw Error('编号限1～50位字母、数字、下划线或短横线');
 if(nextId!==row.id){if(ruleEditor.config.styles[nextId])throw Error('流派编号已存在');delete ruleEditor.config.styles[row.id];row.id=nextId;ruleEditor.config.styles[nextId]=row;ruleEditor.selected=nextId;}
 row.label=$('ruleLabel').value.trim();
 row.branches=[...document.querySelectorAll('#ruleBranches .rule-branch')].map(el=>{
  const conditions=[...el.querySelectorAll('.rule-condition')].map(condition=>{
   const kind=condition.querySelector('.condition-kind').value,item={kind,name:condition.querySelector('.condition-name').value,minimum:kind==='found'?1:Number(condition.querySelector('.condition-min')?.value)};
   if(kind==='terms')Object.assign(item,{source:condition.querySelector('.condition-source')?.value||'',mode:condition.querySelector('.condition-mode')?.value||'',words:ruleLines(condition.querySelector('.condition-words')?.value)});
   else if(kind==='weapon')Object.assign(item,{nameContains:condition.querySelector('.condition-weapon-name')?.value||'',skill:condition.querySelector('.condition-skill')?.value||'',weaponType:condition.querySelector('.condition-type')?.value||''});
   else item.foundType=condition.querySelector('.condition-found')?.value||'';
   return item;
  });
   const roles=[...el.querySelectorAll('.branch-role:checked')].map(e=>e.value),jobChangeRequirements={};
   for(const block of el.querySelectorAll('.role-job-change')){const role=block.dataset.role;if(!roles.includes(role))continue;const selected=[...block.querySelectorAll('.role-job-term:checked')].map(e=>e.value);if(selected.length)jobChangeRequirements[role]=selected;}
   return {enabled:el.querySelector('.branch-enabled').checked,onlyEmpty:el.querySelector('.branch-only-empty').checked,order:Number(el.querySelector('.branch-order').value),roles,jobChangeRequirements,excludeTags:ruleLines(el.querySelector('.branch-excludes').value),join:el.querySelector('.branch-join').value,conditions,description:engineTemplate(el.querySelector('.branch-description').value)};
 });
}
async function openRuleEditor(tab='styles'){const dialog=$('ruleEditorDialog');if(!dialog.open){$('ruleEditorStatus').textContent='正在读取规则…';dialog.showModal();}await flush();await refreshCePolicy();const data=await api('/api/rules');Object.assign(ruleEditor,{config:keywordOnlyConditions(data.config),etag:data.etag,roles:data.roles,foundTypes:data.foundTypes||[],jobChangeTerms:data.jobChangeTerms||{},tab:['styles','effective'].includes(tab)?tab:'styles',selected:''});renderRuleEditor();$('ruleEditorStatus').textContent='保存后用于新导入和局内检测；已有人工标签及CE判断不自动覆盖。';if(!dialog.open)dialog.showModal();if(ruleEditor.tab==='effective')await openEffectiveEditor();}
$('openRules').onclick=()=>openRuleEditor().catch(e=>toast(e.message));
$('ruleRows').onclick=e=>{const button=e.target.closest('[data-rule-id]');if(!button)return;try{collectRuleForm();ruleEditor.selected=button.dataset.ruleId;renderRuleEditor()}catch(err){$('ruleEditorStatus').textContent=err.message}};
for(const button of document.querySelectorAll('[data-rule-tab]'))button.onclick=async()=>{try{collectRuleForm();ruleEditor.tab=button.dataset.ruleTab;ruleEditor.selected='';renderRuleEditor();if(ruleEditor.tab==='effective')await openEffectiveEditor()}catch(err){$('ruleEditorStatus').textContent=err.message}};
$('ruleAdd').onclick=()=>{try{collectRuleForm();const id=newStyleId();ruleEditor.config.styles[id]={id,label:uniqueStyleLabel(),branches:[defaultBranch()]};ruleEditor.selected=id;renderRuleEditor();$('ruleRows').querySelector('.selected')?.scrollIntoView({block:'nearest'});$('ruleLabel').focus()}catch(err){$('ruleEditorStatus').textContent=err.message}};
$('ruleDelete').onclick=()=>{try{collectRuleForm();const ids=Object.keys(ruleEditor.config.styles||{});if(ids.length<=1)throw Error('至少保留一个流派');delete ruleEditor.config.styles[ruleEditor.selected];ruleEditor.selected=orderedStyleGroups()[0]?.id||'';renderRuleEditor()}catch(err){$('ruleEditorStatus').textContent=err.message}};
 $('ruleSave').onclick=async()=>{try{collectRuleForm();$('ruleSave').disabled=true;const data=await api('/api/rules/save',{config:ruleEditor.config,etag:ruleEditor.etag});Object.assign(ruleEditor,{config:keywordOnlyConditions(data.config),etag:data.etag,foundTypes:data.foundTypes||ruleEditor.foundTypes,jobChangeTerms:data.jobChangeTerms||ruleEditor.jobChangeTerms});if(data.config?.styleCatalog){state.styleCatalog=data.config.styleCatalog;state.renderedFilterKey='';if(typeof renderStyleFilter==='function')renderStyleFilter();}renderRuleEditor();$('ruleEditorStatus').textContent='规则已保存；新导入和局内检测自动使用。更新已有系统初始判定请点对应按钮。';recordCache.clear();}catch(err){$('ruleEditorStatus').textContent='未保存：'+err.message}finally{$('ruleSave').disabled=false}};
function showRulePreviewModal(title,html){const d=$('rulePreviewDialog');if(!d){$('rulePreviewResult').innerHTML=html;return;}$('rulePreviewTitle').textContent=title;$('rulePreviewBody').innerHTML=html;$('rulePreviewBody').scrollTop=0;if(!d.open)d.showModal();}
if($('closeRulePreview'))$('closeRulePreview').onclick=()=>$('rulePreviewDialog').close();
$('rulePreview').onclick=async()=>{try{collectRuleForm();$('rulePreview').disabled=true;const result=await api('/api/rules/preview',{config:ruleEditor.config,recordId:state.current?.id});showRulePreviewModal('流派判别试算结果',`<h3>${esc(result.name)} · ${esc(result.role)} · ${esc(result.tags.join('、')||'未匹配流派')}</h3>${result.evidence.map(e=>`<p><strong>${esc(e.tag)}</strong> ${esc(e.rule)}</p><pre>${esc(e.text)}</pre>`).join('')||'<p class="hint">当前配装未命中任何流派规则。</p>'}`);}catch(err){$('ruleEditorStatus').textContent=err.message}finally{$('rulePreview').disabled=false}};
let ruleRecalcBusy=false;
if($('ruleRecalcDialog'))$('ruleRecalcDialog').addEventListener('cancel',e=>{if(ruleRecalcBusy)e.preventDefault();});
if($('closeRuleRecalc'))$('closeRuleRecalc').onclick=()=>{if(!ruleRecalcBusy)$('ruleRecalcDialog').close();};
$('ruleRecalculate').onclick=async()=>{try{collectRuleForm();if(JSON.stringify(ruleEditor.config)!==JSON.stringify((await api('/api/rules')).config))throw Error('请先保存规则，再更新已有判定');const d=$('ruleRecalcDialog');if(d){const first=d.querySelector('input[name="ruleRecalcMode"][value="initials"]');if(first)first.checked=true;d.querySelectorAll('input[name="ruleRecalcMode"]').forEach(el=>el.disabled=false);$('closeRuleRecalc').disabled=false;$('closeRuleRecalc').textContent='取消';$('confirmRuleRecalc').disabled=false;$('confirmRuleRecalc').hidden=false;$('ruleRecalcProgress').textContent='';d.showModal();return;}}catch(err){$('ruleEditorStatus').textContent=err.message}};
if($('confirmRuleRecalc'))$('confirmRuleRecalc').onclick=async()=>{
 const d=$('ruleRecalcDialog'),prog=$('ruleRecalcProgress'),closeBtn=$('closeRuleRecalc'),confirmBtn=$('confirmRuleRecalc');
 const overwrite=d?.querySelector('input[name="ruleRecalcMode"]:checked')?.value==='overwrite';
 ruleRecalcBusy=true;
 d?.querySelectorAll('input[name="ruleRecalcMode"]').forEach(el=>el.disabled=true);
 closeBtn.disabled=true;confirmBtn.disabled=true;$('ruleRecalculate').disabled=true;
 prog.textContent='正在重新计算流派判定…';
 try{
  const started=await api('/api/rules/recalculate/start',{etag:ruleEditor.etag,overwriteTags:overwrite});
  let st=started;
  while(st.status==='running'){
   if(st.phase==='writing')prog.textContent='正在备份并写入数据库…';
   else prog.textContent=`正在重新计算流派判定（${st.done||0} / ${st.total||0} 条）…`;
   await new Promise(r=>setTimeout(r,150));
   st=await api('/api/rules/recalculate/status',{jobId:started.jobId});
  }
  if(st.status==='error')throw Error(st.error||'更新失败');
  prog.textContent='正在刷新当前页面记录…';
  recordCache.clear();await refreshCeLibraryRecords();if(state.current?.id)await openRecord(state.current.id);
  const doneMsg=overwrite?`已完成：共处理 ${st.records} 条，其中 ${st.changed} 条流派标签已更新。`:`已完成：共处理 ${st.records} 条，其中 ${st.changed} 条系统初始判定变化。`;
  prog.textContent=doneMsg;$('ruleEditorStatus').textContent=doneMsg;
  confirmBtn.hidden=true;closeBtn.textContent='关闭';closeBtn.disabled=false;
 }catch(err){
  const errMsg=`更新失败：${err.message}（数据库未改动）`;
  prog.textContent=errMsg;$('ruleEditorStatus').textContent=errMsg;
  d?.querySelectorAll('input[name="ruleRecalcMode"]').forEach(el=>el.disabled=false);
  closeBtn.disabled=false;confirmBtn.disabled=false;confirmBtn.hidden=false;
 }finally{
  ruleRecalcBusy=false;$('ruleRecalculate').disabled=false;
 }
};
$('ruleExport').onclick=()=>{try{collectRuleForm();const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([JSON.stringify(ruleEditor.config,null,2)],{type:'application/json'}));link.download='黑夜君临判别规则.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000)}catch(err){$('ruleEditorStatus').textContent=err.message}};
function applyImportedRuleJson(text,name=''){const config=JSON.parse(text);if(config.schemaVersion!==2)throw Error('规则文件格式不正确');ruleEditor.config=keywordOnlyConditions(config);ruleEditor.selected='';renderRuleEditor();$('ruleEditorStatus').textContent=`已载入${name?' '+name+' ':'规则文件'}，试算核对后保存才会生效。`;}
$('ruleImport').onclick=async()=>{if(typeof window.desktopChooseJsonFile==='function'){try{const picked=await window.desktopChooseJsonFile('选择流派判别规则 JSON 文件');if(!picked)return;applyImportedRuleJson(picked.text,picked.name);}catch(err){$('ruleEditorStatus').textContent='导入失败：'+err.message;}return;}$('ruleImportFile').value='';$('ruleImportFile').click();};$('ruleImportFile').onchange=async e=>{try{const file=e.target.files[0];if(!file)return;applyImportedRuleJson(await file.text(),file.name);}catch(err){$('ruleEditorStatus').textContent='导入失败：'+err.message}finally{e.target.value=''}};
$('closeRuleEditor').onclick=()=>$('ruleEditorDialog').close();
$('ruleForm').addEventListener('click',e=>{
 try{
  if(e.target.closest('#ruleAddBranch')){collectRuleForm();const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;row.branches.push(defaultBranch());renderRuleEditor();return;}
  const branchEl=e.target.closest('.rule-branch'),conditionEl=e.target.closest('.rule-condition');
  if(!branchEl)return;const branchIndex=Number(branchEl.dataset.index);
  if(e.target.closest('.branch-remove')){collectRuleForm();const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;if(row.branches.length<=1)throw Error('每个流派至少保留一个判定分支');row.branches.splice(branchIndex,1);renderRuleEditor();return;}
  if(e.target.closest('.branch-add-condition')){collectRuleForm();const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;row.branches[branchIndex].conditions.push(emptyCondition('terms'));renderRuleEditor();return;}
  if(e.target.closest('.remove-condition')&&conditionEl){const conditionIndex=Number(conditionEl.dataset.index);collectRuleForm();const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;row.branches[branchIndex].conditions.splice(conditionIndex,1);renderRuleEditor();}
 }catch(err){$('ruleEditorStatus').textContent=err.message}
});
$('ruleForm').addEventListener('change',e=>{
 if(e.target.classList.contains('branch-role')){
  const branch=e.target.closest('.rule-branch');if(!branch)return;
  const checked=new Set([...branch.querySelectorAll('.branch-role:checked')].map(el=>el.value));
  branch.querySelectorAll('.role-job-change').forEach(block=>{block.hidden=!checked.has(block.dataset.role)});
  return;
 }
 if(!e.target.classList.contains('condition-kind'))return;
 try{const branchEl=e.target.closest('.rule-branch'),conditionEl=e.target.closest('.rule-condition');if(!branchEl||!conditionEl)return;const branchIndex=Number(branchEl.dataset.index),conditionIndex=Number(conditionEl.dataset.index),kind=e.target.value,previous=ruleEditor.config.styles?.[ruleEditor.selected]?.branches?.[branchIndex]?.conditions?.[conditionIndex]?.kind;if(previous)e.target.value=previous;collectRuleForm();const row=ruleEditor.config.styles?.[ruleEditor.selected];if(!row)return;row.branches[branchIndex].conditions[conditionIndex]=emptyCondition(kind);renderRuleEditor();}
 catch(err){$('ruleEditorStatus').textContent=err.message}
});
if(typeof location!=='undefined'&&typeof URL!=='undefined'){const requestedRulesTab=new URL(location.href).searchParams.get('rules');if(requestedRulesTab)openRuleEditor(requestedRulesTab).catch(e=>toast(e.message));}
