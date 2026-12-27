"""tangram 0.6.0 with the hand-written plugin (binary buffers -> deck.gl PathLayer + DataFilterExtension), 2M vertices, Intel."""
import json, os, signal, subprocess, time, urllib.request
from common import *
URL="http://127.0.0.1:42356/"; ARROW=str(HERE.parent/"data/out/synth/render/synth_r2M_all_20s.arrow")
cfg=(HERE/"tangram.probe.toml").read_text(); i=cfg.index('arrow = "'); cfg=cfg[:i]+f'arrow = "{ARROW}"\n'; (HERE/"run/plugin2M.toml").write_text(cfg)
srv=subprocess.Popen([str(HERE/"env/bin/tangram"),"serve","--config",str(HERE/"run/plugin2M.toml")],stdout=open(HERE/"logs/serve_plugin2M.log","w"),stderr=subprocess.STDOUT,env=dict(os.environ,XDG_CACHE_HOME=str(HERE/"run/cache")),start_new_session=True)
out={}
try:
    for _ in range(80):
        try: urllib.request.urlopen(URL+"manifest.json",timeout=1); break
        except Exception: time.sleep(0.2)
    with sync_playwright() as p:
        b,ctx,page=launch(p,"intel",width=1920,height=1130)
        page.set_default_timeout(40000)
        t=time.time(); page.goto(URL,wait_until="load")
        page.wait_for_function("() => window.__vzprobe && document.querySelector('#app')?.__vue_app__?._context?.provides?.tangramApi?.map?.map?.value?.loaded()")
        out["ready_s"]=round(time.time()-t,2)
        out["meta"]=page.evaluate("()=>({m:__vzprobe.meta,fetchMs:__vzprobe.fetchMs})"); out["webgl"]=page.evaluate(RENDERER_JS)
        page.evaluate("()=>{window.__bench=window.__bench||{marks:{},drawCount:0,mark(){}}; }")
        out["importmap"]=page.evaluate("()=>Object.keys(JSON.parse(document.querySelector('script[type=importmap]')?.textContent||'{}').imports||{})")
        page.evaluate("()=>{const B=window.__bench;B.marks=B.marks||{};B.mark=B.mark||(()=>{});B.frames=B.frames||[];}")
        page.evaluate((HERE/"harness/bench.js").read_text())
        out["run"]=page.evaluate("""async()=>{const B=__bench,S=__vzprobe,D=B.deck; const t=[],ms=()=>performance.now();
          B.country(); await new Promise(r=>setTimeout(r,1500));
          const run=(dur,step)=>new Promise(res=>{const c=[];const t0=ms();const tick=()=>{const e=ms()-t0;if(e>=dur&&c.length>=5)return res({frames:c.length,...(()=>{const s=c.slice(1).sort((a,b)=>a-b);const m=s[s.length>>1];return{cost_ms_median:+m.toFixed(2),fps_cost_median:+(1000/m).toFixed(1)}})()});
             const a=ms(); step(e/dur); D.redraw('bench'); B.sync(B.deckGl()); c.push(ms()-a); requestAnimationFrame(tick)};requestAnimationFrame(tick)});
          const o={canvas:[B.deckGl().drawingBufferWidth,B.deckGl().drawingBufferHeight],samples:B.deckGl().getParameter(B.deckGl().SAMPLES)};
          o.S1=await run(3000,()=>{}); S.windowS=1800; o.S3=await run(4000,u=>{S.tNow=1800+u*84600; S.set();}); S.windowS=null; S.set(); return o;}""")
        page.wait_for_timeout(600); page.screenshot(path=str(HERE/"shots/plugin_2M.png")); b.close()
finally:
    os.killpg(srv.pid,signal.SIGINT)
    try: srv.wait(timeout=8)
    except Exception: os.killpg(srv.pid,signal.SIGKILL)
(HERE/"results/plugin_2M_intel.json").write_text(json.dumps(out,indent=1,default=str)); print(json.dumps(out,default=str)[:2500])
