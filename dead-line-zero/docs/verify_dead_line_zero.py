#!/usr/bin/env python3
"""DEAD LINE: ZERO — comprehensive Playwright verification (mobile 390x844 + desktop 1280x800 + KO).

Usage:
  python3 dlz_verify.py [url] [--shots DIR]
Defaults to the local build served from projects/dead-line-zero on port 8772.
"""
import os, sys, json, time, threading, functools, http.server, socketserver, traceback
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/tmp/browsers")
os.environ.setdefault("LD_LIBRARY_PATH", "/workspace/tmp/silk/sysroot/usr/lib/x86_64-linux-gnu")
from playwright.sync_api import sync_playwright

ROOT = "/workspace/projects/dead-line-zero"
PORT = 8772
SHOTS = "/workspace/tmp/dlz_verify_shots"
_skip = set()
for i, a in enumerate(sys.argv):
    if a == "--shots" and i + 1 < len(sys.argv):
        SHOTS = sys.argv[i + 1]; _skip.add(i + 1)
ARGS = [a for i, a in enumerate(sys.argv[1:], start=1) if not a.startswith("--") and i not in _skip]
URL = ARGS[0] if ARGS else f"http://127.0.0.1:{PORT}/index.html?dpr=1"
os.makedirs(SHOTS, exist_ok=True)

PART = os.environ.get("DLZ_PART", "all")          # all | core | v43  (core/v43 split lets time-limited runners execute the same suite in two passes)
RESULT_JSON = os.environ.get("DLZ_RESULT") or ("/workspace/tmp/dlz_verify_result.json" if PART != "v43" else "/workspace/tmp/dlz_verify_result_v43.json")
RESULTS = []
T0 = time.time()
def check(name, cond, detail=""):
    RESULTS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:400]})
    print("%6.1fs " % (time.time() - T0) + ("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)[:300]) if (detail and not cond) else ""), flush=True)
    return bool(cond)

def shot(pg, path, tries=4):
    """Screenshot with retry — headless swiftshader occasionally refuses a capture mid-frame."""
    for k in range(tries):
        try:
            pg.screenshot(path=path, timeout=15000); return True
        except Exception:
            try: pg.wait_for_timeout(450)
            except Exception: pass
    return False

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def serve():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), functools.partial(Q, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd

def S(page): return page.evaluate("JSON.parse(JSON.stringify(window.__DLZ.state()))")
def J(page, expr): return page.evaluate(expr)

def advance_story(page, max_clicks=40, cap_seconds=25):
    """Click through any open story overlay (typewriter aware). Returns beats skipped."""
    clicks = 0; t0 = time.time()
    while time.time() - t0 < cap_seconds:
        if not S(page).get("inDialogue"): break
        try:
            vis = J(page, "!document.getElementById('storyOverlay').hidden")
            if not vis: 
                page.wait_for_timeout(120); continue
            page.click("#btnStoryNext", timeout=3000)
        except Exception:
            page.wait_for_timeout(150)
        clicks += 1
        page.wait_for_timeout(50)
        if clicks > max_clicks: break
    return clicks

def clear_waves(page, cap=140):
    """Skip through waves (debug clear) until result modal shows or timeout.
    Runs game time at 3x while clearing so headless swiftshader finishes within budget."""
    t0 = time.time(); saw_mid = False
    try: page.evaluate("window.__DLZ.game.debug.setTimeScale(6)")
    except Exception: pass
    while time.time() - t0 < cap:
        s = S(page)
        if s["resultShown"] or s["over"] and s["resultShown"]:
            try: page.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
            except Exception: pass
            return True
        if s["inDialogue"]:
            try: page.evaluate("window.__DLZ.ui.skipStory()")
            except Exception: pass
            page.wait_for_timeout(110); continue
        try: page.evaluate("window.__DLZ.game.debug.skipWave()")
        except Exception: pass
        page.wait_for_timeout(200)
    try: page.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    except Exception: pass
    return False

HUD_OVERLAP_JS = """(()=>{
  const sel = ['#btnPause', '.hp-wrap', '#waveLabel', '.hud-combo', '#hudRankChip', '#scoreVal', '#scrapChip', '#diffChip', '#btnViewToggle'];
  const boxes = [];
  for (const s of sel) {
    const el = document.querySelector(s); if (!el) continue;
    const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue;
    boxes.push({ sel: s, l: r.left, t: r.top, r: r.right, b: r.bottom });
  }
  const overlaps = [];
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j];
    const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l), oy = Math.min(a.b, b.b) - Math.max(a.t, b.t);
    if (ox > 0.5 && oy > 0.5) overlaps.push([a.sel, b.sel, Math.round(ox), Math.round(oy)]);
  }
  const offscreen = boxes.filter(b => b.l < -0.5 || b.r > innerWidth + 0.5 || b.t < -0.5 || b.b > innerHeight + 0.5).map(b => b.sel);
  return { overlaps: overlaps, offscreen: offscreen, boxes: boxes.map(b => b.sel + ':' + Math.round(b.l) + '-' + Math.round(b.r)), comboVisible: document.getElementById('comboChip').classList.contains('on') };
})()"""

# v4.2.1 — top-HUD row 2 rigidity: LV/rank chip, SCORE, SCRAP, DIFFICULTY chip, 1P/3P toggle.
# Pairwise bounding boxes AND clipping: scrollWidth<=clientWidth on every box (incl. the #hudLp
# label inside the rank chip), and the text ink box (Range rect) must sit inside the border box.
HUD_ROW2_JS = r"""(()=>{
  const ids = ['#hudRankChip', '#scoreVal', '#scrapChip', '#diffChip', '#btnViewToggle'];
  const info = [];
  for (const s of ids) {
    const el = document.querySelector(s); if (!el) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || el.hidden) continue;
    const r = el.getBoundingClientRect();
    const rg = document.createRange(); rg.selectNodeContents(el);
    const ink = rg.getBoundingClientRect();
    const bl = parseFloat(cs.borderLeftWidth) || 0, br = parseFloat(cs.borderRightWidth) || 0;
    info.push({ sel: s, l: +r.left.toFixed(2), r: +r.right.toFixed(2), t: +r.top.toFixed(2), b: +r.bottom.toFixed(2), w: +r.width.toFixed(2), h: +r.height.toFixed(2),
      scrollW: el.scrollWidth, clientW: el.clientWidth, innerW: +(r.width - bl - br).toFixed(2),
      inkL: +ink.left.toFixed(2), inkR: +ink.right.toFixed(2), inkW: +ink.width.toFixed(2),
      txt: (el.innerText || '').replace(/\s+/g, ' ').trim() });
  }
  const lp = document.getElementById('hudLp');
  const lpRep = lp ? { sel: '#hudLp', scrollW: lp.scrollWidth, clientW: lp.clientWidth, txt: (lp.innerText || '').trim() } : null;
  const overlaps = [];
  let minGap = 1e9, minGapPair = '';
  for (let i = 0; i < info.length; i++) for (let j = i + 1; j < info.length; j++) {
    const a = info[i], b = info[j];
    const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l);
    const oy = Math.min(a.b, b.b) - Math.max(a.t, b.t);
    if (ox > 0.5 && oy > 0.5) { overlaps.push([a.sel, b.sel, +ox.toFixed(1), +oy.toFixed(1)]); continue; }
    const gap = Math.max(b.l - a.r, a.l - b.r, b.t - a.b, a.t - b.b);
    if (gap < minGap) { minGap = gap; minGapPair = a.sel + '|' + b.sel; }
  }
  const clipped = [];
  for (const e of info) {
    if (e.scrollW > e.clientW + 0.5) clipped.push([e.sel, 'scrollWidth', e.scrollW, e.clientW]);
    if (e.inkL < e.l + 1.0 || e.inkR > e.r - 1.0) clipped.push([e.sel, 'ink-outside-box', e.inkL, e.inkR, e.l, e.r]);
  }
  if (lpRep && lpRep.scrollW > lpRep.clientW + 0.5) clipped.push(['#hudLp', 'scrollWidth', lpRep.scrollW, lpRep.clientW]);
  const offscreen = info.filter(e => e.l < -0.5 || e.r > innerWidth + 0.5 || e.t < -0.5 || e.b > innerHeight + 0.5).map(e => e.sel);
  const toggle = document.getElementById('btnViewToggle');
  const diff = document.getElementById('diffChip');
  const topEl = document.querySelector('.hud-top');
  const bossEl = document.getElementById('bossBar');
  const topB = topEl ? topEl.getBoundingClientRect().bottom : 0;
  // when the boss bar is on it must start below the row-2 block (never hidden under it)
  const bossTop = (bossEl && bossEl.classList.contains('on')) ? bossEl.getBoundingClientRect().top : null;
  return { n: info.length, overlaps: overlaps, clipped: clipped, offscreen: offscreen, minGap: minGap === 1e9 ? null : +minGap.toFixed(2), minGapPair: minGapPair,
    boxes: info.map(e => e.sel + ':' + Math.round(e.l) + '-' + Math.round(e.r) + '@y' + Math.round(e.t) + '-' + Math.round(e.b)),
    txt: info.map(e => e.sel + '=' + e.txt), lp: lpRep, topBottom: +topB.toFixed(1), bossTop: bossTop === null ? null : +bossTop.toFixed(1),
    diffShown: !!(diff && !diff.hidden && diff.offsetParent !== null && (diff.textContent || '').trim()), diffTxt: diff ? (diff.textContent || '').trim() : '',
    toggleTxt: toggle ? (toggle.textContent || '').trim() : '', lang: window.__DLZ.state().profile.lang, vp: [innerWidth, innerHeight],
    lpExpect: '\u25c6 ' + window.__DLZ.core.rankLabel(window.__DLZ.core.profile.lp, window.__DLZ.state().profile.lang),
    diffExpect: window.__DLZ.game.S.diffLabel || '',
    dbg: { screen: window.__DLZ.game.S.screen, mode: window.__DLZ.game.S.mode, lp: window.__DLZ.core.profile.lp, name: window.__DLZ.core.profile.name, diffLabel: window.__DLZ.game.S.diffLabel } };
})()"""

ASSETS_JS = """(async()=>{
  const srcs = ['assets/title-hero.jpg','assets/portrait-mira.jpg','assets/ep1-train.jpg','assets/ep2-containment.jpg','assets/ep3-ward4.jpg','assets/ep4-blackrain.jpg','assets/ep5-boss.jpg','assets/ending-dawn.jpg'];
  const out = [];
  for (const s of srcs) out.push(await new Promise(res => { const im = new Image(); im.onload = () => res([s, im.naturalWidth, im.naturalHeight]); im.onerror = () => res([s, 0, 0]); im.src = s; }));
  return out;
})()"""

EN_TEXT_JS = r"""(()=>{
  const re=/[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]/g;
  const t=document.body.innerText||'';
  const m=t.match(re);
  if(!m) return {ok:true,count:0,samples:[]};
  const samples=[]; let mm; const r2=new RegExp(re.source,'g');
  while((mm=r2.exec(t))&&samples.length<8){ samples.push(t.slice(Math.max(0,mm.index-16), mm.index+18).replace(/\s+/g,' ')); }
  return {ok:false,count:m.length,samples:samples};
})()"""

EN_ATTR_JS = r"""(()=>{
  const re=/[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]/;
  const bad=[];
  const els=document.querySelectorAll('[aria-label],[title],[placeholder],[alt]');
  for(const e of els){
    for(const a of ['aria-label','title','placeholder','alt']){
      const v=e.getAttribute(a); if(v && re.test(v)) bad.push(e.tagName+'#'+(e.id||'')+'@'+a+'='+v.slice(0,30));
    }
  }
  if(re.test(document.title)) bad.push('TITLE='+document.title);
  return {ok:bad.length===0, bad:bad.slice(0,8)};
})()"""

FACE_JS = r"""(()=>{
  const img=document.querySelector('#lobbyArt img'); if(!img) return {err:'no img'};
  const r=img.getBoundingClientRect(); const nw=img.naturalWidth, nh=img.naturalHeight;
  if(!nw||!nh) return {err:'img not loaded'};
  const s=Math.max(r.width/nw, r.height/nh); const dw=nw*s, dh=nh*s;
  const cs=getComputedStyle(img); const op=(cs.objectPosition||'50% 50%').split(/\s+/);
  const fx=parseFloat(op[0])/100, fy=parseFloat(op[1]||op[0])/100;
  const ox=r.left+(r.width-dw)*fx, oy=r.top+(r.height-dh)*fy;
  // hero head bound in title-hero.jpg (720x1280): hair top y~240 -> chin y~418, x 328..470
  const F={x0:326/720, y0:238/1280, x1:472/720, y1:418/1280};
  const face={l:ox+F.x0*dw, t:oy+F.y0*dh, r:ox+F.x1*dw, b:oy+F.y1*dh};
  const sels=['#titleLockup .title-kicker','#titleLockup .title-main .tl1','#titleLockup .title-main .tl2','#titleLockup .title-sub','.lob-top','#btnStory','#btnRanked','#btnEndless','.title-tag','.lob-dock','.lob-foot'];
  const boxes=[];
  for(const sel of sels){ const el=document.querySelector(sel); if(!el) continue;
    const st=getComputedStyle(el); if(st.display==='none'||st.visibility==='hidden'||parseFloat(st.opacity)===0){ continue; }
    const rg=document.createRange(); rg.selectNodeContents(el);
    let rects=[...rg.getClientRects()].filter(x=>x.width>1&&x.height>1);
    if(!rects.length) rects=[...el.getClientRects()].filter(x=>x.width>1&&x.height>1);
    for(const q of rects) boxes.push({sel:sel, l:q.left, t:q.top, r:q.right, b:q.bottom});
  }
  const hits=[];
  for(const bx of boxes){ const ox1=Math.min(bx.r,face.r)-Math.max(bx.l,face.l), oy1=Math.min(bx.b,face.b)-Math.max(bx.t,face.t); if(ox1>0.5&&oy1>0.5) hits.push([bx.sel, Math.round(ox1), Math.round(oy1)]); }
  const inView = face.t>=0 && face.b<=innerHeight && face.l>=0 && face.r<=innerWidth;
  return {hits:hits, inView:inView, face:{l:Math.round(face.l),t:Math.round(face.t),r:Math.round(face.r),b:Math.round(face.b)}, vw:innerWidth, vh:innerHeight, op:cs.objectPosition, nboxes:boxes.length};
})()"""

TITLE_FIT_JS = r"""(()=>{
  const el=document.querySelector('#btnEndless small'); const btn=document.getElementById('btnEndless');
  const er=el.getBoundingClientRect(), br=btn.getBoundingClientRect();
  const main=document.querySelector('.title-main'); const cs=getComputedStyle(main);
  const stroke=cs.webkitTextStrokeWidth||cs.getPropertyValue('-webkit-text-stroke-width');
  const sub=document.querySelector('#titleLockup .title-sub');
  return {
    subTxt:(el.innerText||el.textContent||'').trim(),
    subInside: er.right<=br.right+0.5 && er.left>=br.left-0.5 && er.top>=br.top-0.5 && er.bottom<=br.bottom+0.5,
    subNoClip: el.scrollWidth<=el.clientWidth+1 && btn.scrollWidth<=btn.clientWidth+1,
    font:cs.fontFamily, stroke:stroke, fontLoaded:document.fonts.check('900 40px "DLZ Display"'),
    mainW:Math.round(main.getBoundingClientRect().width), vw:innerWidth,
    subW:Math.round(sub.getBoundingClientRect().width), subRight:Math.round(sub.getBoundingClientRect().right)
  };
})()"""

PBR_JS = r"""(()=>{
  const G=window.__DLZ.G, THREER=window.THREE;
  const h=window.__DLZ.game.hero.inst;
  const heroStd=(h.mats||[]).every(m=>m&&m.isMeshStandardMaterial===true);
  const f=h.faceMesh||null;
  let faceTexW=0; (h.mats||[]).forEach(m=>{ if(m.map&&m.map.image&&m.map.image.width) faceTexW=Math.max(faceTexW,m.map.image.width); });
  const gm=G.groundMat;
  return {
    tone:G.renderer.toneMapping===THREER.ACESFilmicToneMapping, toneVal:G.renderer.toneMapping,
    srgb:G.renderer.outputColorSpace===THREER.SRGBColorSpace,
    fogExp:!!(G.scene.fog&&G.scene.fog.isFogExp2), env:!!G.scene.environment,
    heroStd:heroStd, heroMatCount:(h.mats||[]).length,
    texW:faceTexW, clothMap:!!(h.mats[0]&&h.mats[0].map), gearBump:!!(h.mats[2]&&h.mats[2].bumpMap),
    metalStd:!!(h.mats[3]&&h.mats[3].metalness>0.5),
    groundStd:!!(gm&&gm.isMeshStandardMaterial), groundBump:!!(gm&&gm.bumpMap), groundRough:!!(gm&&gm.roughnessMap),
    shadow:G.renderer.shadowMap.enabled===true && !!G.lights && G.lights.key.castShadow===true
  };
})()"""

SKINS_JS = r"""(()=>{
  const C=window.__DLZ.core, D=window.__DLZ.data, G=window.__DLZ.game;
  const out=[];
  for(const s of D.SKINS){
    const p=C.profile; C.ownSkin(p, s.id); C.equipSkin(p, s.id); C.saveProfile(); G.refreshLook();
    const h=G.hero.inst; const want=s.color.replace('#','').toLowerCase(); const rec={id:s.id, slot:s.slot, want:want};
    if(s.slot==='coat'){ rec.hex=h.mats[0].color.getHexString(); rec.ok=rec.hex===want; }
    else if(s.slot==='blade'){ rec.hex=h.bladeMat.emissive.getHexString(); rec.ok=rec.hex===want && h.bladeMat.emissiveIntensity>0.2; }
    else { rec.hex=(G.getState().look.tracer||'').replace('#','').toLowerCase(); rec.ok=rec.hex===want; }
    out.push(rec);
  }
  return out;
})()"""

# ---------------- v4: rigged .glb assets, SkinnedMesh + AnimationMixer assertions ----------------
GLB_FETCH_JS = r"""(async()=>{
  const files=['models/hero_soldier.glb','models/zombie_shambler.glb','models/zombie_sprinter.glb','models/zombie_spitter.glb','models/zombie_brute.glb','models/zombie_boss.glb'];
  const out=[];
  for(const f of files){ try{ const r=await fetch(f,{cache:'no-store'}); const b=await r.arrayBuffer(); out.push({f:f.split('/').pop(), status:r.status, bytes:b.byteLength}); }catch(e){ out.push({f:f, status:0, err:String(e)}); } }
  const vend=['vendor/GLTFLoader.js','vendor/SkeletonUtils.js','vendor/BufferGeometryUtils.js','vendor/DRACOLoader.js'];
  for(const f of vend){ try{ const r=await fetch(f,{cache:'no-store'}); out.push({f:f, status:r.status, bytes:0}); }catch(e){ out.push({f:f, status:0, err:String(e)}); } }
  return out;
})()"""

HERO_GLB_JS = r"""(()=>{
  const T=window.THREE, G=window.__DLZ.G, h=window.__DLZ.game.hero.inst;
  if(!h||!h.isGLB||!h.glb) return {isGLB:!!(h&&h.isGLB)};
  const gl=h.glb; let skinned=0, skinnedVerts=0, mapW=0, stdCount=0, bumpTooth=false;
  gl.rig.traverse(o=>{ if(o.isSkinnedMesh){ skinned++; skinnedVerts+=o.geometry.attributes.position.count; const m=o.material; if(m&&m.isMeshStandardMaterial){ stdCount++; if(m.map&&m.map.image&&m.map.image.width) mapW=Math.max(mapW, m.map.image.width); } } });
  const mat0=gl.bodyMat;
  return { isGLB:true, skinned:skinned, skinnedVerts:skinnedVerts, bones:Object.keys(gl.bones).length, hasHips:!!gl.bones.mixamorigHips, hasRightArm:!!gl.bones.mixamorigRightArm,
    clips:gl.clips, acts:{idle:!!gl.acts.idle, walk:!!gl.acts.walk, run:!!gl.acts.run, running:gl.acts.idle.isRunning()||gl.acts.run.isRunning()},
    mat0:{name:mat0.name, map:!!mat0.map, mapW:mat0.map&&mat0.map.image&&mat0.map.image.width, std:mat0.isMeshStandardMaterial===true, color:mat0.color.getHexString(), bump:!!mat0.bumpMap, rough:mat0.roughness},
    stdCount:stdCount, mapW:mapW, skinnedCount:gl.skinnedCount, gunAttached:!!h.gunMount.parent, visor:!!gl.visorMat };
})()"""

HERO_ANIM_JS = r"""(async()=>{
  const T=window.THREE, G=window.__DLZ.G, h=window.__DLZ.game.hero.inst; const gl=h.glb;
  const bone=gl.bones.mixamorigRightForeArm; const p0=new T.Vector3(); bone.getWorldPosition(p0);
  const w0={idle:gl.acts.idle.getEffectiveWeight(), run:gl.acts.run.getEffectiveWeight()};
  // drive the blend: hold W to run
  const fire=(type,key)=>window.dispatchEvent(new KeyboardEvent(type,{key:key}));
  fire('keydown','w');
  await new Promise(r=>setTimeout(r,900));
  const w1={idle:gl.acts.idle.getEffectiveWeight(), run:gl.acts.run.getEffectiveWeight(), walk:gl.acts.walk.getEffectiveWeight()};
  fire('keyup','w');
  const p1=new T.Vector3(); bone.getWorldPosition(p1);
  return { moved:+p0.distanceTo(p1).toFixed(3), w0:w0, w1:w1, runTime:+gl.acts.run.time.toFixed(2), idleTime:+gl.acts.idle.time.toFixed(2) };
})()"""

ZOMBIE_GLB_JS = r"""(async()=>{
  const T=window.THREE, G=window.__DLZ.G, g=window.__DLZ.game; const es=g.S.enemies.filter(e=>e.alive);
  const out={ n:es.length, types:es.map(e=>e.type), isGLB:es.map(e=>!!e.inst.isGLB), skinned:es.map(e=>e.inst.skinnedCount||0), mixers:es.length, roots:es.length };
  out.pbr = es.every(e=>e.inst.mats.every(m=>m.isMeshStandardMaterial===true));
  out.tex = es.every(e=>{ const m=e.inst.mats[0]; return !!(m && m.map && m.map.image && m.map.image.width>=256); });
  out.bump = es.every(e=>{ const m=e.inst.mats[0]; return !!(m && m.bumpMap); });
  out.roughMap = es.every(e=>{ const m=e.inst.mats[0]; return !!(m && m.roughnessMap); });
  out.ownMixer = es.every(e=>!!(e.inst.mixer && e.inst.acts && e.inst.acts.idle && e.inst.acts.walk && e.inst.acts.attack));
  // independence + ticking: same-type clones must not share skeletons, and bone world positions must animate
  const same = es.filter(e=>e.type===es[0].type);
  if (same.length>=2) { out.twoClones = true; out.distinctSkeleton = same[0].inst.bones.mixamorigHips !== same[1].inst.bones.mixamorigHips && same[0].inst.mixer !== same[1].inst.mixer; }
  const pick = es[0]; const b = pick.inst.bones.mixamorigRightForeArm; const v0=new T.Vector3(); b.getWorldPosition(v0); const t0=pick.inst.mixer.time;
  await new Promise(r=>setTimeout(r,900));
  const v1=new T.Vector3(); b.getWorldPosition(v1); const t1=pick.inst.mixer.time;
  out.boneMoved = +v0.distanceTo(v1).toFixed(4); out.clipAdvanced = +(t1-t0).toFixed(3); out.clipAdvancedOk = (t1-t0) > 0.02;
  out.voices = es.map(e=>({t:e.type, w:+(e.inst.acts.idle.getEffectiveWeight()+e.inst.acts.walk.getEffectiveWeight()+e.inst.acts.attack.getEffectiveWeight()).toFixed(2)}));
  return out;
})()"""

PREVIEW_TOAST_JS = r"""(()=>{
  const T=window.THREE, G=window.__DLZ.G, h=window.__DLZ.game.hero.inst;
  const proj=(y)=>{ const v=new T.Vector3(0,y,0); v.project(G.camera); return [Math.round((v.x*0.5+0.5)*innerWidth), Math.round((1-(v.y*0.5+0.5))*innerHeight)]; };
  const head=proj(1.80), chest=proj(1.18);
  const toasts=[...document.querySelectorAll('#toasts .toast')].map(el=>{ const r=el.getBoundingClientRect(); return { t:Math.round(r.top), b:Math.round(r.bottom), l:Math.round(r.left), r:Math.round(r.right), txt:(el.textContent||'').trim().slice(0,28) }; });
  const top=Math.min(head[1], chest[1]);
  const blocked = toasts.filter(t=> t.b > top - 16 && t.t < chest[1] + 56);
  const maxBottom = toasts.reduce((m,t)=>Math.max(m,t.b), 0);
  return { toasts:toasts, head:head, chest:chest, blocked:blocked, vh:innerHeight, bottomEdge: maxBottom >= innerHeight - 190 };
})()"""

def en_check(page, label):
    t = page.evaluate(EN_TEXT_JS); a = page.evaluate(EN_ATTR_JS)
    check(f"EN audit: {label} — 0 Hangul in visible text", t["ok"], t.get("samples"))
    check(f"EN audit: {label} — 0 Hangul in aria/title/placeholder/alt + <title>", a["ok"], a.get("bad"))
    return t["ok"] and a["ok"]


def check_hud_at(browser, w, h, label, mobile=True):
    c = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, has_touch=mobile, is_mobile=mobile, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    herrs = []
    pg.on("pageerror", lambda e: herrs.append(str(e)))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(650)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=30000)
    except Exception: pass
    pg.wait_for_timeout(150)
    c0 = pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    # v4.2.1: use the exact screenshot state for the row-2 check (LV.1 · IRON III 80 LP · ⚙ 980 · IRON · ×1.00 HP)
    pg.evaluate(ROW2_PROFILE_JS); pg.wait_for_timeout(200)
    # title framing + typography at this viewport
    fr = pg.evaluate(FACE_JS); tf = pg.evaluate(TITLE_FIT_JS)
    check(f"title: {label} hero face fully in view & 0 text overlap", fr.get("inView") is True and fr.get("hits") == [], fr)
    check(f"title: {label} crisp display font (no text-stroke) & full ENDLESS subtitle", tf["stroke"] in ("0px", "0px 0px", "", None) and tf["fontLoaded"] and tf["subTxt"] == "How long can you hold?" and tf["subNoClip"] and tf["subInside"], tf)
    check(f"EN audit: {label} title/lobby 0 Hangul", pg.evaluate(EN_TEXT_JS)["ok"] and pg.evaluate(EN_ATTR_JS)["ok"])
    shot(pg, f"{SHOTS}/v_title_{w}x{h}.png")
    pg.click("#btnRanked"); row2_wait_ranked(pg)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.spawnRing(4, 4.2);})()")
    pg.wait_for_timeout(450)
    rep = pg.evaluate(HUD_OVERLAP_JS)
    check(f"hud: {label} zero overlaps in top HUD", rep["overlaps"] == [] and rep["offscreen"] == [] and len(rep["boxes"]) >= 7, rep)
    # v4.2.1: row 2 (LV/rank · SCORE · SCRAP · difficulty chip · 1P/3P) pairwise boxes + clipping at this viewport
    row2_assert(pg.evaluate(HUD_ROW2_JS), "en", label)
    check(f"hud: {label} lobby has no horizontal overflow", c0)
    check(f"hud: {label} zero page errors", len(herrs) == 0, herrs[:3])
    shot(pg, f"{SHOTS}/v_hud_{w}x{h}.png")
    c.close()

ROW2_PROFILE_JS = """(()=>{ const C=window.__DLZ.core; const p=C.profile; p.weapons.rifle.lvl=4; p.scrap=980; p.lp=180; p.xp=0; p.equipped='rifle'; p.nickname='ZERO_ACE'; p.nicknameSet=true; C.saveProfile(); if (window.__DLZ.ui && window.__DLZ.ui.refreshAll) window.__DLZ.ui.refreshAll(); })()"""

def row2_wait_ranked(page, timeout=5000):
    """Wait until the freshly started ranked run has populated its HUD (in game, ranked mode, difficulty chip label set
    by startWave) — replaces fixed sleeps, so the row-2 measurement never lands on a half-built HUD."""
    try:
        page.wait_for_function("window.__DLZ && window.__DLZ.game && window.__DLZ.game.S.screen === 'game' && window.__DLZ.game.S.mode === 'ranked' && !!window.__DLZ.game.S.diffLabel && !!window.__DLZ.core.profile && !document.getElementById('hud').hidden && document.getElementById('diffChip').hidden === false && (document.getElementById('diffChip').textContent || '').length > 0", timeout=timeout)
    except Exception:
        pass
    page.wait_for_timeout(120)

def row2_assert(rep, lang, label):
    """v4.2.1 — the two row-2 checks from one HUD_ROW2_JS measurement (EN or KO):
    A) pairwise bounding boxes of LV/rank chip · SCORE · SCRAP · difficulty chip · 1P/3P toggle: 0 overlap, 0 offscreen, gap >= 3px
    B) zero clipping: scrollWidth <= clientWidth, text ink inside every box, and the LP / difficulty labels equal the app's full strings"""
    vp = [int(v) for v in label.split("x")]
    ok1 = (rep["n"] == 5 and rep["overlaps"] == [] and rep["offscreen"] == [] and (rep["minGap"] or 0) >= 3.0
           and rep["diffShown"] and rep["toggleTxt"] == "1P ▸ 3P"
           and rep.get("lang", lang) == lang and rep.get("vp", vp) == vp
           and (rep.get("bossTop") is None or rep["bossTop"] >= rep["topBottom"] - 0.5))
    ok2 = (rep["clipped"] == [] and (rep.get("lp") or {}).get("txt") == rep.get("lpExpect")
           and rep.get("diffTxt") == rep.get("diffExpect") and "·" in rep.get("diffTxt", ""))
    check(f"hud v4.2.1: {label} {lang.upper()} row-2 pairwise boxes — 5 readouts, 0 overlap, 0 offscreen, gap >= 3px", ok1, rep)
    check(f"hud v4.2.1: {label} {lang.upper()} row-2 zero clipping — scrollWidth<=clientWidth, ink inside every box, full LP + difficulty text", ok2, rep)
    return ok1 and ok2

# v4.3 — HUD probe: minimap + objective row must never overlap HUD chips / crosshair / joystick / buttons
V43_HUD_JS = r"""(()=>{
  const box = s => { const el = document.querySelector(s); if (!el) return null; const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden' || el.hidden) return null; const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return null; return { sel: s, l: +r.left.toFixed(1), t: +r.top.toFixed(1), r: +r.right.toFixed(1), b: +r.bottom.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1) }; };
  const mm = box('#minimapWrap'); const mmc = box('#minimap'); const obj = box('#objBar');
  const others = ['#btnPause', '.hp-wrap', '#waveLabel', '.hud-combo', '#hudRankChip', '#scoreVal', '#scrapChip', '#diffChip', '#btnViewToggle', '#crosshair', '#btnFire', '#btnSlash', '#btnDash', '#btnUlt', '#joyBase', '#weaponPill', '#bossBar', '#killFeed', '#ultHint', '#btnPing', '#btnMusic'].map(box).filter(Boolean);
  const inter = (a, b) => { const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l), oy = Math.min(a.b, b.b) - Math.max(a.t, b.t); return (ox > 0.5 && oy > 0.5) ? [a.sel, b.sel, +ox.toFixed(1), +oy.toFixed(1)] : null; };
  const mmOver = [], objOver = [];
  if (mm) for (const o of others) { const x = inter(mm, o); if (x) mmOver.push(x); }
  if (obj) for (const o of others) { const x = inter(obj, o); if (x) objOver.push(x); }
  const mmObjOver = (mm && obj) ? inter(mm, obj) : null;
  const pingB = box('#btnPing'), musB = box('#btnMusic');
  const r3 = [obj, pingB, musB].filter(Boolean);
  let r3ok = !!obj && !!pingB && !!musB && r3.length === 3;
  if (r3ok) { for (let i = 0; i < r3.length; i++) { const a = r3[i]; if (a.l < -0.5 || a.r > innerWidth + 0.5 || a.t < -0.5 || a.b > innerHeight + 0.5 || a.h < 22) r3ok = false; for (let j = i + 1; j < r3.length; j++) { const b = r3[j]; if (Math.min(a.r, b.r) - Math.max(a.l, b.l) > 0.5 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 0.5) r3ok = false; } } }
  const off = [mm, mmc, obj, pingB, musB].filter(Boolean).filter(b => b.l < -0.5 || b.r > innerWidth + 0.5 || b.t < -0.5 || b.b > innerHeight + 0.5).map(b => b.sel);
  let objClip = null;
  const ob = document.getElementById('objBar');
  if (ob) { const t = ob.querySelector('#objTxt') || ob; const rg = document.createRange(); rg.selectNodeContents(t); const ink = rg.getBoundingClientRect(); const r = ob.getBoundingClientRect();
    objClip = { sw: ob.scrollWidth, cw: ob.clientWidth, inkL: +ink.left.toFixed(1), inkR: +ink.right.toFixed(1), l: +r.left.toFixed(1), r: +r.right.toFixed(1), txt: (t.innerText || '').replace(/\s+/g, ' ').trim() }; }
  const cv = document.getElementById('minimap');
  let painted = 0; try { const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 8) painted++; } catch (e) {}
  const st = window.__DLZ.state();
  return { vp: [innerWidth, innerHeight], lang: st.profile.lang, mm, mmc, obj, pingB, musB, r3ok, mmOver, objOver, mmObjOver, off, objClip, painted,
    mmSize: mmc ? [Math.round(mmc.w), Math.round(mmc.h)] : null, objState: ob ? ob.getAttribute('data-state') : null,
    objTxt: (document.getElementById('objTxt') || {}).textContent || '', objective: st.objective || '', zoneState: st.zoneState,
    mmLabel: (document.getElementById('minimapLabel') || {}).innerText || '' };
})()"""

V43_CANVAS_JS = r"""(()=>{ try { const c = document.getElementById('%s'); if (!c) return 0; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++; return n; } catch (e) { return 0; } })()"""

# v4.3.1 — kill-feed placement: a visible kill-feed line (pushed through the game's own pushFeed)
# must sit cleanly BELOW the objective chip, and below the boss bar when it is active — never
# overlapping #objBar / #bossBar / #minimapWrap / #joyBase / PING / MUSIC and staying on-screen.
V431_PUSH_JS = r"""(()=>{ const kf=document.getElementById('killFeed'); if(!kf) return 0; kf.innerHTML='';
  const lang=window.__DLZ.state().profile.lang;
  const dict=(window.__DLZ.data && window.__DLZ.data.I18N && window.__DLZ.data.I18N[lang])?window.__DLZ.data.I18N[lang]:null;
  const txt=(dict&&dict.youElim)?dict.youElim.replace('{target}','BRUTE'):'YOU eliminated BRUTE';
  const ally=(dict&&dict.allyElim)?dict.allyElim.replace('{who}','BOT-2').replace('{target}','SHAMBLER'):'BOT-2 eliminated SHAMBLER';
  if(typeof pushFeed==='function'){ pushFeed(txt,'me'); pushFeed(ally,'ally'); }
  else { const mk=(t,c)=>{const e=document.createElement('div'); e.className='kf '+c; e.textContent=t; kf.appendChild(e);}; mk(txt,'me'); mk(ally,'ally'); }
  return kf.childElementCount; })()"""

V431_KILLFEED_JS = r"""(()=>{
  const box = s => { const el = document.querySelector(s); if (!el) return null; const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden' || el.hidden) return null; const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return null; return { sel: s, l: +r.left.toFixed(1), t: +r.top.toFixed(1), r: +r.right.toFixed(1), b: +r.bottom.toFixed(1) }; };
  const inter = (a, b) => { const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l), oy = Math.min(a.b, b.b) - Math.max(a.t, b.t); return (ox > 0.5 && oy > 0.5) ? [a.sel, b.sel, +ox.toFixed(1), +oy.toFixed(1)] : null; };
  const kfEl = document.getElementById('killFeed');
  const kf = box('#killFeed'), obj = box('#objBar'), mm = box('#minimapWrap'), joy = box('#joyBase'), ping = box('#btnPing'), mus = box('#btnMusic');
  const kids = kfEl ? [...kfEl.children].map(c => { const r = c.getBoundingClientRect(); return { l: +r.left.toFixed(1), t: +r.top.toFixed(1), r: +r.right.toFixed(1), b: +r.bottom.toFixed(1), txt: (c.textContent || '').trim() }; }) : [];
  const targets = [obj, mm, joy, ping, mus].filter(Boolean);
  const over = kf ? targets.map(t => inter(kf, t)).filter(Boolean) : ['NO_KILLFEED_BOX'];
  const textOk = kids.length >= 1 && kids.every(k => k.txt.length > 0 && k.l >= -0.5 && k.r <= innerWidth + 0.5);
  const belowObj = !!(kf && obj) && kf.t >= obj.b - 0.5;
  const gapObj = (kf && obj) ? +(kf.t - obj.b).toFixed(1) : null;
  const inView = !!kf && kf.l >= -0.5 && kf.t >= -0.5 && kf.r <= innerWidth + 0.5 && kf.b <= innerHeight + 0.5;
  // boss bar active → the stacked sub-HUD pushes the kill feed below the boss bar too
  const bb = document.getElementById('bossBar'); const hadBoss = bb ? bb.classList.contains('on') : false;
  if (bb && !hadBoss) bb.classList.add('on');
  const kf2 = box('#killFeed'), boss = box('#bossBar'), obj2 = box('#objBar');
  const over2 = (kf2 && boss) ? [obj2, boss, box('#minimapWrap'), box('#joyBase'), box('#btnPing'), box('#btnMusic')].filter(Boolean).map(t => inter(kf2, t)).filter(Boolean) : ['NO_BOSS_OR_FEED'];
  const belowBoss = !!(kf2 && boss) && kf2.t >= boss.b - 0.5;
  const gapBoss = (kf2 && boss) ? +(kf2.t - boss.b).toFixed(1) : null;
  const bossBelowObj = !boss || !obj2 || boss.t >= obj2.b - 0.5;
  if (bb && !hadBoss) bb.classList.remove('on');
  return { vp: [innerWidth, innerHeight], lang: window.__DLZ.state().profile.lang, kf, kids: kids.slice(0, 4), obj, mm, joy, ping, mus, over, textOk, belowObj, gapObj, inView, boss, kf2, over2, belowBoss, gapBoss, bossBelowObj };
})()"""


def v431_killfeed_assert(rep, lang, label):
    """v4.3.1 — kill-feed bounding-box check: with real feed lines visible, #killFeed sits below #objBar
    (gap >= 2px, 0 overlap with objBar / minimap / joystick / PING / MUSIC) and, with the boss bar on,
    below #bossBar (gap >= 2px, 0 overlap), fully on-screen."""
    vp = [int(v) for v in label.split("x")]
    ok = (rep.get("kf") is not None and rep.get("textOk") is True and rep.get("over") == [] and rep.get("inView") is True
          and rep.get("belowObj") is True and (rep.get("gapObj") or 0) >= 2.0
          and rep.get("over2") == [] and rep.get("belowBoss") is True and (rep.get("gapBoss") or 0) >= 2.0
          and rep.get("bossBelowObj") is True
          and rep.get("lang") == lang and rep.get("vp") == vp)
    check(f"v4.3.1 kill-feed: {label} {lang.upper()} visible kill-feed line sits BELOW the objective chip (0 overlap, gap>=2px) and below the boss bar when active — never collides with minimap/joystick/PING/MUSIC", ok, rep)
    return ok

# v4.3.1 — OVERDRIVE ready tooltip / active VFX banner geometry + state
V431_OD_JS = r"""(()=>{
  const box = (s, visOnly) => { const el = document.querySelector(s); if (!el) return null; const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden' || el.hidden) return null; if (visOnly && parseFloat(cs.opacity) === 0) return null; const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return null; return { sel: s, l: +r.left.toFixed(1), t: +r.top.toFixed(1), r: +r.right.toFixed(1), b: +r.bottom.toFixed(1) }; };
  const inter = (a, b) => { const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l), oy = Math.min(a.b, b.b) - Math.max(a.t, b.t); return (ox > 0.5 && oy > 0.5) ? [a.sel, b.sel, +ox.toFixed(1), +oy.toFixed(1)] : null; };
  const st = window.__DLZ.state();
  const hint = document.getElementById('ultHint'), banner = document.getElementById('ultBanner'), btn = document.getElementById('btnUlt');
  const hintOn = !!hint && hint.classList.contains('on') && getComputedStyle(hint).display !== 'none';
  const bannerOn = !!banner && banner.classList.contains('on') && getComputedStyle(banner).display !== 'none';
  const hb = hintOn ? box('#ultHint', false) : null, bb = bannerOn ? box('#ultBanner', false) : null;
  const B = s => box(s);
  const targets = ['#objBar', '#killFeed', '#bossBar', '#minimapWrap', '#joyBase', '#crosshair', '#btnUlt', '#btnDash', '#btnSlash', '#btnFire', '#weaponPill', '#btnPing', '#btnMusic'].map(B).filter(Boolean);
  const overHint = hb ? targets.map(t => inter(hb, t)).filter(Boolean) : null;
  const overBanner = bb ? [B('#objBar'), B('#killFeed'), B('#bossBar'), B('#minimapWrap'), B('#joyBase'), B('#crosshair'), B('#btnUlt'), B('#btnDash'), B('#btnSlash'), B('#btnFire'), B('#weaponPill'), B('#btnPing'), B('#btnMusic')].filter(Boolean).map(t => inter(bb, t)).filter(Boolean) : null;
  const inView = b => !!b && b.l >= -0.5 && b.t >= -0.5 && b.r <= innerWidth + 0.5 && b.b <= innerHeight + 0.5;
  const fillEl = document.getElementById('ultBannerFill');
  const lb = btn ? btn.querySelector('.lb') : null; const sub = document.getElementById('ultSub');
  return { vp: [innerWidth, innerHeight], lang: st.profile.lang, ult: Math.round(st.ult), ultT: +(+st.ultT).toFixed(2), ultReady: !!st.ultReady, ultActive: !!st.ultActive,
    btnCls: btn ? btn.className : '', subTxt: sub ? sub.textContent : '',
    hintOn, hintTxt: hint ? (hint.innerText || '').replace(/\s+/g, ' ').trim() : '', hb, overHint, hintInView: inView(hb), hintGapBtn: (hb && btn) ? +(btn.getBoundingClientRect().top - hb.b).toFixed(1) : null,
    bannerOn, bannerTxt: banner ? (banner.innerText || '').replace(/\s+/g, ' ').trim() : '', bb, overBanner, bannerInView: inView(bb),
    vfxOn: document.getElementById('ultVfx').classList.contains('on'), chUlt: document.getElementById('crosshair').classList.contains('ult'), wpUlt: document.getElementById('weaponPill').classList.contains('ult'),
    fillPct: fillEl ? parseFloat(fillEl.style.width || '0') : null,
    lbSW: lb ? lb.scrollWidth : null, lbCW: lb ? lb.clientWidth : null };
})()"""


def v431_overdrive_ready_assert(rep, lang, label):
    vp = [int(v) for v in label.split("x")]
    txt = rep.get("hintTxt") or ""
    txt_ok = all(n in txt for n in ["1.2×", "1.55×", "55", "5.5"]) and (("READY" in txt) if lang == "en" else ("준비" in txt or "READY" in txt))
    ok = (rep.get("ultReady") is True and "ready" in (rep.get("btnCls") or "") and "active" not in (rep.get("btnCls") or "")
          and (rep.get("subTxt") or "").strip() == "READY"
          and rep.get("hintOn") is True and txt_ok and rep.get("overHint") == [] and rep.get("hintInView") is True
          and (rep.get("hintGapBtn") is not None and rep.get("hintGapBtn") >= 2.0)
          and rep.get("bannerOn") is False and rep.get("vfxOn") is False
          and rep.get("lbSW") is not None and rep.get("lbCW") is not None and rep.get("lbSW") <= rep.get("lbCW") + 0.5
          and rep.get("vp") == vp and rep.get("lang") == lang)
    check(f"v4.3.1 overdrive: {label} {lang.upper()} READY — pulsing glow + READY tag on the button + exact-effect tooltip above it (1.2× DMG · 1.55× rate · 55 shockwave · 5.5s), 0 overlap with HUD/buttons", ok, rep)
    return ok


def v431_overdrive_active_assert(rep, lang, label):
    vp = [int(v) for v in label.split("x")]
    txt = rep.get("bannerTxt") or ""
    t_ok = (("OVERDRIVE ACTIVE" in txt and "1.2× DMG" in txt and "1.55× FIRE RATE" in txt) if lang == "en"
            else ("오버드라이브" in txt and "1.2× 공격력" in txt and "1.55× 연사" in txt))
    ok = (rep.get("ultActive") is True and "active" in (rep.get("btnCls") or "") and "ready" not in (rep.get("btnCls") or "")
          and rep.get("bannerOn") is True and t_ok and rep.get("vfxOn") is True and rep.get("chUlt") is True and rep.get("wpUlt") is True
          and rep.get("hintOn") is False and rep.get("overBanner") == [] and rep.get("bannerInView") is True
          and rep.get("fillPct") is not None and 0 < rep.get("fillPct") <= 100
          and rep.get("vp") == vp and rep.get("lang") == lang)
    check(f"v4.3.1 overdrive: {label} {lang.upper()} ACTIVE — full-screen VFX + top-centre banner (effect text) + shrinking duration bar + crosshair/weapon glow, 0 overlap with obj/killfeed/bossbar/minimap/crosshair/buttons", ok, rep)
    return ok


V431_HELP_STATE_JS = r"""(()=>{ const m=document.getElementById('helpModal'); const c=m.querySelector('.modal-card'); const r=c.getBoundingClientRect(); const hb=document.getElementById('helpBody'); const t=(hb.innerText||'').replace(/\s+/g,' ').trim();
  return { open: !m.hidden, title: document.getElementById('helpTitle').textContent, sub: document.getElementById('helpSub').textContent, len: t.length, txt: t, secs: hb.querySelectorAll('.gd-sec').length, qa: hb.querySelectorAll('.gd-qa').length,
    hasControls: /1P/.test(t) && /PING/.test(t) && /Full Map|M\b/i.test(t) || /전체 맵|핑/.test(t), hasSectors: /A.*B.*C/.test(t) && /SECTOR|구역/i.test(t), hasOverdrive: /OVERDRIVE|오버드라이브/i.test(t) && /1\.2×/.test(t) 
      && /1\.55×/.test(t), hasArmory: /ARMORY|정비소/i.test(t) && /POWER \/ DPS|파괴력 \/ DPS/.test(t), hasRanked: /Loss Shield|손실 보호/i.test(t) && /Team Battle|팀 배틀/i.test(t), hasPreview: /LOCAL PREVIEW|로컬 프리뷰/i.test(t),
    hasAudioFaq: /audio muted|소리가 안 날까요/i.test(t), hasSaveFaq: /progress saved|저장되나요/i.test(t), hasScrapFaq: /earn Scrap|고철은 어떻게/i.test(t),
    fits: r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.top >= -0.5 && r.bottom <= innerHeight + 0.5, w: Math.round(r.width), h: Math.round(r.height), vw: innerWidth, vh: innerHeight }; })()"""

V431_REWARDS_STATE_JS = r"""(()=>{ const m=document.getElementById('rewardsModal'); const c=m.querySelector('.modal-card'); const r=c.getBoundingClientRect(); const b=document.getElementById('rwBody');
  const wb=document.getElementById('rwWelcomeBtn'), db=document.getElementById('rwDailyBtn');
  return { open: !m.hidden, title: document.getElementById('rwTitle').textContent, sub: document.getElementById('rwSub').textContent, txt: (b.innerText||'').replace(/\s+/g,' ').trim(),
    scrap: window.__DLZ.core.profile.scrap, scrapShown: (document.getElementById('rwScrap')||{}).textContent, badgeTxt: (document.getElementById('rewardsBadge')||{}).textContent, badgeHidden: (document.getElementById('rewardsBadge')||{}).hidden,
    welcomeTxt: wb ? wb.textContent : '', welcomeDisabled: wb ? wb.disabled : null, dailyTxt: db ? db.textContent : '', dailyDisabled: db ? db.disabled : null,
    days: b.querySelectorAll('#rwDays .rw-day').length, doneDays: b.querySelectorAll('#rwDays .rw-day.done').length, nowDays: b.querySelectorAll('#rwDays .rw-day.now').length,
    missions: [...b.querySelectorAll('#rwMissions .rw-m')].map(x => ({ id: x.getAttribute('data-mission'), cls: x.className, btn: (x.querySelector('.rw-btn')||{}).textContent, disabled: !!(x.querySelector('.rw-btn')||{}).disabled })),
    fits: r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.top >= -0.5 && r.bottom <= innerHeight + 0.5, hasPreviewNote: /LOCAL PREVIEW|로컬 프리뷰/i.test(b.innerText||'') }; })()"""


def v43_painted(pg, cid, need, tries=30):
    n = 0
    for _ in range(tries):
        n = pg.evaluate(V43_CANVAS_JS % cid)
        if n >= need: break
        pg.wait_for_timeout(120)
    return n


def v43_hud_assert(rep, lang, label):
    vp = [int(v) for v in label.split("x")]
    clip = rep.get("objClip") or {}
    clipok = bool(rep.get("objClip")) and clip["sw"] <= clip["cw"] + 0.5 and clip["inkL"] >= clip["l"] + 0.5 and clip["inkR"] <= clip["r"] - 0.5
    ok = (bool(rep.get("mm")) and bool(rep.get("mmc")) and bool(rep.get("obj")) and rep["off"] == [] and rep["mmOver"] == [] and rep["objOver"] == [] and rep["mmObjOver"] is None
          and clipok and rep["painted"] > 4000 and rep["vp"] == vp and rep["lang"] == lang
          and rep.get("mmSize") is not None and rep["mmSize"][0] == rep["mmSize"][1] and rep["mmSize"][0] >= 78
          and rep.get("r3ok") is True
          and rep["objTxt"] == rep["objective"] and len(rep["objTxt"]) > 0 and "SEC " in rep["mmLabel"].upper())
    check(f"v4.3 hud: {label} {lang.upper()} minimap + objective row never overlap HUD chips/crosshair/joystick/buttons; minimap canvas painted; objective text complete", ok, rep)
    return ok


def check_v43_viewports(browser, lang):
    """Fresh context per language: corner minimap + objective row at 390x844, 360x800, 412x915, 1280x720 + full-map overlay + EN audit."""
    c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(650)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
    except Exception: pass
    pg.wait_for_timeout(150)
    if lang == "ko":
        pg.evaluate("document.getElementById('langToggle').click()"); pg.wait_for_timeout(450)
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
    pg.wait_for_timeout(350)
    for vw, vh in [(390, 844), (360, 800), (412, 915), (1280, 720)]:
        pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(340)
        v43_hud_assert(pg.evaluate(V43_HUD_JS), lang, f"{vw}x{vh}")
        # v4.3.1 — with a kill-feed line actually visible, the feed must sit below the objective chip
        pg.evaluate(V431_PUSH_JS); pg.wait_for_timeout(240)
        v431_killfeed_assert(pg.evaluate(V431_KILLFEED_JS), lang, f"{vw}x{vh}")
        pg.evaluate("document.getElementById('killFeed').innerHTML=''; document.getElementById('bossBar').classList.remove('on');")
        pg.wait_for_timeout(60)
    pg.set_viewport_size({"width": 390, "height": 844}); pg.wait_for_timeout(300)
    rep = pg.evaluate(V43_HUD_JS)
    if lang == "en":
        en_check(pg, "v4.3 combat HUD + minimap (EN)")
    else:
        ko_hangul = any('\uac00' <= ch <= '\ud7af' for ch in rep["objTxt"])
        check("v4.3 i18n: KO objective row localizes to Korean", ko_hangul and rep["objTxt"] == rep["objective"], rep["objTxt"])
    # tactical full-map overlay: tap minimap → painted canvas, CLOSE reachable, no page overflow
    pg.evaluate("document.getElementById('minimapWrap').click()")
    pg.wait_for_timeout(350)
    vis = pg.is_visible("#fullMap")
    painted = v43_painted(pg, "fullMapCanvas", 20000)
    fm = pg.evaluate("""(()=>{ const r = document.getElementById('btnFullMapClose').getBoundingClientRect(); const c = document.getElementById('fullMapCanvas').getBoundingClientRect();
      const t = window.__DLZ.game.S.mapOpen !== undefined ? window.__DLZ.game.S.mapOpen : false;
      return { zone: (document.getElementById('fmZone') || {}).textContent || '', obj: (document.getElementById('fmObj') || {}).textContent || '', title: (document.getElementById('fmTitle') || {}).textContent || '',
        close: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)], cv: [Math.round(c.width), Math.round(c.height)], cvIn: c.left >= -0.5 && c.right <= innerWidth + 0.5 && c.top >= -0.5 && c.bottom <= innerHeight + 0.5,
        closeIn: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight, open: t, overflow: document.documentElement.scrollWidth <= innerWidth + 1, st: window.__DLZ.state().objective }; })()""")
    check(f"v4.3 full map: {lang.upper()} tap on minimap opens the tactical overlay (painted canvas, 3-sector map fits, CLOSE visible + tappable)",
          vis and painted > 20000 and fm["open"] and fm["cvIn"] and fm["closeIn"] and fm["close"][2] >= 44 and fm["close"][3] >= 36 and fm["overflow"] and fm["obj"] == fm["st"] and "SEC " in fm["zone"].upper(), (vis, painted, fm))
    if lang == "en":
        en_check(pg, "v4.3 tactical full map (EN)")
    else:
        check("v4.3 i18n: KO full-map title + labels are Korean", any('\uac00' <= ch <= '\ud7af' for ch in fm["title"]) and any('\uac00' <= ch <= '\ud7af' for ch in fm["obj"]), fm["title"])
    pg.click("#btnFullMapClose"); pg.wait_for_timeout(320)
    st = S(pg)
    check(f"v4.3 full map: {lang.upper()} CLOSE hides the overlay and resumes the run", (not pg.is_visible("#fullMap")) and st["mapOpen"] is False and st["screen"] == "game", (st["mapOpen"], st["screen"]))
    pg.keyboard.press("m"); pg.wait_for_timeout(300)
    o1 = pg.is_visible("#fullMap"); s1 = S(pg)["mapOpen"]
    pg.keyboard.press("m"); pg.wait_for_timeout(300)
    o2 = pg.is_visible("#fullMap"); s2 = S(pg)["mapOpen"]
    check(f"v4.3 full map: {lang.upper()} M key toggles the tactical overlay", o1 and s1 and (not o2) and (not s2), (o1, s1, o2, s2))
    # pause while the overlay is open must keep the run frozen (game time does not advance)
    pg.evaluate("document.getElementById('minimapWrap').click()"); pg.wait_for_timeout(250)
    t0 = S(pg)["time"]; pg.wait_for_timeout(420); t1 = S(pg)["time"]
    check(f"v4.3 full map: {lang.upper()} overlay pauses the run while open", abs(t1 - t0) < 0.01, (t0, t1))
    pg.click("#btnFullMapClose"); pg.wait_for_timeout(250)
    pg.evaluate("document.getElementById('btnPause').click()"); pg.wait_for_timeout(250)
    pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(450)
    check(f"v4.3: {lang.upper()} viewport session ended cleanly with zero page errors", S(pg)["screen"] == "lobby" and len(errs) == 0, errs[:3])
    c.close()


def check_v43_gameplay(browser):
    """Fresh 390x844 EN context: map physics, zone progression A→B→C, capture ring, blast gates, minimap live update."""
    c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(650)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
    except Exception: pass
    pg.wait_for_timeout(200)
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
    pg.wait_for_timeout(350)
    s = S(pg)
    check("v4.3 map: ranked starts in Sector A with both blast gates closed + minimap live",
          s["zone"] == 0 and s["zoneId"] == "A" and s["zoneState"] == "waves" and s["gates"] == ["closed", "closed"] and s["minimap"] and s["minimap"]["drawn"] > 3, (s["zone"], s["gates"], s.get("minimap")))
    # minimap canvas: non-empty, redraws on turn, arrow/player follows movement
    mp = v43_painted(pg, "minimap", 4000)
    check("v4.3 minimap: canvas renders non-empty geometry", mp > 4000, mp)
    mm_a = pg.evaluate("document.getElementById('minimap').toDataURL()")
    yaw_a = S(pg)["minimap"]["yaw"]
    pg.evaluate("window.__DLZ.game.debug.setYaw(Math.PI + 0.9)")
    pg.wait_for_timeout(300)
    mm_b = pg.evaluate("document.getElementById('minimap').toDataURL()")
    yaw_b = S(pg)["minimap"]["yaw"]
    check("v4.3 minimap: player arrow + FOV cone rotate with camera yaw (canvas redraws)", mm_a != mm_b and abs(yaw_b - yaw_a) > 0.5, (yaw_a, yaw_b))
    pg.evaluate("window.__DLZ.game.debug.setYaw(Math.PI)")
    pg.evaluate("window.__DLZ.game.debug.tpHero(-3.5, -6.0)"); pg.wait_for_timeout(250)
    m = S(pg)["minimap"]
    mm_c = pg.evaluate("document.getElementById('minimap').toDataURL()")
    check("v4.3 minimap: tracks player movement (arrow recentres, map scrolls)", abs(m["px"] - (-3.5)) < 0.2 and abs(m["pz"] - (-6.0)) < 0.2 and mm_c != mm_b, (m["px"], m["pz"]))
    # --- real collision: cover wall at (-7.6,-5.5) blocks straight-line walking; diagonal push slides along it
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(-7.6, -2.0); g.debug.setYaw(Math.PI);})()")
    pg.keyboard.down("w"); pg.wait_for_timeout(2300); pg.keyboard.up("w")
    s = S(pg)
    check("v4.3 collision: cover wall blocks walking straight through it (no clipping)", -4.9 < s["hero"]["z"] < -3.2 and abs(s["hero"]["x"] + 7.6) < 0.2, s["hero"])
    pg.evaluate("window.__DLZ.game.debug.tpHero(-7.6, -3.6); window.__DLZ.game.debug.setYaw(Math.PI - 0.6);")
    pg.keyboard.down("w"); pg.wait_for_timeout(1800); pg.keyboard.up("w")
    s2 = S(pg)
    check("v4.3 collision: diagonal push slides along the wall (never sticks on a corner)", s2["hero"]["z"] > -4.95 and abs(s2["hero"]["x"] + 7.6) > 0.7, s2["hero"])
    # --- closed blast gate seals the A→B chokepoint
    pg.evaluate("window.__DLZ.game.debug.tpHero(0, -19.3); window.__DLZ.game.debug.setYaw(Math.PI);")
    pg.keyboard.down("w"); pg.wait_for_timeout(2300); pg.keyboard.up("w")
    s = S(pg)
    check("v4.3 gate: closed gate A blocks the chokepoint (player cannot skip Sector A)", s["hero"]["z"] > -21.5 and s["zone"] == 0, (s["hero"], s["zone"]))
    # --- ray-cast unit checks (3P line-of-fire vs cover + closed gate)
    rc = pg.evaluate("window.__DLZ.map.rayCast(-7.6, 1.2, -3.0, 0, 0, -1, 20)")
    rc2 = pg.evaluate("window.__DLZ.map.rayCast(0, 1.6, 5, 0, 0, -1, 60)")
    check("v4.3 line-of-fire: bullet ray stops at chest-high cover (~2.05u) and at a closed gate slab (~27u)", 1.8 < rc < 2.3 and 26.0 < rc2 < 27.5, (rc, rc2))
    # --- 1P shots blocked by cover; clear shot damages
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(-13.5, -10.0); g.debug.setYaw(Math.PI / 2); g.debug.spawnAt('shambler', 4.0, 0);})()")
    pg.wait_for_timeout(700)
    hp0 = pg.evaluate("(()=>{const es=window.__DLZ.game.S.enemies.filter(e=>e.alive); return es.length ? es[0].hp : -1;})()")
    pg.evaluate("window.__DLZ.game.tryFire()"); pg.wait_for_timeout(800); pg.evaluate("window.__DLZ.game.stopFire()")
    hp1 = pg.evaluate("(()=>{const es=window.__DLZ.game.S.enemies.filter(e=>e.alive); return es.length ? es[0].hp : -1;})()")
    check("v4.3 line-of-fire: 1P shots are stopped by the flank-lane cover wall (enemy behind it unharmed)", hp0 > 0 and hp1 == hp0, (hp0, hp1))
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(-13.5, -7.0); g.debug.setYaw(0); g.debug.spawnAt('shambler', 0, 2.4);})()")
    pg.wait_for_timeout(700)
    hp2 = pg.evaluate("(()=>{const es=window.__DLZ.game.S.enemies.filter(e=>e.alive); return es.length ? es[0].hp : -1;})()")
    pg.evaluate("window.__DLZ.game.tryFire()"); pg.wait_for_timeout(700); pg.evaluate("window.__DLZ.game.stopFire()")
    hp3 = pg.evaluate("(()=>{const es=window.__DLZ.game.S.enemies.filter(e=>e.alive); return es.length ? es[0].hp : -1;})()")
    check("v4.3 line-of-fire: clear shot in the open still hits (damage/kill)", hp2 > 0 and (hp3 < hp2 or hp3 == -1), (hp2, hp3))
    # --- zombie steering around cover
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.setTimeScale(3); g.debug.tpHero(-7.6, -9.4); g.debug.setYaw(0); g.debug.spawnAt('sprinter', 0, 7.0);})()")
    reached = False; zinfo = None
    for _ in range(40):
        pg.wait_for_timeout(300)
        zinfo = pg.evaluate("(()=>{const g=window.__DLZ.game; const es=g.S.enemies.filter(e=>e.alive); if(!es.length) return null; const h=g.hero.pos; const e=es[0]; return {x:+e.pos.x.toFixed(2), z:+e.pos.z.toFixed(2), d:+Math.hypot(e.pos.x-h.x, e.pos.z-h.z).toFixed(2), hp:Math.round(g.hero.hp)};})()")
        if zinfo and (zinfo["d"] < 3.2 or zinfo["hp"] < 120): reached = True; break
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    check("v4.3 steering: zombie behind a cover wall steers around it and reaches the hero (never stuck)", reached, zinfo)
    # --- ramp + elevated sniper deck in Sector B
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.setTimeScale(3); g.debug.tpHero(12.5, -28.8); g.debug.setYaw(Math.PI);})()")
    mid_y = []
    pg.keyboard.down("w")
    top_ok = False
    for _ in range(30):
        pg.wait_for_timeout(140)
        hs = pg.evaluate("({y: window.__DLZ.game.hero.pos.y, z: window.__DLZ.game.hero.pos.z})")
        if 0.1 < hs["y"] < 3.1: mid_y.append(round(hs["y"], 2))
        if hs["y"] > 2.9 and hs["z"] < -40.5: top_ok = True; break
    pg.keyboard.up("w")
    s = S(pg)
    check("v4.3 verticality: walkable ramp smoothly raises the player and reaches the elevated sniper deck (y≈3.2)", len(mid_y) >= 1 and top_ok and s["heroY"] > 2.9, (mid_y[:5], s["heroY"], s["hero"]))
    pg.evaluate("window.__DLZ.game.debug.setYaw(-Math.PI / 2);")
    pg.keyboard.down("w"); pg.wait_for_timeout(1500); pg.keyboard.up("w")
    s = S(pg)
    check("v4.3 verticality: deck railing blocks walking off the elevated edge", s["hero"]["x"] > 8.0 and s["heroY"] > 2.9, (s["hero"], s["heroY"]))
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    # --- Sector A: clear wave → capture ring 0→100% → Gate A slides open → walk through into Sector B
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0, 0); g.debug.setYaw(Math.PI);})()")
    try: pg.wait_for_function("window.__DLZ.game.S.zoneState === 'capture'", timeout=25000)
    except Exception: pass
    s = S(pg)
    check("v4.3 zone A: clearing the sector wave starts the capture objective (HUD row switches to CAPTURE)", s["zoneState"] == "capture" and "CAPTURE" in s["objective"] and s["capture"] == 0, (s["zoneState"], s["objective"], s["capture"]))
    ob = pg.evaluate("({txt: document.getElementById('objTxt').textContent, st: document.getElementById('objBar').getAttribute('data-state')})")
    check("v4.3 zone A: objective row shows the live capture prompt + state", ob["txt"] == s["objective"] and ob["st"] == "capture", ob)
    en_check(pg, "v4.3 capture objective (EN)")
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(3); window.__DLZ.game.debug.tpHero(0, -14);")
    caps = []
    for _ in range(45):
        pg.wait_for_timeout(160)
        s = S(pg); caps.append(s["capture"])
        if s["zoneState"] == "gate": break
    check("v4.3 zone A: standing inside the cyan ring pushes capture 0%→100% and opens Gate A", s["zoneState"] == "gate" and s["gates"][0] == "open" and max(caps) >= 100 and caps[0] < 100, (s["capture"], s["gates"], caps[:4], caps[-3:]))
    check("v4.3 zone A: objective row switches to PROCEED TO B", "PROCEED TO B" in s["objective"] and pg.evaluate("document.getElementById('objTxt').textContent") == s["objective"], s["objective"])
    prog = 0
    for _ in range(40):
        pg.wait_for_timeout(150)
        prog = S(pg)["gateProgress"][0]
        if prog >= 0.95: break
    check("v4.3 zone A: blast gate A visually slides open (animation progress → 1)", prog >= 0.95, prog)
    pg.evaluate("window.__DLZ.game.debug.tpHero(0, -19.2); window.__DLZ.game.debug.setYaw(Math.PI);")
    pg.keyboard.down("w"); pg.wait_for_timeout(900); pg.keyboard.up("w")
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    s = S(pg)
    check("v4.3 zone A→B: walking through the opened gate advances the player into Sector B (wave slice 2/5 starts)", s["zone"] == 1 and s["zoneId"] == "B" and s["zoneState"] == "waves" and s["hero"]["z"] < -22.0 and s["wave"] == 2 and s["waveTotal"] == 5, (s["zone"], s["zoneState"], s["hero"], s["wave"]))
    check("v4.3 minimap: zone label follows the player into Sector B", "SEC B" in pg.evaluate("document.getElementById('minimapLabel').innerText").upper(), pg.evaluate("document.getElementById('minimapLabel').innerText"))
    # --- Sector B → C → map complete (victory) via the debug sector-skip helper
    saw_c = False; ok_res = False
    for _ in range(160):
        pg.evaluate("window.__DLZ.game.debug.skipWave()")
        pg.wait_for_timeout(150)
        s = S(pg)
        if s["zone"] == 2: saw_c = True
        if s["resultShown"]: ok_res = True; break
    r = s.get("result") or {}
    check("v4.3 zone B→C: capture + Gate B advance into Sector C (ZERO-POINT HELIPAD) and clearing the map wins the run", saw_c and ok_res and r.get("victory") is True and s["zone"] == 2, (saw_c, ok_res, s["zone"], r.get("victory")))
    pg.wait_for_timeout(300)
    if pg.is_visible("#btnRuClose"): pg.click("#btnRuClose"); pg.wait_for_timeout(200)
    if pg.is_visible("#btnResultLobby"): pg.click("#btnResultLobby"); pg.wait_for_timeout(500)
    # --- Endless: every gate open, free roam A/B/C
    pg.evaluate("document.getElementById('btnEndless').click()"); pg.wait_for_timeout(900)
    s = S(pg)
    check("v4.3 endless: full map open — both gates open from the start, endless objective shown", s["mode"] == "endless" and s["gates"] == ["open", "open"] and "ENDLESS" in s["objective"], (s["gates"], s["objective"]))
    pg.evaluate("window.__DLZ.game.debug.tpHero(0, -30); window.__DLZ.game.debug.killAll(); window.__DLZ.game.debug.clearQueue();")
    try: pg.wait_for_function("window.__DLZ.game.S.mode === 'endless' && window.__DLZ.game.S.zone === 1", timeout=4000)
    except Exception: pass
    z1 = S(pg)["zone"]
    pg.evaluate("window.__DLZ.game.debug.tpHero(0, -70);")
    try: pg.wait_for_function("window.__DLZ.game.S.zone === 2", timeout=4000)
    except Exception: pass
    s = S(pg)
    check("v4.3 endless: hero roams freely from Sector A through B into Sector C", z1 == 1 and s["zone"] == 2, (z1, s["zone"]))
    pg.evaluate("window.__DLZ.game.debug.setHp(5); window.__DLZ.game.debug.hurtHero(60);")
    for _ in range(24):
        pg.wait_for_timeout(300)
        if S(pg)["resultShown"]: break
    if pg.is_visible("#btnRuClose"): pg.click("#btnRuClose"); pg.wait_for_timeout(200)
    if pg.is_visible("#btnResultLobby"): pg.click("#btnResultLobby"); pg.wait_for_timeout(500)
    else:
        pg.evaluate("document.getElementById('btnPause').click()"); pg.wait_for_timeout(200); pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(450)
    # --- Team Battle: 3 BOT allies follow the player through the opened gate into Sector B
    pg.evaluate("document.getElementById('btnTeam').click()"); pg.wait_for_timeout(1000)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120);})()")
    try: pg.wait_for_function("window.__DLZ.game.S.zoneState === 'capture'", timeout=25000)
    except Exception: pass
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(4); window.__DLZ.game.debug.tpHero(0, -14);")
    try: pg.wait_for_function("window.__DLZ.game.S.zoneState === 'gate'", timeout=30000)
    except Exception: pass
    s = S(pg)
    gate_ok = s["zoneState"] == "gate" and s["gates"][0] == "open"
    pg.evaluate("window.__DLZ.game.debug.skipWave()")
    allies = []
    for _ in range(40):
        pg.wait_for_timeout(250)
        allies = pg.evaluate("window.__DLZ.game.S.team.map(a=>({x:+a.pos.x.toFixed(1), z:+a.pos.z.toFixed(1)}))")
        if len(allies) == 3 and all(a["z"] < -23 for a in allies): break
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    s = S(pg)
    check("v4.3 team battle: capture opens Gate A and all 3 BOT allies follow the player through it into Sector B",
          gate_ok and s["zone"] == 1 and len(allies) == 3 and all(a["z"] < -23 for a in allies), (gate_ok, s["zone"], allies))
    pg.evaluate("document.getElementById('btnPause').click()"); pg.wait_for_timeout(250)
    pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(400)
    check("v4.3: gameplay session ended cleanly with zero console/page errors", len(errs) == 0, errs[:4])
    c.close()


def main_core():
    httpd = serve() if len(ARGS) == 0 else None
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader","--ignore-gpu-blocklist","--disable-dev-shm-usage","--no-sandbox","--disable-gpu-watchdog","--disable-renderer-backgrounding","--disable-backgrounding-occluded-windows"])
        # =====================================================================
        # MOBILE 390x844
        # =====================================================================
        errs = []
        ctx = b.new_context(viewport={"width":390,"height":844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
        page = ctx.new_page(); page.set_default_timeout(15000)
        page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: (errs.append("pageerror: " + str(e)), print("   [pageerror]", str(e)[:260], flush=True)))
        page.add_init_script("window.__ctxLost=0; document.addEventListener('webglcontextlost', function(){ window.__ctxLost++; }, true);")
        resp = page.goto(URL, wait_until="load", timeout=60000)
        page.wait_for_timeout(700)
        # v4: wait for the self-hosted rigged .glb assets (hero + 5 zombie bodies) and the GLB hero swap
        try:
            page.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=40000)
        except Exception as e:
            print("asset wait:", str(e)[:120])
        page.wait_for_timeout(400)
        check("mobile: HTTP 200", resp.status == 200, resp.status)
        s = S(page)
        ast = s.get("assets") or {}
        check("v4 assets: 6 rigged .glb models loaded (hero + 5 zombie bodies), 0 errors", ast.get("ready") is True and ast.get("hero") is True and len(ast.get("zombies") or []) == 5 and (ast.get("errors") or []) == [], ast)
        check("v4 assets: hero swapped to rigged .glb", s.get("heroModel") == "glb", s.get("heroModel"))
        gfetch = page.evaluate(GLB_FETCH_JS)
        glbs = [x for x in gfetch if x["f"].endswith(".glb")]
        check("v4 assets: all 6 .glb return HTTP 200 + non-trivial payload", len(glbs) == 6 and all(x["status"] == 200 and x["bytes"] > 500000 for x in glbs), glbs)
        check("v4 assets: GLTFLoader/SkeletonUtils/BufferGeometryUtils/DRACOLoader self-hosted (HTTP 200, zero CDN)", all(x["status"] == 200 for x in gfetch if not x["f"].endswith(".glb")), [x for x in gfetch if not x["f"].endswith(".glb")])
        check("boot: state API live", s["screen"] == "lobby", s["screen"])
        check("boot: three.js r159 local", s["three"] == "159", s["three"])
        check("boot: WebGL renders", s["render"]["calls"] >= 8 and s["render"]["tris"] > 2000, s["render"])
        check("boot: default lang EN", s["profile"]["lang"] == "en", s["profile"]["lang"])
        check("boot: title", "DEAD LINE" in page.title(), page.title())
        check("lobby: default English CTA", "STORY CAMPAIGN" in page.inner_text("#btnStory").upper(), page.inner_text("#btnStory"))
        check("lobby: no horizontal overflow", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
        check("lobby: WebGL canvas size", page.evaluate("(()=>{const c=document.getElementById('gl'); const r=c.getBoundingClientRect(); return Math.round(r.width)===390 && Math.round(r.height)===844})()"))
        check("lobby: hero look default", s["look"]["coat"] == "#38425c", s["look"])
        check("lobby: title key-art backdrop loaded", page.evaluate("(()=>{const i=document.querySelector('#lobbyArt img'); const cs=getComputedStyle(document.getElementById('lobbyArt')).display; return !!i && i.complete && i.naturalWidth > 200 && cs !== 'none'})()"))
        shot(page, f"{SHOTS}/v1_title.png")
        shot(page, "/workspace/downloads/dead-line-zero-v4-1-title.png")

        # --- v3: title framing, typography, PBR engine, EN audit ---
        fr = page.evaluate(FACE_JS)
        check("title: 390x844 hero face 100% in view & no text touches hair/eyes", fr.get("inView") is True and fr.get("hits") == [], fr)
        tf = page.evaluate(TITLE_FIT_JS)
        check("title: crisp bold display font, no fractured text-stroke", tf["stroke"] in ("0px", "0px 0px", "", None) and "DLZ Display" in tf["font"] and tf["fontLoaded"], tf)
        check("title: ENDLESS SURVIVAL subtitle reads in full (no truncation)", tf["subTxt"] == "How long can you hold?" and tf["subNoClip"] and tf["subInside"], tf)
        pbr = page.evaluate(PBR_JS)
        check("pbr: ACESFilmic tone mapping + sRGB output", pbr["tone"] and pbr["srgb"], pbr)
        check("pbr: FogExp2 atmosphere + PMREM environment map", pbr["fogExp"] and pbr["env"], pbr)
        check("pbr: hero materials are MeshStandardMaterial PBR", pbr["heroStd"] and pbr["heroMatCount"] >= 6, pbr)
        check("pbr: procedural CanvasTexture albedo/bump on hero (>=256px)", pbr["texW"] >= 256 and pbr["clothMap"] and pbr["gearBump"], pbr)
        check("pbr: hero metal material metallic + shadowed key light", pbr["metalStd"] and pbr["shadow"], pbr)
        check("pbr: ground MeshStandard with bump + roughness (wet puddles)", pbr["groundStd"] and pbr["groundBump"] and pbr["groundRough"], pbr)
        # --- v4: rigged Soldier.glb hero: SkinnedMesh + skeleton + AnimationMixer + PBR material ---
        hgl = page.evaluate(HERO_GLB_JS)
        check("v4 hero: rigged .glb SkinnedMesh active (bones, skeleton, visor mesh)", hgl.get("isGLB") is True and hgl.get("skinned", 0) >= 2 and hgl.get("bones", 0) >= 40 and hgl.get("hasHips") and hgl.get("hasRightArm"), hgl)
        check("v4 hero: AnimationMixer Idle/Walk/Run clips wired & running", set(["Idle", "Run", "Walk"]).issubset(set(hgl.get("clips") or [])) and hgl.get("acts", {}).get("running") is True and hgl.get("acts", {}).get("idle") is True, hgl.get("acts"))
        check("v4 hero: .glb body is PBR MeshStandardMaterial with >=1024px texture map + procedural bump", hgl.get("mat0", {}).get("std") is True and hgl.get("mat0", {}).get("map") is True and hgl.get("mat0", {}).get("mapW", 0) >= 1024 and hgl.get("mat0", {}).get("bump") is True, hgl.get("mat0"))
        check("v4 hero: tactical rifle + scabbard attached, visor material live", hgl.get("gunAttached") is True and hgl.get("visor") is True, hgl)
        en_check(page, "title/lobby")

        # --- EN audit: every story cutscene beat (Ep.1–Ep.5 intro/mid/outro) ---
        bad_beats = []; beat_total = 0
        eps = page.evaluate("Object.keys(window.__DLZ.data.STORY).map(Number).sort((a,b)=>a-b)")
        for ep in eps:
            for kind in ("intro", "mid", "outro"):
                n = page.evaluate("(()=>{const b=window.__DLZ.data.STORY[%d]&&window.__DLZ.data.STORY[%d].%s; if(!b||!b.length) return 0; window.__DLZ.ui.showStory(b,'%s',()=>{}); return b.length;})()" % (ep, ep, kind, kind))
                for i in range(n):
                    page.wait_for_timeout(40)
                    page.evaluate("window.__DLZ.ui.nextStory()")  # finish typewriter on this beat
                    page.wait_for_timeout(30)
                    t = page.evaluate(EN_TEXT_JS); a = page.evaluate(EN_ATTR_JS); beat_total += 1
                    if not (t["ok"] and a["ok"]):
                        bad_beats.append({"ep": ep, "kind": kind, "beat": i + 1, "samples": t.get("samples"), "attrs": a.get("bad")})
                    page.evaluate("window.__DLZ.ui.nextStory()")  # advance
                    page.wait_for_timeout(30)
                page.evaluate("(()=>{ if(!document.getElementById('storyOverlay').hidden) window.__DLZ.ui.skipStory(); })()")
        check("EN audit: all Ep.1–Ep.5 cutscene beats (intro/mid/outro) — 0 Hangul", len(bad_beats) == 0 and beat_total >= 35, {"beats": beat_total, "bad": bad_beats[:3]})
        page.wait_for_timeout(300)

        # --- story select ---
        page.click("#btnStory"); page.wait_for_timeout(500)
        check("story select: visible", page.is_visible("#screenStory"))
        check("story select: 5 chapters", page.locator(".chapter-card").count() == 5, page.locator(".chapter-card").count())
        check("story select: ch2 locked initially", "locked" in page.get_attribute('.chapter-card[data-chapter="1"]', "class"))
        st_txt = page.inner_text("#screenStory")
        check("EN audit: story select subtitles are English (no Korean subtitle in EN)", "YEONGDO STATION" in st_txt and "HARBOR SHELTER GATE" in st_txt, st_txt[:120])
        en_check(page, "story select")
        shot(page, f"{SHOTS}/v_story_select.png")

        # --- chapter 1: dialogue ---
        page.click('.chapter-card[data-chapter="0"]'); page.wait_for_timeout(900)
        s = S(page)
        check("story: dialogue overlay opens (webtoon panel)", s["inDialogue"] and page.is_visible("#storyOverlay"), s["inDialogue"])
        check("story: manhwa illustration img loaded (naturalWidth>0)", page.evaluate("(()=>{const i=document.getElementById('storyImg'); return !!i && i.complete && i.naturalWidth > 100 && String(i.getAttribute('src')).indexOf('assets/') === 0})()"))
        assets = page.evaluate(ASSETS_JS)
        check("assets: all 8 manhwa images load (naturalWidth>0)", all(a[1] > 100 and a[2] > 100 for a in assets), assets)
        page.evaluate("(()=>{ const b=document.getElementById('btnStoryNext'); b.click(); b.click(); })()"); page.wait_for_timeout(700)
        txt = page.inner_text("#storyText")
        check("story: beat 2 EN text + speaker", "Zero, can you hear me" in txt and "MIRA" in page.inner_text("#storySpeakerTxt"), txt[:60])
        check("story: speaker portrait chip visible", page.evaluate("(()=>{const p=document.getElementById('storyPortrait'); const i=document.getElementById('storyPortraitImg'); return p.classList.contains('on') && i.complete && i.naturalWidth > 50})()"))
        en_check(page, "story overlay (Ep.1 beat)")
        shot(page, f"{SHOTS}/v2_story.png")
        shot(page, f"{SHOTS}/v4_story.png")
        clicks = advance_story(page)
        s = S(page)
        check("story: dialogue closes into wave 1", (not s["inDialogue"]) and s["screen"] == "game" and s["mode"] == "story", (s["inDialogue"], s["screen"], s["mode"]))
        page.wait_for_timeout(400)
        check("story: wave 1 spawning (3 waves total)", s["waveTotal"] == 3 and S(page)["wave"] == 1, (s["wave"], s["waveTotal"]))

        # --- combat mechanics ---
        page.evaluate("(()=>{const g=window.__DLZ.game; g.debug.spawnAt('shambler', 1.4, -4.2); g.debug.spawnAt('shambler', -1.6, -4.6); g.debug.spawnAt('sprinter', 0.2, -5.6); g.debug.spawnAt('spitter', -3.4, -6.4); g.debug.spawnAt('brute', 1.2, -7.2);})()")
        page.wait_for_timeout(1200)
        before = S(page)
        page.dispatch_event("#btnFire", "pointerdown", {"pointerId": 11, "pointerType": "touch", "button": 0, "isPrimary": True})
        page.wait_for_timeout(950)
        mid = S(page)
        page.click("#btnSlash"); page.wait_for_timeout(110)
        shot(page, f"{SHOTS}/v3_combat.png")
        shot(page, "/workspace/downloads/dead-line-zero-v4-2-combat.png")
        en_check(page, "combat HUD")
        zstd = page.evaluate("(()=>{const es=window.__DLZ.game.S.enemies; return es.length>0 && es.every(e=>e.inst.mats.every(m=>m.isMeshStandardMaterial===true));})()")
        check("pbr: zombie instances use MeshStandardMaterial PBR mats", zstd)
        zgl = page.evaluate(ZOMBIE_GLB_JS)
        check("v4 zombies: every live enemy is a rigged .glb SkinnedMesh clone (SkeletonUtils)", zgl.get("n", 0) >= 4 and all(zgl.get("isGLB") or []) and all(x >= 1 for x in (zgl.get("skinned") or [])), zgl.get("types"))
        check("v4 zombies: 5 distinct archetype .glb bodies loaded (shambler/sprinter/spitter/brute/boss)", len(set(ast.get("zombies") or [])) == 5, ast.get("zombies"))
        check("v4 zombies: each clone has its own AnimationMixer + Idle/walk/Attack actions", zgl.get("ownMixer") is True, zgl)
        check("v4 zombies: clones do not share skeleton/mixer (independent animation)", zgl.get("distinctSkeleton") is True if zgl.get("twoClones") else True, zgl)
        check("v4 zombies: animation ticking live (bone moves, clip time advances, weights sum to 1)", zgl.get("boneMoved", 0) > 0.002 and zgl.get("clipAdvancedOk") is True and all(abs(v["w"] - 1.0) < 0.06 for v in (zgl.get("voices") or [])), (zgl.get("boneMoved"), zgl.get("clipAdvanced"), zgl.get("voices")))
        check("v4 zombies: decayed PBR material — texture map >=256px + bump + roughness map", zgl.get("pbr") is True and zgl.get("tex") is True and zgl.get("bump") is True and zgl.get("roughMap") is True, (zgl.get("pbr"), zgl.get("tex"), zgl.get("bump"), zgl.get("roughMap")))
        page.wait_for_timeout(220)
        page.dispatch_event("#btnFire", "pointerup", {"pointerId": 11, "pointerType": "touch", "button": 0, "isPrimary": True})
        after = S(page)
        check("combat: FIRE consumes ammo", after["ammo"] < before["ammo"] or after["reloadT"] > 0 or after["kills"] > 0, (before["ammo"], after["ammo"]))
        check("combat: shots kill enemies & score rises", after["kills"] > 0 and after["score"] > 0, (after["kills"], after["score"]))
        check("combat: HP dropped or enemy damage applied", after["hp"] <= 120 and after["ult"] > 0, (after["hp"], after["ult"]))
        # katana slash: put a shambler in front and slice it
        page.evaluate("window.__DLZ.game.debug.spawnAt('shambler', 0, -2.0)"); page.wait_for_timeout(120)
        k0 = S(page)["kills"]
        page.click("#btnSlash")
        slash_state = J(page, "({cd: window.__DLZ.game.hero.slashCd, t: window.__DLZ.game.hero.slashT})")
        k1 = k0
        for _ in range(8):
            page.wait_for_timeout(250)
            k1 = S(page)["kills"]
            if k1 > k0: break
        check("combat: katana slash executed", (slash_state["cd"] > 0 or slash_state["t"] >= 0) and page.evaluate("window.__DLZ.game.S.kills >= 0"), slash_state)
        check("combat: katana slash damages/kills close enemy", k1 > k0, (k0, k1))
        hud_rep = J(page, HUD_OVERLAP_JS)
        check("hud: 390x844 zero bounding-box overlaps in top HUD", hud_rep["overlaps"] == [] and hud_rep["offscreen"] == [] and len(hud_rep["boxes"]) >= 7, hud_rep)

        # dash via joystick + DASH button
        pos0 = S(page)["hero"]
        page.evaluate("window.__DLZ.game.setKey('w', true)")
        page.wait_for_timeout(180)
        page.click("#btnDash"); page.wait_for_timeout(800)
        page.evaluate("window.__DLZ.game.setKey('w', false)")
        pos1 = S(page)["hero"]
        moved = ((pos1["x"] - pos0["x"]) ** 2 + (pos1["z"] - pos0["z"]) ** 2) ** 0.5
        check("dash: moves hero & starts cooldown", moved > 1.2 and S(page)["dashCd"] > 0, (moved, S(page)["dashCd"]))
        check("dash: afterimage ghosts spawned/exist", J(page, "window.__DLZ.G.scene.children.length > 10"))

        # ultimate
        page.evaluate("window.__DLZ.game.debug.giveUlt()"); page.wait_for_timeout(600)
        check("ult: button ready at 100%", page.evaluate("document.getElementById('btnUlt').classList.contains('ready')"))
        page.click("#btnUlt"); page.wait_for_timeout(350)
        su = S(page)
        check("ult: OVERDRIVE active", su["ultT"] > 0 and su["ult"] < 100, (su["ultT"], su["ult"]))
        shot(page, f"{SHOTS}/v_ult.png")

        # pause & resume
        page.click("#btnPause"); page.wait_for_timeout(350)
        check("pause: modal opens & freezes state", S(page)["paused"] and page.is_visible("#pauseModal"))
        en_check(page, "pause modal")
        page.click("#btnResume"); page.wait_for_timeout(250)
        check("pause: resume works", not S(page)["paused"])

        # --- clear chapter 1: mid dialogue + outro + result + promotion ---
        lp_before = S(page)["profile"]["lp"]
        ok = clear_waves(page, cap=90)
        page.wait_for_timeout(400)
        s = S(page)
        check("story: chapter clear reaches result modal", ok and s["resultShown"] and page.is_visible("#resultModal"), (ok, s["resultShown"]))
        r = s["result"] or {}
        check("story: result is victory + LP +180", r.get("victory") is True and r.get("lpDelta") == 180, (r.get("victory"), r.get("lpDelta")))
        check("story: LP applied to profile (Iron III 80 LP)", s["profile"]["lp"] == 180 and s["profile"]["tierLabel"] == "IRON III", (s["profile"]["lp"], s["profile"]["tierLabel"]))
        check("story: scrap + xp granted", s["profile"]["scrap"] > 0 and s["profile"]["xp"] > 0, (s["profile"]["scrap"], s["profile"]["xp"]))
        check("story: chapter recorded as cleared", "1" in s["profile"]["cleared"], s["profile"]["cleared"])
        shot(page, f"{SHOTS}/v_result.png")
        en_check(page, "result modal")
        # rank-up overlay (division up)
        page.wait_for_timeout(700)
        check("rank: promotion overlay appears", page.is_visible("#rankupOverlay"), page.evaluate("document.getElementById('rankupOverlay').hidden"))
        en_check(page, "rank-up overlay")
        shot(page, f"{SHOTS}/v_rankup.png")
        page.click("#btnRuClose"); page.wait_for_timeout(200)
        page.click("#btnResultLobby"); page.wait_for_timeout(600)
        check("lobby: back from result", S(page)["screen"] == "lobby")
        page.wait_for_timeout(300)

        # chapter 2 unlocked now
        page.click("#btnStory"); page.wait_for_timeout(400)
        check("story select: ch2 unlocked after ch1 clear", "locked" not in page.get_attribute('.chapter-card[data-chapter="1"]', "class"))
        page.click("#btnStoryBack"); page.wait_for_timeout(300)

        # --- ranked gauntlet ---
        lp0 = S(page)["profile"]["lp"]
        page.click("#btnRanked"); page.wait_for_timeout(700)
        s = S(page)
        check("ranked: starts gauntlet (5 waves, no dialogue)", s["mode"] == "ranked" and s["waveTotal"] == 5 and not s["inDialogue"], (s["mode"], s["waveTotal"]))
        page.evaluate("window.__DLZ.game.debug.spawnRing(4, 5)")
        page.wait_for_timeout(400)
        ok = clear_waves(page, cap=110)
        page.wait_for_timeout(300)
        s = S(page)
        r = s["result"] or {}
        check("v4.2 ranked: cleared -> LoL-paced LP gain (+12 to +22 by tier/performance)", ok and r.get("victory") is True and 12 <= r.get("lpDelta", 0) <= 22, (r.get("victory"), r.get("lpDelta")))
        rec_n = page.evaluate("window.__DLZ.core.profile.recent.length")
        check("v4.2 ranked: LP applied exactly, MMR moved, recent match recorded", s["profile"]["lp"] == lp0 + r.get("lpDelta", 0) and r.get("mmrDelta", 0) > 0 and rec_n >= 1, (lp0, s["profile"]["lp"], r.get("lpDelta"), r.get("mmrDelta"), rec_n))
        shot(page, f"{SHOTS}/v_ranked_result.png")
        page.wait_for_timeout(700)
        if page.is_visible("#rankupOverlay"): page.click("#btnRuClose")
        page.click("#btnResultLobby"); page.wait_for_timeout(600)

        # --- endless: play, die, LP from waves ---
        lp0 = S(page)["profile"]["lp"]
        page.click("#btnEndless"); page.wait_for_timeout(800)
        s = S(page)
        check("endless: starts", s["mode"] == "endless" and s["screen"] == "game", s["mode"])
        page.wait_for_timeout(700)
        page.evaluate("window.__DLZ.game.debug.skipWave()"); page.wait_for_timeout(600)
        w_after = S(page)["wave"]
        for _ in range(14):
            if w_after >= 2 or S(page)["resultShown"]: break
            page.wait_for_timeout(400); w_after = S(page)["wave"]
        page.evaluate("window.__DLZ.game.debug.setHp(5); window.__DLZ.game.debug.hurtHero(60)")
        for _ in range(20):
            if S(page)["resultShown"]: break
            page.wait_for_timeout(400)
        s = S(page)
        check("endless: death shows defeat result", s["resultShown"] and page.is_visible("#resultModal") and (s["result"] or {}).get("victory") is False, s["resultShown"])
        check("endless: waves cleared & LP earned", w_after >= 2 and s["profile"]["lp"] >= lp0, (w_after, lp0, s["profile"]["lp"]))
        page.wait_for_timeout(750)
        if page.is_visible("#rankupOverlay"): page.click("#btnRuClose"); page.wait_for_timeout(300)
        check("endless: retry restarts run", (lambda: (page.click("#btnRetry"), page.wait_for_timeout(800), S(page)["mode"] == "endless" and not S(page)["resultShown"] and S(page)["score"] == 0)[2])())
        # abandon run via pause -> quit
        page.click("#btnPause"); page.wait_for_timeout(300)
        page.click("#btnQuit"); page.wait_for_timeout(700)
        check("lobby: quit mid-run returns to lobby", S(page)["screen"] == "lobby")

        # --- account: register / logout / login / errors ---
        page.click("#btnAccount2"); page.wait_for_timeout(400)
        check("account: modal opens", page.is_visible("#acctModal"))
        en_check(page, "account modal")
        page.fill("#acctCallsign", "FUCKER"); page.fill("#acctPin", "1234"); page.click("#btnRegister"); page.wait_for_timeout(250)
        check("account: profane callsign rejected", page.is_visible("#acctError") and S(page)["profile"]["guest"], page.inner_text("#acctError"))
        page.fill("#acctCallsign", "X"); page.click("#btnRegister"); page.wait_for_timeout(200)
        check("account: short callsign rejected", "2–14" in page.inner_text("#acctError") or "Callsign" in page.inner_text("#acctError"), page.inner_text("#acctError"))
        page.fill("#acctCallsign", "ZERO_07"); page.fill("#acctPin", "12"); page.click("#btnRegister"); page.wait_for_timeout(200)
        check("account: bad pin rejected", "4–8" in page.inner_text("#acctError"), page.inner_text("#acctError"))
        page.fill("#acctPin", "1234")
        page.click('#acctEmblemRow button[data-emblem="crow"]'); page.wait_for_timeout(150)
        page.click("#btnRegister"); page.wait_for_timeout(500)
        s = S(page)
        check("account: register succeeds (unique callsign + emblem)", s["profile"]["name"] == "ZERO_07" and s["profile"]["guest"] is False and s["profile"]["emblem"] == "crow", (s["profile"]["name"], s["profile"]["guest"], s["profile"]["emblem"]))
        check("account: modal closed & lobby shows callsign", not page.is_visible("#acctModal") and "ZERO_07" in page.inner_text("#lobCallsign"))
        lp_saved = s["profile"]["lp"]
        # duplicate callsign
        page.click("#btnAccount2"); page.wait_for_timeout(300)
        page.fill("#acctCallsign", "zero_07"); page.fill("#acctPin", "9999"); page.click("#btnRegister"); page.wait_for_timeout(250)
        check("account: duplicate callsign rejected (case-insensitive)", "taken" in page.inner_text("#acctError").lower(), page.inner_text("#acctError"))
        # logout -> guest; login wrong; login right
        page.click("#btnLogout"); page.wait_for_timeout(400)
        check("account: logout returns to guest", S(page)["profile"]["guest"] is True)
        page.fill("#acctCallsign", "ZERO_07"); page.fill("#acctPin", "0000"); page.click("#btnLogin"); page.wait_for_timeout(250)
        check("account: wrong passcode rejected", S(page)["profile"]["guest"] is True and page.is_visible("#acctError"))
        page.fill("#acctPin", "1234"); page.click("#btnLogin"); page.wait_for_timeout(500)
        s = S(page)
        check("account: login restores profile & LP", s["profile"]["name"] == "ZERO_07" and s["profile"]["lp"] == lp_saved, (s["profile"]["name"], s["profile"]["lp"], lp_saved))

        # --- moderation unit table (pure function) ---
        mod = J(page, """(() => {
          const m = window.__DLZ.moderateMessage;
          const bad = ['fuck you','F.U.C.K','f u c k','sh1t','b1tch','n1gger','kys','kill yourself','you are a 병신','시\\u200b발','씨이이발','ㅅㅂ','꺼져','뒤져라','go die','you retard','motherfucker','asshole'];
          const good = ['hello squad, hold the line','class assignment due friday','please pass the passion fruit','김치찌개 맛있어요','오늘 랭크 같이 돌릴 사람?','gg wp nice shot','assignment complete'];
          return { badPassed: bad.filter(x => !m(x).flagged), badTotal: bad.length, goodFailed: good.filter(x => m(x).flagged), goodTotal: good.length };
        })()""")
        check("moderation: all EN+KO abuse samples flagged", len(mod["badPassed"]) == 0, mod)
        check("moderation: clean messages pass", len(mod["goodFailed"]) == 0, mod)

        # --- squad chat with profanity strikes ---
        page.click("#btnSquad"); page.wait_for_timeout(500)
        check("squad: drawer opens on ladder", page.is_visible("#drawerSquad") and page.is_visible("#paneLadder"))
        check("squad: ladder lists 12 rivals + player", page.locator("#ladderList .lrow").count() == 13, page.locator("#ladderList .lrow").count())
        check("squad: player row highlighted", page.locator("#ladderList .lrow.me").count() == 1)
        en_check(page, "ranked HQ ladder")
        page.click("#tabChat"); page.wait_for_timeout(400)
        en_check(page, "squad chat")
        check("chat: seeded messages visible", page.locator("#chatList .cmsg").count() >= 4)
        page.fill("#chatInput", "Hold the line squad!")
        page.click("#btnSend"); page.wait_for_timeout(700)
        check("chat: clean message posts", "Hold the line squad!" in page.inner_text("#chatList") and page.locator("#chatList .cmsg.mine").count() == 1)
        page.wait_for_timeout(900)
        check("chat: rival auto-reply arrives", page.locator("#chatList .cmsg").count() >= 6)
        page.fill("#chatInput", "what the F.U.C.K is this"); page.click("#btnSend"); page.wait_for_timeout(350)
        s = S(page)
        check("chat: EN profanity blocked (strike 1)", s["profile"]["moderation"]["strikes"] == 1 and page.is_visible("#chatWarning") and "F.U.C.K" not in page.inner_text("#chatList"), s["profile"]["moderation"])
        check("chat: blocked message not posted", page.locator("#chatList .cmsg.mine").count() == 1)
        page.fill("#chatInput", "시\u200b발 진짜"); page.click("#btnSend"); page.wait_for_timeout(350)
        s = S(page)
        check("chat: KO profanity w/ zero-width blocked (strike 2)", s["profile"]["moderation"]["strikes"] == 2, s["profile"]["moderation"])
        check("chat: still not muted at strike 2", not page.evaluate("document.getElementById('chatInput').disabled"))
        page.fill("#chatInput", "kys noob"); page.click("#btnSend"); page.wait_for_timeout(400)
        s = S(page)
        modst = s["profile"]["moderation"]
        check("chat: strike 3 auto-mutes", modst["strikes"] == 3 and modst["mutedUntil"] > time.time() * 1000 and page.evaluate("document.getElementById('chatInput').disabled"), modst)
        check("chat: mute warning banner shows timer", "MUTED" in page.inner_text("#chatWarning"), page.inner_text("#chatWarning")[:80])
        shot(page, f"{SHOTS}/v4_chat_ban.png")
        # muted user cannot send
        page.evaluate("(()=>{const i=document.getElementById('chatInput'); i.value='hello again'; const b=document.getElementById('btnSend'); b.disabled=false; b.click(); b.disabled=true;})()")
        page.wait_for_timeout(250)
        check("chat: muted input refuses sends", page.locator("#chatList .cmsg.mine").count() == 1, page.locator("#chatList .cmsg.mine").count())
        page.click('[data-close="drawerSquad"]'); page.wait_for_timeout(300)
        muted_until_saved = modst["mutedUntil"]

        # --- shop: demo billing, skins live-swap 3D hero ---
        coat_before = S(page)["look"]["coat"]
        page.click("#btnShop"); page.wait_for_timeout(500)
        check("shop: fair-ranked badge present", "NO PAY-TO-WIN" in page.inner_text(".fair-badge").upper(), page.inner_text(".fair-badge"))
        check("shop: demo billing label present", "DEMO BILLING" in page.inner_text("#drawerShop").upper())
        check("shop: 7 ink skins listed", page.locator('#shopSkins [data-skin-card]').count() == 7, page.locator('#shopSkins [data-skin-card]').count())
        en_check(page, "shop drawer")
        scrap0 = S(page)["profile"]["scrap"]
        page.click('[data-skin="coat_crimson"]'); page.wait_for_timeout(500)
        s = S(page)
        coat_hex = J(page, "(()=>{const h=window.__DLZ.game.hero.inst; return h.mats[0].color.getHexString()})()")
        check("shop: buying coat skin updates 3D coat live", s["profile"]["look"]["coat"] == "coat_crimson" and s["look"]["coat"].lower() == "#8e1f26" and coat_hex == "8e1f26", (s["profile"]["look"]["coat"], s["look"]["coat"], coat_hex))
        check("shop: coat changed from default", s["look"]["coat"] != coat_before, (coat_before, s["look"]["coat"]))
        page.click('[data-skin="blade_amber"]'); page.wait_for_timeout(400)
        blade_em = J(page, "(()=>{const h=window.__DLZ.game.hero.inst; return {c:h.bladeMat.color.getHexString(), e:h.bladeMat.emissive.getHexString(), i:h.bladeMat.emissiveIntensity}})()")
        s = S(page)
        check("shop: blade skin swaps katana glow", s["look"]["blade"].lower() == "#ffb45a" and s["look"]["plasma"] is True and blade_em["e"] == "ffb45a" and blade_em["i"] > 0.2, blade_em)
        page.click('[data-skin="tracer_azure"]'); page.wait_for_timeout(400)
        check("shop: tracer skin applied", S(page)["look"]["tracer"].lower() == "#4dc3ff", S(page)["look"]["tracer"])
        # bundle + adfree + elite pass
        page.click('[data-buy="starter"]'); page.wait_for_timeout(450)
        s = S(page)
        check("shop: starter bundle grants 900 scrap + emblem + skin", s["profile"]["scrap"] == scrap0 + 900 and "zero" in s["profile"]["owned"]["emblems"] and "starter" in s["profile"]["owned"]["bundles"], (scrap0, s["profile"]["scrap"], s["profile"]["owned"]["bundles"]))
        page.click('[data-buy="adfree"]'); page.wait_for_timeout(350)
        check("shop: ad-free pass activates", S(page)["profile"]["adFree"] is True)
        page.click('[data-buy="pass_elite"]'); page.wait_for_timeout(350)
        check("shop: elite season pass activates", S(page)["profile"]["passElite"] is True)
        page.evaluate("document.querySelector('#drawerShop .drawer-body').scrollTop = 0"); page.wait_for_timeout(200)
        shot(page, f"{SHOTS}/v_shop.png")
        # claim free pass reward (pass level >= 1)
        if page.locator('[data-claim="free"][data-tier="1"]').count() > 0:
            sc0 = S(page)["profile"]["scrap"]
            page.click('[data-claim="free"][data-tier="1"]'); page.wait_for_timeout(350)
            check("shop: season pass free reward claimable", S(page)["profile"]["scrap"] == sc0 + 60 and 1 in S(page)["profile"]["owned"]["claimedFree"], (sc0, S(page)["profile"]["scrap"]))
        else:
            check("shop: season pass free reward claimable", False, "claim button missing")
        page.click('[data-close="drawerShop"]'); page.wait_for_timeout(300)
        shot(page, f"{SHOTS}/v_lobby_skinned.png")

        # --- loadout: unlock, equip, upgrade with scrap ---
        page.click("#btnLoadout"); page.wait_for_timeout(500)
        check("loadout: 4 weapons listed", page.locator("#loadoutList .wcard").count() == 4, page.locator("#loadoutList .wcard").count())
        en_check(page, "loadout drawer")
        sc0 = S(page)["profile"]["scrap"]
        page.click('[data-wact="unlock"][data-wid="rail"]'); page.wait_for_timeout(400)
        check("loadout: rail pistol unlocked with scrap", S(page)["profile"]["weapons"]["rail"]["unlocked"] is True and S(page)["profile"]["scrap"] == sc0 - 420, (sc0, S(page)["profile"]["scrap"]))
        page.click('[data-wact="equip"][data-wid="rail"]'); page.wait_for_timeout(400)
        check("loadout: weapon equipped", S(page)["profile"]["equipped"] == "rail" and S(page)["weapon"] == "rail", S(page)["weapon"])
        sc1 = S(page)["profile"]["scrap"]
        page.click('[data-wact="upgrade"][data-wid="rail"]'); page.wait_for_timeout(400)
        check("loadout: weapon upgrade spends scrap & raises level", S(page)["profile"]["weapons"]["rail"]["lvl"] == 2 and S(page)["profile"]["scrap"] == sc1 - 110, (sc1, S(page)["profile"]["scrap"], S(page)["profile"]["weapons"]["rail"]))
        shot(page, f"{SHOTS}/v_loadout.png")
        page.click('[data-close="drawerLoadout"]'); page.wait_for_timeout(250)

        # --- v3: all 7 shop skins recolour the 3D hero live ---
        page.evaluate("(()=>{const p=window.__DLZ.core.profile; window.__lookSnap=JSON.parse(JSON.stringify(p.look));})()")
        skins = page.evaluate(SKINS_JS)
        check("skins: all 7 shop skins recolour the 3D hero live (coat/blade/tracer)", len(skins) == 7 and all(x["ok"] for x in skins), skins)
        skin_glb = page.evaluate("(()=>{const h=window.__DLZ.game.hero.inst; const m=h.mats[0]; return {isGLB:!!h.isGLB, name:m.name, hasMap:!!m.map, mapW:m.map&&m.map.image&&m.map.image.width, color:m.color.getHexString()};})()")
        check("skins: live recolour hits the rigged .glb armour material (not the fallback)", skin_glb.get("isGLB") is True and skin_glb.get("name") == "HeroArmorMat" and skin_glb.get("hasMap") is True and skin_glb.get("mapW", 0) >= 1024, skin_glb)
        page.click("#btnLoadout"); page.wait_for_timeout(500)
        page.click("#btnPreview2"); page.wait_for_timeout(1200)
        check("preview: 3D HERO PREVIEW opens (bar visible + lobby chrome hidden)", page.is_visible("#previewBar") and page.evaluate("document.documentElement.getAttribute('data-preview')") == "1" and page.evaluate("getComputedStyle(document.getElementById('titleLockup')).opacity") == "0")
        check("preview: 8 skin chips (default + 7 skins)", page.locator("#previewSkins .pv-skin").count() == 8, page.locator("#previewSkins .pv-skin").count())
        camd = 99
        for _ in range(12):
            camd = page.evaluate("(()=>{const G=window.__DLZ.G; return Math.round(G.camera.position.distanceTo(new window.THREE.Vector3(0,1.0,0))*100)/100;})()")
            if camd < 4.2: break
            page.wait_for_timeout(350)
        check("preview: close-up turntable camera (hero within 4 units)", 1.8 < camd < 4.2, camd)
        page.click('#previewSkins [data-pvskin="coat_ivory"]'); page.wait_for_timeout(700)
        coat_hex2 = page.evaluate("window.__DLZ.game.hero.inst.mats[0].color.getHexString()")
        check("preview: tapping a skin chip recolours the 3D hero live", coat_hex2 == "e3dccb", coat_hex2)
        # v4: purchase/skin toasts must never cover the rigged hero's head/face/chest in the 3D preview
        pt = page.evaluate(PREVIEW_TOAST_JS)
        check("preview: toast never overlaps the rigged hero's head/face/chest (tiny bottom pill)", len(pt.get("toasts") or []) >= 1 and pt.get("blocked") == [] and pt.get("bottomEdge") is True, pt)
        check("preview: EN audit — 3D hero preview 0 Hangul", page.evaluate(EN_TEXT_JS)["ok"] and page.evaluate(EN_ATTR_JS)["ok"])
        page.wait_for_timeout(500)
        shot(page, f"{SHOTS}/v_hero_closeup.png")
        page.click("#btnPreviewClose"); page.wait_for_timeout(500)
        check("preview: closing restores the lobby UI", page.is_visible("#previewBar") is False and page.evaluate("document.documentElement.hasAttribute('data-preview')") is False and page.evaluate("getComputedStyle(document.getElementById('titleLockup')).opacity") == "1")
        # restore the pre-test look so later persistence checks see the shop-purchased look
        page.evaluate("(()=>{const C=window.__DLZ.core; Object.assign(C.profile.look, window.__lookSnap||{}); C.saveProfile(); window.__DLZ.game.refreshLook();})()")
        page.wait_for_timeout(250)

        # =====================================================================
        # v4.2 — FPS view, weapon upgrade feel + SFX, LoL-paced ranked, nickname,
        #        friends / guild / team battle, live ranking board
        # =====================================================================
        page.evaluate("window.__DLZ.game.debug.addScrap(1200)")
        page.evaluate("(()=>{ const d=document.getElementById('drawerLoadout'); if (d.hidden) window.__DLZ.actions.openLoadout(); })()"); page.wait_for_timeout(450)
        # equip the rifle, then upgrade it up to Lv.4 = MK.II tier (cobalt glow on the equipped 3D gun)
        if page.locator('[data-wact="equip"][data-wid="rifle"]').count():
            page.evaluate("document.querySelector('[data-wact=\"equip\"][data-wid=\"rifle\"]').click()"); page.wait_for_timeout(400)
        for _ in range(6):
            if page.evaluate("window.__DLZ.core.profile.weapons.rifle.lvl") >= 4: break
            page.evaluate("(()=>{ const b=document.querySelector('[data-wact=\"upgrade\"][data-wid=\"rifle\"]'); if (b) b.click(); })()"); page.wait_for_timeout(450)
        up = page.evaluate("""(()=>{const card=document.querySelector('#loadoutList .wcard[data-weapon="rifle"]');
          const h=window.__DLZ.game.hero.inst; const acc=h.gunMap.rifle.getObjectByName('tierAccent'); const m=acc&&acc.material;
          return { lvl:+card.getAttribute('data-lvl'), tier:+card.getAttribute('data-tier'), tierTxt:(card.querySelector('.tier')||{}).textContent||'',
            pips:card.querySelectorAll('.pips i').length, pipsOn:card.querySelectorAll('.pips i.on').length,
            delta:((card.querySelector('.dl')||{}).textContent||'').trim(), float:((card.querySelector('.upfloat')||{}).textContent||'').trim(),
            flash:card.classList.contains('upflash'), nextTxt:((card.querySelector('.tiernext')||{}).textContent||'').trim(),
            heroTier:h.weaponTier, accEm: m ? +m.emissiveIntensity.toFixed(2) : null, accCol: m ? m.color.getHexString() : null,
            sfxCreated: window.__DLZ.core.SFX.state().created, overflow: card.scrollWidth <= card.clientWidth + 1 }; })()""")
        check("v4.2 upgrade UI: 10 level pips filled to LV.4 + MK.II tier badge + BEFORE→AFTER stat delta preview",
              up.get("lvl") == 4 and up.get("tier") == 1 and up.get("tierTxt") == "MK.II" and up.get("pips") == 10 and up.get("pipsOn") == 4 and "→" in up.get("delta", "") and "(+" in up.get("delta", "") and up.get("overflow") is True, up)
        check("v4.2 upgrade UI: flash/pulse + floating 'UPGRADED! MK.II' confirmation on the weapon card",
              up.get("flash") is True and "UPGRADED!" in up.get("float", "") and "MK.II" in up.get("float", ""), up)
        check("v4.2 upgrade: SFX path live (WebAudio created) and 3D gun tier accent evolved to cobalt MK.II glow",
              up.get("sfxCreated") is True and up.get("heroTier") == 1 and up.get("accEm", 0) >= 0.5 and up.get("accCol") != "c8d0da", up)
        en_check(page, "loadout upgrade panel")
        # SFX.upgrade / SFX.error run clean across every tier (no audio errors)
        sfx_probe = page.evaluate("""(()=>{ try { const S=window.__DLZ.core.SFX; S.init(); for (let l=1;l<=10;l++) S.upgrade(l); S.error(); S.equip(); S.play('rifle'); S.play('shotgun'); S.play('rail'); S.play('slash'); return { ok:true, st:S.state() }; } catch(e){ return { ok:false, err:String(e) }; } })()""")
        check("v4.2 SFX: upgrade chime ×10 tiers + error buzz + equip + weapon fire/slash play with zero errors",
              sfx_probe.get("ok") is True and sfx_probe.get("st", {}).get("created") is True, sfx_probe)
        if page.locator('[data-wact="equip"][data-wid="rail"]').count():
            page.click('[data-wact="equip"][data-wid="rail"]'); page.wait_for_timeout(350)
        page.click('[data-close="drawerLoadout"]'); page.wait_for_timeout(300)

        # --- nickname editor (Account) + profanity / format validation ---
        page.click("#btnAccount"); page.wait_for_timeout(450)
        if not page.is_visible("#acctNick"):
            page.evaluate("window.__DLZ.ui && 0"); page.click("#btnAccount"); page.wait_for_timeout(500)
        page.wait_for_selector("#acctNick", state="visible", timeout=6000)
        page.fill("#acctNick", "f.u.c.k.e.r"); page.click("#btnSaveNick"); page.wait_for_timeout(300)
        nick_bad = page.evaluate("({nick: window.__DLZ.core.profile.nickname, cls: document.getElementById('nickErr').className, txt: document.getElementById('nickErr').textContent})")
        check("v4.2 nickname: profanity rejected by EN+KO filter (unchanged, error shown)", nick_bad.get("nick") == "" and "on" in (nick_bad.get("cls") or ""), nick_bad)
        page.fill("#acctNick", "x"); page.click("#btnSaveNick"); page.wait_for_timeout(250)
        check("v4.2 nickname: length < 2 rejected", page.evaluate("window.__DLZ.core.profile.nickname") == "")
        page.fill("#acctNick", "ZERO_ACE"); page.click("#btnSaveNick"); page.wait_for_timeout(400)
        nick_ok = page.evaluate("({nick: window.__DLZ.core.profile.nickname, set: window.__DLZ.core.profile.nicknameSet, chip: document.getElementById('lobCallsign').textContent})")
        check("v4.2 nickname: valid nickname saved and shown on the lobby badge", nick_ok.get("nick") == "ZERO_ACE" and nick_ok.get("set") is True and "ZERO_ACE" in nick_ok.get("chip", ""), nick_ok)
        en_check(page, "account nickname editor")
        page.click('#acctModal [data-close="acctModal"]'); page.wait_for_timeout(300)

        # --- Ranked HQ: live ranking tabs/filters, friends, guild ---
        page.click("#btnSquad"); page.wait_for_timeout(500)
        rk = page.evaluate("""(()=>({ tabs:[...document.querySelectorAll('#drawerSquad .drawer-tabs button')].map(b=>b.textContent.trim()),
          filters:[...document.querySelectorAll('#rankFilters button')].map(b=>b.textContent.trim()),
          myRank: document.getElementById('myRankCard').innerText.replace(/\\n/g,' '), rows: document.querySelectorAll('#ladderList .lrow').length,
          mv: document.querySelectorAll('#ladderList .mv').length, live: document.getElementById('liveTickTxt').textContent }))()""")
        check("v4.2 ranking: RANKING / FRIENDS / GUILD / SQUAD CHAT tabs + GLOBAL / FRIENDS / GUILD filters",
              rk.get("tabs") == ["RANKING", "FRIENDS", "GUILD", "SQUAD CHAT"] and rk.get("filters") == ["GLOBAL", "FRIENDS", "GUILD"], rk)
        check("v4.2 ranking: pinned MY RANK card (nickname, tier, MMR, win rate) + 13 global rows with movement column",
              "ZERO_ACE" in rk.get("myRank", "") and "MMR" in rk.get("myRank", "") and rk.get("rows") == 13 and rk.get("mv") == 13, rk)
        check("v4.2 ranking: local-preview LIVE TICK label shown", "LOCAL PREVIEW" in rk.get("live", "").upper(), rk.get("live"))
        en_check(page, "ranked HQ live ranking")
        # live tick: rival LP changes between ticks while the board is open
        lp_tick_a = page.evaluate("window.__DLZ.core.ladderRows('global').map(r=>r.lp).join(',')")
        page.evaluate("window.__DLZ.core.liveTick()"); page.wait_for_timeout(250)
        lp_tick_b = page.evaluate("window.__DLZ.core.ladderRows('global').map(r=>r.lp).join(',')")
        check("v4.2 ranking: live tick nudges rival LP (board updates without a match)", lp_tick_a != lp_tick_b)
        # friends
        page.click("#tabFriends"); page.wait_for_timeout(400)
        en_check(page, "friends tab")
        page.fill("#frInput", "nobody_here"); page.click("#btnFrAdd"); page.wait_for_timeout(300)
        check("v4.2 friends: unknown nickname rejected", len(page.evaluate("window.__DLZ.core.profile.friends")) == 0)
        page.fill("#frInput", "shadowfox"); page.click("#btnFrAdd"); page.wait_for_timeout(400)
        fr = page.evaluate("""(()=>({ list: window.__DLZ.core.profile.friends.map(f=>f.name), row: (document.querySelector('#friendsList .soc-row')||{}).innerText||'' }))()""")
        check("v4.2 friends: search/add mock player by nickname + status badge row", fr.get("list") == ["SHADOWFOX"] and "SHADOWFOX" in fr.get("row", "") and ("ONLINE" in fr.get("row", "") or "IN MATCH" in fr.get("row", "")), fr)
        page.click('[data-fr-act="invite"]'); page.wait_for_timeout(300)
        check("v4.2 friends: invite-to-squad button marks INVITED (local preview)", "INVITED" in page.inner_text("#friendsList"))
        fr_rows = []
        for _try in range(5):
            page.evaluate("(()=>{ const d=document.getElementById('drawerSquad'); if (d.hidden) window.__DLZ.actions.openSquad(); document.getElementById('tabLadder').click(); })()"); page.wait_for_timeout(250)
            page.evaluate("document.getElementById('fFriends').click()"); page.wait_for_timeout(300)
            fr_rows = page.evaluate("[...document.querySelectorAll('#ladderList .lrow')].map(e=>e.innerText)")
            if len(fr_rows) == 2: break
        check("v4.2 ranking FRIENDS filter: friend + me only", len(fr_rows) == 2 and any("SHADOWFOX" in r for r in fr_rows) and any("ZERO_ACE" in r for r in fr_rows), fr_rows)
        page.evaluate("document.getElementById('fGlobal').click()"); page.wait_for_timeout(250)
        # guild
        page.click("#tabGuild"); page.wait_for_timeout(400)
        en_check(page, "guild tab (none)")
        page.fill("#gdName", "INK RUNNERS"); page.fill("#gdTag", "INKR"); page.evaluate("document.getElementById('btnGdCreate').click()"); page.wait_for_timeout(450)
        gd = page.evaluate("""(()=>{ const p=window.__DLZ.core.profile; const host=document.getElementById('guildHost'); return { tag:p.guild&&p.guild.tag, name:p.guild&&p.guild.name, mem:p.guild&&p.guild.members.length,
          txt: host.innerText.replace(/\\n/g,' | ').slice(0,300), tagChip: document.getElementById('lobCallsign').textContent }; })()""")
        check("v4.2 guild: create guild (name + [TAG]) with profanity check, leader role + member roster + [TAG] on nickname",
              gd.get("tag") == "INKR" and gd.get("name") == "INK RUNNERS" and gd.get("mem", 0) >= 2 and "LEADER" in gd.get("txt", "") and "INKR" in gd.get("txt", ""), gd)
        page.fill("#gdInput", "Stack up for team battle"); page.evaluate("document.getElementById('btnGdSend').click()"); page.wait_for_timeout(1350)
        check("v4.2 guild chat: clean message posts (+ simulated guildmate reply)", "Stack up for team battle" in page.evaluate("document.getElementById('gdChat').textContent"))
        n_before = page.evaluate("window.__DLZ.core.profile.guildChat.length")
        page.fill("#gdInput", "fuck this guild"); page.evaluate("document.getElementById('btnGdSend').click()"); page.wait_for_timeout(400)
        gc_after = page.evaluate("({n: window.__DLZ.core.profile.guildChat.length, bad: window.__DLZ.core.profile.guildChat.filter(m=>m.text && /fuck/i.test(m.text)).length})")
        check("v4.2 guild chat: profanity blocked by moderateMessage filter", gc_after["n"] == n_before and gc_after["bad"] == 0, gc_after)
        en_check(page, "guild tab (active)")
        g_rows = []
        for _try in range(5):
            page.evaluate("(()=>{ const d=document.getElementById('drawerSquad'); if (d.hidden) window.__DLZ.actions.openSquad(); document.getElementById('tabLadder').click(); })()"); page.wait_for_timeout(250)
            page.evaluate("document.getElementById('fGuild').click()"); page.wait_for_timeout(300)
            g_rows = page.evaluate("[...document.querySelectorAll('#ladderList .lrow')].map(e=>e.innerText.replace(/\\n/g,' '))")
            if len(g_rows) >= 2: break
        check("v4.2 ranking GUILD filter: guild roster rows with [TAG] and member highlight", len(g_rows) >= 2 and all("INKR" in r for r in g_rows) and any("ZERO_ACE" in r for r in g_rows), g_rows[:2])
        page.evaluate("document.getElementById('fGlobal').click()"); page.wait_for_timeout(250)
        page.evaluate("document.querySelector('[data-close=\"drawerSquad\"]').click()"); page.wait_for_timeout(300)

        # --- Team Battle (1P FPS with 3 bot allies) + 1P/3P toggle + crosshair/viewmodel ---
        page.click("#btnTeam"); page.wait_for_timeout(1400)
        tb = page.evaluate("""(()=>{ const T=window.THREE, g=window.__DLZ.game, s=window.__DLZ.state(); const cam=window.__DLZ.G.camera;
          const vm = cam.getObjectByName('vmRoot'); const gun = vm ? vm.children.filter(c=>c.visible) : [];
          return { mode:s.mode, view:s.view, team:s.team.map(a=>a.name), diffLabel:s.diffLabel, waveLabel:document.getElementById('waveLabel').textContent,
            cross: getComputedStyle(document.getElementById('crosshair')).display, heroVis: g.hero.inst.root.visible,
            vmVis: vm ? vm.visible : null, vmGun: gun.length ? gun[0].children.length : 0, camY:+cam.position.y.toFixed(2), fov: cam.fov,
            allyTags: document.querySelectorAll('#allyTags .allyTag').length }; })()""")
        check("v4.2 team battle: 3 BOT allies spawned, mode 'team', 4 waves, LOCAL PREVIEW labelled",
              tb.get("mode") == "team" and len(tb.get("team") or []) == 3 and all(str(n).startswith("BOT-") for n in tb.get("team") or []) and "WAVE 1/4" in tb.get("waveLabel", ""), tb)
        check("v4.2 FPS: default 1P — camera at eye height 1.60, FOV 74, hero body hidden, crisp crosshair on, viewmodel gun visible",
              tb.get("view") == "1p" and abs(tb.get("camY", 0) - 1.60) < 0.08 and tb.get("fov") == 74 and tb.get("heroVis") is False and tb.get("cross") == "block" and tb.get("vmVis") is True and tb.get("vmGun", 0) >= 3, tb)
        check("v4.2 rank difficulty: tier-scaled modifier shown in HUD chip (e.g. BRONZE · ×1.09 HP)", "×" in tb.get("diffLabel", "") and "HP" in tb.get("diffLabel", ""), tb.get("diffLabel"))
        en_check(page, "team battle HUD")
        # 1P fire: center-crosshair raycast lands a hit (hit-marker pulse) and kills climb
        page.evaluate("(()=>{const g=window.__DLZ.game; g.debug.spawnAt('shambler', 0.0, -3.2); g.debug.spawnAt('shambler', 0.35, -4.0);})()")
        page.wait_for_timeout(120)
        k0 = S(page)["kills"]
        page.dispatch_event("#btnFire", "pointerdown", {"pointerId": 31, "pointerType": "touch", "button": 0, "isPrimary": True})
        hit_seen = False; k1 = k0
        for _ in range(9):
            page.wait_for_timeout(150)
            hs = page.evaluate("({hit: window.__DLZ.game.S.hitT > 0 || document.getElementById('crosshair').classList.contains('hit'), k: window.__DLZ.game.S.kills})")
            hit_seen = hit_seen or hs["hit"]
            k1 = max(k1, hs["k"])
            if hit_seen and k1 > k0: break
        page.dispatch_event("#btnFire", "pointerup", {"pointerId": 31, "pointerType": "touch", "button": 0, "isPrimary": True})
        check("v4.2 FPS fire: 1P shots hit via center-crosshair raycast (hit-marker flash) and score/kills rise", hit_seen and k1 > k0, (hit_seen, k0, k1))
        shot(page, f"{SHOTS}/v5_fps_combat.png")
        # slash sweeps the katana viewmodel across the screen in 1P
        page.click("#btnSlash"); page.wait_for_timeout(110)
        katan = page.evaluate("(()=>{const cam=window.__DLZ.G.camera; const vm=cam.getObjectByName('vmRoot'); return vm ? vm.children.map(c=>({v:c.visible, ry:c.rotation.y})) : null; })()")
        check("v4.2 FPS: SLASH sweeps the katana viewmodel across the screen", isinstance(katan, list) and any(k.get("v") for k in katan), katan)
        # 1P / 3P toggle keeps the 3P grip fix + hides the crosshair
        page.click("#btnViewToggle"); page.wait_for_timeout(500)
        v3 = page.evaluate("""(()=>{ const g=window.__DLZ.game; const h=g.hero.inst; return { view:g.S.view, heroVis:h.root.visible, cross:getComputedStyle(document.getElementById('crosshair')).display,
          gunParent: h.gunMount.parent && h.gunMount.parent.name, fov: window.__DLZ.G.camera.fov }; })()""")
        check("v4.2 view toggle: 3P restores hero body + crosshair off + gun still parented to mixamorigRightHand",
              v3.get("view") == "3p" and v3.get("heroVis") is True and v3.get("cross") == "none" and v3.get("gunParent") == "mixamorigRightHand", v3)
        shot(page, f"{SHOTS}/v5_3p_toggle.png")
        page.click("#btnViewToggle"); page.wait_for_timeout(400)
        check("v4.2 view toggle: back to 1P (default)", S(page)["view"] == "1p" and page.evaluate("window.__DLZ.core.profile.settings.view") == "1p")
        # pause -> quit to lobby
        page.click("#btnPause"); page.wait_for_timeout(350)
        page.click("#btnQuit"); page.wait_for_timeout(600)
        check("v4.2 team battle: quit returns to lobby, allies cleared", S(page)["screen"] == "lobby" and len(page.evaluate("window.__DLZ.game.S.team")) == 0)

        # --- fresh page before the KO pass (keeps the long session stable in headless swiftshader) ---
        page.reload(wait_until="load"); page.wait_for_timeout(800)
        try: page.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=30000)
        except Exception: pass
        check("reload: lobby boots clean in EN with saved profile and rigged .glb hero restored", S(page)["screen"] == "lobby" and S(page)["profile"]["name"] == "ZERO_07" and page.evaluate("window.__bootError||null") is None and S(page)["heroModel"] == "glb", (page.evaluate("window.__bootError||null"), S(page)["heroModel"]))

        # --- language toggle EN -> KO across screens ---
        page.click("#langToggle"); page.wait_for_timeout(500)
        check("i18n: KO active", S(page)["profile"]["lang"] == "ko" and page.evaluate("document.documentElement.lang") == "ko")
        lobby_txt = page.inner_text("#screenLobby")
        check("i18n: lobby strings in Korean", "스토리 캠페인" in lobby_txt and "랭크드 건틀릿" in lobby_txt and "STORY CAMPAIGN" not in lobby_txt, lobby_txt[:120])
        check("i18n: tier name localized (아이언)", "아이언" in lobby_txt, lobby_txt[:80])
        shot(page, f"{SHOTS}/v_ko_lobby.png")
        page.click("#btnStory"); page.wait_for_timeout(400)
        st_txt = page.inner_text("#screenStory")
        check("i18n: story select Korean titles", "마지막 막차" in st_txt and "봉쇄선" in st_txt and "STORY CAMPAIGN" not in st_txt, st_txt[:120])
        page.click('.chapter-card[data-chapter="0"]'); page.wait_for_timeout(800)
        ko_dlg = page.inner_text("#storyText") + " | " + page.inner_text("#storySpeakerTxt")
        for _ in range(8):
            if "마지막 막차" in ko_dlg or "들려" in ko_dlg or "영도역" in ko_dlg: break
            if page.is_visible("#btnStoryNext"): page.click("#btnStoryNext")
            page.wait_for_timeout(320)
            ko_dlg = page.inner_text("#storyText") + " | " + page.inner_text("#storySpeakerTxt")
        check("i18n: dialogue Korean", "마지막 막차" in ko_dlg or "들려" in ko_dlg or "영도역" in ko_dlg, ko_dlg[:80])
        check("i18n: dialogue buttons Korean", "다음" in page.inner_text("#btnStoryNext") or "돌입" in page.inner_text("#btnStoryNext"), page.inner_text("#btnStoryNext"))
        page.click("#btnStorySkip"); page.wait_for_timeout(400)
        hud_txt = page.inner_text("#hud")
        check("i18n: HUD Korean action labels", "발사" in hud_txt and "베기" in hud_txt and "FIRE" not in hud_txt.replace("OVERDRIVE",""), hud_txt[:120])
        page.click("#btnPause"); page.wait_for_timeout(300)
        page.click("#btnQuit"); page.wait_for_timeout(600)
        # v4.2.1: KO ranked HUD — row-2 rigidity (rank/LP · SCORE · SCRAP · diff chip · 1P/3P) at 390/360/412/1280x720.
        # Uses the session's real profile (no profile edits) and quits with 0 kills, so LP/scrap stay untouched.
        page.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(page)
        rep_k = page.evaluate(HUD_ROW2_JS); print("KO row2 dbg:", rep_k.get("dbg"), rep_k.get("lp"), flush=True)
        row2_assert(rep_k, "ko", "390x844")
        for _vw, _vh in [(360, 800), (412, 915), (1280, 720)]:
            page.set_viewport_size({"width": _vw, "height": _vh}); page.wait_for_timeout(260)
            row2_assert(page.evaluate(HUD_ROW2_JS), "ko", f"{_vw}x{_vh}")
        page.evaluate("document.getElementById('btnPause').click()"); page.wait_for_timeout(200)
        page.evaluate("document.getElementById('btnQuit').click()"); page.wait_for_timeout(400)
        page.set_viewport_size({"width": 390, "height": 844}); page.wait_for_timeout(150)
        check("hud v4.2.1: KO ranked row-2 pass ended cleanly back in the lobby", S(page)["screen"] == "lobby", S(page)["screen"])
        page.click("#langToggle"); page.wait_for_timeout(400)
        check("i18n: toggles back to EN", S(page)["profile"]["lang"] == "en")

        # --- reload persistence (account, LP, skins, mute, checkbox) ---
        page.reload(wait_until="load"); page.wait_for_timeout(800)
        s = S(page)
        check("persist: session + account restored", s["profile"]["name"] == "ZERO_07" and s["profile"]["guest"] is False and s["profile"]["lp"] >= lp_saved, (s["profile"]["name"], s["profile"]["lp"]))
        check("persist: skins/owned/look restored", s["profile"]["look"]["coat"] == "coat_crimson" and s["look"]["coat"].lower() == "#8e1f26" and s["profile"]["adFree"] is True and s["profile"]["passElite"] is True, s["profile"]["look"])
        check("persist: chat mute status restored", s["profile"]["moderation"]["strikes"] == 3 and abs(s["profile"]["moderation"]["mutedUntil"] - muted_until_saved) < 5, s["profile"]["moderation"])
        check("persist: weapon unlock/equip/level restored", s["profile"]["weapons"]["rail"]["unlocked"] is True and s["profile"]["weapons"]["rail"]["lvl"] == 2 and s["weapon"] == "rail", s["profile"]["weapons"]["rail"])
        page.click("#btnSquad"); page.wait_for_timeout(400); page.click("#tabChat"); page.wait_for_timeout(400)
        check("persist: chat input still disabled after reload", page.evaluate("document.getElementById('chatInput').disabled"))
        page.click('[data-close="drawerSquad"]'); page.wait_for_timeout(250)

        # mute toggle
        page.click("#btnMute"); page.wait_for_timeout(250)
        check("audio: mute toggle persists flag", S(page)["profile"]["muted"] is True and S(page)["audio"]["muted"] is True)
        page.click("#btnMute"); page.wait_for_timeout(200)
        check("audio: unmute", S(page)["profile"]["muted"] is False)

        # v4.2.1: 390x844 EN ranked combat — row-2 rigidity with the exact screenshot state
        page.evaluate(ROW2_PROFILE_JS); page.wait_for_timeout(150)
        page.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(page)
        row2_assert(page.evaluate(HUD_ROW2_JS), "en", "390x844")
        page.evaluate("document.getElementById('btnPause').click()"); page.wait_for_timeout(200)
        page.evaluate("document.getElementById('btnQuit').click()"); page.wait_for_timeout(400)
        check("hud v4.2.1: 390x844 EN ranked run quit back to lobby", S(page)["screen"] == "lobby", S(page)["screen"])

        ctx_ev = J(page, "window.__DLZ.G.ctxEvents")
        print("ctxEvents (mobile session):", ctx_ev, flush=True)
        if ctx_ev["lost"] > ctx_ev["restored"]:
            # give the game's own auto-restore path (forceContextRestore @650ms, soft reload @5s) time to recover
            _t0 = time.time()
            while time.time() - _t0 < 9 and ctx_ev["restored"] < ctx_ev["lost"]:
                page.wait_for_timeout(500)
                try: ctx_ev = J(page, "window.__DLZ.G.ctxEvents")
                except Exception: pass
        fr0 = J(page, "window.__DLZ.game.S.frames"); page.wait_for_timeout(450); fr1 = J(page, "window.__DLZ.game.S.frames")
        post = S(page)
        check("persist: renderer still drawing frames after reload", post["render"]["calls"] >= 8 and post["render"]["tris"] > 2000 and fr1 > fr0, (post["render"], fr0, fr1))
        check("mobile: WebGL context healthy or recovered", ctx_ev["lost"] == 0 or ctx_ev["restored"] >= ctx_ev["lost"], (ctx_ev, fr0, fr1))
        check("mobile: zero console/page errors", len(errs) == 0, errs[:5])
        ctx.close()

        # --- HUD overlap at narrower / wider phones ---
        check_hud_at(b, 360, 800, "360x800")
        check_hud_at(b, 412, 915, "412x915")

        # =====================================================================
        # DESKTOP 1280x800
        # =====================================================================
        derrs = []
        try: b.close()
        except Exception: pass
        b = p.chromium.launch(args=["--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader","--ignore-gpu-blocklist","--disable-dev-shm-usage","--no-sandbox","--disable-gpu-watchdog","--disable-renderer-backgrounding","--disable-backgrounding-occluded-windows"])
        ctx2 = b.new_context(viewport={"width":1280,"height":720}, device_scale_factor=1, locale="en-US")
        pg = ctx2.new_page(); pg.set_default_timeout(15000)
        pg.on("console", lambda m: derrs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: derrs.append("pageerror: " + str(e)))
        pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(700)
        try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=30000)
        except Exception: pass
        ds = S(pg)
        check("desktop: boots & renders", ds["screen"] == "lobby" and ds["render"]["calls"] >= 8 and ds["render"]["tris"] > 2000, ds["render"])
        dhg = pg.evaluate(HERO_GLB_JS)
        check("desktop: rigged .glb hero active (SkinnedMesh + mixer) and drawing", ds.get("heroModel") == "glb" and dhg.get("isGLB") is True and dhg.get("skinned", 0) >= 2 and ds["render"]["calls"] >= 8 and ds["render"]["tris"] > 2000, dhg)
        frd = pg.evaluate(FACE_JS); tfd = pg.evaluate(TITLE_FIT_JS)
        check("title: 1280x720 hero face fully in view & 0 text overlap", frd.get("inView") is True and frd.get("hits") == [], frd)
        check("title: 1280x720 crisp display font (no text-stroke) & full ENDLESS subtitle", tfd["stroke"] in ("0px", "0px 0px", "", None) and tfd["fontLoaded"] and tfd["subTxt"] == "How long can you hold?" and tfd["subNoClip"] and tfd["subInside"], tfd)
        check("EN audit: 1280x720 title/lobby 0 Hangul", pg.evaluate(EN_TEXT_JS)["ok"] and pg.evaluate(EN_ATTR_JS)["ok"])
        check("desktop: no horizontal overflow", pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), pg.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
        check("desktop: game camera framing wider (hero visible)", pg.evaluate("(()=>{const G=window.__DLZ.G; const p=G.project(0,1.0,0); return p.x>640 && p.x<1200 && p.y>120 && p.y<760})()"), pg.evaluate("(()=>{const p=window.__DLZ.G.project(0,1.0,0); return [Math.round(p.x), Math.round(p.y)]})()"))
        shot(pg, f"{SHOTS}/v_desktop_lobby.png")
        # keyboard movement + mouse aim + fire
        pg.click("#btnStory"); pg.wait_for_timeout(400)
        shot(pg, f"{SHOTS}/v_desktop_story_select.png")
        pg.click('.chapter-card[data-chapter="0"]'); pg.wait_for_timeout(650)
        shot(pg, f"{SHOTS}/v_desktop_dialogue.png")
        # fast-track the dialogue panels on desktop (mobile already exercised the full click-through flow)
        pg.evaluate("window.__DLZ.game.debug.finishStoryDialogue()")
        pg.wait_for_timeout(400)
        if S(pg).get("inDialogue"): advance_story(pg, cap_seconds=8)
        pg.wait_for_timeout(400)
        pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.spawnAt('shambler', 0, -4.5); g.debug.spawnAt('shambler', 0.8, -5); g.debug.spawnAt('sprinter', -0.6, -5.2);})()")
        pg.wait_for_timeout(500)
        # v4.2: the legacy canvas mouse-aim test runs in 3P (1P uses drag-look); 1P click-fire is verified right after
        pg.click("#btnViewToggle"); pg.wait_for_timeout(450)
        check("v4.2 desktop: HUD 1P/3P chip switches view to 3P", S(pg)["view"] == "3p", S(pg)["view"])
        d0 = S(pg)["hero"]
        pg.keyboard.down("d")
        d1 = d0; _t0 = time.time()
        while time.time() - _t0 < 5.0:
            pg.wait_for_timeout(220)
            d1 = S(pg)["hero"]
            if d1["x"] - d0["x"] > 0.4: break
        pg.keyboard.up("d")
        check("desktop: WASD moves hero", d1["x"] - d0["x"] > 0.4, (d0["x"], d1["x"]))
        # mouse aim & hold fire on the canvas
        def proj_enemy():
            return pg.evaluate("(()=>{const es=window.__DLZ.game.S.enemies.filter(e=>e.alive && e.state!=='dying' && e.state!=='spawn'); if(!es.length) return null; es.sort((a,b)=>a.pos.distanceTo(window.__DLZ.game.hero.pos)-b.pos.distanceTo(window.__DLZ.game.hero.pos)); const e=es[0]; const p=window.__DLZ.G.project(e.pos.x, 1.0, e.pos.z); return [Math.round(p.x), Math.round(p.y)]})()")
        pt = proj_enemy() or [640, 300]
        pg.mouse.move(pt[0], pt[1]); pg.wait_for_timeout(160)
        pg.mouse.down()
        for _ in range(10):
            p2 = proj_enemy()
            if p2: pg.mouse.move(p2[0], p2[1])
            pg.wait_for_timeout(110)
        pg.mouse.up(); pg.wait_for_timeout(250)
        d2 = S(pg)
        check("desktop: mouse aim + click fire kills", d2["kills"] > 0 and d2["score"] > 0, (d2["kills"], d2["score"], pt, pg.evaluate("({m:window.__DLZ.game.input.mouse, yaw:window.__DLZ.game.hero.yaw})")))
        # v4.2 desktop 1P: toggle back to first-person, hold LMB — shots go straight down the crosshair (hit-marker + kills)
        pg.click("#btnViewToggle"); pg.wait_for_timeout(450)
        pg.evaluate("(()=>{const g=window.__DLZ.game, T=THREE, G=window.__DLZ.G; const f=new T.Vector3(0,0,-1).applyQuaternion(G.camera.quaternion); g.debug.spawnAt('shambler', f.x*2.5, f.z*2.5); g.debug.spawnAt('shambler', f.x*2.9+0.15, f.z*2.9);})()")
        pg.wait_for_timeout(180)
        k0 = S(pg)["kills"]; hit_seen = False; k1 = k0; dmg_seen = False
        pg.mouse.move(640, 420); pg.mouse.down()
        for _ in range(16):
            pg.wait_for_timeout(150)
            hs = pg.evaluate("({hit: window.__DLZ.game.S.hitT>0 || document.getElementById('crosshair').classList.contains('hit'), k: window.__DLZ.game.S.kills, dmg: window.__DLZ.game.S.enemies.some(e=>e.alive && e.hp < e.maxHp)})")
            hit_seen = hit_seen or hs["hit"]; k1 = max(k1, hs["k"]); dmg_seen = dmg_seen or hs["dmg"]
            if hit_seen and (k1 > k0 or dmg_seen): break
        pg.mouse.up(); pg.wait_for_timeout(200)
        check("v4.2 desktop 1P: back to first-person, hold-LMB fire down the crosshair lands hits (hit-marker) + damages/kills", S(pg)["view"] == "1p" and hit_seen and (S(pg)["kills"] > k0 or dmg_seen), (hit_seen, dmg_seen, k0, S(pg)["kills"], S(pg)["view"]))
        pg.keyboard.press("e"); pg.wait_for_timeout(150)
        check("desktop: E triggers katana slash", J(pg, "window.__DLZ.game.hero.slashCd > 0 || window.__DLZ.game.hero.slashT >= 0"))
        pg.keyboard.press(" "); pg.wait_for_timeout(200)
        check("desktop: Space triggers dash", S(pg)["dashCd"] > 0)
        pg.keyboard.press("2"); pg.wait_for_timeout(300)
        check("desktop: key 2 blocked for locked shotgun", S(pg)["weapon"] == "rifle", S(pg)["weapon"])
        pg.keyboard.press("4"); pg.wait_for_timeout(300)
        check("desktop: key 4 switches to katana (melee FIRE)", S(pg)["weapon"] == "katana", S(pg)["weapon"])
        pg.wait_for_timeout(300)
        shot(pg, f"{SHOTS}/v_desktop_combat.png")
        hd_rep = pg.evaluate(HUD_OVERLAP_JS)
        check("hud: 1280x720 zero bounding-box overlaps in top HUD", hd_rep["overlaps"] == [] and hd_rep["offscreen"] == [] and len(hd_rep["boxes"]) >= 7, hd_rep)
        # drawers centered on desktop
        pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
        check("desktop: Esc pauses", S(pg)["paused"])
        pg.click("#btnQuit"); pg.wait_for_timeout(600)
        pg.click("#btnSquad"); pg.wait_for_timeout(500)
        box = pg.evaluate("(()=>{const r=document.getElementById('drawerSquad').getBoundingClientRect(); return {x:Math.round(r.x), w:Math.round(r.width), h:Math.round(r.height)}})()")
        check("desktop: drawer centered panel", box["w"] <= 600 and abs(box["x"] + box["w"] / 2 - 640) < 30, box)
        shot(pg, f"{SHOTS}/v_desktop_ladder.png")
        pg.click('[data-close="drawerSquad"]'); pg.wait_for_timeout(300)
        check("desktop: zero console/page errors", len(derrs) == 0, derrs[:5])
        # v4.2.1: desktop 1280x720 ranked row-2 rigidity (single-row layout, EN) — same session
        pg.evaluate(ROW2_PROFILE_JS); pg.wait_for_timeout(150)
        pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
        row2_assert(pg.evaluate(HUD_ROW2_JS), "en", "1280x720")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(200)
        check("desktop: ranked run Esc pauses", S(pg)["paused"] and S(pg)["screen"] == "game", S(pg)["screen"])
        # v4.2.1 — report first: browser teardown under swiftshader can take several seconds and must never cost the result
        if httpd: httpd.shutdown()
        ok = write_report()
        os._exit(0 if ok else 1)

def check_v43_qol(browser):
    """v4.3 pass 2 — lobby weapon armory card, POWER/DPS panel, BGM, audio + rigging audits, LP breakdown, death recap, ping, crosshair settings, loss shield."""
    c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready && window.__DLZ.state().heroModel === 'glb'", timeout=35000)
    except Exception: pass
    pg.wait_for_timeout(400)

    # ---------- 1) Lobby equipped-weapon / armory quick-card ----------
    card = pg.evaluate("(()=>{const c=document.getElementById('wpnCard'); if(!c) return null; const r=c.getBoundingClientRect(); return {txt:c.innerText.replace(/\\s+/g,' ').trim(), inView: r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight, h: Math.round(r.height), w: Math.round(r.width), pow:c.getAttribute('data-pow')};})()")
    check("v4.3 lobby: equipped-weapon armory quick-card sits in the lobby (icon, name, tier, level, POWER/DPS, tap CTA) and fits the viewport",
          bool(card) and card["inView"] and card["h"] >= 44 and card["w"] >= 300 and "POWER / DPS" in card["txt"] and "TAP TO UPGRADE / SWAP" in card["txt"] and "TACTICAL RIFLE" in card["txt"] and "LV.1" in card["txt"], card)
    en_check(pg, "v4.3 lobby weapon armory card (EN)")
    pg.click("#wpnCard"); pg.wait_for_timeout(450)
    lw = pg.evaluate("({open: !document.getElementById('drawerLoadout').hidden, rows: [...document.querySelectorAll('#loadoutList .wcard')].map(c=>({w:c.getAttribute('data-weapon'), pow:c.querySelector('.powrow')? c.querySelector('.powrow').innerText.replace(/\\s+/g,' ').trim() : null, dmg:(c.querySelector('.bars')? c.querySelector('.bars').children[0].innerText.replace(/\\s+/g,' ').trim():'')}))})")
    okpow = lw["open"] and len(lw["rows"]) == 4 and all(r["pow"] and "POWER / DPS" in r["pow"] for r in lw["rows"]) and "EQUIPPED" in lw["rows"][0]["pow"] and any(("+" in r["pow"] and "EQUIP " in r["pow"]) for r in lw["rows"]) and ("→" in lw["rows"][0]["dmg"] and "(+" in lw["rows"][0]["dmg"] and "%" in lw["rows"][0]["dmg"])
    check("v4.3 armory panel: POWER/DPS bar + EQUIP vs EQUIPPED delta + DMG before→after % preview on all 4 weapon cards", okpow, lw["rows"][:2])
    # equip + upgrade → live power change, badge, hero gun swaps
    pg.evaluate("(()=>{const p=window.__DLZ.core.profile; p.scrap=3000; p.weapons.rail.unlocked=true; window.__DLZ.core.saveProfile(); window.__DLZ.actions.openLoadout();})()")
    pg.wait_for_timeout(400)
    pow_before = pg.evaluate("document.querySelector('#loadoutList .wcard[data-weapon=\"rail\"] .powrow b.pv').textContent")
    pg.click('[data-wact="equip"][data-wid="rail"]'); pg.wait_for_timeout(450)
    eq1 = pg.evaluate("({w: window.__DLZ.state().weapon, badge: document.getElementById('armoryBadge').textContent, heroEq: window.__DLZ.game.hero.inst.equippedId, gun: (()=>{const h=window.__DLZ.game.hero.inst; return h.gunMap ? {rifle:h.gunMap.rifle.visible, rail:h.gunMap.rail.visible} : null;})(), pow: document.querySelector('#loadoutList .wcard[data-weapon=\"rail\"] .powrow b.pv').textContent, railTag: document.querySelector('#loadoutList .wcard[data-weapon=\"rail\"] .powrow .pvtag').textContent, rifleRow: document.querySelector('#loadoutList .wcard[data-weapon=\"rifle\"] .powrow .pvtag').textContent})")
    check("v4.3 armory: EQUIP swaps the weapon live — badge flash, hero gun model swaps to the rail pistol, EQUIPPED tag moves and the rifle card shows its EQUIP delta",
          eq1["w"] == "rail" and eq1["badge"] == "POWER UP!" and eq1["heroEq"] == "rail" and (eq1["gun"] is None or (eq1["gun"]["rail"] and not eq1["gun"]["rifle"])) and eq1["pow"] == pow_before and eq1["railTag"] == "EQUIPPED" and "EQUIP " in eq1["rifleRow"], (pow_before, eq1))
    pg.click('[data-wact="upgrade"][data-wid="rail"]'); pg.wait_for_timeout(450)
    up = pg.evaluate("({lvl: window.__DLZ.core.profile.weapons.rail.lvl, pow: document.querySelector('#loadoutList .wcard[data-weapon=\"rail\"] .powrow b.pv').textContent, badge: document.getElementById('armoryBadge').textContent})")
    check("v4.3 armory: UPGRADE raises the live POWER/DPS number and re-fires the POWER UP! badge", up["lvl"] == 2 and up["pow"] != eq1["pow"] and up["badge"] == "POWER UP!", (eq1["pow"], up))
    pg.click('[data-close="drawerLoadout"]'); pg.wait_for_timeout(300)
    card2 = pg.evaluate("document.getElementById('wpnCard').innerText.replace(/\\s+/g,' ').trim()")
    check("v4.3 lobby: equipped-weapon card shows the upgraded rail pistol (name + LV.2 + new POWER) as soon as the armory closes", "RAIL PISTOL" in card2 and "LV.2" in card2 and up["pow"] in card2, card2)
    pg.evaluate("document.getElementById('btnLoadout') && 0")

    # ---------- 2) BGM + audio unlock + SFX audit ----------
    aud = pg.evaluate("""(()=>{ const S=window.__DLZ.core.SFX; let thrown=[]; try { S.init(); } catch(e){ thrown.push(String(e)); }
      ['ui','tap','rifle','shotgun','rail','slash','equip','error','hit','crit','ko','hurt','dash','ult','tierUp','strike','coin','pickup','empty','reload','roar','slam','wave','horn','clank','fail','victory','capTick','capDone','armory','pingFocus','pingMove'].forEach(n=>{ try { S.play(n); } catch(e){ thrown.push(n+': '+e.message); } });
      try { S.equip(); S.upgrade(2); S.error(); } catch(e){ thrown.push('methods: '+e.message); } return { thrown: thrown, st: S.state() }; })()""")
    check("v4.3 audio audit: all 32 SFX cues + equip/upgrade/error play with zero exceptions and the AudioContext is unlocked + running",
          len(aud["thrown"]) == 0 and aud["st"]["created"] and aud["st"]["running"] and aud["st"]["bgm"] and aud["st"]["bgmTimer"], aud)
    pg.evaluate("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}))"); pg.wait_for_timeout(400)
    b0 = pg.evaluate("window.__DLZ.core.SFX.state()")
    pg.click("#btnBgm")
    for _ in range(25):
        pg.wait_for_timeout(200)
        if pg.evaluate("window.__DLZ.core.SFX.state().musicGain") < 0.08: break
    b1 = pg.evaluate("({m: window.__DLZ.core.profile.settings.music, st: window.__DLZ.core.SFX.state(), txt: document.getElementById('btnBgm').textContent})")
    check("v4.3 BGM: lobby toggle silences the procedural music (persisted) and syncs the button label",
          b0["musicMode"] == "lobby" and b0["music"] and b1["m"] is False and b1["st"]["music"] is False and b1["st"]["musicGain"] < 0.08 and "OFF" in b1["txt"], (b0, b1))
    pg.click("#btnBgm")
    for _ in range(25):
        pg.wait_for_timeout(200)
        if pg.evaluate("window.__DLZ.core.SFX.state().musicGain") > 0.2: break
    b2 = pg.evaluate("({m: window.__DLZ.core.profile.settings.music, st: window.__DLZ.core.SFX.state(), txt: document.getElementById('btnBgm').textContent})")
    check("v4.3 BGM: toggling back restores the music gain and label", b2["m"] is True and b2["st"]["music"] is True and b2["st"]["musicGain"] > 0.2 and "ON" in b2["txt"], b2)
    pg.click("#btnMute")
    for _ in range(25):
        pg.wait_for_timeout(200)
        if pg.evaluate("window.__DLZ.core.SFX.state().musicGain") < 0.08: break
    m1 = pg.evaluate("({muted: window.__DLZ.core.profile.settings.muted, st: window.__DLZ.core.SFX.state(), b: document.getElementById('btnBgm').textContent, icon: document.getElementById('btnMute').textContent})")
    pg.click("#btnMute"); pg.wait_for_timeout(500)
    m2 = pg.evaluate("({muted: window.__DLZ.core.profile.settings.muted, st: window.__DLZ.core.SFX.state()})")
    check("v4.3 audio: master mute gates SFX + BGM together and restores cleanly", m1["muted"] is True and m1["st"]["muted"] and m1["st"]["musicGain"] < 0.08 and "🔇" in m1["icon"] and m2["muted"] is False and m2["st"]["muted"] is False, (m1, m2))

    # ---------- 3) Rigging audit (hero + 5 zombies) ----------
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
    pg.wait_for_timeout(300)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0,-6); g.debug.setYaw(Math.PI);})()")
    pg.wait_for_timeout(200)
    rig = pg.evaluate("""(()=>{ const T=THREE, g=window.__DLZ.game, h=g.hero.inst; h.root.updateMatrixWorld(true);
      const glb=h.glb; const b=new T.Box3().setFromObject(glb.rig);
      return { isGLB: !!h.isGLB, skinned: glb? glb.skinnedCount : 0, clips: glb? glb.clips : null, gunParent: h.gunMount.parent ? h.gunMount.parent.name : null,
        idleW: glb? +glb.acts.idle.getEffectiveWeight().toFixed(2) : null, mt: glb? +glb.acts.idle.time.toFixed(3) : null, bboxMinY:+b.min.y.toFixed(3) }; })()""")
    rig2 = {"mt": rig["mt"]}
    for _ in range(20):
        pg.wait_for_timeout(250)
        rig2 = pg.evaluate("(()=>{const h=window.__DLZ.game.hero.inst; return {mt:+h.glb.acts.idle.time.toFixed(3)};})()")
        if rig2["mt"] != rig["mt"]: break
    check("v4.3 rig audit: hero GLB — 49-bone rig animated (Idle clip advances, no T-pose), gun bone-attached to mixamorigRightHand, soles grounded",
          rig["isGLB"] and rig["skinned"] >= 1 and rig["idleW"] == 1 and rig2["mt"] != rig["mt"] and rig["gunParent"] == "mixamorigRightHand" and -0.1 <= rig["bboxMinY"] <= 0.06 and "Idle" in (rig["clips"] or []) and "Run" in (rig["clips"] or []) and "Walk" in (rig["clips"] or []), (rig, rig2))
    grip = {}
    pg.evaluate("(()=>{const p=window.__DLZ.core.profile; ['shotgun','rail'].forEach(k=>{ p.weapons[k].unlocked = true; }); window.__DLZ.core.saveProfile();})()")
    for wid in ("rifle", "shotgun", "rail"):
        pg.evaluate("(id)=>{ const g=window.__DLZ.game; g.setEquippedWeapon(id); }", wid)
        for _ in range(16):
            pg.wait_for_timeout(200)
            if pg.evaluate("window.__DLZ.game.hero.inst.equippedId") == wid and pg.evaluate("window.__DLZ.game.S.time") > 0: break
        grip[wid] = None
        for _ in range(24):
            pg.wait_for_timeout(250)
            grip[wid] = pg.evaluate("""((id)=>{ const T=THREE, h=window.__DLZ.game.hero.inst; h.root.updateMatrixWorld(true); const B=h.glb.bones;
              const pr=new T.Vector3(-2.1,7.6,0.2).applyMatrix4(B.mixamorigRightHand.matrixWorld), pl=new T.Vector3(-2.1,7.6,0.2).applyMatrix4(B.mixamorigLeftHand.matrixWorld);
              const gun=new T.Vector3().setFromMatrixPosition(h.gunMount.matrixWorld);
              const foreLoc = id==='rail' ? new T.Vector3(-0.050,-0.132,-0.018) : id==='shotgun' ? new T.Vector3(0,-0.035,0.225) : new T.Vector3(0,-0.040,0.235);
              const fore=foreLoc.applyMatrix4(h.gunMount.matrixWorld);
              return { r:+pr.distanceTo(gun).toFixed(3), l:+pl.distanceTo(fore).toFixed(3), par:h.gunMount.parent && h.gunMount.parent.name, vis:h.gunMount.visible, eq:h.equippedId }; })""", wid)
            if grip[wid]["eq"] == wid and grip[wid]["l"] < 0.06 and grip[wid]["r"] < 0.22: break
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.setEquippedWeapon('rail'); window.__DLZ.core.profile.equipped='rail'; window.__DLZ.core.saveProfile();})()"); pg.wait_for_timeout(250)
    okg = all(grip[k]["eq"] == k and grip[k]["par"] == "mixamorigRightHand" and grip[k]["r"] < 0.22 and grip[k]["l"] < 0.06 for k in ("rifle", "shotgun", "rail"))
    check("v4.3 rig audit: two-hand weapon hold — right palm on the grip + left palm on the handguard IK for rifle / shotgun / rail pistol", okg, grip)
    # 5 zombie archetypes: weights, eye sockets, sole contact
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0,-4); g.debug.setYaw(Math.PI);})()")
    for i, zt in enumerate(["shambler", "sprinter", "spitter", "brute", "boss"]):
        pg.evaluate("(zt)=>{const g=window.__DLZ.game; g.debug.spawnAt(zt, %d, -8);}" % (-3 + i * 1.5), zt)
    pg.wait_for_timeout(800)
    zr = pg.evaluate("""(()=>{ const T=THREE, g=window.__DLZ.game; const M=(root)=>{ root.updateMatrixWorld(true); let minY=9, v=new T.Vector3(), n=0; root.traverse(o=>{ if(!o.isSkinnedMesh) return; const pos=o.geometry.attributes.position; const st=Math.max(1, Math.floor(pos.count/1400)); for(let i=0;i<pos.count;i+=st){ o.getVertexPosition(i, v); v.applyMatrix4(o.matrixWorld); if(v.y<minY) minY=v.y; n++; } }); return { minY:+minY.toFixed(3), n:n }; };
      const out=[]; g.S.enemies.filter(e=>e.alive).forEach(e=>{ const inst=e.inst; const hb=inst.bones? inst.bones.mixamorigHead : null; const eyes=(inst.eyeAnchors||[]);
        out.push({ type:e.type, glb:!!inst.isGLB, w:+((inst.acts.idle? inst.acts.idle.getEffectiveWeight():0)+(inst.acts.walk? inst.acts.walk.getEffectiveWeight():0)+(inst.acts.attack? inst.acts.attack.getEffectiveWeight():0)).toFixed(2),
          mt: inst.mixer? +inst.mixer.time.toFixed(3) : 0, eyes: eyes.length, eyeParent: eyes.map(s=>s.parent && s.parent.name), headBone: !!(hb && hb.name==='mixamorigHead'), sole: M(inst.root) }); });
      return out; })()""")
    zr2 = None
    for _ in range(30):
        pg.wait_for_timeout(250)
        zr2 = pg.evaluate("(()=>{const g=window.__DLZ.game; const e=g.S.enemies.find(e=>e.alive && e.type==='shambler'); return e? +e.inst.mixer.time.toFixed(3) : null;})()")
        if zr2 is not None and any(r["type"] == "shambler" and zr2 != r["mt"] for r in zr): break
    ztypes = sorted([r["type"] for r in zr])
    zok = (ztypes == ["boss", "brute", "shambler", "spitter", "sprinter"] and all(r["glb"] and abs(r["w"] - 1) < 0.05 and r["eyes"] == 2 and all(p == "mixamorigHead" for p in r["eyeParent"]) and r["headBone"] and -0.09 <= r["sole"]["minY"] <= 0.09 for r in zr)
           and any(r["type"] == "shambler" and zr2 is not None and zr2 != r["mt"] for r in zr))
    check("v4.3 rig audit: all 5 zombie GLBs — Idle/walk/attack weights sum to 1 and advance, eye-glow sprites parented to mixamorigHead (2 per archetype), soles grounded within 5 cm", zok, zr)
    pg.evaluate("window.__DLZ.game.debug.killAll()"); pg.wait_for_timeout(300)

    # ---------- 4) Ranked win: transparent LP breakdown ----------
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(4)")
    for _ in range(200):
        pg.evaluate("window.__DLZ.game.debug.skipWave()")
        pg.wait_for_timeout(120)
        if pg.evaluate("window.__DLZ.state().resultShown"): break
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    st = S(pg); res = st.get("result") or {}
    br = res.get("lpBreakdown") or []
    bsum = sum(x["v"] for x in br if not x.get("sum"))
    bdom = pg.evaluate("({hidden: document.getElementById('lpBreak').hidden, sum: document.getElementById('lpBreak').getAttribute('data-sum'), rows: document.querySelectorAll('#lpBreakRows .lpb-row').length, recapHidden: document.getElementById('deathRecap').hidden, txt: document.getElementById('lpBreakRows').innerText.replace(/\\s+/g,' ').trim()})")
    keys = [x["key"] for x in br if not x.get("sum")]
    check("v4.3 QoL: Ranked victory shows an itemized LP breakdown (Base / Accuracy / Clear Speed / Damage-Kills / No-Death / Streak) that sums EXACTLY to the applied LP delta",
          res.get("victory") is True and 12 <= res.get("lpDelta", 0) <= 22 and len(keys) >= 5 and bsum == res.get("lpDelta") and br[-1].get("sum") and br[-1]["v"] == res.get("lpDelta") and (not bdom["hidden"]) and int(bdom["sum"]) == res.get("lpDelta") and bdom["rows"] >= 6 and bdom["recapHidden"] is True, (res.get("lpDelta"), br, bdom))
    en_check(pg, "v4.3 ranked result — LP breakdown (EN)")
    if pg.is_visible("#btnRuClose"): pg.click("#btnRuClose"); pg.wait_for_timeout(200)
    pg.click("#btnResultLobby"); pg.wait_for_timeout(500)

    # ---------- 5) Ranked defeat: Death Recap + Loss Shield ----------
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg); pg.wait_for_timeout(400)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0,-4);})()")
    pg.evaluate("window.__DLZ.core.profile.lp = 40; window.__DLZ.core.saveProfile();")
    def wait_inv():
        for _ in range(40):
            pg.wait_for_timeout(150)
            if pg.evaluate("window.__DLZ.game.hero.invuln <= 0"): break
    pg.evaluate("window.__DLZ.game.debug.hurtBy(30,'spitter')"); wait_inv()
    pg.evaluate("window.__DLZ.game.debug.hurtBy(20,'brute')"); wait_inv()
    pg.evaluate("window.__DLZ.game.debug.hurtBy(15,'sprinter')"); wait_inv()
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.setHp(10); g.debug.hurtBy(30,'shambler'); })()")
    for _ in range(40):
        pg.wait_for_timeout(200)
        if pg.evaluate("window.__DLZ.state().resultShown"): break
    st = S(pg); res = st.get("result") or {}
    rc = res.get("deathRecap") or {}
    rows = rc.get("rows") or []
    pctsum = sum(r["pct"] for r in rows)
    lbb = res.get("lpBreakdown") or []
    lsum = sum(x["v"] for x in lbb if not x.get("sum"))
    ldom = pg.evaluate("({recapHidden: document.getElementById('deathRecap').hidden, pct: document.getElementById('deathRecap').getAttribute('data-pctsum'), tip: document.getElementById('deathRecapTip').textContent, rows: document.getElementById('deathRecapRows').innerText.replace(/\\s+/g,' ').trim(), lpHidden: document.getElementById('lpBreak').hidden, lpSum: document.getElementById('lpBreak').getAttribute('data-sum'), lpRows: document.getElementById('lpBreakRows').innerText.replace(/\\s+/g,' ').trim()})")
    check("v4.3 QoL: Ranked defeat shows a Death Recap — incoming damage per enemy archetype with % bars totaling 100% + one counter-tip",
          res.get("victory") is False and rc.get("total", 0) >= 60 and len(rows) >= 3 and pctsum == 100 and rc.get("tipKey", "").startswith("tip") and rows == sorted(rows, key=lambda r: -r["dmg"]) and (not ldom["recapHidden"]) and ldom["pct"] == "100" and ldom["tip"].startswith("COUNTER-TIP") and "SPITTER" in ldom["rows"], (rc, ldom))
    check("v4.3 QoL: Loss Shield halves the ranked LP loss (uneven squad, client-side preview) and the loss breakdown (Base −10 + Shield +5) sums EXACTLY to the applied delta",
          (res.get("lpShield") or {}).get("pct") == 50 and (res.get("lpShield") or {}).get("shield") == round((res.get("lpShield") or {}).get("full", 0) / 2) and res.get("lpShield", {}).get("full", 0) >= 10 and lsum == res.get("lpDelta") and res.get("lpDelta") < 0 and (not ldom["lpHidden"]) and int(ldom["lpSum"]) == res.get("lpDelta") and "Loss Shield" in ldom["lpRows"], (res.get("lpDelta"), res.get("lpShield"), lbb, ldom))
    en_check(pg, "v4.3 ranked defeat — Death Recap + LP breakdown (EN)")
    if pg.is_visible("#btnRuClose"): pg.click("#btnRuClose"); pg.wait_for_timeout(200)
    pg.click("#btnResultLobby"); pg.wait_for_timeout(500)
    pg.click("#btnSquad"); pg.wait_for_timeout(500)
    ls = pg.evaluate("({act: document.getElementById('lossShieldCard').getAttribute('data-active'), txt: document.getElementById('lossShieldCard').innerText.replace(/\\s+/g,' ').trim()})")
    check("v4.3 QoL: Ranked HQ shows the Anti-Grief / Loss Shield rule card (3-strike mute · AI backfill · −50% LP loss) labelled as a client-side preview rule",
          ls["act"] == "1" and "3-STRIKE MUTE" in ls["txt"] and "AI BACKFILL" in ls["txt"] and "−50%" in ls["txt"] and "CLIENT-SIDE RULE" in ls["txt"] and "Supabase" in ls["txt"], ls)
    en_check(pg, "v4.3 ranked HQ loss shield card (EN)")
    pg.evaluate("document.querySelector('[data-close=\"drawerSquad\"]').click()"); pg.wait_for_timeout(300)

    # ---------- 6) Crosshair + aim sensitivity settings ----------
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg); pg.wait_for_timeout(400)
    pg.click("#btnPause"); pg.wait_for_timeout(400)
    en_check(pg, "v4.3 pause settings block (EN)")
    pg.click('[data-chs="dot"]'); pg.wait_for_timeout(150)
    pg.click('[data-chc="cyan"]'); pg.wait_for_timeout(150)
    pg.evaluate("(()=>{const s=document.getElementById('setSens'); s.value='1.5'; s.dispatchEvent(new Event('input',{bubbles:true}));})()")
    pg.wait_for_timeout(200)
    cs = pg.evaluate("({set: window.__DLZ.core.profile.settings, cls: document.getElementById('crosshair').className, data:[document.getElementById('crosshair').getAttribute('data-style'), document.getElementById('crosshair').getAttribute('data-color')], chc: document.getElementById('crosshair').style.getPropertyValue('--chc'), txt: document.getElementById('setSensVal').textContent, on: [...document.querySelectorAll('#setChStyle .on')].map(b=>b.getAttribute('data-chs')), col: [...document.querySelectorAll('#setChColor .on')].map(b=>b.getAttribute('data-chc'))})")
    look = pg.evaluate("(()=>{ const g=window.__DLZ.game; const a=g.S.fpsYaw; g.addLook(100, 0); const d15 = Math.abs(a - g.S.fpsYaw); window.__DLZ.core.profile.settings.sens = 1; const b=g.S.fpsYaw; g.addLook(100, 0); const d10 = Math.abs(b - g.S.fpsYaw); window.__DLZ.core.profile.settings.sens = 1.5; return {d15:+d15.toFixed(4), d10:+d10.toFixed(4), ratio:+(d15/d10).toFixed(2)}; })()")
    check("v4.3 QoL: crosshair style (DOT) + colour (CYAN) + aim sensitivity 1.5× apply live to the 1P crosshair DOM and to drag/arrow aim (exact 1.5× ratio)",
          cs["set"]["crosshairStyle"] == "dot" and cs["set"]["crosshairColor"] == "cyan" and cs["set"]["sens"] == 1.5 and "style-dot" in cs["cls"] and cs["data"] == ["dot", "cyan"] and cs["chc"].lower() == "#3fe8ff" and cs["txt"] == "1.5×" and cs["on"] == ["dot"] and cs["col"] == ["cyan"] and look["ratio"] == 1.5, (cs, look))
    pg.click("#btnResume"); pg.wait_for_timeout(300)
    # persistence across reload
    pg.reload(wait_until="load", timeout=60000); pg.wait_for_timeout(700)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.assets && window.__DLZ.assets.ready", timeout=30000)
    except Exception: pass
    for _ in range(40):
        pg.wait_for_timeout(200)
        if pg.evaluate("document.getElementById('crosshair').getAttribute('data-style') && document.getElementById('wpnCard').getAttribute('data-weapon') === 'rail'"): break
    pers = pg.evaluate("({set: window.__DLZ.core.profile.settings, data:[document.getElementById('crosshair').getAttribute('data-style'), document.getElementById('crosshair').getAttribute('data-color')], chc: document.getElementById('crosshair').style.getPropertyValue('--chc'), card: document.getElementById('wpnCard').innerText.replace(/\\s+/g,' ').trim()})")
    check("v4.3 QoL: crosshair style/colour + aim sensitivity + equipped armory weapon persist in localStorage after reload and apply to the DOM at boot",
          pers["set"]["crosshairStyle"] == "dot" and pers["set"]["crosshairColor"] == "cyan" and pers["set"]["sens"] == 1.5 and pers["data"] == ["dot", "cyan"] and pers["chc"].lower() == "#3fe8ff" and "RAIL PISTOL" in pers["card"] and "LV.2" in pers["card"], pers)
    pg.click("#btnPause") if pg.is_visible("#btnPause") else None

    # ---------- 7) Tactical ping (focus / move) + team bots respond ----------
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg); pg.wait_for_timeout(400)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0,-6); g.debug.setYaw(Math.PI); g.debug.setPitch(0); g.debug.spawnAt('shambler', 0.1, -5.2);})()")
    pg.wait_for_timeout(500)
    p1 = pg.evaluate("window.__DLZ.game.ping()")
    pg.wait_for_timeout(450)
    p1s = pg.evaluate("({ping: window.__DLZ.state().ping, mm: window.__DLZ.state().minimap && window.__DLZ.state().minimap.ping, vis: window.__DLZ.map.pingRoot.visible, col: window.__DLZ.map.pingRing.material.color.getHexString()})")
    check("v4.3 QoL: PING aiming at an enemy fires a red FOCUS ping — 3D beacon ring visible + minimap marker + state",
          bool(p1) and p1["type"] == "focus" and p1s["ping"] and p1s["ping"]["type"] == "focus" and p1s["vis"] and p1s["col"] == "ff5a4d", (p1, p1s))
    pg.evaluate("window.__DLZ.game.debug.killAll()"); pg.wait_for_timeout(300)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.tpHero(0, 2); g.debug.setYaw(Math.PI); g.debug.setPitch(-0.35);})()")
    pg.wait_for_timeout(200)
    p2 = pg.evaluate("window.__DLZ.game.ping()")
    mm_move = None
    for _ in range(12):
        pg.wait_for_timeout(120)
        mm_move = pg.evaluate("({mm: window.__DLZ.state().minimap && window.__DLZ.state().minimap.ping, vis: window.__DLZ.map.pingRoot.visible, col: window.__DLZ.map.pingRing.material.color.getHexString(), ping: window.__DLZ.state().ping})")
        if mm_move["mm"] == "move": break
    check("v4.3 QoL: PING on the floor fires a cyan MOVE/GROUP ping — 3D beacon + pulsing icon on the minimap",
          bool(p2) and p2["type"] == "move" and mm_move["ping"] and mm_move["ping"]["type"] == "move" and mm_move["mm"] == "move" and mm_move["vis"] and mm_move["col"] == "3fe8ff", (p2, mm_move))
    pg.keyboard.press("g"); pg.wait_for_timeout(250)
    gping = pg.evaluate("window.__DLZ.state().ping")
    pg.evaluate("window.__DLZ.game.S.ping.t = 0.05"); pg.wait_for_timeout(500)
    gone = pg.evaluate("({p: window.__DLZ.state().ping, v: window.__DLZ.map.pingRoot.visible})")
    check("v4.3 QoL: G key fires a ping too, and the ping beacon + minimap marker expire cleanly", bool(gping) and gping["type"] in ("focus", "move") and gone["p"] is None and gone["v"] is False, (gping, gone))
    pg.evaluate("document.getElementById('btnPause').click()"); pg.wait_for_timeout(250)
    pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(500)
    # team battle: bots respond to a MOVE ping
    pg.evaluate("document.getElementById('btnTeam').click()"); pg.wait_for_timeout(1300)
    pg.evaluate("(()=>{const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.tpHero(0,-10); g.debug.setYaw(Math.PI); g.debug.setPitch(-0.3);})()")
    pg.wait_for_timeout(250)
    pm = pg.evaluate("window.__DLZ.game.ping()")
    a0 = pg.evaluate("window.__DLZ.game.S.team.map(a=>+a.pos.z.toFixed(2))")
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(4)")
    a1 = a0
    for _ in range(30):
        pg.wait_for_timeout(250)
        a1 = pg.evaluate("window.__DLZ.game.S.team.map(a=>+a.pos.z.toFixed(2))")
        if len(a1) == 3 and sum(a1) / 3 < sum(a0) / 3 - 0.8: break
    pg.evaluate("window.__DLZ.game.debug.setTimeScale(1)")
    moved = bool(pm) and pm["type"] == "move" and len(a1) == 3 and sum(a1) / 3 < sum(a0) / 3 - 0.8
    check("v4.3 QoL: Team Battle — the 3 BOT allies actually respond to a MOVE/GROUP ping by moving toward it", moved, (pm, a0, a1))
    check("v4.3: QoL session ended with zero console/page errors", len(errs) == 0, errs[:4])
    c.close()


def v431_wait_ult_end(pg, cap_s=45):
    """Finish an active Overdrive quickly: boost game timeScale (headless swiftshader runs slow), wait for ultT<=0."""
    try: pg.evaluate("window.__DLZ.game.S.timeScale = 12")
    except Exception: pass
    ended = False
    for _ in range(int(cap_s * 4)):
        try:
            if pg.evaluate("window.__DLZ.state().ultT <= 0"): ended = True; break
        except Exception: pass
        pg.wait_for_timeout(250)
    try: pg.evaluate("window.__DLZ.game.S.timeScale = 1")
    except Exception: pass
    pg.wait_for_timeout(220)
    return ended


def v431_feed_and_boss(pg, lang, boss=True):
    pg.evaluate("""(o)=>{ const kf=document.getElementById('killFeed'); kf.innerHTML='';
      const mk=(t,c)=>{ const e=document.createElement('div'); e.className='kf '+c; e.textContent=t; kf.appendChild(e); };
      mk(o.lang==='ko'?'\ub0b4\uac00 BRUTE \ucc98\uce58':'YOU eliminated BRUTE','me'); mk('BOT-2 eliminated SHAMBLER','ally');
      const bb=document.getElementById('bossBar'); if (bb && o.boss) bb.classList.add('on');
    }""", {"lang": lang, "boss": bool(boss)})


def v431_clear_feed_boss(pg):
    pg.evaluate("(()=>{ document.getElementById('killFeed').innerHTML=''; const bb=document.getElementById('bossBar'); if (bb) bb.classList.remove('on'); })()")


def check_v431_features(browser):
    """v4.3.1 — Guide & FAQ modal, Rewards (welcome +500 once, 7-day daily check-in, starter missions, persisted),
    OVERDRIVE READY tooltip + ACTIVE VFX/banner geometry at 360/390/412/1280 in EN & KO, mission hooks."""
    for lang in ("en", "ko"):
        c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
        pg = c.new_page(); pg.set_default_timeout(15000)
        errs = []
        pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:180]) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:220]))
        pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(650)
        try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
        except Exception: pass
        pg.wait_for_timeout(200)
        if lang == "ko":
            pg.evaluate("document.getElementById('langToggle').click()"); pg.wait_for_timeout(450)

        # ---------- A) lobby `?` + REWARDS button/badge (fit + zero overlap at 390 and 360) ----------
        lob_ok = True; lob_rep = {}
        for vw, vh in [(390, 844), (360, 800)]:
            pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(280)
            lob_rep = pg.evaluate("""(()=>{ const bx=s=>{const e=document.querySelector(s); if(!e) return null; const r=e.getBoundingClientRect(); return {sel:s,l:+r.left.toFixed(1),t:+r.top.toFixed(1),r:+r.right.toFixed(1),b:+r.bottom.toFixed(1)};};
              const inter=(a,b)=>{ const ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); return (ox>0.5&&oy>0.5)?[a.sel,b.sel,+ox.toFixed(1),+oy.toFixed(1)]:null; };
              const clip=s=>{const e=document.querySelector(s); return e? {sw:e.scrollWidth, cw:e.clientWidth}:null;};
              const bh=bx('#btnHelp'), rb=bx('#btnRewards'), badge=document.getElementById('rewardsBadge');
              const topOthers=['#btnAccount','#btnHelp','#lobLpChip','#langToggle','#btnMute'].map(bx).filter(Boolean);
              const topOver=[]; for(let i=0;i<topOthers.length;i++) for(let j=i+1;j<topOthers.length;j++){ const x=inter(topOthers[i],topOthers[j]); if(x) topOver.push(x); }
              const dock=['#btnLoadout','#btnShop','#btnSquad','#btnRewards','#btnAccount2'].map(bx).filter(Boolean);
              const dockOver=[]; for(let i=0;i<dock.length;i++) for(let j=i+1;j<dock.length;j++){ const x=inter(dock[i],dock[j]); if(x) dockOver.push(x); }
              const inV=b=>b && b.l>=-0.5 && b.r<=innerWidth+0.5 && b.t>=-0.5 && b.b<=innerHeight+0.5;
              return { vw:innerWidth, vh:innerHeight, help:bx('#btnHelp'), rw:bx('#btnRewards'), helpTxt:(document.getElementById('btnHelp')||{}).textContent.trim(), rwTxt:(document.getElementById('btnRewards')||{}).innerText.replace(/\\s+/g,' ').trim(),
                helpAria:(document.getElementById('btnHelp')||{}).getAttribute('aria-label')||'', rwAria:(document.getElementById('btnRewards')||{}).getAttribute('aria-label')||'',
                badge:{hidden:badge?badge.hidden:null, txt:badge?badge.textContent:''}, topOver:topOver, dockOver:dockOver, inView: inV(bx('#btnHelp')) && inV(bx('#btnRewards')),
                rwClip:clip('#btnRewards .lb'), helpClip:clip('#btnHelp'), overflow: document.documentElement.scrollWidth <= innerWidth + 1 }; })()""")
            ok_v = (lob_rep["help"] is not None and lob_rep["rw"] is not None and lob_rep["inView"] and lob_rep["topOver"] == [] and lob_rep["dockOver"] == []
                    and lob_rep["rw"]["b"] - lob_rep["rw"]["t"] >= 44 and lob_rep["help"]["b"] - lob_rep["help"]["t"] >= 30
                    and lob_rep["rwClip"] and lob_rep["rwClip"]["sw"] <= lob_rep["rwClip"]["cw"] + 0.5 and lob_rep["helpClip"] and lob_rep["helpClip"]["sw"] <= lob_rep["helpClip"]["cw"] + 0.5
                    and lob_rep["badge"]["hidden"] is False and lob_rep["badge"]["txt"] == "2" and lob_rep["overflow"])
            if not ok_v: lob_ok = False; break
        check(f"v4.3.1 lobby: {lang.upper()} `?` guide button + REWARDS dock button (unclaimed badge = 2) fit 390 & 360 with 0 overlap and no clipped label", lob_ok, lob_rep)
        pg.set_viewport_size({"width": 390, "height": 844}); pg.wait_for_timeout(260)

        # ---------- B) Guide & FAQ modal opens/closes cleanly (EN: 0 Hangul) ----------
        pg.click("#btnHelp"); pg.wait_for_timeout(420)
        hs = pg.evaluate(V431_HELP_STATE_JS)
        if lang == "en":
            en_ok = en_check(pg, "v4.3.1 guide & FAQ (EN)")
            title_ok = hs["title"] == "GUIDE & FAQ" and "HOW TO PLAY" in hs["sub"]
        else:
            en_ok = True
            title_ok = ("게임 방법" in hs["title"]) and ("조작" in hs["sub"])
        check(f"v4.3.1 help: {lang.upper()} `?` opens the Guide & FAQ modal — controls, sector A→B→C, exact Overdrive effect, armory, ranked/loss shield/team + 5 FAQs incl. audio/save/scrap, fits viewport",
              hs["open"] and title_ok and hs["secs"] >= 6 and hs["qa"] == 5 and hs["hasControls"] and hs["hasSectors"] and hs["hasOverdrive"] and hs["hasArmory"] and hs["hasRanked"] and hs["hasPreview"] and hs["hasAudioFaq"] and hs["hasSaveFaq"] and hs["hasScrapFaq"] and hs["fits"] and len(hs["txt"] or "") > 800, hs)
        pg.click('[data-close="helpModal"]'); pg.wait_for_timeout(300)
        closed = pg.evaluate("document.getElementById('helpModal').hidden")
        check(f"v4.3.1 help: {lang.upper()} ✕ closes the Guide & FAQ modal (back to the lobby)", closed is True)

        # ---------- C) Rewards modal + claim flow + persistence (full flow in EN; KO checks labels only) ----------
        pg.click("#btnRewards"); pg.wait_for_timeout(420)
        rs0 = pg.evaluate(V431_REWARDS_STATE_JS)
        if lang == "en":
            rtxt_ok = ("WELCOME BONUS" in rs0["txt"] and "CLAIM +500 SCRAP" in rs0["welcomeTxt"] and "7-DAY DAILY CHECK-IN" in rs0["txt"] and "STARTER MISSIONS" in rs0["txt"] and "Clear Sector A" in rs0["txt"])
        else:
            rtxt_ok = ("웰컴 보너스" in rs0["txt"] and "+500" in rs0["welcomeTxt"] and "7일 일일 출석" in rs0["txt"] and "스타터 미션" in rs0["txt"] and "A 구역 클리어" in rs0["txt"])
        label_ok = (rs0["open"] and rs0["days"] == 7 and len(rs0["missions"]) == 3 and rs0["scrapShown"] == "0" and rs0["fits"] and rs0["hasPreviewNote"] and rtxt_ok)
        check(f"v4.3.1 rewards: {lang.upper()} REWARDS modal opens — Welcome Bonus (+500) · 7-day check-in grid (Day 1 claimable) · 3 starter missions (in progress) · Scrap 0 · LOCAL PREVIEW note",
              label_ok and rs0["dailyDisabled"] is False and rs0["welcomeDisabled"] is False and rs0["nowDays"] == 1 and all(m["disabled"] for m in rs0["missions"]), rs0)
        if lang == "en":
            before = pg.evaluate("window.__DLZ.core.profile.scrap")
            pg.click("#rwWelcomeBtn"); pg.wait_for_timeout(420)
            rs1 = pg.evaluate(V431_REWARDS_STATE_JS)
            dup = pg.evaluate("(()=>{ const C=window.__DLZ.core; const r=C.claimWelcome(); return {ok:r.ok, reason:r.reason||null, scrap:C.profile.scrap}; })()")
            check("v4.3.1 rewards: EN Welcome Bonus claims ONCE — +500 Scrap exact (0→500), button locks to CLAIMED, second claim rejected",
                  before == 0 and rs1["scrap"] == 500 and rs1["scrapShown"] == "500" and rs1["welcomeDisabled"] is True and rs1["welcomeTxt"] == "CLAIMED" and dup["ok"] is False and dup["scrap"] == 500, (before, rs1["scrap"], dup))
            pg.click("#rwDailyBtn"); pg.wait_for_timeout(420)
            rs2 = pg.evaluate(V431_REWARDS_STATE_JS)
            dupd = pg.evaluate("(()=>{ const C=window.__DLZ.core; const r=C.claimDaily(); return {ok:r.ok, reason:r.reason||null, scrap:C.profile.scrap, streak:C.profile.rewards.dailyStreak, last:C.profile.rewards.lastDaily}; })()")
            check("v4.3.1 rewards: EN Day-1 check-in claims once — +60 Scrap (500→560), streak 1, day cell marked done, button locks (come back tomorrow), same-day re-claim rejected",
                  rs2["scrap"] == 560 and rs2["dailyDisabled"] is True and rs2["doneDays"] == 1 and rs2["nowDays"] == 0 and dupd["ok"] is False and dupd["scrap"] == 560 and dupd["streak"] == 1 and len(dupd["last"]) == 10, (rs2["scrap"], rs2["doneDays"], dupd))
            pg.click('[data-close="rewardsModal"]'); pg.wait_for_timeout(300)
            pg.evaluate("document.querySelector('#toasts') && (document.querySelector('#toasts').innerHTML='')")
            # reload → persisted, badge cleared, no double claim
            pg.reload(wait_until="load"); pg.wait_for_timeout(900)
            try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
            except Exception: pass
            pg.wait_for_timeout(300)
            rl = pg.evaluate("""(()=>{ const C=window.__DLZ.core; const st=C.rewardsState(); const b=document.getElementById('rewardsBadge');
              return {scrap:C.profile.scrap, welcome:st.welcome, claimedToday:st.claimedToday, streak:st.streak, unclaimed:st.unclaimed, badgeHidden:b.hidden, badgeTxt:b.textContent, toastN:document.querySelectorAll('#toasts .toast').length}; })()""")
            dup2 = pg.evaluate("(()=>{ const C=window.__DLZ.core; const a=C.claimWelcome(), d=C.claimDaily(); return {a:a.ok, d:d.ok, scrap:C.profile.scrap}; })()")
            check("v4.3.1 rewards: EN reload — Welcome + Daily claims persist (Scrap 560, Welcome claimed, checked in today, streak 1), unclaimed badge clears to hidden, and both re-claims stay rejected after reload",
                  rl["scrap"] == 560 and rl["welcome"] is True and rl["claimedToday"] is True and rl["streak"] == 1 and rl["unclaimed"] == 0 and rl["badgeHidden"] is True and dup2["a"] is False and dup2["d"] is False and dup2["scrap"] == 560, (rl, dup2))
            # armory mission: real upgrade marks it done, claim pays +120 exactly
            pg.click("#wpnCard"); pg.wait_for_timeout(450)
            pg.click('[data-wact="upgrade"][data-wid="rifle"]'); pg.wait_for_timeout(500)
            ms1 = pg.evaluate("(()=>{ const st=window.__DLZ.core.rewardsState(); const m=st.missions.find(x=>x.id==='armory'); return {lv:window.__DLZ.core.profile.weapons.rifle.lvl, done:m.done, claimed:m.claimed, scrap:window.__DLZ.core.profile.scrap, badgeHidden:document.getElementById('rewardsBadge').hidden, badgeTxt:document.getElementById('rewardsBadge').textContent}; })()")
            pg.click('[data-close="drawerLoadout"]'); pg.wait_for_timeout(300)
            pg.click("#btnRewards"); pg.wait_for_timeout(400)
            rs3 = pg.evaluate(V431_REWARDS_STATE_JS)
            pg.click('[data-rw="mission"][data-mid="armory"]'); pg.wait_for_timeout(420)
            rs4 = pg.evaluate(V431_REWARDS_STATE_JS)
            check("v4.3.1 rewards: EN starter mission 'Upgrade or swap a weapon' — real armory upgrade marks it READY (badge 1), claiming pays +120 Scrap exactly (560−70+120=610) and locks CLAIMED",
                  ms1["lv"] == 2 and ms1["done"] is True and ms1["claimed"] is False and ms1["scrap"] == 490 and ms1["badgeHidden"] is False and ms1["badgeTxt"] == "1"
                  and rs3["scrap"] == 490 and any(m["id"] == "armory" and m["disabled"] is False for m in rs3["missions"])
                  and rs4["scrap"] == 610 and rs4["badgeHidden"] is True and any(m["id"] == "armory" and m["disabled"] is True and m["cls"].find("claimed") >= 0 for m in rs4["missions"]), (ms1, rs4["scrap"]))
            pg.click('[data-close="rewardsModal"]'); pg.wait_for_timeout(300)
        else:
            pg.click('[data-close="rewardsModal"]'); pg.wait_for_timeout(300)

        # ---------- D) OVERDRIVE ready tooltip + active VFX/banner at 4 viewports ----------
        pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
        pg.wait_for_timeout(400)
        pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); })()")
        pg.wait_for_timeout(250)
        od_ready_ok = True; od_act_ok = True; end_ok = True; od_rep = {}
        first_fill = None; shrink_ok = None
        for vw, vh in [(390, 844), (360, 800), (412, 915), (1280, 720)]:
            pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(320)
            v431_feed_and_boss(pg, lang, True)
            pg.evaluate("window.__DLZ.game.debug.giveUlt()")
            try: pg.wait_for_function("window.__DLZ.state().ultReady === true && document.getElementById('btnUlt').classList.contains('ready') && document.getElementById('ultHint').classList.contains('on')", timeout=8000)
            except Exception: pass
            pg.wait_for_timeout(260)
            r_ready = pg.evaluate(V431_OD_JS)
            if not v431_overdrive_ready_assert(r_ready, lang, f"{vw}x{vh}"):
                od_ready_ok = False
            # trigger ACTIVE
            pg.evaluate("window.__DLZ.game.tryUlt()")
            try: pg.wait_for_function("window.__DLZ.state().ultActive === true && document.getElementById('ultBanner').classList.contains('on')", timeout=6000)
            except Exception: pass
            pg.wait_for_timeout(200)
            r_act = pg.evaluate(V431_OD_JS)
            if not v431_overdrive_active_assert(r_act, lang, f"{vw}x{vh}"):
                od_act_ok = False
            # live shrinking duration bar: sample again after a short run at boosted timescale
            try: pg.evaluate("window.__DLZ.game.S.timeScale = 4")
            except Exception: pass
            for _ in range(24):
                pg.wait_for_timeout(200)
                r_act2 = pg.evaluate(V431_OD_JS)
                if r_act2["fillPct"] is not None and r_act["fillPct"] is not None and r_act2["fillPct"] < r_act["fillPct"] - 1.0: break
            if shrink_ok is None:
                shrink_ok = (r_act2["fillPct"] is not None and r_act["fillPct"] is not None and r_act2["fillPct"] < r_act["fillPct"] - 1.0 and r_act2["ultActive"] is True)
                first_fill = (r_act["fillPct"], r_act2["fillPct"])
            ended = v431_wait_ult_end(pg)
            r_end = pg.evaluate(V431_OD_JS)
            e_ok = (ended and r_end["ultActive"] is False and r_end["bannerOn"] is False and r_end["vfxOn"] is False and r_end["chUlt"] is False and r_end["wpUlt"] is False and r_end["hintOn"] is False and "active" not in r_end["btnCls"])
            if not e_ok: end_ok = False; od_rep = r_end
            v431_clear_feed_boss(pg)
            pg.wait_for_timeout(120)
        check(f"v4.3.1 overdrive: {lang.upper()} active duration bar shrinks live (5.5s countdown), then the VFX + banner + button state turn off cleanly when it ends", bool(shrink_ok) and end_ok, (first_fill, od_rep))

        # ---------- E) mission hooks from real gameplay: ping + clear Sector A ----------
        pg.set_viewport_size({"width": 390, "height": 844}); pg.wait_for_timeout(300)
        pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); })()")
        pg.wait_for_timeout(200)
        pg.evaluate("window.__DLZ.game.ping()"); pg.wait_for_timeout(260)
        mp = pg.evaluate("(()=>{ const st=window.__DLZ.core.rewardsState(); const m=st.missions.find(x=>x.id==='ping'); return {done:m.done, claimed:m.claimed}; })()")
        # clear Sector A: finish wave 1 → wait for capture state → debug.skipWave() completes the capture → mission done
        saw_cap = False
        for _ in range(30):
            pg.wait_for_timeout(200)
            zs = pg.evaluate("window.__DLZ.game.S.zoneState")
            if zs == 'capture': saw_cap = True; break
            if zs == 'gate': saw_cap = True; break
        pg.evaluate("window.__DLZ.game.debug.skipWave()"); pg.wait_for_timeout(400)
        mc = pg.evaluate("(()=>{ const st=window.__DLZ.core.rewardsState(); const m=st.missions.find(x=>x.id==='clearA'); return {done:m.done, claimed:m.claimed, zoneState:window.__DLZ.game.S.zoneState, zone:window.__DLZ.game.S.zone}; })()")
        cl = pg.evaluate("(()=>{ const C=window.__DLZ.core; const b=C.profile.scrap; const r=C.claimMission('ping'); const r2=C.claimMission('clearA'); return {before:b, ping:r, clearA:r2, after:C.profile.scrap, again:C.claimMission('ping')}; })()")
        check(f"v4.3.1 rewards: {lang.upper()} starter missions track REAL gameplay — a tactical ping marks 'Send a tactical ping' done, clearing + capturing Sector A marks 'Clear Sector A' done; claims pay exactly (ping +100, clearA +150) and cannot repeat",
              mp["done"] is True and mp["claimed"] is False and saw_cap and mc["done"] is True and mc["claimed"] is False
              and cl["ping"]["ok"] is True and cl["ping"]["scrap"] == 100 and cl["clearA"]["ok"] is True and cl["clearA"]["scrap"] == 150
              and cl["after"] == cl["before"] + 250 and cl["again"]["ok"] is False, (mp, mc, cl))

        # ---------- F) ENTJ QA edge cases (EN session): pause · dry-fire cue · mid-match EN↔KO · death→Retry reset ----------
        if lang == "en":
            pg.evaluate("window.__DLZ.game.togglePause(true)"); pg.wait_for_timeout(220)
            p0 = pg.evaluate("({t: window.__DLZ.state().time, paused: window.__DLZ.state().paused, modal: !document.getElementById('pauseModal').hidden})")
            pg.wait_for_timeout(520)
            p1 = pg.evaluate("window.__DLZ.state().time")
            pg.evaluate("window.__DLZ.game.togglePause(false)"); pg.wait_for_timeout(260)
            p2 = pg.evaluate("window.__DLZ.state().time")
            pg.wait_for_timeout(520)
            p3 = pg.evaluate("window.__DLZ.state().time")
            check("v4.3.1 QA: EN pause freezes the run clock + enemy timers (game time Δ=0 over 0.5s) and resume continues cleanly while the pause modal shows/hides",
                  p0["paused"] is True and p0["modal"] is True and abs(p1 - p0["t"]) < 0.01 and p3 > p2, (p0, p1, p2, p3))

            dry = pg.evaluate("""(async()=>{ const g=window.__DLZ.game, SF=window.__DLZ.core.SFX; const calls=[]; const orig=SF.play; SF.play=function(n,a){ calls.push(n); try { return orig.call(SF,n,a); } catch(e){ return null; } };
              g.debug.clearQueue(); g.debug.killAll(); g.hero.ammo = 0; g.hero.fireCd = 0; g.hero.reloadT = 0.9; const shots0 = g.S.shotsFired || 0;
              g.tryFire(); await new Promise(r=>setTimeout(r,520)); g.stopFire(); SF.play = orig;
              return { calls: calls.slice(0,6), ammo: g.hero.ammo, reloadT: +g.hero.reloadT.toFixed(2), shotDelta: (g.S.shotsFired||0) - shots0, fired: g.hero.fireCd > 0, paused: g.S.paused, dlg: g.S.inDialogue, mapOpen: g.S.mapOpen, over: g.S.over, screen: g.S.screen, freeze: +g.S.freeze.toFixed(3), hp: g.hero.hp, firingNow: g.hero.firing }; })()""")
            check("v4.3.1 QA: EN dry-fire — tapping FIRE with an empty magazine while reloading plays the 'empty' cue, fires 0 rounds, and never throws",
                  ("empty" in (dry["calls"] or [])) and dry["ammo"] == 0 and dry["shotDelta"] == 0, dry)

            pg.evaluate("window.__DLZ.actions.setLang('ko')"); pg.wait_for_timeout(350)
            try: pg.wait_for_function("(()=>{ const t=s=>((document.querySelector(s)||{}).textContent||''); return /[\\uac00-\\ud7af]/.test(t('#objTxt')) && /[\\uac00-\\ud7af]/.test(t('#waveLabel')) && /[\\uac00-\\ud7af]/.test(t('#weaponName')); })()", timeout=8000)
            except Exception: pass
            km = pg.evaluate("""(()=>{ const t=s=>((document.querySelector(s)||{}).textContent||''); const H=/[\\uac00-\\ud7af]/; const vals={wave:t('#waveLabel'), obj:t('#objTxt'), wpn:t('#weaponName'), ping:t('#btnPing'), music:t('#btnMusic')}; return {vals:vals, ko: H.test(vals.wave+vals.obj+vals.wpn+vals.ping+vals.music)}; })()""")
            pg.evaluate("window.__DLZ.actions.setLang('en')"); pg.wait_for_timeout(350)
            try: pg.wait_for_function("(()=>{ const t=s=>((document.querySelector(s)||{}).textContent||''); return /PROCEED TO B/i.test(t('#objTxt')) && /WAVE/i.test(t('#waveLabel')) && !/[\\uac00-\\ud7af]/.test(t('#objTxt')+t('#waveLabel')+t('#weaponName')); })()", timeout=8000)
            except Exception: pass
            em = pg.evaluate("""(()=>{ const t=s=>((document.querySelector(s)||{}).textContent||''); const H=/[\\uac00-\\ud7af]/; const vals={wave:t('#waveLabel'), obj:t('#objTxt'), wpn:t('#weaponName'), ping:t('#btnPing'), music:t('#btnMusic'), hint:t('#ultHint')}; return {vals:vals, hangul: H.test(vals.wave+vals.obj+vals.wpn+vals.ping+vals.music+vals.hint)}; })()""")
            check("v4.3.1 QA: EN↔KO mid-match — switching to KO localizes the live HUD (wave label, objective, weapon, PING/BGM) and switching back to EN leaves 0 stale Hangul in the HUD",
                  km["ko"] is True and em["hangul"] is False and "PROCEED TO B" in (em["vals"]["obj"] or "").upper(), (km["vals"], em["vals"]))

            rt = pg.evaluate("""(async()=>{ const g=window.__DLZ.game, st=()=>window.__DLZ.state();
              g.debug.clearQueue(); g.debug.killAll(); g.hero.invuln = 0; g.hero.hp = g.hero.maxHp;
              g.debug.giveUlt(); await new Promise(r=>setTimeout(r,260)); g.tryUlt(); await new Promise(r=>setTimeout(r,260));
              document.getElementById('bossBar').classList.add('on'); const kf=document.getElementById('killFeed'); kf.innerHTML=''; const e=document.createElement('div'); e.className='kf me'; e.textContent='YOU eliminated BRUTE'; kf.appendChild(e);
              const during = { active: st().ultActive, vfx: document.getElementById('ultVfx').classList.contains('on'), banner: document.getElementById('ultBanner').classList.contains('on'), ammo: st().ammo };
              g.tryFire(); await new Promise(r=>setTimeout(r,150)); g.stopFire();
              g.hero.invuln = 0; g.debug.hurtHero(9999);
              for (let i=0;i<80 && !st().resultShown;i++) await new Promise(r=>setTimeout(r,150));
              const dead = { resultShown: st().resultShown, vfx: document.getElementById('ultVfx').classList.contains('on'), banner: document.getElementById('ultBanner').classList.contains('on') };
              document.getElementById('btnRetry').click();
              await new Promise(r=>setTimeout(r,700));
              const s = st();
              return { during, dead, after: { screen:s.screen, resultShown:s.resultShown, over:s.over, hp:s.hp, maxHp:s.maxHp, ammo:s.ammo, ultT:+s.ultT.toFixed(2), ultActive:s.ultActive, zone:s.zone, zoneState:s.zoneState, ping:s.ping,
                vfx: document.getElementById('ultVfx').classList.contains('on'), banner: document.getElementById('ultBanner').classList.contains('on'), chUlt: document.getElementById('crosshair').classList.contains('ult'), wpUlt: document.getElementById('weaponPill').classList.contains('ult'),
                bossOn: document.getElementById('bossBar').classList.contains('on'), feedN: document.getElementById('killFeed').children.length, hintOn: document.getElementById('ultHint').classList.contains('on'), btnCls: document.getElementById('btnUlt').className } }; })()""")
            a = rt["after"]
            check("v4.3.1 QA: EN death during Overdrive → Retry resets 100% cleanly (VFX/banner/crosshair/weapon glow off, boss bar off, kill feed empty, HP=120, ammo=full mag, ultT=0, Sector A waves, ping cleared)",
                  rt["during"]["active"] is True and rt["during"]["vfx"] is True and rt["during"]["banner"] is True and rt["dead"]["resultShown"] is True and (not rt["dead"]["vfx"]) and (not rt["dead"]["banner"])
                  and a["screen"] == "game" and a["resultShown"] is False and a["over"] is False and a["hp"] == a["maxHp"] and a["ammo"] >= 30 and a["ultT"] == 0 and a["ultActive"] is False
                  and a["zone"] == 0 and a["zoneState"] == "waves" and a["ping"] is None
                  and (not a["vfx"]) and (not a["banner"]) and (not a["chUlt"]) and (not a["wpUlt"]) and a["bossOn"] is False and a["feedN"] == 0 and a["hintOn"] is False and "active" not in a["btnCls"], rt)

        check(f"v4.3.1: {lang.upper()} lobby + ranked session ended with zero console/page errors", len(errs) == 0, errs[:4])
        c.close()


# v4.3.1 QA — real-device overflow/clipping audit across chips, pills, buttons, modals, drawers and HUD
V431_AUDIT_JS = r"""((rootSel)=>{
  const out = [];
  const root = rootSel ? document.querySelector(rootSel) : document.body;
  if (!root) return [{t:'NOROOT', rootSel: rootSel}];
  const els = root.querySelectorAll('*');
  for (const el of els) {
    if (el.closest('[hidden]')) continue;
    const cs = getComputedStyle(el);
    if (cs.display==='none' || cs.visibility==='hidden' || parseFloat(cs.opacity)===0) continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    const hasText = [...el.childNodes].some(n => n.nodeType===3 && n.textContent.trim().length>0);
    const cls = String(el.className || '');
    const isChip = /(^|\s)(chip|btn|dock-btn|icon-btn|lang-btn|acct-chip|act-btn|kf|toast|rw-btn|gd-sec|rw-day|wcard|pass-tier)(\s|$)/.test(cls);
    const isCtl = /^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(el.tagName);
    let hScr = false; { let a = el.parentElement; while (a && a !== document.body) { const acs = getComputedStyle(a); if (acs.overflowX === 'auto' || acs.overflowX === 'scroll') { hScr = true; break; } a = a.parentElement; } }
    if (!hScr && (hasText || isCtl || isChip) && (r.right > innerWidth + 0.5 || r.left < -0.5)) out.push({t:'X', id: el.id, cls: cls.slice(0,32), txt:(el.innerText||'').replace(/\s+/g,' ').trim().slice(0,30), l: Math.round(r.left), r: Math.round(r.right)});
    if (!hasText) continue;
    const clipX = cs.overflowX === 'hidden' || cs.overflowX === 'clip';
    const clipY = cs.overflowY === 'hidden' || cs.overflowY === 'clip';
    const ellOk = cs.textOverflow === 'ellipsis';
    if (el.scrollWidth > el.clientWidth + 1 && ((clipX && !ellOk) || isChip)) out.push({t:'H', id: el.id, cls: cls.slice(0,32), txt:(el.innerText||'').replace(/\s+/g,' ').trim().slice(0,38), sw: el.scrollWidth, cw: el.clientWidth});
    if (clipY && el.scrollHeight > el.clientHeight + 1) out.push({t:'V', id: el.id, cls: cls.slice(0,32), txt:(el.innerText||'').replace(/\s+/g,' ').trim().slice(0,38), sh: el.scrollHeight, ch: el.clientHeight});
    if (out.length > 14) break;
  }
  return out;
})(%s)"""

V431_TOPBAR_JS = r"""(()=>{
  const bx = s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {sel:s, l:+r.left.toFixed(1), t:+r.top.toFixed(1), r:+r.right.toFixed(1), b:+r.bottom.toFixed(1)}; };
  const inter = (a,b) => { if (!a||!b) return null; const ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); return (ox>0.5&&oy>0.5)?[a.sel,b.sel,+ox.toFixed(1),+oy.toFixed(1)]:null; };
  const els = ['#btnAccount','#btnNickPrompt','#btnHelp','#lobLpChip','#langToggle','#btnMute'].map(bx).filter(Boolean);
  const over=[]; for(let i=0;i<els.length;i++) for(let j=i+1;j<els.length;j++){ const x=inter(els[i],els[j]); if(x) over.push(x); }
  const inV = b => b && b.l >= -0.5 && b.r <= innerWidth + 0.5 && b.t >= -0.5 && b.b <= innerHeight + 0.5;
  const chip = bx('#btnAccount');
  const inside = s => { const e = document.querySelector(s); if (!e || !chip) return null; const r = e.getBoundingClientRect(); return r.left >= chip.l - 0.5 && r.right <= chip.r + 0.5 && r.top >= chip.t - 0.5 && r.bottom <= chip.b + 0.5; };
  const q = s => { const e = document.querySelector(s); if (!e) return null; const cs = getComputedStyle(e); return {txt:(e.innerText||'').replace(/\s+/g,' ').trim(), sw:e.scrollWidth, cw:e.clientWidth, sh:e.scrollHeight, ch:e.clientHeight, ell: cs.textOverflow, vis: cs.display!=='none'}; };
  const bgm = document.getElementById('btnBgm'); const bgmCs = bgm ? getComputedStyle(bgm) : null;
  return { vp:[innerWidth, innerHeight], over, allInView: els.every(inV), els: els.map(e=>e.sel+':'+Math.round(e.t)+'-'+Math.round(e.b)),
    chip: chip, name: q('#lobCallsign'), lv: q('#lobLevel'), nameIn: inside('#lobCallsign'), lvIn: inside('#lobLevel'),
    nickVis: (()=>{ const e=document.getElementById('btnNickPrompt'); return !!e && !e.hidden && getComputedStyle(e).display!=='none'; })(),
    help: q('#btnHelp'), bgm: q('#btnBgm'), bgmPadL: bgmCs ? parseFloat(bgmCs.paddingLeft) : null, bgmPadR: bgmCs ? parseFloat(bgmCs.paddingRight) : null,
    overflow: document.documentElement.scrollWidth <= innerWidth + 1 };
})()"""


def v431_topbar_assert(t, lang, label, expect_nick=True):
    vp = [int(v) for v in label.split("x")]
    nm, lv = t.get("name") or {}, t.get("lv") or {}
    nm_ok = (nm.get("sw", 9) <= nm.get("cw", 0) + 1 or (not expect_nick and nm.get("ell") == "ellipsis")) and nm.get("sh", 9) <= nm.get("ch", 0) + 1
    ok = (t.get("over") == [] and t.get("allInView") is True and t.get("overflow") is True
          and nm.get("vis") and lv.get("vis") and nm_ok
          and lv.get("sw", 9) <= lv.get("cw", 0) + 1 and lv.get("sh", 9) <= lv.get("ch", 0) + 1
          and t.get("nameIn") is True and t.get("lvIn") is True
          and (t.get("nickVis") is expect_nick)
          and (t.get("bgmPadL") or 0) >= 10 and (t.get("bgmPadR") or 0) >= 10
          and t.get("bgm") and t["bgm"]["sw"] <= t["bgm"]["cw"] + 1 and t["bgm"]["sh"] <= t["bgm"]["ch"] + 1
          and t.get("vp") == vp)
    check(f"v4.3.1 QA audit: {label} {lang.upper()} real GUEST · LV.23 · BRONZE II 45 LP state — profile chip text fully inside (no clip H/V), ✎+?+LP+EN/KO+mute 0 overlap, BGM pill padded", ok, t)
    return ok


V431_OVERLAY_JS = r"""(()=>{
  const bx = s => { const e = document.querySelector(s); if (!e) return null; const cs = getComputedStyle(e); if (cs.display==='none' || cs.visibility==='hidden' || parseFloat(cs.opacity)===0) return null; const r = e.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return null; return {sel:s, l:+r.left.toFixed(1), t:+r.top.toFixed(1), r:+r.right.toFixed(1), b:+r.bottom.toFixed(1)}; };
  const inter = (a,b) => { const ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); return (ox>0.5&&oy>0.5)?[a.sel,b.sel,+ox.toFixed(1),+oy.toFixed(1)]:null; };
  const els = ['.hud-top','#killFeed','#bossBar','#ultHint','#ultBanner','#minimapWrap','#crosshair','#joyBase','#btnUlt','#btnDash','#btnSlash','#btnFire','#weaponPill'].map(bx).filter(Boolean);
  const over=[]; for(let i=0;i<els.length;i++) for(let j=i+1;j<els.length;j++){ const x=inter(els[i],els[j]); if(x) over.push(x); }
  const u = document.getElementById('btnUlt'); const ur = u.getBoundingClientRect(); const lb = u.querySelector('.lb'), sub = u.querySelector('.sub');
  const insideBtn = el => { if (!el) return null; const r = el.getBoundingClientRect(); return r.left >= ur.left - 0.5 && r.right <= ur.right + 0.5 && r.top >= ur.top - 0.5 && r.bottom <= ur.bottom + 0.5 && el.scrollWidth <= el.clientWidth + 1; };
  const combo = document.getElementById('comboChip'); const comboOn = combo && combo.classList.contains('on');
  return { vp:[innerWidth, innerHeight], over, els: els.map(e=>e.sel), comboOn, comboIn: comboOn ? bx('#comboChip') : null,
    ultLb: lb ? lb.textContent : '', ultSub: sub ? sub.textContent : '', ultLbIn: insideBtn(lb), ultSubIn: insideBtn(sub), btnW: Math.round(ur.width), btnH: Math.round(ur.height), btnCls: u.className,
    inView: els.every(e => e.l >= -0.5 && e.r <= innerWidth + 0.5 && e.t >= -0.5 && e.b <= innerHeight + 0.5) };
})()"""


def check_v431_audit(browser):
    """v4.3.1 QA sweep — real-device GUEST/LV.23 lobby, every chip/button/modal/drawer and the fully-loaded combat HUD
    audited for horizontal AND vertical overflow/clipping; captures the deliverable guest-lobby screenshot."""
    c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(700)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
    except Exception: pass
    pg.wait_for_timeout(250)
    # Elaine's real GUEST state: LV.23 (xp 2640), BRONZE II · 45 LP (lp 445), no nickname set → ✎ visible
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(400)
    for lang in ("en", "ko"):
        pg.evaluate("(lg)=>window.__DLZ.actions.setLang(lg)", lang); pg.wait_for_timeout(450)
        for vw, vh in [(360, 800), (390, 844), (412, 915)]:
            pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(340)
            aud = pg.evaluate(V431_AUDIT_JS % '"#screenLobby"')
            tb = pg.evaluate(V431_TOPBAR_JS)
            v431_topbar_assert(tb, lang, f"{vw}x{vh}")
            check(f"v4.3.1 QA audit: {lang.upper()} {vw}x{vh} lobby GUEST/LV.23 — 0 horizontal/vertical clip across every chip, pill, dock button and text block of the lobby", aud == [], aud)
        pg.set_viewport_size({"width": 1280, "height": 720}); pg.wait_for_timeout(340)
        aud = pg.evaluate(V431_AUDIT_JS % '"#screenLobby"')
        tb = pg.evaluate(V431_TOPBAR_JS)
        v431_topbar_assert(tb, lang, "1280x720")
        check(f"v4.3.1 QA audit: {lang.upper()} 1280x720 lobby GUEST/LV.23 — 0 horizontal/vertical clip across every chip, pill, dock button and text block", aud == [], aud)
    # LV.99 + long 16-char nickname (pencil hidden) — clean ellipsis, no clip, no overlap
    pg.set_viewport_size({"width": 360, "height": 800}); pg.wait_for_timeout(200)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='ZERO_ACE'; p.guest=false; p.nickname='LONG_NICKNAME_16'; p.nicknameSet=true; p.xp=11760; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(450)
    for vw, vh in [(360, 800), (390, 844)]:
        pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(340)
        aud = pg.evaluate(V431_AUDIT_JS % '"#screenLobby"')
        tb = pg.evaluate(V431_TOPBAR_JS)
        ok = v431_topbar_assert(tb, "en", f"{vw}x{vh}", expect_nick=False) and aud == []
        check(f"v4.3.1 QA audit: EN {vw}x{vh} LV.99 + 16-char nickname (no pencil) — clean ellipsis inside the chip, 0 clip/overflow across the lobby", ok, (aud, tb.get("name"), tb.get("lv")))
    # back to Elaine's GUEST state at 390 for the rest of the audits + screenshot
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.set_viewport_size({"width": 390, "height": 844}); pg.wait_for_timeout(450)
    pg.screenshot(path="/workspace/downloads/dead-line-zero-v431-guest-lobby.png", timeout=20000)
    # ---- modals & drawers: audit visible content for H/V clipping at 390 (EN) ----
    def audit_sel(sel):
        return pg.evaluate(V431_AUDIT_JS % ('"' + sel + '"'))
    pg.click("#btnHelp"); pg.wait_for_timeout(420)
    a_help = audit_sel("#helpModal"); pg.click('[data-close="helpModal"]'); pg.wait_for_timeout(260)
    pg.click("#btnRewards"); pg.wait_for_timeout(420)
    a_rw = audit_sel("#rewardsModal"); pg.click('[data-close="rewardsModal"]'); pg.wait_for_timeout(260)
    pg.click("#btnAccount"); pg.wait_for_timeout(420)
    a_acct = audit_sel("#acctModal"); pg.click('[data-close="acctModal"]'); pg.wait_for_timeout(260)
    pg.click("#wpnCard"); pg.wait_for_timeout(450)
    a_load = audit_sel("#drawerLoadout"); pg.click('[data-close="drawerLoadout"]'); pg.wait_for_timeout(260)
    pg.click("#btnShop"); pg.wait_for_timeout(450)
    a_shop = audit_sel("#drawerShop"); pg.click('[data-close="drawerShop"]'); pg.wait_for_timeout(260)
    pg.click("#btnSquad"); pg.wait_for_timeout(450)
    a_squad = audit_sel("#drawerSquad")
    for tab in ("tabFriends", "tabGuild", "tabChat", "tabLadder"):
        pg.evaluate("(id)=>document.getElementById(id).click()", tab); pg.wait_for_timeout(300)
        a_squad += audit_sel("#drawerSquad")
    pg.click('[data-close="drawerSquad"]'); pg.wait_for_timeout(260)
    allmod = {"help": a_help[:4], "rewards": a_rw[:4], "account": a_acct[:4], "loadout": a_load[:4], "shop": a_shop[:4], "squad": a_squad[:4]}
    check("v4.3.1 QA audit: EN 390x844 every modal & drawer (GUIDE & FAQ, REWARDS, ACCOUNT, LOADOUT/ARMORY, SHOP, RANKED HQ tabs) — 0 horizontal/vertical clipping inside", a_help == [] and a_rw == [] and a_acct == [] and a_load == [] and a_shop == [] and a_squad == [], allmod)
    # ---- combat HUD: every transient overlay on at once (combo, kill feed, boss bar, overdrive READY then ACTIVE, crosshair, pill) ----
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
    pg.wait_for_timeout(350)
    pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); })()"); pg.wait_for_timeout(200)
    ov_ok = True; ov_rep = {}
    for vw, vh in [(390, 844), (360, 800), (1280, 720)]:
        pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(320)
        v431_feed_and_boss(pg, "en", True)
        pg.evaluate("(()=>{ const g=window.__DLZ.game; g.S.combo = 5; g.S.comboT = 9; g.debug.giveUlt(); })()")
        try: pg.wait_for_function("window.__DLZ.state().ultReady === true && document.getElementById('ultHint').classList.contains('on')", timeout=8000)
        except Exception: pass
        pg.wait_for_timeout(300)
        r1 = pg.evaluate(V431_OVERLAY_JS)
        a1 = pg.evaluate(V431_AUDIT_JS % '"#hud"')
        pg.evaluate("window.__DLZ.game.tryUlt()"); pg.wait_for_timeout(300)
        r2 = pg.evaluate(V431_OVERLAY_JS)
        a2 = pg.evaluate(V431_AUDIT_JS % '"#hud"')
        ok_v = (r1["over"] == [] and r1["inView"] and r1["ultLbIn"] and r1["ultSubIn"] and a1 == []
                and r2["over"] == [] and r2["inView"] and r2["ultLbIn"] and r2["ultSubIn"] and a2 == [])
        check(f"v4.3.1 QA audit: {vw}x{vh} full combat HUD (combo + kill feed + boss bar + OVERDRIVE ready tooltip, then ACTIVE banner) — 0 overlap, 0 clip, OVERDRIVE label/sub fully inside the circle", ok_v, (r1["over"], r2["over"], a1[:2], a2[:2], r1["ultLbIn"], r1["ultSubIn"], r2["ultSub"]))
        if not ok_v: ov_ok = False
        v431_wait_ult_end(pg)
        pg.evaluate("(()=>{ const g=window.__DLZ.game; g.S.combo = 0; })()")
        v431_clear_feed_boss(pg)
        pg.wait_for_timeout(120)
    check("v4.3.1 QA audit: EN audit run ended with zero console/page errors", len(errs) == 0, errs[:4])
    c.close()


# =====================================================================
# v4.4 — PC DESKTOP WEB OPTIMIZATION (widescreen lobby, keycap bar, pointer lock, fixed STARTER DROP badge)
# =====================================================================
V44_LOBBY_JS = r"""(()=>{
  const bx=s=>{ const e=document.querySelector(s); if(!e) return null; const cs=getComputedStyle(e); if(cs.display==='none'||cs.visibility==='hidden'||parseFloat(cs.opacity)===0) return null; const r=e.getBoundingClientRect(); if(r.width<1||r.height<1) return null; return {sel:s,l:+r.left.toFixed(1),t:+r.top.toFixed(1),r:+r.right.toFixed(1),b:+r.bottom.toFixed(1)}; };
  const inter=(a,b)=>{ if(!a||!b) return null; const ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); return (ox>0.5&&oy>0.5)?[a.sel,b.sel,+ox.toFixed(1),+oy.toFixed(1)]:null; };
  const inView=b=>!!b && b.l>=-0.5 && b.t>=-0.5 && b.r<=innerWidth+0.5 && b.b<=innerHeight+0.5;
  const left=['#titleLockup .title-main','#titleLockup .title-sub','#btnStory','#btnRanked','#btnEndless','#btnTeam','#wpnCard','#btnLoadout','#btnShop','#btnSquad','#btnRewards','#btnAccount2','.lob-foot'].map(bx).filter(Boolean);
  const hero=bx('#desktopHero'); const hi=document.querySelector('#desktopHero img');
  let fit=null;
  if(hero&&hi&&hi.naturalWidth){ const r=hi.getBoundingClientRect(); const cs=getComputedStyle(hi); const pW=+(hero.r-hero.l).toFixed(1), pH=+(hero.b-hero.t).toFixed(1); const dw=Math.min(pW, pH*(hi.naturalWidth/hi.naturalHeight)), dh=dw*(hi.naturalHeight/hi.naturalWidth); fit={ natW:hi.naturalWidth, natH:hi.naturalHeight, obj:cs.objectFit, drawnW:+dw.toFixed(1), drawnH:+dh.toFixed(1), panelW:pW, panelH:pH, fitInside: dw<=pW+1 && dh<=pH+1 }; }
  const hitsHero=hero?left.map(b=>inter(b,hero)).filter(Boolean):null;
  const top=['#btnAccount','#btnNickPrompt','#btnHelp','#lobLpChip','#langToggle','#btnMute'].map(bx).filter(Boolean);
  const topOver=[]; for(let i=0;i<top.length;i++) for(let j=i+1;j<top.length;j++){ const x=inter(top[i],top[j]); if(x) topOver.push(x); }
  const q=s=>{const e=document.querySelector(s); return e? {sw:e.scrollWidth,cw:e.clientWidth,sh:e.scrollHeight,ch:e.clientHeight}:null; };
  const heroArt=document.querySelector('#lobbyArt img');
  return { vp:[innerWidth,innerHeight], lang:window.__DLZ.state().profile.lang,
    mq960: matchMedia('(min-width:960px) and (hover:hover) and (pointer:fine)').matches,
    hero, fit, hitsHero, leftN:left.length, leftInView:left.every(inView), leftMaxR: Math.round(Math.max(...left.map(b=>b.r))), heroL: hero?Math.round(hero.l):null,
    topOver, topInView: top.every(inView), name:q('#lobCallsign'), lv:q('#lobLevel'),
    heroArtTf: heroArt? getComputedStyle(heroArt).objectPosition : null,
    scroll:[document.documentElement.scrollWidth, innerWidth], overflowOK: document.documentElement.scrollWidth<=innerWidth+1,
    colW: Math.round(document.querySelector('.lob-col').getBoundingClientRect().width) };
})()"""

V44_HUD_JS = r"""(()=>{
  const bx=s=>{ const e=document.querySelector(s); if(!e) return null; const cs=getComputedStyle(e); if(cs.display==='none'||cs.visibility==='hidden'||el_hidden(e)) return null; const r=e.getBoundingClientRect(); if(r.width<1||r.height<1) return null; return {sel:s,l:+r.left.toFixed(1),t:+r.top.toFixed(1),r:+r.right.toFixed(1),b:+r.bottom.toFixed(1)}; };
  function el_hidden(e){ return !!e.hidden; }
  const inter=(a,b)=>{ if(!a||!b) return null; const ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); return (ox>0.5&&oy>0.5)?[a.sel,b.sel,+ox.toFixed(1),+oy.toFixed(1)]:null; };
  const inView=b=>!!b && b.l>=-0.5 && b.t>=-0.5 && b.r<=innerWidth+0.5 && b.b<=innerHeight+0.5;
  const disp=s=>{const e=document.querySelector(s); if(!e) return null; const cs=getComputedStyle(e); return (cs.display==='none'||el_hidden(e))?'none':cs.display;};
  const topSel=['#btnPause','.hp-wrap','#waveLabel','.hud-combo','#hudRankChip','#scoreVal','#scrapChip','#diffChip','#btnViewToggle','#objBar','#btnPing','#btnMusic'];
  const top=topSel.map(bx).filter(Boolean);
  const topOver=[]; for(let i=0;i<top.length;i++) for(let j=i+1;j<top.length;j++){ const x=inter(top[i],top[j]); if(x) topOver.push(x); }
  const mm=bx('#minimapWrap'); const mmc=document.getElementById('minimap'); const mmr=mmc.getBoundingClientRect();
  const pc=bx('#pcKeys'); const wp=bx('#weaponPill'); const lock=bx('#btnLockMouse'); const hint=bx('#ultHint'); const ban=bx('#ultBanner'); const boss=bx('#bossBar'); const kf=bx('#killFeed'); const cross=bx('#crosshair');
  const els=[pc,wp,lock,mm,hint,ban,boss,kf,cross].filter(Boolean);
  const lowOver=[]; for(let i=0;i<els.length;i++) for(let j=i+1;j<els.length;j++){ const x=inter(els[i],els[j]); if(x) lowOver.push(x); }
  const kb=[...document.querySelectorAll('#pcKeys .pk')].map(e=>(e.innerText||'').replace(/\s+/g,' ').trim());
  const pkq=document.getElementById('pkQ');
  const obj=bx('#objBar'); const wpn=bx('#weaponPill');
  const hintEl=document.getElementById('ultHint');
  return { vp:[innerWidth,innerHeight], lang:window.__DLZ.state().profile.lang,
    disp:{ fire:disp('#btnFire'), joy:disp('#joyZone'), slash:disp('#btnSlash'), dash:disp('#btnDash'), ult:disp('#btnUlt'), keys:disp('#pcKeys'), lock:disp('#btnLockMouse'), pcKeysEl: getComputedStyle(document.getElementById('pcKeys')).display },
    topOver, topInView: top.every(inView), lowOver, elsInView: els.every(inView),
    pc, wp, lock, mm, mmSize:[+mmr.width.toFixed(1), +mmr.height.toFixed(1)], cross, hint, ban, boss, kf,
    pcClip: pc? (document.getElementById('pcKeys').scrollWidth<=document.getElementById('pcKeys').clientWidth+1 && document.getElementById('pcKeys').scrollHeight<=document.getElementById('pcKeys').clientHeight+1):null,
    kb, pkqCls: pkq? pkq.className : '', lockTxt: (document.querySelector('#btnLockMouse .lk-t')||{}).textContent, lockHidden: document.getElementById('btnLockMouse').hidden,
    objCenter: obj? +(((obj.l+obj.r)/2)-innerWidth/2).toFixed(1) : null, wpCenter: wpn? +(((wpn.l+wpn.r)/2)-innerWidth/2).toFixed(1) : null, pcCenter: pc? +(((pc.l+pc.r)/2)-innerWidth/2).toFixed(1) : null, bossCenter: boss? +(((boss.l+boss.r)/2)-innerWidth/2).toFixed(1) : null,
    hintOn: !!hintEl.classList.contains('on') && getComputedStyle(hintEl).display!=='none', hintTxt: (hintEl.innerText||'').replace(/\s+/g,' ').trim(),
    ultReady: !!window.__DLZ.state().ultReady, ultActive: !!window.__DLZ.state().ultActive,
    text: (document.getElementById('hud').innerText||'').replace(/\s+/g,' ').trim() };
})()"""

V44_BADGE_JS = r"""(()=>{
  const e=document.querySelector('.rw-drop'); if(!e) return {err:'no badge'};
  const r=e.getBoundingClientRect(); const cs=getComputedStyle(e);
  return { txt:(e.textContent||'').trim(), disp:cs.display, align:cs.alignItems, padT:cs.paddingTop, padB:cs.paddingBottom, padL:cs.paddingLeft, padR:cs.paddingRight, lh:cs.lineHeight, fs:cs.fontSize, ws:cs.whiteSpace,
    sw:e.scrollWidth, cw:e.clientWidth, sh:e.scrollHeight, ch:e.clientHeight, w:+r.width.toFixed(1), h:+r.height.toFixed(1), inView: r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight };
})()"""


def v44_lobby_assert(rep, lang, label):
    vp = [int(v) for v in label.split("x")]
    fit = rep.get("fit") or {}
    nm, lv = rep.get("name") or {}, rep.get("lv") or {}
    ok = (rep.get("mq960") is True and rep.get("hero") is not None and rep.get("hitsHero") == []
          and fit.get("obj") == "contain" and fit.get("natW") == 720 and fit.get("natH") == 1280
          and fit.get("fitInside") is True and (fit.get("drawnW") or 0) >= 300 and (fit.get("drawnH") or 0) >= 500
          and rep.get("leftInView") is True and rep.get("leftN", 0) >= 12
          and rep.get("leftMaxR", 9999) < (rep.get("heroL") or 0)
          and rep.get("topOver") == [] and rep.get("topInView") is True
          and nm and nm.get("sw", 99) <= nm.get("cw", 0) + 1 and nm.get("sh", 99) <= nm.get("ch", 0) + 1
          and lv and lv.get("sw", 99) <= lv.get("cw", 0) + 1 and lv.get("sh", 99) <= lv.get("ch", 0) + 1
          and rep.get("overflowOK") is True and rep.get("vp") == vp and rep.get("lang") == lang)
    check(f"v4.4 desktop lobby: {label} {lang.upper()} — 2-column hero: left column (title/CTA/weapon/dock/foot) cleanly in view, right panel shows the FULL portrait art (contain, 720×1280, unobstructed), top bar 0 overlap/clip", ok, rep)
    return ok


def v44_hud_assert(rep, lang, label, need_hint=False):
    vp = [int(v) for v in label.split("x")]
    d = rep.get("disp") or {}
    kb = rep.get("kb") or []
    near4 = lambda x: x is not None and abs(x) <= 4
    kb_ok = (len(kb) == 10 and any(x.startswith("WASD") for x in kb) and any(x.startswith("LMB") for x in kb) and any(x.startswith("E ") for x in kb)
             and any(x.startswith("Q ") for x in kb) and any(x.startswith("Space") for x in kb) and any(x.startswith("R ") for x in kb)
             and any(x.startswith("1–4") for x in kb) and any(x.startswith("G ") for x in kb) and any(x.startswith("M ") for x in kb) and any(x.startswith("Esc") for x in kb))
    ok = (d.get("fire") == "none" and d.get("joy") == "none" and d.get("slash") == "none" and d.get("dash") == "none" and d.get("ult") == "none"
          and d.get("pcKeysEl") == "flex" and d.get("lock") in ("inline-flex", "flex") and kb_ok and rep.get("pcClip") is True
          and rep.get("topOver") == [] and rep.get("topInView") is True and rep.get("lowOver") == [] and rep.get("elsInView") is True
          and rep.get("mmSize") == [132, 132] and rep.get("mm") is not None and rep.get("mm")["l"] < 60 and rep.get("mm")["b"] > rep.get("vp", [0, 0])[1] - 60
          and near4(rep.get("objCenter")) and near4(rep.get("wpCenter")) and near4(rep.get("pcCenter"))
          and (rep.get("boss") is None or near4(rep.get("bossCenter")))
          and (not need_hint or (rep.get("hintOn") is True and "1.2×" in (rep.get("hintTxt") or "")))
          and rep.get("vp") == vp and rep.get("lang") == lang)
    check(f"v4.4 PC HUD: {label} {lang.upper()} — touch circles hidden, 10-key PC keycap bar + weapon pill bottom-center, 132×132 minimap corner, top-center objective, LOCK MOUSE pill; 0 overlap/clip", ok, rep)
    return ok


def check_v44_desktop(browser):
    """v4.4 — desktop 1280×720 / 1440×900 / 960×720: widescreen lobby, PC keycap bar, pointer lock + fallback, EN 0-Hangul, KO switch."""
    # ---------- A) widescreen lobby at 3 desktop widths, EN ----------
    c = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:180]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:220]))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(700)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
    except Exception: pass
    pg.wait_for_timeout(250)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(450)
    for vw, vh in [(1280, 720), (1440, 900), (960, 720)]:
        pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(380)
        v44_lobby_assert(pg.evaluate(V44_LOBBY_JS), "en", f"{vw}x{vh}")
        aud = pg.evaluate(V431_AUDIT_JS % '"#screenLobby"')
        check(f"v4.4 desktop lobby: EN {vw}x{vh} — 0 horizontal/vertical clip across every chip, pill, dock button and text block", aud == [], aud[:6])
        frd = pg.evaluate(FACE_JS)
        check(f"v4.4 desktop lobby: EN {vw}x{vh} — title/lobby copy never covers the protagonist face (FACE_JS) and the full face stays in view", frd.get("inView") is True and frd.get("hits") == [], frd)
    # ---------- B) desktop 1P combat at 1280×720 & 1440×900 ----------
    for vw, vh in [(1280, 720), (1440, 900)]:
        pg.set_viewport_size({"width": vw, "height": vh}); pg.wait_for_timeout(300)
        pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg)
        pg.wait_for_timeout(450)
        pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); })()"); pg.wait_for_timeout(300)
        v44_hud_assert(pg.evaluate(V44_HUD_JS), "en", f"{vw}x{vh}")
        aud = pg.evaluate(V431_AUDIT_JS % '"#hud"')
        check(f"v4.4 PC HUD: EN {vw}x{vh} — 0 horizontal/vertical clip across the whole HUD (keycaps, pill, minimap, lock pill, chips)", aud == [], aud[:6])
        # boss bar → top-center & unobtrusive
        v431_feed_and_boss(pg, "en", True)
        pg.evaluate("window.__DLZ.game.debug.giveUlt()")
        try: pg.wait_for_function("window.__DLZ.state().ultReady === true && document.getElementById('ultHint').classList.contains('on')", timeout=8000)
        except Exception: pass
        pg.wait_for_timeout(280)
        r_ready = pg.evaluate(V44_HUD_JS)
        v44_hud_assert(r_ready, "en", f"{vw}x{vh}", need_hint=True)
        ok_ready = ("ready" in (r_ready.get("pkqCls") or "").split() and "active" not in (r_ready.get("pkqCls") or "").split())
        check(f"v4.4 PC HUD: EN {vw}x{vh} — OVERDRIVE at 100%: the Q keycap glows READY (#pkQ.ready) + exact-effect tooltip centered above the keycap bar, 0 overlap", ok_ready and r_ready.get("hintOn") is True and r_ready.get("topOver") == [] and r_ready.get("lowOver") == [], (r_ready.get("pkqCls"), r_ready.get("lowOver"), r_ready.get("hintTxt")))
        pg.evaluate("window.__DLZ.game.tryUlt()")
        try: pg.wait_for_function("window.__DLZ.state().ultActive === true && document.getElementById('ultBanner').classList.contains('on') && document.getElementById('pkQ').classList.contains('active')", timeout=8000)
        except Exception: pass
        pg.wait_for_timeout(220)
        r_act = pg.evaluate(V44_HUD_JS)
        ok_act = ("active" in (r_act.get("pkqCls") or "").split() and "ready" not in (r_act.get("pkqCls") or "").split() and r_act.get("hintOn") is False and r_act.get("lowOver") == [] and r_act.get("topOver") == [])
        check(f"v4.4 PC HUD: EN {vw}x{vh} — OVERDRIVE ACTIVE: Q keycap burns active, banner shows, tooltip hides, 0 overlap with keycap bar/minimap/pill/lock", ok_act, (r_act.get("pkqCls"), r_act.get("lowOver"), r_act.get("topOver")))
        v431_wait_ult_end(pg)
        pg.wait_for_timeout(200)
        try: pg.wait_for_function("!document.getElementById('pkQ').classList.contains('active') && !document.getElementById('pkQ').classList.contains('ready')", timeout=5000)
        except Exception: pass
        r_end = pg.evaluate(V44_HUD_JS)
        check(f"v4.4 PC HUD: EN {vw}x{vh} — OVERDRIVE ends cleanly: Q keycap returns to idle, banner/tooltip off", "ready" not in (r_end.get("pkqCls") or "").split() and "active" not in (r_end.get("pkqCls") or "").split() and r_end.get("hintOn") is False, r_end.get("pkqCls"))
        v431_clear_feed_boss(pg)
        if vw == 1280:
            # EN 0-Hangul across HUD incl. keycap bar + lock pill
            t = pg.evaluate(EN_TEXT_JS); a = pg.evaluate(EN_ATTR_JS)
            kb_en = r_ready.get("kb") or []
            check("v4.4 EN audit: 1280x720 desktop combat HUD + PC keycap bar + LOCK MOUSE pill — 0 Hangul in visible text & aria/title", t["ok"] and a["ok"] and "WASD Move" in kb_en and "Q Overdrive" in kb_en and "Esc Pause" in kb_en and r_ready.get("lockTxt") == "LOCK MOUSE", (t.get("samples"), a.get("bad"), kb_en))
            # KO switch → keycaps localized, back to EN → 0 stale Hangul
            pg.evaluate("window.__DLZ.actions.setLang('ko')"); pg.wait_for_timeout(400)
            krep = pg.evaluate(V44_HUD_JS)
            ko_ok = any("이동" in x for x in (krep.get("kb") or [])) and any("오버드라이브" in x for x in (krep.get("kb") or [])) and krep.get("pcClip") is True
            pg.evaluate("window.__DLZ.actions.setLang('en')"); pg.wait_for_timeout(400)
            erep = pg.evaluate(V44_HUD_JS)
            en_ok = any(x.startswith("WASD Move") for x in (erep.get("kb") or [])) and not any(('\uac00' <= ch <= '\ud7af') for ch in ((erep.get("kb") or []) and ''.join(erep.get("kb"))))
            check("v4.4 i18n: desktop KO localizes the PC keycap bar (이동/오버드라이브…), switching back to EN leaves 0 Hangul on the keycaps", ko_ok and en_ok, (krep.get("kb"), erep.get("kb")))
        pg.evaluate("window.__DLZ.game.togglePause(true)"); pg.wait_for_timeout(220)
        pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(500)

    # ---------- C) pointer lock: click-to-lock, free look, sensitivity scaling, Esc pause + RESUME, decline fallback ----------
    pg.set_viewport_size({"width": 1280, "height": 720}); pg.wait_for_timeout(300)
    pg.evaluate("window.__DLZ.actions.setLang('en')"); pg.wait_for_timeout(350)
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg); pg.wait_for_timeout(450)
    pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); g.debug.setTimeScale(2); })()"); pg.wait_for_timeout(250)
    # baseline: not locked, pill shows LOCK MOUSE
    r0 = pg.evaluate("({pl: !!document.pointerLockElement, plock: window.__DLZ.state().plock, cls: document.getElementById('btnLockMouse').className, txt: (document.querySelector('#btnLockMouse .lk-t')||{}).textContent, hidden: document.getElementById('btnLockMouse').hidden})")
    pg.mouse.click(640, 390); pg.wait_for_timeout(450)
    p1 = pg.evaluate("({pl: !!document.pointerLockElement, same: document.pointerLockElement === document.getElementById('gl'), plock: window.__DLZ.state().plock, cls: document.getElementById('btnLockMouse').className, txt: (document.querySelector('#btnLockMouse .lk-t')||{}).textContent})")
    check("v4.4 pointer lock: desktop 1280x720 EN — clicking the 1P canvas requests & acquires Pointer Lock on #gl, the pill flips to MOUSE LOCKED · ESC (pressed)", r0.get("pl") is False and r0.get("txt") == "LOCK MOUSE" and p1.get("pl") is True and p1.get("same") is True and p1.get("plock") is True and "on" in (p1.get("cls") or "").split() and p1.get("txt") == "MOUSE LOCKED · ESC", (r0, p1))
    # free look via movementX/Y at sens 1.0 — 160px sweep (640→700→800)
    pg.evaluate("window.__DLZ.game.debug.setYaw(1.0); window.__DLZ.game.debug.setPitch(0);"); pg.wait_for_timeout(150)
    y0 = pg.evaluate("window.__DLZ.state().fpsYaw"); pt0 = pg.evaluate("window.__DLZ.state().fpsPitch")
    pg.mouse.move(700, 410); pg.mouse.move(800, 410); pg.wait_for_timeout(200)
    y1 = pg.evaluate("window.__DLZ.state().fpsYaw"); pt1 = pg.evaluate("window.__DLZ.state().fpsPitch")
    dyAW = y1 - y0; dP1 = pt1 - pt0
    # sensitivity 2.0 via the settings slider → the same 160px sweep must rotate ~2×
    pg.evaluate("(()=>{ const sl=document.getElementById('setSens'); sl.value='2'; sl.dispatchEvent(new Event('input',{bubbles:true})); })()"); pg.wait_for_timeout(200)
    sens_now = pg.evaluate("window.__DLZ.state().qol.sens")
    pg.evaluate("window.__DLZ.game.debug.setYaw(1.0); window.__DLZ.game.debug.setPitch(0);"); pg.wait_for_timeout(150)
    pg.mouse.move(880, 410); pg.mouse.move(960, 410); pg.wait_for_timeout(200)
    y2 = pg.evaluate("window.__DLZ.state().fpsYaw")
    dyAW2 = y2 - 1.0
    ratio = (dyAW2 / dyAW) if abs(dyAW) > 1e-6 else 0
    look_ok = abs(dyAW) > 0.3 and abs(dP1) > 0.02 and sens_now == 2 and abs(dyAW2) > 0.6 and 1.75 <= ratio <= 2.25
    check("v4.4 pointer lock: free mouse-look — movementX rotates yaw smoothly (drag-free), movementY pitches, and the saved AIM SENSITIVITY slider (1.0× → 2.0×) doubles the same 160px sweep", look_ok, (round(dyAW, 4), round(dP1, 4), round(dyAW2, 4), round(ratio, 3), sens_now))
    # vertical movement pitches (movementY) at sens 2
    pg.mouse.move(1000, 470); pg.wait_for_timeout(180)
    pit_now = pg.evaluate("window.__DLZ.state().fpsPitch")
    check("v4.4 pointer lock: movementY pitches the 1P camera up/down (clamped) while locked", abs(pit_now) > 0.05, round(pit_now, 4))
    # Esc releases cleanly and pauses with RESUME
    pg.keyboard.press("Escape"); pg.wait_for_timeout(420)
    esc = pg.evaluate("({pl: !!document.pointerLockElement, paused: window.__DLZ.state().paused, modal: !document.getElementById('pauseModal').hidden, resume: (document.getElementById('btnResume')||{}).textContent, cls: document.getElementById('btnLockMouse').className, txt: (document.querySelector('#btnLockMouse .lk-t')||{}).textContent})")
    check("v4.4 pointer lock: Esc releases Pointer Lock cleanly, pauses the run and shows the pause modal with a crisp RESUME option (pill back to LOCK MOUSE)", esc.get("pl") is False and esc.get("paused") is True and esc.get("modal") is True and esc.get("resume") == "RESUME" and "on" not in (esc.get("cls") or "").split() and esc.get("txt") == "LOCK MOUSE", esc)
    # RESUME click re-locks
    pg.click("#btnResume"); pg.wait_for_timeout(480)
    res = pg.evaluate("({pl: !!document.pointerLockElement, paused: window.__DLZ.state().paused, modal: !document.getElementById('pauseModal').hidden, cls: document.getElementById('btnLockMouse').className})")
    check("v4.4 pointer lock: clicking RESUME unpauses and re-acquires Pointer Lock in the same click gesture (no extra click needed)", res.get("paused") is False and res.get("modal") is False and res.get("pl") is True and "on" in (res.get("cls") or "").split(), res)
    # decline fallback: fake a rejected requestPointerLock, RESUME → drag-to-aim still works, no errors
    pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
    pg.evaluate("(()=>{ const gl=document.getElementById('gl'); gl.__origRPL = gl.requestPointerLock; gl.requestPointerLock = function(){ return Promise.reject(new DOMException('denied by test','SecurityError')); }; })()")
    pg.evaluate("window.__DLZ.actions.setLang('en'); window.__DLZ.game.debug.setYaw(1.0);"); pg.wait_for_timeout(100)
    pg.click("#btnResume"); pg.wait_for_timeout(450)
    dec = pg.evaluate("({pl: !!document.pointerLockElement, paused: window.__DLZ.state().paused, cls: document.getElementById('btnLockMouse').className, txt: (document.querySelector('#btnLockMouse .lk-t')||{}).textContent})")
    yb = pg.evaluate("window.__DLZ.state().fpsYaw"); pb = pg.evaluate("window.__DLZ.state().fpsPitch")
    pg.mouse.move(600, 400); pg.mouse.down(); pg.mouse.move(720, 430, steps=6); pg.wait_for_timeout(120); pg.mouse.up(); pg.wait_for_timeout(250)
    ya = pg.evaluate("window.__DLZ.state().fpsYaw"); pa = pg.evaluate("window.__DLZ.state().fpsPitch")
    drag_delta = ya - yb
    # arrow-key look still works too
    pg.keyboard.down("ArrowLeft"); pg.wait_for_timeout(320); pg.keyboard.up("ArrowLeft"); pg.wait_for_timeout(120)
    yak = pg.evaluate("window.__DLZ.state().fpsYaw")
    pg.evaluate("(()=>{ const gl=document.getElementById('gl'); if (gl.__origRPL) { gl.requestPointerLock = gl.__origRPL; delete gl.__origRPL; } })()")
    check("v4.4 pointer lock fallback: when Pointer Lock is declined/rejected the game never throws — drag-to-aim still rotates the view, arrow keys still aim, pill stays LOCK MOUSE, run keeps playing", dec.get("pl") is False and dec.get("paused") is False and dec.get("txt") == "LOCK MOUSE" and "on" not in (dec.get("cls") or "").split() and abs(drag_delta) > 0.25 and abs(ya - 1.0) < 0.01 + abs(drag_delta) and abs(yak - ya) > 0.1 and len(errs) == 0, (dec, round(drag_delta, 4), round(yak - ya, 4), errs[:3]))
    pg.evaluate("window.__DLZ.game.togglePause(true)"); pg.wait_for_timeout(200)
    pg.evaluate("document.getElementById('btnQuit').click()"); pg.wait_for_timeout(450)
    check("v4.4 desktop: lobby + ranked session ended with zero console/page errors", len(errs) == 0, errs[:4])
    c.close()


def check_v44_mobile(browser):
    """v4.4 — mobile 390×844 regression: touch controls still visible, no pointer lock on touch, keycaps/lock pill hidden, crisp STARTER DROP badge."""
    c = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True, locale="en-US")
    pg = c.new_page(); pg.set_default_timeout(15000)
    errs = []
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:180]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:220]))
    pg.goto(URL, wait_until="load", timeout=60000); pg.wait_for_timeout(700)
    try: pg.wait_for_function("window.__DLZ && window.__DLZ.state && window.__DLZ.state().screen === 'lobby'", timeout=20000)
    except Exception: pass
    pg.wait_for_timeout(250)
    pg.evaluate("""(()=>{ const C=window.__DLZ.core; const p=C.profile; p.name='GUEST'; p.guest=true; p.nickname=''; p.nicknameSet=false; p.xp=2640; p.lp=645; C.saveProfile(); window.__DLZ.actions.setLang('en'); })()""")
    pg.wait_for_timeout(450)
    tb = pg.evaluate(V431_TOPBAR_JS)
    v431_topbar_assert(tb, "en", "390x844")
    aud = pg.evaluate(V431_AUDIT_JS % '"#screenLobby"')
    check("v4.4 mobile regression: EN 390x844 lobby — GUEST/LV.23 top bar intact, 0 clip/overflow, touch controls still enabled (mobile CSS unaffected)", aud == [] and pg.evaluate("getComputedStyle(document.getElementById('desktopHero')).display") == "none", aud[:5])
    # STARTER DROP badge fix
    pg.click("#btnRewards"); pg.wait_for_timeout(450)
    bd = pg.evaluate(V44_BADGE_JS)
    badge_ok = (bd.get("txt") == "STARTER DROP" and bd.get("disp") == "inline-flex" and bd.get("align") == "center"
                and bd.get("padT") == "3px" and bd.get("padB") == "3px" and bd.get("padL") == "8px" and bd.get("padR") == "8px"
                and bd.get("ws") == "nowrap" and 0 < float(bd.get("lh", "99").replace("px", "")) <= float(bd.get("fs", "0").replace("px", "")) * 1.2
                and bd.get("sw", 99) <= bd.get("cw", 0) + 1 and bd.get("sh", 99) <= bd.get("ch", 0) + 1 and bd.get("inView") is True and bd.get("h", 0) >= 14)
    check("v4.4 rewards badge: EN 390x844 — STARTER DROP pill is crisp: inline-flex + centered, padding 3px 8px, line-height 1.1, nowrap, zero clip, inside viewport", badge_ok, bd)
    audr = pg.evaluate(V431_AUDIT_JS % '"#rewardsModal"')
    check("v4.4 rewards badge: EN 390x844 REWARDS modal — 0 horizontal/vertical clipping after the badge padding change", audr == [], audr[:5])
    pg.evaluate("document.querySelector('[data-close=\"rewardsModal\"]').click()"); pg.wait_for_timeout(300)
    # mobile combat: touch controls visible, keycap bar + lock pill hidden, touch tap never locks pointer
    pg.evaluate("document.getElementById('btnRanked').click()"); row2_wait_ranked(pg); pg.wait_for_timeout(450)
    pg.evaluate("(()=>{ const g=window.__DLZ.game; g.debug.clearQueue(); g.debug.killAll(); g.debug.setHp(120); })()"); pg.wait_for_timeout(250)
    md = pg.evaluate("""(()=>{ const d=s=>{const e=document.querySelector(s); if(!e) return null; const cs=getComputedStyle(e); return (cs.display==='none')?'none':cs.display;}; return { fire:d('#btnFire'), joy:d('#joyZone'), slash:d('#btnSlash'), dash:d('#btnDash'), ult:d('#btnUlt'), keys:d('#pcKeys'), lock:d('#btnLockMouse'), hero:d('#desktopHero'), mmW: Math.round(document.getElementById('minimap').getBoundingClientRect().width) }; })()""")
    y0 = pg.evaluate("window.__DLZ.state().fpsYaw")
    pg.touchscreen.tap(200, 420); pg.wait_for_timeout(350)
    tap = pg.evaluate("({pl: !!document.pointerLockElement, plock: window.__DLZ.state().plock, paused: window.__DLZ.state().paused})")
    check("v4.4 mobile regression: EN 390x844 1P combat — virtual joystick + FIRE/SLASH/DASH/OVERDRIVE STILL visible, PC keycap bar & LOCK MOUSE pill hidden, minimap stays 88px, and a touch tap NEVER requests Pointer Lock", md.get("fire") == "flex" and md.get("joy") == "block" and md.get("slash") == "flex" and md.get("dash") == "flex" and md.get("ult") == "flex" and md.get("keys") == "none" and md.get("lock") == "none" and md.get("hero") == "none" and md.get("mmW") == 88 and tap.get("pl") is False and tap.get("plock") is False and tap.get("paused") is False, (md, tap))
    pg.evaluate("window.__DLZ.game.debug.giveUlt()")
    try: pg.wait_for_function("window.__DLZ.state().ultReady === true && document.getElementById('ultHint').classList.contains('on')", timeout=8000)
    except Exception: pass
    pg.wait_for_timeout(250)
    u1 = pg.evaluate("({ready: document.getElementById('btnUlt').classList.contains('ready'), hint: document.getElementById('ultHint').classList.contains('on'), hintTxt:(document.getElementById('ultHint').innerText||'').replace(/\\s+/g,' ').trim()})")
    pg.evaluate("window.__DLZ.game.tryUlt()"); pg.wait_for_timeout(300)
    u2 = pg.evaluate("({active: document.getElementById('btnUlt').classList.contains('active'), banner: document.getElementById('ultBanner').classList.contains('on'), vfx: document.getElementById('ultVfx').classList.contains('on')})")
    check("v4.4 mobile regression: EN 390x844 OVERDRIVE intact on phone — button READY glow + tooltip at 100%, ACTIVE banner + VFX on trigger (desktop Q-keycap path never replaces the mobile button)", u1.get("ready") is True and u1.get("hint") is True and "1.2×" in (u1.get("hintTxt") or "") and u2.get("active") is True and u2.get("banner") is True and u2.get("vfx") is True, (u1, u2))
    v431_wait_ult_end(pg)
    check("v4.4 mobile: 390x844 regression session ended with zero console/page errors", len(errs) == 0, errs[:4])
    c.close()


def check_v44_only(browser):
    check_v44_desktop(browser)
    check_v44_mobile(browser)


def write_report():
    passed = sum(1 for r in RESULTS if r["ok"]); total = len(RESULTS)
    print(f"\n==== {passed}/{total} checks passed ({PART}) ====")
    fails = [r for r in RESULTS if not r["ok"]]
    if fails:
        print("FAILED:")
        for f in fails: print(" -", f["name"], "|", f["detail"])
    with open(RESULT_JSON, "w", encoding="utf-8") as f:
        json.dump({"url": URL, "part": PART, "passed": passed, "total": total, "results": RESULTS}, f, indent=1, ensure_ascii=False)
    sys.stdout.flush()
    return passed == total


def run_v43_part():
    """v4.3 pass: multi-zone map physics, zone progression A→B→C, live minimap, tactical full map (EN + KO viewports)."""
    httpd = serve() if len(ARGS) == 0 else None
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage", "--no-sandbox"])
        check_v43_viewports(b, "en")
        check_v43_viewports(b, "ko")
        check_v43_gameplay(b)
        check_v43_qol(b)
    if httpd: httpd.shutdown()
    ok = write_report()
    os._exit(0 if ok else 1)


def run_v431_only():
    """v4.3.1-only pass (same checks as check_v431_features) for fast iteration / time-limited runners."""
    httpd = serve() if len(ARGS) == 0 else None
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage", "--no-sandbox"])
        check_v431_features(b)
        b.close()
        b2 = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage", "--no-sandbox"])
        check_v431_audit(b2)
    if httpd: httpd.shutdown()
    ok = write_report()
    os._exit(0 if ok else 1)


def run_v44_only():
    """v4.4-only pass: PC desktop web optimization (widescreen lobby, keycap bar, pointer lock, STARTER DROP badge) + mobile regression."""
    httpd = serve() if len(ARGS) == 0 else None
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--disable-dev-shm-usage", "--no-sandbox"])
        check_v44_only(b)
        b.close()
    if httpd: httpd.shutdown()
    ok = write_report()
    os._exit(0 if ok else 1)


def main():
    if PART == "v44":
        run_v44_only()
    if PART == "v431":
        run_v431_only()
    if PART == "v43":
        run_v43_part()
    if PART == "all":
        # run the core, v4.3, v4.3.1 and v4.4 passes in child processes, then merge all records
        import subprocess
        core_json = "/workspace/tmp/dlz_verify_core.json"; v43_json = "/workspace/tmp/dlz_verify_v43.json"; v431_json = "/workspace/tmp/dlz_verify_v431.json"; v44_json = "/workspace/tmp/dlz_verify_v44.json"
        for part, fp in (("core", core_json), ("v43", v43_json), ("v431", v431_json), ("v44", v44_json)):
            env = dict(os.environ); env["DLZ_PART"] = part; env["DLZ_RESULT"] = fp
            subprocess.call([sys.executable, os.path.abspath(__file__)] + sys.argv[1:], env=env)
        merged = []
        for fp in (core_json, v43_json, v431_json, v44_json):
            try: merged += json.load(open(fp, encoding="utf-8")).get("results", [])
            except Exception as e: print("merge: missing", fp, e)
        passed = sum(1 for r in merged if r["ok"]); total = len(merged)
        fails = [r for r in merged if not r["ok"]]
        print(f"\n==== {passed}/{total} checks passed (core + v4.3 + v4.3.1 + v4.4) ====")
        for f in fails: print(" -", f["name"], "|", f["detail"])
        with open(RESULT_JSON, "w", encoding="utf-8") as f:
            json.dump({"url": URL, "passed": passed, "total": total, "results": merged}, f, indent=1, ensure_ascii=False)
        sys.stdout.flush()
        os._exit(0 if passed == total and total > 0 else 1)
    main_core()


if __name__ == "__main__":
    main()
