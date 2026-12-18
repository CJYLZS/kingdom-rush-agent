# Kingdom Rush (初代) LLM Agent 原型开发 TODO

> **项目目标**：通过对《Kingdom Rush》初代（PC/Steam 版）进行零侵入脚本挂载，抽象出一层**版本解耦的“结构化观测 + 语义化动作 + 倍速评测运行器”**接口，让长思考通用大模型通过**编写规则策略脚本 + 倍速实机评测 + 结构化战报复盘**的闭环反复进化并稳定通关。

---

## Phase 0：游戏环境勘探与内部结构确认
- [x] 确认本机游戏安装目录、版本及底层运行时（Steam 版通常为 LÖVE2D + LuaJIT，检查 `love.dll` / `lua51.dll` 及打包在 exe 或资源中的 Lua 脚本）
- [x] 提取/查看游戏核心 Lua 脚本结构，梳理并记录关键模块与对象路径（详见 `docs/phase0_internals.md`）：
  - [x] 主循环与时间控制（`update`、暂停/恢复、倍速）
  - [x] 关卡状态（金币、红心、波次进度、胜负结算）
  - [x] 静态地形（路径节点 `paths`、可建塔空地 `holders` / `slots`）
  - [x] 实体表（防御塔、兵营士兵、英雄、敌人及抗性/飞行/血量属性）
  - [x] 下一波预告数据结构（入口、出怪列表、提前召怪接口）
  - [x] 玩家操作对应的内部函数（建塔、升级/转职、卖塔、设集结点、放火雨、召援军、移动英雄、提前开波）

## Phase 1：注入方案与本地通信桥接（Bridge）
- [x] 选定并验证最轻量的非侵入式注入方式（采用游戏原生 CLI `-custom_script kr_bridge` + `SteamAppId=246420`，零修改游戏目录与存档、无需 C++ DLL Proxy）
- [x] 在游戏主循环中接入轻量本地通信协议（非阻塞 TCP + NDJSON，`lua/kr_bridge.lua` <-> `kr_agent/bridge.py`），打通 `游戏进程 <-> Python Agent` 双向通信
- [x] 实现基础控制接口并验证（`scripts/verify_bridge.py` 端到端通过）：
  - [x] `get_scene_state()`：识别当前处于设置弹窗 / 选关 / 战斗中 / 胜利 / 失败（并附带 `start_level` / `restart_level` / `step`）
  - [x] `pause()` / `resume()`：大模型思考期间自动暂停，指令下发后恢复
  - [x] `set_time_scale(scale)`：基于原生 `game.DBG_TIME_MULT`，实测 4x 精确达到 4.00x 仿真倍速

## Phase 2：状态抽象层（Observation Abstraction，版本解耦架构）
- [x] **静态地形摘要（每关开局导出一次，纯 Python 版本无关实现 `kr_agent/observation.py`）**：
  - [x] 将每条路径按真实弧长归一化为 `0% ~ 100%` 的进度坐标系（含 `progress_pct <-> (x, y)` 双向映射）
  - [x] 列出所有塔位 `slot_id`，基于椭圆射程预计算每个塔位覆盖的路径区间、相邻塔位关系与 Kill Zone 推荐排序
- [x] **动态战况快照（每次决策点导出 JSON，底层 `lua/kr1_adapter.lua` 仅吐 Raw 数据）**：
  - [x] 宏观状态：金币、红心、当前波次/总波次、下一波预告（各入口怪种/数量/物抗/魔抗/飞行/Boss）、技能 CD（通用 `powers` 列表）
  - [x] 已建防御塔：槽位、类型、等级、升级选项与实时造价、特技等级、兵营集结点进度与士兵存活数
  - [x] 战场敌情聚类：按 `path_id + 10% 进度分桶` 聚合小怪，单独高亮 Boss、飞行单位与突破警戒线（≥ 70%）的高危目标
  - [x] 英雄状态：当前位置（`path_id + progress_pct`）、血量百分比、存活/复活状态
- [x] **可插拔游戏数值参考表**：定义 `GameCatalog` 接口并实现初代 `KR1Catalog`（`kr_agent/catalog/kr1.py`），支持一键渲染为模型静态上下文

## Phase 3：动作抽象层与倍速策略运行器（Action Abstraction & Runner，版本解耦）
- [x] 封装底层原子动作（`lua/kr1_adapter.lua`）与版本无关高层语义动作（`kr_agent/actions.py`），统一返回结构化结果码（`OK` / `INSUFFICIENT_GOLD` / `ON_COOLDOWN` / `INVALID_POS` / `OUT_OF_RANGE` 等）：
  - [x] `build_tower(slot_id, tower_type)`
  - [x] `upgrade_tower(slot_id, target)` / `sell_tower(slot_id)`
  - [x] `set_rally_point(slot_id, path_id, progress_pct)`
  - [x] `cast_fire_rain(path_id, progress_pct, lead_pct)`（支持按敌情聚类与提前量偏移）
  - [x] `spawn_reinforcements(path_id, progress_pct)`
  - [x] `move_hero(path_id, progress_pct)`
  - [x] `call_next_wave()`
- [x] 实现统一策略协议 `Strategy.step(static_map, snapshot, api)` 与**倍速评测运行器（`kr_agent/runner.py`）**：
  - [x] 无需实时暂停，支持 `4x~8x` 倍速自动跑完整局
  - [x] 自动记录结构化战报 `RunReport`（胜负/星级、每次漏怪明细、每波经济与塔配置、技能/动作日志、脚本异常捕获）
- [x] 在第 1 关（南港）编写验证脚本（`scripts/verify_actions_and_runner.py`），逐一实测所有动作并以 6x 倍速无暂停 3 星通关（20/20 红心，29/29 动作全部成功）

## Phase 4：Agent 策略开发 Skill 与一键仿真/复盘工具链
- [x] 提供一键命令行仿真与地图勘探工具（`scripts/run_strategy.py`）：
  - [x] 支持 `--dump-map --level N` 导出关卡 `StaticMapSummary` 与 `--print-catalog` 输出塔防数值表
  - [x] 支持单关/多关（`--level` / `--levels`）、倍速（`--speed`）、免重启挂载（`--attach` / `--keep-open`）
  - [x] 自动打印 Markdown `RunReport` 并将完整 JSON 战报与动作日志保存至 `runs/`
- [x] 编写工作区 Skill（`.agents/skills/kr-strategy-dev/SKILL.md`）与示例通用策略（`strategies/example_general.py`）：
  - [x] 完整说明「勘探地图 -> 编写策略脚本 -> 倍速仿真 -> 阅读战报复盘迭代」标准工作流
  - [x] 给出 `static_map`、`snapshot`、`ActionAPI` 契约参考与漏怪/闲置金币/失败动作诊断手册

## Phase 5：通关验证、通用策略沉淀与多版本迁移
- [x] 在前期关卡（第 1–4 关）普通难度跑通「生成 -> 8x 倍速无人值守评测 -> 复盘 -> 迭代通关」全自动闭环（L1/L2 3★、L3 2★、L4 通关）
- [ ] 持续沉淀**共享战术模块（`strategies/common.py`）+ 一关一策（`strategies/levelXX.py`）**，挑战后续关卡（含飞行怪/Boss/Lv4 特化）与老兵难度（`--diff 3`）
- [ ] 评估不同通用大模型的策略编写能力、迭代收敛轮次与成本，并验证向其他版本 Kingdom Rush 的低成本适配

## Phase 6：Agent 接入体验与 Skill / 框架易用性优化（DSH 实测痛点）
- [ ] **降低陌生 Agent 的 API 探索开销（避免翻 `decompiled/` / `lua/` 源码）**：
  - 实测中 DSH 首次写策略前花费了 40+ 次工具调用去 `grep/read` `upgrades.lua` 与 `kr1_adapter.lua`，说明 Skill 与命令输出的自包含程度还不够高。
  - 在 `SKILL.md` 中补充可直接套用的 `get_loadout(meta_state)` 完整模板、关卡科技上限说明、`ActionResult` 字段及 `snapshot`/`static_map` 关键示例，并明确提示“无需查阅游戏源码”。
- [ ] **侦察信息一站式输出（减少多次冷启动与工具往返）**：
  - 在 `--dump-map --level N` 中直接附带本关 `max_upgrade_level`（科技等级上限）、当前存档 `total_stars` / `unlocked_level` / `unlocked_heroes`，并考虑提供一键侦察参数，避免 Agent 分别多次启动游戏跑 `--dump-map`、`--dump-meta`、`--print-catalog`。
- [ ] **提升受限沙盒环境下的运行体验**：
  - 梳理 `run_strategy.py` 启动 Steam 游戏进程与写入 `runs/` 目录的权限边界，减少 `workspace-write` 沙盒下的反复提权/重试开销。
