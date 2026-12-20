/* Human-readable forms for effective rules. */
function humanTemplate(value){return String(value||'').replace(/\{([^{}]+)\}/g,(_,k)=>'【'+({conditions:'完整条件',role:'角色',boss:'夜王',alias:'角色简称',label:'流派名称',found:'武器类别',message:'具体原因'}[k]||k.replace(/^(minimum|count|keywords)(\d+)$/,(_,n,i)=>'条件'+i+({minimum:'要求次数',count:'命中次数',keywords:'关键词'})[n]))+'】');}
function engineTemplate(value){return String(value||'').replace(/【([^【】]+)】/g,(whole,k)=>{const fixed={'完整条件':'conditions','角色':'role','夜王':'boss','角色简称':'alias','流派名称':'label','武器类别':'found','具体原因':'message'};const m=k.match(/^条件(\d+)(要求次数|命中次数|关键词)$/);return fixed[k]?'{'+fixed[k]+'}':m?'{'+({'要求次数':'minimum','命中次数':'count','关键词':'keywords'})[m[2]]+m[1]+'}':whole});}

function renderEffectiveSettings(){
 const u=effectiveUI;$('effectiveBody').innerHTML=`<section class="simple-rule-section"><h3>有效数判定</h3><label class="compact-rule-check"><input id="officialConflictSetting" type="checkbox" ${u.config.settings.officialConflicts?'checked':''}>官方遗物也参与重复和互斥检查</label><p class="hint">只计算非官方遗物；每颗按3个正面词条位置计数。普通模式只计算前3个普通遗物槽，第4～6个深夜遗物槽不生效；普通遗物槽空缺按3个空缺词条计入分母，空的深夜遗物槽不计入。至少2颗非官方遗物且全部有效标为完美遗物；缺口不超过上方设定时标为疑似CE。</p></section><section class="simple-rule-section"><h3>单条词条的重复与互斥</h3><p class="hint">在“按词条”选择词条，展开“重复／互斥规则与依据”，可以设置允许叠加、只算第一条，或加入同一个互斥组。</p></section>`;
 $('officialConflictSetting').onchange=e=>{u.config.settings.officialConflicts=e.target.checked;effectiveMark();};
}
const foundTriggerName='通过潜在能力，能比较容易找到某类武器';
function conditionalChoice(id,trigger=false){if(trigger&&id==='@found')return foundTriggerName;const rows=trigger?(effectiveUI.data.triggerEffects||effectiveUI.data.effects):effectiveUI.data.effects;const row=rows.find(e=>e.id===Number(id));return row?row.name+' ['+row.id+']':'';}
function conditionalInput(id,trigger=false){return `<input class="${trigger?'grant-trigger':'grant-target'}" list="${trigger?'grantTriggerChoices':'grantTargetChoices'}" value="${esc(conditionalChoice(id,trigger))}" aria-label="${trigger?'触发词条':'判为有效的词条'}" placeholder="输入词条名称选择">`;}
function conditionalEffectLine(id,trigger=false){return `<div class="simple-rule-line">${conditionalInput(id,trigger)}<button type="button" data-grant-${trigger?'trigger':'target'}-delete>删除</button></div>`;}
function conditionalRow(r={enabled:true,name:'',targetEffectIds:[],requireEffectIds:[],mode:'all',roles:[]}){
 const targets=r.targetEffectIds||[r.targetEffectId].filter(Boolean),roles=r.roles||[],triggers=[...(r.requireEffectIds||[]),...(r.requireEffectGroups||[]).map(g=>'@'+g)];
 return `<fieldset class="conditional-grant"><div class="simple-rule-line"><label class="compact-rule-check"><input type="checkbox" class="grant-enabled" ${r.enabled?'checked':''}>启用</label><label>规则名称<input class="grant-name" value="${esc(r.name||'')}"></label><button type="button" data-grant-delete>删除规则</button></div><label>适用角色${ruleSelect([['all','全部角色'],['selected','指定角色']],roles.length?'selected':'all','grant-role-scope')}</label><div class="effective-checks grant-roles" ${roles.length?'':'hidden'}>${effectiveUI.data.roles.map(role=>`<label><input type="checkbox" class="grant-role" value="${esc(role)}" ${roles.includes(role)?'checked':''}>${esc(role)}</label>`).join('')}</div><label>下列词条判为有效</label><div class="grant-targets">${(targets.length?targets:[null]).map(id=>conditionalEffectLine(id)).join('')}</div><button type="button" data-grant-target-add>添加有效词条</button><label>需要搭配${ruleSelect([['all','以下词条全部存在'],['any','以下词条任意存在'],['none','以下词条全部不存在']],r.mode,'grant-mode')}</label><div class="grant-triggers">${(triggers.length?triggers:[null]).map(id=>conditionalEffectLine(id,true)).join('')}</div><button type="button" data-grant-trigger-add>添加触发词条</button></fieldset>`;
}
function renderConditionalGrants(){
 const data=effectiveUI.data,styles=effectiveStyleGroups(data.styles).flat(),roles=data.roles;
 const effectNameById=new Map(data.effects.map(e=>[e.id,e.name]));
 const globalCells=effectiveUI.config.cells.map((c,idx)=>({c,idx})).filter(({c})=>c.role==='*'&&c.style==='*'&&c.allow);
 const globalRows=globalCells.map(({c,idx})=>`<div class="effective-cell"><span>${esc(effectNameById.get(c.effectId)||('#'+c.effectId))} [${c.effectId}]</span><button type="button" data-effective-remove="${idx}">删除</button></div>`).join('')||'<p class="hint">暂无全局通用有效词条</p>';
 const pairCells=effectiveUI.config.cells.map((c,idx)=>({c,idx})).filter(({c})=>c.role!=='*'&&c.style!=='*');
 const pairRows=pairCells.map(({c,idx})=>`<div class="effective-cell"><span>${esc(c.role)} ／ ${esc(c.style)} ／ ${esc(effectNameById.get(c.effectId)||('#'+c.effectId))} ／ ${c.allow?'有效':'排除'}</span><button type="button" data-effective-remove="${idx}">删除</button></div>`).join('')||'<p class="hint">暂无特定角色＋流派规则</p>';
 $('effectiveBody').innerHTML=`<datalist id="grantTargetChoices">${data.effects.map(e=>`<option value="${esc(e.name+' ['+e.id+']')}"></option>`).join('')}</datalist><datalist id="grantTriggerChoices"><option value="${esc(foundTriggerName)}"></option>${(data.triggerEffects||data.effects).map(e=>`<option value="${esc(e.name+' ['+e.id+']')}"></option>`).join('')}</datalist><section class="effective-scope"><h3>全局通用有效词条（${globalCells.length} 条）</h3><p class="hint">对所有角色、所有流派均生效。</p><div class="effective-toolbar"><input id="specialGlobalEffect" placeholder="输入词条名称选择" list="grantTargetChoices"><button type="button" id="specialGlobalAdd">添加</button></div>${globalRows}</section><section class="effective-scope"><h3>特定角色＋流派规则（${pairCells.length} 条）</h3><div class="effective-toolbar"><select id="specialPairRole">${effectiveOptions(roles,effectiveUI.role)}</select><input id="specialPairStyle" placeholder="流派，不带角色简称" list="effectiveStyleChoices"><input id="specialPairEffect" placeholder="输入词条名称选择" list="grantTargetChoices"><button type="button" id="specialPairAllow">设为有效</button><button type="button" id="specialPairDeny">设为排除</button></div>${pairRows}</section><section class="effective-scope"><h3>词条搭配生效</h3><p class="hint">检查已装备且实际生效的遗物词条（含官方遗物）；角色和搭配条件满足时，下列正面词条可以计为有效。同一词条命中任意一条规则即可；重复、互斥和角色专属限制仍然生效。</p><div id="conditionalGrantRows">${(effectiveUI.config.conditionalGrants||[]).map(conditionalRow).join('')}</div><button id="addConditionalGrant" type="button">新增搭配规则</button></section>`;
 $('effectiveStyleChoices').innerHTML=styles.map(s=>`<option value="${esc(s)}"></option>`).join('');
 const pickEffect=raw=>{
  const text=String(raw||'').trim();if(!text)throw Error('请输入或选择词条');
  const suffix=text.match(/\[(\d+)\]$/),matches=data.effects.filter(e=>suffix?e.id===Number(suffix[1]):e.name===text);
  if(matches.length!==1)throw Error('请从词条列表选择：'+text);
  return matches[0];
 };
 $('specialGlobalAdd').onclick=()=>{
  try{collectConditionalGrants();const eff=pickEffect($('specialGlobalEffect').value);effectiveSet(eff.id,'*','*',true);renderEffective();}
  catch(err){toast(err.message);}
 };
 const addPair=allow=>{
  try{
   collectConditionalGrants();
   const style=$('specialPairStyle').value.trim();if(!style)throw Error('请输入或选择流派');
   const eff=pickEffect($('specialPairEffect').value);
   effectiveSet(eff.id,$('specialPairRole').value,style,allow);
   renderEffective();
  }catch(err){toast(err.message);}
 };
 $('specialPairAllow').onclick=()=>addPair(true);
 $('specialPairDeny').onclick=()=>addPair(false);
 $('addConditionalGrant').onclick=()=>{$('conditionalGrantRows').insertAdjacentHTML('beforeend',conditionalRow());effectiveMark();};
 $('conditionalGrantRows').onclick=e=>{const row=e.target.closest('.conditional-grant');if(!row)return;if(e.target.matches('[data-grant-delete]'))row.remove();for(const kind of ['target','trigger']){if(e.target.matches(`[data-grant-${kind}-delete]`))e.target.closest('.simple-rule-line').remove();if(e.target.matches(`[data-grant-${kind}-add]`))row.querySelector(kind==='target'?'.grant-targets':'.grant-triggers').insertAdjacentHTML('beforeend',conditionalEffectLine(null,kind==='trigger'));}effectiveMark();};
 $('conditionalGrantRows').oninput=effectiveMark;$('conditionalGrantRows').onchange=e=>{if(e.target.matches('.grant-role-scope'))e.target.closest('.conditional-grant').querySelector('.grant-roles').hidden=e.target.value==='all';effectiveMark();};
}
function collectConditionalGrants(){
 const idOf=(value,trigger=false)=>{if(trigger&&value.trim()===foundTriggerName)return '@found';const rows=trigger?(effectiveUI.data.triggerEffects||effectiveUI.data.effects):effectiveUI.data.effects;const suffix=value.match(/\[(\d+)\]$/),matches=rows.filter(e=>suffix?e.id===Number(suffix[1]):e.name===value.trim());if(matches.length!==1)throw Error('请从词条列表选择：'+value);return matches[0].id;};
 const rows=[...$('conditionalGrantRows').children].map(el=>{const scoped=el.querySelector('.grant-role-scope').value==='selected',roles=scoped?[...el.querySelectorAll('.grant-role:checked')].map(e=>e.value):[];if(scoped&&!roles.length)throw Error('请至少选择一个适用角色');const triggers=[...new Set([...el.querySelectorAll('.grant-trigger')].map(e=>idOf(e.value,true)))];return {enabled:el.querySelector('.grant-enabled').checked,name:el.querySelector('.grant-name').value.trim(),targetEffectIds:[...new Set([...el.querySelectorAll('.grant-target')].map(e=>idOf(e.value)))],roles,mode:el.querySelector('.grant-mode').value,requireEffectIds:triggers.filter(v=>typeof v==='number'),requireEffectGroups:triggers.filter(v=>v==='@found').map(v=>v.slice(1))};});
 if(rows.some(r=>!r.targetEffectIds.length||!(r.requireEffectIds.length+r.requireEffectGroups.length)))throw Error('每条搭配规则至少选择一个有效词条和一个触发词条');
 effectiveUI.config.conditionalGrants=rows;
}
