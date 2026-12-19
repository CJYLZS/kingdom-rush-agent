---
name: kr-strategy-dev
description: >-
  Workflow and API guide for developing, simulating, and iteratively refining
  rule-based Python strategies for Kingdom Rush using high-speed live evaluation
  and structured post-mortem RunReports. Activate when asked to write, test,
  debug, or optimize a Kingdom Rush strategy or clear a Kingdom Rush level.
---

# Kingdom Rush Strategy Development & Post-Mortem Refinement Skill

Use this skill to develop Python rule strategies for Kingdom Rush through a fast,
non-pausing **Write -> High-Speed Sim -> Post-Mortem Diagnose -> Refine** loop.

The architecture is **game-version decoupled**: strategies only read normalized
`static_map` + `snapshot` dicts and call semantic `ActionAPI` methods (never raw
pixel coordinates or engine internals), so strategies port cleanly across
Kingdom Rush versions.

---

## Quick Start (First 60 Seconds — Read This First!)

When assigned a level (e.g. Level `N`, `--game kr1` or `--game kr3`, default `--mode 1` Campaign, `--diff 2` Normal):
1. **Recon in 2 commands** (add `--stage-budget` when jumping directly to Level `N > 1` so you get compliant progression stars `(N-1)*3` and `unlocked_level=N` without modifying save files):
   ```bash
   python -u scripts/run_strategy.py --game kr1 --dump-map --level 5 --mode 1 --diff 2 --stage-budget
   python -u scripts/run_strategy.py --game kr1 --print-catalog
   # For Kingdom Rush Origins (KR3), pass --game kr3:
   python -u scripts/run_strategy.py --game kr3 --dump-map --level 2 --mode 1 --diff 2 --stage-budget
   python -u scripts/run_strategy.py --game kr3 --print-catalog
   ```
   - `--dump-map` prints everything you need: `gold`, `lives`, `waves`, `powers`, `slot_stars`, `unlocked_lv`, `unlocked_heroes`, `max_upgrade_level`, `locked_towers`, `prebuilt_towers`, `coverage_rally`, `Road Flow & Slot Order`, **`Shared Path Equivalences`**, **`Slot Coverage Matrix` (160px/180px)**, **`Segment Slot Density`**, and `map_LXX_mX_dX.png`. Use those tables directly to confirm crossfire over barrack rally points and shared-lane progress mappings — never crop PNGs or count pixels manually.
   - **No-Spoiler Policy (Fair Play)**: `--dump-map` intentionally does **NOT** spoil unseen future waves. **NEVER search the web or fetch wikis** for wave lists or enemy stats — run a fast 8x `v1` probe instead, and read the exact runtime HP/armor/magic-resistance stats of every enemy you encountered directly from `RunReport` (`Encountered Enemies (this run)`).
   - **NEVER waste turns reading `decompiled/`, `lua/`, or `kr_agent/` source code** or writing scripts to parse game archives.
2. **Create `strategies/levelNN.py`** subclassing `BaseStrategy` and reusing `strategies/common.py` (`TacticalMicro`). Check `locked_towers` and `prebuilt_towers` before designing `wave0_ready` so Wave 1 always starts cleanly. For syntax checks, use `python -B -c "import ast, pathlib; ast.parse(pathlib.Path('strategies/levelNN.py').read_text(encoding='utf-8'))"` (avoid `py_compile`, which tries to write `__pycache__`).
3. **Simulate at 8x** (use the same `--stage-budget` flag if enabled above):
   ```bash
   python -u scripts/run_strategy.py strategies/level05.py --level 5 --mode 1 --diff 2 --speed 8 --stage-budget
   ```
   - *Execution environment note*: `run_strategy.py` launches the local Steam game binary, talks over loopback TCP `127.0.0.1:17777`, and writes artifacts to `runs/`. In sandboxed shells (e.g. `workspace-write`), if writing to `runs/` fails with `PermissionError`, **request escalation immediately on the first failure** — do not waste turns checking ACLs, retrying with `python -B`, or probing workarounds.
4. **Diagnose `RunReport` + `battle_overlay.png`** (use `python -B scripts/analyze_run.py runs/<run_dir> --brief --timeline --leaks --economy --combat` instead of writing ad-hoc scripts to parse JSON), patch **1–2 targeted hypotheses per iteration** in `strategies/levelNN.py` (avoid changing 5–6 things at once so gains stay attributable), and re-run with `--compare <prev_timestamp>`.

### Loadout Modes (Strictly No Cheating)
- **Direct level jump (`--stage-budget`, recommended)**: Memory-only compliant progression (`unlocked_level=N`, Campaign `--mode 1`: `total_stars=(N-1)*3`; Heroic/Iron `--mode 2|3`: `total_stars=N*3` since challenge modes unlock after 3★ Campaign clear; override stars per level with `--stars-per-level`).
- **Real save slot (default, no flag)**: Strictly limited to the save file's actual `total_stars` and `unlocked_level`.
- **Sandbox (`--sandbox-loadout`)**: Human/CLI-only experiment mode. **Do NOT use unless the user explicitly asks for it.**

### Game Modes (`--mode 1|2|3`: Campaign / Heroic / Iron)
- **`--mode 1` (Campaign)**: Standard 20-life campaign; target is `VICTORY (3★, 18–20/20 lives)`.
- **`--mode 2` (Heroic)**: 1 life (zero leak tolerance), 6 intense waves, capped `max_upgrade_level`, and often `locked_hero=True` (KR1). Target is `HEROIC CLEARED (1 life left)`. Run dirs carry `_m2_`.
- **`--mode 3` (Iron)**: 1 life, 1 continuous mega-wave (`wave_total=1`), restricted `locked_towers` (often banning 2 tower families), capped `max_upgrade_level`, and often `locked_hero=True`. Target is `IRON CLEARED (1 life left)`. Run dirs carry `_m3_`, and `RunReport` automatically switches from `Wave-by-Wave Battle Matrix` to a 30s **`Time-Slice Battle Matrix`** so mid-wave collapses are easy to diagnose.
- **File naming**: Keep one strategy per level & mode, e.g. `strategies/level05.py` (Campaign), `strategies/level05_heroic.py`, `strategies/level05_iron.py`. Always check `MODE & RULES` in `--dump-map` (`locked_towers`, `locked_hero`, `max_upgrade_level`, `prebuilt_towers`) before coding.
- **Wave overlap & Heroic 1-life rules**:
  - Next waves spawn automatically when the countdown expires — **they do NOT wait for the previous wave to clear**, so surviving elites (e.g. Ogres/Shamans) can overlap into the next wave (`RunReport` tags cross-wave leaks with `[spawned W#]` / `(fromW#)`).
  - Use a **strict milestone frontier** for economy: iterate an ordered build/upgrade plan and **return/wait** if you cannot afford the current milestone — do NOT skip ahead to spam cheap Lv1 towers that starve core Lv2/Lv3 upgrades.
  - On 1-life maps, always cover the back/exit stretch early, not just the main Kill Zone. Note that `unbuildable_no_slot` tail segments (e.g. `80-100%` with no nearby slots) are map geometry, not missing towers; focus on `FIXABLE_BLIND_SPOTS`.

---

## Core Design Principle: One Strategy Per Level + Shared Modules

**Do NOT try to force one monolithic strategy script to clear every level.**
Kingdom Rush levels have distinct road topologies, chokepoints, tower tier locks, and enemy wave timings; tuning one shared heuristic across all maps often causes regressions on previously solved levels.

Instead, follow a two-layer organization under `strategies/`:
- **Shared tactical core (`strategies/common.py`)**: Reuse cross-level primitives (`TacticalMicro`: smart Fire Rain + stalemate breaking, unblocked-enemy Reinforcements interception, hero kiting, barrack rally tuning, wave pacing, `tower_family`, `base_tower_cost`).
- **Per-level strategy (`strategies/levelXX.py`)**: Write a dedicated strategy for each target level based on its `--dump-map` layout (custom opening blueprint, chokepoint slots, rally points, upgrade order, and wave counters), importing `strategies/common.py` for micro-management.

---

## 1. Standard Iteration Workflow

### Step 1: One-Stop Reconnaissance (`--dump-map` & `--print-catalog`)
Before writing `v1`, run a single `--dump-map` command to export the level's tactical PNG (`runs/map_LXX_mX_dX.png`), structured reading guide, `max_upgrade_level`, `locked_towers`, **pre-built / special towers** (e.g. `tower_elf` on Level 5), Kill Zones, starting gold, available powers, and save-slot `meta_state` (`total_stars`, `unlocked_level`, `unlocked_heroes`):

```bash
python -u scripts/run_strategy.py --dump-map --level 5 --mode 1 --diff 2
python -u scripts/run_strategy.py --print-catalog
```

- **Do NOT waste time reading `decompiled/` or `lua/` source files!** Everything needed to author a compliant `v1` strategy (tower costs, upgrade star costs, hero unlock levels, `coverage_rally`, `locked_towers`, and `prebuilt_towers`) is already exported by `--dump-map` and `--print-catalog`.
- **Always visually inspect `map_LXX_mX_dX.png` using `read_file`** (if your environment supports image reading) alongside `Road Flow & Slot Order`, `Level Limits`, and `Pre-built / Special Towers` before writing code.

### Step 2: Write or Edit a Per-Level Strategy Script
Create a dedicated file under `strategies/` (e.g. `strategies/level04.py`)
subclassing `BaseStrategy` and reusing `TacticalMicro` from `strategies/common.py`:

```python
from typing import Any
from kr_agent import ActionAPI, BaseStrategy
from strategies.common import TacticalMicro, base_tower_cost, tower_family

class Level04Strategy(BaseStrategy):
    def __init__(self) -> None:
        self.micro = TacticalMicro()

    def get_loadout(self, meta_state: dict[str, Any]) -> dict[str, Any] | None:
        """Optional compliant pre-level loadout (must stay within total_stars & unlocked_heroes)."""
        stars = int(meta_state.get("total_stars", 0))
        unlocked = set(meta_state.get("unlocked_heroes") or [])
        loadout: dict[str, Any] = {}
        if stars >= 3:
            loadout["upgrades"] = {"rain": 1, "engineers": 1}  # 2* + 1* = 3*
        if "hero_gerald" in unlocked:
            loadout["hero"] = "hero_gerald"
        return loadout or None

    def on_start(self, static_map: dict[str, Any]) -> None:
        self.micro.reset()
        ...

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        self.micro.observe(snapshot)
        self.micro.use_powers(snapshot, api)
        self.micro.micro_hero(snapshot, api)
        ...
```

### Step 3: Run High-Speed Simulation (No Pausing)
Run the strategy at `6x–8x` speed (supports `1..16`), and use `--compare <prev_timestamp>` to verify improvements and prevent regressions:

```bash
# Single level (auto-launches game, runs at 8x, prints RunReport, exits cleanly)
python -u scripts/run_strategy.py strategies/level05.py --level 5 --mode 1 --diff 2 --speed 8

# Direct level jump with compliant stage progression budget (unlocked_level=N, stars=(N-1)*3, memory-only):
python -u scripts/run_strategy.py --dump-map --level 5 --mode 1 --diff 2 --stage-budget
python -u scripts/run_strategy.py strategies/level05.py --level 5 --mode 1 --diff 2 --speed 8 --stage-budget

# Optional explicit in-memory loadout (hero & upgrades; never modifies save files on disk)
# Compliant mode validates stars & hero unlock; add --sandbox-loadout only for controlled experiments
python -u scripts/run_strategy.py strategies/level04.py --level 4 --speed 8 --hero hero_gerald --upgrades rain=3,reinforcements=2 --sandbox-loadout

# Compare against a previous run batch in runs/
python -u scripts/run_strategy.py strategies/level04.py --level 4 --speed 8 --compare 20261218_130113
```

- Exit code `0` = all levels won; exit code `2` = at least one defeat.
- Full artifacts are saved to `runs/<timestamp>_L<level>_<name>/` (`report.json`, `action_log.json`, and `battle_overlay.png`).
- **Fast iteration tip**: `--keep-open` + `--attach` skips game startup overhead across runs, but only when the game process stays alive (e.g. in a persistent terminal or chained in a single shell invocation; separate non-persistent subshells on Windows will close the child game process on exit).

### Step 4: Diagnose the `RunReport` & `battle_overlay.png`, then Refine
Read the printed Markdown `RunReport` (including `Save Profile`, `Fire Rain Log`, and per-path `Wave-by-Wave Battle Matrix`) **and inspect `battle_overlay.png` with `read_file`** (shows built towers, translucent attack ranges, barrack rally dashed lines & yellow diamonds `R:P#@#%`, red blind-spot glow, and leak path badges). Identify the exact root cause, patch the strategy script, and re-run until you hit Victory (or 3 Stars / target difficulty).

---

## 2. Strategy API Reference

### A. `static_map` (exported once per level in `on_start` and passed to `step`)
- `level_idx`, `level_name`, `level_mode`, `level_mode_name` (`"Campaign"` / `"Heroic"` / `"Iron"`), `level_difficulty`
- `upgrades`: dict of current save-slot upgrade levels (e.g. `archers`, `barracks`, `engineers`, `mages`, `rain`, `reinforcements`)
- `has_hero` (`bool`), `locked_hero` (`bool`, true in hero-banned challenge modes), `barrack_rally_range` (`float`, exact rally radius in px, e.g. `145` in KR1)
- `max_upgrade_level` (`int`, max upgrade tier effective in this level), `locked_towers` (list of locked tower templates)
- `prebuilt_towers`: list of pre-built/special towers already on slots at Wave 0 (`{ slot_id, template_name, tower_type, level, can_be_sold, upgrade_options }`) — **check this before assuming a slot is empty or follows the standard Lv1->Lv4 tree!**
- `paths`: list of `{ path_id, active, length_px, start_xy, end_xy, connected_to }`
- `shared_segments`: list of road segments where multiple paths overlap (`type`: `SHARED_START` / `SHARED_MERGE`, `paths`, `slots`)
- `shared_path_equivalences`: explicit `P1@pct <-> P2@pct` mappings on shared road segments
- `slot_coverage_matrix`: per-slot crossfire coverage over each slot's center and default rally point (`160px` standard / `180px` long range)
- `segment_slot_density`: per-path 10% road buckets showing how many slots can cover each segment
- `slots`: list of:
  - `slot_id` (`str`, e.g. `"3"`)
  - `blocked` (`bool`), `unblock_price` (`int`)
  - `coverage_std` / `coverage_long` / `coverage_rally`: list of `{ path_id, start_pct, end_pct }` (normalized `0.0 ~ 100.0` along road; always use `coverage_rally` when choosing barrack rally points)
  - `total_coverage_pct` (`float`)
  - `neighbors`: list of adjacent / crossfire `slot_id`s
  - `default_rally`: `{ path_id, progress_pct }`
- `top_kill_zone_slots`: slots ranked by coverage + neighbor crossfire `{ slot_id, score, paths_covered }`

### B. `snapshot` (fresh battle state on every `step()`)
- `macro`:
  - `gold`, `lives`, `wave`, `wave_total`, `tick`, `tick_ts`
  - `can_call_next_wave` (`bool`), `next_wave_countdown_s` (`float | None`)
  - `active_enemies` (`int`), `max_enemy_progress_pct` (`float`)
  - `outcome` (`None` while running)
- `powers`: list of `{ id, ready, mode, cooldown_remaining }` (`"fire_rain"`, `"reinforcements"`, etc.)
- `towers`: list of built towers:
  - `slot_id`, `template`, `type`, `level`, `spent`, `can_be_sold`, `is_building`
  - `rally`: `{ path_id, progress_pct }` (for barracks)
  - `soldiers`: `"alive/max"` (for barracks)
  - `powers`: `{ skill_name: { level, max_level } }` (for Lv4 towers)
  - `upgrades`: list of `{ action, target, result, price, affordable }` (already filtered for `locked_towers`!)
- `empty_slots`: list of empty `slot_id`s
- `blocked_slots`: list of blocked `slot_id`s
- `enemy_clusters`: sorted front-most first (`avg_progress_pct` desc):
  - `{ cluster_id, path_id, progress_range, avg_progress_pct, count, blocked_count, total_hp, types, tags }`
- `high_threats`: explicitly highlights every `BOSS`, `FLYING`, or enemy with `progress_pct >= 70%`:
  - `{ id, type, path_id, progress_pct, hp, tags, blocked }`
- `hero`: `None` or `{ template, level, xp, dead, respawn_remaining_s, in_combat, hp, hp_max, hp_pct, path_id, progress_pct, role, can_hit_flying, is_ranged, active_skill, rally }`
- `BaseStrategy.get_loadout(meta_state)` (optional): return `{"hero": "hero_gerald"|"none", "upgrades": {"rain": 3, ...}}` to configure pre-level loadout in memory. In default compliant mode, upgrade star cost must be `<= meta_state["total_stars"]` and `hero` must be in `meta_state["unlocked_heroes"]` (`unlocked_level >= unlock_level`); strategies cannot self-enable sandbox mode (only CLI `--sandbox-loadout` can).
- `next_wave`: `None` or `{ group_idx, entrances: [{ path_id, enemies: [{ creep, count, hp_max, tags }] }] }`

### C. `ActionAPI` (`api` parameter in `step()`)
Every method returns `ActionResult(ok: bool, code: str, message: str, data: dict)`.
Common failure codes: `INSUFFICIENT_GOLD`, `ON_COOLDOWN`, `LOCKED`, `INVALID_TARGET`, `INVALID_POS`, `OUT_OF_RANGE`, `BUSY`, `HERO_DEAD`, `UNAVAILABLE`.

- `api.build_tower(slot_id, tower_type)` — `tower_type` can be `"archer"`, `"barrack"`, `"mage"`, `"artillery"` (`"druid"` / `"rock_thrower"` also supported in KR3), or exact template name.
- `api.upgrade_tower(slot_id, target=None)` — auto-selects linear Lv1->Lv2->Lv3 when `target=None`; pass specialization/skill name (e.g. `"ranger"`, `"tesla"`, `"poison"`) for Lv4/skills.
- `api.sell_tower(slot_id)` — 100% refund before Wave 1, partial refund after.
- `api.set_rally_point(slot_id, path_id, progress_pct)` — move barracks rally within its range.
- `api.cast_offensive_power(path_id, progress_pct, lead_pct=0.0)` / `api.cast_offensive_power_on_cluster(cluster, lead_pct=3.5)` — version-agnostic offensive power (`fire_rain` in KR1, `lightning` in KR3); KR1 aliases `cast_fire_rain` / `cast_fire_rain_on_cluster` are also available.
- `api.cast_hero_spell(path_id, progress_pct, lead_pct=0.0)` / `api.cast_hero_spell_on_cluster(cluster, lead_pct=2.0)` — casts the active Hero Spell (`power_3`, e.g. KR3 hero ultimates) when `hero["active_skill"]["ready"]` is true.
- `api.spawn_reinforcements(path_id, progress_pct)` — spawns 2 blockers on road.
- `api.move_hero(path_id, progress_pct)`
- `api.call_next_wave()` — starts Wave 1 or calls next wave early for bonus gold + power cooldown reduction.

---

## 3. Coding Rules & Best Practices for Strategies

1. **Keep `step()` fast and non-blocking**: Never call `time.sleep()`. Execute at most 1–2 economy actions per `step()` and `return` after building/upgrading so the next poll reflects updated gold/state.
2. **Respect `is_building` and `upgrades`**: Always skip towers with `t.get("is_building")`, and check `t.get("upgrades", [])` (which respects level-locked upgrades like Level 1's Lv2 lock).
3. **Avoid spamming failed actions & Wave 0 deadlocks**: Check `gold >= price`, `power["ready"]`, and `macro["can_call_next_wave"]` before calling `api.*`, and throttle repeated hero/rally moves (e.g. only move when target changed by `> 8%`). **Never** gate `wave0_ready` on a tower/upgrade listed in `locked_towers` or a pre-built special tower with empty `upgrades=[]` — the runner will fail-fast after 10s idle with `wave0_stuck_no_start`.
4. **Stay version-decoupled**: Prefer `static_map["top_kill_zone_slots"]`, `coverage_std`, and `snapshot["next_wave"]` over hardcoded pixel coordinates or level-specific hacks whenever possible.

---

## 4. Post-Mortem Diagnosis Playbook (Reading `RunReport`)

When a run ends in `DEFEAT`, `ABORTED`, or `< 3 stars`, diagnose **all** of the following before editing code (to avoid partial diagnosis and regressions):

1. **Check `Save Profile` first (`upgrades` & `hero`)**:
   - Confirm the save-slot upgrade levels and hero availability before tuning thresholds. On a 0-upgrade / 0-hero save, Fire Rain and Reinforcements have much lower output, so tower DPS & chokepoint positioning carry more weight.
2. **`runtime_errors` / `aborted_reason` non-empty**: Fix the Python traceback or fail-fast abort first (e.g., `wave0_stuck_no_start` means `wave0_ready` never became true within 10s idle — check for locked towers/upgrades or special pre-built slots). Never tune tactics on an aborted run.
3. **`failed_by_code` & `Failed Actions`**:
   - `INSUFFICIENT_GOLD` -> check `u["affordable"]` or tower cost before calling.
   - `OUT_OF_RANGE` / `INVALID_POS` -> keep `set_rally_point` strictly inside the slot's **`coverage_rally`** interval (not `coverage_std`, since `barrack_rally_range` is smaller than standard tower range), and keep road casts within `5.0 ~ 89.5%`.
   - `BUSY` -> check `not t.get("is_building")`.
4. **Check `Powers` telemetry, `Fire Rain Log`, and `powers_ready_unused` during leaks**:
   - If `fire_rain` has high `idle_ready_pct` (> 40%) or `powers_ready_unused` > 0 during leaks, your trigger threshold is too strict — cast earlier on urgent threats or stalled healers.
   - Inspect **`Fire Rain Log`** (`W##@##s(P#@##%->###hp/#k)`) to catch wasted casts (e.g., low damage/kills on stray weak units right before a heavy wave like Ogres/Bosses) and adjust cluster thresholds or wave timing accordingly.
   - If `STALL` appears in `Batch Summary` (a wave lasts `>= 150s`), a self-healing / high-resist enemy (e.g. `enemy_shaman` with `HIGH_MAGIC_RES`) is stalled against barracks without matching DPS; counter with physical DPS or use `fire_rain` to break stalemates.
5. **High `max_idle_gold` or `avg_gold` (> 180g) / `avg_gold_on_leak`**:
   - Check `empty` count in `Wave-by-Wave Battle Matrix`. If upgrades are locked (e.g. Level 1/3) or you are saving too long for an expensive upgrade while leaking, expand to empty Kill Zone slots or take cheaper DPS upgrades first.
6. **Inspect `leak_breakdown` (`by_path`, `by_enemy`), per-path `Wave-by-Wave Battle Matrix`, and individual `leaks`**:
   - Use the per-path `enemies` (`P1:ogre`, `P2:fat_orc`) and `LEAK` breakdown in `Wave-by-Wave Battle Matrix` to see exactly which lane and enemy type overloaded your defense on each wave.
   - `ARMOR_*` / `HIGH_ARMOR` -> add/upgrade **Mages** (or Rangers Poison / Sorcerer armor shred) covering that `path_id`.
   - `MAGIC_RES_*` / `HIGH_MAGIC_RES` -> add/upgrade **Archers** or **Artillery**.
   - `FLYING` -> build **Archers / Mages / Tesla x104** (standard Artillery & Barracks cannot hit flying!).
   - Large unblocked swarm broke through -> add **Barracks + Artillery** at a shared Kill Zone covering that `path_id` and intercept unblocked units with `spawn_reinforcements`.
7. **Inspect Deep Telemetry (`Barracks`, `Hero`, `Gold Idle Bottlenecks`, `Final Coverage`, `Stall Events`) & `battle_overlay.png`**:
   - `Barracks` `wiped > 25%` -> upgrade barracks or add a second blocker / artillery splash so soldiers don't melt.
   - `Hero` (`deaths`, `dead_pct`, `combat_pct`, `end_level`) -> if `dead_pct > 15%` or `deaths >= 2`, tighten low-HP retreat threshold or pair hero with barracks/healers; if `idle_pct > 60%`, check hero positioning or anchor (`micro_hero(..., anchor=(path_id, pct))`).
   - Check **barrack rally markers** (`R:P#@#%`) and **hero final marker** (teal `H#` circle) on `battle_overlay.png` to verify soldiers and hero stand inside overlapping Artillery/Mage range rings and cover both lanes at merges.
   - `Gold Idle Streaks (>=120g for >=20s)` -> check if marked `saving_for=<slot->target>` (intentional saving for a planned upgrade is fine); otherwise an unaffordable/unreachable upgrade is stalling economy.
   - `FIXABLE_BLIND_SPOTS` & `battle_overlay.png` -> inspect the PNG visually to spot uncovered red-glow road segments that have nearby slots (ignore `unbuildable_no_slot` map tails with no slots), then add crossfire towers there.
   - Use the offline analyzer (instead of writing ad-hoc inline Python or PowerShell JSON queries) without relaunching the game:
     ```bash
     python -B scripts/analyze_run.py runs/<run_dir> --brief --timeline
     python -B scripts/analyze_run.py runs/<run_dir> --leaks --economy --combat
     python -B scripts/analyze_run.py runs/<run_dir> --waves 9-13
     python -B scripts/analyze_run.py --diff runs/<baseline_dir> runs/<candidate_dir>
     ```
     - `--leaks` prints **`Leak Forensics`**: each leaked enemy's `first_unblocked_t`, `unblocked_duration_s`, HP decay samples, traversed towers, and nearby Fire Rain / Reinforcements distances within the final 20s.
     - `--economy` prints **`Economy & Wave-Call Ledger`**: per-wave start/end/spent/earned gold, `can_call_window_s`, `call_delay_s`, early-call bonus/CD saved, plus Reinforcements and Fire Rain hit details.
     - `--combat` prints **`Combat Contributions`**: exact Lua-observed per-slot damage, share%, kills, hits, barrack `block_s` / `soldier_damage_taken` / `soldier_deaths`, plus `hero`, `offensive_power`, and `reinforcements` buckets.
8. **Prevent Regressions (`--compare`)**:
   - After editing a strategy, always re-run with `--compare <prev_timestamp>` to verify `Batch Summary` shows no `REGRESSED` levels before accepting the change.
