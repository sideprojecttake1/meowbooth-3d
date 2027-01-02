# DEAD LINE: ZERO v4 — Third-party asset & library licenses

Everything shipped under `dead-line-zero/` is self-hosted (no CDN, no runtime network calls).
Every model and library below is **CC0 1.0**, **MIT**, or **Apache-2.0** — commercial use and
Play Store distribution are permitted. Provenance was recorded on 2027-01-01 (intake date).

## Bundled rigged 3D character models (`models/*.glb`)

| File | Source | Author | License | Notes |
|---|---|---|---|---|
| `hero_soldier.glb` | https://raw.githubusercontent.com/mrdoob/three.js/r159/examples/models/gltf/Soldier.glb (file in the `mrdoob/three.js` repository, tag `r159`) | Three.js Authors / three.js examples (the "Vanguard" sci-fi trooper character) | **MIT** (three.js repository license, Copyright © 2010-2023 Three.js Authors) | 49-bone rig (`mixamorig*`), clips `Idle`, `Run`, `Walk`, `TPose`; 2 skinned meshes (body + visor). Re-packed only: embedded JPEG textures re-encoded at the same 1024 px (build step `process_models.py`), geometry/skeleton/animation untouched. |
| `zombie_shambler.glb` | Polyy.AI "3D Zombies Pack" → `rigged/zombie_rotten_suit.glb` (https://polyyai.itch.io/3d-zombies-pack) | Polyy.AI (https://polyy.ai) | **CC0 1.0 Universal** (pack `LICENSE.txt`) | 52-bone Mixamo-named rig, 5 clips (`Zombie Idle`, `Zombie Shamble`, `Zombie Drag`, `Zombie Reach`, `Zombie Attack`). Textures re-encoded (PNG 1024×2048 RGBA → JPEG 512 / 256 px) to keep the mobile payload light; mesh, skin, skeleton, clips untouched. |
| `zombie_sprinter.glb` | same pack → `rigged/zombie_runner.glb` | Polyy.AI | **CC0 1.0** | same treatment |
| `zombie_spitter.glb` | same pack → `rigged/zombie_bloater.glb` | Polyy.AI | **CC0 1.0** | same treatment |
| `zombie_brute.glb` | same pack → `rigged/zombie_brute.glb` | Polyy.AI | **CC0 1.0** | same treatment |
| `zombie_boss.glb` | same pack → `rigged/zombie_butcher.glb` | Polyy.AI | **CC0 1.0** | same treatment |

Total bundled model payload: **6.99 MB** across the 6 `.glb` files.

The CC0 dedication in the pack reads (excerpt): *"To the extent possible under law, Polyy.AI has
waived all copyright and related or neighbouring rights on the 3D Zombies Pack: the models,
textures, skeletons, skin weights and animations in this folder. You can copy, modify, distribute
and use the work, even for commercial purposes, all without asking permission."*
The pack requests only that the raw, unmodified files are not resold as a competing asset pack —
this game ships them only as integrated game content, modified (re-textured at runtime, re-scaled,
equipped with game-specific gear meshes).

`process_models.py` is the reproducible intake step (download → re-encode textures → repack GLB).

## Bundled JavaScript libraries (`vendor/`)

| File | Source | License |
|---|---|---|
| `three.min.js` (three.js r159) | https://github.com/mrdoob/three.js (tag r159, `build/three.min.js`) | MIT — Copyright © 2010-2023 Three.js Authors |
| `vendor/GLTFLoader.js` | three.js r159 `examples/jsm/loaders/GLTFLoader.js` | MIT — converted from ESM to a classic script consuming the global `THREE` (no functional change) |
| `vendor/SkeletonUtils.js` | three.js r159 `examples/jsm/utils/SkeletonUtils.js` | MIT — same conversion; exposes `THREE.SkeletonUtils` (`clone`, `retarget`, `retargetClip`) |
| `vendor/BufferGeometryUtils.js` | three.js r159 `examples/jsm/utils/BufferGeometryUtils.js` | MIT — same conversion; exposes `THREE.BufferGeometryUtils` |
| `vendor/DRACOLoader.js` | three.js r159 `examples/jsm/loaders/DRACOLoader.js` | MIT — same conversion (loaded for completeness; the bundled GLBs are uncompressed) |
| `vendor/draco/draco_wasm_wrapper.js`, `vendor/draco/draco_decoder.wasm`, `vendor/draco/draco_decoder.js` | three.js r159 `examples/jsm/libs/draco/gltf/` (Google Draco, https://github.com/google/draco) | Apache License 2.0 |

## v4.3 — Original procedural audio (zero third-party samples)

- **WebAudio SFX** (shots, slash, reload, hit/crit, kill, hurt, dash, overdrive, equip, upgrade, error,
  zone-capture tick/complete, blast-gate horn/clank, victory/defeat, UI taps) — synthesized at runtime with
  `OscillatorNode` / `AudioBufferSourceNode` noise + `BiquadFilterNode` envelopes in `03_core.js` (`SFX`).
  No audio files are shipped; nothing is sampled from any recording, library or game.
- **Background music (BGM)** — `v4.3` procedural tactical score, synthesized 100% in code via the WebAudio
  API (detuned saw/triangle low pad, minor arpeggio plucks, sub pulse, heartbeat sine kick, filtered bass
  pattern, feedback-delay space and a `DynamicsCompressorNode` limiter). The chord loop (D minor: i–VI–III–VII)
  and all patterns are original and generated live; there are **no samples, no third-party melodies, no MP3/OGG
  files, no CDN/network audio**. Two modes (lobby / combat) crossfade on run start/end and respect the
  persisted SOUND + BGM mute toggles (localStorage profile).
  **License: original work of this project — royalty free, commercial and Google Play Store safe.**

## Runtime-derived assets (original to this project)

- Grayscale luminance map of the hero diffuse texture (`DLZ_ASSETS.grayTexture`) — painted at runtime on a canvas.
- Procedural PBR bump / roughness CanvasTextures for cloth, metal, skin, stone (`04_scene.js`) — original.
- Archetype gear meshes (brute pauldrons & back plate, spitter venom sacs, tyrant carapace, dorsal spikes,
  ember core, eye glow emitters) — original geometry built in `05_chars.js`.
- Manhwa illustrations under `assets/` and the embedded `DLZ Display` WOFF are original to this project
  (see the v3 notes / `docs/DEAD_LINE_ZERO_PLAYSTORE.md`).

## Not used

No ripped game assets, no Mixamo-account downloads other than the three.js repository file listed above,
no Sketchfab models with unclear licenses, no CDN-loaded libraries.
