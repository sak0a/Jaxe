# DXR best practice for stable frame times (state: 2026-12-25)

Scope: what makes DXR workloads hitch, the established ways to smooth them, quality-preserving or quality-raising options, and which of these the layer already applies. Nothing here was measured in this container. Every candidate is a hypothesis. Measured numbers are quoted only with their source, whose measurement it is and the hardware.

Conventions used below:
- "Local:" findings cite repository-relative paths (read at commit `ea616ed`). They describe code, not runtime behaviour.
- "(search summary, page not opened)" marks a statement taken from a search-engine summary of a page I could not or did not open. Treat these as leads.
- Protocol references are to `.agents/skills/jaxe-performance/references/protocol.md` (ABBA blocks A1 B1 B2 A2 / A3 B3 B4 A4, `present_us` percentiles, hitch counts at >=50/100/500 ms, `compare.py --variable`).

---

## 1. BLAS: build flags, compaction, batching, budgets, async, pooling, serialisation, sharing

### Takeaway
Spec and vendor guidance agree: static geometry gets `PREFER_FAST_TRACE` plus compaction, deforming geometry gets `ALLOW_UPDATE`, builds are batched without barriers between them and spread across frames, and optional work such as compaction is capped per frame. `PREFER_FAST_TRACE` is the costly flag at build time (spec rule of thumb: 2-3x default build time), so on a streaming burst it is the flag most likely to become a hitch, and serialised structures can be reloaded from disk only on the same device and driver.

### Cited Findings

Build flags
- DXR spec rule of thumb for `PREFER_FAST_TRACE`: "the implementation should take about 2-3 times the build time than default in order to get better tracing performance", and "This flag is recommended for static geometry in particular". For `PREFER_FAST_BUILD`: "about 1/2 to 1/3 the build time than default at a sacrifice in tracing performance". The two flags exclude each other. — [DXR functional spec, v1.52 dated 12/8/2026](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- The spec's flag-choice table: fast build without update = "Fully dynamic geometry like particles, destruction, changing prim counts ... where per-frame rebuild is required"; fast build + update = "Lower LOD dynamic objects"; fast trace without update = "Default choice for static level geometry"; fast trace + update = "Hero character, high-LOD dynamic objects that are expected to be hit by a significant number of rays". — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- `ALLOW_UPDATE` "may result in increased memory consumption, build times and lower raytracing performance"; `PERFORM_UPDATE` "is faster than a full build, but can negatively impact raytracing performance, especially if the positions of the underlying objects have changed significantly". — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- `MINIMIZE_MEMORY`: "Use only when under general mem pressure ... Usually costs build and trace perf." — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- NVIDIA (Juha Sjoholm, Jul 25, 2022): "For static BLASes, use the `PREFER_FAST_TRACE` flag"; for dynamic BLASes choose between fast trace, fast build or neither and profile; for unpredictable deformation "omit the `ALLOW_UPDATE` flag when building the BLAS and always just rebuild it"; "Reuse the old BLAS when possible"; "Update the BLAS only for visible objects"; "Consider rebuilding updated BLASes periodically". — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- AMD (RDNA Performance Guide, originally posted March 22, 2023): "Smaller BVHs are always better. Use high-quality build flags wherever you can. Don't rebuild dynamic geometry every frame and only rebuild or refit the LODs you need." — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- AMD (RRA article, Sept 15, 2022): update mode is good for smooth deformation and bad for "tearing" deformation (a door opening produced a region costing about 1100 traversal steps); "One possible solution is to rebuild every n frames and update all the other frames." — [AMD: Improving raytracing performance with RRA](https://gpuopen.com/learn/improving-rt-perf-with-rra/)

Compaction workflow and timing
- Spec: `ALLOW_COMPACTION` is "generally a good idea ... on all static geometry to reclaim (potentially significant) amounts of memory"; for geometry rebuilt every frame "there's generally no benefit". Specifying it "may increase pre-compaction acceleration structure size" and build time. — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- NVIDIA (Jiho Choi, May 20, 2021) workflow: build with `ALLOW_COMPACTION`, emit the compacted size, read it back after the GPU finishes ("There could be a couple of frames of delay for reading the size"), allocate at that size, copy with `COPY_MODE_COMPACT`, destroy the source once no in-flight work uses it. "Limit your per-frame BLAS compaction count based on your frame budget." The source BLAS stays usable for tracing while it is being compacted. "I don't recommend using compaction on particles and exploding meshes"; do not add the flag to BLASes that will not be compacted because "adding this flag isn't free". — [NVIDIA: Tips: Acceleration Structure Compaction](https://developer.nvidia.com/blog/tips-acceleration-structure-compaction)
- Measured savings, NVIDIA's measurements on NVIDIA RTX 3000 series GPUs, model not stated (Jul 19, 2021): Zero Day (10,740 BLAS) 458.9 MB to 208.3 MB; Emerald Square (281 BLAS) 189.7 MB to 106.1 MB; Sun Temple (1,056 BLAS) 45.8 MB to 20.7 MB; compaction reduced acceleration structure memory by 52% on average (standard deviation 2.8%) across its six test scenes. The same post says buffer allocation alignment is "at a minimum of 64 KB" while acceleration structures need only 256 B, so sub-allocating small BLASes saved 71.3 MB in Zero Day. — [NVIDIA: Reducing AS memory with RTXMU](https://developer.nvidia.com/blog/reducing-acceleration-structure-memory-with-nvidia-rtxmu/)
- Shipped-title data point, NVIDIA's measurement on an RTX 5080 (Louis Bavoil, May 15, 2025): Indiana Jones and the Great Circle compacted dynamic-vegetation BLASes built with `PREFER_FAST_BUILD | ALLOW_UPDATE | ALLOW_COMPACTION` (never rebuilt afterwards, only refitted); total BLAS memory went from 1027 MB to 606 MB in the Peru scene (26.9M triangles). — [NVIDIA: Path tracing optimizations in Indiana Jones (OMM and compaction)](https://developer.nvidia.com/blog/path-tracing-optimizations-in-indiana-jones-opacity-micromaps-and-compaction-of-dynamic-blass)

Batching, budgets, amortisation, async
- NVIDIA (2022): "Batch vertex deformations and BLAS builds", avoid barriers between consecutive builds, each build needs its own scratch memory, use one global UAV barrier before the TLAS build, "Distribute rebuilds over frames" (to avoid stuttering from many rebuilds in one frame), and "Consider async compute for AS building". "Pool small allocations": "BLASes can be small, sometimes only a few kilobytes". — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- NVIDIA's older RTX best-practices post gives a budget of at most about 2 ms for acceleration structure build/update "via pruning and selective updates" and suggests moving build/update to an async compute queue (search summary, page not opened). — [NVIDIA RTX best practices](https://developer.nvidia.com/blog/rtx-best-practices/)
- DXR builds, post-build info and copies "Can be called on graphics or compute command lists but not from bundles." — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- Unreal Engine 5.9 exposes per-frame budgets for dynamic geometry: `r.RayTracing.DynamicGeometry.MaxUpdatePrimitivesPerFrame` (suggested start roughly 10k-30k triangles per frame; the 60 fps console config uses 20000), `r.RayTracing.DynamicGeometry.PriorityBasedUpdate` (priority by camera distance and frames since last update), and `r.RayTracing.Scene.UseTracingFeedback` (only geometry hit by rays is updated). BLAS residency: `r.RayTracing.UseReferenceBasedResidency` keeps only BLAS referenced by the TLAS resident and evicts others over a budget set with `r.RayTracing.ResidentGeometryMemoryPoolSizeInMB`. — [UE 5.9 ray tracing performance guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine)
- AMD tiling rule relevant to pooling: "Never place high traffic resources in Tiled/Sparse (e.g. render targets, depth targets, UAVs/storage buffers, acceleration structures)". — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Serialising to disk and driver constraints
- Spec: serialisation produces "a (still) opaque format that tools (or an app) can store to a file"; the deserialised result "functions as the original did when serialized, and is the same size or smaller ... This only works on the same device / driver that the serialization was performed on." — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- Spec on `CheckDriverMatchingIdentifier()`: for data serialised with `COPY_MODE_SERIALIZE`, "likely from a previous execution of the application", it "reports the compatibility of the serialized data with the current device/driver". Return values: `COMPATIBLE_WITH_DEVICE`, `UNSUPPORTED_TYPE`, `UNRECOGNIZED`, `INCOMPATIBLE_VERSION`, `INCOMPATIBLE_TYPE`. Drivers that support ray tracing must recognise the acceleration-structure type. — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- An NVIDIA developer-forum poster says loading prebuilt acceleration structures from disk may be slower than rebuilding on current GPUs (OptiX context; search summary, thread not opened, and the summary did not tie the statement to this thread explicitly, so treat the link as a lead). — [NVIDIA forum thread](https://forums.developer.nvidia.com/t/accessing-bvh-structure/63996)

Sharing across instances and LODs
- NVIDIA: "Instantiate BLASes when possible", "Use appropriate Level of Detail (LOD) for instances". — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- AMD: put multiple materials in one BLAS as multiple geometries; splitting into more BLASes lengthens TLAS build time and can raise traversal cost through instance overlap. — [AMD: Improving raytracing performance with RRA](https://gpuopen.com/learn/improving-rt-perf-with-rra/)
- DXR tier 2.0 (preview, Agility SDK 1.722-preview, Oct 28, 2026) adds Clustered Geometry: "applications can assemble different sets of existing CLAS rather than rebuild from triangles", which the post aims at streaming and level-of-detail workloads; "Clustered geometry does not support refits, intentionally". Microsoft's own test on a Radeon RX 9070 in its sample: per-frame acceleration structure build 788 ms to 3.11 ms, 1.2 to 79 FPS, memory 7,519 MiB to 774 MiB; Microsoft says games should not assume gains of this size. Preview requires Windows Developer Mode. — [Microsoft DirectX blog: CLAS/PTLAS preview](https://devblogs.microsoft.com/directx/clas-ptlas-preview/); [AMD Agility SDK post, Nov 3, 2026, updated Dec 3, 2026](https://gpuopen.com/learn/amd-directx12-agility-sdk-october-2026/)

Local state (code reading)
- Local: host flags are the title's by default. `JAXE_RT_FAST_TRACE=1` puts `PREFER_FAST_TRACE` on top levels and on bottom levels built without `ALLOW_UPDATE`; `all`, `blas`, `tlas_fast` are the other modes. The rewrite is applied in the shared path that prebuild and build both use. — `crates/jaxe-gpu/src/rtfast.rs:1-19, 69-97`
- Local: the launcher sets `JAXE_RT_FAST_TRACE=1` on its `$rdna` preset and its help text calls 1 "fast tracing (RX 9000 default)" and says "blas and tlas_fast were slower on RX 9000 in tests" (project's own statement, no data attached). The Radeon lighting profile forces `RT_FAST_TRACE` and `ASYNC_COMPUTE` to 0. — `release/jaxe.ps1:1796, 9283, 901`
- Local: a rehydrate (the console's load of a prebuilt structure) is "a full build from the call's geometry descriptions ... with scratch of the layer's own", recorded on the host list of the title's list at the call. I found no build budget, deferral or amortisation in `rt.rs`. — `crates/jaxe-gpu/src/rt.rs:5-6, 26-28, 3019-3067`
- Local: static reuse (`JAXE_STATIC_BLAS_REUSE`, on unless set off, off in diagnostics builds) skips a rehydrate when the recipe is identical, the earlier build has been submitted and finished, and its sources are unchanged; adjacent duplicates in one call are dropped. — `crates/jaxe-gpu/src/rt/static_reuse.rs:61-66, 142-161`; `crates/jaxe-gpu/src/rt.rs:2981-3058`
- Local: a prebuilt structure's record ends "when the streamed memory its address lies in is taken back". — `crates/jaxe-gpu/src/rt.rs:46-52`
- Local: builds of one call run without barriers unless one depends on another (`hazard`); positively identified Navi 2x adapters group at most four builds. — `crates/jaxe-gpu/src/rt.rs:22-25, 310-330, 615-617`
- Local: the layer's scratch for a rehydrate call is one buffer sized to the call; an idle pool keeps at most 32 buffers / 32 MiB and reuses a buffer only on an exact size match. The decoded-input buffer and each top level's instance-description buffer are allocated per call. `buffer()` takes a piece of a layer heap and falls back to `CreateCommittedResource`. — `crates/jaxe-gpu/src/rt.rs:4126-4154, 4183-4188, 4299-4303, 999-1057`
- Local: compaction follows the title (its `ALLOW_COMPACTION` flag, its compacted-size asks and its compacting copy). Prebuilt structures are placed in 4 MiB shared slabs at the full prebuild size. I found no layer-initiated compaction, and no use of `COPY_MODE_SERIALIZE`/`DESERIALIZE`. — `crates/jaxe-gpu/src/rt.rs:68-71, 1864-1871, 4476-4494, 3069-3074`
- Local: the blocks of the title's structure memory and the positions pool are reserved (sparse) buffers mapped chunk by chunk "made whole where that cannot be". — `crates/jaxe-gpu/src/rt.rs:83-98`

### Inferences
- The largest structural difference from the console is that every streamed drawable's static BLAS is a full GPU build on the host, issued when the title asks for what on the console is a load. With `JAXE_RT_FAST_TRACE=1` those builds also carry the flag the spec describes as 2-3x default build time. If streaming bursts are where RT contributes to p99.9, the flag policy at stream-in is the cheapest lever to test, because the switch already exists.
- A "fast build now, fast-trace rebuild later under a budget" policy keeps the picture identical (same triangles; BVH quality changes speed only) and is the PC analogue of "distribute rebuilds over frames". It is my construction from the cited guidance, not a published recipe.
- Exact-size scratch reuse is unlikely to hit often for rehydrate calls, because the size is the sum of the call's builds. Size-class pooling would.
- The layer places acceleration structures in sparse reserved buffers, which AMD's guide advises against for high-traffic resources. Whether traversal on Radeon is measurably slower from tiled mapping is unknown; the layer has a "made whole" fallback that could serve as the comparison arm.
- A serialised-BLAS disk cache is permitted by the spec and is the closest PC analogue of the console's prebuilt structures, but its benefit depends on deserialise cost versus build cost on Radeon drivers, for which I found no published number.

### Gaps
- No published build-time figures per triangle for Radeon RX 6000/7000/9000 by flag. The 2-3x figure is the spec's rule of thumb, not a Radeon measurement.
- No published cost for `COPY_MODE_DESERIALIZE` versus a build on any vendor.
- What flags the title passes on rehydrate descriptions was not determined (the bench counter `rt_preference_changed` in `crates/jaxe-gpu/src/rtfast.rs:128-147` would show it).
- Whether RDNA 4's oriented bounding boxes are generated only for some build flags is not stated in the sources I read.

---

## 2. Xbox specifics: what the GDK offers that PC DXR lacks, and how ports handle it

### Takeaway
The console SDK has its own BVH builder with an offline path, a node format the title's shaders walk directly, and a load-time "rehydrate" of prebuilt structures, while PC DXR has an opaque driver-specific format and no offline build, so a port must build at run time or cache serialised structures per device and driver. Microsoft's Xbox pages on this are NDA-gated, so the strongest evidence here is the title's own call pattern as recorded in the layer's code.

### Cited Findings
- The Xbox raytracing documentation requires an NDA sign-in ("Access to this topic requires membership in a non-disclosure agreement (NDA) Xbox developer program"; page last updated 2026-11-16 and marked as an archive superseded by docs.xbox.com). — [Microsoft Learn GDK: Raytracing introduction](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/graphics/newfeatures/raytracing/rt-overview?view=gdk-2610)
- The public table of contents lists these page titles under "Raytracing introduction": "Raytracing hardware design", "XDXR (Xbox DXR)", "XDXR BVH Builders", "XDXR Standalone Traversal", "BVH Compression", "XDXR Offline RTPSO", "XDXR best practices and recommendations", "XDXR k-DOP Optimization", plus presentation summaries "Xbox raytracing: performance and optimization" and "Xbox raytracing: 2024 update" (Xbox Dev Days 2024) and "Best practices for raytracing on Xbox Series X|S" (Xfest 2022). — [Microsoft Learn GDK table of contents](https://learn.microsoft.com/en-us/gaming/gdk/toc.json?view=gdk-2610)
- A search-engine summary of the gated overview page reads: "XDXR currently utilizes the LBVH algorithm followed by treelet reconstruction for runtime BVH builds, and the Embree BVH builder for offline BVH builds", and the compression page's summary mentions "the offline generation of BVH structures" (search summary, page not opened; could not be verified against the page). — [Xbox devdocs raytracing overview](https://devdocs.xbox.com/build/core-features/graphics/newfeatures/raytracing.md)
- PC side: a serialised DXR structure "only works on the same device / driver that the serialization was performed on". — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- Local: the title builds through `XboxBvhBuilder.dll`. The layer hooks its prebuild, `BuildRaytracingAccelerationStructureBatched2X`, `RehydrateRaytracingAccelerationStructureBatched2X` and `CopyRaytracingAccelerationStructure`; of the DLL "only its constructor, its destructor and `Set64BitMortonCodes` run". — `crates/jaxe-gpu/src/bvh.rs:1-16, 100-151`
- Local: prebuilt structures are "the console builder's output inside a drawable's streamed resource"; on the host a rehydrate is a full build and "does not read the dehydrated bytes". — `crates/jaxe-gpu/src/rt.rs:26-28, 46-52`
- Local: the title's trace programs are "D3D12 inline ray tracing compiled for the console: each query is a walk of the console's own structure format, inlined into the program", using the console GPU's node-test instruction; listed programs have the walk replaced by a host ray query. The node format (four-child box nodes, triangle nodes) is documented from the open-source Vulkan driver's software emulation. — `crates/jaxe-shader/src/emit/sites.rs:1-58`; `crates/jaxe-shader/src/bvh.rs:1-67`
- Local: the title sizes its structure arena from the prebuild answer, which the layer answers with the host device's sizes, so the title's budgets count host bytes. — `crates/jaxe-gpu/src/rt.rs:8-14`
- How engines bridge the gap on PC: per-frame budgets and priority queues for builds, residency-based BLAS streaming, per-frame compaction limits, TLAS rebuilt on the async queue (see sections 1, 3, 5).
- DXR's new Clustered Geometry is positioned for exactly this streaming/LOD rebuild problem but is preview-only as of Oct-Dec 2026. — [Microsoft DirectX blog: CLAS/PTLAS preview](https://devblogs.microsoft.com/directx/clas-ptlas-preview/)

### Inferences
- On the console the title's rehydrate is cheap relative to a build (it starts from offline-built data), so the title has no reason to throttle how many rehydrates it issues per frame. On the host the same call count becomes that many full builds in one frame. This is the mechanism by which "builds landing in one frame" arises in this port. It is inferred from the code's description, not measured.
- Because the title's own budgets are denominated in host bytes (prebuild answers), memory-side behaviour should already track the host; the time-side behaviour does not.
- There is no way to ship or reuse the console's prebuilt BVH on PC hardware: the console format is a 4-wide AMD node layout for that GPU, while RDNA 4 drivers use 8-wide nodes and compressed primitive nodes (section 4), and DXR offers no import path.

### Gaps
- The Xbox XDXR pages (builders, compression, standalone traversal, best practices) could not be read. Build-cost numbers for the console builder and the exact semantics of dehydrate/rehydrate are unverified from Microsoft's side.
- I found no public write-up from a shipped Xbox-to-PC port describing how it replaced offline console BVHs.
- I found no Rockstar publication on acceleration structure management.

---

## 3. TLAS: rebuild vs refit, culling and masks, instance counts, instance buffer cost

### Takeaway
The consensus is to rebuild the TLAS every frame instead of refitting it, preferably on the compute queue, and to control its cost through instance count (shipped open-world titles report tens of thousands of instances); partial TLAS updates exist only in the DXR preview (Partitioned TLAS). The layer's Radeon policy of a full rebuild every frame matches that consensus.

### Cited Findings
- AMD: "Rebuild your TLAS every frame on the compute queue if possible." — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- NVIDIA: use `PREFER_FAST_TRACE` for the TLAS and "perform only rebuilds"; cull instances (expanded frustum, distance by size); exclude sky geometry. — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- Assassin's Creed Shadows (Ubisoft, SIGGRAPH 2025 Advances course): "We rebuilt every frame the TLAS in the async queue". Each frame instances are added and removed with streaming, transforms of moving objects are updated, and instance culling by solid angle is time-sliced ("It takes less than a second to complete the full scene"). Statistics for a typical urban scene: "2k+ BLAS", "30K+ instances", "300 MB BLAS Data", "20 MB TLAS Data". — [Advances 2025: Raytracing the world of Assassin's Creed Shadows (PDF)](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- Unreal Engine 5.9: "In order to achieve a 30 frames per second target on next generation consoles, scenes should generally have 100,000 instances or fewer in the Ray Tracing Scene after culling"; culling defaults `r.RayTracing.Culling.Radius` 30000 (300 m) and angle 1 degree; `r.RayTracing.Scene.CompactInstances` compacts the active instance list. — [UE 5.9 ray tracing performance guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine)
- AMD: more instances means longer TLAS build time; instance overlap raises traversal cost; one BLAS with several geometries beats one BLAS per material. — [AMD: Improving raytracing performance with RRA](https://gpuopen.com/learn/improving-rt-perf-with-rra/)
- Partitioned TLAS (preview): "focuses update costs on changed scene regions while retaining acceleration-structure data elsewhere"; it is a functional superset of the classic TLAS and works with existing BLAS types. In Microsoft's post, a domino sample contributed by NVIDIA shows a full TLAS rebuild at 2.88 ms versus 0.79 ms for PTLAS with 4,702 localised writes, with "a bit slower" trace time; the post does not name the GPU for this sample. AMD supports the preview on RX 9000 only, with a developer-preview driver and Windows Developer Mode. — [Microsoft DirectX blog: CLAS/PTLAS preview](https://devblogs.microsoft.com/directx/clas-ptlas-preview/); [AMD Agility SDK post](https://gpuopen.com/learn/amd-directx12-agility-sdk-october-2026/)
- An Intel case study reports tiling a large scene so that "TLAS updates are 7x faster than a monolithic TLAS update on average" (search summary, page not opened). — [Intel community: Path Tracing Massive Dynamic Geometry in Jungle Ruins](https://community.intel.com/t5/Blogs/Tech-Innovation/Client/Path-Tracing-Massive-Dynamic-Geometry-in-Jungle-Ruins/post/1691062)
- Local: on AMD adapters the layer rebuilds top levels in full (drops `PERFORM_UPDATE`; `JAXE_RT_FULL_TLAS=0` opts out) and allows bottom-level refits only when the layout signature and flags match the prior build; otherwise the update becomes a full build, counted (`blas_fallback`). — `crates/jaxe-gpu/src/rt.rs:319-370, 4452-4465`; `crates/jaxe-gpu/src/rtfast.rs:99-126`
- Local: instance preparation is a compute pass that rewrites each instance's title address to the host structure's address ("an instance naming no host structure gets mask 0 and no structure, and is counted"); the address table upload is reused within a batch while the live snapshot is identical. — `crates/jaxe-gpu/src/rt.rs:15-21, 4296-4304, 5658`; `docs/rdna4-rendering.md:10`
- Local: where a Radeon update is turned into a full build and the title's scratch range is too short, the structure is dropped from the map (`C_SCRATCH_SHORT`); for top levels a private scratch fallback exists. — `crates/jaxe-gpu/src/rt.rs:4527-4541, 356-362`

### Inferences
- The title controls instance count, masks and culling; the layer should not cull (quality floor). The remaining TLAS levers are the build flag (fast trace versus fast build on the top level), the queue the build runs on, and not re-allocating the instance buffer every frame.
- A bottom-level update that falls back to a full build every frame on Radeon is a recurring cost the console does not pay. If the fallback rate is high in crowded scenes, restoring true refits would cut sustained GPU time. The counters to read exist in bench builds.
- The `C_SCRATCH_SHORT` path means a deforming structure can go missing on Radeon where the console would have refitted it. That is a possible quality gap against the console, visible only in counters. Not runtime-verified.

### Gaps
- No published TLAS build time for a 30k-100k instance scene on Radeon hardware.
- The title's instance counts and TLAS count per frame in this game were not available (diagnostics builds report them).
- Whether the title submits its build lists on its graphics or compute queue was not traced.

---

## 4. Traversal: inline queries vs pipelines, any-hit and OMM, SER, ray flags, RDNA 4

### Takeaway
The title already uses inline ray queries, the form AMD hardware and several shipped engines favour, and the layer already passes the title's ray flags as compile-time constants plus `SKIP_PROCEDURAL_PRIMITIVES`. SER does not apply to inline queries, and Opacity Micromaps had no AMD driver support in the last vendor table I could verify (Feb 26, 2026), so neither is a Radeon option today.

### Cited Findings
Inline versus pipelines
- DXR spec: inline ray tracing exists for cases where "the full dynamic-shader-based raytracing system may be overkill. The tradeoff is that by inlining shading work with the caller, the system has far less opportunity to make performance optimizations on behalf of the app." RayQuery objects cost "an unknown (and relatively high) amount of hardware register storage, which can limit how many shaders can run in parallel". — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- AMD: "Our traversal system runs on the RDNA WGP and uses LDS extensively. Avoid using too much groupshared memory in your ray tracing shaders. Use an 8x4 threadgroup size to optimally use the RDNA WGP." — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Chips and Cheese (Apr 14, 2025): on AMD "a shader program controls the raytracing process from ray generation to result shading" and the Ray Accelerator handles intersection tests; RDNA 3 added LDS traversal-stack instructions that RDNA 2 lacks; Intel's unit owns traversal with its own short stack. — [Chips and Cheese: RDNA 4's raytracing improvements](https://old.chipsandcheese.com/?p=35892)
- Ubisoft (AC Shadows): a unified material description "allow us to use inline raytracing which is generally faster on multiple platforms". — [Advances 2025: AC Shadows (PDF)](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- NVIDIA (2022): for inline queries in compute use thread groups of 8x8 or larger (16x8 is "practical"); avoid divergent shading inline; "Prefer compile-time ray flags". — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- Intel's Arc guide: for any-hit and intersection shaders "the ray's internal traversal state is also written to memory, and the compiler will send a TraceRay_Continue message at the end of the shader to restart traversal" (search summary, page not opened). — [Intel Arc developer guide for real-time ray tracing](https://www.intel.com/content/www/us/en/developer/articles/guide/real-time-ray-tracing-in-games.html)

Any-hit, alpha-tested geometry and OMM
- NVIDIA: "Flag geometries or instances as opaque whenever possible"; enable any-hit only where needed; use `RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH` for shadow-type rays; "Use face culling only when required for correctness." — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)
- AMD: "Stop traversing after first hit for opaque shadows. Skip procedural and non-opaque primitives when you can with explicit ray flags." Culling by face makes traversal slower, and compile-time flags (for example `RAY_FLAG_FORCE_OPAQUE`) let the compiler optimise more than instance flags. — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/); [AMD: Improving raytracing performance with RRA](https://gpuopen.com/learn/improving-rt-perf-with-rra/)
- OMM is DXR tier 1.2. For inline queries it needs `RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS`, and since spec v1.47 (8/26/2026) shaders compiled before Shader Model 6.9 can opt in through a pipeline/state-object flag. "If OMMs are known not to be used, it is more efficient to not specify" the flag. — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- Vendor support as of Feb 26, 2026 (Microsoft's table): OMM on "All RTX hardware", "Hardware-accelerated on RTX 4xxx+ GPUs, software-emulated on older"; the AMD and Intel OMM cells show only a dash. SER: Radeon RX 9000 "supports API but doesn't reorder"; RTX 40 series and newer and Intel Arc B-Series reorder. AMD driver named: Adrenalin 26.2.1. — [Microsoft DirectX blog: Shader Model 6.9 retail](https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/)
- AMD's Agility SDK posts of Nov 3 and Dec 2, 2026 list Clustered Geometry, Partitioned TLAS, indirect builds, Shader Model 6.10 and `TriangleObjectPositions`; neither mentions Opacity Micromaps (text search of both pages). The DXR spec notes a device can report clusters/PTLAS support while "missing another requirement, in particular the Opacity Micromap support required from TIER_1_2". — [AMD Agility SDK post, Nov 2026](https://gpuopen.com/learn/amd-directx12-agility-sdk-october-2026/); [AMD Agility SDK post, Dec 2, 2026](https://gpuopen.com/learn/amd-directx12-agility-sdk-december-2026/); [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
- OMM in a shipped title, NVIDIA's measurement on an RTX 5080: Indiana Jones `TraceMain` 7.90 ms to 3.58 ms and `SunTracing` 0.83 ms to 0.71 ms in a vegetation-heavy scene; OMMs were baked offline in the cooker; shadow rays use four-state OMMs, "fully conservative"; indirect rays force the two-state approximation; all OMMs per map fit a 128 MB budget. — [NVIDIA: Indiana Jones OMM and compaction](https://developer.nvidia.com/blog/path-tracing-optimizations-in-indiana-jones-opacity-micromaps-and-compaction-of-dynamic-blass)
- Cost of alpha testing in a shipped open-world title, Ubisoft's measurement "relative to reference on a Nvidia GPU": limiting any-hit calls to two costs 85% of the reference; an opaque approximation (triangles scaled by average opacity, forced opaque) costs 60%. Both change the image. — [Advances 2025: AC Shadows (PDF)](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)

SER
- SER is part of DXR tier 1.2 / Shader Model 6.9 and operates on `HitObject` in the pipeline model (it "decouples existing `TraceRay` functionality into two distinct stages"). — [DXR functional spec](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)

RDNA 4 traversal features
- RDNA 4 uses 8-wide box nodes (RDNA 2 and 3: 4-wide), two intersection engines per Ray Accelerator (eight box tests or two triangle tests per cycle), oriented bounding boxes (one rotation per node from a table of 104 matrices), a ray-transform block for TLAS-to-BLAS transforms, and 128-byte compressed primitive nodes. The author's capture of the 3DMark DXR feature test: RX 9070 111.76G box tests/s versus RX 6900 XT 38.8G. Titles where the author saw 8-wide BVHs on RDNA 4 include Cyberpunk 2077 and GTA V Enhanced Edition. — [Chips and Cheese: RDNA 4's raytracing improvements](https://old.chipsandcheese.com/?p=35892)
- AMD's Hot Chips 2025 material puts the oriented-bounding-box traversal gain at about 10%, geometry dependent (search summary, deck not opened). — [AMD Hot Chips 2025 deck](https://hc2025.hotchips.org/assets/program/conference/day1/8_amd_pomianowski_final.pdf)
- Shader Model 6.10 (retail Dec 2, 2026) adds `TriangleObjectPositions()`, which "returns the vertex positions of the hit triangle in any-hit and closest-hit shaders or through RayQuery, so applications no longer need to keep a separate copy". Supported on RX 7000 and RX 9000 with AMD's optional Agility SDK Retail Edition 26.20.12.04 driver, which "will roll out to recommended AMD Software: Adrenalin Edition auto-updates in the coming months". — [AMD Agility SDK post, Dec 2, 2026](https://gpuopen.com/learn/amd-directx12-agility-sdk-december-2026/)

Local state
- Local: each replaced site emits `AllocateRayQuery`/`TraceRayInline` with the flags, instance mask and t-min read from the console walk's code, as constants, OR-ed with `RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES`. Sites with a non-opaque candidate body run the title's own code per candidate inside a `Proceed` loop. — `crates/jaxe-shader/src/emit/rayquery.rs:1-42, 165-178`; `crates/jaxe-shader/src/emit/sites.rs:21-51`
- Local: 13 named programs walk structures (shadow traces, distant shadows, V-buffer gathers, screen probes, irradiance cache). — `crates/jaxe-gpu/src/bvh.rs:278-307`
- Local: every host BLAS also gets a copy of its triangle positions (36 bytes per triangle) in a pool (default reserve 512 MiB), written by one compute dispatch per geometry at each build; I saw no gate on whether a loaded replacement shader reads positions. Six `.views` files under `shaders/replace` contain the word `positions` (text match; not checked line by line). — `crates/jaxe-gpu/src/rt.rs:76-81, 132-146, 924-931, 4772-4774, 5283-5286`

### Inferences
- Shadow-ray flags that are exact (`ACCEPT_FIRST_HIT_AND_END_SEARCH`, `FORCE_OPAQUE` where the walk ignores opacity) are already carried over where the console code used them, because the flags come from the walk. There is little left to gain from flags without changing semantics.
- OMM would be the textbook fix for variable any-hit cost in vegetation, and four-state OMM is exact for shadow rays, but it is blocked three ways for this project: no verified AMD driver support, the need to bake micromaps from alpha textures the layer does not own, and the candidate bodies being title code rather than a known alpha test.
- SER cannot help: the title has no ray-tracing pipelines, and Radeon RX 9000 accepted the API without reordering as of Feb 2026.
- The position-copy pass is extra GPU work on every build burst. `TriangleObjectPositions()` could in principle replace it on RX 7000/9000 once Shader Model 6.10 drivers are mainstream; a consumer gate could remove it sooner when no active replacement reads positions.

### Gaps
- AMD OMM support in drivers after Feb 2026 could not be verified either way. Smallest check: `D3D12_FEATURE_D3D12_OPTIONS5.RaytracingTier` on a current Adrenalin driver.
- No published AMD comparison of inline queries versus pipelines on RDNA 4.
- Whether the title's candidate bodies are plain alpha tests was not examined.

---

## 5. Open-world practice in shipped streaming-heavy titles

### Takeaway
Published detail exists for Assassin's Creed Shadows, Unreal Engine and Indiana Jones, and the pattern is a coarse static RT scene, BLAS streamed with the world, a TLAS rebuilt every frame on the async queue, time-sliced CPU work and explicit per-frame budgets for builds, updates and compaction. I found no accessible technical detail on acceleration structure scheduling for Cyberpunk 2077, Alan Wake 2, the Spider-Man ports, Star Wars Outlaws or Rockstar's titles.

### Cited Findings
- Assassin's Creed Shadows: RT scene is "a coarse representation of the rasterized version": low LODs, "No vertex animation/skinning", small geometry culled, terrain patches loaded around the player; instances added and removed with streaming each frame; TLAS rebuilt every frame on the async queue; about 2k BLAS and 30k instances, 300 MB of BLAS data and 20 MB of TLAS data. The deck lists as shortcomings "Missing many assets in BVH cause issues" and "Lack of AO on objects not in BVH". — [Advances 2025: AC Shadows (PDF)](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- Unreal Engine 5.9: per-frame primitive caps and priority ordering for dynamic geometry, ray-feedback-driven updates, reference-based BLAS residency with a memory pool, instance culling by radius and solid angle, a far-field mode reaching one kilometre; in the inline-only mode "ray tracing material shaders and select global shaders are not compiled", saving "memory and CPU cost by not having to prepare binding for ray tracing shaders". — [UE 5.9 ray tracing performance guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine)
- Indiana Jones: OMMs baked offline, compaction applied to dynamic vegetation BLASes that are only refitted afterwards (numbers in sections 1 and 4). — [NVIDIA: Indiana Jones OMM and compaction](https://developer.nvidia.com/blog/path-tracing-optimizations-in-indiana-jones-opacity-micromaps-and-compaction-of-dynamic-blass)
- Snowdrop (Avatar: Frontiers of Pandora) has a GDC 2024 session "Ray Tracing in Snowdrop: Scene Representation and Custom BVH" covering BVH and material management; only the session description was available. — [GDC Vault](https://gdcvault.com/play/1034404/Ray-Tracing-in-Snowdrop-Scene)
- Marvel's Spider-Man Remastered PC (Nixxes, GDC 2023 coverage): the port built a new ray-tracing mesh system from scratch for higher-detail reflections, and the Advanced Graphics Summit session description lists non-unified memory management and ray tracing among its topics (both from search summaries, pages not opened). No BVH scheduling detail in the coverage I found. — [Game Developer coverage](https://www.gamedeveloper.com/marketing/gdc-how-marvel-s-spider-man-weaved-an-optimized-web-for-pc-gamers); [GDC Vault session](https://gdcvault.com/play/1028914/Advanced-Graphics-Summit-Marvel-s)
- NVIDIA's general rule that fits all of the above: distribute rebuilds over frames, limit compactions per frame by budget, update only visible objects. — [NVIDIA best practices (updated)](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/); [NVIDIA compaction tips](https://developer.nvidia.com/blog/tips-acceleration-structure-compaction)

### Inferences
- Shipped PC engines keep acceleration structure work off bad frames by owning the schedule: they decide when a BLAS is built relative to when it is first referenced. A translation layer does not own the schedule, so its options are (a) make each mandated build cheaper at the moment it is mandated, (b) avoid repeating builds, and (c) move only optional work.
- Most published techniques that reduce cost in shipped titles do so by simplifying the RT scene (lower LODs, no skinning, culling, opaque approximations). Those are quality trade-offs and are listed as excluded for this project.

### Gaps
- Cyberpunk 2077, Alan Wake 2, Star Wars Outlaws: no accessible primary material on BLAS streaming budgets found in this pass (GDC Vault content is not publicly readable).
- Rockstar: no published technique found for either GTA V Enhanced or this title.

---

## 6. Quality at equal or lower cost: denoisers, reconstruction, neural radiance caching

### Takeaway
The 2026 ML denoisers (FSR Ray Regeneration, DLSS Ray Reconstruction) and NRD all need the renderer's noisy signals from before its own denoiser plus specific guide buffers, they cost milliseconds, and neural radiance caching sits inside a path tracer's bounce loop, so none lowers frame-time tails and all are high effort and risk for a layer that does not own the renderer. The one contained option is the cheap shadow-visibility denoise on RX 9000.

### Cited Findings
- FSR "Redstone" (Dec 10, 2025) comprises ML upscaling, ML frame generation, Ray Regeneration and Radiance Caching, "optimized for AMD RDNA 4"; the ML features require RX 9000. — [AMD: FSR Redstone for developers](https://gpuopen.com/learn/amd-fsr-redstone-developers-neural-rendering/)
- FSR Ray Regeneration is at version 1.2.1 (2026-10-28; 1.0.0 was 2025-12-10). Requirements: "an AMD Radeon RX 9000 Series GPU or later", DirectX 12 with Shader Model 6.6, Windows 11. It is "a standalone denoiser and does not perform temporal anti-aliasing or jitter resolution". Signals: direct diffuse, direct specular, indirect diffuse, indirect specular, specular occlusion, plus ambient occlusion and dominant light visibility; checkerboarded signals are supported. Common inputs: signed linear depth, motion vectors with linear-depth delta, octahedral normals with roughness and material type, diffuse and specular albedo, camera position delta, consecutive frame index. — [AMD FSR Ray Regeneration 1.2.1 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/denoising/)
- Ray Regeneration cost, AMD's figures for a Radeon RX 9070 XT: all four radiance signals 3.74 ms at 1920x1080 and 7.15 ms at 2560x1440; indirect diffuse + specular 3.08 ms and 6.01 ms; dominant light visibility alone 0.36 ms and 0.57 ms. Memory for the four-signal case: 377 MB total working set at 1080p and 634 MB at 1440p (178 MB and 306 MB persistent). — [AMD FSR Ray Regeneration 1.2.1 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/denoising/)
- FSR Radiance Caching: "designed to work in tandem with Monte Carlo path tracing", an online-trained model; listed as version 0.9.0, December 2025, technical preview, RX 9000 and DirectX 12 only. The Redstone post said "production release scheduled for 2026"; the product page still showed 0.9.0 when fetched on 2026-12-25. — [AMD FSR Radiance Caching](https://gpuopen.com/amd-fsr-radiancecaching/); [AMD: FSR Redstone for developers](https://gpuopen.com/learn/amd-fsr-redstone-developers-neural-rendering/)
- DLSS Ray Reconstruction: integration requires that "Other denoisers in your pipeline, such as NRD, are completely disabled", needs linear depth and is integrated alongside DLSS Super Resolution through Streamline; NVIDIA hardware only (search summary, page not opened). — [NVIDIA: integrating DLSS 4 with Streamline](https://developer.nvidia.com/blog/how-to-integrate-nvidia-dlss-4-into-your-game-with-nvidia-streamline)
- NRD is an API-agnostic spatio-temporal denoising library (REBLUR, RELAX, SIGMA) for low ray-per-pixel signals; the application supplies all resources (search summary, repository not opened). — [NVIDIA RayTracingDenoiser](https://github.com/NVIDIAGameWorks/RayTracingDenoiser)
- AMD's own guidance couples denoiser quality to ray count: "1 ray per pixel can still generate high quality results with great denoiser." — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Local: the layer already identifies the title's shadow trace, shadow denoise, FinalGather, reflection resolve and temporal passes by shader hash and replaces some of them; the title's signals are checkerboarded, packed and probe-based (screen probes, irradiance cache). The docs note the layer "lacks the ambient feedback pass and title denoiser disable switch" that related projects target. The Radeon lighting fix cost "about 1.3 GB more VRAM" in the project's RX 9070 XT benchmark. — `release/AMD-lighting.md:5, 55-60, 165-167, 210-216`

### Inferences
- Indirect lighting in this title is gathered through screen probes and an irradiance cache, not a per-pixel radiance signal, so the four-signal Ray Regeneration path does not map onto it without re-architecting the lighting chain. Radiance caching has no insertion point at all in a non-path-traced renderer.
- Ray Regeneration at 6-7 ms (1440p, RX 9070 XT, AMD's figure) would only break even if it replaced title passes costing at least as much. It is a quality option at a cost, not a tail option.
- The dominant-light-visibility signal is the exception on cost: 0.57 ms at 1440p. Replacing the title's shadow denoiser with it on RX 9000 could raise shadow quality at similar cost, but it needs the visibility signal in the expected encoding and matching guide buffers, and it changes the picture, so it needs the full visual review.
- Quality-raising changes that stay inside the quality floor and need no new signals are the build-quality ones: higher-quality BVH flags where builds are not on the critical frame, and fixing cases where a structure is dropped on the host but present on the console.

### Gaps
- No public report of any of these denoisers being injected by a compatibility layer or mod into a renderer that was not built for them.
- DLSS Ray Reconstruction input list and NRD requirements were not read from primary documents.
- The title's own denoiser costs per pass are not known here (the layer's timing run reports them).

---

## 7. What the layer already does and which practices look unapplied

### Takeaway
Already applied: host-sized prebuild answers, barrier-free batching with hazard ordering, title-driven compaction, static BLAS reuse while a resource stays loaded, full TLAS rebuild on Radeon, optional fast-trace flags, compile-time ray flags and GPU-side instance translation. Not applied: any smoothing of rehydrate build bursts, reuse of static BLASes across stream-out and stream-in or across sessions, compaction of prebuilt structures, size-class pooling of RT work buffers, and a consumer gate on position copies.

### Cited Findings
Applied (code reading)
- Prebuild answered with host sizes so the title's arena and budgets count host bytes. — `crates/jaxe-gpu/src/rt.rs:8-14`
- Builds of a call recorded together, barriers only where one depends on another; Navi 2x capped at four per group. — `crates/jaxe-gpu/src/rt.rs:22-25, 615-617`
- Static BLAS reuse and duplicate elimination, on by default (commit `ff9b8b0` "enable static BLAS reuse ... by default"; `2acc69a` validates packed index footprints). — `crates/jaxe-gpu/src/rt/static_reuse.rs:61-66`
- Compaction honoured when the title asks. — `crates/jaxe-gpu/src/rt.rs:68-71`
- Radeon: full TLAS rebuild, validated BLAS refits (commit `db55cbe`). — `crates/jaxe-gpu/src/rt.rs:332-354`
- Optional build-flag policy with five modes and per-kind build counters in bench builds (`rt_tlas_build`, `rt_tlas_update`, `rt_blas_dynamic`, `rt_blas_fixed`, `rt_blas_refit`, `rt_blas_rehydrate`, `rt_blas_fallback`, `rt_preference_changed`). — `crates/jaxe-gpu/src/rtfast.rs:99-147`
- Title's compute submissions on a hardware compute queue when `JAXE_ASYNC_COMPUTE` is on; the code comment records the project's own result "+3.0% fps, 1% lows +1.4% (RX 7900 XTX, 2026-12-08)". — `crates/jaxe-gpu/src/queues.rs:92-110`
- Table uploads reused within a batch; shared buffers retained once. — `docs/rdna4-rendering.md:10`

Not found (text search of `crates/jaxe-gpu/src/rt.rs`, `rt/`, `rtfast.rs`, `crates/jaxe-shader/src/emit/rayquery.rs`)
- No per-frame build budget, deferral or amortisation of rehydrate builds.
- No serialise/deserialise, no Opacity Micromap, Partitioned TLAS or cluster use.
- No layer-initiated compaction.
- Scratch reuse only on exact size; decoded-input and instance buffers allocated per call. — `crates/jaxe-gpu/src/rt.rs:4141-4154, 4183-4188, 4299-4303`

### Inferences
Candidate cards. Each is a hypothesis. "Tail effect" is the expected direction on p99/p99.9 and hitch counts if the stated precondition holds.

C0. Attribute hitches to RT build bursts (prerequisite, not a change)
- Mechanism: correlate per-frame build counts by kind with `present_us` spikes on the streaming-heavy drive, so later candidates are aimed at a measured cause.
- Source: protocol's own rule to "inspect the largest intervals against adjacent frames and logs before naming a cause"; counters in `crates/jaxe-gpu/src/rtfast.rs:99-147`.
- Lands in: no code if a per-frame dump of the existing counters is enough; otherwise a bench-only per-frame column in `crates/jaxe-gpu/src/perflog.rs`.
- Jaxe has it: counters yes (cumulative, at exit); per-frame attribution not seen.
- Smallest test: one bench-build warm lap at 50 m/s with `JAXE_PERF_LOG=1`; `compare.py --inspect` on the run; list the 20 largest `present_us` intervals with the rehydrate/build counts of the same and previous frame. Disproved as a cause if the largest intervals show no build burst.

C1. Burst-aware build quality for streamed static BLAS (fast build at stream-in, fast-trace rebuild later under a budget)
- Mechanism: at a rehydrate, build with `PREFER_FAST_BUILD` (spec rule of thumb 1/2-1/3 of default time) instead of `PREFER_FAST_TRACE` (2-3x default); on later frames with headroom, rebuild the same inputs with fast trace into a new range and switch at the next TLAS build. Same triangles, same picture.
- Source: https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html ; https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/ ("Distribute rebuilds over frames").
- Lands in: `crates/jaxe-gpu/src/rtfast.rs` (flag policy needs to know a build is a rehydrate), `crates/jaxe-gpu/src/rt.rs` (`rehydrated`, `record_jobs`, a deferred-rebuild queue, slab leases), default in `release/jaxe.ps1`.
- Tail effect: lower p99/p99.9 and fewer >=50 ms hitches during fast streaming; confidence low to medium (depends on C0 and on the flags the title passes). Average FPS may dip briefly after stream-in.
- Quality: none (BVH quality affects speed only). Risk: medium (lifetime of two structures per drawable, transient memory, Radeon sensitivity to build ordering). Effort: medium to high.
- Jaxe has it: no. It has the flag switch only.
- Smallest test: first a switch-only screen, `compare.py $root --variable JAXE_RT_FAST_TRACE` with 0 versus 1, two ABBA blocks, warm, 50 m/s drive and the 20 m/s drive as separate conditions, RX 9000 and one RX 7000 or 6000. If p99.9 and hitch counts are better with 0 while FPS is lower with 0, the two-phase design is justified; if tails do not move, drop C1. Visual A / unchanged A / B on night city and rain reflections.

C2. Keep deforming-geometry refits as refits on Radeon
- Mechanism: where the Radeon policy turns the title's `PERFORM_UPDATE` into a full build (`blas_fallback`), find why the layout or flags differ and make the first build compatible, so later frames refit as the console does.
- Source: https://gpuopen.com/learn/rdna-performance-guide/ ("Don't rebuild dynamic geometry every frame and only rebuild or refit the LODs you need"); https://gpuopen.com/learn/improving-rt-perf-with-rra/ .
- Lands in: `crates/jaxe-gpu/src/rt.rs` (`can_refit`, `geom_signature`, `build_flags`, the scratch path at 4527-4541).
- Tail effect: lower sustained GPU time and lower p99 in crowded scenes if the fallback rate is material; confidence low (rate unknown).
- Quality: neutral to positive (also removes the `C_SCRATCH_SHORT` drop where a structure goes missing). Risk: medium to high (the full-rebuild policy was added as a Radeon stability fix). Effort: medium.
- Jaxe has it: partly (refits allowed when layouts match).
- Smallest test: read `rt_blas_fallback` against `rt_blas_refit` and the scratch-short count from one bench lap through a pedestrian-dense area. If fallback is under a few percent of updates, close the candidate without code.

C3. Retain static BLASes across stream-out and stream-in
- Mechanism: when the streamed memory of a prebuilt structure is taken back, keep the host BLAS in a bounded LRU keyed by a content identity of its inputs; a later rehydrate of the same drawable reuses it instead of building.
- Source: https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/ ("Reuse the old BLAS when possible"); https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine (residency pool with a memory budget).
- Lands in: `crates/jaxe-gpu/src/rt/static_reuse.rs` (identity that survives a free), `crates/jaxe-gpu/src/rt.rs` (`released`, `Lease`, `Slab`).
- Tail effect: fewer builds when the player turns back or circles a district; none on first visits. Confidence low to medium.
- Quality: none if the identity is exact. Risk: medium (a wrong identity shows stale geometry; VRAM held longer needs a budget tied to real headroom). Effort: medium.
- Jaxe has it: only while the resource stays loaded.
- Smallest test: bench counters on a route that revisits the same blocks twice within one lap; count rehydrates whose inputs match a structure freed in the last N seconds. If the revisit share is small, close it.

C4. On-disk serialised BLAS cache
- Mechanism: after a static BLAS is built (and ideally compacted), serialise it off-peak, store it keyed by input content hash and build flags, and on a later session deserialise instead of building, after `CheckDriverMatchingIdentifier` reports `COMPATIBLE_WITH_DEVICE`.
- Source: https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html (serialisation, driver matching identifier).
- Lands in: new module beside `crates/jaxe-gpu/src/rt/static_reuse.rs`; `crates/jaxe-gpu/src/rt.rs` (`rehydrated`, `copied`); cache directory handling next to the existing shader caches.
- Tail effect: potentially the largest reduction in build work on revisited content across sessions; confidence low (deserialise cost on Radeon unknown, disk read must arrive before the title's call or the build happens anyway).
- Quality: none. Risk: high (rarely exercised driver path, cache invalidation on every driver update, disk size, I/O contention with the game's own streaming). Effort: high.
- Jaxe has it: no.
- Smallest test: an offline device test in the style of `docs/rdna4-rendering.md`: build one representative BLAS with fast trace, serialise, then time deserialise against rebuild for the same inputs over many repetitions on RX 9000 and RX 6000. Proceed only if deserialise is several times cheaper.

C5. Size-class pooling of RT work buffers
- Mechanism: reuse scratch by best fit instead of exact size, keep a persistent instance-description buffer per top level sized to its high-water mark, and pool decoded-input buffers by size class, so a streaming burst does not create resources.
- Source: https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/ (pool small allocations); https://developer.nvidia.com/blog/reducing-acceleration-structure-memory-with-nvidia-rtxmu/ .
- Lands in: `crates/jaxe-gpu/src/rt.rs` (`scratch_buffer`, `return_scratch`, the two `buffer()` call sites in `record_jobs`).
- Tail effect: small to moderate reduction in CPU-side spikes on build frames; confidence low to medium.
- Quality: none. Risk: low (buffers are already held until the list has run). Effort: low to medium.
- Jaxe has it: exact-size scratch reuse only.
- Smallest test: count scratch-pool hits versus misses and committed-resource fallbacks per lap in a bench build; then a matched-build ABBA on the 50 m/s drive with a rollback switch.

C6. Skip position copies when nothing reads them; later, `TriangleObjectPositions()`
- Mechanism: gate the per-build position-copy dispatch and pool allocation on whether any loaded replacement shader declares positions. Longer term, on RX 7000/9000 with Shader Model 6.10, read hit-triangle positions from the query and drop the pool.
- Source: https://gpuopen.com/learn/amd-directx12-agility-sdk-december-2026/ .
- Lands in: `crates/jaxe-gpu/src/rt.rs` (`write_copies`, `allocate`, `make_copies`), shader replacement interface under `shaders/replace`, `crates/jaxe-shader/src/emit/rayquery.rs` for the SM 6.10 path.
- Tail effect: less GPU work per build burst and less RT memory when no consumer is active; confidence low (depends on which replacements are active in normal play).
- Quality: none for the gate; the SM 6.10 path must return identical positions. Risk: low for the gate, high for SM 6.10 (optional driver today, RX 6000 not listed). Effort: low for the gate, high for SM 6.10.
- Jaxe has it: no gate seen.
- Smallest test: confirm from a run log whether any positions-declaring replacement is bound in the default profile; if none, A/B a gate behind a `JAXE_*` switch with `--variable`.

C7. Budgeted compaction of prebuilt (rehydrated) structures
- Mechanism: build rehydrates with `ALLOW_COMPACTION`, read the compacted size a few frames later, compact a capped number per frame into tighter slab ranges, free the originals after in-flight lists retire.
- Source: https://developer.nvidia.com/blog/tips-acceleration-structure-compaction ; https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html .
- Lands in: `crates/jaxe-gpu/src/rt.rs` (`record_jobs`, `post_build`, `copied`, `Lease`).
- Tail effect: only where VRAM pressure causes stalls (8-12 GB cards); elsewhere neutral or slightly negative because the flag and the copy add work. Confidence low.
- Quality: none. Risk: medium (must not compact a structure a refit will touch; Radeon refit rule). Effort: medium.
- Jaxe has it: only when the title asks.
- Smallest test: protocol's memory row: physical-pressure case and roomy control, peak and median RT pool `*_mb`, over-budget samples, hitch counts; the candidate fails if p99.9 worsens on the roomy control.

C8. Verify and, if needed, move acceleration structure builds to the compute queue
- Mechanism: confirm which queue the title's build lists run on. If graphics, run rehydrate builds on the hardware compute queue with a fence before the TLAS build that names them.
- Source: https://gpuopen.com/learn/rdna-performance-guide/ ; AC Shadows deck (TLAS rebuilt on the async queue).
- Lands in: `crates/jaxe-gpu/src/queues.rs`, `crates/jaxe-gpu/src/rt.rs` (`record`).
- Tail effect: uncertain; overlap helps only when the graphics queue is not also saturated. Confidence low.
- Quality: none if ordering holds. Risk: high on Radeon (the lighting profile deliberately disables async compute for ordering). Effort: medium to high.
- Jaxe has it: follows the title's queue choice.
- Smallest test: a queue column for build lists in a diagnostic trace (kept out of scoring). No code change unless builds are on the graphics queue.

C9. Sparse-versus-whole placement of structure memory (check only)
- Mechanism: AMD advises against tiled resources for acceleration structures; compare the existing "made whole" fallback against reserved placement.
- Source: https://gpuopen.com/learn/rdna-performance-guide/ .
- Lands in: `crates/jaxe-gpu/src/rt.rs` (`structure_buffer`, `block`), `crates/jaxe-gpu/src/sparse.rs`.
- Tail effect: unknown; map/unmap of tiles during streaming is a plausible spike source. Confidence low. Quality: none. Risk: medium (VRAM). Effort: low if a switch exists.
- Smallest test: ABBA with reserved versus whole placement if a switch can force it, watching VRAM headroom.

C10. Partitioned TLAS and Clustered Geometry (future)
- Mechanism: partial TLAS updates; cluster reuse across LOD and streaming.
- Source: https://devblogs.microsoft.com/directx/clas-ptlas-preview/ .
- Not usable for players in Dec 2026: preview Agility SDK, developer-preview driver, Windows Developer Mode, RX 9000 only on AMD. Track for 2027.

C11. Opacity Micromaps (not applicable on Radeon as last verified)
- Source: https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/ . NVIDIA-only in the last verified table; would also need baked micromaps the layer does not have.

Q1. Quality option: FSR Ray Regeneration for the shadow-visibility signal on RX 9000
- Mechanism: replace the title's shadow denoise with the dominant-light-visibility denoiser.
- Source: https://gpuopen.com/manuals/fsr_sdk/techniques/denoising/ (0.57 ms at 1440p on an RX 9070 XT, AMD's figure).
- Lands in: `crates/jaxe-gpu/src/ffx.rs`, `crates/jaxe-gpu/src/fsr/`, the shadow pass recognition in `crates/jaxe-gpu/src/lighting_probe/`.
- Tail effect: none expected. Quality: intended to rise; must be proven. Risk: high. Effort: high. Jaxe has it: no.
- Smallest test: visual A / unchanged A / B on indoor shadows and night city plus the timing run's cost of the title's shadow denoiser, to see whether 0.57 ms is cheaper.

### Gaps
- All "not found" statements are from text search and reading of the listed files, not from tracing every call path.
- Which replacement shaders are active in the default (non-lighting-fix) profile was not determined.

---

## Excluded: quality trade-off

These are standard industry practice but would put the picture below the console's, so they are not candidates here.
- Time-slicing or budgeting the title's mandated builds so that an instance is masked out until its BLAS is ready (delayed appearance in shadows, reflections and GI). Unreal's per-frame primitive caps work this way for dynamic geometry. — [UE 5.9 guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine)
- Instance culling by distance or solid angle; excluding small objects from the TLAS. — [UE 5.9 guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine); [AC Shadows deck](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- Lower-LOD or proxy geometry in BLASes; dropping skinned or animated geometry from the RT scene. — [AC Shadows deck](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- Skipping or rate-limiting BLAS updates by distance, screen size or ray feedback (stale deformation). — [NVIDIA best practices](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/); [UE 5.9 guide](https://dev.epicgames.com/documentation/en-us/unreal-engine/ray-tracing-performance-guide-in-unreal-engine)
- Capping any-hit evaluations per ray, or replacing alpha-tested geometry with an opaque approximation (85% and 60% of reference cost on an NVIDIA GPU, Ubisoft's figures; both bias the result). — [AC Shadows deck](https://www.realtimerendering.com/advances/s2025/content/Advances%202025%20-%20Raytracing%20the%20world%20of%20Assassin's%20Creed%20Shadows.pdf)
- Two-state Opacity Micromaps for indirect rays (approximate). — [NVIDIA: Indiana Jones](https://developer.nvidia.com/blog/path-tracing-optimizations-in-indiana-jones-opacity-micromaps-and-compaction-of-dynamic-blass)
- Fewer rays per pixel, shorter rays, lower-resolution RT buffers compensated by a stronger denoiser. — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Forcing `FORCE_OPAQUE` or dropping face culling on rays where the title's walk tests opacity or facing.

Not recommended for other reasons (not quality): `MINIMIZE_MEMORY` (costs build and trace time per the spec); TLAS refit instead of rebuild (against vendor guidance and the project's Radeon stability fix).

---

## Candidates

Ranked by expected effect on frame-time tails, weighted by confidence. All rows are hypotheses; none is measured.

| Rank | Candidate | Expected tail effect | Confidence | Quality impact | Risk | Effort | Jaxe has it | Smallest confirming test |
|---|---|---|---|---|---|---|---|---|
| 0 | C0 Attribute hitches to RT build bursts | Enables the rest | n/a | None | Low | Low | Counters only | One bench lap at 50 m/s; top-20 `present_us` intervals against per-frame build counts |
| 1 | C1 Fast build at stream-in, fast-trace rebuild later under a budget | Lower p99.9 and fewer >=50 ms hitches while streaming | Low-medium | None | Medium | Medium-high | Switch only | `compare.py --variable JAXE_RT_FAST_TRACE` 0 vs 1, two ABBA blocks, 50 m/s and 20 m/s drives |
| 2 | C2 Keep Radeon BLAS refits as refits | Lower p99 in crowded scenes | Low | Neutral to better | Medium-high | Medium | Partly | Read `rt_blas_fallback` vs `rt_blas_refit` and scratch-short count on a dense-pedestrian lap |
| 3 | C3 Retain static BLASes across stream-out/in | Fewer builds on revisits | Low-medium | None | Medium | Medium | While loaded only | Count rehydrates matching recently freed inputs on a route with revisits |
| 4 | C4 On-disk serialised BLAS cache | Largest ceiling on revisited content across sessions | Low | None | High | High | No | Device test: deserialise vs rebuild time for one BLAS on RX 9000 and RX 6000 |
| 5 | C5 Size-class pooling of RT work buffers | Fewer CPU spikes on build frames | Low-medium | None | Low | Low-medium | Exact-size only | Pool hit/miss and fallback counts per lap, then matched-build ABBA |
| 6 | C6 Gate position copies; later `TriangleObjectPositions()` | Less GPU work per build burst | Low | None | Low (gate) / High (SM 6.10) | Low / High | No | Check whether a positions-declaring replacement is bound by default; A/B the gate |
| 7 | C7 Budgeted compaction of prebuilt structures | Helps only under VRAM pressure | Low | None | Medium | Medium | Title-driven only | Memory row: pressure case and roomy control, RT pool MiB and hitch counts |
| 8 | C8 Builds on the compute queue | Uncertain | Low | None | High | Medium-high | Follows title | Trace which queue build lists use; act only if graphics |
| 9 | C9 Sparse vs whole structure memory | Unknown | Low | None | Medium | Low | Both paths exist | ABBA reserved vs whole placement with VRAM headroom recorded |
| 10 | C10 Partitioned TLAS / Clustered Geometry | Future | n/a | None | n/a | High | No | Not testable for players until out of preview |
| 11 | C11 Opacity Micromaps | None on Radeon as last verified | n/a | Exact for shadow rays (4-state) | High | High | No | Query `RaytracingTier` on a current Adrenalin driver |
| - | Q1 Ray Regeneration for shadow visibility (quality option) | None | n/a | Intended to rise | High | High | No | Visual A / unchanged A / B plus cost of the title's shadow denoiser |
