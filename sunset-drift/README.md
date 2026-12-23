# 노을산책 · Sunset Drift 3D

A cozy 3D golden-hour travel & exploration game across **7 cities** — New York, Los Angeles, Chicago, Tokyo, Osaka, Seoul and Busan. Playable right in the browser on phone or desktop; one self-contained `index.html` (Three.js inlined, no external assets, works offline).

**Play:** https://sideprojecttake1.github.io/ghibli-city-3d/

## What's inside

- **7 playable 3D cities** (switch anytime via the Sunset Passport): SoHo brick & yellow cabs, Venice palms & surf, West Loop & Riverwalk, Shimokitazawa lanterns, Dotonbori canal & neon, Seochon hanok & cafés, Gwangalli beach & surf. Each has its own sunset sky mood (golden hour → rose → twilight), architecture, skyline and music.
- **Cozy core loop**: virtual joystick + touch-drag camera + 3 camera POVs + glowing proximity rings (or tap the ring).
- **Vintage & Luxury Shop** (per city): daily rack, haggling, and a once-a-day treasure box with a rare luxury steal (vintage Chanel flap, Hermès scarves, Cartier & Rolex watches…). **LA Rodeo Drive luxury boutique** and the **Camarillo Outdoor Outlet** (reached by convertible) add more.
- **4-slot 3D wardrobe**: every clothing item bought (Vintage, Luxury, Rodeo, Outlet) can be worn live on the 3D character — Tops, Bottoms, Shoes, Accessories — swapping real meshes, colors and styles.
- **1+1 convenience stores** (편의점): local snacks & drinks restore Energy.
- **Neighborhood Sunset Café**: 5–6 local drinks; order, then sit on the terrace for a real-time 3D sunset with a time slider (golden → rose → twilight) and a mood journal.
- **Signature dining & famous local eats** per city: French bistros (New York, Chicago, Seoul), Sunset Double Burger (LA), kissaten & ramen (Tokyo), takoyaki stall (Osaka), oceanfront seafood & bistro (Busan).
- **Transit & rides**: NYC Subway (3 destinations) with **street jazz performers** (sax + upright bass, floating notes) outside the subway exit · LA convertible drive → Outdoor Outlet + boardwalk tram · Chicago L-train and the **Riverwalk Architecture Boat Tour** with 4 narrated architectural tidbits · JR Yamanote Line · Dotonbori canal boat + Shinsaibashi arcade stroll · Seoul Metro Line 3 + Cheonggyecheon evening walk · Haeundae Beach Train + Gwangan Bridge cruise.
- **LA beach campfire & s'mores**: sit by the fire at twilight, play acoustic guitar and roast s'mores.
- **Stray cats** (14 across 7 cities): approach & pet for purrs, hearts and a Cat Album.
- **Surf mini-mode**: ride 3D waves at LA & Busan (or Travel-Surf from any city) — collect floats and jump off wave crests.
- **Lively roaming 3D NPCs** in every city: pedestrians, shoppers, baristas, locals — they walk, wave and chat in speech bubbles when you pass or tap.
- **Famous city libraries** (NYPL Schwarzman, LA Central, Harold Washington, Hibiya, Nakanoshima, Jeongdok, Busan Central): browse and read **21 curated real-world articles** (architecture, design, IP/culture, travel, food, economics) offline, then **Scrap + add a personal note** into your Travel Journal.
- **Art museums / galleries** (MoMA, LACMA, Art Institute of Chicago, Mori, Nakanoshima Museum, MMCA Seoul, Busan Museum of Art): curated mini-exhibitions with painted artwork, art lore and cultural inspiration points saved to the journal.
- **Iconic parks** in every city: picnic, bench rest and one-loop stroll to recharge Chill.
- **Healing 3-piece suite**: location-based WebAudio ambient soundscapes (ocean waves & distant gulls at beaches/lakes/cruises, breeze & birdsong in parks, warm café murmur & porcelain clinks, steady golden-rain patter), a UI-free **🧘 Sit & Breathe** sunset mode (every HUD pill, label & menu fades out — only a tiny translucent wake pill stays), and a cozy wind-down: an outdoor **Ashiyu Footbath & warm matcha** spot in Tokyo & Osaka plus **Warm Balcony Tea** in the Hotel Suite, each ending with a one-line Travel Reflection of where you wandered today.
- KO / EN toggle (full English mode — every item name, note, toast, kiosk label, sign & HUD string localizes; zero Korean leak), café kiosk **No Milk / 우유 없음** option (default for coffee, tea, matcha, ade & juice), **📤 Share (IG / Snap / FB)** buttons on polaroids, the Sunset Album, 4-cut strips & the Travel Scrapbook poster (Web Share API with PNG files on mobile, PNG download + toast fallback on desktop), all floating 3D labels/rings/signs hidden while taking photos, city-specific plaza return text, localStorage save, and store-safe Terms / Privacy / Virtual-Items notice (no accounts, no tracking, no real payments, virtual coins only).
- **City-styled 4-Cut Photo Booth**: stepping into the booth auto-dresses the character in a curated look for each of the 7 cities — NY SoHo Chic (camel trench, black beret, clubmaster shades), LA Golden-Hour Resort (pastel blouse, denim shorts, bucket hat, tinted shades), Chicago Twilight Wool (slate wool coat, camel cozy scarf, knit beanie), Tokyo Purikura (pastel cardigan, lavender pleated skirt, bow headband), Osaka Retro Pop (red bomber, yellow cap, amber shades), Seoul Seongsu K-Fashion (cream cropped jacket, gold hair clip), Busan Coastal Marine (striped marine knit, navy cap) — with a subtle HUD look badge, a quick **City Look / Keep Current Fit** toggle, and a clean restore of her own outfit on exit; each booth has its own 3D studio backdrop (SoHo brick & neon, Malibu golden-hour palms, Cloud Gate skyline twilight, neon sakura purikura, Dotonbori lanterns, Seongsu pastel film studio, Gwangan Bridge lights & waves) and a matching city-themed 4-cut strip PNG (header/footer/frame/stickers). **Daily Drift List** café quest now completes from Kissa Tasogare's café kiosk order, counter pickup, window seat, the new cozy ☕ Sip Drink / 한 모금 button, or a sunset mood pick — all 3 daily quests have working live triggers.

## Tech

- Single-file `index.html`: Three.js r159 inlined, procedural canvas textures, custom GLSL sunset sky + water shaders, Web Audio ambient lo-fi piano chords & SFX (mute toggle).
- 390×844 mobile-first UI with safe-area support; desktop keyboard controls too (WASD, E interact, C camera, M mute).
- Source lives in `../ghibli-city-3d-src/` (`python3 build.py` → this folder's `index.html`).
- Original game by Atelier Elaine. Not affiliated with any animation studio, brand, transit authority or tourism board.
