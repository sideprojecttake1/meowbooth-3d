#!/usr/bin/env python3
"""v4.4 deliverable screenshots:
  dead-line-zero-v44-pc-lobby.png     1280x720 widescreen desktop lobby (left control column + full protagonist art panel)
  dead-line-zero-v44-pc-combat.png    1280x720 desktop 1P combat (PC keycap bar, 132px corner minimap, LOCK MOUSE pill, 0 touch buttons)
  dead-line-zero-v44-rewards-fixed.png 390x844 mobile REWARDS modal (crisp STARTER DROP badge padding)

  python3 capture_v44_shots.py [URL] [OUT_DIR]
Defaults: local build on port 8798, OUT_DIR=/workspace/downloads
"""
import os, sys, json, threading, functools, http.server, socketserver
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/tmp/browsers")
os.environ.setdefault("LD_LIBRARY_PATH", "/workspace/tmp/silk/sysroot/usr/lib/x86_64-linux-gnu")
from playwright.sync_api import sync_playwright

ROOT = "/workspace/projects/dead-line-zero"; PORT = 8798
URL = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None
OUT_DIR = sys.argv[2] if len(sys.argv) > 2 else "/workspace/downloads"
ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage", "--no-sandbox"]


class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()


httpd = None
if not URL:
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), functools.partial(Q, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    URL = f"http://127.0.0.1:{PORT}/index.html?dpr=1"

os.makedirs(OUT_DIR, exist_ok=True)


def shot(pg, name):
    path = os.path.join(OUT_DIR, name)
    for _ in range(4):
        try: pg.screenshot(path=path, timeout=20000); print("saved", path, flush=True); return path
        except Exception: pg.wait_for_timeout(400)
    return None


with sync_playwright() as p:
    b = p.chromium.launch(args=ARGS)
    # ---------- 1) widescreen desktop lobby (1280x720, GUEST · LV.23 · BRONZE II 45 LP) ----------
    ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1, locale="en-US")
    pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=25000)
    except Exception: pass
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(700)
    shot(pg, "dead-line-zero-v44-pc-lobby.png")
    lob = pg.evaluate("""(()=>{ const q=s=>{const e=document.querySelector(s); if(!e) return null; const r=e.getBoundingClientRect(); return {l:Math.round(r.left),t:Math.round(r.top),r:Math.round(r.right),b:Math.round(r.bottom)};};
      return {hero:q('#desktopHero'), cta:q('.lob-cta'), dock:q('.lob-dock'), foot:q('.lob-foot'), vp:[innerWidth,innerHeight]}; })()""")
    print("pc lobby:", json.dumps(lob), flush=True)
    print("lobby errs:", json.dumps(errs[:4]), flush=True)
    ctx.close()

    # ---------- 2) desktop 1P combat (1280x720) ----------
    ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1, locale="en-US")
    pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=45000)
    except Exception: pass
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.weapons.rifle.lvl=4; p.scrap=980; p.nickname=''; p.nicknameSet=true; p.equipped='rifle'; p.lp=645; p.xp=2640; p.guest=true; p.name='GUEST'; window.__DLZ.actions.setLang('en'); C.saveProfile(); if (window.__DLZ.ui && window.__DLZ.ui.refreshAll) window.__DLZ.ui.refreshAll(); })()""")
    pg.wait_for_timeout(500)
    pg.evaluate("window.__DLZ.actions.closeDrawers && window.__DLZ.actions.closeDrawers()"); pg.wait_for_timeout(200)
    pg.evaluate("document.getElementById('btnRanked').click()"); pg.wait_for_timeout(1200)
    try: pg.wait_for_function("window.__DLZ.game.S.mode === 'ranked' && !!window.__DLZ.game.S.diffLabel", timeout=6000)
    except Exception: pass
    pg.evaluate("window.__DLZ.game.debug.clearQueue(); window.__DLZ.game.debug.killAll();")
    pg.wait_for_timeout(250)
    for _ in range(30):
        pg.wait_for_timeout(200)
        if pg.evaluate("window.__DLZ.game.S.zoneState") == "capture": break
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(3); window.__DLZ.game.debug.tpHero(0, -14);")
    for _ in range(70):
        pg.wait_for_timeout(150)
        if pg.evaluate("window.__DLZ.game.S.zoneState") == "gate": break
    pg.wait_for_timeout(400)
    pg.evaluate("window.__DLZ.game.debug.skipWave()")
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    try: pg.wait_for_function("window.__DLZ.game.S.zone === 1 && window.__DLZ.game.S.zoneState === 'waves'", timeout=8000)
    except Exception: pass
    pg.wait_for_timeout(500)
    # Sector B 1P combat frame: hero at the crossing plaza, hostiles approaching, one real kill-feed line
    pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.setHp(120); g.debug.tpHero(1.4, -26.8); g.debug.setYaw(Math.PI - 0.22); g.debug.setPitch(-0.02); g.debug.spawnAt('brute', 0.2, -12.4); })()")
    pg.wait_for_timeout(350)
    pg.evaluate("window.__DLZ.game.debug.killAll()")   # → real 'YOU eliminated BRUTE' feed line
    pg.wait_for_timeout(220)
    pg.evaluate("""(()=>{ const g=window.__DLZ.game;
      g.debug.spawnAt('shambler', 2.6, -8.9); g.debug.spawnAt('sprinter', -2.8, -9.8); g.debug.spawnAt('brute', 0.2, -12.4); g.debug.spawnAt('spitter', -4.8, -14.2); g.debug.spawnAt('shambler', 6.0, -6.6); g.debug.spawnAt('sprinter', -0.6, -16.0); })()""")
    pg.wait_for_timeout(500)
    # a held trigger seconds into the burst for a live muzzle/ammo frame, then release
    pg.evaluate("window.__DLZ.game.tryFire && window.__DLZ.game.tryFire()")
    pg.wait_for_timeout(180)
    pg.evaluate("window.__DLZ.game.stopFire && window.__DLZ.game.stopFire()")
    pg.wait_for_timeout(120)
    st = pg.evaluate("""(()=>{ const q=s=>{const e=document.querySelector(s); if(!e) return null; const r=e.getBoundingClientRect(); return [Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)];};
      const d=s=>getComputedStyle(document.querySelector(s)).display;
      return {vp:[innerWidth,innerHeight], keys:q('#pcKeys'), pill:q('#weaponPill'), lock:q('#btnLockMouse'), mm:q('#minimapWrap'), objTxt:document.getElementById('objTxt').textContent,
        feed:(document.getElementById('killFeed').innerText||'').replace(/\\n/g,' | '), fireDisp:d('#btnFire'), joyDisp:d('#joyZone'), ultDisp:d('#btnUlt'), ammo:document.getElementById('ammoText').textContent, score:document.getElementById('scoreVal').textContent}; })()""")
    print("pc combat:", json.dumps(st, ensure_ascii=False), flush=True)
    shot(pg, "dead-line-zero-v44-pc-combat.png")
    print("combat errs:", json.dumps(errs[:4]), flush=True)
    ctx.close()

    # ---------- 3) mobile REWARDS modal — crisp STARTER DROP badge (390x844) ----------
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=25000)
    except Exception: pass
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(500)
    pg.evaluate("document.getElementById('btnRewards').click()"); pg.wait_for_timeout(650)
    badge = pg.evaluate("""(()=>{ const e=document.querySelector('.rw-drop'); const r=e.getBoundingClientRect(); const cs=getComputedStyle(e); return {txt:e.textContent, disp:cs.display, pad:cs.padding, lh:cs.lineHeight, fs:cs.fontSize, w:+r.width.toFixed(1), h:+r.height.toFixed(1), sw:e.scrollWidth, cw:e.clientWidth, sh:e.scrollHeight, ch:e.clientHeight}; })()""")
    print("starter drop badge:", json.dumps(badge), flush=True)
    shot(pg, "dead-line-zero-v44-rewards-fixed.png")
    print("rewards errs:", json.dumps(errs[:4]), flush=True)
    ctx.close(); b.close()
if httpd: httpd.shutdown()
