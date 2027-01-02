# DEAD LINE: ZERO — Play Store & Multiplayer Backend Blueprint

**Build:** `projects/dead-line-zero/` (`index.html` + local `three.min.js` r159, single-page web preview)
**Live preview:** https://sideprojecttake1.github.io/meowbooth-3d/dead-line-zero/
**Owner:** Atelier Elaine · **Category:** Action / Survival · **Theme:** Korean manhwa cel-shaded zombie apocalypse

This document is the honest bridge between the **preview build that ships today** (a fully playable,
offline, local-sync web build) and the **production app** that can go through Google Play review and run a
real multiplayer ladder. Nothing below pretends the preview already has a live backend: everything that is
simulated is labelled as such in the UI (`Preview Account · Local Sync`, `Simulated Ladder`, `Demo Billing`).

---

## 1. What ships in v1 (web preview) — and what is honest about it

| Area | Ships today in `projects/dead-line-zero/` | Stored where | Honest label in UI |
|---|---|---|---|
| Rendering | Three.js r159, `MeshToonMaterial` + 4-band `DataTexture` gradient (NearestFilter), inverted-hull ink outlines on hero, all 5 enemy archetypes, weapons, arena props | — | — |
| Game loop | 5 story episodes (with pre/mid/outro webtoon ink-panel dialogue), Ranked Gauntlet (5 waves), Endless Survival, 5 enemy types incl. boss **Apex Tyrant** (telegraph slam, weak-spot window, add waves, enrage at 50%) | — | — |
| Juice | Hit-stop, camera shake, muzzle flash + pooled tracers, katana slash arc, dash afterimages, burst particles, ink splats, floating `CRIT!/HEADSHOT!/KO!/CLEAVE`, slow-mo boss finisher, WebAudio synth SFX (no audio files), mute toggle | — | — |
| Progression | 10-tier ladder (Iron → Challenger, Divisions IV–I, 0–100 LP each), animated SVG tier crests, rank-up/division-up overlay, account XP levels, 4 weapons with scrap upgrades + mastery levels, 10-tier Season Pass (Free / Elite track) | `localStorage` `dlz.accounts.v1` | `Simulated Ladder` |
| Account | Register / login / logout with unique callsign (2–14 `A-Z0-9_`), 4–8 digit passcode, 6+2 avatar emblems, guest mode | `localStorage` | `Preview Account · Local Sync` |
| Chat | Squad chat with seeded rival survivors + auto-replies; client-side **EN + KO profanity/abuse filter** (`moderateMessage`), leet/zero-width/spacing/repeat-letter resistant, Strike 1–2 warning, Strike 3 = persisted 15-minute mute | `localStorage` | — |
| Shop | Season Pass Elite `$6.99/mo`, Starter Ink Bundle `$2.99`, 7 ink skins `$1.99–$3.99` (coat / blade glow / tracer colour — **equipping really recolours the 3D hero**), Ad-Free Pass `$3.99`; Fair Ranked badge (`Cosmetics & XP Boost Only — No Pay-to-Win`) | `localStorage` | `Demo Billing · No real charge` |
| Backend | **None deployed.** No network calls at all. | — | — |

### 1.1 The honest gap to an “Overwatch-grade” 3D action game

The preview already reads unmistakably as an ink-outlined manhwa action game, but it is a **stylised
procedural low-poly build**, not a AAA hero-shooter. To reach the visual/scale bar the brief aspires to,
these are the real remaining steps (and their cost):

1. **Hero & enemy models — sculpted, rigged GLB assets (not primitives).**
   Today every character is assembled from `BoxGeometry`/`CylinderGeometry`/`SphereGeometry` parts in code
   (≈40–60 primitives per character, crisp ink hulls from `BackSide` normal extrusion). The next step is a
   Blender character pass: sculpt → retopologise at 8k–15k tris → armature + skin weights → 12–18 baked
   keyframes (idle, run, dash, fire, slash, hit, death) per archetype, exported as GLB, loaded with
   `GLTFLoader` + `SkeletonUtils.clone()`. Ink outlines then come from **inverted-hull duplicates generated
   in Blender with a solidified backface material** (or a post-process Sobel edge pass) so line weight
   stays consistent during skinning. Est. 12–20 art-days for the hero + 5 enemies + boss.
2. **Animation blending & IK.** Swap the procedural sine-driven joint rotations for `AnimationMixer` clips
   with cross-fades; aim offsets on spine/head; foot IK for slopes. The preview’s procedural animation is
   already state-driven (`CH.animateHero`), so the hooks (`run/kick/slashT/dash/ult`) map 1:1 to clip names.
3. **Environment & lighting.** Today: one painted 1536×512 canvas sky cylinder + procedurally placed ink
   props per chapter (train car, barriers, tents, hospital facade with “04”, gurneys, floodlights, gate).
   Production: GLB modular kits per episode, baked lightmaps/AO, a proper post stack (bloom on plasma/acid,
   ink-heaviness edge pass, subtle film grain) via `EffectComposer` — measure on mid-range Android first.
4. **Performance budget for phones.** Preview runs ≈100–250 draw calls (outlines double character meshes).
   With GLBs: merge static meshes, instanced debris, single 2K atlas per chapter, cap DPR at 2 (already),
   shadow map 1024 on high / off on low tier. Target 60 fps on Snapdragon 7-series, 30 fps fallback.
5. **Real-time / social features need a server.** Matchmaking, live chat moderation, authoritative match
   validation, cloud saves, real money purchases and account deletion all require the Supabase + Edge
   Function stack in §2–§3 and Play Billing in §4. The preview’s ladder, chat and billing are local
   simulations so the whole loop is testable offline before any backend exists.
6. **Audio.** All SFX are synthesised live with WebAudio oscillators/noise (zero files). Production: add a
   small licensed/commissioned OST loop + adaptive combat layer, streamed, with the existing mute switch.

---

## 2. Supabase schema (ready to run)

> Run in a fresh Supabase project → SQL Editor. Uses `auth.uid()`; anonymous guests are upgraded through
> Supabase **Anonymous Sign-ins** and can be linked to an email/Apple/Google identity later.

```sql
-- =====================================================================
-- DEAD LINE: ZERO — Supabase schema (profiles, ranked_stats, match_results,
-- chat_messages, moderation_strikes) + RLS
-- =====================================================================
create extension if not exists pgcrypto;

-- ---------- shared helpers -------------------------------------------
create or replace function public.rank_info(p_lp int)
returns table (tier int, div int, in_lp int, tier_name text)
language sql immutable as $$
  select least(9, greatest(0, p_lp) / 400)                                as tier,
         (least(3999, greatest(0, p_lp)) % 400) / 100                     as div,
         least(3999, greatest(0, p_lp)) % 100                             as in_lp,
         (array['Iron','Bronze','Silver','Gold','Platinum','Emerald',
                'Diamond','Master','Grandmaster','Challenger'])[1 + least(9, greatest(0, p_lp) / 400)] as tier_name;
$$;

-- ---------- profiles --------------------------------------------------
create table public.profiles (
  id            uuid primary key references auth.users (id) on delete cascade,
  callsign      text not null unique check (callsign ~ '^[A-Z0-9_]{2,14}$'),
  emblem        text not null default 'wolf',
  xp            int  not null default 0 check (xp >= 0),
  scrap         int  not null default 0 check (scrap >= 0),
  pass_xp       int  not null default 0 check (pass_xp >= 0),
  pass_elite    boolean not null default false,
  ad_free       boolean not null default false,
  equipped      text not null default 'rifle',
  look          jsonb not null default '{"coat":null,"blade":null,"tracer":null}'::jsonb,
  owned         jsonb not null default '{"skins":[],"emblems":[],"bundles":[]}'::jsonb,
  banned_until  timestamptz,
  created_at    timestamptz not null default now(),
  last_seen_at  timestamptz not null default now()
);

-- auto-create a profile row for every new auth user (callsign supplied in user metadata)
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, callsign, emblem)
  values (
    new.id,
    coalesce(upper(new.raw_user_meta_data->>'callsign'), 'SURVIVOR_' || substr(new.id::text, 1, 5)),
    coalesce(new.raw_user_meta_data->>'emblem', 'wolf')
  );
  insert into public.ranked_stats (user_id) values (new.id);
  return new;
end;
$$;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- ranked_stats ---------------------------------------------
create table public.ranked_stats (
  user_id       uuid primary key references public.profiles (id) on delete cascade,
  lp            int  not null default 0 check (lp between 0 and 3999),
  season        int  not null default 1,
  wins          int  not null default 0,
  losses        int  not null default 0,
  kills         int  not null default 0,
  best_combo    int  not null default 0,
  total_score   bigint not null default 0,
  updated_at    timestamptz not null default now()
);
create index ranked_stats_lp_idx on public.ranked_stats (lp desc);

-- ---------- match_results --------------------------------------------
create table public.match_results (
  id            bigint generated always as identity primary key,
  user_id       uuid not null references public.profiles (id) on delete cascade,
  mode          text not null check (mode in ('story','ranked','endless')),
  chapter       int  check (chapter between 1 and 5),
  victory       boolean not null,
  score         int  not null check (score >= 0),
  kills         int  not null check (kills >= 0),
  best_combo    int  not null default 0,
  waves_cleared int  not null default 0,
  duration_ms   int  not null check (duration_ms between 1000 and 3600000),
  lp_before     int  not null,
  lp_delta      int  not null,
  weapon        text not null,
  client_ver    text not null default 'web-preview',
  created_at    timestamptz not null default now(),
  unique (user_id, created_at)
);
create index match_results_user_idx on public.match_results (user_id, created_at desc);

-- ---------- chat_messages --------------------------------------------
create table public.chat_messages (
  id          bigint generated always as identity primary key,
  room        text not null default 'squad-global',
  user_id     uuid references public.profiles (id) on delete set null,
  callsign    text not null,
  emblem      text not null default 'wolf',
  body        text not null check (char_length(body) between 1 and 140),
  lang        text not null default 'en' check (lang in ('en','ko')),
  is_system   boolean not null default false,
  is_bot      boolean not null default false,
  deleted_at  timestamptz,
  created_at  timestamptz not null default now()
);
create index chat_messages_room_idx on public.chat_messages (room, created_at desc);

-- ---------- moderation_strikes ---------------------------------------
create table public.moderation_strikes (
  id            bigint generated always as identity primary key,
  user_id       uuid not null references public.profiles (id) on delete cascade,
  message_text  text not null,
  matched_term  text,
  category      text check (category in ('profanity','slur','harassment','spam','other')),
  source        text not null default 'server' check (source in ('server','client-report','auto')),
  muted_until   timestamptz,
  created_at    timestamptz not null default now()
);
create index moderation_strikes_user_idx on public.moderation_strikes (user_id, created_at desc);

-- rolling count of strikes in the last 24h (for escalation)
create or replace function public.recent_strike_count(p_uid uuid)
returns int language sql stable security definer set search_path = public as $$
  select count(*)::int from public.moderation_strikes
  where user_id = p_uid and created_at > now() - interval '24 hours';
$$;

-- =====================================================================
-- AUTHORITATIVE RPCs — the only way the client can change LP / scrap
-- =====================================================================
create or replace function public.submit_match(
  p_mode text, p_chapter int, p_victory boolean, p_score int, p_kills int,
  p_best_combo int, p_waves_cleared int, p_duration_ms int, p_weapon text,
  p_client_ver text default 'web-preview'
) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
  v_uid uuid := auth.uid();
  v_stats public.ranked_stats;
  v_prof  public.profiles;
  v_delta int := 0;
  v_before int;
  v_scrap int := 0;
  v_xp int := 0;
begin
  if v_uid is null then raise exception 'not authenticated'; end if;
  select * into v_prof from public.profiles where id = v_uid for update;
  if v_prof.banned_until is not null and v_prof.banned_until > now() then
    raise exception 'account suspended until %', v_prof.banned_until;
  end if;
  select * into v_stats from public.ranked_stats where user_id = v_uid for update;
  v_before := v_stats.lp;

  -- server-side sanity caps (anti-cheat lite; tighten with replay validation in v2)
  if p_score > 400000 or p_kills > 2000 then
    raise exception 'implausible result rejected';
  end if;

  if p_mode = 'story' and p_victory then
    v_delta := case when p_chapter = 1 then 180 when p_chapter = 2 then 200
                     when p_chapter = 3 then 220 when p_chapter = 4 then 240 else 300 end;
    v_scrap := 70 + 10 * (p_chapter - 1);
    v_xp := 120;
  elsif p_mode = 'ranked' then
    v_delta := case when p_victory then 160 + least(30, p_best_combo / 4) else -12 end;
    v_scrap := case when p_victory then 90 else 0 end;
    v_xp := case when p_victory then 150 else 30 end;
  elsif p_mode = 'endless' then
    v_delta := least(240, p_waves_cleared * 14 + (p_kills * 3) / 10);
    v_scrap := p_waves_cleared * 4;
    v_xp := p_kills * 2;
  end if;

  update public.ranked_stats
     set lp = least(3999, greatest(0, lp + v_delta)),
         wins = wins + case when p_victory then 1 else 0 end,
         losses = losses + case when (not p_victory and p_mode = 'ranked') then 1 else 0 end,
         kills = kills + p_kills,
         best_combo = greatest(best_combo, p_best_combo),
         total_score = total_score + p_score,
         updated_at = now()
   where user_id = v_uid
   returning * into v_stats;

  update public.profiles set scrap = scrap + v_scrap, xp = xp + v_xp, last_seen_at = now()
   where id = v_uid;

  insert into public.match_results (user_id, mode, chapter, victory, score, kills, best_combo,
      waves_cleared, duration_ms, lp_before, lp_delta, weapon, client_ver)
  values (v_uid, p_mode, p_chapter, p_victory, p_score, p_kills, p_best_combo, p_waves_cleared,
      p_duration_ms, v_before, v_delta, p_weapon, p_client_ver);

  return jsonb_build_object('lp_before', v_before, 'lp_after', v_stats.lp, 'lp_delta', v_stats.lp - v_before,
                            'scrap_gain', v_scrap, 'xp_gain', v_xp);
end;
$$;
revoke all on function public.submit_match(text,int,boolean,int,int,int,int,int,text,text) from public;
grant execute on function public.submit_match(text,int,boolean,int,int,int,int,int,text,text) to authenticated;

-- =====================================================================
-- ROW LEVEL SECURITY
-- =====================================================================
alter table public.profiles           enable row level security;
alter table public.ranked_stats       enable row level security;
alter table public.match_results      enable row level security;
alter table public.chat_messages      enable row level security;
alter table public.moderation_strikes enable row level security;

-- profiles: callsign / emblem / lp-ish public fields readable by any signed-in user; only own row writable
create policy "profiles readable by authenticated"
  on public.profiles for select to authenticated using (true);
create policy "profiles self update (display only)"
  on public.profiles for update to authenticated using (auth.uid() = id) with check (auth.uid() = id);
create policy "profiles self delete"
  on public.profiles for delete to authenticated using (auth.uid() = id);

-- ranked_stats: everyone can read the ladder; clients can never update directly (only RPC)
create policy "ranked_stats readable by authenticated"
  on public.ranked_stats for select to authenticated using (true);
-- (no insert/update/delete policies for authenticated → only SECURITY DEFINER RPCs can write)

-- match_results: read own history; inserts only through submit_match()
create policy "match_results own read"
  on public.match_results for select to authenticated using (auth.uid() = user_id);

-- chat_messages: signed-in users read the room; INSERT only via the moderate-chat Edge Function
-- (service role bypasses RLS). Users may soft-delete their own message.
create policy "chat_messages readable by authenticated"
  on public.chat_messages for select to authenticated using (deleted_at is null);
create policy "chat_messages own soft delete"
  on public.chat_messages for update to authenticated using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- moderation_strikes: users see only their own strikes; writes are service-role only
create policy "moderation_strikes own read"
  on public.moderation_strikes for select to authenticated using (auth.uid() = user_id);

-- =====================================================================
-- LEADERBOARD VIEW — top 100 + caller row (Supabase Realtime friendly)
-- =====================================================================
create or replace view public.leaderboard as
  select p.id, p.callsign, p.emblem, s.lp, s.wins, s.kills, s.season, s.updated_at,
         rank_info(s.lp) as rk
  from public.profiles p join public.ranked_stats s on s.user_id = p.id;
grant select on public.leaderboard to authenticated;

-- =====================================================================
-- ACCOUNT DELETION (Google Play requirement)
-- =====================================================================
create or replace function public.delete_my_account()
returns void language plpgsql security definer set search_path = public, auth as $$
declare v_uid uuid := auth.uid();
begin
  if v_uid is null then raise exception 'not authenticated'; end if;
  -- profiles / ranked_stats / match_results / strikes cascade from auth.users
  delete from auth.users where id = v_uid;
end;
$$;
grant execute on function public.delete_my_account() to authenticated;
```

**Client wiring delta (small):** replace the localStorage functions in `03_core.js`
(`registerAccount`, `loginAccount`, `saveProfile`) and `06_game.js` `endRun()` with `supabase.auth.signInAnonymously()`
/ `signInWithPassword()` and `supabase.rpc('submit_match', …)`; read the ladder from
`leaderboard` (+ Realtime subscription); replace the local rival simulation with real rows. Everything else
(UI, i18n, combat, ranks, shop ownership) already speaks plain data objects and needs no redesign.

---

## 3. Server-side moderation — Supabase Edge Function outline

The client filter (`moderateMessage` in `index.html`) stays as an **instant first pass** so clean messages feel
lag-free and obvious abuse is stopped before it leaves the phone. The server is the **real gate**: clients
never insert into `chat_messages` directly (no INSERT policy). A single Edge Function decides.

```
supabase/functions/moderate-chat/index.ts   (Deno)
```

```ts
import { createClient } from 'https://esm.sh/@supabase/supabase-js@2';

const supabase = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!);

// ---- blocklist (shared shape with the web client) ---------------------
const EN_SUB = ['fuck','shit','bitch','cunt','asshole','bastard','whore','slut','nigg','faggot',
                'retard','dumbass','motherfuck','bullshit','kys','stfu','rape'];
const KO_SUB = ['시발','씨발','씨빨','ㅅㅂ','ㅆㅂ','병신','ㅂㅅ','지랄','개새끼','새끼','좆','꺼져','닥쳐','뒤져','창녀'];

function normalize(raw: string) {
  const s = raw.normalize('NFKC').toLowerCase()
    .replace(/[\u200B-\u200D\u2060\uFEFF\u00AD]/g, '')
    .replace(/[@$0134578!|+]/g, c => ({'@':'a','$':'s','0':'o','1':'i','3':'e','4':'a','5':'s','7':'t','8':'b','!':'i','|':'l','+':'t'} as any)[c] ?? c);
  const letters = s.replace(/[^a-z0-9\uac00-\ud7a3\u3131-\u318e\u1100-\u11ff]/g, '');
  return { spaced: ' ' + s.replace(/[^a-z0-9\uac00-\ud7a3\u3131-\u318e\u1100-\u11ff]+/g, ' ') + ' ',
           collapsed: letters.replace(/(.)\1+/g, '$1') };
}
function localBlocklist(text: string): string | null {
  const n = normalize(text);
  for (const p of ['kill yourself','kill ur self','go die','뒤져라','죽어라'])
    if (n.spaced.replace(/ /g, '').includes(p.replace(/ /g, ''))) return p;
  for (const w of EN_SUB.concat(KO_SUB))
    if (n.collapsed.includes(w.replace(/(.)\1+/g, '$1'))) return w;
  return null;
}

// ---- external toxicity score (0..1) -----------------------------------
async function toxicity(text: string): Promise<{ score: number; categories: string[] }> {
  // 1) Google Perspective API (free tier; set PERSPECTIVE_KEY)
  const pk = Deno.env.get('PERSPECTIVE_KEY');
  if (pk) {
    const r = await fetch(`https://commentanalyzer.googleapis.com/v1alpha1/comments:analyze?key=${pk}`, {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ comment: { text }, languages: ['en', 'ko'], requestedAttributes:
        { TOXICITY: {}, INSULT: {}, THREAT: {}, IDENTITY_ATTACK: {}, SEXUALLY_EXPLICIT: {} } }),
    });
    if (r.ok) {
      const j = await r.json(); const v = j.attributeScores;
      const score = Math.max(...Object.values(v).map((a: any) => a.summaryScore.value));
      const categories = Object.entries(v).filter(([, a]: any) => a.summaryScore.value >= 0.7).map(([k]) => k);
      return { score, categories };
    }
  }
  // 2) fallback: OpenAI moderation (set OPENAI_API_KEY)
  const ok = Deno.env.get('OPENAI_API_KEY');
  if (ok) {
    const r = await fetch('https://api.openai.com/v1/moderations', {
      method: 'POST', headers: { authorization: `Bearer ${ok}`, 'content-type': 'application/json' },
      body: JSON.stringify({ model: 'omni-moderation-latest', input: text }),
    });
    if (r.ok) {
      const j = await r.json(); const res = j.results[0];
      const score = res.flagged ? 0.9 : 0;
      return { score, categories: Object.keys(res.categories).filter(k => res.categories[k]) };
    }
  }
  return { score: 0, categories: [] };
}

const MUTE_MINUTES = [15, 1440, 10080]; // 1st mute 15 min → 24 h → 7 days (rolling 24h strikes)

Deno.serve(async (req) => {
  if (req.method !== 'POST') return new Response('method', { status: 405 });
  const jwt = req.headers.get('authorization')?.replace('Bearer ', '') ?? '';
  const { data: { user } } = await supabase.auth.getUser(jwt);
  if (!user) return Response.json({ error: 'unauthorized' }, { status: 401 });

  const { text, room = 'squad-global', lang = 'en' } = await req.json();
  if (typeof text !== 'string' || !text.trim() || text.length > 140)
    return Response.json({ error: 'invalid body (1–140 chars)' }, { status: 400 });

  // 1) is the author currently muted/banned?
  const { data: prof } = await supabase.from('profiles').select('callsign, emblem, banned_until').eq('id', user.id).single();
  if (!prof) return Response.json({ error: 'no profile' }, { status: 403 });
  if (prof.banned_until && new Date(prof.banned_until) > new Date())
    return Response.json({ blocked: true, reason: 'muted', until: prof.banned_until }, { status: 200 });

  // 2) blocklist + AI toxicity
  const hit = localBlocklist(text);
  const ai = hit ? { score: 1, categories: ['blocklist'] } : await toxicity(text);
  const blocked = !!hit || ai.score >= 0.75 || ai.categories.includes('THREAT');

  if (blocked) {
    // 3) strike + escalating auto-mute
    const since = new Date(Date.now() - 24 * 3600e3).toISOString();
    const { count } = await supabase.from('moderation_strikes')
      .select('id', { count: 'exact', head: true }).eq('user_id', user.id).gt('created_at', since);
    const strikeNo = (count ?? 0) + 1;
    let mutedUntil: string | null = null;
    if (strikeNo >= 3) {
      const idx = Math.min(MUTE_MINUTES.length - 1, Math.floor((strikeNo - 3) / 3));
      mutedUntil = new Date(Date.now() + MUTE_MINUTES[idx] * 60e3).toISOString();
      await supabase.from('profiles').update({ banned_until: mutedUntil }).eq('id', user.id);
    }
    await supabase.from('moderation_strikes').insert({
      user_id: user.id, message_text: text.slice(0, 140), matched_term: hit ?? ai.categories[0] ?? null,
      category: ai.categories.includes('THREAT') ? 'harassment' : hit ? 'profanity' : 'other', muted_until: mutedUntil,
    });
    await supabase.from('chat_messages').insert({
      room, user_id: null, callsign: 'MODERATION', emblem: 'zero', is_system: true,
      body: mutedUntil ? `${prof.callsign} was muted after 3 strikes.` : `Warning issued to ${prof.callsign} (strike ${strikeNo}/3).`,
    });
    return Response.json({ blocked: true, strike: strikeNo, mutedUntil, matched: hit, categories: ai.categories });
  }

  // 4) clean — persist and fan out via Supabase Realtime
  const { data: msg, error } = await supabase.from('chat_messages')
    .insert({ room, user_id: user.id, callsign: prof.callsign, emblem: prof.emblem, body: text.trim(), lang })
    .select().single();
  if (error) return Response.json({ error: error.message }, { status: 500 });
  return Response.json({ blocked: false, message: msg });
});
```

**Subscribe (client):**

```ts
supabase.channel('chat:squad-global')
  .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'chat_messages', filter: 'room=eq.squad-global' },
      payload => renderChatMessage(payload.new))
  .subscribe();
```

**Deploy:** `supabase functions deploy moderate-chat --no-verify-jwt` (we verify JWT inside), secrets with
`supabase secrets set PERSPECTIVE_KEY=… OPENAI_API_KEY=…`. Add a cron (`pg_cron`) to purge `chat_messages`
older than 30 days and to expire stale mutes. Add per-user rate limit (`10 messages / 30 s`) with a
`rate_limits` table or Upstash Redis.

---

## 4. Google Play Billing — SKU table & policy compliance

### 4.1 Products

| Product ID | Type | Price (USD) | Entitlement | Notes |
|---|---|---|---|---|
| `dlz_pass_elite_monthly` | Auto-renewing subscription (base plan `monthly`, 1 month) | **$6.99 / mo** | `pass_elite = true` while active | Elite season-pass reward track + 10% pass XP boost. Grace period 3 d, account hold 7 d, on-hold cancel. |
| `dlz_starter_bundle` | One-time product (in-app, non-consumable) | **$2.99** | +900 scrap, `zero` emblem, `coat_crimson` skin | One purchase per account (`acknowledgePurchase`; restore via `queryPurchasesAsync`). |
| `dlz_adfree` | One-time product (non-consumable) | **$3.99** | `ad_free = true` | Removes the simulated ad strip; +20% rewarded scrap stays. |
| `dlz_skin_coat_crimson` | One-time (non-consumable) | $2.99 | skin `coat_crimson` | Cosmetic only. |
| `dlz_skin_coat_ivory` | One-time (non-consumable) | $3.99 | skin `coat_ivory` | Cosmetic only. |
| `dlz_skin_coat_jade` | One-time (non-consumable) | $2.49 | skin `coat_jade` | Cosmetic only. |
| `dlz_skin_blade_amber` | One-time (non-consumable) | $2.99 | skin `blade_amber` | Cosmetic only. |
| `dlz_skin_blade_venom` | One-time (non-consumable) | $2.49 | skin `blade_venom` | Cosmetic only. |
| `dlz_skin_tracer_azure` | One-time (non-consumable) | $1.99 | skin `tracer_azure` | Cosmetic only. |
| `dlz_skin_tracer_gold` | One-time (non-consumable) | $2.99 | skin `tracer_gold` | Cosmetic only. |

**Fair Ranked guarantee (shipped badge):** every SKU is cosmetic or convenience (XP boost, ad-free).
No stat, weapon, damage, tier or LP advantage is sold. Season Pass Elite rewards are **fixed-track** (no
randomised loot boxes → no odds disclosure required, no chance-based item policy risk). Scrap used for weapon
upgrades is **earned in gameplay only** and is included in the Starter Bundle as a convenience bundle.

### 4.2 Wrapper plan (TWA or Capacitor)

Two viable wrappers; **Capacitor is recommended** because it gives a clean native billing bridge and keeps
the same `index.html`:

```bash
# Capacitor (recommended)
npm init -y && npm i @capacitor/core @capacitor/cli @capacitor/android @capacitor-community/in-app-purchases
npx cap init "DEAD LINE: ZERO" com.atelierelaine.deadlinezero --web-dir=www
mkdir -p www && cp projects/dead-line-zero/{index.html,three.min.js} www/
echo '<meta http-equiv="Content-Security-Policy" content="default-src '"'"'self'"'"' data: blob:; script-src '"'"'self'"'"'">' > www/csp-note.txt
npx cap add android && npx cap sync android
```

- **Package:** `com.atelierelaine.deadlinezero` · **App name:** `DEAD LINE: ZERO`
- **Manifest extras:** `android:hardwareAccelerated="true"`, portrait orientation, `INTERNET` optional (fully offline preview; needed once Supabase is wired), no camera/location/contacts permissions → smallest possible Data Safety form.
- **Billing bridge:** add a native plugin exposing `window.DLZ_BILLING = { queryProducts(), purchase(id), restore(), onEntitlements(cb) }`. In `07_ui.js` replace the three demo functions (`handleBuy`, `handleSkin`, `handlePass`) with `DLZ_BILLING.purchase(sku)`; keep the demo path when `window.DLZ_BILLING` is undefined so the web preview still works. Map `purchaseToken` → verify server-side with the **Google Play Developer API (`purchases.products.get` / `purchases.subscriptionsv2.get`)** before granting entitlement; acknowledge within 3 days (`acknowledgePurchase`).
- **TWA alternative:** `npx @bubblewrap/cli init --manifest https://sideprojecttake1.github.io/meowbooth-3d/dead-line-zero/manifest.json`, then host `/.well-known/assetlinks.json` on the GitHub Pages domain with the signing cert SHA-256. Add Play Billing via the Digital Goods API (`navigator.getDigitalGoodsService('https://play.google.com/billing')`) — supported in TWAs on Chrome 101+, requires `delegation` in the TWA manifest.

### 4.3 Technical requirements checklist (as of the 2026 Play policy cycle)

- [ ] **Target SDK 36** (`compileSdk 36`, `targetSdkVersion 36`) and **`minSdkVersion 24`** (Android 7.0+) — required by Play for new apps and updates.
- [ ] **Google Play Billing Library ≥ 7.x** (latest stable at submission), no deprecated `purchaseProduct` APIs.
- [ ] **AAB** release build, Play App Signing enrolled, `versionCode`/`versionName` bumped each upload; 64-bit ARM only is fine (WebView app).
- [ ] **Play Integrity / license check** optional; Play Billing server-side verification required.
- [ ] **16 KB page-size compatible** native libs (Capacitor ≥ 7 already aligned) — Play deadline for all apps.
- [ ] **Predictive back gesture** & edge-to-edge (Android 15/16) handled by WebView/Capacitor config.

### 4.4 Play Console declarations

- **Content rating (IARC questionnaire):** Violence — fictional zombie fighting with stylised ink blood splashes; no realistic gore, no sexual content, no drugs, no gambling, user interaction (**chat with strangers — yes**) → expect **ESRB Teen / PEGI 12 / Korea 청소년 이용가** (answer “Users can interact online” → add the auto-moderation note). Brief target: **16+ / Teen**.
- **Data Safety form:**
  - *Preview/offline build:* no data collected or shared; data stays on device. 
  - *Connected build:* collects — **Account info** (callsign, passcode hash via Supabase auth), **App activity** (match results, score, chat messages), optional **Purchase history** (Play Billing via Google). Encrypted in transit (TLS). Users can request **account deletion**. Data used for app functionality + fraud prevention; not sold; not shared for ads.
  - **Account deletion (mandatory since 2023):** in-app `Settings → Account → Delete Account` (calls `delete_my_account()` RPC) **and** a public web link (`https://atelierelaine.com/dead-line-zero/delete-account`) reachable without installing the app. Both must be live before review.
- **Ads:** if AdMob rewarded ads are added later → update Data Safety (Advertising ID), add the “Contains ads” badge, and keep the Ad-Free Pass removing all ads. The preview’s “SIMULATED AD” strip is not a real ad.
- **Families / Play Families policy:** not target families; age gate = 16+ rating.
- **AI / User-Generated Content:** in-app chat → requires the moderation system in §3 + in-app reporting & block controls; ship a **“Report message”** long-press action that inserts a `moderation_strikes` row (`source='client-report'`) and hides the message.
- **Permissions:** no sensitive permissions requested. `INTERNET` only once the backend is connected.
- **Privacy Policy URL** (e.g. `https://ateliervaluate.com/dead-line-zero/privacy`) and **Terms** listed in the store listing.
- **Store listing assets:** 512×512 icon, 1024×500 feature graphic, ≥4 phone screenshots (use the four `downloads/dead-line-zero-*.png` captures), short/full description mentioning “original IP, no copyrighted characters”, Korean + English listing.
- **Testing tracks:** start with Internal testing (you + 3 testers) → Closed testing (12+ testers, 14 days) required for new personal developer accounts → Production. Use the preview build URL inside the AAB (bundled assets, no remote load) so review works offline.

---

## 5. Suggested build order after approval

1. Supabase project + run §2 SQL + anonymous sign-in + swap `03_core.js` storage calls.
2. Deploy `moderate-chat` Edge Function + Realtime subscription; Play Integrity optional.
3. Capacitor wrapper + native billing bridge + server-side purchase verification; replace demo billing.
4. Blender GLB character pass (hero → shambler/sprinter/spitter → brute → boss) with `GLTFLoader`.
5. Add in-app report/block UI + public account-deletion page → Play Console forms → Internal → Closed → Production.

*Generated for Atelier Elaine — DEAD LINE: ZERO (데드라인: 제로), original IP, 100% in-house art & audio synthesis.*

---

## v4 update (2027-01-01) — real rigged `.glb` character models

- **Engine**: three.js r159 `GLTFLoader` + `SkeletonUtils.clone()` + `AnimationMixer`, all self-hosted under
  `vendor/` (three.js MIT addons converted to classic scripts; Draco decoder Apache-2.0). Zero CDN calls.
- **Hero**: `models/hero_soldier.glb` — 49-bone `SkinnedMesh` (7,434 verts, 2 skinned meshes: body + emissive visor),
  clips `Idle` / `Walk` / `Run` crossfaded by movement speed; right/left arm bones are aim-solved every frame after
  `mixer.update()` so the tactical rifle (and the katana during SLASH) is held two-handed; procedural dash lean,
  recoil kick and hit flash layer on top. All **7 shop skins recolour the rigged armour live** (`mats[0].color` on a
  grayscale luminance remap of the GLB diffuse, plus emissive blade / tracer colours).
- **Zombies**: 5 distinct CC0 rigged `.glb` bodies from Polyy.AI "3D Zombies Pack" (52-bone Mixamo rigs, 5 clips each):
  shambler ← rotten_suit, sprinter ← runner, spitter ← bloater, brute ← brute, boss ← butcher. Every spawn is a
  `SkeletonUtils.clone()` with its own `AnimationMixer` (Idle ↔ archetype walk clip ↔ Zombie Attack) + own PBR material
  (decayed tint, bump, roughness map, emissive eyes) plus archetype gear: brute pauldrons/back plate, spitter venom sacs,
  tyrant carapace + ember core.
- **3D Hero Preview**: purchase toasts collapse into a tiny pill hugging the bottom edge; never over the hero.
- **Licences**: see `LICENSES.md` (three.js r159 MIT · Polyy.AI 3D Zombies Pack CC0 1.0). Models total 6.99 MB.
- **Verification**: `docs/verify_result_local.json` and `docs/verify_result_live.json` (196/196 Playwright checks,
  mobile 390×844 + 360×800 + 412×915 + desktop 1280×720, 0 console errors, live GitHub Pages run included).

---

## v4.2 update (2027-01-01) — 1P Overwatch-style FPS, weapon tiers + SFX, LoL-paced ranked, nickname, friends / guilds / team battle, live ranking

### What is live in the local preview build (v4.2)

- **First-person POV is the default camera** (saved as `profile.settings.view = '1p'`). A `1P ▸ 3P` toggle chip in the
  combat HUD switches back to the third-person camera at any time (3P keeps the `mixamorigRightHand` two-bone-IK grip).
  - 1P camera: eye height `1.60`, FOV `74`, yaw/pitch driven by the player (`pitch` clamped to ±1.02 rad), the 3P hero
    body is hidden while in 1P so the camera never sees inside the helmet.
  - Controls — **mobile:** left joystick moves relative to the camera yaw (forward/strafe), dragging anywhere on the
    view rotates yaw/pitch, **FIRE** shoots down the centre crosshair, **SLASH** sweeps the katana, **DASH / OVERDRIVE**
    unchanged. **Desktop:** `WASD` move relative to the camera, mouse drag (or arrow keys) rotates the view, hold LMB
    or the FIRE button; no pointer lock. `1–4` swap weapons, `R` reload, `Q` overdrive, `E` slash, `Space` dash, `Esc` pause.
  - Hit detection: a real 3D ray from the camera through the centre crosshair against vertical enemy body cylinders,
    with a tight (~10.5°) aim-assist bend only when the centre ray misses. Hits pulse the crosshair hit-marker (`×`),
    `#hitVignette` rotates a red damage arc toward the attacker.
  - Viewmodel: camera-space gun rig (`CH.createViewGun`) for rifle / shotgun / rail pistol + katana, driven by
    breathing sway, walk/run bob, recoil kick + muzzle flash, reload tilt, slash sweep and live **weapon-tier glow**.
- **Weapon upgrades**: `LOADOUT` cards now show 10 level pips, a tier badge (`STD → MK.II → MK.III → MK.IV → APEX`,
  every 2 levels), a `BEFORE → AFTER (+n)` delta per stat and a `NEXT <tier> · LV.n` hint. Upgrading flashes/pulses
  the card, floats `UPGRADED! <tier> · LV.n` and fires the layered WebAudio `SFX.upgrade(level)` (metallic bolt lock-in
  click + ascending harmonic chime that thickens in chord and rises in pitch per tier). Insufficient scrap fires
  `SFX.error()` and shakes the card. The 3D weapon (3P gun, 1P viewmodel, katana edge) recolours its accent metal /
  optic / rail coils from matte steel → cobalt → amber → crimson → APEX magenta.
- **LoL-paced ranked**: `RANK_BANDS` in `02_data.js` + `C.rankedOutcome()` in `03_core.js`:
  | Tier band | Win gain | Loss |
  |---|---|---|
  | Iron / Bronze | +16–18 LP | −10 LP |
  | Silver / Gold | +14–16 LP | −12 LP |
  | Platinum / Emerald | +12–14 LP | −15 LP |
  | Diamond | +10–12 LP | −18 LP |
  | Master / Grandmaster / Challenger | +8–10 LP | −20 LP |

  Performance (combo + kills) picks the value inside the range, a win-streak bonus adds at most +2 LP, hard cap `+22`;
  0 LP is a soft floor at Iron IV. MMR, win rate, games played, win streak and recent match deltas (`+14 LP`) are shown
  on the result card and in Ranked HQ. Endless LP was cut to ≤18 LP per run so it cannot skip the ladder.
- **Tier difficulty**: `RANK_DIFF` scales Ranked Gauntlet (and Team Battle, one tier higher) combat —
  HP `×(1 + 0.09·tier)`, speed `×(1 + 0.03·tier)`, damage `×(1 + 0.05·tier)`, spawn count `×(1 + 0.07·tier)`, plus extra
  Sprinters/Spitters/Brutes earlier and a Challenger-wave boss. The active modifier is shown in the HUD (`GOLD · ×1.27 HP`).
- **Nickname**: `Account` modal → nickname editor (2–16 chars: letters, digits, Korean, `_`, space) validated with the
  same EN+KO `moderateMessage` filter; a one-time ✎ chip in the lobby top bar prompts new guests (skippable, never blocks
  play). The nickname is shown on the lobby badge, `[TAG]`-prefixed when in a guild, on the ranking row, pinned MY RANK
  card, guild roster, squad + guild chat sender and on the result card.
- **Social / team play — LOCAL PREVIEW only**: `RANKED HQ` now has `RANKING · FRIENDS · GUILD · SQUAD CHAT` tabs.
  Friends search/add/invite/remove runs over the 12 mock players in `MOCK_PLAYERS`; guilds can be created (name + 2–4 char
  `[TAG]`, profanity-checked) or joined from 3 `FEATURED_GUILDS`, with `LEADER / OFFICER / MEMBER` roles, a member roster,
  and a guild chat that runs every message through `moderateMessage`. **TEAM BATTLE** spawns 3 allied AI squadmates
  (`BOT-1..3`, rigged soldier hero models, teal ally markers + health ticks, `[ALLY] eliminated <enemy>` kill feed) in
  1P against 4 tougher waves with a shared team score and bonus Guild Points. All of this is simulated on-device and
  labelled `LOCAL PREVIEW · BOT SQUAD`; nothing here is a remote human.
- **Live ranking board**: `RANKING` has `GLOBAL / FRIENDS / GUILD` filters, rank position, `▲n / ▼n / —` movement vs the
  previous render, tier + division + LP, win rate in the pinned MY RANK card, and gentle rival LP ticks every 4 s while the
  board is open (`C.liveTick()`), labelled `LOCAL PREVIEW · LIVE TICK`.

### Supabase migration for real cross-device multiplayer (not yet wired in the preview)

```sql
-- =====================================================================
-- DEAD LINE: ZERO v4.2 — nickname, MMR, friends, guilds, guild chat,
-- live leaderboard. Run after the §2 schema. 10 tiers × 400 LP (100/div).
-- =====================================================================

-- ---------- profiles: custom nickname + MMR ---------------------------
alter table public.profiles
  add column if not exists nickname      text,
  add column if not exists nickname_set  boolean not null default false,
  add column if not exists mmr           int not null default 1000 check (mmr between 0 and 4000);

-- nickname rules: 2–16 chars, letters/digits/Korean/underscore/space; profanity is checked in the Edge Function
alter table public.profiles
  add constraint profiles_nickname_fmt
  check (nickname is null or (char_length(nickname) between 2 and 16 and nickname ~ '^[A-Za-z0-9_가-힣ㄱ-ㅎ ]+$'));

alter table public.ranked_stats
  add column if not exists win_streak   int not null default 0,
  add column if not exists best_streak  int not null default 0,
  add column if not exists rank_games   int not null default 0,
  add column if not exists guild_points int not null default 0;

-- ---------- friends (bidirectional, accepted immediately in preview) ---
create table public.friends (
  id          bigint generated always as identity primary key,
  user_id     uuid not null references public.profiles (id) on delete cascade,
  friend_id   uuid not null references public.profiles (id) on delete cascade,
  status      text not null default 'accepted' check (status in ('pending','accepted','blocked')),
  created_at  timestamptz not null default now(),
  unique (user_id, friend_id),
  check (user_id <> friend_id)
);
create index friends_user_idx on public.friends (user_id);

-- ---------- guilds / members / chat -----------------------------------
create table public.guilds (
  id          uuid primary key default gen_random_uuid(),
  name        text not null unique check (char_length(name) between 3 and 16),
  tag         text not null unique check (tag ~ '^[A-Z0-9]{2,4}$'),
  points      int  not null default 0 check (points >= 0),
  leader_id   uuid not null references public.profiles (id) on delete restrict,
  created_at  timestamptz not null default now()
);
create index guilds_points_idx on public.guilds (points desc);

create table public.guild_members (
  guild_id   uuid not null references public.guilds (id) on delete cascade,
  user_id    uuid not null references public.profiles (id) on delete cascade,
  role       text not null default 'member' check (role in ('leader','officer','member')),
  joined_at  timestamptz not null default now(),
  primary key (guild_id, user_id)
);
create index guild_members_user_idx on public.guild_members (user_id);

create table public.guild_messages (
  id          bigint generated always as identity primary key,
  guild_id    uuid not null references public.guilds (id) on delete cascade,
  user_id     uuid not null references public.profiles (id) on delete cascade,
  body        text not null check (char_length(body) between 1 and 140),
  created_at  timestamptz not null default now()
);
create index guild_messages_guild_idx on public.guild_messages (guild_id, created_at desc);

-- team battle results also carry the guild point award
alter table public.match_results drop constraint if exists match_results_mode_check;
alter table public.match_results
  add constraint match_results_mode_check check (mode in ('story','ranked','endless','team'));

-- ---------- RLS -------------------------------------------------------
alter table public.friends        enable row level security;
alter table public.guilds         enable row level security;
alter table public.guild_members  enable row level security;
alter table public.guild_messages enable row level security;

-- friends: only the two people involved can read/write their edge
create policy friends_read   on public.friends for select using (auth.uid() in (user_id, friend_id));
create policy friends_insert on public.friends for insert with check (auth.uid() = user_id);
create policy friends_update on public.friends for update using (auth.uid() in (user_id, friend_id));
create policy friends_delete on public.friends for delete using (auth.uid() in (user_id, friend_id));

-- guilds: public read (leaderboard / featured list); anybody can create; only the leader edits/deletes
create policy guilds_read   on public.guilds for select using (true);
create policy guilds_insert on public.guilds for insert with check (auth.uid() = leader_id);
create policy guilds_update on public.guilds for update using (auth.uid() = leader_id);
create policy guilds_delete on public.guilds for delete using (auth.uid() = leader_id);

-- guild_members: public read; you may add only yourself; leader/officer may change roles; you may leave yourself
create policy guild_members_read   on public.guild_members for select using (true);
create policy guild_members_join   on public.guild_members for insert with check (auth.uid() = user_id);
create policy guild_members_leave  on public.guild_members for delete using (auth.uid() = user_id);
create policy guild_members_role   on public.guild_members for update using (
  exists (select 1 from public.guild_members m
          where m.guild_id = guild_members.guild_id and m.user_id = auth.uid() and m.role in ('leader','officer'))
);

-- guild_messages: members of the same guild read; you post only as yourself (body moderation runs in an Edge Function trigger)
create policy guild_messages_read   on public.guild_messages for select using (
  exists (select 1 from public.guild_members m where m.guild_id = guild_messages.guild_id and m.user_id = auth.uid())
);
create policy guild_messages_insert on public.guild_messages for insert with check (
  auth.uid() = user_id and exists (select 1 from public.guild_members m where m.guild_id = guild_messages.guild_id and m.user_id = auth.uid())
);

-- ---------- live leaderboard view + query -----------------------------
create or replace view public.leaderboard as
  select p.id,
         coalesce(p.nickname, p.callsign) as name,
         p.emblem,
         coalesce(g.tag, null)            as guild_tag,
         s.lp,
         s.mmr,
         s.wins,
         s.losses,
         case when s.wins + s.losses = 0 then 0
              else round(100.0 * s.wins / (s.wins + s.losses))::int end as win_rate,
         s.win_streak,
         s.updated_at
  from public.ranked_stats s
  join public.profiles p on p.id = s.user_id
  left join public.guild_members gm on gm.user_id = p.id
  left join public.guilds g on g.id = gm.guild_id;

create index if not exists ranked_stats_lp_mmr_idx on public.ranked_stats (lp desc, mmr desc);

-- GLOBAL top 100 with rank + movement handled client-side against the previous snapshot
select name, emblem, guild_tag, lp, mmr, win_rate, rank() over (order by lp desc, mmr desc) as pos
from public.leaderboard order by lp desc, mmr desc limit 100;

-- FRIENDS board: me + accepted friends
select * from public.leaderboard where id in (
  select friend_id from public.friends where user_id = auth.uid() and status = 'accepted'
  union select user_id from public.friends where friend_id = auth.uid() and status = 'accepted'
  union select auth.uid()
) order by lp desc;

-- GUILD board: every member of my guild
select * from public.leaderboard where guild_tag = (
  select g.tag from public.guild_members m join public.guilds g on g.id = m.guild_id where m.user_id = auth.uid()
) order by lp desc;
```

#### Realtime design (replaces `C.liveTick()` / the local-preview mock data)

- Channel per board: `supabase.channel('leaderboard:global')` subscribing to `postgres_changes` on
  `public.ranked_stats` (`update`) and `public.profiles` (`update`). A payload patch updates the affected row in place
  and re-sorts; the `▲n / ▼n` indicator is the rank difference against the client's previous snapshot (same rule the
  preview uses).
- `leaderboard:friends:<uid>` and `leaderboard:guild:<guild_id>` channels use the same payload handler with an RLS
  `filter` so users only receive rows they are already allowed to read.
- `realtime.messages` / Presence channel `guild:<guild_id>` gives "online / in match" badges for the friends list
  (`presence_state` → ONLINE, `in_match` broadcast → IN MATCH).
- Guild chat: `postgres_changes` on `public.guild_messages` `insert` filtered by `guild_id`; the body is first posted
  through the `moderate-chat` Edge Function (same `moderateMessage` EN+KO dictionary as the client) so blocked messages
  never reach the table.
- Team Battle: replace `spawnAlly()` bots with `presence` + `broadcast` moves (`team:<lobby_id>`), server-authoritative
  damage in an Edge Function or RPC `submit_team_result(guild_points, score, waves)` that calls `add_guild_points`.

*The preview build ships none of the above network calls — everything social is local and clearly labelled LOCAL PREVIEW.*
