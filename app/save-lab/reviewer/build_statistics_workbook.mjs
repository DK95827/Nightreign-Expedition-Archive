import fs from 'node:fs/promises';
import path from 'node:path';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';

const [input,dest,previewDir]=process.argv.slice(2);
const report=JSON.parse(await fs.readFile(input,'utf8')),wb=Workbook.create();
const column=n=>{let s='';for(n++;n;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s;};
const safe=v=>typeof v==='string'&&/^[=+\-@]/.test(v)?"'"+v:v;
for(const [index,table] of report.tables.entries()){
 const sh=wb.worksheets.add(table.name),last=column(table.headers.length-1),end=table.rows.length+5;
 const detail=table.name==='人员明细';sh.showGridLines=false;
 sh.getRange('A2').values=[[`黑夜君临 · ${table.name}`]];
 sh.getRange('A2').format.font={name:'Arial',size:14,bold:true,color:'#243D52'};
 sh.getRange('A3').values=[[`生成时间：${report.generatedAt}；当前人工结果快照。深度“全部”为汇总，1—5为分层。`]];
 sh.getRange('A3').format.font={name:'Arial',size:10,color:'#526274'};
 sh.getRange(`A5:${last}${end}`).values=[table.headers,...table.rows.map(row=>row.map(safe))];
 sh.getRange(`A5:${last}${end}`).format={font:{name:'Arial',size:10,color:'#223344'},rowHeight:detail?110:30,columnWidth:18,wrapText:true,verticalAlignment:'center'};
 sh.getRange(`A5:${last}5`).format={fill:'#315A75',font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},rowHeight:44,verticalAlignment:'center',horizontalAlignment:'center'};
 sh.tables.add(`A5:${last}${end}`,true,'Statistics'+index);sh.freezePanes.freezeRows(5);
 for(let c=0;c<table.headers.length;c++){
  const name=table.headers[c],letter=column(c),range=sh.getRange(`${letter}6:${letter}${Math.max(6,end)}`);
  let width=/流派|夜王/.test(name)?24:/时间/.test(name)?24:18;
  if(name==='记录id'||name==='玩家ID／昵称')width=34;
  if(/时间/.test(name))width=27;
  if(/昵称|依据/.test(name)&&width===18)width=24;
  if(name==='记录id列表'||name==='Steam主页')width=44;
  if(/^武器|^遗物|护符/.test(name)){width=48;range.format.verticalAlignment='top';}
  sh.getRange(`${letter}5:${letter}${Math.max(6,end)}`).format.columnWidth=width;
  if(!detail&&table.rows.length&&name.includes('率')){
   range.setNumberFormat('0.00%');range.format.horizontalAlignment='right';
   // Ratios remain formulas over the adjacent numerator and denominator counts.
   let numerator,denominator;
   if(name==='胜率'){numerator=c-1;denominator=table.name==='重复队友'?table.headers.indexOf('有效对局数'):c-2;}
   else if(name==='非CE胜率'||name==='无CE对局胜率'){numerator=c-1;denominator=c-2;}
   else if(name==='CE率'){numerator=table.headers.indexOf('CE人次');denominator=table.headers.findIndex(h=>['CE统计总人次','队友总人次','总人次'].includes(h));}
   if(name==='已判断中的CE率'){
    const ce=column(table.headers.indexOf('CE人次')),clean=column(table.headers.indexOf('非CE人次'));
    range.formulas=table.rows.map((_,i)=>{const r=i+6;return [`=IF(${ce}${r}+${clean}${r}=0,"",${ce}${r}/(${ce}${r}+${clean}${r}))`];});
   }else if(numerator>=0&&denominator>=0){
    range.formulas=table.rows.map((_,i)=>{const r=i+6,n=column(numerator),d=column(denominator);return [`=IF(${d}${r}=0,"",${n}${r}/${d}${r})`];});
   }
  }
 }
 if(index===0){
  const start=end+3;sh.getRange(`A${start}`).values=[['统计口径']];
  report.notes.forEach((note,i)=>{const row=start+i+1;sh.getRange(`A${row}:K${row}`).merge();sh.getRange(`A${row}`).values=[[note]];sh.getRange(`A${row}:K${row}`).format={wrapText:true,rowHeight:30,font:{name:'Arial',size:10,color:'#526274'}};});
 }
}
wb.recalculate();
// Validate every exported metric, including zero-denominator blanks.
for(const table of report.tables){
 if(!table.rows.length)continue;
 const values=wb.worksheets.getItem(table.name).getRange(`A6:${column(table.headers.length-1)}${table.rows.length+5}`).values;
 for(let r=0;r<table.rows.length;r++)for(let c=0;c<table.headers.length;c++){
  const expected=table.rows[r][c],actual=values[r][c];
  if(expected===null){if(actual!==null&&actual!=='')throw Error(`Blank mismatch ${table.name} ${r} ${c}`);}
  else if(typeof expected==='number'&&(!Number.isFinite(actual)||Math.abs(expected-actual)>1e-10))throw Error(`Metric mismatch ${table.name} ${r} ${c}`);
 }
}
await (await SpreadsheetFile.exportXlsx(wb)).save(dest);
if(previewDir){
 await fs.mkdir(previewDir,{recursive:true});
 for(const table of report.tables){const preview=await wb.render({sheetName:table.name,range:table.name==='人员明细'?'A5:H8':`A5:${column(Math.min(7,table.headers.length-1))}${Math.min(12,table.rows.length+5)}`,scale:1,format:'png'});await fs.writeFile(path.join(previewDir,table.name+'.png'),new Uint8Array(await preview.arrayBuffer()));}
}
