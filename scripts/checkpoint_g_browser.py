"""Observing Chromium samples for the owned G.5 load fixture.

The observation is a visible DOM row after two animation frames, not a compositor
presentation timestamp. Browser performance clocks are calibrated to the runner.
"""
import asyncio
from collections import Counter
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

WEB = 'http://127.0.0.1:4178'
CHROMIUM = '/root/.cache/ms-playwright/chromium-1091/chrome-linux/chrome'
PROBE = r"""(() => {
  const p = window.__g5 = {seen:{}, sockets:[], maxOpen:0, created:0};
  const Native = window.WebSocket;
  const count = () => {
    const open=p.sockets.filter(s=>s.readyState===1).length;
    p.maxOpen=Math.max(p.maxOpen,open); return open;
  };
  window.WebSocket=class extends Native {
    constructor(...args){super(...args);p.sockets.push(this);p.created++;this.addEventListener('open',count);this.addEventListener('close',count)}
  };
  let pending=false;
  function scan(){
    pending=false;
    if(document.visibilityState!=='visible')return;
    const timeline=document.querySelector('.u3-timeline');if(!timeline)return;
    const region=timeline.getBoundingClientRect();
    for(const row of timeline.querySelectorAll('.u3-message[data-item-key]')){
      const box=row.getBoundingClientRect(),style=getComputedStyle(row);
      if(box.height>0&&box.width>0&&box.bottom>Math.max(region.top,0)&&box.top<Math.min(region.bottom,innerHeight)
        &&box.right>Math.max(region.left,0)&&box.left<Math.min(region.right,innerWidth)
        &&style.visibility!=='hidden'&&style.display!=='none')p.seen[row.dataset.itemKey]??=performance.now();
    }
  }
  function schedule(){if(pending)return;pending=true;requestAnimationFrame(()=>requestAnimationFrame(scan))}
  new MutationObserver(schedule).observe(document,{childList:true,subtree:true,attributes:true,attributeFilter:['data-item-key','class','style']});
  addEventListener('scroll',schedule,true);addEventListener('resize',schedule);addEventListener('visibilitychange',schedule);
  p.snapshot=()=>({seen:{...p.seen},openSockets:count(),maxOpen:p.maxOpen,created:p.created,
    domElements:document.querySelectorAll('*').length,messageRows:document.querySelectorAll('.u3-message').length,
    visibility:document.visibilityState,bodyOverflow:document.documentElement.scrollWidth>innerWidth,
    viewport:{width:innerWidth,height:innerHeight},timeOrigin:performance.timeOrigin});
})()"""


class BrowserSamples:
    def __init__(self, workload, count):
        self.run = workload; self.count = count; self.pw = None; self.browser = None
        self.pages = []; self.errors = []; self.failures = Counter(); self.requests = Counter()
        self.samples = []; self.task = None; self.stop = asyncio.Event()

    async def calibrate(self, page):
        probes = []
        for _ in range(4):
            before = time.monotonic()
            remote = await page.evaluate('({now:performance.now(),origin:performance.timeOrigin})')
            after = time.monotonic()
            probes.append({'offset_seconds': (before + after) / 2 - remote['now'] / 1000,
                           'error_bound_ms': (after - before) * 500, 'time_origin': remote['origin']})
        return min(probes, key=lambda item: item['error_bound_ms'])

    async def start(self):
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(headless=True, executable_path=CHROMIUM,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-background-timer-throttling',
                  '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows'])
        for index in range(self.count):
            room = self.run.rooms[index % len(self.run.rooms)]; actor = room.players[-1]
            label = 'desktop' if index % 2 == 0 else 'mobile'
            context = await self.browser.new_context(viewport={'width': 1440 if label == 'desktop' else 390,
                                                              'height': 900 if label == 'desktop' else 844})
            await context.add_cookies([{'name':'ma_soi_session','value':actor.cookie,'url':WEB,'httpOnly':True}])
            await context.add_init_script(PROBE)
            await context.add_init_script("localStorage.setItem('ma-soi-active-room'," + json.dumps(str(room.id)) + ')')
            page = await context.new_page(); page.set_default_timeout(25000)
            page.on('pageerror', lambda error: self.errors.append(str(error)))
            common = self.run.feed(actor).channel('common')['id']
            def requested(request, selected=common):
                path = urlsplit(request.url).path
                safe = re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27,}', ':id', path)
                self.requests[f'{self.run.phase}:{request.method}:{safe}'] += 1
                match = re.search(r'/channels/([^/]+)/(timeline|changes)$', path)
                if self.run.phase in ('steady', 'burst') and match and match.group(1) != selected:
                    self.failures['inactive_timeline_requested_in_measured_window'] += 1
            page.on('request', requested)
            page.on('response', lambda response: self.failures.update({f'HTTP_{response.status}':1}) if response.status >= 400 else None)
            await page.goto(WEB + '/#chat/general')
            await page.locator('.room-live-state[data-state=live]').wait_for()
            await page.locator('.u3-timeline').wait_for()
            cdp = await context.new_cdp_session(page); await cdp.send('Performance.enable')
            self.pages.append({'label':label,'actor':actor,'room':room,'common':common,'page':page,
                               'context':context,'cdp':cdp,'calibration':await self.calibrate(page)})
        async def collect():
            try:
                while not self.stop.is_set():
                    for item in self.pages:
                        dom = await item['page'].evaluate('window.__g5.snapshot()')
                        metrics = {row['name']:row['value'] for row in (await item['cdp'].send('Performance.getMetrics'))['metrics']}
                        nodes = await item['cdp'].send('Memory.getDOMCounters')
                        self.samples.append({'seconds':round(time.monotonic()-self.run.began,3),'phase':self.run.phase,
                            'page':item['label'],'dom_elements':dom['domElements'],'message_rows':dom['messageRows'],
                            'open_sockets':dom['openSockets'],'visibility':dom['visibility'],
                            'js_heap_used_bytes':metrics.get('JSHeapUsedSize'),'cdp_nodes':nodes['nodes'],
                            'documents':nodes['documents'],'js_event_listeners':nodes['jsEventListeners']})
                    try: await asyncio.wait_for(self.stop.wait(), 1)
                    except asyncio.TimeoutError: pass
            except asyncio.CancelledError: raise
            except Exception as error: self.errors.append('Browser sampler: ' + type(error).__name__)
        self.task = asyncio.create_task(collect())

    async def report(self):
        from load_checkpoint_g import stats
        pages = []; measurements = []; by_phase = {}
        for item in self.pages:
            page = item['page']
            expected = [op for op in self.run.operations if op.get('source') and op['category']=='chat'
                and op.get('phase') in ('controls','steady','burst','recovery') and op.get('channel_id')==item['common']
                and item['actor'].id in op['recipients']]
            assert expected, 'No browser render samples were offered'
            deadline = time.monotonic() + 25
            while True:
                state = await page.evaluate('window.__g5.snapshot()')
                missing = [op for op in expected if op['source'] not in state['seen']]
                if not missing: break
                if time.monotonic() >= deadline: raise AssertionError(f'{item["label"]}: {len(missing)} source rows never visible')
                await asyncio.sleep(.1)
            finish = await self.calibrate(page); start = item['calibration']
            assert state['timeOrigin']==start['time_origin']==finish['time_origin']
            assert state['openSockets']==1 and state['maxOpen']==1 and state['created']==1
            assert state['visibility']=='visible' and not state['bodyOverflow']
            drift = abs(start['offset_seconds']-finish['offset_seconds'])*1000
            pairs = []
            for op in expected:
                latency = (state['seen'][op['source']]/1000 + start['offset_seconds'] - op['start'])*1000
                uncertainty = start['error_bound_ms'] + drift
                assert latency >= -uncertainty, 'Invalid render clock alignment'
                pairs.append({'source':op['source'],'phase':op['phase'],'latency_ms':round(latency,3)})
                if op['phase'] in ('steady','burst'): measurements.append(latency)
                by_phase.setdefault(op['phase'],[]).append(latency)
            screenshot = self.run.args.report.with_name(self.run.args.report.stem + '-' + item['label'] + '.png')
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(screenshot))
            pages.append({'label':item['label'],'viewport':state['viewport'],'source_pairs':pairs,
                'render_from_intent':stats([pair['latency_ms'] for pair in pairs if pair['phase'] in ('steady','burst')]),
                'clock_error_bound_ms':round(start['error_bound_ms'],3),'clock_drift_ms':round(drift,3),
                'open_sockets':state['openSockets'],'max_open_sockets':state['maxOpen'],'created_sockets':state['created'],
                'screenshot':str(screenshot),'selected_common_only':True})
        assert not self.errors and not self.failures, (self.errors, dict(self.failures))
        return {'pages':pages,'render_from_intent':stats(measurements),'render_by_phase':{phase:stats(values) for phase,values in by_phase.items()},'samples':self.samples,
            'chromium_version':self.browser.version,
            'page_errors':self.errors,'failures':dict(self.failures),'requests':dict(self.requests),
            'extra_browser_sockets':len(pages),'render_method':'viewport-intersecting DOM row observed after two animation frames',
            'limits':['Sampled browsers are extra sockets for existing users; not additional independent players.',
                      'Headless Chromium desktop/mobile viewports, not physical mobile or 500 browsers.',
                      'DOM/rAF observation does not timestamp compositor/GPU presentation.',
                      'Clock calibration uses minimum round-trip midpoint; bounds and drift are recorded.']}

    async def close(self):
        self.stop.set()
        if self.task:
            self.task.cancel(); await asyncio.gather(self.task, return_exceptions=True)
        if self.browser: await self.browser.close()
        if self.pw: await self.pw.stop()
