'use strict';
// Every view writes the same canonical cells. No copied role/style lists.
const effectiveUI={data:null,config:null,etag:'',tab:'term',effect:null,role:'复仇者',style:'战技',roleStyle:'*',styleRole:'*',mode:'all',query:'',dirty:false,editRevision:0,saving:false,settingSaving:false};
function effectiveMark(){effectiveUI.editRevision=(effectiveUI.editRevision||0)+1;effectiveUI.dirty=true;$('effectiveStatus').textContent='有未保存修改';}
function effectiveRows(eid){return effectiveUI.config.cells.filter(c=>c.effectId===eid);}
function effectiveAllowed(rows,role,style){const matches=rows.filter(c=>(c.role==='*'||c.role===role)&&(c.style==='*'||c.style===style));if(!matches.length)return false;const rank=c=>Number(c.role!=='*')+Number(c.style!=='*'),best=Math.max(...matches.map(rank));return matches.filter(c=>rank(c)===best).every(c=>c.allow);}
function effectiveSet(eid,role,style,allow){if(allow&&!effectiveScopeAllowed(eid,role,style)){toast('找到类仅对对应武器流派有效；其他适用范围请到“判定与互斥设置”添加例外');return;}let cell=effectiveUI.config.cells.find(c=>c.effectId===eid&&c.role===role&&c.style===style);if(!allow&&(role==='*'||style==='*')){if(cell)effectiveUI.config.cells.splice(effectiveUI.config.cells.indexOf(cell),1);effectiveMark();return;}if(cell)cell.allow=allow;else effectiveUI.config.cells.push({effectId:eid,mode:effectiveUI.mode,role,style,allow});effectiveMark();}
function effectiveScopeAllowed(){return true;}
function effectiveOptions(values,selected,all){return (all?`<option value="*">${all}</option>`:'')+values.map(v=>`<option value="${esc(v)}"${v===selected?' selected':''}>${esc(v)}</option>`).join('');}
function effectiveTerms(){const q=keywordText(effectiveUI.query);return effectiveUI.data.effects.filter(e=>!q||keywordText([e.name,e.id].join(' ')).includes(q));}
function effectiveOrigin(rows,role,style){const hits=rows.filter(c=>c.allow&&(c.role==='*'||c.role===role)&&(c.style==='*'||c.style===style));return [...new Set(hits.map(c=>c.role==='*'?(c.style==='*'?'全部角色公共':'流派共用'):c.style==='*'?'角色公共':'角色＋流派'))].join('／');}
function effectiveStyleGroups(values=[]){
 const catalog=effectiveUI.data.styleCatalog||{},magic=new Set([...(catalog.magic||[]),...(catalog.incantation||[])]),weapon=new Set(catalog.weapon||[]);
 const groups=[[],[],[]];for(const value of values)groups[magic.has(value)?0:weapon.has(value)?1:2].push(value);
 return groups.filter(group=>group.length);
}
function effectiveOrderedTerms(terms,role,style){
 const byId=new Map();for(const cell of effectiveUI.config.cells){if(!byId.has(cell.effectId))byId.set(cell.effectId,[]);byId.get(cell.effectId).push(cell)}
 const rows=terms.map(effect=>{const rules=byId.get(effect.id)||[];return {effect,rules,on:effectiveAllowed(rules,role,style)}});
 return rows.filter(row=>row.on).concat(rows.filter(row=>!row.on));
}
function renderEffectiveAutoControls(){
 renderCePolicyControls('effectiveAutoControls',['perfect','suspected'],$('effectiveAutoControlsAnchor')||$('effectiveBody'));
 const box=$('effectiveAutoControls');if(!box)return;
 box.insertAdjacentHTML('beforeend','<label><input id="effectiveExcludeNormalMode" type="checkbox">普通模式不参与完美／疑似CE判断</label>');
 const input=$('effectiveExcludeNormalMode');input.checked=effectiveUI.config.settings.excludeNormalMode!==false;
 input.title='切换后立即保存';
 input.onchange=async e=>{
  const input=e.target;
  if(effectiveUI.settingSaving||effectiveUI.saving){input.checked=effectiveUI.config.settings.excludeNormalMode!==false;return;}
  const old=effectiveUI.config.settings.excludeNormalMode,value=input.checked,revision=effectiveUI.editRevision||0,etag=effectiveUI.etag;
  effectiveUI.config.settings.excludeNormalMode=value;effectiveUI.settingSaving=true;input.disabled=true;
  const save=$('effectiveSave');if(save)save.disabled=true;
  $('effectiveStatus').textContent='正在保存“普通模式不参与”设置…';
  try{
   const result=await api('/api/effective-rules/setting',{key:'excludeNormalMode',value,etag});
   effectiveUI.etag=result.etag;effectiveUI.config.settings.excludeNormalMode=result.config.settings.excludeNormalMode;effectiveUI.config.revision=result.config.revision;
   recordCache.clear();
   if((effectiveUI.editRevision||0)===revision)$('effectiveStatus').textContent=effectiveUI.dirty?'有未保存修改':'设置已即时保存；查看判据时按新规则计算。';
   else $('effectiveStatus').textContent='设置已即时保存；其他修改尚未保存。';
  }catch(error){
   effectiveUI.config.settings.excludeNormalMode=old;input.checked=old!==false;$('effectiveStatus').textContent=error.message;
  }finally{effectiveUI.settingSaving=false;input.disabled=false;if(save)save.disabled=Boolean(effectiveUI.saving);}
 };
}
function renderEffective(){
 const u=effectiveUI;if(!u.config)return;renderEffectiveAutoControls();const showSearch=['term','role','style'].includes(u.tab);$('effectiveSearch').disabled=!showSearch;$('effectiveSearch').hidden=!showSearch;const terms=effectiveTerms(),styles=effectiveStyleGroups(u.data.styles).flat(),roles=u.data.roles;
 $('effectiveMissing').value=u.config.settings.suspectedMissing??1;$('effectiveMinFullRelics').value=u.config.settings.suspectedMinFullRelics??0;
 document.querySelectorAll('[data-effective-tab]').forEach(b=>b.classList.toggle('selected',b.dataset.effectiveTab===u.tab));
 const settingsPane=$('effectiveSettingsPane');if(settingsPane)settingsPane.hidden=u.tab!=='settings';
 $('effectiveBody').hidden=u.tab==='settings';
 if(u.tab==='settings')return;
 let html='';
 if(u.tab==='conditional'){renderConditionalGrants();return;}
 if(u.tab==='term'){
  if(!terms.some(e=>e.id===u.effect))u.effect=terms[0]?.id;
  const e=u.data.effects.find(e=>e.id===u.effect);html=`<label>词条<select id="effectiveTermSelect">${terms.map(e=>`<option value="${e.id}"${e.id===u.effect?' selected':''}>${esc(e.name)} [${e.id}]</option>`).join('')}</select></label>`;
  if(e){const rows=effectiveRows(e.id),direct=(r,s)=>rows.find(c=>c.role===r&&c.style===s)?.allow===true;
   html+=`<div class="effective-scope"><h3>对哪些角色的全部流派有效</h3><div class="effective-checks">${roles.map(r=>`<label><input type="checkbox" data-effective-role="${esc(r)}" ${effectiveScopeAllowed(e.id,r,'*')?'':'disabled'} ${direct(r,'*')?'checked':''}>${esc(r)}</label>`).join('')}</div></div>`;
   html+=`<details class="effective-scope"><summary>对哪些流派有效（不限定角色）</summary><div class="effective-checks">${effectiveStyleGroups(styles).map(group=>`<div class="effective-style-group">${group.map(s=>`<label><input type="checkbox" data-effective-style="${esc(s)}" ${effectiveScopeAllowed(e.id,'*',s)?'':'disabled'} ${direct('*',s)?'checked':''}>${esc(s)}</label>`).join('')}</div>`).join('')}</div></details>`;
   html+=`<div class="effective-scope"><h3>指定角色＋流派</h3><div class="effective-toolbar"><select id="effectivePairRole">${effectiveOptions(roles,u.role)}</select><input id="effectivePairStyle" placeholder="流派，不带角色简称" list="effectiveStyleChoices"><button id="effectivePairAllow">设为有效</button><button id="effectivePairDeny">设为无效</button></div></div>`;
   html+=`<div class="effective-scope"><h3>本词条已有规则</h3>${rows.map(c=>`<div class="effective-cell"><span>${esc(c.role==='*'?'所有角色':c.role)} ／ ${esc(c.style==='*'?'全部流派':c.style)} ／ ${c.allow?'有效':'排除'}</span><button data-effective-remove="${u.config.cells.indexOf(c)}">删除这项规则</button></div>`).join('')||'<p>尚未设置</p>'}</div>`;
  }
 }else if(u.tab==='role'||u.tab==='style'){
  const role=u.tab==='role'?u.role:'*',style=u.tab==='style'?u.style:'*';
  html+=u.tab==='role'?`<div class="effective-toolbar"><label>角色<select id="effectiveRoleSelect">${effectiveOptions(roles,u.role)}</select></label></div>`:`<div class="effective-toolbar"><label>流派<select id="effectiveStyleSelect">${effectiveOptions(styles,u.style)}</select></label></div>`;
  html+='<div class="effective-term-grid">'+effectiveOrderedTerms(terms,role,style).map(({effect:e,rules:rows,on})=>{const inheritedGlobal=rows.some(c=>c.allow&&c.role==='*'&&c.style==='*')&&!rows.some(c=>c.allow&&c.role===role&&c.style===style);return `<label class="effective-term-row"><input type="checkbox" data-effective-cell="${e.id}" ${effectiveScopeAllowed(e.id,role,style)?'':'disabled'} ${on?'checked':''}><span>${esc(e.name)}${inheritedGlobal?'<small>全局通用</small>':''}</span></label>`}).join('')+'</div>';
 }

 $('effectiveBody').innerHTML=html;$('effectiveStyleChoices').innerHTML=styles.map(s=>`<option value="${esc(s)}"></option>`).join('');
 const bind=(id,fn)=>{const e=$(id);if(e)e.onchange=fn;};
 bind('effectiveTermSelect',e=>{u.effect=Number(e.target.value);renderEffective()});
 for(const [id,key] of [['effectiveRoleSelect','role'],['effectiveStyleSelect','style']])bind(id,e=>{u[key]=e.target.value;renderEffective()});
 for(const [id,allow] of [['effectivePairAllow',true],['effectivePairDeny',false]])if($(id))$(id).onclick=()=>{const style=$('effectivePairStyle').value.trim();if(!style)return;effectiveSet(u.effect,$('effectivePairRole').value,style,allow);if(!styles.includes(style))styles.push(style);renderEffective()};
}
function effectivePreviewHtml(r){return `<h3>${esc(r.name)} · ${esc(r.role)} · ${esc(r.tags.join('、'))}</h3><p>${r.perfect?'完美遗物':r.suspected?'疑似CE':'未命中完美／疑似CE'}：${esc(r.reason)}</p>`+[...new Set(r.occurrences.map(o=>o.slot))].map(slot=>`<section><h4>遗物 ${slot}</h4>${r.occurrences.filter(o=>o.slot===slot).map(o=>`<p class="${o.effective?'':'negative'}">${o.official?'官方 · ':''}${o.effective?'✓':'×'} ${esc(o.name)}${o.matchedStyles.length?' · '+esc(o.matchedStyles.join('、')):''}${o.matchedConditions?.length?' · 搭配：'+esc(o.matchedConditions.join('、')):''}${o.reasons.length?' · '+esc(o.reasons.join('；')):''}</p>`).join('')}</section>`).join('');}
async function openEffectiveEditor(){
 const controls=[...document.querySelectorAll('[data-effective-tab],#effectiveSave,#effectivePreview,#effectiveExport,#effectiveImport,#effectiveSearch,#effectiveMissing,#effectiveMinFullRelics')];controls.forEach(e=>e.disabled=true);effectiveUI.config=null;$('effectiveBody').textContent='正在读取规则…';
  try{await flush();await refreshCePolicy();const data=await api('/api/effective-rules');effectiveUI.data=data;effectiveUI.config=structuredClone(data.config);effectiveUI.config.enabled=true;effectiveUI.etag=data.etag;effectiveUI.dirty=false;$('effectiveStatus').textContent='自动标注与“普通模式不参与”即时生效；其他规则修改后请点击保存。';}
 catch(e){$('effectiveBody').textContent='规则读取失败：'+e.message;toast(e.message)}
 finally{controls.forEach(e=>e.disabled=false);if(effectiveUI.config)renderEffective();}
}


document.querySelectorAll('[data-effective-tab]').forEach(b=>b.onclick=()=>{try{if(effectiveUI.tab==='conditional')collectConditionalGrants();}catch(e){return toast(e.message)}effectiveUI.tab=b.dataset.effectiveTab;renderEffective()});
$('effectiveSearch').oninput=e=>{effectiveUI.query=e.target.value;renderEffective()};
$('effectiveBody').onchange=e=>{const t=e.target;if(t.dataset.effectiveGlobal!==undefined)effectiveSet(Number(t.dataset.effectiveGlobal),'*','*',t.checked);if(t.dataset.effectiveRole!==undefined)effectiveSet(effectiveUI.effect,t.dataset.effectiveRole,'*',t.checked);if(t.dataset.effectiveStyle!==undefined)effectiveSet(effectiveUI.effect,'*',t.dataset.effectiveStyle,t.checked);if(t.dataset.effectiveCell!==undefined)effectiveSet(Number(t.dataset.effectiveCell),effectiveUI.tab==='role'?effectiveUI.role:'*',effectiveUI.tab==='style'?effectiveUI.style:'*',t.checked);};
$('effectiveBody').onclick=e=>{const b=e.target.closest('button');if(b?.dataset.effectiveRemove!==undefined){if(effectiveUI.tab==='conditional'){try{collectConditionalGrants();}catch(_){}}effectiveUI.config.cells.splice(Number(b.dataset.effectiveRemove),1);effectiveMark();renderEffective()}};
$('effectiveSave').onclick=async()=>{
 if(effectiveUI.saving)return;
 if(effectiveUI.settingSaving)return toast('设置正在保存，请稍候');
 try{
  if(effectiveUI.tab==='conditional')collectConditionalGrants();
  effectiveUI.saving=true;$('effectiveSave').disabled=true;
  const revision=effectiveUI.editRevision||0,payload=structuredClone(effectiveUI.config);
  $('effectiveStatus').textContent='正在保存规则…';
  const result=await api('/api/effective-rules/save',{config:payload,etag:effectiveUI.etag});
  effectiveUI.etag=result.etag;
  if((effectiveUI.editRevision||0)===revision){effectiveUI.config=result.config;effectiveUI.dirty=false;$('effectiveStatus').textContent='规则已保存；查看判据时按新规则计算。';}
  else{effectiveUI.config.revision=result.config.revision;effectiveUI.dirty=true;$('effectiveStatus').textContent='已保存提交时的规则；后续修改尚未保存。';}
  recordCache.clear();
 }catch(error){$('effectiveStatus').textContent=error.message;}
 finally{effectiveUI.saving=false;$('effectiveSave').disabled=false;}
};

$('effectivePreview').onclick=async()=>{try{if(effectiveUI.tab==='conditional')collectConditionalGrants();const r=await api('/api/effective-rules/preview',{recordId:state.current?.id,config:effectiveUI.config});showRulePreviewModal('有效词条试算结果',effectivePreviewHtml(r));}catch(e){toast(e.message);$('effectiveStatus').textContent='试算失败：'+e.message;}};
$('effectiveExport').onclick=()=>{if(effectiveUI.tab==='conditional'){try{collectConditionalGrants()}catch(e){return toast(e.message)}}const blob=new Blob([JSON.stringify(effectiveUI.config,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='有效词条规则.json';a.click();URL.revokeObjectURL(url)};
function applyImportedEffectiveJson(text,name=''){
 const data=JSON.parse(text);
 if(data.schemaVersion!==1||!Array.isArray(data.cells))throw Error('不是有效词条规则文件');
 data.enabled=true;effectiveUI.config=data;effectiveMark();renderEffective();
 $('effectiveStatus').textContent=`已载入${name?' '+name+' ':'规则文件'}（共 ${data.cells.length} 条），请点击“保存规则”使其生效。`;
}
$('effectiveImport').onclick=async()=>{
 if(typeof window.desktopChooseJsonFile==='function'){
  try{const picked=await window.desktopChooseJsonFile('选择有效词条规则 JSON 文件');if(!picked)return;applyImportedEffectiveJson(picked.text,picked.name);}
  catch(err){$('effectiveStatus').textContent='导入失败：'+err.message;toast(err.message);}
  return;
 }
 $('effectiveImportFile').value='';$('effectiveImportFile').click();
};
$('effectiveImportFile').onchange=async e=>{try{const file=e.target.files[0];if(!file)return;applyImportedEffectiveJson(await file.text(),file.name);}catch(err){$('effectiveStatus').textContent='导入失败：'+err.message;toast(err.message);}finally{e.target.value='';}};

$('effectiveMissing').onchange=()=>{const n=Number($('effectiveMissing').value);if(!Number.isInteger(n)||n<0||n>18)return toast('请输入0～18的整数');effectiveUI.config.settings.suspectedMissing=n;effectiveMark();};

$('effectiveMinFullRelics').onchange=()=>{const n=Number($('effectiveMinFullRelics').value);if(!Number.isInteger(n)||n<0||n>6)return toast('请输入0～6的整数');effectiveUI.config.settings.suspectedMinFullRelics=n;effectiveMark();};
