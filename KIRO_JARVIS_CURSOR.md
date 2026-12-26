# Kiro implementation brief — Jarvis animated Windows cursor

Build this feature in my current Freefall Jarvis checkout. I want the pointer itself to become a themed animated cursor across the normal Windows desktop while Jarvis is open. When I move my own mouse, click a button, drag a window, type into a search box or submit a search, I should see the same quality of animation as when Jarvis does it. It should feel precise enough for daily coding.

Inspect the current implementation, plan briefly, then implement and test the feature. Deliver working code, original artwork and real animation behavior. A design document, a tray selector with no renderer, a browser-only effect or a particle trail following an unchanged arrow is incomplete.

## Preserve the current project

Read the applicable local instructions, .kiro/steering, JARVIS.md, SECURITY.md and relevant parts of KIRO_JARVIS_UPGRADE.md. Check current diffs before editing and recheck files that may be changing. Preserve all of my local tuning, including uncommitted edits. Do not reset, stash, clean, switch branches, commit or push. This task is scoped to the cursor. Do not restart my running Jarvis, change my system settings for a test or rerun unrelated upgrades.

Inspect the current versions of scripts/jarvis_widget.py, jarvis_tray.py, jarvis_art.py, jarvis_windows.py, jarvis_desktop.py and jarvis_tasks.py. Trace live input through src/freefall/act/executor.py and windows.py. Inspect interrupt_win.py to understand the existing safety monitor. Keep the double-Esc kill switch and human-input interruption fully independent from rendering. Preserve the orb, voice, approvals, multitasking, chat and on-demand screenshot policy.

## The experience I want

1. Launch Jarvis normally. As soon as the cursor renderer and recovery mechanism are healthy, the ordinary arrow becomes a crisp, original themed pointer. Default to Solar Comet on first use. Remember my choice, including Off, across launches.
2. The effect is active during Ready, Listening, Speaking, Working and microphone mute. Hiding the orb leaves the cursor active. Exiting Jarvis or turning the feature off restores my normal Windows cursor immediately.
3. Preserve the exact clickable tip. The pointer must track actual movement with no smoothing delay. Only the trail lags. It compresses during precise movements, opens out during a fast sweep and dissolves at rest. Avoid drawing a line across monitors when the cursor teleports.
4. Make presses, releases, double-clicks, right-clicks, wheel motion, dragging, dropping and real button activations visually distinct. Use the target's bounds when reliably available. Otherwise use the pointer hotspot.
5. As I type in a supported search field, show tiny effects just behind the caret, a stronger flourish at a known word boundary and a distinct submit effect when I actually search. Keep the characters readable. Apply the same visual language when Jarvis types or launches a search directly. Never simulate typing just to show an effect.
6. Keep all visuals silent, local and click-through. No main dashboard, permanent sidebar, terminal, focus changes or extra system tray icon.

## Four original anime-inspired themes

Use the energy, elasticity, wind and lightning references as broad art direction. Design four original pointers and effects from scratch. No character portraits, recognizable costumes, franchise symbols, traced sprites, copied scenes or ripped game assets.

| Theme | Pointer silhouette | Palette and motion |
| --- | --- | --- |
| Solar Comet | Spear-shaped ivory tip with two swept flame fins and an open glowing core | Ivory #FFF6D1, amber #FFB321, orange #F45117, cyan #5BE6FF. Accelerating arcs, flares and hot embers. |
| Rubber Tide | Curved vermilion pointer with a flexible hollow heel and a cream rim | Coral #FF4054, cream #FFF0CE, ink #1A2238, sea blue #38C4CE. Stretch, recoil, ripples and ink accents. |
| Spiral Gale | Slim asymmetric leaf-shaped dart with three offset air vanes | Turquoise #3BF2CE, sky #6DCDFF, warm orange #FF9738, deep teal #073D47. Corkscrews, vortices and drifting paper flecks. |
| Violet Storm | Faceted dark crystal arrow with a bright edge and a split trailing shard | Lilac #C2A5FF, violet #824BFF, electric blue #51DEFF, midnight #17112D. Branching lightning, angular fragments and brief afterimages. |

Give each pointer a readable 1–2 pixel contrasting edge on both light and dark backgrounds. Keep the tip fixed while the rear body deforms. Preserve arrow, text I-beam, link hand, busy, move, unavailable and directional resize meanings. Use a matching themed silhouette where possible. Keep the native functional cursor for unsupported special modes. Never confuse a text caret with the mouse location.

## Required animation catalog — 72 distinct effects

Implement all 18 rows for each of the four themes. Each cell describes one independently testable animation. Give each a stable ID using its theme and row number, a trigger, geometric design, time curve, duration and cleanup rule. Share rendering primitives where useful. A color change, speed variation or duplicate preset does not count as a new animation.

| ID and trigger | Solar Comet | Rubber Tide | Spiral Gale | Violet Storm |
| --- | --- | --- | --- | --- |
| 01 Idle | Core inhales and two fins open slowly | Heel gently inflates and springs back | Three vanes precess around a still tip | A single seam of light travels through the crystal |
| 02 Slow travel | Tapered molten filament with cooling beads | Rounded elastic cord that narrows under pull | Two fine ribbons braid behind the point | Broken luminous dashes align with velocity |
| 03 Fast sweep | Twin flame jets open into a comet fan | Body stretches into a long slingshot arc | Hollow air tunnel sheds curled streamers | Forked bolt hops between recent path samples |
| 04 Sharp turn | Outside fin casts a tangential fan of sparks | Tail overshoots and whips around the bend | A small eddy detaches at the corner | A triangular fracture bridges the old and new paths |
| 05 Sudden stop | Trailing heat collapses into a glowing bead | Tail snaps into two diminishing bounces | Ribbon coils into a tiny disappearing whirlpool | Three offset crystal echoes converge at the tip |
| 06 Button hover | Two gold crescents briefly frame the target | Soft outline rises like a bubble under the button | Air curls trace opposite corners | Four short corner brackets slide into alignment |
| 07 Primary press | Bright particles draw inward to a pinprick | Pointer squashes against the contact point | Spiral tightens around the hotspot | A thin angular circuit closes around the tip |
| 08 Primary release | Hollow solar ring expands with six embers | Ink splash rebounds into rounded droplets | A curved gust fans out and evaporates | A short star-shaped electrical discharge fragments |
| 09 Double-click | Two orbiting sparks collide into a halo | Paired impact bubbles merge and pop | Counter-rotating spirals weave into a knot | Two offset diamonds intersect and break apart |
| 10 Right-click | A half-sun rises away from the menu edge | Folded ink curl peels toward the free side | Narrow paper fan unfolds then folds shut | A hinged violet chevron splits into two parallel traces |
| 11 Scroll | Directional cinders climb or fall in a short column | A spring compresses along the wheel axis | Stacked wind rings flow in the scroll direction | Small stairs of light chase each wheel step |
| 12 Drag | Two heated rails follow the dragged path | A tension band stretches back to a fading anchor | A trailing windsock twists with changes of direction | A segmented energy tether bends through recent points |
| 13 Drop | A flattened heat wave rolls outward along the surface | A soft impact puddle rebounds into the arrow | Loose flecks land in a spiral and settle | A small crystal lattice assembles, then dissolves |
| 14 Typing burst | Tiny sparks arc upward behind the caret | A sequence of ink dots bounces beneath the baseline | Short feather strokes sweep away from the insertion point | A short violet pulse races along a thin underline |
| 15 Confirmed word boundary | A golden arc sweeps beneath the last insertion point | Three droplets join into a flexible underline | A tiny spiral lifts away like a seed | A zigzag stitch resolves into one bright point |
| 16 Search submit | A compact comet travels along the search box edge | A stretched loop releases toward the search icon | A small vortex pulls field-edge wisps toward the submit point | A scanning bolt traces the field border and exits at the corner |
| 17 Button activation | A gold sweep travels around the button perimeter | The outline flexes inward then bounces past its resting shape | Two curved waves meet at the button's far edge | Opposite corners connect with angular light paths |
| 18 Verified completion | A rising spark blooms into a small fading corona | A buoyant bubble opens into a soft check stroke | Three wind strokes settle into a clean circular seal | A crystal facet rotates into a check and fades |

Use slow, infrequent idle motion. Suggested timing is 80–200 ms for trails, 90–180 ms for small accents, 180–350 ms for impacts and 300–500 ms for a rare completion flourish. Keep the core pointer visible throughout. Avoid aggressive flashes and screen shake. One interaction should feel like one movement. Morph a click into a button or submit effect when appropriate, suppress duplicate bursts and respect Windows double-click and drag thresholds. Completion only plays when success is verified. A generic click alone cannot prove success.

## Windows implementation requirements

### A real replacement with a safe return path

- Choose a supported Windows cursor mechanism after checking applicable Microsoft documentation. Separate the low-latency cursor body from the transient effects layer. Prototype the arrow, hotspot and restoration lifecycle before building all 72 effects. A custom cursor confined to the Tk window is insufficient.
- Restrict all changes to the current interactive user session and Jarvis lifetime. Never edit the registry, cursor scheme files, mouse speed, acceleration or persistent Windows settings. Do not install a driver, inject into applications, require elevation or repeatedly fight other applications for cursor visibility.
- If using temporary system cursor replacement, preserve the original cursor roles, artwork, sizes and hotspots before changing anything. Ensure resource ownership is correct for every handle. Change roles only on activation, theme change or restoration. Never replace system cursor handles on every frame.
- Before replacing anything, start and verify an independent, session-scoped recovery helper that can restore the pointer if Jarvis or the renderer dies. It must handle partial initialization, a failed theme swap, a crash, a stalled renderer and forced process termination. Design for idempotent cleanup and a single active owner. Exit the helper when restoration is complete. Respect a new cursor scheme chosen by the user during the session.
- Always keep a usable pointer. Never leave a hidden, stuck or double cursor. If reliable replacement or recovery cannot be guaranteed, leave the original visible and offer trail-only mode with an explicit status. Label fallback honestly. Do not report fallback as successful replacement.
- Add a tray and orb-menu action named Restore Windows Cursor that works even if animation is suspended. Provide an emergency shortcut configurable from settings. Check for conflicts, do not consume ordinary typing, and never interfere with double Esc. Restore on feature disable, app exit and session transitions. Revalidate on unlock, display changes and resume. Respect protected desktops, accessibility settings, games that hide or lock the cursor, and exclusive fullscreen.

### Rendering and event handling

- Use a transparent, non-activating, click-through effects layer with no taskbar or Alt-Tab entry. Keep the Tk event loop, audio workers, action executor and safety monitor independent of frame rendering. Prefer existing dependencies and documented Windows APIs. Justify and pin any essential new dependency.
- Use physical display coordinates with per-monitor DPI conversion, negative monitor origins, mixed scales, portrait screens and hot-plug support. Retire stale effects on display changes. Clip safely at screen edges.
- Normalize only the minimal visual events from my real mouse and Jarvis's successfully posted input. Support movement while no Freefall task runs. Never inject extra input, move my mouse to decorate a command, steal focus, block events or weaken cancellation. Keep observation callbacks tiny. Deduplicate by source, event type, location and time while preserving intentional double-clicks. Do not treat every injected event as Jarvis.
- Keep render data ephemeral. For manual typing prefer local accessibility notifications, focused control role, caret geometry, event timing and app-provided edit or submit signals. For Jarvis typing emit a sanitized animation event from the trusted execution path. Never build a global keylogger, collect text, key codes or clipboard contents, or persist input history. Do not read field values to detect words. Do not send any cursor or typing information to a provider.
- Skip typing effects for passwords, PINs, payment details, credential prompts, protected surfaces and uncertain sensitive fields. If exact word boundaries, a search field, a caret or a button cannot be determined safely, use a generic supported effect or skip it. Never fabricate target coordinates or claim universal support. For a direct URL search with no visible field, play the submit effect at the orb without extra typing or focus changes.
- Keep animated layers out of Freefall screenshots and vision feedback. Validate with synthetic capture or an isolated test window. If exclusion is unavailable, suspend rendering during the existing capture and resume safely. Never add periodic screen capture, OCR, model calls or network traffic for visual effects.
- Use monotonic elapsed time, bounded particle pools, coalesced movement, cached shapes and a fixed trail lifetime. Avoid full-desktop CPU redraws in Python at pointer polling frequency. Aim for 60 FPS during interaction on this PC, offer 30 FPS and reduced motion, and sleep or throttle when idle. Under load, drop decorative detail first. Never degrade microphone responsiveness, pointer accuracy or task cancellation.

## Controls and preview

Add one Cursor & Effects submenu to the existing tray and orb menus. Provide On/Off, four themes, cursor size, trail length, effect strength, typing effects, reduced motion, fullscreen pause, restore and a preview. Keep detailed options in one compact optional window. Persist preferences alongside current widget settings without overwriting unrelated fields.

Build a local preview with a synthetic pointer path, clickable sample button, drag target and dummy search box. Let me preview any of the 72 effects by name, replay one theme or compare the four. Preview must not move the real cursor, open a real web search, type into another app or change the system cursor. Theme switching should be immediate and not interrupt an active task or speech.

## Verification and completion

1. Start with offline tests for lifecycle, failure rollback and restoration. Use fake Win32 calls and a fake clock. Do not make machine-wide changes on my live desktop during automated testing.
2. Create a manifest covering all 72 IDs. Check unique designs, trigger mappings, deterministic seeded rendering, nonempty frame output, changing geometry, bounded lifetime and cleanup. Verify continual effects stop when their condition ends. Render sample frames and visually inspect each theme. Counting registrations alone is insufficient.
3. Test manual and Jarvis event streams, deduplication, rapid clicks, long drags, typing bursts, search submit, disabled effects, protected fields, unknown controls, screen-off, task cancellation and no extra input or provider calls.
4. Test 100%, 125%, 150% and 200% display scaling, two monitors with negative origins, hot-plug, sleep/resume, repeated toggles and renderer failure. Verify no stuck cursor, no displaced hotspot and no leftover processes or leaked handles. Use a disposable Windows session for real crash tests if available.
5. Benchmark active frame times, idle and active CPU, memory, input-to-effect delay and impact on voice interruption. Distinguish measured results from targets. Run existing Jarvis, Windows input, hook, display, safety and capture regression tests as applicable, plus new cursor tests, Ruff and git diff --check.
6. Update JARVIS.md with activation, themes, testing, limitations, emergency restore and removal. Report files changed, all 72 effects by implementation status, test results, performance, verified Windows behavior and a short manual checklist. Flag any desktop integration you could not actually verify.

Implement the feature through completion. Do not stop after the plan. Keep unrelated functionality intact and do not dismiss an untested restoration path as safe.
