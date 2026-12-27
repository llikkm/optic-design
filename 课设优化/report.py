"""Self-contained comparison page. It opens offline and uses no third-party scripts."""
import json


def render(folder, cfg, results, best):
    count = len(cfg['inputs']) * (1+len(cfg['stages']))
    content = dict(rows=results, best=best['tag'], count=count, cfg={key:cfg[key] for key in
                   ['frequency','fields','threshold','focal','focalTolerance','fTolerance','fNumber',
                    'distortionGoal','lengthMax','backMin','minGlass','minAir','originals'] if key in cfg})
    payload = json.dumps(content, ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    (folder/'index.html').write_text(PAGE.replace('/*DATA*/',payload),encoding='utf8')


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>课设复核 · 反摄远物镜</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#162e43;font:15px/1.65 "Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1140px;margin:auto;padding:30px 18px}header{padding:22px 26px;background:#112d42;color:white;border-radius:16px}
header p{color:#d3e2ec;margin:3px 0}h1{font-size:27px;margin:5px 0 10px}h2{font-size:18px;margin:0 0 10px}section{background:white;border:1px solid #dae4ea;border-radius:14px;margin:16px 0;padding:20px}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:right}th,td{padding:8px 11px;border-bottom:1px solid #e3e9ee}th{background:#f4f7f9;font-weight:500;color:#53677c}
td:first-child,th:first-child{text-align:left}#pick tr{cursor:pointer}#pick tr:hover,.selected{background:#def3f1}
.low{color:#aa401b;font-weight:600}.ok,a{color:#006e67}button{color:#006e67;border:none;background:none;font:inherit;cursor:pointer;text-decoration:underline}
.hint{font-size:13px;color:#556b7b;margin:5px 0 12px}.verdict{font-size:16px;background:#f4f7f9;padding:12px 15px;border-radius:7px;overflow-wrap:anywhere}
summary{cursor:pointer;padding:10px 0}svg{width:100%;max-height:370px;display:block}svg text{font-size:14px;fill:#465b6b}
@media(max-width:650px){main{padding:10px}section{padding:12px}h1{font-size:21px}svg{min-width:620px}}
</style>
<main><header><p id="meta"></p><h1>反摄远物镜 · 课设复核</h1><p id="lead"></p></header>
<section><h2>各轮 Zemax 仿真结果</h2><div class="hint" id="rules"></div>
<div class="scroll"><table><thead><tr><th>选择存档</th><th>优化方法</th><th>焦距 mm</th><th>F 数</th><th>总长 mm</th><th>后截距 mm</th><th>最低 MTF</th><th>最大 |畸变|</th><th>文件</th></tr></thead><tbody id="pick"></tbody></table></div></section>
<section><h2 id="name"></h2><div id="state" class="verdict"></div><p class="hint" id="curve"></p><div class="scroll"><svg id="plot" viewBox="0 0 980 340" role="img" aria-label="MTF 随视场变化"></svg></div>
<details><summary>逐视场结果</summary><div class="scroll"><table><thead><tr><th>半视场角 °</th><th>子午 T</th><th>弧矢 S</th><th>像高 mm</th><th>畸变</th></tr></thead><tbody id="fields"></tbody></table></div></details>
<h2 style="margin:15px 0 0">球面镜组剖面</h2><p class="hint">按处方曲率与轴向间隔等比例绘制。每片两侧取共同净半径，橙色标出光阑，虚线标出像面。悬停可查看材料。</p>
<div class="scroll"><svg id="lens" viewBox="0 0 980 420" role="img" aria-label="球面镜组剖面"></svg></div>
<details open><summary>镜片与装配间距</summary><p class="hint" id="geom"></p><div class="scroll"><table><thead><tr><th>面号</th><th>面后介质</th><th>曲率半径</th><th>中心厚度</th><th>边厚 ETVA</th><th>净半径</th><th>机械半径</th></tr></thead><tbody id="surfaces"></tbody></table></div></details>
</section><div class="hint">无限远物距 · 入瞳 15.2 mm · F、d、C 等权 · d 光主波长。畸变以 d 光主光线像高相对 f·tanθ 计算。工艺检查采用 Zemax 的边厚操作数，装配前仍需复核机械外径、倒角及边缘干涉。</div></main>
<script>
const {rows,best,count,cfg:c}=/*DATA*/;
const $=id=>document.getElementById(id),fmt=(v,d=4)=>v.toFixed(d);
const label={MTF:'直接 MTF',Contrast:'对比度',Spot:'点列图',Wavefront:'波前'};
const col=(v,ok)=>'<td class="'+(ok?'':'low')+'">'+v+'</td>';
const cell=v=>col(v,true);
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const auditOnly=rows.every(r=>r.method==='复核');
const title=r=>auditOnly ? r.tag.slice(-2)+' · '+(c.originals?.[r.tag+'.zmx']?.file||r.tag) : r.tag;
const b=rows.find(r=>r.tag===best), good=!b.issues.length&&!b.process.length;
$('meta').textContent='ZOS-API   /   '+rows.length+' 个存档已复核'+(rows.length<count?'（运行未完成，预计 '+count+' 个）':'');
$('lead').textContent=(good?'抽样及厚度检查通过':'尚未全部通过')+' · 当前推荐 '+title(b)+' · 最低 MTF '+fmt(b.worst)+'，位于 '+b.angle+'° '+b.axis;
$('rules').textContent='点击存档切换曲线。判据为焦距 '+c.focal+' ± '+c.focalTolerance+' mm，F'+c.fNumber+' ± '+c.fTolerance+'，总长 ≤ '+c.lengthMax+' mm，后截距 ≥ '+c.backMin+' mm，MTF ≥ '+c.threshold+'。焦距和 F 数容差为程序设置。';
$('pick').innerHTML=rows.map((r,i)=>'<tr><td><button>'+esc(title(r))+(r===b?' ★':'')+'</button></td>'+cell((r.stage?'第 '+r.stage+' 轮 · ':'')+(label[r.method]||r.method))+col(fmt(r.efl),!r.issues.includes('焦距'))+col(fmt(r.fno,5),!r.issues.includes('F 数'))+col(fmt(r.total),r.total<=c.lengthMax)+col(fmt(r.back),r.back>=c.backMin)+col(fmt(r.worst),r.worst>=c.threshold)+cell(fmt(r.distortion,3)+'%')+'<td><a href="'+r.tag+'.zmx">ZMX</a></td></tr>').join('');
function drawLens(rows,length){
 const maxRadius=Math.max(...rows.map(r=>r.semi));
 const scale=Math.min(868/length,177/maxRadius);
 const X=z=>56+z*scale, Y=h=>204-h*scale;
 const sag=(c,h)=>c*h*h/(1+Math.sqrt(Math.max(0,1-(c*h)**2)));
 const line=(z,a,b,color,dash='')=>'<path stroke="'+color+'" stroke-width="2" stroke-dasharray="'+dash+'" d="M'+X(z)+' '+Y(a)+'V'+Y(b)+'"/>';
 let z=0,n=0,drawing='<path d="M28 204H954" stroke="#9cb1bc" stroke-dasharray="7 5"/>';
 for(let j=0;j<rows.length;j++){
   const r=rows[j],q=rows[j+1];
   if(r.stop){
     for(const sg of [-1,1]) drawing+=line(z,sg*r.semi,sg*maxRadius,'#c96327');
     drawing+='<text x="'+X(z)+'" y="19" text-anchor="middle">光阑</text>';
   }
   if(r.glass&&q){
     const a=Math.min(r.semi,q.semi);
     const curve=(z,c,sg)=>Array.from({length:101},(_,k)=>{
       const h=sg*a*(k/50-1);
       return X(z+sag(c,h))+','+Y(h);
     });
     const outline=curve(z,r.curvature,1).concat(curve(z+r.thick,q.curvature,-1));
     const color=['#8ccfd4','#abc3ed'][n++%2];
     drawing+='<polygon points="'+outline.join(' ')+'" fill="'+color+'" fill-opacity=".65" stroke="#25566d" stroke-width="1.4"><title>第 '+n+' 片 · '+esc(r.glass)+' · 中心厚度 '+fmt(r.thick)+' mm</title></polygon>';
   }
   z+=r.thick;
 }
 drawing+=line(length,-maxRadius,maxRadius,'#44608e','5 4');
 drawing+='<text x="'+X(length)+'" y="19" text-anchor="middle">像面</text>';
 drawing+='<path d="M56 397h'+scale*10+'" stroke="#25465b" stroke-width="3"/><text x="'+(65+scale*10)+'" y="402">10 mm</text>';
 $('lens').innerHTML=drawing;
}
function show(i){
const r=rows[i], f=r.fields, src=r.tag.split('-')[0], base=auditOnly?rows[0]:rows.find(z=>z.tag===src);
Array.from($('pick').rows).forEach((row,n)=>row.classList.toggle('selected',n===i));
drawLens(r.surfaces,r.total);
$('name').textContent=r.tag+'   /   '+(c.originals?.[src+'.zmx']?.file||'课设镜头');
$('state').textContent=(r.issues.length?'未通过项为 '+r.issues.join('、'):'课设光学指标在所测视场通过')+'。最低 MTF '+fmt(r.worst,5)+'，位于 '+r.angle+'° '+r.axis+'。'+(r.failed?.length?'低于门槛的视场为 '+(r.failed.length>10?r.failed.length+' 个':r.failed.join('°、')+'°')+'。':'')+(r.process.length?r.process.join('，'):'中心及边缘厚度检查通过。');
$('curve').textContent=c.frequency+' lp/mm · '+f.length+' 个半视场 · 采样档位 '+r.sample+' · 鼠标悬停查看数值';
const ceiling=Math.max(.6,Math.ceil(10*Math.max(c.threshold,...[...base.fields,...f].map(p=>Math.max(p.s,p.t))))/10);
const X=a=>58+29.4*a,Y=v=>291-244*v/ceiling;
let g='';
for(let j=0;j<=5;j++)g+='<path stroke="#dce5eb" d="M58 '+Y(j*ceiling/5)+'H940"/><text x="20" y="'+(Y(j*ceiling/5)+5)+'">'+(j*ceiling/5).toFixed(2)+'</text>';
for(let a=0;a<=30;a+=5)g+='<text text-anchor="middle" x="'+X(a)+'" y="317">'+a+'°</text>';
g+='<path stroke="#be5938" stroke-width="2" stroke-dasharray="6 5" d="M58 '+Y(c.threshold)+'H940"/>';
for(const [k,color,title,x] of [['min','#93a3af','基准较低值',290],['t','#076f76','子午 T',58],['s','#485cd3','弧矢 S',175]]){
const pts=k==='min'&&r===base?[]:k==='min'?base.fields:f,val=p=>k==='min'?Math.min(p.t,p.s):p[k];
g+='<circle cx="'+x+'" cy="20" r="5" fill="'+color+'"/><text x="'+(x+11)+'" y="25">'+title+'</text>';
g+='<polyline fill="none" stroke="'+color+'" stroke-width="2.5" points="'+pts.map(p=>X(p.angle)+','+Y(val(p))).join(' ')+'"/>';
for(const p of pts)g+='<circle cx="'+X(p.angle)+'" cy="'+Y(val(p))+'" r="3" fill="'+(k!=="min"&&val(p)<c.threshold?"#bd4920":color)+'"><title>'+title+' '+p.angle+'° '+fmt(val(p),5)+'</title></circle>';
}
g+='<text x="730" y="25">红色虚线 · 门槛 '+c.threshold+'</text>';
$('plot').innerHTML=g;
$('fields').innerHTML=f.map(p=>'<tr>'+cell(p.angle)+col(fmt(p.t,6),p.t>=c.threshold)+col(fmt(p.s,6),p.s>=c.threshold)+cell(fmt(p.height))+cell(fmt(p.distortion,3)+'%')+'</tr>').join('');
$('geom').textContent='单位 mm。玻璃厚度下限 '+c.minGlass+'，空气间距下限 '+c.minAir+'。星号表示该面后的材料与基准不同，批量复核以首行文件为基准。';
$('surfaces').innerHTML=r.surfaces.map((p,n)=>{const min=p.glass?c.minGlass:c.minAir;return '<tr>'+cell(p.id+(p.stop?' 光阑':''))+cell(esc(p.glass||'空气')+(base.surfaces.length===r.surfaces.length&&base.surfaces[n]?.glass!==p.glass?' *':''))+cell(p.curvature?fmt(1/p.curvature):'∞')+col(fmt(p.thick,6),p.thick>=min)+col(fmt(p.edge,6),p.edge>=min)+cell(fmt(p.semi))+cell(fmt(p.mechanical))+'</tr>'}).join('');
}
Array.from($('pick').rows).forEach((row,i)=>row.onclick=e=>{if(e.target.tagName!=='A')show(i)});
show(rows.indexOf(b));
</script></html>"""
