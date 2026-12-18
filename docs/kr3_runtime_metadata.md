# KR3 (Kingdom Rush Origins) 实测运行态元数据

来源：对 `Kingdom Rush Origins.exe`（SteamAppId `816340`）以 `-custom_script kr_bridge` + 临时只读探测适配器取得的运行态数据；版本 `kr3-desktop-6.4.46`，`version.identity = kingdom_rush_origins`，`KR_GAME = kr3`。未修改游戏目录或用户存档。

## 1. 运行时差异（与 KR1 对比）

| 项目 | KR1 | KR3 |
| --- | --- | --- |
| 参考分辨率 | `REF_W=1024`, `REF_H=768` | 相同 |
| `FPS`（波次数据/动画单位） | 30 | 30 |
| 模拟固定步长 `TICK_LENGTH` / `store.tick_length` | 1/30 s | **1/60 s** |
| `store.tick_ts` 推进 | 每 tick 约 1/30 s | 每 tick 1/60 s；`step(n)` 的 n 是 60 Hz tick 数 |
| 波次 interval/delay 单位 | 30-FPS 帧 | 仍是 **30-FPS 单位**：秒 = 原始值 / `FPS(30)` |
| 倍速 | `game.DBG_TIME_MULT`（1..16） | 相同；实测 4x 约 4.06x tick/s |
| 存档目录 | `%APPDATA%\kingdom_rush` | `%APPDATA%\kingdom_rush_origins`（`slot_1.lua`, `slot_2.lua`） |
| 开局过场 | 无 | `director.active_item.item_name` 会先经过 `comics`，可 `do_next_page()` 快进；adapter 已在 `start_level` 后自动快进 |
| 调用名 | `get_raw_*` / `act_*` | 与 KR1 完全相同的 handler 名，另注册短别名（见第 5 节） |

波次倒计时公式（与游戏行为一致，已在 Heroic L1 实测）：`countdown_s = max(0, ready_interval / 30 - (tick_ts - last_wave_ts))`。
实测 Heroic L1 第 2 组：`interval = 450` → 15.0 s；`last_wave_ts = 7.35` → 自动出波约在 `tick_ts ≈ 22.35 s`（16x 轮询观测 23.57 s 为 1.3 s 采样粒度误差）。
`store.tick_ts` 已按 `TICK_LENGTH = 1/60` 推进，**不能**用 `TICK_LENGTH` 转换波次 interval（会早算一倍）。

## 2. 防御塔模板（27 个实际塔；费用来自运行态 `tower.price`）

建造入口（`tower_build_*`，`tower.price=0`，实际费用取 `build_name` 的 1 级塔）：

| 建造模板 | 结果模板 | 建造费 |
| --- | --- | ---: |
| `tower_build_archer` | `tower_archer_1` | 70 |
| `tower_build_barrack` | `tower_barrack_1` | 90 |
| `tower_build_mage` | `tower_mage_1` | 100 |
| `tower_build_rock_thrower` | `tower_rock_thrower_1` | 125 |

### 2.1 基础 4 族（每族 L1–L3 + 两个 L4 分支）

| 族 | 模板名 | `tower.type` | `tower.level` | `tower.price`（本级升级/建造金） | 备注 |
| --- | --- | --- | ---: | ---: | --- |
| 箭塔 | `tower_archer_1` | `archer` | 1 | 70 | 建造价 |
| 箭塔 | `tower_archer_2` | `archer` | 2 | 110 | 升到 L2 |
| 箭塔 | `tower_archer_3` | `archer` | 3 | 160 | 升到 L3 |
| 箭塔 L4 | `tower_arcane` | `arcane` | 1 | 230 | Arcane Archers |
| 箭塔 L4 | `tower_silver` | `silver` | 1 | 275 | Golden Longbows |
| 兵营 | `tower_barrack_1` | `barrack` | 1 | 90 | |
| 兵营 | `tower_barrack_2` | `barrack` | 2 | 144 | |
| 兵营 | `tower_barrack_3` | `barrack` | 3 | 225 | |
| 兵营 L4 | `tower_blade` | `blade` | 1 | 275 | Bladesinger Hall |
| 兵营 L4 | `tower_forest` | `forest` | 1 | 300 | Forest Keepers |
| 法师 | `tower_mage_1` | `mage` | 1 | 100 | |
| 法师 | `tower_mage_2` | `mage` | 2 | 160 | |
| 法师 | `tower_mage_3` | `mage` | 3 | 250 | |
| 法师 L4 | `tower_wild_magus` | `wild_magus` | 1 | 300 | |
| 法师 L4 | `tower_high_elven` | `high_elven` | 1 | 300 | |
| 德鲁伊/投石 | `tower_rock_thrower_1` | `rock_thrower` | 1 | 125 | 建造价 125 |
| 德鲁伊/投石 | `tower_rock_thrower_2` | `rock_thrower` | 2 | 220 | |
| 德鲁伊/投石 | `tower_rock_thrower_3` | `rock_thrower` | 3 | 320 | |
| 德鲁伊 L4 | `tower_druid` | `druid` | 1 | 375 | Arch-Druid Henge |
| 德鲁伊 L4 | `tower_entwood` | `entwood` | 1 | 400 | Weirdwood |

塔菜单的原始键（`data.tower_menus_data`）是 `tower.type`：基础为 `archer` / `barrack` / `mage` / `rock_thrower`（**不是** `druid`/`artillery`），`holder` 为空地菜单。L3 菜单含两个 `tw_upgrade` 分支。

### 2.2 特殊 / 预建塔模板

| 模板名 | `tower.type` | `tower.price` | `can_be_sold` | 说明（游戏内名） |
| --- | --- | ---: | --- | --- |
| `tower_bastion` | `bastion` | 250 | true | Broken Bastion（`holder_bastion` 菜单） |
| `tower_ewok` | `ewok` | 100 | false | Awok（`holder_ewok` 菜单；另可 `tw_buy_soldier`） |
| `tower_baby_ashbite` | `baby_ashbite` | 250 | false | Red Dragon Egg / baby Ashbite（`holder_baby_ashbite`） |
| `tower_black_baby_dragon` | `baby_black_dragon` | 0 | false | Beresad/Conflagration 类型；菜单用 `tw_buy_attack` |
| `tower_faerie_dragon` | `faerie_dragon` | 0 | false | Faery Dragon（免费/场景特殊） |
| `tower_pixie` | `pixie` | 0 | false | Pixie/Gnome 特殊塔 |
| `tower_drow` | `drow` | 280 | true | Dark Elf/Renegade 系特殊塔 |

> 说明：KR3 的 `tw_buy_soldier` / `tw_buy_attack` 菜单项目前在 `kr3_adapter.lua` 中只做观测不做动作（与 KR1 动作集一致）；`tw_upgrade`、`tw_unblock`、`upgrade_power`、`tw_sell` 全部映射。

### 2.3 塔位 holder 模板（不是可建塔）

`tower_holder`（type `holder`）、`tower_holder_elven_woods`、`tower_holder_ancient_metropolis`、`tower_holder_bittering_rancor`、`tower_holder_faerie_grove`、`tower_holder_forgotten_treasures`、`tower_holder_hulking_rage`，以及 `tower_bastion_holder`（type `holder_bastion`）、`tower_ewok_holder`（type `holder_ewok`）、`tower_holder_baby_ashbite`（type `holder_baby_ashbite`）。均为 level 1、price 0。`tower` 是通用组件基础模板，`tower_build` 是通用 build_animation 基础模板，均不是实际塔。

> 注：塔模板的射程/兵营 rally_range 在 `UP:patch_templates` 后会随科技等级变化（例如 `tower_barrack_1` 在兵营科技 0 时 rally_range=145，科技 5 时=160）。上表只列不受影响的名称、type、level 与价格。

## 3. 16 名英雄（`data.map_data.hero_data` 顺序）与英雄大招

`available_level` 即解锁关卡；`hero_elves_archer` 为 0（首个英雄，开局即有）。所有英雄都有 `hero.skills.ultimate`；全部 16 个 controller 模板都有 `can_fire_fn`。

| # | 模板名 | 解锁关卡 `available_level` | `starting_level` | 大招 key | controller 模板 | 冷却 (s) | 指针类型 |
| ---: | --- | ---: | ---: | --- | --- | ---: | --- |
| 1 | `hero_elves_archer` | 0 | 1 | `HAIL` | `hero_elves_archer_ultimate` | 40 | area |
| 2 | `hero_arivan` | 3 | 3 | `ELEMENTAL_STORM` | `hero_arivan_ultimate` | 80 | point |
| 3 | `hero_catha` | 6 | 4 | `DUST` | `hero_catha_ultimate` | 25 | area |
| 4 | `hero_regson` | 8 | 5 | `VINDICATOR` | `hero_regson_ultimate` | 逐级表 `{0=200,1=100,2=70,3=50}`；controller 无标量 cooldown | point |
| 5 | `hero_elves_denas` | 8 | 5 | `DEFENDER` | `hero_elves_denas_ultimate` | 60 | point |
| 6 | `hero_rag` | 10 | 5 | `ONE_GNOME_ARMY` | `hero_rag_ultimate` | 60 | area |
| 7 | `hero_bravebark` | 11 | 5 | `NATURESWRAITH` | `hero_bravebark_ultimate` | 40 | area |
| 8 | `hero_veznan` | 15 | 5 | `DARKPACT` | `hero_veznan_ultimate` | 120 | point |
| 9 | `hero_xin` | 15 | 5 | `PANDAMONIUM` | `hero_xin_ultimate` | 30 | area |
| 10 | `hero_phoenix` | 15 | 5 | `EMBER` | `hero_phoenix_ultimate` | 18 | point |
| 11 | `hero_durax` | 15 | 5 | `CRYSTAL_PRISON` | `hero_durax_ultimate` | 45 | point |
| 12 | `hero_lynn` | 15 | 5 | `FATE_SEALED` | `hero_lynn_ultimate` | 30 | point |
| 13 | `hero_bruce` | 15 | 5 | `GUARDIAN_LIONS` | `hero_bruce_ultimate` | 45 | point |
| 14 | `hero_lilith` | 15 | 5 | `HEAVENLY_CHAOS` | `hero_lilith_ultimate` | 50 | area |
| 15 | `hero_wilbur` | 15 | 5 | `DRONES` | `hero_wilbur_ultimate` | 40 | point |
| 16 | `hero_faustus` | 15 | 5 | `DRAGON_RAGE` | `hero_faustus_ultimate` | 40 | area |

`pointer_style` 来自 `E:get_template(hero).info.ultimate_pointer_style`；该字段为 nil 时游戏默认按 `"point"` 处理，故表中填 point。`hero_regson` 的 `hero.skills.ultimate.cooldown` 是逐技能等级表 `{0:200,1:100,2:70,3:50}`，其 controller 模板未暴露标量 cooldown；其余 15 位均可直接读取 controller 模板 `cooldown`。

英雄大招实际触发（`game_gui.lua` 在 KR3 分支/实测一致）：

```lua
-- game_gui.power_3: Power3Button
local he = game_gui:entity_by_id(game_gui.heroes[1].hero_id)
local u = he.hero.skills.ultimate
local ut = E:get_template(u.controller_name)
if not ut.can_fire_fn or ut:can_fire_fn(wx, wy, store) then
    game_gui.power_3:fire(wx, wy)   -- 创建 E:create_entity(u.controller_name)，owner=he，level=u.level；随后 cooldown_time = e.cooldown
end
```

## 4. 6 条科技树与星级花费

`upgrades.display_order`：`archers`, `barracks`, `mages`, `rocks`, `thunder`, `reinforcements`。
`UP.list` 中共 30 项（每轨 5 项）；`set_loadout` 接受的 level 范围 `0..5`。

| 轨 | L1..L5 每级星耗 | 累计 L1..L5 | 各等级 item id（L1→L5） |
| --- | --- | --- | --- |
| `archers` | 1,1,2,2,3 | 1,2,4,6,9 | `archer_el_master_shooter`, `archer_el_treesinged_bow`, `archer_el_obsidian_heads`, `archer_el_elven_training`, `archer_el_bloodletting_shoot` |
| `barracks` | 1,1,2,2,3 | 1,2,4,6,9 | `barrack_el_elven_fencing`, `barrack_el_expert_tactician`, `barrack_el_enchanted_armor`, `barrack_el_moon_forged_blades`, `barrack_el_cheat_death` |
| `mages` | 1,1,2,2,3 | 1,2,4,6,9 | `mage_el_crystal_focus`, `mage_el_bane_spell`, `mage_el_crystal_gazing`, `mage_el_empowerment`, `mage_el_alter_reality` |
| `rocks` | 1,1,2,3,3 | 1,2,4,7,10 | `stone_el_druid_hardened_boulders`, `stone_el_druid_sharp_splinters`, `stone_el_druid_earth_mastery`, `stone_el_druid_heavy_load`, `stone_el_druid_shocking_impact` |
| `thunder` | 2,2,3,3,3 | 2,4,7,10,13 | `thunder_level_1` .. `thunder_level_5` |
| `reinforcements` | 2,3,3,3,4 | 2,5,8,11,15 | `reinforcement_level_1` .. `reinforcement_level_5` |

全部点满合计 **65 星**（= slot 1 实测 `slot_spent_stars`；该用户 slot 1 总星数 85、解锁关卡 22，仅用于对照，不进入 stage budget）。

## 5. 全局法术与 RPC

| 语义 power_id | 别名（`act_cast_power` / `cast_power` 均接受） | `game_gui` 字段 / 类 / GUI mode | 冷却 | 目标与触发 |
| --- | --- | --- | --- | --- |
| `lightning` | `thunder`, `fire_rain`, `fireball`, `power_1`, `p1`, `1` | `power_1` / `Power1Button` / `POWER_1` | 雷科技 0 时 70 s；满级 60 s（运行态按钮 cooldown_time） | 世界点；非 cliff/faerie，且 (`NF_POWER_1` 半径 1.42857 路径点 或 `level:fn_can_power(store,GUI_MODE_POWER_1,pos)` 或水格)。`btn:fire(wx,wy)` 创建 `user_power_1` |
| `reinforcements` | `reinforcement`, `reinforce`, `power_2`, `p2`, `2` | `power_2` / `Power2Button` / `POWER_2` | 援军科技 0 时 15 s；满级 10 s | 世界点；`P:valid_node_nearby(wx,wy,nil,NF_RALLY)` 且 `GR:cell_is_only(wx,wy, TERRAIN_LAND\|TERRAIN_ICE)`。`btn:fire(wx,wy)` 创建两个 `re_current_*` |
| `hero_spell` | `hero_ultimate`, `hero_ult`, `ultimate`, `power_3`, `p3`, `3` | `power_3` / `Power3Button` / `POWER_3` | 由当前英雄大招 controller 的 `cooldown` 决定（见英雄表）；按钮首次施放前 `cooldown_time` 只是占位值 2 | 世界点；先调用 `ut:can_fire_fn(wx,wy,store)`（所有 16 个 controller 都有），指针样式由英雄模板 `info.ultimate_pointer_style` 决定（area / 默认 point）。`btn:fire(wx,wy)` 创建 `u.controller_name` 实体，`owner=hero`，`level=u.level` |

**解锁规则与 Level 1 实测**：

- `game.store.level.locked_powers` 是数组，`true` 表示该技能在本关/模式被锁定。首个 `next-wave-sent` 事件（`group_idx == 1`）时，只有对应位置不为 `true` 才把按钮从 `locked` 改为 `unlocked`；`hero_spell` 还要求 `game_gui.heroes` 非空。
- KR3 Level 1 Campaign（`level_mode=1`）：`locked_powers = [true, true, true]`，`max_upgrade_level=5`，`locked_towers = ["tower_archer_2","tower_barrack_2","tower_mage_2","tower_rock_thrower_2"]`。因此本关调用 `cast_power` 必须返回 `ok=false, code="LOCKED"`（严格合规，不能伪造成功）。
- KR3 Level 1 Heroic（mode 2）/ Iron（mode 3）：`locked_powers = []`，`max_upgrade_level=1`；成功调用 `next-wave-sent` 后，三个按钮都变为 `unlocked`/`ready=true`，可直接 `cast_power` 成功。这是 Level 1 上获得 `cast_power ok=True` 合规路径。
- KR3 Level 2 Campaign：`locked_powers = []`；`locked_towers = ["tower_archer_3","tower_barrack_3","tower_mage_3","tower_rock_thrower_3"]`；预建 `tower_barrack_1`（slot `27`，可升至 `tower_barrack_2` 价格 160）。
- KR3 的 `PowerButton:is_disabled()` = `_disabled or mode == "locked" or mode == "cooldown"`；`unlocked`/`ready` 均可施放。

**RPC 名称**：`kr3_adapter.lua` 注册与 KR1 完全同名的主 handler：`get_meta_state`, `set_loadout`, `get_raw_static_map`, `get_raw_state`, `act_build_or_upgrade`, `act_sell_tower`, `act_set_rally_point`, `act_cast_power`, `act_move_hero`, `act_call_next_wave`；另外注册短别名 `get_static_map`, `get_state`, `build_tower`, `upgrade_tower`, `sell_tower`, `set_rally`, `cast_power`, `move_hero`, `call_next_wave`。`KRBridge` 现有方法签名保持向后兼容；新增 `cast_hero_spell` / `act_cast_hero_spell` / `cast_power`（均走 `act_cast_power` 或 `cast_power` RPC）。

## 6. 内存预算与防污染（实测）

- `KR_ADAPTER` 环境变量优先级最高；未设置时 `kr_bridge.lua` 自动加载 `tostring(KR_GAME) .. "_adapter"`（KR3 → `kr3_adapter`），只有自动推导加载失败才回退 `kr1_adapter`。
- `get_meta_state(stage_level=5)` 返回 `budget_mode="stage_budget"`、`total_stars=(5-1)*3=12`、`unlocked_level=5`、`unlocked_heroes=["hero_arivan","hero_elves_archer"]`、虚拟 `upgrades` 全 0、`spent_stars=0`；同时通过 `slot_total_stars=85`、`slot_unlocked_level=22`、`slot_upgrades` 报告真实存档（不参与预算）。
- stage budget 下未指定的科技按 0 处理（虚拟新建进度），不是继承真实存档的满级科技；未指定英雄时默认选已解锁英雄中最高档者（stage 5 → `hero_arivan`）。
- 实测：`set_loadout(hero="hero_faustus", stage_level=5)` → `HERO_LOCKED (required_level=15, unlocked_level=5)`；`set_loadout(upgrades={"thunder":5}, stage_level=5)` → `INSUFFICIENT_STARS (required=13 > available=12)`；`set_loadout(upgrades={"archers":1,"mages":1}, hero="hero_arivan", stage_level=5)` → `OK` 且进入 Level 1 后 `UP.levels` 为 archers=1,mages=1,其余 0，`store.selected_hero="hero_arivan"`。
- 覆盖通过包装 `systems.level.init` 并在其内部临时包装 `storage.load_slot` 实现；返回的 slot 先 `table.deepclone` 再改 `upgrades` / `heroes.selected`，不写回 storage 缓存或 `slot_*.lua`。
- 覆盖生效期间 `storage.save_slot` 被拦截。额外做过一次「Iron Level 1 不建塔 → 失败 → 游戏自动存档」测试：`saves_suppressed` 从 0 变为 2，随后退出并比对存档 SHA-256 完全不变（见 `slot_1.lua` `7466127a...`、`slot_2.lua` `b9ab4385...`）。
- 最终验证脚本 51 项全部通过，正常 `quit` 后进程 exit code 0，存档与运行前完全一致。
- 已知边界：Campaign Level 1 的教程会托管默认英雄 `hero_elves_archer`（`manual_hero_insertion=true`，用 API 启动时 `store.main_hero` 一直为 nil）；同关 Heroic/Iron 或其他关卡该英雄可正常插入。stage 5 的默认英雄选为 `hero_arivan`，因此 stage budget 无 hero override 时 Level 1 Campaign 仍可正常进行 hero/move_hero/hero_spell；如需显式 `hero_elves_archer` 于 Campaign Level 1 使用，建议改用 Heroic/Iron 或更高关卡。
