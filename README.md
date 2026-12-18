# Kingdom Rush Agent (`kingdom-rush-agent`)

A non-invasive, version-decoupled strategy development & post-mortem evaluation framework for **Kingdom Rush** (KR1) and **Kingdom Rush Origins** (KR3) on Steam PC / LÖVE2D.

Instead of asking a slow LLM to make real-time frame-by-frame decisions, this framework enables an iterative **Write Strategy → High-Speed Live Simulation (`4x–16x`, zero pausing) → Visual PNG & Structured Post-Mortem → Refine** loop using rule-based Python strategies.

## Highlights

- **Non-Invasive Runtime Bridge**: Connects to the Steam PC game via a lightweight Lua TCP bridge (`lua/kr_bridge.lua` + `lua/kr1_adapter.lua` / `lua/kr3_adapter.lua`) without modifying game installation files or save slots.
- **Version-Decoupled Abstraction**: Strategies only consume normalized `static_map` + `snapshot` observations and call semantic `ActionAPI` methods (path progress `%`, `slot_id`, tower families) — no hardcoded pixel coordinates or engine internals.
- **Visual PNG Tactical Maps & Post-Mortem Overlays**: Automatically renders high-contrast PNG maps (`map_LXX_mX_dX.png`) and post-battle overlays (`battle_overlay.png`) showing tower ranges, barrack rally points, road blind spots, and leak paths.
- **Deep Post-Mortem Telemetry (`RunReport`)**: Captures save-slot upgrades/hero profile, per-wave per-path enemy & leak matrices, Fire Rain cast logs (`hp_removed` / `kills`), barrack survival rates, gold idle bottlenecks, and cross-run regression diffs (`--compare`).
- **Agent Skill Included**: Ships with [`.agents/skills/kr-strategy-dev/SKILL.md`](.agents/skills/kr-strategy-dev/SKILL.md) so coding agents can autonomously author, simulate, diagnose, and optimize per-level strategies.

## Project Structure

```text
├── kr_agent/              # Core Python framework (bridge, adapter, observation, actions, runner, visualizer)
├── lua/                   # In-game Lua TCP bridge & version adapters (kr1_adapter.lua, kr3_adapter.lua)
├── scripts/               # CLI runners, offline report analyzer, and verification scripts
├── strategies/            # Shared tactical micro (common.py) + per-level rule strategies (levelXX.py)
├── .agents/skills/        # Agent skill for Kingdom Rush strategy development & post-mortem refinement
└── docs/                  # Internal architecture & game engine notes
```

## Requirements

- **Kingdom Rush** and/or **Kingdom Rush Origins** (Steam PC edition, Windows)
- **Python 3.10+**
- **Pillow** (`pip install pillow`) for PNG map and battle overlay rendering

## Quick Start

1. **Dump a level's tactical map PNG & reading guide (`--game kr1|kr3`, add `--stage-budget` for direct level jumps):**
   ```bash
   python -u scripts/run_strategy.py --game kr1 --dump-map --level 4 --mode 1 --diff 2 --stage-budget
   python -u scripts/run_strategy.py --game kr3 --dump-map --level 2 --mode 1 --diff 2 --stage-budget
   ```

2. **Run a per-level strategy at 8x speed (auto-launches game, outputs `RunReport` & `battle_overlay.png`):**
   ```bash
   python -u scripts/run_strategy.py strategies/level04.py --game kr1 --level 4 --mode 1 --diff 2 --speed 8 --stage-budget
   python -u scripts/run_strategy.py strategies/kr3_example.py --game kr3 --level 2 --mode 1 --diff 2 --speed 8 --stage-budget
   ```

3. **Compare against a previous run to prevent regressions:**
   ```bash
   python -u scripts/run_strategy.py strategies/level04.py --level 4 --speed 8 --compare <prev_timestamp>
   ```

4. **Analyze or diff saved runs offline (no game launch needed):**
   ```bash
   python scripts/analyze_run.py runs/<run_dir> --waves 8-13
   python scripts/analyze_run.py --diff runs/<baseline_dir> runs/<candidate_dir>
   ```

## Disclaimer

This repository contains only the external automation/analysis framework and Python strategy scripts. No game binaries, assets, or decompiled game source files are included.
