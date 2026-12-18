# Phase 0：Kingdom Rush（初代 Steam 版）内部结构勘探报告

## 1. 运行时与安装环境

- **安装目录**：`D:\tools\steam\steamapps\common\Kingdom Rush`（Steam AppID `246420`）
- **可执行文件**：`Kingdom Rush.exe`（64 位 `x86_64`，约 359 MB），标准 **LÖVE2D + LuaJIT 2.0** 融合包（exe 尾部拼接 ZIP `.love` 归档）
- **核心运行库**：`love.dll`、`lua51.dll`、`SDL2.dll`、`OpenAL32.dll`、`steam_api.dll`
- **内置脚本**：ZIP 内共 1,476 个条目，含 555 个 `.lua` 文件，全部为**未剥离调试信息的 LuaJIT 2.0 字节码**（`\x1bLJ\x01\x00`），已将 161 个核心代码模块反编译至 `decompiled/` 目录供查阅。
- **内置三方库**：已自带 `lib/json.lua`、`lib/hump/signal.lua`、LÖVE 内置 `luasocket`（`socket`），可直接用于本地通信与 JSON 编解码。

> [!TIP]
> **Phase 1 注入捷径发现**：`main.lua` 第 1 行执行了：
> ```lua
> local dok, deval = pcall(require, "debug_eval")
> ```
> 在进入 Phase 1 时，可优先验证直接在游戏目录或 LÖVE 存档目录放置 `debug_eval.lua` 是否能被直接加载。若可行，则**无需编写 C/C++ DLL Proxy**，纯 Lua 即可完成非侵入式注入；若被 fused 模式隔离，再回退到 `lua51.dll` / `version.dll` 代理。
>
> 此外，`director:init(params)` 原生支持命令行参数直接进关（如 `-level 1 -mode 1 -diff 2`），便于自动化测试。

---

## 2. 主循环、场景管理与时间控制

| 模块 | 关键路径 / 对象 | 说明 |
| --- | --- | --- |
| 入口主循环 | `main.lua` (`love.run`, `love.update`, `main.handler`) | `main.handler` 指向全局 `director` |
| 场景切换 | `all/director.lua` (`director.active_item`, `director.active_item.item_name`) | 常见值：`"splash"`、`"slots"`、`"map"`、`"comics"`、`"game"`；通过 `director.active_item.item_name` + `game.store.game_outcome` 即可实现 `get_scene_state()` |
| 战斗主控 | `all/game.lua` (`game:update(dt)`, `game.store`, `game.simulation`, `game.game_gui`) | 渲染与 UI 在 `game.game_gui:update(dt)`，仿真逻辑在 `game.simulation:update(dt)` |
| 仿真核心 | `lib/klove/simulation.lua` (`simulation:update(dt)`, `simulation:do_tick()`) | 固定步长 `FPS = 30`、`TICK_LENGTH = 1/30` |
| **暂停 / 恢复** | `game.store.paused` (`boolean`) | 设为 `true` 时跳过仿真 tick，**但 `game_gui` 与窗口渲染保持运行，不会导致窗口假死** |
| **单步推进** | `game.store.step = true` | 暂停状态下执行 1 个仿真 tick 后自动重置为 `false` |
| **倍速控制** | `game.DBG_TIME_MULT`（整数，默认 `nil`/1） | `game:update(dt)` 原生循环调用 `simulation:update(dt)` `DBG_TIME_MULT` 次 |

---

## 3. 关卡状态（`game.store`）

初始化与更新位于 `all/systems.lua`（`sys.level`、`sys.wave_spawn`、`sys.goal_line`）：

- **关卡元信息**：`store.level_idx`、`store.level_name`、`store.level_mode`（`1=Campaign, 2=Heroic, 3=Iron, 4=Endless`）、`store.level_difficulty`（`1=Easy, 2=Normal, 3=Hard, 4=Impossible`）
- **核心资源**：
  - 金币：`store.player_gold`
  - 红心：`store.lives`
  - 仿真时间：`store.tick`、`store.tick_ts`（游戏内秒数）、`store.ts`（累计时间）
- **波次状态**：
  - 当前波次：`store.wave_group_number` / 总波次：`store.wave_group_total`
  - 所有波次已刷完：`store.waves_finished`
  - 当前正在刷怪的波次组：`store.current_wave_group`
- **胜负结算**：
  - `store.game_outcome`：战斗进行中为 `nil`；结束时为 table：
    - 失败：`{ victory = false, level_idx, level_mode, level_difficulty }`（同时 `store.paused = true`，触发信号 `"game-defeat"`）
    - 胜利：`{ victory = true, stars, lives_left, ... }`（触发信号 `"game-victory"`）

---

## 4. 静态地形与路径（`path_db` & `tower_holder`）

- **参考坐标系**：`REF_W = 1024`, `REF_H = 768`（所有实体 `e.pos.x`, `e.pos.y` 与路径节点均在此世界坐标系内）。
- **路径数据（`all/path_db.lua`，模块 `P = require("path_db")`）**：
  - `P.paths[pi][spi][ni]`：`pi` 为主路径 ID，`spi` 为子路径索引（1=中心线，2/3=左右偏移线），`ni` 为节点索引，每个节点含 `{ x, y }`。
  - 有效起止节点：`P:get_start_node(pi)`、`P:get_end_node(pi)`、`P:get_visible_start_node(pi)`、`P:get_visible_end_node(pi)`。
  - 剩余距离辅助：`P:nodes_to_goal(pi, spi, ni)`、`P:nodes_from_start(pi, spi, ni)`。
  - 合法性校验：`P:valid_node_nearby(wx, wy, radius, flags)`（`NF_RALLY`、`NF_POWER_1` 等）以及网格地形 `GR:cell_is_only(wx, wy, mask)`（`all/grid_db.lua`）。
- **塔位空地（`tower_holder`）**：
  - 在 `store.entities` 中过滤拥有 `e.tower` 的实体；空地实体同时拥有 `e.tower_holder`（或 `e.template_name` 为 `tower_holder*`）。
  - 每个塔位有稳定的字符串编号 `e.tower.holder_id`（如 `"1"`、`"2"`、...），建塔/升级/卖塔后新实体会自动继承同一 `holder_id`、`pos` 与 `default_rally_pos`。

---

## 5. 实体表结构（`game.store.entities`）

所有活跃实体以 `e.id -> entity` 存储在 `store.entities`，组件定义见 `all/components.lua`，常量位掩码见 `all/constants.lua`：

| 实体类别 | 判定条件 | 关键字段 |
| --- | --- | --- |
| **防御塔 / 空地** | `e.tower ~= nil` | `e.tower.holder_id`、`e.template_name`、`e.tower.type`、`e.tower.level`、`e.tower.price`、`e.tower.spent`、`e.tower.can_be_sold`、`e.tower.range_offset`；4 级塔特技在 `e.powers[name]`（`level`, `max_level`, `price_base`, `price_inc`）；攻击射程在 `e.attacks.range` 或 `e.barrack.rally_range` |
| **兵营士兵 / 援军** | `e.soldier ~= nil`（援军另含 `e.reinforcement`） | `e.soldier.tower_id`、`e.pos`、`e.health.hp` / `hp_max` / `dead`、`e.nav_rally.pos` |
| **英雄** | `store.main_hero`（或 `e.hero ~= nil`） | `e.template_name`、`e.hero.level`、`e.hero.xp`、`e.pos`、`e.health.hp` / `hp_max` / `dead`、`e.nav_rally.pos`、`e.nav_grid` |
| **敌人** | `e.enemy ~= nil` | `e.template_name`、`e.pos`、`e.nav_path`（`pi`, `spi`, `ni`）、`e.health`（`hp`, `hp_max`, `dead`, `armor`, `magic_armor`, `immune_to`）、`e.motion.max_speed`、`e.enemy.lives_cost`、`e.enemy.gold`；飞行判定：`bit.band(e.vis.flags, F_FLYING) ~= 0`（`F_FLYING = 128`）；Boss 判定：`bit.band(e.vis.flags, F_BOSS) ~= 0`（`F_BOSS = 32`） |

---

## 6. 下一波预告与提前召怪

- **预告数据结构**：`store.next_wave_group_ready`（仅在可提前召怪/准备开波时非 `nil`；也可通过 `require("wave_db"):get_group(store.wave_group_number + 1)` 随时预读）。
  - `group.group_idx`：波次序号
  - `group.interval`：距自动出怪的帧数（`interval / FPS` 秒；结合 `store.tick_ts - store.last_wave_ts` 可算剩余倒计时）
  - `group.waves`：数组，每条 `wave` 含 `path_index`、`delay` 及 `spawns` 列表（每项含 `creep` 模板名、`max` 数量、`interval`、`fixed_sub_path`）
- **提前召怪**：将 `game.store.send_next_wave = true` 即可触发下一波，并自动结算 `early_wave_reward` 金币与技能冷却缩减（`early-wave-called` 信号）。

---

## 7. 玩家操作对应的内部接口

核心交互均在 `all-desktop/game_gui.lua` 与 `all/systems.lua`（`sys.tower_upgrade`）中，无需模拟鼠标点击：

| 语义动作 | 底层执行方式 | 必须前置校验（底层不自动拦截） |
| --- | --- | --- |
| **建塔 / 升级 / 转职** | `entity.tower.upgrade_to = "<template_name>"`<br>（如 `"tower_build_archer"`, `"tower_archer_2"`, `"tower_ranger"` 等，合法选项见 `kr1/data/tower_menus_data.lua`） | `sys.tower_upgrade` **不会校验金币与禁用列表**！必须先检查：<br>1. 目标在当前塔的合法升级菜单内且不在 `store.level.locked_towers` 中<br>2. `store.player_gold >= price`（`build_animation` 取 `E:get_template(ne.build_name).tower.price`） |
| **升级 4 级塔特技** | 递增 `power = entity.powers[name]` 的 `power.level`，设 `power.changed = true`，扣除 `store.player_gold` 并累加 `entity.tower.spent`，触发 `signal.emit("tower-power-upgraded", entity, power)` | 校验 `power.level < power.max_level` 且金币足够（1 级用 `price_base`，2+ 级用 `price_inc`） |
| **卖塔** | `entity.tower.sell = true` | 校验 `entity.tower.can_be_sold`（第 0 波前 100% 退费，开波后按 `refund_factor` 退费） |
| **设兵营集结点** | `e.barrack.rally_pos = V.v(wx, wy); e.barrack.rally_new = true` | 校验椭圆射程 `U.is_inside_ellipse(v(wx, wy), rc, b.rally_range)` 及路径/地形合法性（`P:valid_node_nearby` + `GR:cell_is_only`） |
| **移动英雄** | 计算 `e.nav_grid.waypoints = GR:find_waypoints(...)`（若未 `ignore_waypoints`），设 `e.nav_rally.pos = V.v(wx, wy); e.nav_rally.center = V.v(wx, wy); e.nav_rally.new = true` | 校验英雄存活且目标点满足 `valid_terrains_dest` 与 `valid_node_nearby` |
| **放火雨（Power 1）** | `game.game_gui.power_1:fire(wx, wy)` | 校验 `not power_1:is_disabled()`（冷却状态见 `power_1.mode`、`cooldown_time`、`cooldown_view.start_ts`）及合法落点 |
| **召援军（Power 2）** | `game.game_gui.power_2:fire(wx, wy)` | 校验 `not power_2:is_disabled()` 及 `P:valid_node_nearby(wx, wy, nil, NF_RALLY)` + `GR:cell_is_only(wx, wy, bor(TERRAIN_LAND, TERRAIN_ICE))` |
| **提前开波** | `game.store.send_next_wave = true` | 校验 `game.store.next_wave_group_ready ~= nil` |

> [!NOTE]
> **暂停态执行注意**：`tower.upgrade_to`、`tower.sell`、`barrack.rally_new`、`send_next_wave` 均在 `simulation:do_tick()` 中消费生效；若在 `store.paused = true` 时下发这些动作，需顺带执行一次 `game.simulation:do_tick()`（或置 `store.step = true`）才能立即看到状态更新。
