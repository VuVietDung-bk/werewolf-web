"""Render a standalone, offline HTML dashboard from a G.5 UI fixture report."""
import argparse
import json
from pathlib import Path

HTML = r'''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>G.5 · Mẫu UI và tài nguyên</title><style>
*{box-sizing:border-box}body{margin:0;background:#17191f;color:#e9ebf5;font:15px system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:24px}h1{font-size:26px}h2{font-size:17px;margin:0 0 12px}p{line-height:1.55;color:#c0c5d8}a{color:#a6b4ff}.notice{border-left:4px solid #e4b15c;padding:12px;background:#29251f}label{display:inline-flex;align-items:center;gap:10px;margin:0 16px 16px 0}select{background:#303440;color:inherit;border:1px solid #555c6e;border-radius:6px;padding:8px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}article{background:#232630;border:1px solid #383d4b;border-radius:10px;padding:16px;min-width:0}svg{width:100%;height:auto}svg text{fill:#c2c8db;font:12px system-ui}table{width:100%;border-collapse:collapse;margin:20px 0}th,td{text-align:left;padding:10px;border-bottom:1px solid #3a4050}th{color:#b9c6ff}code{overflow-wrap:anywhere}.muted{font-size:13px;color:#a6adc1}@media(max-width:720px){main{padding:14px}.grid{grid-template-columns:1fr}table{font-size:12px}}
</style><main><h1>G.5 · Mẫu UI và tài nguyên</h1><p id="summary"></p>
<p class="notice">G.5 chưa nghiệm thu. Đây là headless Chromium và protocol client trong fixture local; các trang browser là socket bổ sung của người dùng có sẵn. Thời điểm render là hàng DOM giao vùng nhìn thấy sau hai animation frame. Giữ nguyên mục tiêu p99 chat ≤2 giây, p95 host ≤500 ms.</p>
<label>Trang <select id="page"></select></label><label>Pha <select id="phase"><option value="all">Tất cả</option></select></label><label>API <select id="worker"><option value="all">Tổng các worker</option></select></label>
<p id="clock" class="muted"></p><div class="grid" id="plots"></div><table><thead><tr><th>Pha / điểm bắt đầu (s)</th><th>Desktop/mobile render p95 (ms)</th><th>Host burst p95 (ms)</th></tr></thead><tbody id="phases"></tbody></table>
<p class="muted">Đồ thị tài nguyên có trục thời gian kể từ mốc monotonic của runner. Heap là JS heap của renderer; RSS API là bộ nhớ resident của tiến trình. Lọc pha giữ nguyên dữ liệu gốc; audit lịch sử nằm sau cửa sổ đo và không được tính thành render live. Không tải thư viện hoặc gọi API bên ngoài.</p>
</main><script type="application/json" id="data">__DATA__</script><script>
const d=JSON.parse(document.querySelector('#data').textContent),b=d.browser_samples;
const text=(selector,value)=>document.querySelector(selector).textContent=value;
text('#summary',`${d.date} · ${d.workload.rooms} phòng · ${d.workload.player_sockets} player + ${d.workload.host_sockets} host protocol socket + ${b.extra_browser_sockets} browser socket · ${d.reconciliation.acknowledged_intents} ý định, ${d.reconciliation.events} event · kết quả ${d.result}`);
const page=document.querySelector('#page'),phase=document.querySelector('#phase'),worker=document.querySelector('#worker');
const apiNames=[...new Set((d.resource_samples?.samples??[]).flatMap(s=>Object.keys(s.processes).filter(k=>k==='api'||k.startsWith('api_'))))];
for(const name of apiNames){const option=document.createElement('option');option.value=name;option.textContent=`${name} · PID ${d.services?.api_processes?.[name]??'—'}`;worker.append(option)}
const firstCpu=Object.fromEntries(apiNames.map(name=>[name,(d.resource_samples?.samples??[]).find(s=>s.processes[name])?.processes[name].cpu_seconds??0]));
for(const p of b.pages){const option=document.createElement('option');option.value=p.label;option.textContent=`${p.label} (${p.viewport.width}×${p.viewport.height})`;page.append(option)}
for(const name of [...new Set(d.phases.map(row=>row.phase))]){const option=document.createElement('option');option.value=name;option.textContent=name;phase.append(option)}
const ns='http://www.w3.org/2000/svg';
function node(tag,attrs={},content){const el=document.createElementNS(ns,tag);for(const [key,value]of Object.entries(attrs))el.setAttribute(key,String(value));if(content!==undefined)el.textContent=content;return el}
function chart(title,points,{threshold=null,xlabel='Giây từ mốc runner',unit='',scatter=false}={}){
 const article=document.createElement('article'),heading=document.createElement('h2');heading.textContent=title;article.append(heading);
 const svg=node('svg',{viewBox:'0 0 540 250',role:'img','aria-label':title}),left=57,top=14,w=466,h=188;
 const maxX=Math.max(1,...points.map(p=>p.x)),maxY=Math.max(threshold??0,1,...points.map(p=>p.y))*1.08;
 const x=v=>left+v/maxX*w,y=v=>top+h-v/maxY*h;
 for(let i=0;i<=4;i++){const value=maxY*i/4;svg.append(node('line',{x1:left,x2:left+w,y1:y(value),y2:y(value),stroke:'#3b4050'}),node('text',{x:left-7,y:y(value)+4,'text-anchor':'end'},value.toFixed(maxY<10?1:0)))}
 svg.append(node('text',{x:left,y:239},xlabel),node('text',{x:520,y:239,'text-anchor':'end'},unit));
 if(threshold!==null)svg.append(node('line',{x1:left,x2:left+w,y1:y(threshold),y2:y(threshold),stroke:'#e4b15c','stroke-dasharray':'5 4'}));
 if(!scatter&&points.length)svg.append(node('polyline',{points:points.map(p=>`${x(p.x)},${y(p.y)}`).join(' '),fill:'none',stroke:'#8c9bff','stroke-width':2}));
 for(const p of points){const circle=node('circle',{cx:x(p.x),cy:y(p.y),r:scatter?4:2.4,fill:p.phase==='burst'?'#e4b15c':'#a6b5ff'});circle.append(node('title',{},`${p.phase} · ${p.x.toFixed(2)} · ${p.y.toFixed(3)} ${unit}`));svg.append(circle)}
 svg.append(node('text',{x:left,y:219},'0'),node('text',{x:left+w,y:219,'text-anchor':'end'},maxX.toFixed(1)));article.append(svg);return article;
}
function redraw(){
 const selected=b.pages.find(p=>p.label===page.value),keep=row=>phase.value==='all'||row.phase===phase.value;
 text('#clock',`Sai số hiệu chuẩn ${selected.clock_error_bound_ms.toFixed(3)} ms; drift cuối lượt ${selected.clock_drift_ms.toFixed(3)} ms. Socket hiện tại/max/tạo mới: ${selected.open_sockets}/${selected.max_open_sockets}/${selected.created_sockets}. Chấm vàng là burst; đường vàng là ngưỡng 2.000 ms.`);
 const render=selected.source_pairs.filter(keep).map((p,i)=>({x:i+1,y:p.latency_ms,phase:p.phase}));
 const browser=b.samples.filter(row=>row.page===page.value&&keep(row)),resource=(d.resource_samples?.samples??[]).filter(keep);
 const names=worker.value==='all'?apiNames:[worker.value];
 const apiValues=resource.map(s=>({seconds:s.seconds,phase:s.phase,rss:names.reduce((v,n)=>v+(s.processes[n]?.rss_bytes??0),0),cpu:names.reduce((v,n)=>v+Math.max(0,(s.processes[n]?.cpu_seconds??firstCpu[n])-firstCpu[n]),0)}));
 const plots=document.querySelector('#plots');plots.replaceChildren(
  chart('Tin hiện trong vùng nhìn thấy',render,{threshold:2000,xlabel:'Cặp tin / người nhận',unit:'ms',scatter:true}),
  chart('JS heap renderer',browser.map(s=>({x:s.seconds,y:s.js_heap_used_bytes/1048576,phase:s.phase})),{unit:'MiB'}),
  chart('Phần tử DOM',browser.map(s=>({x:s.seconds,y:s.dom_elements,phase:s.phase})),{unit:'elements'}),
  chart('Socket đang mở / trang',browser.map(s=>({x:s.seconds,y:s.open_sockets,phase:s.phase})),{unit:'socket'}),
  chart('RSS API · các process được chọn',apiValues.map(s=>({x:s.seconds,y:s.rss/1048576,phase:s.phase})),{unit:'MiB'}),
  chart('CPU API · tăng từ mẫu đầu',apiValues.map(s=>({x:s.seconds,y:s.cpu,phase:s.phase})),{unit:'CPU seconds'}),
  chart('Outbox đang chờ',resource.map(s=>({x:s.seconds,y:s.pending_outbox,phase:s.phase})),{unit:'event'}));
 const body=document.querySelector('#phases');body.replaceChildren();
 for(const row of d.phases.filter(keep)){const tr=document.createElement('tr');for(const value of [`${row.phase} / ${row.seconds}`,b.render_by_phase[row.phase]?.p95_ms??'—',d.phase_http_latency[`${row.phase}:host_burst`]?.p95_ms??'—']){const td=document.createElement('td');td.textContent=String(value);tr.append(td)}body.append(tr)}
}
page.addEventListener('change',redraw);phase.addEventListener('change',redraw);worker.addEventListener('change',redraw);redraw();
</script></html>'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();data=json.loads(args.source.read_text())
    if data.get('result')!='pass' or not data.get('browser_samples') or not data.get('resource_samples'):
        parser.error('Requires a passed browser + resource report')
    encoded=json.dumps(data,ensure_ascii=False)
    for symbol,code in (('<','003c'),('>','003e'),('&','0026')):
        encoded=encoded.replace(symbol,chr(92)+'u'+code)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(HTML.replace('__DATA__',encoded),encoding='utf-8')
    print(str(args.output))


if __name__=='__main__':main()
