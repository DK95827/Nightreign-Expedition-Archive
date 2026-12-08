'use strict';
const cePolicyState={flags:null,revision:'',loading:null,refreshing:false};
const cePolicyLabels={styles:'自动识别流派',illegal:'自动标注非法CE',dark:'自动标注暗改CE',perfect:'自动标注完美遗物',suspected:'自动标注疑似CE'};
function syncCePolicyControls(){
 document.querySelectorAll('[data-ce-policy]').forEach(node=>{node.checked=cePolicyState.flags?.[node.dataset.cePolicy]!==false;node.disabled=!cePolicyState.flags||node.dataset.saving==='yes';});
}
async function refreshCePolicy(){
 if(cePolicyState.loading)return cePolicyState.loading;
 cePolicyState.loading=api('/api/ce-policy').then(data=>{
  const changed=Boolean(cePolicyState.revision&&cePolicyState.revision!==data.revision);
  Object.assign(cePolicyState,data);syncCePolicyControls();
  if(changed&&!cePolicyState.refreshing&&state.current){
   cePolicyState.refreshing=true;refreshDerivedCeState().catch(e=>toast(e.message)).finally(()=>cePolicyState.refreshing=false);
  }
  return data;
 }).finally(()=>cePolicyState.loading=null);
 return cePolicyState.loading;
}
function renderCePolicyControls(id,keys,parent){
 let box=$(id);if(!box){box=document.createElement('div');box.id=id;box.className='auto-mark-controls';parent.before(box);}
 box.hidden=!keys.length;
 box.innerHTML=keys.map(key=>`<label><input type="checkbox" data-ce-policy="${key}">${cePolicyLabels[key]}</label>`).join('');
 for(const node of box.querySelectorAll('[data-ce-policy]'))node.onchange=async()=>{
  node.dataset.saving='yes';node.disabled=true;
  try{await api('/api/ce-policy',{flags:{[node.dataset.cePolicy]:node.checked}});await refreshCePolicy();}
  catch(e){toast(e.message);await refreshCePolicy().catch(()=>{});}
  finally{node.dataset.saving='';syncCePolicyControls();}
 };
 syncCePolicyControls();
}
window.addEventListener('focus',()=>refreshCePolicy().catch(()=>{}));
setInterval(()=>{if(document.visibilityState!=='hidden')refreshCePolicy().catch(()=>{});},2000);
refreshCePolicy().catch(()=>{});
