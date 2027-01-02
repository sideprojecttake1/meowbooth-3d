#!/usr/bin/env python3
"""Capture the v4.3 deliverable screenshots at 390x844:
  downloads/dead-line-zero-v43-combat-minimap.png  1P combat in Sector A (cover, blast gate/beacon, objective row, corner minimap)
  downloads/dead-line-zero-v43-fullmap.png         expanded tactical full-map overlay (Sectors A/B/C, player, gates, objective)
  downloads/dead-line-zero-v43-sector-b.png        Sector B elevated ramp view across cover & enemies
  downloads/dead-line-zero-v43-3p-overview.png     3P tactical overview with minimap

  python3 capture_v43_shots.py [URL] [OUT_DIR]

Defaults: local build served on port 8795, OUT_DIR=/workspace/downloads
"""
import os, sys, json, threading, functools, http.server, socketserver
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/tmp/browsers")
os.environ.setdefault("LD_LIBRARY_PATH", "/workspace/tmp/silk/sysroot/usr/lib/x86_64-linux-gnu")
from playwright.sync_api import sync_playwright

ROOT = "/workspace/projects/dead-line-zero"; PORT = 8795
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

def shot(pg, name, tries=4):
    path = os.path.join(OUT_DIR, name)
    for _ in range(tries):
        try:
            pg.screenshot(path=path, timeout=20000); print("saved", path, flush=True); return path
        except Exception:
            pg.wait_for_timeout(400)
    return None

def wait_game_ready(pg):
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=45000)
    except Exception: pass
    pg.wait_for_timeout(600)

with sync_playwright() as p:
    b = p.chromium.launch(args=ARGS)
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    errs = []; pg = ctx.new_page(); pg.set_default_timeout(20000)
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    wait_game_ready(pg)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.weapons.rifle.lvl=4; p.scrap=980; p.nickname='ZERO_ACE'; p.nicknameSet=true; p.equipped='rifle'; p.lp=180; C.saveProfile(); if (window.__DLZ.ui && window.__DLZ.ui.refreshAll) window.__DLZ.ui.refreshAll(); })()""")
    pg.wait_for_timeout(350)

    # ---------- 0) Lobby: tappable equipped-weapon armory card + BGM toggle
    pg.evaluate("(()=>{ const C=window.__DLZ.core, p=C.profile; p.weapons.rifle.lvl=4; p.weapons.katana.lvl=2; p.scrap=980; p.lp=180; p.nickname='ZERO_ACE'; p.nicknameSet=true; p.equipped='rifle'; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()")
    pg.wait_for_timeout(900)
    pg.evaluate("window.__DLZ.actions.closeDrawers && window.__DLZ.actions.closeDrawers()")
    pg.wait_for_timeout(300)
    shot(pg, "dead-line-zero-v43-lobby-weapon.png")
    lb = pg.evaluate("({card: document.getElementById('wpnCard').innerText.replace(/\\s+/g,' ').trim(), bgm: document.getElementById('btnBgm').textContent, lang: window.__DLZ.state().profile.lang})")
    print("lobby state", json.dumps(lb), flush=True)

    # ---------- 1) 1P combat in Sector A: cover walls, blast gate + beacon, objective row, corner minimap
    pg.click("#btnRanked"); pg.wait_for_timeout(1100)
    try: pg.wait_for_function("window.__DLZ.game.S.mode === 'ranked' && !!window.__DLZ.game.S.diffLabel", timeout=6000)
    except Exception: pass
    pg.evaluate("""(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120);
      g.debug.tpHero(0, -6.2); g.debug.setYaw(Math.PI); g.debug.setPitch(0.02);
      g.debug.spawnAt('shambler', 0.35, -4.9); g.debug.spawnAt('sprinter', -1.55, -5.6); g.debug.spawnAt('brute', 1.75, -7.6); g.debug.spawnAt('spitter', -2.7, -8.4); })()""")
    pg.wait_for_timeout(900)
    pg.dispatch_event("#btnFire", "pointerdown", {"pointerId": 41, "pointerType": "touch", "button": 0, "isPrimary": True})
    pg.wait_for_timeout(260)
    shot(pg, "dead-line-zero-v43-combat-minimap.png")
    pg.dispatch_event("#btnFire", "pointerup", {"pointerId": 41, "pointerType": "touch", "button": 0, "isPrimary": True})
    st = pg.evaluate("(()=>{const s=window.__DLZ.state(); return {view:s.view, zone:s.zoneId, zoneState:s.zoneState, obj:s.objective, kills:s.kills, minimap:s.minimap};})()")
    print("combat state", json.dumps(st), flush=True)

    # ---------- 2) Tactical full-map overlay: Sector A cleared, gate A open, player + hostiles in Sector B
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
    pg.evaluate("window.__DLZ.game.debug.skipWave()")     # walk through the opened gate → Sector B, wave 2 spawns
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1); window.__DLZ.game.debug.tpHero(0, -27.5); window.__DLZ.game.debug.setYaw(Math.PI);")
    pg.wait_for_timeout(1400)
    pg.evaluate("""(()=>{ const g=window.__DLZ.game;
      g.debug.spawnAt('shambler', -2.6, -9.2); g.debug.spawnAt('shambler', 1.9, -10.4); g.debug.spawnAt('sprinter', -0.4, -13.2); g.debug.spawnAt('brute', 2.6, -16.2); g.debug.spawnAt('spitter', -4.2, -15.4); })()""")
    pg.wait_for_timeout(700)
    pg.evaluate("window.__DLZ.game.toggleMap(true)")
    pg.wait_for_timeout(500)
    shot(pg, "dead-line-zero-v43-fullmap.png")
    fm = pg.evaluate("({open: window.__DLZ.game.S.mapOpen, zone: document.getElementById('fmZone').textContent, obj: document.getElementById('fmObj').textContent})")
    print("fullmap state", json.dumps(fm), flush=True)
    pg.evaluate("window.__DLZ.game.toggleMap(false)")
    pg.wait_for_timeout(300)

    # ---------- 3) Sector B elevated ramp view across the plaza, cover & hostiles
    pg.evaluate("""(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120);
      g.debug.tpHero(1.4, -26.8); g.debug.setYaw(Math.PI - 0.22); g.debug.setPitch(-0.02); })()""")
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const g=window.__DLZ.game;
      g.debug.spawnAt('shambler', 2.6, -8.9); g.debug.spawnAt('sprinter', -2.8, -9.8); g.debug.spawnAt('brute', 0.2, -12.4); g.debug.spawnAt('spitter', -4.8, -14.2); g.debug.spawnAt('shambler', 6.0, -6.6); g.debug.spawnAt('sprinter', -0.6, -16.0); })()""")
    pg.wait_for_timeout(800)
    st = pg.evaluate("(()=>{const s=window.__DLZ.state(); const h=window.__DLZ.game.hero.pos; return {zone:s.zoneId, zoneState:s.zoneState, obj:s.objective, heroY:s.heroY, hx:+h.x.toFixed(2), hz:+h.z.toFixed(2), enemies:s.enemies};})()")
    print("sector-b state", json.dumps(st), flush=True)
    shot(pg, "dead-line-zero-v43-sector-b.png")

    # ---------- 4) 3P tactical overview with minimap
    pg.evaluate("""(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120);
      g.debug.tpHero(0.5, -29.5); g.debug.setView('3p'); })()""")
    pg.wait_for_timeout(700)
    pg.evaluate("""(()=>{ const g=window.__DLZ.game;
      g.debug.spawnAt('shambler', -2.2, -9.4); g.debug.spawnAt('shambler', 2.6, -8.2); g.debug.spawnAt('sprinter', -0.2, -13.0); g.debug.spawnAt('brute', 3.6, -13.8); g.debug.spawnAt('spitter', -4.4, -14.6); g.debug.spawnAt('shambler', 0.8, -17.2); })()""")
    pg.wait_for_timeout(1200)
    st = pg.evaluate("(()=>{const s=window.__DLZ.state(); return {view:s.view, zone:s.zoneId, objective:s.objective, enemies:s.enemies, fov:window.__DLZ.G.camera.fov};})()")
    print("3p state", json.dumps(st), flush=True)
    shot(pg, "dead-line-zero-v43-3p-overview.png")
    pg.evaluate("window.__DLZ.game.debug.setView('1p')")
    print("errs", json.dumps(errs[:5]), flush=True)
    ctx.close(); b.close()
if httpd: httpd.shutdown()
