#!/usr/bin/env python3
"""Dec 7 demo hub: serves the slides to every screen and moves them together.
Run:  python hub.py        (no extra packages needed)
Open: http://<this-computer-ip>:8000/        (control page: /control)
"""
import json, os, queue, socket, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
SLIDES = os.path.join(ROOT, "slides")
PORT = int(os.environ.get("PORT", "8000"))
KIOSKS = {"map": "Scene map (flat screen 1)", "team": "Meet the team (flat screen 2)",
          "a": "QCar A laptop", "b": "QCar B laptop", "robi": "Robi view (placeholder until Robi camera is live)",
          "light": "Street light eye (monitor / laptop)"}
STATE = {"scene": 0, "t0": None, "det": {}, "log": []}
CLIENTS, LOCK = [], threading.Lock()

def slides_index():
    out = {k: {} for k in KIOSKS}
    for f in sorted(os.listdir(SLIDES)):
        name, ext = os.path.splitext(f)
        if ext.lower() not in (".png", ".jpg", ".jpeg", ".webp"): continue
        k, _, n = name.partition("_")
        if k in out and n.isdigit():
            out[k][int(n)] = "/slides/" + f + "?v=" + str(int(os.path.getmtime(os.path.join(SLIDES, f))))
    return out

def snapshot():
    t = (time.time() - STATE["t0"]) if STATE["t0"] else 0
    return {"scene": STATE["scene"], "elapsed": round(t, 1), "det": STATE["det"]}

def broadcast(event, data):
    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()
    with LOCK:
        for q in list(CLIENTS): q.put(msg)

def set_scene(n):
    n = max(0, min(9, int(n)))
    if n >= 1 and STATE["t0"] is None: STATE["t0"] = time.time()
    if n == 0: STATE["t0"] = None
    STATE["scene"] = n
    STATE["log"].append({"t": round(time.time() - (STATE["t0"] or time.time()), 1), "scene": n})
    broadcast("state", snapshot())

KIOSK_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>kiosk</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body{margin:0;height:100%;background:#000;overflow:hidden;cursor:none}
#wrap{position:fixed;inset:0}img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;transition:opacity .7s;opacity:0}
img.on{opacity:1}canvas{position:absolute;pointer-events:none}
#dot{position:fixed;right:6px;bottom:6px;width:8px;height:8px;border-radius:50%;background:#2c2;opacity:.0}
#dot.bad{background:#e33;opacity:.9}</style></head><body><div id="wrap"><img id="i0"><img id="i1"><canvas id="cv"></canvas></div><div id="dot"></div>
<script>
const KIOSK="__K__", params=new URLSearchParams(location.search), BOXES=params.get('boxes')==='1';
let idx={}, scene=0, cur=0, shown='', det=null;
function pick(){const m=idx[KIOSK]||{}, ks=Object.keys(m).map(Number).sort((a,b)=>a-b); if(!ks.length) return null;
 let best=null; for(const k of ks){ if(k<=scene) best=k; } if(best===null) best=ks[0]; return m[best];}
function show(){const u=pick(); if(!u||u===shown) return; shown=u; const n=1-cur, a=document.getElementById('i'+n), b=document.getElementById('i'+cur);
 a.onload=()=>{a.classList.add('on'); b.classList.remove('on'); cur=n; draw();}; a.src=u;}
function rect(){const im=document.getElementById('i'+cur); const W=innerWidth,H=innerHeight,nw=im.naturalWidth||16,nh=im.naturalHeight||9;
 const s=Math.min(W/nw,H/nh), w=nw*s, h=nh*s; return {x:(W-w)/2,y:(H-h)/2,w,h};}
function draw(){const cv=document.getElementById('cv'), r=rect(); cv.width=r.w; cv.height=r.h; cv.style.left=r.x+'px'; cv.style.top=r.y+'px';
 const g=cv.getContext('2d'); g.clearRect(0,0,r.w,r.h); if(!BOXES||!det||det.car!==KIOSK) return;
 g.lineWidth=Math.max(3,r.w/400); g.font='700 '+Math.round(r.w/60)+'px sans-serif';
 const col={fire:'#f87171',person:'#4ade80','traffic light':'#fde047',truck:'#fb923c',car:'#93c5fd','fire truck':'#f472b6'};
 for(const b of det.boxes||[]){const c=col[b.label]||'#fff'; g.strokeStyle=c; g.strokeRect(b.x*r.w,b.y*r.h,b.w*r.w,b.h*r.h);
  const t=b.label+' '+(b.conf||0).toFixed(2); const tw=g.measureText(t).width+14, th=r.w/48; g.fillStyle=c; g.fillRect(b.x*r.w,b.y*r.h-th,tw,th);
  g.fillStyle='#111'; g.fillText(t,b.x*r.w+7,b.y*r.h-th*0.25);}
 if(det.latency_ms!=null){const t='detected in '+Math.round(det.latency_ms)+' ms'; g.font='700 '+Math.round(r.w/50)+'px sans-serif'; const tw=g.measureText(t).width+24;
  g.fillStyle='rgba(0,0,0,.65)'; g.fillRect(r.w-tw-16,16,tw,r.w/32); g.fillStyle='#fff'; g.fillText(t,r.w-tw-4,16+r.w/45);}}
async function boot(){idx=await (await fetch('/api/slides')).json(); show();}
function connect(){const es=new EventSource('/events'); const dot=document.getElementById('dot');
 es.addEventListener('state',e=>{const s=JSON.parse(e.data); scene=s.scene; det=s.det[KIOSK]||null; dot.className=''; show(); draw();});
 es.addEventListener('det',e=>{const d=JSON.parse(e.data); if(d.car===KIOSK){det=d; draw();}});
 es.addEventListener('reload',()=>boot());
 es.onerror=()=>{dot.className='bad';};}
addEventListener('resize',draw);
addEventListener('keydown',e=>{ if(e.key==='f'||e.key==='F'){document.documentElement.requestFullscreen&&document.documentElement.requestFullscreen();}
 if(/^[0-4]$/.test(e.key)){ fetch('/api/scene?n='+e.key,{method:'POST'}).catch(()=>{scene=+e.key; show();}); }});
boot().then(connect);
</script></body></html>"""

CONTROL_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>control</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font-family:system-ui,sans-serif;background:#0b1210;color:#fff;margin:0;padding:24px}h1{margin:0 0 4px}
button{font-size:22px;padding:14px 22px;margin:6px;border-radius:12px;border:3px solid #fff;background:#00853E;color:#fff;cursor:pointer}
button.on{background:#fbbf24;color:#000}.clock{font-size:64px;font-weight:800}a{color:#7dd3fc}code{background:#1f2937;padding:2px 6px;border-radius:6px}
li{margin:6px 0}</style></head><body><h1>Dec 7 hub</h1><div class="clock" id="clk">0:00</div>
<div id="btns"></div><p>Keys: <code>0</code> pre-show, <code>1</code>-<code>4</code> scenes, <code>←</code>/<code>→</code> back/next, <code>r</code> reset.</p>
<ul id="links"></ul><p id="log"></p>
<script>
const names=['0 · Pre-show','1 · Peaceful','2 · Alert','3 · Climax','4 · All clear']; let sc=0, el=0, t0=Date.now();
const b=document.getElementById('btns'); names.forEach((n,i)=>{const x=document.createElement('button'); x.textContent=n; x.onclick=()=>go(i); x.id='b'+i; b.appendChild(x);});
function go(n){fetch('/api/scene?n='+Math.max(0,Math.min(4,n)),{method:'POST'});}
function paint(){names.forEach((_,i)=>document.getElementById('b'+i).className=i===sc?'on':'');}
const es=new EventSource('/events'); es.addEventListener('state',e=>{const s=JSON.parse(e.data); sc=s.scene; el=s.elapsed; t0=Date.now(); paint();});
setInterval(()=>{ if(sc>=1){const t=Math.floor(el+(Date.now()-t0)/1000); document.getElementById('clk').textContent=Math.floor(t/60)+':'+String(t%60).padStart(2,'0');} else document.getElementById('clk').textContent='0:00';},250);
addEventListener('keydown',e=>{ if(/^[0-4]$/.test(e.key)) go(+e.key); if(e.key==='ArrowRight') go(sc+1); if(e.key==='ArrowLeft') go(sc-1); if(e.key==='r') go(0);});
const L=document.getElementById('links'); const base=location.origin;
[['map','Flat screen 1 · scene map'],['team','Flat screen 2 · meet the team'],['a','QCar A laptop'],['b','QCar B laptop'],['light','Street light eye'],['cams','Camera wall']].forEach(([k,t])=>{const li=document.createElement('li'); const u=(k==='cams')?'/cams':'/kiosk/'+k; li.innerHTML=t+': <a href="'+u+'" target="_blank">'+base+u+'</a>'; L.appendChild(li);});
</script></body></html>"""

CAMS_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>cameras</title>
<style>html,body{margin:0;height:100%;background:#000;color:#fff;font-family:system-ui,sans-serif;overflow:hidden;cursor:none}
#g{display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:6px;height:100%;padding:6px;box-sizing:border-box}
.t{position:relative;background:#101814;border:3px solid #fff;border-radius:14px;overflow:hidden}
.t img{width:100%;height:100%;object-fit:contain;display:block}
.lab{position:absolute;left:12px;top:10px;background:rgba(0,0,0,.7);padding:4px 14px;border-radius:8px;font-weight:800;letter-spacing:2px;font-size:22px}
.no{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:28px;color:#9ca3af}</style></head><body><div id="g"></div>
<script>
const NAMES={a:'QCAR A',b:'QCAR B',robi:'ROBI',light:'STREET LIGHT'}, COL={a:'#3b82f6',b:'#a855f7',robi:'#14b8a6',light:'#fbbf24'};
fetch('/api/cams').then(r=>r.json()).then(cfg=>{const g=document.getElementById('g');
 for(const k of ['a','b','robi','light']){const d=document.createElement('div'); d.className='t'; d.style.borderColor=COL[k];
  d.innerHTML='<div class="lab" style="color:'+COL[k]+'">'+NAMES[k]+'</div><div class="no">no signal</div>';
  g.appendChild(d); if(!cfg[k]) continue;
  if(cfg[k].startsWith('kiosk:')){ const f=document.createElement('iframe'); f.src='/kiosk/'+cfg[k].slice(6)+'?boxes=1'; f.style.cssText='position:absolute;inset:0;width:100%;height:100%;border:0;pointer-events:none';
   d.querySelector('.no').style.display='none'; d.insertBefore(f,d.firstChild); continue; }
  const im=new Image(); const show=()=>{d.querySelector('.no').style.display='none';}; im.onload=show; im.onerror=()=>{d.querySelector('.no').style.display='flex'; setTimeout(()=>{im.src=cfg[k]+(cfg[k].includes('?')?'&':'?')+'r='+Date.now();},2000);};
  im.src=cfg[k]; d.insertBefore(im,d.firstChild);}});
</script></body></html>"""

INDEX_HTML = "<!doctype html><meta charset=utf-8><title>hub</title><body style='font-family:system-ui;padding:24px'><h1>Dec 7 hub</h1><p><a href='/control'>Control page</a></p><ul>" + "".join(f"<li><a href='/kiosk/{k}'>{k}</a> — {v}</li>" for k, v in KIOSKS.items()) + "</ul><p><a href='/cams'>Camera wall</a> (what the cars see)</p></body>"

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        if isinstance(body, str): body = body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path); p = u.path
        if p == "/": return self._send(200, INDEX_HTML)
        if p == "/control": return self._send(200, CONTROL_HTML)
        if p.startswith("/kiosk/"):
            k = p.split("/")[2]
            if k in KIOSKS: return self._send(200, KIOSK_HTML.replace("__K__", k))
            return self._send(404, "unknown kiosk")
        if p == "/cams": return self._send(200, CAMS_HTML)
        if p == "/api/cams":
            try: cfg = json.load(open(os.path.join(ROOT, "cams.json")))
            except Exception: cfg = {}
            return self._send(200, json.dumps(cfg), "application/json")
        if p == "/api/slides": return self._send(200, json.dumps(slides_index()), "application/json")
        if p == "/api/state": return self._send(200, json.dumps(snapshot()), "application/json")
        if p == "/api/log": return self._send(200, json.dumps(STATE["log"]), "application/json")
        if p.startswith("/slides/"):
            f = os.path.basename(p)
            fp = os.path.join(SLIDES, f)
            if os.path.isfile(fp):
                ct = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(f.rsplit(".", 1)[-1].lower(), "application/octet-stream")
                return self._send(200, open(fp, "rb").read(), ct, {"Cache-Control": "max-age=3600"})
            return self._send(404, "no file")
        if p == "/events": return self._sse()
        self._send(404, "not found")
    def do_POST(self):
        u = urlparse(self.path); p = u.path
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
        if p == "/api/scene":
            q = parse_qs(u.query); s = int(q.get("n", ["0"])[0]); set_scene(s)
            return self._send(200, json.dumps(snapshot()), "application/json")
        if p == "/api/det":      # a car posts what its camera saw: {car, boxes:[{label,conf,x,y,w,h}], latency_ms}  (x,y,w,h as 0..1 of the frame)
            try: d = json.loads(body)
            except Exception: return self._send(400, "bad json")
            d["ts"] = time.time(); STATE["det"][d.get("car", "?")] = d
            broadcast("det", d); return self._send(200, "{}", "application/json")
        if p == "/api/reload": broadcast("reload", {}); return self._send(200, "{}", "application/json")
        self._send(404, "not found")
    def _sse(self):
        q = queue.Queue()
        with LOCK: CLIENTS.append(q)
        try:
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive"); self.end_headers()
            self.wfile.write(f"event: state\ndata: {json.dumps(snapshot())}\n\n".encode()); self.wfile.flush()
            while True:
                try: msg = q.get(timeout=15)
                except queue.Empty: msg = b": keepalive\n\n"
                self.wfile.write(msg); self.wfile.flush()
        except Exception:
            pass
        finally:
            with LOCK:
                if q in CLIENTS: CLIENTS.remove(q)

def my_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("10.255.255.255", 1)); return s.getsockname()[0]
    except Exception: return "127.0.0.1"
    finally: s.close()

if __name__ == "__main__":
    class Quiet(ThreadingHTTPServer):
        def handle_error(self, request, client_address):   # browsers drop connections all the time; not an error
            pass
    srv = Quiet(("0.0.0.0", PORT), H); srv.daemon_threads = True
    ip = my_ip()
    print(f"\nHub running.  Control page: http://{ip}:{PORT}/control")
    for k, v in KIOSKS.items(): print(f"  {v:34s} http://{ip}:{PORT}/kiosk/{k}")
    print(f"  {'Camera wall (what the cars see)':34s} http://{ip}:{PORT}/cams")
    print("\nDrop slides into the 'slides' folder named like  a_1.png, a_2.png, map_3.png, team_0.png ...\n")
    try: srv.serve_forever()
    except KeyboardInterrupt: print("bye")
