#!/usr/bin/env python3
"""v4.3.1 deliverable screenshots at 390x844 (EN):
  dead-line-zero-v431-guest-lobby.png    real GUEST state (LV.23 · LOCAL, no nickname, ✎ visible) + ? + REWARDS badge + ♪ BGM pill
  dead-line-zero-v431-help-rewards.png  Lobby with `?` button + REWARDS modal (welcome bonus · 7-day check-in · starter missions)
  dead-line-zero-v431-killfeed.png      Sector B: objective `B · CLEAR HOSTILES` + kill feed `YOU eliminated BRUTE` cleanly BELOW it
  dead-line-zero-v431-overdrive.png     Overdrive ACTIVE VFX in 1P combat (banner, duration bar, vignette, shockwave)

  python3 capture_v431_shots.py [URL] [OUT_DIR]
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
    # ---------- 1) GUEST LV.23 lobby + 2) Rewards modal ----------
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=25000)
    except Exception: pass
    pg.wait_for_timeout(600)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(700)
    shot(pg, "dead-line-zero-v431-guest-lobby.png")
    top = pg.evaluate("""(()=>{ const q=s=>{const e=document.querySelector(s); if(!e) return null; const r=e.getBoundingClientRect(); return {t:Math.round(r.top), b:Math.round(r.bottom), l:Math.round(r.left), r:Math.round(r.right), txt:(e.innerText||'').replace(/\\s+/g,' ').trim(), sw:e.scrollWidth, cw:e.clientWidth, sh:e.scrollHeight, ch:e.clientHeight};};
      return {callsign:q('#lobCallsign'), level:q('#lobLevel'), help:q('#btnHelp'), rewards:q('#btnRewards'), lp:q('#lobLpChip'), bgm:q('#btnBgm'), badge:q('#rewardsBadge')}; })()""")
    print("guest lobby:", json.dumps(top, ensure_ascii=False), flush=True)
    pg.evaluate("document.getElementById('btnRewards').click()"); pg.wait_for_timeout(600)
    shot(pg, "dead-line-zero-v431-help-rewards.png")
    pg.evaluate("document.querySelector('[data-close=\"rewardsModal\"]').click()"); pg.wait_for_timeout(300)
    print("guest errs:", json.dumps(errs[:4]), flush=True)
    ctx.close()

    # ---------- 3) Sector B kill feed below objective + 4) Overdrive ACTIVE ----------
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=45000)
    except Exception: pass
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.weapons.rifle.lvl=4; p.scrap=980; p.nickname=''; p.nicknameSet=true; p.equipped='rifle'; p.lp=645; p.xp=2640; window.__DLZ.actions.setLang('en'); C.saveProfile(); if (window.__DLZ.ui && window.__DLZ.ui.refreshAll) window.__DLZ.ui.refreshAll(); })()""")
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
    # real "YOU eliminated BRUTE" feed line: kill a spawned brute through the game's own killEnemy (debug.killAll)
    pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.setHp(120); g.debug.tpHero(1.4, -26.8); g.debug.setYaw(Math.PI - 0.22); g.debug.setPitch(-0.02); g.debug.spawnAt('brute', 0.2, -12.4); })()")
    pg.wait_for_timeout(350)
    pg.evaluate("window.__DLZ.game.debug.killAll()")   # → pushFeed('YOU eliminated BRUTE','me') via the real kill path
    pg.wait_for_timeout(220)
    pg.evaluate("""(()=>{ const g=window.__DLZ.game;
      g.debug.spawnAt('shambler', 2.6, -8.9); g.debug.spawnAt('sprinter', -2.8, -9.8); g.debug.spawnAt('brute', 0.2, -12.4); g.debug.spawnAt('spitter', -4.8, -14.2); g.debug.spawnAt('shambler', 6.0, -6.6); g.debug.spawnAt('sprinter', -0.6, -16.0); })()""")
    pg.wait_for_timeout(650)
    kf = pg.evaluate("""(()=>{ const q=s=>{const e=document.querySelector(s); if(!e) return null; const r=e.getBoundingClientRect(); return {t:+r.top.toFixed(1), b:+r.bottom.toFixed(1), l:+r.left.toFixed(1), r:+r.right.toFixed(1)};};
      return {objTxt:document.getElementById('objTxt').textContent, obj:q('#objBar'), kf:q('#killFeed'), feed:(document.getElementById('killFeed').innerText||'').replace(/\\n/g,' | '), mm:q('#minimapWrap'), gap:(()=>{ const a=document.getElementById('objBar').getBoundingClientRect().bottom, b=document.getElementById('killFeed').getBoundingClientRect().top; return +(b-a).toFixed(1); })()}; })()""")
    print("sector-b state:", json.dumps(kf, ensure_ascii=False), flush=True)
    shot(pg, "dead-line-zero-v431-killfeed.png")
    # 4) Overdrive ACTIVE in the same 1P combat frame
    pg.evaluate("window.__DLZ.game.debug.giveUlt()")
    try: pg.wait_for_function("window.__DLZ.state().ultReady === true && document.getElementById('btnUlt').classList.contains('ready')", timeout=6000)
    except Exception: pass
    pg.wait_for_timeout(250)
    pg.evaluate("window.__DLZ.game.tryUlt()")
    try: pg.wait_for_function("window.__DLZ.state().ultActive === true && document.getElementById('ultBanner').classList.contains('on')", timeout=5000)
    except Exception: pass
    pg.wait_for_timeout(260)
    od = pg.evaluate("""(()=>{ const s=window.__DLZ.state(); return {ultActive:s.ultActive, ultT:+s.ultT.toFixed(2), bannerOn:document.getElementById('ultBanner').classList.contains('on'), bannerTxt:(document.getElementById('ultBanner').innerText||'').replace(/\\s+/g,' ').trim(), fill:document.getElementById('ultBannerFill').style.width, vfx:document.getElementById('ultVfx').classList.contains('on')}; })()""")
    print("overdrive state:", json.dumps(od, ensure_ascii=False), flush=True)
    shot(pg, "dead-line-zero-v431-overdrive.png")
    print("combat errs:", json.dumps(errs[:4]), flush=True)
    ctx.close(); b.close()
if httpd: httpd.shutdown()
