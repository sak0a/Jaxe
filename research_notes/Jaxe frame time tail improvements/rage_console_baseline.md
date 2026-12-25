# GTA 6 console rendering baseline and RAGE-on-PC frame-time behaviour (state: 25 December 2026)

Scope: (a) what "console quality" is for GTA 6 on Xbox Series X/S, PS5 and PS5 Pro; (b) what is publicly known about RAGE on PC (RDR2, GTA V Enhanced) and about the console build run through compatibility layers. Nothing here was measured by me. Every recommendation is a hypothesis.

Provenance tags used below:

- **[Rockstar]** statement by named Rockstar staff, relayed by an outlet (no Rockstar-hosted technical document was found).
- **[DF, secondary]** Digital Foundry measurement as reported by another outlet. The Digital Foundry pages and videos themselves could not be opened from this environment (digitalfoundry.net is blocked; YouTube is not readable), so every DF number below is second-hand.
- **[Datamine]** unofficial extraction of the per-console preset table by "Tex2" (GTAForums), relayed by outlets; the original Pastebin was deleted.
- **[Dev self-report]** numbers published by a port developer about their own build.
- **[Community]** forum/Reddit/X anecdote.
- **[Speculation]** opinion or prediction, not a measurement.
- **[Local]** what this repository's README.md / crates/jaxe-game/src/settings.rs say (the layer's own belief; not independent evidence about the console).

Access failures worth knowing: TechPowerUp (355004, 355211), TweakTown (114763, 114779) and Notebookcheck's datamine article returned HTTP 403; PC Gamer's GTA V Enhanced benchmark section was truncated. No VG Tech, NX Gamer or ElAnalistaDeBits analysis of GTA 6 surfaced in any search; all console measurements trace back to Digital Foundry.

---

## 1. Console baseline: what did technical analyses measure at launch and after patches?

### Takeaway
All four consoles target a fixed 30 fps with no performance mode. PS5 and Series X render 1440p and upscale to 4K with Rockstar's in-house TAA; PS5 Pro renders the same 1440p but reconstructs with PSSR2 and is the only console with ray-traced shadows; Series S renders 720p and upscales to 1080p with AMD FSR 4. Ray-traced global illumination and reflections are present on all four. No dynamic-resolution finding, no ambient-occlusion finding, no streaming/pop-in measurement and no post-patch re-analysis were found.

### Cited Findings

**Resolution and reconstruction**
- [Rockstar] PS5 and Series X: "we're upscaling a base resolution of 1440p to 4K using our in-house TAA solution." Series S: "we're starting from a base resolution of 720p, which is scaled to 1080p using AMD FSR Upscaling 4". PS5 Pro: "we're taking advantage of PSSR2 to upscale from a base resolution of 1440p to 4K." On all platforms the frame is composited with a 4K UI before presentation. Speakers: Jonathon Ashcroft (SVP Technology), Chris Oat (Technical Director, Engine and Graphics), Marc Chambers (Technology Production Director); published 18 Nov 2026 — [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/); same content relayed by [iXBT.games](https://ixbt.games/en/news/2026/11/18/rockstar-raskryla-texniceskie-podrobnosti-gta-vi-30-fps-na-vsex-konsoliax-razresenie-i-osobennosti-grafiki.html)
- [DF, secondary] DF "identified the apparent 1440p internal resolution by examining camera cuts" on PS5 and PS5 Pro; PS5 Pro output "looks remarkably close to native 4K"; tested over 50+ hours; game build not stated — [TwistedVoxel, 18 Nov 2026](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/)
- [DF, secondary] Series X ~1440p internal; Series S 720p internal reconstructed to ~1080p with FSR 4 — [GTA BOOM, 19 Nov 2026](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f); [GameGPU, 24 Nov 2026](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)
- Conflict (upscaler on PS5/Series X): two DF-derived write-ups call it a "softer spatial upscale" ([TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/), [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f)); Rockstar's own statement and two other DF-derived write-ups say TAA ([Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/), [Ubergizmo](https://www.ubergizmo.com/2026/11/does-gta-6-run-better-on-xbox-series-x-or-ps5-new-tests-reveal-all/)). Rockstar's statement is the stronger source.
- Conflict (FSR version on Series S): Rockstar's wording is "AMD FSR Upscaling 4" ([Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/)); the datamine and DF-derived reports say FSR 4.1 ([RockstarINTEL](https://rockstarintel.com/gta-vi-console-graphics-settings-revealed-in-detailed-comparison/), [Ubergizmo](https://www.ubergizmo.com/2026/11/does-gta-6-run-better-on-xbox-series-x-or-ps5-new-tests-reveal-all/)); a pre-launch article sourced only to an unofficial X account claimed FSR 4.1 libraries were absent from the release build ([GameGPU, 11 Nov 2026](https://en.gamegpu.com/news/igry/gta-6-na-xbox-series-vyjdet-bez-podderzhki-fsr-4-1-v-pervyj-den-reliza)) — unverified rumour.
- [Datamine] Upscale target is 4K on PS5 / PS5 Pro / Series X and 1080p on Series S; only Series S uses FSR — [RockstarINTEL, 25 Nov 2026](https://rockstarintel.com/gta-vi-console-graphics-settings-revealed-in-detailed-comparison/)

**Frame rate and frame-time consistency**
- [Rockstar] "we'd be targeting 30fps on this generation of hardware" — [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/). "completing the required work for every frame is only just possible within a ~33ms frame budget"; the PS5 Pro CPU is "not powerful enough to run the game's complex simulation at higher frame rates" (Marc Chambers) — [Push Square, 18 Nov 2026](https://www.pushsquare.com/news/2026/11/ps5-pro-is-not-powerful-enough-to-run-gta-6-at-60fps-rockstar-explains-frame-rate-decision)
- [DF, secondary] PS5 Pro: "almost flawless 30fps", only significant drop was to 24 fps in a deliberate explosion/vehicle stress test — [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/). Another DF-derived summary says the Pro "rarely dips to about 20 FPS" — [GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)
- [DF, secondary] Base PS5: small but noticeable drops in normal play; ~23 fps in a grenade-launcher/multi-explosion test, staying below 30 until the player left the area or died — [PC Guide](https://www.pcguide.com/news/gta-6-doesnt-maintain-a-steady-30-fps-benchmarks-show-but-its-hard-not-to-be-impressed-so-far/); "high 20s in heavy traversal and combat" — [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f)
- [DF, secondary] Series X: mostly 30; 25–29 fps in intense action, high-speed vehicle traversal and dense areas (crowded airport sequence named), occasionally near 20 during explosions — [Ubergizmo, 30 Nov 2026](https://www.ubergizmo.com/2026/11/does-gta-6-run-better-on-xbox-series-x-or-ps5-new-tests-reveal-all/); ~20–22 fps in the heaviest shootouts — [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f)
- [DF, secondary] Series S: mid-to-upper 20s in ordinary driving, mid-20s in most combat, ~20 or lower in heavy action — [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f); "about 15 FPS in intense combat" — [GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)
- [DF, secondary] Series X/S output 120 Hz VRR with low-frame-rate compensation below 48 fps, which hides sub-30 dips; base PS5 lacks this in the title; "the base PS5 drops frames more frequently than its competitor" — [Ubergizmo](https://www.ubergizmo.com/2026/11/does-gta-6-run-better-on-xbox-series-x-or-ps5-new-tests-reveal-all/). Partly at odds with the ~20–22 fps Series X worst case above (frequency of drops vs depth of the worst drop); the two are not strictly contradictory.
- [DF, secondary] Frame budgets discussed by DF: 33.3 ms (30 fps) is the target; 25 ms (40 fps) would need "a huge amount of optimization or cutbacks"; 60 fps "not viable"; the bottleneck is CPU (traffic, crowds, physics, systemic behaviour), not GPU — [GTA BOOM, 17 Nov 2026 (pre-launch DF Direct)](https://www.gtaboom.com/digital-foundry-closes-the-door-on-a-40fps-gta-6-on-ps5-pro-9bac)

**Ray tracing feature set**
- [Rockstar] RTGI on every platform, same core lighting solution: "we rebalance the RTGI features to achieve the best presentation based on each platform's capabilities"; Series S "memory pressure posed a bit of a challenge" — [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/)
- [DF, secondary] PS5 / Series X / Series S: ray-traced global illumination and ray-traced reflections; shadows are shadow maps ("high-quality shadow maps with variable penumbra" on PS5/Series X). PS5 Pro adds ray-traced shadows from sun and local lights, which remove blocky shadow-map edges — [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/); [GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)
- [DF, secondary] Known RT artefacts on console: noisy reflections on rough metallic surfaces; screen-space artefacts over some reflections — [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/)
- [Datamine] Per-console preset rows (Series S / Series X / PS5 / PS5 Pro): Global Illumination Medium / Medium / Medium / High; BVH Quality Low / High / High / Ultra; RT Directional Shadows Off / Off / Off / High; RT Local Shadows Off / Off / Off / High; RT LOD Light Shadows Off / Off / Off / true; Directional Shadows Medium / High / High / Low (RT active); Local Shadows Low / High / High / Low (RT active); Shadow Alpha Quality Low / Medium / Medium / High — [MP1st, 25 Nov 2026](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- [Datamine] "Reflection Quality" is Low on all four consoles; PS5 and Series X have full parity on every listed row — [RockstarINTEL](https://rockstarintel.com/gta-vi-console-graphics-settings-revealed-in-detailed-comparison/)
- Conflict (Pro reflections): a DF-derived summary says the Pro has "higher-resolution reflections" ([GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)); a datamine-derived summary says reflection quality matches PS5/Series X ([ChooseTV](https://www.choose.tv/us/news/gta-vi-on-ps5-pro-ps5-and-xbox-consoles-exact-graphics-settings-for-every-console-revealed_DZC)).
- Clarification: some outlets summarise the datamine as "ray tracing disabled" on PS5/Series X. In the table that refers to the three RT *shadow* rows; GI quality and BVH quality are still set (Medium / High), consistent with RTGI and RT reflections being on — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)

**Other preset rows (console = what must not be undercut)**
- [Datamine] Series X = PS5 = PS5 Pro unless noted: Texture Quality High; Texture Streaming / Timecycle Medium; Tessellation High; Hair Quality High; Hair GPU Budget / Simulation High; Particle Lighting High; Volumetrics Lighting Medium; Grass Shadows Medium; Terrain/Tree/Imposter Quality Medium; Terrain Shadow Quality Medium; Tinted Alpha Shadows true; Vehicle Max Textures / HD Count Ultra / 2; Weapon Max Textures Medium; Water Sim and Surface Waves High; AI High; Pedestrian and Vehicle Density High; Physics Quality High; Motion Blur Scale default (1.5 on Pro) — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- [Datamine] LOD Scale 1.0 on all platforms — [RockstarINTEL](https://rockstarintel.com/gta-vi-console-graphics-settings-revealed-in-detailed-comparison/)
- [Datamine] Value tiers seen: Low, Medium, High, Ultra; consoles sit mostly at Medium/High, so tiers above console exist in the build — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences); [Club386](https://www.club386.com/gta-vi-console-graphics-settings-leaked/)

**Series S cutbacks**
- [Datamine] Texture Quality Medium; Texture Streaming Low; manual mip bias -1.5; Grass LOD 0.8; Decoration Res Shift 1; Tessellation Low; Hair Quality Medium, Hair GPU Budget/Simulation Low; Particle Lighting Low; Volumetrics Low; Grass Shadows Low; Tinted Alpha Shadows false; Vehicle Max Textures Medium / HD count 0; Weapon Max Textures Low; Water Sim Medium, Water Tessellation Low; AI Medium; Pedestrian and Vehicle Density Medium; Physics Quality Medium; BVH Low — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- [DF, secondary] Series S keeps RTGI, RT reflections and strand hair; reduced shadow resolution, draw distance, cloud detail and hair complexity — [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f); [GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)

**Other**
- [DF, secondary] Strand-based hair on every NPC (DF suggests it is one reason there is no 60 fps mode); HDR in BT.2020 with 1,500-nit peak in testing — [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/)
- [DF, secondary] Developers reportedly plan to fix audio stuttering on Series S and may add VRR on PlayStation in later updates — [GameGPU](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi)
- [Community] Game version at the time of the 21 Nov frame-cap exploit reports: 01.002.001 — [Wccftech, 21 Nov 2026](https://wccftech.com/grand-theft-auto-vi-60-fps-xbox-series-x-glitch/)

**Comparison with the layer's own presets**
- [Local] README.md offers "Series X, Series S or PS5 Pro" profiles; the PS5 Pro profile loads "the game's built-in Pro graphics preset, including ray-traced sun, local and distant light shadows, while keeping the Series X hardware model". This matches the three datamined Pro-only rows (RT Directional, RT Local, RT LOD Light Shadows).
- [Local] settings.rs describes the title's own upscaler as rendering "at two thirds of the output size". 2/3 of 3840x2160 is 2560x1440 and 2/3 of 1920x1080 is 1280x720, matching Rockstar's 1440p-to-4K and 720p-to-1080p statements.
- [Local] README.md: with Series S and Upscaler "Game" at 1080p the layer uses "the game's built-in FSR4"; otherwise "the game's temporal upscaler". Matches the Rockstar statement (FSR on Series S only, TAA elsewhere).
- [Local] settings.rs exposes `rt_dynamic_shadows` ("Ray-traced moving shadows") and README.md has a troubleshooting row "Series X with RT sun and moving shadows on Profile". No public source lists an RT dynamic/moving-shadow row or any RT shadow on Series X. This is a discrepancy to resolve locally (see Gaps).
- [Local] README.md troubleshooting: "Ultra reflections already force High global illumination"; settings.rs: full-size reflections work "at global illumination quality High". The datamine has Reflection Quality Low and GI Medium on Series X.

### Inferences
- The Series X picture, which is the floor for this project, is: 2560x1440 internal, Rockstar TAA to 4K, RTGI at "Medium", BVH "High", RT reflections with "Reflection Quality Low", shadow maps at High (no RT shadows), textures High, density/AI/physics High, strand hair High, 30 fps cap with VRR/LFC. Anything at or above each of those rows is "at least console".
- The console's worst frame-time behaviour is CPU-side and scene-driven (explosions with many vehicles, heavy shootouts, fast driving, crowded interiors such as the airport), not a resolution problem: the PS5 Pro has a much faster GPU, the same 1440p base and the same 30 fps cap, and still dips in the same stress cases. The same scenes should be the ones that set 1% and 0.1% lows on PC.
- The apparent Pro-reflection conflict may be reconciled by reflections being traced at a size that depends on GI quality (the layer's own notes tie full-size reflections to GI High, and the Pro runs GI High). This is an inference from [Local] plus [Datamine], not a published fact.
- "1.0.2.1" in the layer's settings notes and "01.002.001" in press reports are probably the same build; not confirmed.
- On the Pro, shadow-map quality is deliberately *lowered* to Low because RT shadows replace them. Lowering shadow-map quality is therefore only console-equivalent when RT shadows are on.

### Gaps
- No primary Digital Foundry text or video could be read; all DF figures are second-hand and the game build DF tested is not stated anywhere.
- Dynamic resolution scaling: no source says whether any console build drops below 1440p/720p. Unknown.
- Ambient occlusion technique (RTAO vs screen-space) is not mentioned by Rockstar, DF-derived coverage or the datamine summaries. The layer's settings mention "screen-space reflection and occlusion" samples, which is not independent evidence.
- Resolution of RT effects (GI and reflection buffer sizes, ray counts, denoiser type) is unpublished.
- Anisotropic filtering level on console is unpublished.
- Texture streaming, pop-in and loading-time measurements: none found.
- No VG Tech, NX Gamer or ElAnalistaDeBits analysis found; no frame-time graphs or percentile data for any console.
- No post-patch analysis found; no patch notes found. "After patches" behaviour is unknown.
- Pre-release prediction pieces must not be used as baseline: for example a GameGPU article dated 24 May 2025 predicted dynamic 480p–720p on Series S, no ray tracing there, and 60/120 fps modes on other consoles; it states "official technical data is lacking" and is contradicted by the launch facts above — [GameGPU](https://en.gamegpu.com/news/igry/gta-6-na-konsolyakh-razreshenie-chastota-kadrov-i-grafika-na-ps5-series-x-s-i-ps5-pro)
- Whether the Series X profile ever enables RT sun/moving shadows (the [Local] README row) is unverified against the public datamine. Smallest check: dump the effective values of the RT shadow settings at boot under the Series X profile.

---

## 2. What has Rockstar published about the engine's rendering?

### Takeaway
Only launch-week interviews exist: a joint written technical Q&A given to Wccftech and comments to Push Square. I found no SIGGRAPH/GDC talk, paper, patent analysis or Rockstar-hosted technical post about GTA 6's renderer.

### Cited Findings
- [Rockstar] 30 fps was decided early; RTGI on all platforms with per-platform rebalancing; same core lighting solution on all consoles; pipeline built for HDR and SDR from the start; 4K UI composited on all platforms — [Wccftech, 18 Nov 2026](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/); [iXBT.games](https://ixbt.games/en/news/2026/11/18/rockstar-raskryla-texniceskie-podrobnosti-gta-vi-30-fps-na-vsex-konsoliax-razresenie-i-osobennosti-grafiki.html)
- [Rockstar] Lighting is calibrated to physical light-source characteristics with a physically based material library (skin, hair, clothing, car paint) and a camera/film-modelled post pipeline — [iXBT.games](https://ixbt.games/en/news/2026/11/18/rockstar-raskryla-texniceskie-podrobnosti-gta-vi-30-fps-na-vsex-konsoliax-razresenie-i-osobennosti-grafiki.html)
- [Rockstar] Marc Chambers: "GTA 6 pushes the current-generation console hardware to its absolute limits"; the frame's work "is only just possible within a ~33ms frame budget" — [Push Square](https://www.pushsquare.com/news/2026/11/ps5-pro-is-not-powerful-enough-to-run-gta-6-at-60fps-rockstar-explains-frame-rate-decision)
- [Rockstar] David Hynd (VP Technology): "The input controller is sampled as late as possible during the game update"; animations had "dead space" stripped and can be interrupted early. Input latency "vastly improved vs. Grand Theft Auto V and Red Dead Redemption 2" — [Push Square](https://www.pushsquare.com/news/2026/11/ps5-pro-is-not-powerful-enough-to-run-gta-6-at-60fps-rockstar-explains-frame-rate-decision); [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/)
- [Speculation, pre-release] Ex-Rockstar technical lead Obbe Vermeij (not on GTA 6) said in July 2025 the game "will likely be limited by both CPU and GPU" — [GTA BOOM, 28 Jul 2025](https://www.gtaboom.com/ex-rockstar-developer-reveals-the-real-reason-gta-6-may-not-hit-60-fps-b058)
- A search for a SIGGRAPH or GDC 2026 Rockstar talk on GTA VI rendering returned nothing beyond a community wiki's unsourced mention of a "GDC-adjacent presentation" on procedural generation — [search result: thegameswiki](https://thegameswiki.com/gta6/wiki/technology/diff) (unverified, low quality)

### Inferences
- Because input is sampled late in the game update, any layer-side frame queueing (extra buffered frames, late present) adds latency that the console build was designed to avoid; pacing changes should be checked for latency as well as tails.
- "Only just possible within ~33 ms" on an 8-core Zen 2 implies the simulation's worst-case CPU cost per frame is close to 33 ms at console clock speeds; a desktop CPU needs roughly 2x the console's effective per-frame throughput for a locked 60. That is consistent with the community numbers in section 5 (40s to 60 fps real frames on a 9800X3D).

### Gaps
- No Rockstar publication on BVH update strategy, denoising, ray budgets, the job system, streaming architecture or the TAA upscaler.
- Job listings and patents were not searched in depth; nothing relevant surfaced in general searches.

---

## 3. RAGE on PC: stutter causes and fixes in RDR2 and GTA V Enhanced, core scaling, high-frame-rate behaviour

### Takeaway
Documented RAGE PC tail problems fall into four groups: graphics backend (RDR2 Vulkan had far worse 1% lows than DX12 at launch), CPU topology edge cases (RDR2 stalls on 4- and 6-core CPUs), engine-internal waits that only bite above the console frame rate (audio/main-thread synchronisation in GTA V Legacy and Enhanced), and simulation code that is frame-rate dependent. GTA 6 on Xbox shows the last one directly: bypassing the 30 fps cap speeds the game up.

### Cited Findings

**RDR2 (2019 PC release)**
- KitGuru, 7 Nov 2019, RTX 2070 Super and RX 5700 XT at High settings: DX12 1% lows beat Vulkan by 16–17% (1080p) and 29–30% (1440p) in the built-in benchmark, and by 29–48% (1080p) and 53–58% (1440p) in real gameplay; Vulkan showed "noticeable stuttering"; averages differed by under 6%; the result did not depend on GPU vendor — [KitGuru](https://www.kitguru.net/gaming/dominic-moass/vulkan-vs-dx12-red-dead-redemption-2-pc-performance-analysis/)
- Update 1.14 (19 Nov 2019): "Improvements to address an issue that resulted in stalls on 4-core and 6-core CPUs"; NVIDIA hotfix driver 441.34 lists "[Red Dead Redemption 2] Vulkan: Stalling on some systems with 4-core and 6-core CPUs" — [Wccftech](https://wccftech.com/rdr2-update-1-14-pc/)
- Before the patch Rockstar offered a launch argument `-cpuLoadRebalancing` to rebalance workload across cores; current Rockstar support guidance is to remove any launch arguments — [Rockstar Support](https://support.rockstargames.com/en-US/articles/2v5wa21psSNMmxIWGyMGcW/graphics-stuttering-or-stalling-in-red-dead-redemption-2-on-pc); [KitGuru](https://www.kitguru.net/tech-news/james-dawson/rockstar-games-offers-a-temporary-workaround-for-red-dead-redemption-2-graphical-stutter-issue/)
- Frame-rate-dependent gameplay bugs fixed in 1.14: cores "draining at a faster rate than intended" and player weight decreasing too fast at high frame rates — [Wccftech](https://wccftech.com/rdr2-update-1-14-pc/)
- Overclock3D: RDR2 benefits from more cores/threads; a quad-core without SMT stuttered with poor 99th-percentile frame times — [Overclock3D](https://overclock3d.net/reviews/software/red-dead-redemption-2-pc-performance-review-and-optimisation-guide/5/). Guru3D saw almost no CPU scaling in GPU-bound tests — [Guru3D](https://www.guru3d.com/articles-pages/red-dead-redemption-2-pc-graphics-performance-benchmark-review,5.html) (both from search summaries; pages not opened)
- [Community] `asyncComputeEnabled` true in system.xml reported smoother on an RX 5700 XT; anecdotal — [Steam discussion](https://steamcommunity.com/app/1174180/discussions/0/2994292014280061413)

**GTA V Legacy and Enhanced**
- [Community/modder] RAGE has an "audio frame limiter" that effectively caps FPS at 188, and an `audioTimeout` audio/main-thread synchronisation that causes stutter above about 140 fps; further caps at 270 and 564 fps exist in `CSystem`. The author states the mod does not fix FPS-dependent physics (suspension glitch, cloth) — [gta5-mods, GTA V Audio Fixes by gogsi123](https://www.gta5-mods.com/scripts/gta-v-audio-fixes-removes-high-fps-stutters-and-the-188-fps-limit)
- [Community, measured with PresentMon/CapFrameX] GTA V Enhanced build 1.0.1158.13 on Ryzen 7 7800X3D + RTX 4090: 247 fps average uncapped but 99th-percentile interval 15.33 ms; with a 200 fps cap slow frames recurred about every 81 ms; Enhanced 251.9 fps average with 58.1 fps 1% low versus Legacy FiveM 331.8 average and 155.6 fps 1% low. Reporter traced it to the Enhanced audio command queue (two producer paths and one consumer poll using `Sleep(1)`); a proof-of-concept removing the waits went from ~260 to ~499 fps. No official fix; maintainers labelled it triaged — [citizenfx/rfc discussion 32](https://github.com/citizenfx/rfc/discussions/32)
- [DF, secondary] GTA V Enhanced's RTGI "is supposed to be quite well optimized for GPU, but it heavily loads the CPU"; on a Ryzen 3600 (console-class) frame rates "dropped to less than 50"; no frame-time or BVH detail given — [gamepressure, 17 Mar 2025](https://www.gamepressure.com/newsroom/experts-examined-gta-5-enhanced-they-think-rockstar-did-better-th/zf7b3c). A search summary of [Wccftech's piece](https://wccftech.com/grand-theft-auto-v-enhanced-edition-preview-grand-theft-auto-vi/) adds that the test was 1440p with DLSS Quality and missed a stable 60 fps (page not opened; DF video not opened)
- [Community] "Extended distance scaling" described as a CPU killer whose removal reduces stutter in GTA V Enhanced — [Steam discussion](https://steamcommunity.com/app/3240220/discussions/0/597394435107486672) (anecdotal; also a quality reduction)

**GTA 6: behaviour above the console frame rate**
- [Community] A Quick Resume exploit on Series X (game 01.002.001, 120 Hz display) removes the 30 fps cap; "the game speed is tied to animation", gameplay runs faster as frame rate rises, cutscenes stay correct — [Wccftech, 21 Nov 2026](https://wccftech.com/grand-theft-auto-vi-60-fps-xbox-series-x-glitch/)
- [Community] Fuzion Xbox Testing filmed it on Series X and S: frame rate "floats anywhere from the mid-40s to around 90" in a light indoor scene; "The game's simulation is tied to the frame rate, so the higher it climbs the faster everything moves"; open-world driving barely changes — [GTA BOOM, 23 Nov 2026](https://gtaboom.com/no-the-xbox-quick-resume-glitch-does-not-give-you-a-60-fps-gta-6-d0b0)
- [Community] Second Reddit tester: unlocked rate tends to fall back to and below 30 fps outdoors; heavy locations were crowded interiors (airport terminal) and areas with many animals — [GamingBolt, 23 Nov 2026](https://gamingbolt.com/gta-6-on-ps5-ps5-pro-and-xbox-series-x-what-does-more-power-actually-buy-you)
- [Local] settings.rs describes the title's `frame_rate` setting as "the frame interval it asks for and the least step of its game clock" and exposes 0/30/40/45/60/70/75/90/120/240.

### Inferences
- The Xbox speed-up plus the [Local] note fit one mechanism: the game clock advances by at least one "limit interval" per frame. Presenting faster than the title's own limit therefore speeds the simulation; raising the title's limit (as the layer does) shrinks the step. Running above 30 fps correctly depends on the title's limit and the layer's limiter agreeing every frame, and frame-time jitter around the limit can convert into simulation-rate jitter. This is an inference, not a published description of the timer.
- RAGE's audio/main-thread synchronisation has produced periodic slow frames in two generations of the engine once frame time gets short. If GTA 6 keeps a similar queue, its cost is set by how long a "1 ms" wait really takes on the host, which in a compatibility layer is the layer's own wait/timer implementation. Not confirmed for GTA 6.
- RAGE's RT path has historically put its cost on the CPU (BVH maintenance), which matches the datamined "BVH Quality" being one of only a few rows that differ between Series S (Low), Series X (High) and Pro (Ultra).
- The RDR2 backend lesson (identical averages, 16–58% different 1% lows) shows that for this engine the translation/driver layer, not the game, can dominate tails. It does not say which host API is better today.
- Core-count evidence is thin: RAGE needed patches for 4- and 6-core CPUs, and stuttered on 4 threads; nothing public shows how GTA 6's job system scales beyond the console's 8 cores/16 threads.

### Gaps
- No public documentation of GTA 6's task system, worker count selection or affinity behaviour.
- No public test of GTA 6 physics/animation correctness at 60/120 fps with the title's limit raised (only the uncapped exploit, which is a different condition).
- GTA V Enhanced frame-time graphs from DF and PC Gamer's benchmark numbers could not be read.
- RDR2 command-line options beyond `-cpuLoadRebalancing` (for example memory or streaming switches) were not found in reliable sources.

---

## 4. Streaming: how RAGE budgets streaming memory and what happens with more memory than the console

### Takeaway
Public evidence is limited to modding documentation for GTA V (fixed, conservative budgets that mods enlarge) and to the GTA 6 preset table, which shows streaming and texture budgets are preset-driven per console rather than derived from free memory. Nothing public describes GTA 6's streaming budget logic.

### Cited Findings
- [Community/modder] Stock GTA V has "just over 1.5GiB set aside for maxed out textures"; the Resource Adjuster mod roughly doubles it to about 3.5 GiB and also raises memory for map/prop streaming; author targets systems with 8 GB+ VRAM; unmaintained since Dec 2022; Enhanced support unconfirmed — [gta5-mods Resource Adjuster](https://www.gta5-mods.com/tools/resource-adjuster)
- [Community/modder] GTA V add-on content needs a modified `gameconfig.xml` to raise memory pool limits, with companion heap and packfile limit adjusters — [pnwparksfan/gameconfig](https://github.com/pnwparksfan/gameconfig) (search summary)
- [Datamine] GTA 6 has discrete budget-like preset rows: "Texture Streaming" (Low on Series S, Medium elsewhere), "Texture Quality", "Vehicle Max Textures / HD Count" (Medium/0 on Series S, Ultra/2 elsewhere), "Weapon Max Textures", "Hair GPU Budget" — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- [Rockstar] Memory was the main constraint on Series S — [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/)
- [Speculation] Bryan Heemskerk (art director, Massive Damage; not a Rockstar source) on the Broken Silicon podcast: consoles decompress assets in a hardware I/O block at almost no CPU cost, while on PC the CPU decompresses, which "acts like a four-to-five times performance stall"; he guesses ~120 fps standing still versus 30–40 fps when driving fast on an RTX 5090 + 9800X3D — [Wccftech, 9 Dec 2026](https://wccftech.com/grand-theft-auto-vi-drop-30-fps-high-end-pc-asset-decompression/)
- [Local] README.md: memory management "Auto" manages texture streaming against the Windows GPU budget and "adjusts detail under pressure"; "The expanded policy is experimental"; the layer can "reuse up to 64 MiB of prepared BC7 texture data".

### Inferences
- Since the title's budgets are preset rows sized for the consoles' shared memory pools (16 GB on Series X, 10 GB on Series S per public hardware specifications, not re-sourced here), a PC with 32 GB RAM and 16 GB VRAM will not automatically use the extra memory. Extra memory only helps if (a) the title's preset is raised or (b) the layer caches decoded/transcoded data beneath the title so that a re-request is cheap.
- The traversal problem and the memory headroom are two sides of one thing: the console pays almost nothing to re-decompress, so the title is free to evict aggressively; on PC every eviction that is later re-requested costs CPU decode time during exactly the fast-driving scenes that set the 1% lows.
- The layer's 64 MiB reuse figure is small next to typical PC RAM; that is a candidate, not a finding (the engine-code researchers should confirm what the cache actually covers).

### Gaps
- How GTA 6 decides eviction, how "Texture Streaming Medium" maps to bytes, and whether a higher tier exists and is safe, are not public.
- No measurement of GTA 6 streaming throughput or decode cost on PC from an independent tester.

---

## 5. Community reports: the console version on PC through compatibility layers

### Takeaway
Several layers run the Series X build on Windows (VIctory/cool_fox, larp/LarpCity, VODKA, CNF, Jaxe and Radeon-focused forks). Published numbers are mostly averages from developers or YouTube/X posts: roughly 40–60 real fps on top desktop CPUs, with 1% lows near or below 30 fps during driving. The limiters people name are fast-driving texture streaming, VRAM management on 8–12 GB cards, shader/pipeline compilation at start, and the CPU.

### Cited Findings
- [Dev self-report] VODKA v0.9.0-rc.4 (21 Dec 2026), RTX 3070 8 GB, Series S profile, 1080p output, DLSS Quality (1280x720 internal), no frame generation, no cap, night city test: 41.95 fps average, 99th-percentile frame time 32.88 ms, no hitches of 50 ms or more. rc.3 in a 180 km/h driving test: 43.28 fps average with 23.51 fps 1% low. Release notes credit a new default-on frame pacing system with +20–25% 1% lows, a reworked texture streaming path "to reduce hitches during fast driving", and better VRAM management on 8–12 GB cards; Radeon support experimental — [KeenGamer](https://www.keengamer.com/articles/news/gta-6-unofficial-pc-port-gets-major-performance-update-with-reduced-stuttering/)
- [Community] VODKA 0.7, RX 9070 XT 16 GB + Ryzen 7 9800X3D + 32 GB, 1080p, FSR 4.1, frame generation x2, ~1.5-minute city drive: 84–120 fps displayed, 42–60 real fps, frame times 16.6 ms (gas station) to 23.9 ms (heavy traffic); the 1% figure stayed at 28–30 fps (33.7–35.9 ms) for most of the drive and briefly 25 fps at the start — [GameGPU, 14 Dec 2026](https://en.gamegpu.com/news/igry/radeon-rx-9070-xt-vydala-do-120-fps-v-pk-versii-gta-6-s-tekhnologiej-fsr-4-1)
- [YouTube benchmark, secondary] MxBenchmarkPC on RTX 5080 with ray tracing: VODKA in the 40s at 4K with dips to high 30s in a GPU-limited test, upper 40s in a CPU-limited test; about 20% faster than its previous version and ahead of LarpCity; CPU not stated; no percentile data — [Wccftech, 15 Dec 2026](https://wccftech.com/grand-theft-auto-vi-unofficial-vodka-pc-port-20-performance-rtx-5080-ray-tracing/)
- [Dev documentation, secondary] VIctory/cool_fox v2026.12.02.01: dynamic GPU memory management with thresholds at 85% of the GPU budget (reduce spare buffers, temporary storage and texture prefetch) and 95% (more aggressive); on-demand texture allocation "saves up to 3 GB of VRAM"; static samplers created in a different order so the NVIDIA driver cache can reuse compiled pipelines ("in theory" less shader compilation at startup). A 128 ms to 67 ms GPU-time result on a 4 GB RTX 3050 laptop involved skipping ray-tracing preparation passes and is not like-for-like — [Notebookcheck, 4 Dec 2026](https://www.notebookcheck.net/Unofficial-GTA-6-PC-project-targets-crashes-on-16-GB-PCs-as-RTX-3050-performance-improves.1467191.0.html)
- [Community] A Victory fork for Radeon RDNA 2/3/4 added FSR 4 upscaling and frame generation on RX 6000/7000 with driver fallback; no performance data — [GameGPU, 30 Nov 2026](https://en.gamegpu.com/news/igry/v-porte-gta-6-dlya-videokart-amd-rx-6000-i-rx-7000-poyavilas-podderzhka-fsr-4)
- Upstream issue tracker (first page only; 310 open issues, all on that page opened 24 Dec 2026): #654 "Driving stutters on RX 9060 XT with XeSS 6x", #645 "Investigate a 291 ms frame at the start of the detached Series X benchmark", #651 "Missing GPU clock samples report 100% busy and can trigger RX 6000 Auto VRS", #674 "F1 names a CPU or GPU limit even at the frame cap or when both are busy", #656 "FSR reportedly stays inactive until Recommended settings are applied" — [JaxeMaster/Jaxe issues](https://github.com/JaxeMaster/Jaxe/issues)
- Context: a Take-Two GitHub takedown notice dated 15 Dec 2026 names the larp project (VODKA's parent), so some upstream references may disappear — [KeenGamer](https://www.keengamer.com/articles/news/gta-6-unofficial-pc-port-gets-major-performance-update-with-reduced-stuttering/)

### Inferences
- The one percentile pair available for driving (43 fps average vs 23.5 fps 1% low on VODKA rc.3) and the 9070 XT run (42–60 real fps vs 28–30 fps 1% figure) both show tails at roughly half to two thirds of the average during traversal. That ratio, not the average, is where these layers currently lose to the console's steady 33 ms.
- Two independent projects chose the same remedies: staged VRAM pressure handling and streaming rework for fast driving. That convergence is weak evidence that these are the dominant tail sources on 8–16 GB cards.
- Frame generation raises the displayed rate but the reported low stayed near 30 fps in the 9070 XT run; it does not address game-frame tails.
- Upstream issue #645 (a 291 ms frame at benchmark start) means the standard lap may carry a start-up outlier that dominates 0.1% lows; comparisons should check whether that frame is inside the measured window.

### Gaps
- No independent tester has published frame-time percentile data for any layer at the Series X profile on Radeon hardware.
- Only the first page of the upstream tracker was read; closed issues, PRs and discussions were not reviewed.
- Reports rarely state CPU, console profile, cache state or route, so cross-build comparisons are not matched.

---

## 6. What "better than console" means concretely on PC, and which options risk frame-time tails

### Takeaway
The cheapest gains over the Series X picture that do not load the CPU are reconstruction quality at the console's 1440p internal resolution, a stable cap above 30 fps and texture filtering. The PS5 Pro extras (RT shadows, GI High, BVH Ultra) and anything that raises streaming or simulation load are real quality gains but are the ones that threaten 1% and 0.1% lows.

### Cited Findings
- Console PS5/Series X reconstruct 1440p to 4K with in-house TAA; the Pro uses PSSR2 from the same base and DF-derived coverage calls the Pro image "remarkably close to native 4K" while the base consoles are "softer" — [Wccftech](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/); [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/); [GTA BOOM](https://www.gtaboom.com/digital-foundry-finds-that-gta-6-indeed-runs-best-on-ps5-pro-b72f)
- Pro-only rows: RT directional/local/LOD-light shadows, GI High, BVH Ultra, Shadow Alpha Quality High — [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- Rows where every console is below the top tier: Reflection Quality Low on all four; GI Medium on three; Texture Streaming Medium; Volumetrics Medium; Terrain/Tree/Imposter Medium — [RockstarINTEL](https://rockstarintel.com/gta-vi-console-graphics-settings-revealed-in-detailed-comparison/); [MP1st](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences)
- Console RT weaknesses a PC could improve: noisy reflections on rough metal, screen-space artefacts over reflections — [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/)
- [Speculation] Club386 argues high presets across the board plus better upscaling would look substantially better on PC but that the game is CPU-heavy, "so lowering graphics may not help frame rates much" — [Club386](https://www.club386.com/gta-vi-console-graphics-settings-leaked/)
- RAGE's RTGI cost sits on the CPU in GTA V Enhanced [DF, secondary] — [gamepressure](https://www.gamepressure.com/newsroom/experts-examined-gta-5-enhanced-they-think-rockstar-did-better-th/zf7b3c)
- [Local] README.md: for the PS5 Pro profile "Start at 1080p or 1440p because native 4K can run out of graphics memory."

### Inferences

Tail-neutral or tail-positive upgrades over Series X (GPU-constant cost, no CPU or streaming load):
- ML reconstruction (FSR 4.1 / XeSS / DLSS) from the console's 2560x1440 base instead of in-house TAA. Fixed per-frame GPU cost.
- Stable cap at 40/45/60 fps through the title's own limit with VRR. More than console by definition; improves consistency if the cap is sustainable in the worst scene.
- 16x anisotropic filtering (console level unknown, so this is "at least equal" only by assumption).
- Higher output resolution with the internal resolution held at 1440p or above.

Quality upgrades with tail risk (enable one at a time, with tests):
- BVH Ultra and GI High (Pro level): likely CPU-side BVH work; risk to CPU-limited 0.1% lows.
- RT shadows (Pro level): GPU and VRAM; risk of over-budget VRAM at 4K per the layer's own README.
- Reflection Quality above Low / full-size reflections: GPU and VRAM.
- Texture Streaming above Medium, higher texture caps: more bytes to decode and upload during traversal; direct risk to driving tails.
- Density / AI / physics above High: main-thread simulation; direct risk to worst-scene frame time.
- Internal resolution above 1440p: GPU-bound and VRAM; safe only with GPU headroom in the worst scene.

**Excluded: quality trade-off** (each would put the picture or simulation below the Series X console build):
- Series S profile or any of its rows (720p internal, Texture Quality Medium, Texture Streaming Low, mip bias -1.5, BVH Low, density/AI/physics Medium, hair Medium/Low, volumetrics Low). Note the published VODKA 0.9.0 benchmark used this profile.
- Global Illumination below Medium; BVH Quality below High; Reflection Quality cannot go below console (already Low) but disabling RT reflections is excluded.
- Skipping ray-tracing preparation passes (used in the VIctory RTX 3050 result).
- Lowering directional/local shadow-map quality below High while RT shadows are off (the Pro's Low shadow maps are only valid with RT shadows on).
- Pedestrian/vehicle density, AI or physics quality below High.
- Hair quality, hair GPU budget or hair simulation below High; disabling strand hair.
- Texture Quality below High, vehicle texture cap below Ultra/2, any positive or coarser mip bias, LOD scale below 1.0, tessellation below High.
- Internal resolution below 2560x1440 for a 4K output (below the console's base). For 1440p or 1080p displays the console-equivalent ratio is 2/3 per axis, but that is fewer absolute pixels than the console renders; treating it as "console quality" needs a side-by-side visual check and is excluded by default.
- GTA V-style advice carried over by analogy: turning off extended distance scaling, dropping RTGI a tier.
- Frame generation presented as a tail fix: it is not a quality reduction, but it does not change game-frame 1%/0.1% lows and adds latency; excluded as a *tail* remedy, not as a feature.
- Variable-rate shading or dropped draws/dispatches under load, unless shown visually identical to console.

### Gaps
- No published cost breakdown (CPU ms / GPU ms / VRAM) for any GTA 6 setting tier on PC.
- Console anisotropic filtering, AO method and RT buffer resolutions unknown, so "equal to console" for those rows cannot be proven from public data.

---

## Console quality baseline

Values are launch-build (November 2026). "DF" = Digital Foundry as reported second-hand. "DM" = unofficial Tex2 datamine. "R*" = Rockstar statement via Wccftech/Push Square. Sources are in section 1.

| Item | Series S | Series X | PS5 | PS5 Pro | Provenance |
|---|---|---|---|---|---|
| Internal resolution | 1280x720 | 2560x1440 | 2560x1440 | 2560x1440 | R*, DF |
| Output | 1080p (4K UI composite) | 4K | 4K | 4K | R* |
| Reconstruction | AMD FSR 4 (4.1 per DM/DF reports) | Rockstar in-house TAA | Rockstar in-house TAA | PSSR2 | R*; version conflict noted |
| Dynamic resolution | Unknown | Unknown | Unknown | Unknown | No source |
| Frame-rate target | 30 fps | 30 fps | 30 fps | 30 fps | R* |
| Measured typical | mid-to-upper 20s driving | mostly 30; 25–29 in action/fast driving | mostly 30; high 20s in heavy traversal/combat | near-locked 30 | DF |
| Measured worst | ~15–20 fps heavy combat | ~20–22 fps heaviest shootouts/explosions | ~23 fps explosion stress, sustained | 24 fps explosion stress (one report ~20) | DF |
| VRR | 120 Hz VRR + LFC | 120 Hz VRR + LFC | none in this title | none in this title | DF |
| RT global illumination | Yes, GI Medium | Yes, GI Medium | Yes, GI Medium | Yes, GI High | R*, DM |
| RT reflections | Yes | Yes | Yes | Yes (reported higher resolution) | DF; Reflection Quality Low on all (DM) |
| BVH quality | Low | High | High | Ultra | DM |
| RT shadows (sun / local / LOD lights) | Off | Off | Off | High / High / on | DM, DF |
| Shadow maps (sun / local) | Medium / Low | High / High | High / High | Low / Low (RT replaces) | DM |
| Ambient occlusion | Unknown | Unknown | Unknown | Unknown | No source |
| RT artefacts noted | not reported separately | noisy rough-metal reflections; screen-space artefacts | same | same | DF (PS5/Pro) |
| Texture quality / streaming | Medium / Low, mip bias -1.5 | High / Medium | High / Medium | High / Medium | DM |
| Vehicle textures (max / HD count) | Medium / 0 | Ultra / 2 | Ultra / 2 | Ultra / 2 | DM |
| Hair (quality / GPU budget and sim) | Medium / Low | High / High, strand-based on all NPCs | High / High | High / High | DM, DF |
| Tessellation | Low | High | High | High | DM |
| Volumetric lighting | Low | Medium | Medium | Medium | DM |
| Particle lighting | Low | High | High | High | DM |
| Density / AI / physics | Medium | High | High | High | DM |
| Water sim / waves | Medium | High | High | High | DM |
| LOD scale | 1.0 (grass 0.8) | 1.0 | 1.0 | 1.0 | DM |
| Motion blur scale | default | default | default | 1.5 | DM |
| HDR | not reported | not reported | BT.2020, 1,500-nit peak | BT.2020, 1,500-nit peak | DF |
| Anisotropic filtering | Unknown | Unknown | Unknown | Unknown | No source |
| Streaming / pop-in / load times | Unknown | Unknown | Unknown | Unknown | No source |
| Known hot spots | heavy combat, driving | explosions with many vehicles, heavy shootouts, fast driving, crowded airport interior | same, more frequent | explosion stress only | DF, community |

Project floor (Series X column): 2560x1440 internal for 4K output, temporal reconstruction at least as good as in-house TAA, GI Medium, BVH High, RT reflections on, shadow maps High, textures High, strand hair High, density/AI/physics High, LOD 1.0, 30 fps with correct game speed.

---

## Candidates

All rows are unverified hypotheses. Ranking is by expected effect on 1% and 0.1% lows for a Radeon desktop at the Series X profile or above. "Tail effect" is qualitative; no numeric gain is claimed. Every test should use the same route, driver, cache state and worker count, and report tails, stability and a separate visual check.

| Rank | Candidate | Mechanism | Source | Expected tail effect (confidence) | Quality impact | Risk | Smallest confirming test |
|---|---|---|---|---|---|---|---|
| 1 | Make traversal streaming cheap: keep asset decode/upload from competing with the title's simulation threads, and spend spare PC RAM on a larger decoded-asset reuse cache | Consoles decompress in hardware; on PC the CPU does it during fast driving, contending with game logic. Title evicts as if re-decode were free | [Wccftech/Heemskerk (speculation)](https://wccftech.com/grand-theft-auto-vi-drop-30-fps-high-end-pc-asset-decompression/); [KeenGamer: VODKA 43.3 avg vs 23.5 1% low driving, streaming rework](https://www.keengamer.com/articles/news/gta-6-unofficial-pc-port-gets-major-performance-update-with-reduced-stuttering/) | Large in driving scenes (medium) | Neutral to positive (fewer late textures) | RAM growth; throttled decode could delay textures | High-speed route, A/B reuse-cache size and decode-worker count/affinity; compare 1%/0.1% lows, count of intervals >= 50 ms attributed to storage/residency, and late-texture count |
| 2 | Hold VRAM under the OS budget with staged, quality-neutral trimming (prefetch and spare buffers first) and on-demand allocation | Over-budget VRAM forces paging and re-streaming; consoles never exceed their fixed pool. Two other layers added 85%/95% thresholds and on-demand allocation (up to 3 GB saved) | [Notebookcheck](https://www.notebookcheck.net/Unofficial-GTA-6-PC-project-targets-crashes-on-16-GB-PCs-as-RTX-3050-performance-improves.1467191.0.html); [KeenGamer](https://www.keengamer.com/articles/news/gta-6-unofficial-pc-port-gets-major-performance-update-with-reduced-stuttering/); [Rockstar on Series S memory](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/) | Large on 8–12 GB cards, small at 16 GB+ (medium) | Neutral only if texture tier is never cut below console High | Over-eager trimming causes re-stream hitches | Same route at Series X profile, 1440p, on 8/12/16 GB cards; log VRAM vs budget and tails with the policy on/off; confirm texture tier unchanged in stills |
| 3 | Cap through the title's own frame-rate limit at a rate the CPU sustains in the worst scene, with VRR; keep title limit and layer limiter in agreement | The game clock's least step follows the title's limit (local note); uncapped or mismatched limits give variance and can alter game speed (Xbox exploit). Another layer credits pacing with +20–25% 1% lows | [GTA BOOM (speed tied to frame rate)](https://gtaboom.com/no-the-xbox-quick-resume-glitch-does-not-give-you-a-60-fps-gta-6-d0b0); [KeenGamer (pacing claim, dev self-report)](https://www.keengamer.com/articles/news/gta-6-unofficial-pc-port-gets-major-performance-update-with-reduced-stuttering/); [Push Square (33 ms budget)](https://www.pushsquare.com/news/2026/11/ps5-pro-is-not-powerful-enough-to-run-gta-6-at-60fps-rockstar-explains-frame-rate-decision) | Medium to large on p99/p99.9 frame time; average falls to the cap (medium) | None; above console if cap > 30 | Wrong game speed or added latency if limits disagree | Standard lap at cap 0 vs 45 vs 60: p99/p99.9 frame time, and time one in-game hour plus a fixed animation to prove game speed is unchanged |
| 4 | Check the real duration of the title's short waits (audio/main-thread sync) and the host timer resolution | RAGE audio queue uses 1 ms sleeps and an audio/main sync that produced periodic slow frames in GTA V Legacy and Enhanced once frames got short. In a layer, the layer's wait implementation sets the real cost | [citizenfx/rfc discussion 32](https://github.com/citizenfx/rfc/discussions/32); [gta5-mods Audio Fixes](https://www.gta5-mods.com/scripts/gta-v-audio-fixes-removes-high-fps-stutters-and-the-188-fps-limit) | Medium at 60–120 fps if present; none if absent (low: unconfirmed for GTA 6) | None if audio stays in sync | Audio dropouts or desync | Histogram requested vs actual duration of all title waits requested <= 2 ms over one lap; if actual is > 2x requested, A/B high-resolution timers and compare periodic slow-frame cadence |
| 5 | Pipeline readiness: precompile, order pipeline/sampler creation for driver-cache hits, rank by observed waits | First-visit compilation stalls frames; another layer reordered static sampler creation so the driver cache reuses pipelines | [Notebookcheck](https://www.notebookcheck.net/Unofficial-GTA-6-PC-project-targets-crashes-on-16-GB-PCs-as-RTX-3050-performance-improves.1467191.0.html) | Medium on first-visit hitches, none when warm (medium) | None | Longer start-up; stale cache after driver update | Cold-cache vs warm-cache lap; count spikes >= 50 ms attributed to pipeline waits; then repeat on a second Radeon generation |
| 6 | Keep BVH Quality at console High unless CPU headroom is proven; treat Ultra (Pro) as optional | RAGE RT cost has been CPU-side (BVH maintenance) in GTA V Enhanced; BVH tier is one of the few rows differing per console | [MP1st datamine](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences); [gamepressure (DF on GTA V Enhanced)](https://www.gamepressure.com/newsroom/experts-examined-gta-5-enhanced-they-think-rockstar-did-better-th/zf7b3c) | Medium on CPU-limited tails (low to medium) | Equal to Series X/PS5; below PS5 Pro | Under-detailed distant RT geometry vs Pro | BVH High vs Ultra on the lap: CPU prepare time and 0.1% lows, plus fixed-camera stills of distant reflections/GI |
| 7 | Core topology: keep layer workers off the cores the title's job system uses; test a console-like 8c/16t view on CPUs with more or asymmetric cores | RAGE needed fixes for 4- and 6-core stalls and stuttered on 4 threads; title is tuned to 8 Zen 2 cores with the sim barely fitting 33 ms | [Wccftech RDR2 1.14](https://wccftech.com/rdr2-update-1-14-pc/); [Rockstar Support](https://support.rockstargames.com/en-US/articles/2v5wa21psSNMmxIWGyMGcW/graphics-stuttering-or-stalling-in-red-dead-redemption-2-on-pc); [Overclock3D](https://overclock3d.net/reviews/software/red-dead-redemption-2-pc-performance-review-and-optimisation-guide/5/) | Medium on 6-core, hybrid and dual-CCD CPUs; small on 8-core single-CCD (low) | None | Starving streaming/compile workers | Lap with process affinity limited to one 8c/16t group vs all cores, and with layer workers pinned away from title workers; compare 0.1% lows and busiest-thread load |
| 8 | Exclude or separately report the start-up outlier in the benchmark window | Upstream reports a 291 ms frame at the start of the Series X benchmark; one such frame can set the 0.1% low for a short run | [JaxeMaster/Jaxe issue list (#645)](https://github.com/JaxeMaster/Jaxe/issues) | Changes the measured 0.1% low, not the experience (medium) | None | Hiding a real first-frame hitch | Re-run the lap with the first N seconds reported separately; see whether rankings of other candidates change |
| 9 | Replace in-house TAA with ML reconstruction at the console's 1440p base (quality-up, tail-neutral) | Fixed per-frame GPU cost, no CPU or streaming load; console base PS5/Series X image is described as soft, Pro (PSSR2) as near-4K | [Wccftech (R* statement)](https://wccftech.com/grand-theft-auto-vi-amd-fsr-4-xbox-series-s-ray-tracing/); [TwistedVoxel](https://twistedvoxel.com/gta-6-ps5-pro-vs-ps5-performance-analysis/) | Neutral (medium) | Better than Series X, comparable approach to Pro | Ghosting/disocclusion artefacts specific to the upscaler; VRAM for the model | Fixed-camera stills and a motion clip vs title TAA at identical internal resolution; GPU ms delta and tails unchanged |
| 10 | Pro extras one at a time: RT shadows, GI High, higher reflection quality (quality-up, tail-negative) | Adds GPU and VRAM load; the layer's README warns the Pro profile can exhaust VRAM at native 4K | [MP1st datamine](https://mp1st.com/news/report-gta-6-graphical-settings-for-consoles-leak-out-revealing-platform-differences); [GameGPU (DF)](https://en.gamegpu.com/news/igry/bazovye-ps5-i-xbox-series-x-pokazali-pochti-odinakovuyu-grafiku-v-grand-theft-auto-vi) | Negative unless GPU and VRAM headroom exists in the worst scene (medium) | Above Series X, up to Pro level | VRAM over-budget turns into candidate 2's problem | Enable each alone on the lap; accept only if p99.9 frame time and VRAM-vs-budget stay within noise of the Series X profile |
| 11 | Guard, not a speed-up: verify simulation correctness at each supported cap | RAGE has shipped frame-rate-dependent gameplay bugs (RDR2 cores/weight, GTA V physics above ~120 fps); GTA 6 speeds up when its cap is bypassed | [Wccftech RDR2 1.14](https://wccftech.com/rdr2-update-1-14-pc/); [gta5-mods Audio Fixes (author notes)](https://www.gta5-mods.com/scripts/gta-v-audio-fixes-removes-high-fps-stutters-and-the-188-fps-limit); [Wccftech Xbox exploit](https://wccftech.com/grand-theft-auto-vi-60-fps-xbox-series-x-glitch/) | None directly; protects against a "faster" build that is really a faster clock (high) | Prevents below-console simulation fidelity | None | At 30/60/120: time an in-game hour, a fixed vehicle 0–100 run and a fixed animation; all must match the 30 fps values |
