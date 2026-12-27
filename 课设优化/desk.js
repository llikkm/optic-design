'use strict';
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(v,n=4)=>Number.isFinite(v)?v.toFixed(n):'待核';
const short=r=>esc(r.name.replace('LENS课程设计报告反摄远物镜更新','').replace('LENS课程设计报告反摄远物镜','原始存档'));
const table=(heads,body)=>'<div class="scroll"><table><thead><tr>'+heads.split('|').map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+body+'</tbody></table></div>';
const cells=xs=>xs.map(x=>'<td>'+x+'</td>').join('');
const chip=(s,c='')=>'<span class="chip '+c+'">'+esc(s)+'</span>';
const phases={seed:'起点',rough:'粗优化',balance:'失衡起点粗调',recover:'换玻璃后恢复',tighten:'尺寸收紧',polish:'自适应精修',clearance:'修正剩余尺寸',continue:'达标后精修'};
function progress(t,r){
 if(!t?.policy||!r.search||t.analysisOnly)return '';
 const parent=all[r.parent],delta=parent?.search?r.search.median-parent.search.median:null;
 const metric=(label,value)=>'<div><small>'+label+'</small><b>'+value+'</b></div>';
 const jobs=(t.dispatch||[]).map(x=>'<tr>'+cells([esc(x.name),esc(phases[x.phase]||'·'),esc(x.parent.split('-').at(-1)),x.cycles,esc(x.retryOf||'·'),esc(x.state)])+'</tr>');
 return '<section class="panel"><div class="row"><h3>搜索阶段</h3>'+chip(phases[r.phase]||'起点')+
  (r.cycles?chip(r.cycles+' 次循环'):'')+'</div><div class="numbers">'+
  metric('中位 MTF',fmt(r.search.median))+metric('比父处方',delta===null?'·':(delta>0?'+':'')+fmt(delta))+
  metric('双向通过',(31-r.search.failed)+'/31')+metric('像质缺口',fmt(r.search.optics,3))+metric('尺寸缺口',fmt(r.search.size,3))+
  '</div><p class="sub">每个视场取两方向较低值。未达标时，两个缺口各占一半，越小越好。达标后按最低 MTF 排名。</p>'+
  (jobs.length?'<details><summary>派发和重试 · '+jobs.length+' 轮</summary>'+table('轮次|阶段|父处方|循环|重试来源|状态',jobs.join(''))+'</details>':'')+'</section>'
}
const label=k=>k==='tail'?'后两片':k.replace('L','镜片 ').replace('G','镜组 ');
const status=r=>r.error?'导入失败':r.errors.length?'淘汰':r.review.length?'待复核':r.passed?'课设达标':'未达标';
let data,task='',focus='',compare='',mode='',all={},sig='',busy=false,locks={};
function alertUser(s){
 if($('dialog').open){$('problem').textContent=s;return}
 $('toast').textContent=s;$('toast').hidden=false;setTimeout(()=>$('toast').hidden=true,4500)
}
async function act(payload){
 const res=await fetch('/action',{method:'POST',headers:{'X-Desk':document.querySelector('meta[name=token]').content,'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const out=await res.json();if(!res.ok)throw Error(out.error);return out
}
function selectTask(id){task=id;focus='';compare='';render()}
function section(r){
 const R=r.surfaces,H=Math.max(...R.map(a=>a.semi),1),scale=Math.min(350/(r.total+4),88/H);
 const X=z=>24+z*scale,Y=h=>112-h*scale;
 let z=0,n=0,g='<path d="M10 112H406" stroke="#91a5c0" stroke-dasharray="5 4"/>';
 for(let i=0;i<R.length;i++){
  const a=R[i],b=R[i+1];
  if(a.stop)g+='<path d="M'+X(z)+' 18V'+Y(a.semi)+' M'+X(z)+' 206V'+Y(-a.semi)+'" stroke="#d16a31" stroke-width="3"><title>光阑</title></path>';
  if(a.glass&&b){
   const h=Math.min(a.semi,b.semi);
   const side=(z,c,d)=>Array.from({length:61},(_,j)=>{
    const y=d*h*(j/30-1);return X(z+c*y*y/(1+Math.sqrt(Math.max(0,1-(c*y)**2))))+','+Y(y)
   });
   const invalid=a.minimum===null||a.minimum<=0;
   g+='<polygon points="'+side(z,a.curvature,1).concat(side(z+a.thick,b.curvature,-1)).join(' ')+'" fill="'+(invalid?'#ffc29c':++n%2?'#99c9fc':'#7cd4ca')+'" fill-opacity=".76" stroke="#275782" stroke-width="1.25"><title>面 '+a.id+' · '+esc(a.glass)+' · '+fmt(a.thick)+' mm</title></polygon>'
  }
  z+=a.thick
 }
 return g+'<path d="M'+X(z)+' 20V204" stroke="#385a94" stroke-width="2"/><text x="'+X(z)+'" text-anchor="middle" y="14">像面</text><path d="M24 218h'+10*scale+'" stroke="#344966" stroke-width="2"/><text x="'+(31+10*scale)+'" y="222">10 mm</text>'
}
function mtf(r,ref){
 const X=x=>36+x*12,Y=y=>200-178*y;
 let g='';
 for(let i=0;i<=10;i+=2)g+='<path d="M36 '+Y(i/10)+'H396" stroke="'+(i===4?'#cf5724':'#dce4ef')+'" stroke-dasharray="'+(i===4?'5 3':'')+'"/><text x="8" y="'+(Y(i/10)+4)+'">'+fmt(i/10,1)+'</text>';
 for(let i=0;i<=30;i+=5)g+='<text x="'+X(i)+'" y="220" text-anchor="middle">'+i+'°</text>';
 for(const [k,c] of [['min','#9caaba'],['t','#155abb'],['s','#048278']]){
  if(k==='min'&&(!ref||ref===r))continue;
  const f=k==='min'?ref.fields:r.fields, v=p=>k==='min'?Math.min(p.s,p.t):p[k];
  g+='<polyline stroke="'+c+'" fill="none" stroke-width="2.3" points="'+f.map(p=>X(p.angle)+','+Y(v(p))).join(' ')+'"/>';
  for(const p of f)g+='<circle cx="'+X(p.angle)+'" cy="'+Y(v(p))+'" r="2.6" fill="'+(k!=='min'&&v(p)<.4?'#c94718':c)+'"><title>'+p.angle+'° '+k.toUpperCase()+' '+fmt(v(p),5)+'</title></circle>'
 }
 return g
}
function view(r,ref,t,rows){
 const opts=Object.values(all).filter(x=>x.fields&&x.id!==r.id);
 const problems=[...r.errors,...r.review,...r.issues.map(i=>i==='MTF'?'最低 MTF 还差 '+fmt(.4-r.worst)+'，位于 '+r.angle+'° '+r.axis:i+' 超出范围'),...r.process];
 const lines=a=>a.map(x=>'<div class="line">'+esc(x)+'</div>').join('');
 const metrics=[['焦距 / mm',r.efl,Math.abs(r.efl-38)<=.01],['F 数',r.fno,Math.abs(r.fno-2.5)<=.001],['总长 / mm',r.total,r.total<=60],['后截距 / mm',r.back,r.back>=10],['最低 MTF',r.worst,r.worst>=.4]];
 const header='<div class="panel"><div class="row"><h2>'+short(r)+'</h2>'+chip(status(r),r.passed?'ok':'warn')+'<div class="grow"></div><a href="/export/'+r.id+'.zmx">导出 ZMX</a><a href="/export/'+r.id+'.json">导出数据</a>'+(r.valid?'<button id="again">从此处续算</button>':'')+'</div><div class="sub">'+esc(r.family)+' · '+esc(r.catalogs.join(' / '))+' · 最大绝对畸变 '+fmt(r.distortion,3)+'%'+(r.optimizer?' · '+esc(r.optimizer)+' / '+esc(r.method):'')+' · 最弱 '+r.angle+'° '+r.axis+'</div><div class="numbers">'+metrics.map(([k,v,ok])=>'<div><small>'+k+'</small><b class="'+(ok?'':'bad')+'">'+fmt(v)+'</b></div>').join('')+'</div></div>';
 const charts='<div class="charts"><section class="panel"><div class="row"><h3>镜头剖面</h3><div class="grow"></div><small>'+r.count+' 片 · 橙线为光阑</small></div><svg viewBox="0 0 420 232">'+section(r)+'</svg></section><section class="panel"><div class="row"><h3>MTF</h3><small style="color:#155abb">● 子午 T</small><small style="color:#048278">● 弧矢 S</small><small>对照取较低值</small></div><svg viewBox="0 0 420 232">'+mtf(r,ref)+'</svg></section></div>';
 const history='<section class="panel"><div class="row"><h3>'+(t?'存档记录':'全部镜头')+'</h3><div class="grow"></div>对照<select id="compare"><option value="-">不对照</option>'+opts.map(x=>'<option value="'+x.id+'" '+(ref===x?'selected':'')+'>'+short(x)+' · '+x.id.slice(-6)+'</option>').join('')+'</select></div>'+
 table('镜头|状态|最低 MTF|后两片 / D|总长 / mm|后截距 / mm',rows.map(x=>x.error?'<tr><td>'+short(x)+'</td><td colspan="5">'+esc(x.error)+'</td></tr>':'<tr data-id="'+x.id+'" class="'+(x===r?'chosen':'')+'">'+cells([(x.id===t?.best?'★ ':'')+short(x)+(x.selected&&!t?' · 代表':'')+(x.branch?' · 分支':'')+(x.duplicate?' · 重复':''),status(x),fmt(x.worst),fmt(x.units.tail.power,2),fmt(x.total,3),fmt(x.back,3)])+'</tr>').join(''))+'</section>';
 const units=Object.entries(r.units).map(([k,u])=>{
  const b=ref&&JSON.stringify(ref.layout)===JSON.stringify(r.layout)?ref.units[k]:null;
  return '<tr>'+cells([label(k),u.first+'–'+u.last,esc(u.materials.join(' / ')),u.direction,fmt(u.power,2),b?fmt(b.power,2):'·',b&&b.direction!==u.direction?'<span class="bad">弯曲变化</span>':''])+'</tr>'
 }).join('');
 const details='<section class="panel"><details open><summary>片组作用 · d 光光焦度</summary>'+table('对象|面号|材料|曲率方向|当前 / D|对照 / D|变化',units)+'</details><details><summary>逐面间距 · mm</summary>'+table('面号|类型|介质|中心|共同半径|同高边缘|最小间距|原 ETVA',r.surfaces.map(x=>'<tr>'+cells([x.id,x.role,esc(x.glass||'空气'),fmt(x.thick),fmt(x.common),fmt(x.atEdge),'<span class="'+(x.minimum<(x.glass?2:.5)?'bad':'')+'">'+fmt(x.minimum)+'</span>',fmt(x.edge)])+'</tr>').join(''))+'</details><details><summary>31 个视场 · 40 lp/mm</summary>'+table('角度|子午|弧矢|像高 / mm|畸变 %',r.fields.map(p=>'<tr>'+cells([p.angle+'°',fmt(p.t,6),fmt(p.s,6),fmt(p.height),fmt(p.distortion)])+'</tr>').join(''))+'</details><p class="sub">'+esc(r.original||r.file)+'</p></section>';
 const right='<section class="panel"><div class="row"><h3>课设验收</h3><div class="grow"></div>'+chip((31-r.failed.length)+' / 31 视场')+'</div><div class="bad">'+lines(problems)+'</div>'+(r.failed.length?'<details><summary>未达标视场</summary>'+lines(r.fields.filter(p=>Math.min(p.s,p.t)<.4).map(p=>p.angle+'°　T '+fmt(p.t)+'　S '+fmt(p.s)))+'</details>':'')+'<p class="line">'+esc(r.assembly)+'</p><div class="sub">38 ± 0.01 mm · F2.5 ± 0.001<br>总长 ≤ 60 mm · 后截距 ≥ 10 mm<br>两个方向 MTF ≥ 0.4</div></section>'+
 '<section class="panel"><h3>结构诊断</h3><div class="line">后两片合成 '+fmt(r.units.tail.power,2)+' D</div><small>'+(t&&r.parent?'与上一轮比较':'与课设第 4 版比较')+'</small>'+lines((r.changes||[]).map(s=>s.replace(/^(tail|[GL]\d+)/,label)))+(r.duplicate?'<p>处方重复 · '+short(all[r.duplicate])+'</p>':'')+(ref?'<div class="line">相对所选对照<br>最低 MTF 变化 '+fmt(r.worst-ref.worst)+'<br>总长变化 '+fmt(r.total-ref.total)+' mm</div>':'')+'</section>';
 return header+'<div class="dashboard"><div>'+charts+progress(t,r)+diagnostics(t)+history+details+'</div><div class="right">'+right+'</div></div>'
}
function render(){
 const t=data.tasks.find(t=>t.id===task),rows=t?t.records:data.library;
 all=Object.fromEntries([...data.library,...data.tasks.flatMap(x=>x.records)].map(r=>[r.id,r]));
 const r=rows.find(x=>x.id===focus)||rows.find(x=>x.id===t?.best)||rows.find(x=>x.kind==='V0.1'&&x.fields)||rows.find(x=>x.fields);
 const ref=compare?all[compare]:t?rows[0]:rows.find(x=>x.name==='初始第二版4.zmx');
 $('license').textContent=data.license;$('message').textContent=data.message;$('message').hidden=!data.message;
 $('home').textContent='镜头库　'+data.library.length;$('home').className=t?'':'on';
 document.querySelector('nav').innerHTML=data.tasks.map(x=>'<button data-task="'+x.id+'" class="'+(x===t?'on':'')+'">'+esc(x.name)+'<small>'+esc(x.state)+' · '+x.counter+' 轮 · '+esc(x.id.slice(4,8)+' '+x.id.slice(9,11)+':'+x.id.slice(11,13))+'</small></button>').join('');
 const running=t&&data.running.includes(task);
 $('task').innerHTML=t?'<div class="row"><h1>'+esc(t.name)+'</h1>'+chip(t.state)+'<span>剩余 '+Math.ceil(t.remaining)+' 秒</span><div class="grow"></div><button data-pick="'+t.best+'">历史最佳</button><button data-pick="'+t.last+'">上一有效存档</button>'+(running?'<button data-cmd="暂停">暂停</button><button data-cmd="停止">停止</button>':t.remaining>0?'<button data-cmd="恢复">恢复</button>':'')+'</div><div class="sub">'+esc(t.active)+'　'+esc(t.events.at(-1)||'')+'</div>':'<h1>镜头库</h1><div class="sub">同类结构优先选取必达项缺口最小的有效处方。失败存档默认仅供诊断。</div>';
 if(t?.firstPass){
  const banner=$('task').querySelector('.sub');
  if(!running)banner.textContent='已保留首次达标副本和历史最佳 · '+(t.records.length-t.seeds.length)+' 轮完成独立复核';
  $('task').querySelector('[data-pick]').insertAdjacentHTML('beforebegin','<button data-pick="'+t.firstPass+'">首次达标</button>');
 }
 const next=[task,focus,compare,t?.best,t?.diagnostics?.length,t?.probes?.length,t?.counter,t?.events.length,t?.state,rows.length,data.library.length,data.tasks.map(x=>x.records.length)].join('/');
 if(sig===next)return;
 sig=next;
 const scroll=$('work').querySelector('.scroll')?.scrollTop||0;
 $('work').innerHTML=r?view(r,ref===r?null:ref,t,rows):'<div class="panel">请导入课设镜头。'+rows.map(x=>'<p>'+short(x)+' '+esc(x.error)+'</p>').join('')+'</div>';
 if(r){
  $('compare').onchange=e=>{compare=e.target.value;render()};
  $('work').querySelector('.scroll').scrollTop=scroll;
  if($('again')){
   $('again').onclick=()=>dialog('start',r);
   $('again').insertAdjacentHTML('beforebegin','<button id="diagnose">像差诊断</button>');
   $('diagnose').onclick=()=>dialog('diagnose',r)
  }
 }
}
async function refresh(){
 if(busy)return;busy=true;
 try{data=await (await fetch('/state')).json();render()}catch(e){$('license').textContent='连接失败 · '+e.message}finally{busy=false}
}
const toggles={curvature:'曲率',glassThickness:'玻璃厚度',airGap:'普通空气隙',moveStop:'光阑两侧间隔',fitGlass:'主动试换玻璃',flip:'允许改变弯曲方向',probe:'停滞时对照总长 +1 mm（仅诊断）'};
function dialog(type,source){
 mode=type;locks={};$('problem').textContent='';
 $('title').textContent={settings:'系统设置',import:'导入镜头',start:'新建优化任务'}[type];
 $('submit').textContent={settings:'保存并重新检查',import:'开始复核',start:'开始优化'}[type];
 if(type==='diagnose'){
  $('title').textContent='像差诊断';
  $('submit').textContent='开始分析';
  $('options').innerHTML='<p>'+short(source)+' · '+source.angle+'° '+source.axis+'</p><p>用副本分别计算三种波长和多色 MTF，并在 ±100 μm 内扫描焦点。</p><fieldset><label><input type="checkbox" id="lengthTest">追加总长 +1 mm 对照</label><p class="sub">两份副本使用相同起点和循环数，只改变总长目标。结果单独保存，均不进入正式排名。</p></fieldset>';
  $('lengthTest').dataset.id=source.id
 }else if(type==='settings'){
  $('options').innerHTML='<p>'+esc(data.license)+' · 可用内存 '+data.free+' GiB</p><fieldset><legend>并行上限</legend><select id="limit"><option value="1">单任务 · 24 核</option><option value="2">双任务 · 各 12 核</option></select><p class="sub">只剩一个任务时，下一轮使用 24 核。可用内存不足 3 GiB 时暂停接收第二个任务。</p></fieldset>';
  $('limit').value=data.limit
 }else if(type==='import'){
  $('options').innerHTML='<p>选择本地 ZMX 或 ZOS 文件，原件保留。</p><fieldset><input type="file" id="files" multiple accept=".zmx,.zos"><p class="sub">留空时扫描项目目录的课设和失败存档，跳过已导入的文件。</p></fieldset>'
 }else{
  const list=source?[source]:data.library;
  const keys=['L1','L2','L3','L4','L5','L6','L7','L8','G1','G2','G3','G4','G5','G6','tail'];
  $('options').innerHTML='<label>名称<input id="name" maxlength="50" value="'+(source?'续算 · '+short(source):'课设优化')+'"></label><label>预算（秒）<input type="number" id="seconds" min="1" max="86400" required value="300" style="width:100px"></label>'+
   '<fieldset><legend>起点 · 同处方只跑一次</legend>'+(!source&&data.courseSeeds?.length?'<button type="button" id="courseOnly">只选课设原稿代表</button> <button type="button" id="allSeeds">恢复全库默认</button><p class="sub">原稿代表在课设原始文件内重新选择，排除历史快照和失败存档。</p>':'')+'<div class="checks">'+list.map(x=>'<label><input name="seed" type="checkbox" value="'+x.id+'" '+(!x.valid?'disabled':source||x.selected?'checked':'')+'>'+short(x)+' <small>'+esc(x.kind)+' · '+(x.valid?'最低 MTF '+fmt(x.worst):status(x))+'</small></label>').join('')+'</div></fieldset>'+
   '<fieldset><legend>开放变量</legend>'+Object.entries(toggles).map(([k,v])=>'<label><input id="'+k+'" type="checkbox" checked>'+v+'</label>').join('')+'<br>'+['塑料','拆片','合片','增片','删片','胶合变化','非球面','非球面阶数'].map(s=>'<label><input type="checkbox" disabled>'+s+'</label>').join('')+'<p class="sub">灰色项暂不可用。课设禁用非球面。</p></fieldset>'+
   '<fieldset><legend>局部锁定</legend><select id="unit">'+keys.map(k=>'<option value="'+k+'">'+label(k)+'</option>').join('')+'</select> '+Object.entries({direction:'方向',materials:'材料',sign:'光焦度符号'}).map(([k,v])=>'<label><input type="checkbox" name="rule" value="'+k+'">'+v+'</label>').join('')+'<div class="sub" id="locked"></div></fieldset>'+
   '<label>粗调与恢复循环<select id="roughCycles"><option>1</option><option>5</option><option>10</option><option selected>50</option></select></label><label>精修循环<select id="cycles"><option>1</option><option>5</option><option selected>10</option></select></label><label>停滞轮数<input type="number" id="stale" style="width:70px" value="2" min="1" max="10" required></label><p class="sub">按起点状态选择阶段。允许换玻璃时，粗调可用模型玻璃匹配实际牌号。单轮超时后缩短到 1 次重试。到时或暂停后，当前轮次将完成复核并保存。</p>';
  if($('courseOnly')){
   const pick=ids=>document.querySelectorAll('[name=seed]').forEach(el=>el.checked=!el.disabled&&ids.includes(el.value));
   $('courseOnly').onclick=()=>pick(data.courseSeeds);
   $('allSeeds').onclick=()=>pick(list.filter(r=>r.selected).map(r=>r.id))
  }
  const rules=[...document.querySelectorAll('[name=rule]')];
  $('unit').onchange=()=>rules.forEach(x=>x.checked=!!locks[$('unit').value]?.includes(x.value));
  rules.forEach(x=>x.onchange=()=>{
   const k=$('unit').value;locks[k]=rules.filter(c=>c.checked).map(c=>c.value);
   if(!locks[k].length)delete locks[k];
   $('locked').textContent='已锁定 '+Object.keys(locks).map(label).join('，')
  })
 }
 $('dialog').showModal()
}
$('form').onsubmit=async e=>{
 e.preventDefault();$('submit').disabled=true;
 try{
  const p={cmd:mode};
  if(mode==='diagnose'){p.id=$('lengthTest').dataset.id;p.lengthTest=$('lengthTest').checked}
  if(mode==='settings')p.limit=+$('limit').value;
  if(mode==='import'){
   p.files=[];
   for(const file of $('files').files){
    if(file.size>20*1024*1024)throw Error('单个镜头超过 20 MiB');
    const data=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(file)});
    p.files.push({name:file.name,data})
   }
  }
  if(mode==='start'){
   p.ids=[...document.querySelectorAll('[name=seed]:checked')].map(x=>x.value);
   p.name=$('name').value;p.locks=locks;
   for(const k of ['seconds','roughCycles','cycles','stale'])p[k]=+$(k).value;
   for(const k of Object.keys(toggles))p[k]=$(k).checked
  }
  const out=await act(p);$('dialog').close();
  if(mode==='start'||mode==='import'||mode==='diagnose'){task=out.id||'';focus=compare=''}
  await refresh()
 }catch(e){alertUser(e.message)}finally{$('submit').disabled=false}
};
$('home').onclick=()=>selectTask('');
$('settings').onclick=()=>dialog('settings');
$('create').onclick=()=>dialog('start');
$('import').onclick=()=>dialog('import');
$('cancel').onclick=()=>$('dialog').close();
document.addEventListener('click',async e=>{
 const x=e.target.closest('[data-task],[data-id],[data-pick],[data-cmd]')?.dataset;
 if(!x)return;
 if(x.task)selectTask(x.task);
 if(x.id||x.pick){focus=x.id||x.pick;if(compare===focus)compare='';render()}
 if(x.cmd){try{await act({cmd:x.cmd,id:task});await refresh()}catch(err){alertUser(err.message)}}
});
refresh();setInterval(refresh,2500);

function focusChart(d){
 const X=u=>40+1.72*(u+100),Y=v=>184-v*164;
 const colors=['#152b49','#2166de','#147d69','#c24827'];
 let g='';
 for(let y=0;y<=1;y+=.2){
  g+='<path d="M40 '+Y(y)+'H384" stroke="'+(y===.4?'#e8a183':'#dde7f2')+'" stroke-dasharray="4 3"/><text x="9" y="'+(Y(y)+4)+'">'+fmt(y,1)+'</text>';
 }
 for(const x of [-100,-50,0,50,100])g+='<text text-anchor="middle" x="'+X(x)+'" y="204">'+x+'</text>';
 g+='<path d="M212 20V184" stroke="#8595a8" stroke-dasharray="4 3"/>';
 for(const [i,c] of colors.entries()){
  const value=p=>p[d.axis.toLowerCase()][i],peak=d.peaks[d.axis.toLowerCase()][i];
  g+='<polyline fill="none" stroke="'+c+'" stroke-width="'+(i?2:3)+'" points="'+d.sweep.map(p=>X(p.um)+','+Y(value(p))).join(' ')+'"/>';
  for(const p of d.sweep)g+='<circle cx="'+X(p.um)+'" cy="'+Y(value(p))+'" r="'+(p.um===peak.um?4:1.8)+'" fill="'+c+'"><title>'+['多色','F','d','C'][i]+' '+p.um+' μm · '+fmt(value(p))+'</title></circle>'
 }
 return '<svg viewBox="0 0 420 215" aria-label="离焦 MTF 曲线">'+g+'</svg><div class="sub">像面位移 / μm · 步长 10 μm · 大点为峰值</div>'
}
function reportBlock(t,d,i){
 const source=all[d.parent],axis=d.axis?.toLowerCase();
 const heading='诊断 '+(i+1)+' · '+(source?short(source):esc(d.parent));
 if(d.error)return '<div class="line bad">'+heading+'　'+esc(d.error)+'</div>';
 const waves=['多色','F 蓝','d 黄','C 红'],colors=['#152b49','#2166de','#147d69','#c24827'];
 const waveRows=waves.map((w,j)=>{
   const pk=d.peaks[axis][j];
   return '<tr>'+cells(['<span style="color:'+colors[j]+'">● '+w+'</span>',fmt(d.zero[axis][j]),pk.um+(pk.clipped?' 边界':''),fmt(pk.mtf)])+'</tr>'
 }).join('');
 const keys=['SPHA','COMA','ASTI','FCUR','CLA','CTR'];
 const seidel=Object.entries(d.seidel).map(([id,s])=>'<tr>'+cells([esc(id),...keys.map(k=>fmt(s[k],5))])+'</tr>').join('');
 const plans=(d.alternatives||[]).map(p=>'<tr>'+cells([label(p.group),esc(Object.entries(p.replace).map(([n,g])=>n+' '+g).join(' / ')),p.coefficient,fmt(p.contribution,5)])+'</tr>').join('');
 const action=d.planned?' · 计划试换 '+label(d.planned.group)+' '+Object.values(d.planned.replace).join(' / '):'';
 return '<details class="diagnosis" '+(i===t.diagnostics.length-1?'open':'')+'><summary>'+heading+'　'+d.angle+'° '+d.axis+'</summary>'+
  '<p class="sub">'+esc(d.reasons.join(' · '))+'</p><p class="line">'+esc(d.facts.join('。'))+'。</p>'+
  '<div class="charts"><div>'+focusChart(d)+'</div><div>'+table('波长|原焦面|位移 μm|峰值',waveRows)+'</div></div>'+
  '<p class="decision">'+esc(d.action+action)+'</p>'+
  '<p class="sub">多色 T−S 峰位差 '+d.splitTS+' μm · 垂轴色差 C−F '+fmt(d.lateral,2)+' μm · 中心近轴焦差 C−F '+fmt(d.paraxialFC,1)+' μm</p>'+
  '<p class="sub">d 光场曲（'+fmt(d.fcAngle,1)+'°）T '+fmt(d.fcT,2)+' μm / S '+fmt(d.fcS,2)+' μm · 子午光扇偶对称分量 '+fmt(d.fanEven,2)+' μm</p>'+
  (seidel?'<details><summary>逐面赛德尔系数</summary>'+table('面|球差|彗差|像散|场曲|轴向色差|垂轴色差',seidel)+'</details>':'')+
  (plans?'<details><summary>候选玻璃及优先级依据</summary>'+table('镜组|面号及牌号|系数|绝对值之和',plans)+'</details>':'')+
  '<div class="sub">'+esc(d.warnings.join(' · '))+'</div><a href="/diagnosis/'+t.id+'/'+i+'">下载原始分析与扫描数据</a></details>'
}
function diagnostics(t){
 if(!t)return '';
 const reports=t.diagnostics||[],probes=t.probes||[];
 const trials=t.records.filter(x=>!t.seeds.includes(x.id)&&all[x.parent]).map(x=>[x,x.surfaces.filter((s,i)=>s.glass&&s.glass!==all[x.parent].surfaces[i]?.glass)]).filter(([,changes])=>changes.length);
 const combinations=new Set(t.records.filter(x=>x.valid).map(x=>x.surfaces.map(s=>s.glass).join('|')));
 const log=trials.map(([x,changes])=>'<tr>'+cells([short(x),esc(changes.map(s=>s.id+' '+s.glass).join(' / ')),fmt(x.worst),x.valid?(x.id===t.best?'最佳':'已复核'):'已淘汰'])+'</tr>').join('');
 return '<section class="panel"><div class="row"><h3>诊断与策略</h3><div class="grow"></div>'+chip(trials.length+' 次换玻璃复核')+chip(combinations.size+' 套玻璃')+'</div>'+
  reports.map((d,i)=>reportBlock(t,d,i)).reverse().join('')+
  (log?table('试验存档|实际替换|最低 MTF|结果',log):'')+
  probes.map(p=>'<p class="line"><b>总长对照 · 仅诊断'+(p.stopFixed?' · 光阑间隔固定':'')+'</b><br>'+esc(p.verdict)+(p.relaxed?'<br>长度 '+fmt(p.control.total,3)+' → '+fmt(p.relaxed.total,3)+' mm　最低 MTF '+fmt(p.control.worst)+' → '+fmt(p.relaxed.worst)+
  (p.control.usable&&p.relaxed.usable?'':'<br>'+esc([...(p.control.process||[]),...(p.relaxed.process||[])].join('，'))):'')+'</p>').join('')+
  (t.events.length?'<details><summary>任务日志</summary>'+t.events.map(e=>'<div class="line">'+esc(e)+'</div>').join('')+'</details>':'')+'</section>'
}
