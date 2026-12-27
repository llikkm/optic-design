"""Create the self-contained comparison from verified data, without modifying task state."""
import json
import os
import sys
from pathlib import Path
from review_abcd import DATA, read, resolve_file, validate, groups


def compact(r):
    return dict(name=r['name'],worst=r['worst'],penalty=r['penalty'],valid=r['valid'],family=r['family'],
                reasons=r['review']+r['errors'],selected=r.get('selected',False),
                key=r['id'].split('-')[-1],angle=r['angle'],axis=r['axis'])


def build(root):
    bundle={}
    for key,parent,c in groups(root):
        folder=parent/c
        summary,rows=validate(parent,c,root)
        task=read(DATA/'tasks'/summary['task']/'task.json')
        idx={r['id']:r for r in task['records']}
        for entry,r in zip(rows,task['records'],strict=True):
            entry['link']=Path(os.path.relpath(resolve_file(r),root)).as_posix()
            entry['origin']=entry['存档'] if r['id'] in task['seeds'] else next(
                e['origin'] for e in rows if e['存档']==entry['上一轮'])
            entry['curve']=[[p['t'],p['s']] for p in r['fields']]
            entry['changed']=[] if r['id'] in task['seeds'] else [
                '面 '+str(s['id'])+' '+old['glass']+' → '+s['glass']
                for old,s in zip(idx[r['parent']]['surfaces'],r['surfaces']) if old['glass']!=s['glass']]
        bundle[key]=dict(rows=rows,summary=summary,inputs=[compact(r) for r in read(folder/'inputs.json')],
                       logs=task['events'],name=task['name'])
    data=json.dumps(bundle,ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    dest=root/'四组实验对照.html'
    dest.write_text(PAGE.replace('__DATA__',data),encoding='utf8')
    print(dest)


PAGE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AutoLens · 起点与阶段对照</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1260px;background:#f2f5fb;color:#182c45;font:14px/1.65 "Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums;padding:30px 22px}
small,p{color:#526781}h1,h2,h3,p{margin:0 0 9px}h1{font-size:25px}h2{font-size:18px}h3{font-size:15px}
nav,.grid{display:grid;gap:14px}nav{grid-template-columns:repeat(4,1fr);margin:18px 0}.grid{grid-template-columns:1fr 1fr}
article,button{background:white;border:1px solid #dae3f0;border-radius:18px;min-width:0;padding:18px;margin:0 0 14px}
button{cursor:pointer;font:inherit;text-align:left;color:inherit;margin:0;padding:14px 16px}
button.selected{border:2px solid #1d5ab7;padding:13px 15px;background:#ebf3ff}button b{display:block;font-size:24px}
a,.blue{color:#165abd}.green{color:#00755b}.warn{color:#ac491a}.muted{color:#78889c}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:16px}.grow{flex:1}.scroll{overflow:auto}table{border-collapse:collapse;white-space:nowrap;text-align:right;width:100%;font-size:13px}td,th{padding:8px 10px;border-bottom:1px solid #e3ebf5}th{background:#f3f7fc;font-weight:500}td:first-child,th:first-child{text-align:left}tr[data-k]{cursor:pointer}tr[data-k]:hover,tr.active{background:#e2efff}svg{width:100%;display:block;font:13px 'Segoe UI';fill:#51627b}summary{cursor:pointer;color:#165abd}details p{margin-top:8px}#issues{overflow-wrap:anywhere}.tag{background:#e7eef9;color:#254c85;border-radius:20px;padding:4px 12px}

@media(min-width:841px){nav:has(button:nth-child(6):last-child){grid-template-columns:repeat(3,1fr)}}
@media(max-width:840px){nav{grid-template-columns:1fr 1fr}.grid{display:block}body{padding:14px}}
#trace svg{min-width:640px;max-height:225px}#trace g{cursor:pointer}#trace g:hover rect,#trace g:focus rect{fill:#edf4ff}
</style><h1>AutoLens · 起点与阶段对照</h1>
<p>40 lp/mm · 0° 到 30° 每隔 1° · 两方向均 ≥ 0.4，且通过尺寸及模型检查。卡片显示综合排名第一的存档。点击可切换实验。</p>
<nav></nav><article id="info"></article><article id="trace"></article><section id="focus"></section>
<article><h2>逐轮存档</h2><p>点行查看对应处方。星号标出正式推荐，时间为该轮保存复核完成时的累计秒数。</p><div id="rounds"></div></article>
<article id="dispatch"></article><article id="pick"></article><article><details><summary>决策与异常记录</summary><div id="logs"></div></details></article>
<script>
const db=__DATA__, $=x=>document.getElementById(x),f=(x,d=4)=>Number.isFinite(x)?x.toFixed(d):'待核';
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const table=(head,rows)=>'<div class="scroll"><table><thead><tr>'+head.split('|').map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table></div>';
const tr=(cells,key='')=>'<tr'+(key?' data-k="'+key+'"':'')+'>'+cells.map(x=>'<td>'+x+'</td>').join('')+'</tr>';
const status=r=>r.达标?'<span class="green">达标</span>':r.有效?'<span class="warn">未达标</span>':'淘汰';
const labels={A:'快照复现',B:'原始第二版2',C:'七份原稿选型',C0:'七份原稿 · 调度调整前',D:'新作8',D0:'新作8 · 扩展视场修复前',B24:'原始第二版2 · 单独',D24:'新作8 · 单独',D1:'新作8 · 单循环'};
let current;
function lineage(rows,key){
 const path=[];
 for(let r=rows.find(x=>x.存档===key);r;r=rows.find(x=>x.存档===r.上一轮))path.unshift(r);
 if(path.length<2){$('trace').hidden=true;return}
 $('trace').hidden=false;
 const step=Math.max(90,930/(path.length-1)),X=i=>68+i*step,Y=v=>175-v*205;
 const w=X(path.length-1)+60;
 let svg='<svg viewBox="0 0 '+w+' 224" style="min-width:'+Math.max(640,w*.8)+'px">';
 for(let i=0;i<=4;i++)svg+='<path d="M32 '+Y(i/5)+'H'+(w-20)+'" stroke="'+(i===2?'#c6693f':'#dce4ed')+'" stroke-dasharray="5 3"/><text x="2" y="'+(Y(i/5)+4)+'">'+f(i/5,1)+'</text>';
 for(const [k,color] of [['中位MTF','#00755b'],['最低MTF','#165abd']]){
  svg+='<polyline fill="none" stroke="'+color+'" stroke-width="2.5" points="'+path.map((r,i)=>X(i)+','+Y(r[k])).join(' ')+'"/>';
 }
 path.forEach((r,i)=>{
  svg+='<g data-step="'+r.存档+'" role="button" tabindex="0"><title>'+esc(r.阶段)+' · 中位 '+f(r.中位MTF,5)+' · 最低 '+f(r.最低MTF,5)+'</title><rect x="'+(X(i)-40)+'" y="1" width="80" height="219" fill="transparent" fill-opacity=".35"/>';
  for(const [k,color] of [['中位MTF','#00755b'],['最低MTF','#165abd']])svg+='<circle cx="'+X(i)+'" cy="'+Y(r[k])+'" r="4" fill="'+color+'"/>';
  svg+='<text x="'+X(i)+'" y="'+(Y(r.最低MTF)+17)+'" text-anchor="middle">'+f(r.最低MTF,5)+'</text><text x="'+X(i)+'" y="213" text-anchor="middle">'+(i?'第 '+Number(r.存档.slice(1))+' 轮':'起点')+'</text></g>';
 });
 $('trace').innerHTML='<h2>推荐处方的优化过程</h2><p><span class="blue">● 最低 MTF</span>　<span class="green">● 全视场中位数</span>　沿父处方回溯，点击各轮查看详情。其他路线见逐轮存档。</p><div class="scroll">'+svg+'</svg></div>';
 $('trace').querySelectorAll('g').forEach(el=>{
  el.onclick=()=>select(el.dataset.step);
  el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(el.dataset.step)}};
 });
}
function chart(r,base){
 const X=i=>40+15*i,Y=v=>200-180*v;
 let g='';
 for(let i=0;i<=5;i++)g+='<path stroke="'+(i===2?'#ce6935':'#dae4ef')+'" d="M40 '+Y(i/5)+'H490" stroke-dasharray="4 3"/><text x="6" y="'+(Y(i/5)+4)+'">'+f(i/5,1)+'</text>';
 for(let i=0;i<=30;i+=5)g+='<text x="'+X(i)+'" y="223" text-anchor="middle">'+i+'°</text>';
 for(const [j,color] of [[2,'#96a4b7'],[0,'#165abd'],[1,'#00755b']]){
  const values=j===2?base.curve.map(p=>Math.min(...p)):r.curve.map(p=>p[j]);
  g+='<polyline stroke-width="2" fill="none" stroke="'+color+'" points="'+values.map((v,i)=>X(i)+','+Y(v)).join(' ')+'"/>';
  g+=values.map((v,i)=>'<circle fill="'+color+'" cx="'+X(i)+'" cy="'+Y(v)+'" r="2.8"><title>'+i+'° '+['T','S','起点'][j]+' '+f(v,6)+'</title></circle>').join('')
 }
 return '<svg viewBox="0 0 520 230">'+g+'</svg>'
}
function select(k){
 const rows=db[current].rows,r=rows.find(x=>x.存档===k),base=rows.find(x=>x.存档===r.origin);
 const groups=[['光阑前胶合组','G3'],['光阑后胶合组','G4'],['第 7 片','L7'],['第 8 片','L8'],['末两片合成','tail']];
 $('focus').innerHTML='<div class="grid"><article><div class="row"><h2>'+k+' · '+status(r)+'</h2><div class="grow"></div><a href="'+r.link+'">打开 ZMX</a></div><p><span class="blue">● 子午 T</span>　<span class="green">● 弧矢 S</span>　<span class="muted">● 同路线起点较低值</span></p>'+chart(r,base)+'<div>最低 '+f(r.最低MTF,6)+' · '+r.最弱视场+'° '+r.方向+'　双向通过 '+r.双向通过数+'/31</div><div>中位 MTF '+f(r.中位MTF,5)+'　像质缺口 '+f(r.像质缺口,4)+'　尺寸缺口 '+f(r.尺寸缺口,4)+'</div></article>'+
 '<article><h2>片组变化 · d 光光焦度</h2>'+table('对象|起点 D|所选 D|所选曲率符号',groups.map(([name,g])=>tr([name,f(base[g+'光焦度D'],2),f(r[g+'光焦度D'],2),g==='L7'?r.单片方向7:g==='L8'?r.单片方向8:'·'])))+'<p>与父处方比较 · '+esc(r.相对父处方||(r.上一轮?'未发现反转':'起点'))+'</p><p>与原始第 4 版比较 · '+esc(r.相对第4版||'未发现反转')+'</p><div>本轮换玻璃 · '+esc(r.changed.join('，')||'无')+'</div></article></div>'+
 '<article><div class="row"><strong>焦距 '+f(r.焦距mm)+' mm</strong><strong>F'+f(r.F数)+'</strong><span>总长 '+f(r.总长mm)+' mm</span><span>后截距 '+f(r.后截距mm)+' mm</span><span>面 11 后最小间距 '+f(r.面11后最小间距mm)+' mm</span><span>最大绝对畸变 '+f(r['最大绝对畸变%'],3)+'%</span></div><div id="issues" class="'+(r.达标?'green':'warn')+'">'+esc(r.未过项||'课设程序判据均通过')+'</div></article>';
 document.querySelectorAll('[data-k]').forEach(el=>el.classList.toggle('active',el.dataset.k===k))
}
function show(c){
 current=c;
 const q=db[c],s=q.summary,rows=q.rows;
 document.querySelectorAll('button').forEach(b=>b.classList.toggle('selected',b.dataset.c===c));
 $('info').innerHTML='<div class="row"><h2>'+esc(q.name)+'</h2><span class="tag">'+s.cores+' 核 · '+s.seconds+' 秒 · '+esc(s.state)+'</span><span>'+s.completed+' / '+s.rounds+' 轮完成复核</span><span>'+s.glassCount+' 套有效玻璃组合（含起点）</span><span>'+s.diagnostics+' 次诊断</span><span>'+s.routes+' 条路线</span></div><div>'+(s.completed?'最佳存档':'仅保留起点')+'独立重开 · '+s.checks.map(x=>'采样 '+x.sample+' 最低 '+f(x.worst,6)+'，'+(x.passed?'达标':'未达标')).join('　')+'</div>';
 $('dispatch').innerHTML='<h2>实际派发</h2>'+table('轮次|优化器|优化采样|循环|拟换玻璃|结果',s.attempts.map(j=>tr([j.轮次,j.优化器+' · '+j.方法,j.优化采样,j.循环,esc(j.拟换玻璃||'无'),esc(j.结果)])))+'<p>优化采样只影响当轮计算。正式验收用采样 4，达标后另用采样 5 复核最佳。超时轮未取得完整处方。</p>';
 $('rounds').innerHTML=table('存档|来源|承接|累计秒|阶段|最低 MTF|中位 MTF|最弱|双向通过|搜索缺口|结果',rows.map(r=>tr([(r.推荐?'★ ':'')+r.存档,esc(r.原始来源.replace('LENS课程设计报告反摄远物镜更新','')),r.上一轮||'·',f(r.完成秒,1),r.阶段,f(r.最低MTF,6),f(r.中位MTF,5),r.最弱视场+'° '+r.方向,r.双向通过数+'/31',f(r.搜索缺口,4),status(r)],r.存档)));
 document.querySelectorAll('[data-k]').forEach(el=>el.onclick=()=>select(el.dataset.k));
 $('pick').innerHTML='<h2>本组独立输入</h2>'+table('文件|片组|最低 MTF|缺口|选择',q.inputs.map(r=>tr([esc(r.name),esc(r.family),f(r.worst,5),f(r.penalty,3),r.selected?'入选':r.valid?'同类备选':esc(r.reasons.join('，'))])))+(s.policy?'<p>输入按原始课设缺口选取同类代表。搜索时像质和尺寸各占一半，均以缺口小为优。达标后按最低 MTF 排名。</p>':'<p>缺口为各项归一化超限量之和，越小越好。MTF 只计算最差点的缺口，双向通过数不计分。第 4 版用于事后对照。</p>');
 $('logs').innerHTML=q.logs.map(s=>'<p>'+esc(s)+'</p>').join('')||'无';
 lineage(rows,s.best.存档);
 select(s.best.存档)
}
document.querySelector('nav').innerHTML=Object.keys(db).map(c=>{const q=db[c];return '<button data-c="'+c+'">'+esc(c)+' · '+esc(labels[c]||q.name)+'<b>'+f(q.summary.best.最低MTF,5)+'</b>'+(q.summary.completed?status(q.summary.best):'仅起点')+'　'+q.summary.best.双向通过数+'/31 视场</button>'}).join('');
document.querySelectorAll('button').forEach(b=>b.onclick=()=>show(b.dataset.c));show(db.B?'B':Object.keys(db)[0])
</script></html>"""


if __name__=='__main__':
    build(Path(sys.argv[1]).resolve())
