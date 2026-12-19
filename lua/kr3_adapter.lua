-- KR3 (Kingdom Rush Origins) specific Lua Adapter for the Kingdom Rush Bridge.
-- Runtime-verified against KR3 desktop 6.4.46 (SteamAppId 816340).
--
-- The handler names mirror kr1_adapter.lua exactly so the existing Python client,
-- runner and observation layers can talk to KR3 without protocol changes:
--   get_meta_state, set_loadout
--   get_raw_static_map, get_raw_state
--   act_build_or_upgrade, act_sell_tower, act_set_rally_point,
--   act_cast_power, act_move_hero, act_call_next_wave
-- The bridge also exposes the shorter aliases requested by the KR3 task:
--   get_static_map, get_state, build_tower, upgrade_tower, sell_tower,
--   set_rally, cast_power, move_hero, call_next_wave.
--
-- All progression overrides are memory-only: the save slot is deep-cloned before
-- being patched, and storage.save_slot is suppressed while an override is active.
-- No file in the Steam install directory or the user's save directory is touched.

local bit = require("bit")
local E = require("entity_db")
local P = require("path_db")
local W = require("wave_db")
local GR = require("grid_db")
local U = require("utils")
local V = require("klua.vector")
local signal = require("hump.signal")

local ok_menus, tower_menus_data = pcall(require, "data.tower_menus_data")
if not ok_menus then
	tower_menus_data = {}
end

local ok_up, UP = pcall(require, "upgrades")
if not ok_up then
	UP = nil
end

local ok_storage, storage = pcall(require, "storage")
if not ok_storage then
	storage = nil
end

local ok_sys, systems_mod = pcall(require, "systems")
if not ok_sys then
	systems_mod = nil
end

-- ============================================================================
-- KR3 metadata (runtime-probed; map_data is preferred when it is already loaded)
-- ============================================================================

local UPGRADE_TRACK_ORDER = {
	"archers",
	"barracks",
	"mages",
	"rocks",
	"thunder",
	"reinforcements",
}

-- Per-level star cost fallback, derived from upgrades.list (class, level, price).
local UPGRADE_COSTS = {
	archers = { 1, 1, 2, 2, 3 },
	barracks = { 1, 1, 2, 2, 3 },
	mages = { 1, 1, 2, 2, 3 },
	rocks = { 1, 1, 2, 3, 3 },
	thunder = { 2, 2, 3, 3, 3 },
	reinforcements = { 2, 3, 3, 3, 4 },
}

-- Fallback used only while data.map_data cannot be loaded yet (the settings dialog
-- runs before GGLabel / the map UI globals exist in KR3). Values were extracted from
-- the live KR3 6.4.46 data.map_data.hero_data table.
local HERO_UNLOCK_FALLBACK = {
	hero_elves_archer = 0,
	hero_arivan = 3,
	hero_catha = 6,
	hero_regson = 8,
	hero_elves_denas = 8,
	hero_rag = 10,
	hero_bravebark = 11,
	hero_veznan = 15,
	hero_xin = 15,
	hero_phoenix = 15,
	hero_durax = 15,
	hero_lynn = 15,
	hero_bruce = 15,
	hero_lilith = 15,
	hero_wilbur = 15,
	hero_faustus = 15,
}

local POWER_DEFS = {
	{
		id = "lightning",
		aliases = { "lightning", "thunder", "fire_rain", "fireball", "power_1", "p1" },
		field = "power_1",
		gui_slot = 1,
	},
	{
		id = "reinforcements",
		aliases = { "reinforcements", "reinforcement", "reinforce", "power_2", "p2" },
		field = "power_2",
		gui_slot = 2,
	},
	{
		id = "hero_spell",
		aliases = { "hero_spell", "hero_ultimate", "hero_ult", "ultimate", "power_3", "p3" },
		field = "power_3",
		gui_slot = 3,
	},
}

local POWER_ALIAS = {}
for _, def in ipairs(POWER_DEFS) do
	for _, alias in ipairs(def.aliases) do
		POWER_ALIAS[alias] = def
	end
end
POWER_ALIAS["1"] = POWER_DEFS[1]
POWER_ALIAS["2"] = POWER_DEFS[2]
POWER_ALIAS["3"] = POWER_DEFS[3]

local function refresh_upgrade_costs()
	if type(UP) ~= "table" or type(UP.list) ~= "table" then
		return
	end
	local derived = {}
	for _, item in pairs(UP.list) do
		if type(item) == "table" and item.class and item.level and item.price then
			local cls = tostring(item.class)
			local lv = tonumber(item.level)
			local price = tonumber(item.price)
			if lv and price and lv >= 1 and lv <= 5 then
				derived[cls] = derived[cls] or {}
				derived[cls][lv] = price
			end
		end
	end
	for cls, prices in pairs(derived) do
		if UPGRADE_COSTS[cls] then
			for i = 1, 5 do
				if prices[i] then
					UPGRADE_COSTS[cls][i] = prices[i]
				end
			end
		end
	end
end

refresh_upgrade_costs()

local function blank_upgrades()
	local out = {}
	for _, track in ipairs(UPGRADE_TRACK_ORDER) do
		out[track] = 0
	end
	return out
end

local function copy_upgrades(src)
	local out = blank_upgrades()
	if type(src) == "table" then
		for _, track in ipairs(UPGRADE_TRACK_ORDER) do
			out[track] = math.floor(tonumber(src[track]) or 0)
		end
	end
	return out
end

local function calc_upgrade_stars(levels)
	if type(levels) ~= "table" then
		return 0
	end
	local total = 0
	for k, lv in pairs(levels) do
		local costs = UPGRADE_COSTS[tostring(k)]
		local n = math.floor(tonumber(lv) or 0)
		if costs and n > 0 then
			for i = 1, math.min(n, #costs) do
				total = total + costs[i]
			end
		end
	end
	return total
end

local function get_loaded_map_data()
	local md = package.loaded and package.loaded["data.map_data"]
	if type(md) == "table" and type(md.hero_data) == "table" then
		return md
	end
	-- Never call require("data.map_data") before the UI globals exist: a failed
	-- require poisons LuaJIT's package.loaded sentinel for the rest of the boot.
	if rawget(_G, "GGLabel") ~= nil and package.loaded["data.map_data"] == nil then
		local ok_m, m = pcall(require, "data.map_data")
		if ok_m and type(m) == "table" and type(m.hero_data) == "table" then
			return m
		end
	end
	return nil
end

local function get_hero_unlock_levels()
	local res = {}
	for k, v in pairs(HERO_UNLOCK_FALLBACK) do
		res[k] = v
	end
	local md = get_loaded_map_data()
	if md then
		for _, d in ipairs(md.hero_data) do
			if type(d) == "table" and d.name then
				res[tostring(d.name)] = tonumber(d.available_level) or 0
			end
		end
	end
	return res
end

local function get_all_hero_names_sorted(unlock_map)
	local names = {}
	for name in pairs(unlock_map) do
		names[#names + 1] = name
	end
	table.sort(names)
	return names
end

local function pick_default_hero(unlocked_level)
	local unlock_map = get_hero_unlock_levels()
	local best_name, best_lv = nil, nil
	for name, lv in pairs(unlock_map) do
		if lv <= unlocked_level then
			-- Prefer the highest-tier unlocked hero. On KR3 campaign Level 1
			-- the first hero (hero_elves_archer) is tutorial-gated and is not
			-- inserted into store.main_hero until a later tutorial step; higher
			-- unlocked heroes such as hero_arivan (available_level=3) are
			-- inserted immediately and are fully controllable at stage 5+.
			if not best_name or lv > best_lv or (lv == best_lv and name < best_name) then
				best_name, best_lv = name, lv
			end
		end
	end
	return best_name
end

local function get_slot_total_stars(slot)
	if storage and storage.get_slot_progress then
		local ok_p, val = pcall(function()
			return storage:get_slot_progress(slot)
		end)
		if ok_p and type(val) == "number" then
			return val
		end
	end
	local fallback = 0
	for _, lvl in pairs(slot.levels or {}) do
		if type(lvl) == "table" then
			fallback = fallback + (tonumber(lvl.stars) or 0)
			if lvl[2] then
				fallback = fallback + 1
			end
			if lvl[3] then
				fallback = fallback + 1
			end
		end
	end
	return fallback
end

local function get_slot_unlocked_level(slot)
	local levels = slot.levels or {}
	local n = #levels
	for k in pairs(levels) do
		if type(k) == "number" and k > n then
			n = k
		end
	end
	return n
end

-- ============================================================================
-- Memory-only loadout override + save guard
-- ============================================================================

local sys_level_hooked = false
local save_guard_installed = false
local orig_save_slot = nil
local loadout_explicit = nil
local loadout_baseline = nil
local stage_context = nil
local save_suppressed = 0

local function active_override()
	return loadout_explicit or loadout_baseline
end

local function normalize_level_mode(value)
	local n = tonumber(value)
	if not n then
		return nil
	end
	return math.floor(n)
end

-- Star budget granted by a compliant direct jump to stage_level.
-- Campaign: (stage_level - 1) * stars_per_level.
-- Heroic / Iron: the campaign level itself must already be cleared with 3 stars
-- before the mode unlocks, so include that level's stars: stage_level * stars_per_level.
local function stage_budget_stars(stage_level, stars_per_level, level_mode)
	local lvl = math.floor(tonumber(stage_level) or 0)
	local spl = math.max(0, math.floor(tonumber(stars_per_level) or 3))
	local mode = normalize_level_mode(level_mode) or 1
	local star_levels = lvl - 1
	if mode == 2 or mode == 3 then
		star_levels = lvl
	end
	return math.max(0, star_levels) * spl
end

local function build_stage_baseline(ctx)
	return {
		upgrades = blank_upgrades(),
		has_hero_override = false,
		hero = nil,
		default_hero = pick_default_hero(ctx.stage_level),
		sandbox = false,
		budget_mode = "stage_budget",
		stage_level = ctx.stage_level,
		stars_per_level = ctx.stars_per_level,
		slot_idx = ctx.slot_idx,
		level_mode = ctx.level_mode or 1,
		implicit = true,
	}
end

local function ensure_storage()
	if not storage then
		local ok_s, st_mod = pcall(require, "storage")
		if ok_s then
			storage = st_mod
		end
	end
	return storage
end

local function ensure_systems()
	if not systems_mod then
		local ok_s, sm = pcall(require, "systems")
		if ok_s then
			systems_mod = sm
		end
	end
	return systems_mod
end

local function install_save_guard()
	if save_guard_installed or not ensure_storage() then
		return
	end
	save_guard_installed = true
	orig_save_slot = storage.save_slot
	-- While a loadout override or a stage-budget baseline is armed, never
	-- persist a slot. Default is to always block saves made through the bridge
	-- (KR_ALLOW_SAVE=1 opts out, matching the KR1 guard), so all modes
	-- (1/2/3) keep protecting the user's slot_*.lua even if the game reaches a
	-- victory/defeat auto-save during a simulated run.
	storage.save_slot = function(self, data_table, idx, should_sync, ...)
		if os.getenv("KR_ALLOW_SAVE") ~= "1" then
			save_suppressed = save_suppressed + 1
			return false
		end
		return orig_save_slot(self, data_table, idx, should_sync, ...)
	end
end

local function install_loadout_hook()
	if sys_level_hooked then
		return true
	end
	if not ensure_storage() or not ensure_systems() then
		return false
	end
	if not (systems_mod.level and type(systems_mod.level.init) == "function") then
		return false
	end
	install_save_guard()
	sys_level_hooked = true
	local orig_level_init = systems_mod.level.init
	systems_mod.level.init = function(self, store, ...)
		local ov = active_override()
		if not ov then
			return orig_level_init(self, store, ...)
		end
		local orig_load_slot = storage.load_slot
		storage.load_slot = function(st_self, idx, force)
			local s = orig_load_slot(st_self, idx, force)
			local cur = active_override()
			if not s or not cur then
				return s
			end
			-- Deep clone first: neither the storage cache nor the on-disk
			-- slot_*.lua can ever observe the override fields.
			local cloned = table.deepclone(s)
			if type(cloned.upgrades) == "table" and type(cur.upgrades) == "table" then
				for k, v in pairs(cur.upgrades) do
					if cloned.upgrades[k] ~= nil then
						cloned.upgrades[k] = v
					end
				end
			end
			if type(cloned.heroes) == "table" then
				if cur.has_hero_override and cur.hero then
					cloned.heroes.selected = cur.hero
				elseif cur.default_hero then
					cloned.heroes.selected = cur.default_hero
				end
			end
			return cloned
		end
		local ok, res = pcall(orig_level_init, self, store, ...)
		storage.load_slot = orig_load_slot
		if not ok then
			error(res)
		end
		return res
	end
	return true
end

local combat_stats_mod = nil

local function ensure_combat_stats_hook()
	local ok_c, cs = pcall(require, "combat_stats")
	if ok_c and type(cs) == "table" then
		combat_stats_mod = cs
	end
	if combat_stats_mod and ensure_systems() then
		local ok_i, res = pcall(combat_stats_mod.install, systems_mod)
		if ok_i and res == true then
			return true
		end
	end
	return false
end

local function in_active_game()
	return director
		and director.active_item
		and director.active_item.item_name == "game"
		and game
		and game.store ~= nil
end

local function is_flag_set(flags, mask)
	if not flags or not mask then
		return false
	end
	return bit.band(flags, mask) ~= 0
end

-- ============================================================================
-- Tower / power observation helpers
-- ============================================================================

local function get_template_price(template_name)
	local t = E:get_template(template_name)
	if not t then
		return 0
	end
	if t.tower and t.tower.type == "build_animation" and t.build_name and t.build_name ~= "" then
		local bt = E:get_template(t.build_name)
		return (bt and bt.tower and bt.tower.price) or 0
	end
	return (t.tower and t.tower.price) or 0
end

local function get_upgrade_options(entity, store)
	local options = {}
	if not entity or not entity.tower then
		return options
	end

	local ttype = tostring(entity.tower.type or "")
	local tlevel = tonumber(entity.tower.level) or 1
	if not tower_menus_data or not tower_menus_data[ttype] then
		local ok_m, tm = pcall(require, "data.tower_menus_data")
		if ok_m and type(tm) == "table" then
			tower_menus_data = tm
		end
	end
	local menu_group = tower_menus_data and tower_menus_data[ttype]
	if not menu_group and entity.tower_holder then
		-- Compatibility fallback for KR1-style blocked-holder naming.
		local alt = entity.tower_holder.blocked and entity.template_name or "holder"
		menu_group = tower_menus_data and tower_menus_data[alt]
	end
	if not menu_group then
		return options
	end

	local items = menu_group[tlevel] or menu_group[tostring(tlevel)]
	if not items then
		local best_lv, best_items = nil, nil
		for lv, it in pairs(menu_group) do
			local n = tonumber(lv)
			if type(it) == "table" and n and n <= tlevel and (not best_lv or n > best_lv) then
				best_lv, best_items = n, it
			end
		end
		items = best_items
	end
	if not items then
		return options
	end

	local locked = store.level and store.level.locked_towers or nil
	local gold = store.player_gold or 0
	local function is_locked_tower(target)
		if not locked then
			return false
		end
		for _, lt in ipairs(locked) do
			if tostring(lt) == tostring(target) then
				return true
			end
		end
		return false
	end

	for _, item in ipairs(items) do
		local action = item.action
		if action == "tw_upgrade" and item.action_arg ~= nil then
			local target = item.action_arg
			if not is_locked_tower(target) then
				local price = get_template_price(target)
				local t = E:get_template(target)
				local result_template = target
				if t and t.build_name and t.build_name ~= "" then
					result_template = t.build_name
				end
				table.insert(options, {
					action = "upgrade",
					action_arg = target,
					result_template = result_template,
					price = price,
					affordable = gold >= price,
				})
			end
		elseif action == "tw_unblock" and item.action_arg ~= nil then
			local price = (entity.tower_holder and entity.tower_holder.unblock_price) or 0
			table.insert(options, {
				action = "unblock",
				action_arg = item.action_arg,
				result_template = item.action_arg,
				price = price,
				affordable = gold >= price,
			})
		elseif action == "upgrade_power" and item.action_arg ~= nil and entity.powers then
			local p = entity.powers[item.action_arg]
			if p and (p.level or 0) < (p.max_level or 0) then
				local price = (p.level == 0) and p.price_base or p.price_inc
				price = tonumber(price) or 0
				table.insert(options, {
					action = "upgrade_power",
					action_arg = item.action_arg,
					result_template = item.action_arg,
					next_level = (p.level or 0) + 1,
					max_level = p.max_level,
					price = price,
					affordable = gold >= price,
				})
			end
		end
	end
	return options
end

local function get_hero_spell_context(st)
	local h = st and st.main_hero
	if not h or not h.hero then
		return nil
	end
	local u = h.hero.skills and h.hero.skills.ultimate
	if type(u) ~= "table" then
		return nil
	end
	local controller_name = u.controller_name
	local ut = controller_name and E:get_template(controller_name) or nil
	local hero_tpl = h.template_name and E:get_template(h.template_name) or nil
	local pointer_style = "point"
	if hero_tpl and hero_tpl.info and hero_tpl.info.ultimate_pointer_style then
		pointer_style = hero_tpl.info.ultimate_pointer_style
	end
	local status = st.selected_hero_status
	local skill_level = nil
	if status and type(status.skills) == "table" then
		skill_level = tonumber(status.skills.ultimate)
	end
	if not skill_level and type(u.level) == "number" then
		skill_level = u.level
	end
	return {
		hero = h.template_name,
		key = u.key,
		controller_name = controller_name,
		pointer_style = pointer_style,
		target_type = pointer_style,
		cooldown = ut and tonumber(ut.cooldown) or nil,
		skill_level = skill_level,
		can_fire = type(ut) == "table" and type(ut.can_fire_fn) == "function",
	}
end

local function extract_power_state(def, btn, store, hero_ctx)
	if not btn then
		return nil
	end
	local mode = btn.mode or "locked"
	local cd_total = tonumber(btn.cooldown_time) or 0
	local cd_rem = 0
	if mode == "cooldown" and btn.cooldown_view and btn.cooldown_view.start_ts then
		local elapsed = (store.ts or 0) - btn.cooldown_view.start_ts
		cd_rem = math.max(0, cd_total - elapsed)
	end
	local disabled = true
	if type(btn.is_disabled) == "function" then
		local ok_d, d = pcall(btn.is_disabled, btn)
		if ok_d then
			disabled = d == true
		end
	else
		disabled = btn._disabled == true
	end
	local ready = (not disabled) and mode ~= "locked" and mode ~= "cooldown"
	local out = {
		id = def.id,
		power_id = def.id,
		aliases = def.aliases,
		gui_slot = def.gui_slot,
		field = def.field,
		mode = mode,
		ready = ready,
		locked = mode == "locked",
		disabled = disabled,
		cooldown_total = cd_total,
		cooldown_remaining = math.floor(cd_rem * 100 + 0.5) / 100,
	}
	if def.id == "hero_spell" then
		out.hero_spell = hero_ctx
		if hero_ctx and hero_ctx.cooldown and mode ~= "cooldown" then
			-- Before the first cast btn.cooldown_time is only the generic
			-- widget default (2s); expose the hero ability's real cooldown.
			out.cooldown_total = hero_ctx.cooldown
		end
	end
	return out
end

local function extract_wave_group(group)
	if not group or type(group.waves) ~= "table" then
		return nil
	end
	-- KR3 wave tables still express delays/intervals in 30-FPS units (same
	-- convention as KR1) even though the simulation advances at TICK_LENGTH
	-- (1/60 s) per tick.  Runtime-verified on Level 1 Heroic:
	--   group 2 interval=450 -> 15.0 s, last_wave_ts=7.35 -> auto wave at ~22.35 s.
	local fps = FPS or 30
	local waves_out = {}
	for _, w in ipairs(group.waves) do
		local spawns_out = {}
		if type(w.spawns) == "table" then
			for _, sp in ipairs(w.spawns) do
				local creep_name = sp.creep
				local tmpl = creep_name and E:get_template(creep_name) or nil
				local vis_flags = tmpl and tmpl.vis and tmpl.vis.flags or 0
				table.insert(spawns_out, {
					creep = creep_name,
					count = sp.max or 1,
					hp_max = tmpl and tmpl.health and tmpl.health.hp_max or 0,
					armor = tmpl and tmpl.health and tmpl.health.armor or 0,
					magic_armor = tmpl and tmpl.health and tmpl.health.magic_armor or 0,
					speed = tmpl and tmpl.motion and tmpl.motion.max_speed or 0,
					flying = is_flag_set(vis_flags, F_FLYING),
					boss = is_flag_set(vis_flags, F_BOSS),
					lives_cost = tmpl and tmpl.enemy and tmpl.enemy.lives_cost or 1,
					gold = tmpl and tmpl.enemy and tmpl.enemy.gold or 0,
				})
			end
		end
		table.insert(waves_out, {
			path_id = w.path_index or 1,
			delay_s = (w.delay or 0) / fps,
			spawns = spawns_out,
		})
	end
	return {
		group_idx = group.group_idx,
		interval_s = (group.interval or 0) / fps,
		waves = waves_out,
	}
end

local function sort_slots(a, b)
	local na, nb = tonumber(a.slot_id), tonumber(b.slot_id)
	if na and nb then
		return na < nb
	end
	return tostring(a.slot_id) < tostring(b.slot_id)
end

local function sorted_locked_towers(st)
	local locked_out = {}
	if st.level and type(st.level.locked_towers) == "table" then
		for _, lt in ipairs(st.level.locked_towers) do
			locked_out[#locked_out + 1] = tostring(lt)
		end
		table.sort(locked_out)
	end
	return locked_out
end

local function sorted_locked_powers(st)
	local out = {}
	if st.level and type(st.level.locked_powers) == "table" then
		for i, v in ipairs(st.level.locked_powers) do
			out[i] = v == true
		end
	end
	return out
end

-- ============================================================================
-- Registration
-- ============================================================================

local function register(bridge)
	install_loadout_hook()
	ensure_combat_stats_hook()
	bridge.auto_dismiss_popups = true
	bridge.auto_advance_comics = false
	local last_noti_dismiss_time = 0
	local last_comics_advance = 0
	local last_noti_ts = 0

	-- Skip KR3's pre-level comic pages when the level was started through
	-- the bridge/simulator, so wait_for_scene("in_game") behaves like KR1.
	local function advance_comics()
		if not bridge.auto_advance_comics or not director then
			return
		end
		local it = director.active_item
		local raw = it and it.item_name
		if raw == "comics" then
			local now = (love.timer and love.timer.getTime and love.timer.getTime()) or os.clock()
			if now - last_comics_advance >= 0.03 then
				last_comics_advance = now
				if type(it.do_next_page) == "function" then
					pcall(it.do_next_page, it)
				elseif type(it.skip) == "function" then
					pcall(it.skip, it)
				end
			end
		elseif raw == "game" then
			bridge.auto_advance_comics = false
		end
	end

	bridge.on_update = function(dt)
		advance_comics()
		if bridge.auto_dismiss_popups and in_active_game() and game.store and not game.store.game_outcome and game.game_gui then
			local nv = game.game_gui.notiview
			if nv and not nv.hidden and game.store.paused then
				local now = (love.timer and love.timer.getTime and love.timer.getTime()) or os.clock()
				if now - last_noti_dismiss_time >= 0.5 then
					last_noti_dismiss_time = now
					pcall(function()
						nv:hide()
					end)
				end
			end
		end
	end

	-- Wrap start_level: mark that comic pages should be advanced automatically.
	local orig_start_level = bridge.handlers.start_level
	if type(orig_start_level) == "function" then
		bridge.handlers.start_level = function(args)
			local res = orig_start_level(args)
			bridge.auto_advance_comics = true
			return res
		end
	end

	bridge.handlers.set_auto_dismiss_popups = function(args)
		bridge.auto_dismiss_popups = not (args and args.enabled == false)
		return { auto_dismiss_popups = bridge.auto_dismiss_popups }
	end

	bridge.handlers.get_combat_stats = function()
		if not in_active_game() then
			error("not in active game")
		end
		ensure_combat_stats_hook()
		if not combat_stats_mod then
			error("combat_stats module unavailable")
		end
		return combat_stats_mod.get_stats(game.store)
	end

	bridge.handlers.set_auto_advance_comics = function(args)
		bridge.auto_advance_comics = not (args and args.enabled == false)
		return { auto_advance_comics = bridge.auto_advance_comics }
	end

	-- ========================================================================
	-- Meta progression (strict, memory-only stage / slot budget)
	-- ========================================================================

	bridge.handlers.get_meta_state = function(args)
		args = args or {}
		if not ensure_storage() then
			error("storage module unavailable")
		end
		refresh_upgrade_costs()
		local slot_idx = tonumber(args.slot_idx) or storage.active_slot_idx or 1
		local slot = storage:load_slot(slot_idx)
		if not slot then
			error("save slot not found: " .. tostring(slot_idx))
		end
		local slot_total_stars = get_slot_total_stars(slot)
		local slot_unlocked_level = get_slot_unlocked_level(slot)
		local slot_upgrades = copy_upgrades(slot.upgrades or {})

		local req_stage = tonumber(args.stage_level)
		local req_spl = tonumber(args.stars_per_level) or 3
		local passed_mode = normalize_level_mode(args.level_mode)
		local req_mode = passed_mode or (stage_context and stage_context.level_mode) or 1
		if req_stage and req_stage >= 1 then
			req_stage = math.floor(req_stage)
			req_spl = math.max(0, math.floor(req_spl))
			stage_context = {
				stage_level = req_stage,
				stars_per_level = req_spl,
				slot_idx = slot_idx,
				level_mode = req_mode,
			}
			loadout_baseline = build_stage_baseline(stage_context)
			if loadout_explicit
				and (loadout_explicit.budget_mode ~= "stage_budget"
					or loadout_explicit.stage_level ~= req_stage
					or loadout_explicit.stars_per_level ~= req_spl
					or (normalize_level_mode(loadout_explicit.level_mode) or 1) ~= req_mode
					or loadout_explicit.slot_idx ~= slot_idx)
			then
				loadout_explicit = nil
			end
		else
			req_stage = nil
			req_spl = nil
			stage_context = nil
			loadout_baseline = nil
		end

		local ov = active_override()
		local budget_mode, total_stars, unlocked_level, stage_level_out, spl_out
		if req_stage then
			budget_mode = "stage_budget"
			total_stars = stage_budget_stars(req_stage, req_spl, req_mode)
			unlocked_level = req_stage
			stage_level_out = req_stage
			spl_out = req_spl
		elseif ov and ov.budget_mode == "sandbox" then
			budget_mode = "sandbox"
			total_stars = slot_total_stars
			unlocked_level = slot_unlocked_level
			stage_level_out = ov.stage_level
			spl_out = ov.stars_per_level
		elseif ov and ov.budget_mode == "stage_budget" and ov.stage_level then
			budget_mode = "stage_budget"
			total_stars = stage_budget_stars(ov.stage_level, ov.stars_per_level or 3, ov.level_mode or 1)
			unlocked_level = ov.stage_level
			stage_level_out = ov.stage_level
			spl_out = ov.stars_per_level
		else
			budget_mode = "slot"
			total_stars = slot_total_stars
			unlocked_level = slot_unlocked_level
			stage_level_out = nil
			spl_out = nil
		end

		local effective_upgrades, effective_hero
		if ov then
			if type(ov.upgrades) == "table" then
				effective_upgrades = copy_upgrades(ov.upgrades)
			else
				effective_upgrades = copy_upgrades(slot_upgrades)
			end
			if ov.has_hero_override and ov.hero then
				effective_hero = ov.hero
			elseif ov.default_hero then
				effective_hero = ov.default_hero
			else
				effective_hero = slot.heroes and slot.heroes.selected or nil
			end
		else
			effective_upgrades = copy_upgrades(slot_upgrades)
			effective_hero = slot.heroes and slot.heroes.selected or nil
		end

		local unlock_map = get_hero_unlock_levels()
		local owned = slot.heroes and slot.heroes.status or nil
		local all_heroes = {}
		for _, name in ipairs(get_all_hero_names_sorted(unlock_map)) do
			if (not owned) or owned[name] ~= nil then
				all_heroes[#all_heroes + 1] = name
			end
		end
		local unlocked_heroes = {}
		for _, name in ipairs(all_heroes) do
			local req_lv = unlock_map[name] or 0
			if budget_mode == "sandbox" or unlocked_level >= req_lv then
				unlocked_heroes[#unlocked_heroes + 1] = name
			end
		end

		return {
			game_version = "kr3",
			adapter = "kr3_adapter",
			slot_idx = slot_idx,
			budget_mode = budget_mode,
			stage_level = stage_level_out,
			stars_per_level = spl_out,
			level_mode = passed_mode or (ov and ov.level_mode) or (req_stage and req_mode) or nil,
			unlocked_level = unlocked_level,
			total_stars = total_stars,
			slot_unlocked_level = slot_unlocked_level,
			slot_total_stars = slot_total_stars,
			spent_stars = calc_upgrade_stars(effective_upgrades),
			upgrades = effective_upgrades,
			slot_spent_stars = calc_upgrade_stars(slot_upgrades),
			slot_upgrades = slot_upgrades,
			selected_hero = effective_hero,
			slot_selected_hero = slot.heroes and slot.heroes.selected or nil,
			unlocked_heroes = unlocked_heroes,
			all_heroes = all_heroes,
			hero_unlock_levels = unlock_map,
			hero_data_source = get_loaded_map_data() and "data.map_data" or "kr3_runtime_fallback",
			active_override = ov and {
				upgrades = type(ov.upgrades) == "table" and copy_upgrades(ov.upgrades) or nil,
				hero = ov.has_hero_override and (ov.hero or "none") or nil,
				default_hero = ov.default_hero,
				sandbox = ov.sandbox == true,
				budget_mode = ov.budget_mode,
				stage_level = ov.stage_level,
				stars_per_level = ov.stars_per_level,
				level_mode = ov.level_mode,
				implicit = ov.implicit == true,
			} or nil,
			saves_suppressed = save_suppressed,
		}
	end

	bridge.handlers.set_loadout = function(args)
		args = args or {}
		if args.clear then
			loadout_explicit = nil
			local clear_stage = tonumber(args.stage_level)
			local clear_mode = normalize_level_mode(args.level_mode)
			if clear_stage and clear_stage >= 1 then
				local clear_spl = math.max(0, math.floor(tonumber(args.stars_per_level) or 3))
				local clear_slot_idx = tonumber(args.slot_idx) or (storage and storage.active_slot_idx) or 1
				stage_context = {
					stage_level = math.floor(clear_stage),
					stars_per_level = clear_spl,
					slot_idx = clear_slot_idx,
					level_mode = clear_mode or (stage_context and stage_context.level_mode) or 1,
				}
			elseif stage_context and clear_mode then
				stage_context.level_mode = clear_mode
			end
			loadout_baseline = stage_context and build_stage_baseline(stage_context) or nil
			local clear_res = {
				ok = true,
				code = "OK",
				message = stage_context and "loadout override cleared (stage-budget baseline retained)" or "loadout override cleared",
				stage_budget_retained = stage_context ~= nil,
				active_override = active_override() ~= nil,
			}
			if clear_mode ~= nil then
				clear_res.level_mode = clear_mode
			elseif stage_context and stage_context.level_mode then
				clear_res.level_mode = stage_context.level_mode
			end
			return clear_res
		end
		if not ensure_storage() then
			return { ok = false, code = "UNAVAILABLE", message = "storage module unavailable" }
		end
		refresh_upgrade_costs()
		local slot_idx = tonumber(args.slot_idx) or storage.active_slot_idx or 1
		local slot = storage:load_slot(slot_idx)
		if not slot then
			return { ok = false, code = "NOT_FOUND", message = "save slot not found: " .. tostring(slot_idx) }
		end
		local sandbox = args.sandbox == true
		local passed_stage = tonumber(args.stage_level)
		local passed_spl = tonumber(args.stars_per_level) or 3
		local passed_mode = normalize_level_mode(args.level_mode)
		local using_stage = nil
		if not sandbox then
			if passed_stage and passed_stage >= 1 then
				passed_stage = math.floor(passed_stage)
				passed_spl = math.max(0, math.floor(passed_spl))
				using_stage = {
					stage_level = passed_stage,
					stars_per_level = passed_spl,
					slot_idx = slot_idx,
					level_mode = passed_mode or (stage_context and stage_context.level_mode) or 1,
				}
				stage_context = using_stage
				loadout_baseline = build_stage_baseline(stage_context)
			elseif stage_context and stage_context.slot_idx == slot_idx then
				using_stage = stage_context
				if passed_mode then
					using_stage.level_mode = passed_mode
					loadout_baseline = build_stage_baseline(using_stage)
				end
			end
		end

		local slot_total_stars = get_slot_total_stars(slot)
		local slot_unlocked_level = get_slot_unlocked_level(slot)
		local budget_mode, total_stars, unlocked_level
		if sandbox then
			budget_mode = "sandbox"
			if passed_stage and passed_stage >= 1 then
				total_stars = math.max(0, math.floor(passed_stage) - 1) * math.max(0, math.floor(passed_spl))
				unlocked_level = math.floor(passed_stage)
			else
				total_stars = slot_total_stars
				unlocked_level = slot_unlocked_level
			end
		elseif using_stage then
			budget_mode = "stage_budget"
			total_stars = stage_budget_stars(using_stage.stage_level, using_stage.stars_per_level, using_stage.level_mode)
			unlocked_level = using_stage.stage_level
		else
			budget_mode = "slot"
			total_stars = slot_total_stars
			unlocked_level = slot_unlocked_level
		end

		-- Upgrades: in a stage budget unspecified tracks start at zero (virtual
		-- fresh progression), in slot/sandbox mode unspecified tracks inherit
		-- the real slot's values.
		local parsed_upgrades = nil
		local req_upgrades = args.upgrades
		if req_upgrades ~= nil then
			if type(req_upgrades) ~= "table" then
				return { ok = false, code = "INVALID_ARGS", message = "upgrades must be a dict" }
			end
			if budget_mode == "stage_budget" then
				parsed_upgrades = blank_upgrades()
			else
				parsed_upgrades = copy_upgrades(slot.upgrades or {})
			end
			for k, v in pairs(req_upgrades) do
				local key = tostring(k)
				local costs = UPGRADE_COSTS[key]
				if not costs then
					return { ok = false, code = "INVALID_ARGS", message = "unknown upgrade track: " .. key }
				end
				local num = tonumber(v)
				if not num then
					return { ok = false, code = "INVALID_ARGS", message = "upgrade level must be an integer for " .. key }
				end
				local lv = math.floor(num)
				if num ~= lv or lv < 0 or lv > #costs then
					return {
						ok = false,
						code = "INVALID_ARGS",
						message = string.format("upgrade level out of range (0..%d) for %s", #costs, key),
					}
				end
				parsed_upgrades[key] = lv
			end
			if budget_mode ~= "sandbox" then
				local cost = calc_upgrade_stars(parsed_upgrades)
				if cost > total_stars then
					return {
						ok = false,
						code = "INSUFFICIENT_STARS",
						message = string.format(
							"requested upgrades cost %d stars, but budget (%s) only allows %d stars",
							cost, budget_mode, total_stars
						),
						required_stars = cost,
						available_stars = total_stars,
						budget_mode = budget_mode,
					}
				end
			end
		elseif budget_mode == "stage_budget" then
			parsed_upgrades = blank_upgrades()
		end

		local has_hero_override = false
		local parsed_hero = nil
		local default_hero = nil
		if args.hero ~= nil then
			has_hero_override = true
			local h_req = tostring(args.hero)
			if h_req == "" or h_req == "none" or h_req == "null" then
				return {
					ok = false,
					code = "INVALID_ARGS",
					message = "KR3 requires a selected hero; pass a hero template name instead of clearing it",
				}
			end
			local unlock_map = get_hero_unlock_levels()
			local status_map = slot.heroes and slot.heroes.status
			if unlock_map[h_req] == nil or (status_map and status_map[h_req] == nil) then
				return { ok = false, code = "INVALID_TARGET", message = "unknown hero template: " .. h_req }
			end
			local req_lv = unlock_map[h_req] or 0
			if (not sandbox) and unlocked_level < req_lv then
				return {
					ok = false,
					code = "HERO_LOCKED",
					message = string.format(
						"hero %s requires unlocked level %d, but budget (%s) is at level %d",
						h_req, req_lv, budget_mode, unlocked_level
					),
					required_level = req_lv,
					unlocked_level = unlocked_level,
					budget_mode = budget_mode,
				}
			end
			parsed_hero = h_req
		elseif budget_mode == "stage_budget" then
			default_hero = pick_default_hero(unlocked_level)
			if not default_hero then
				return {
					ok = false,
					code = "HERO_LOCKED",
					message = "no hero is unlocked within the stage budget",
					unlocked_level = unlocked_level,
					budget_mode = budget_mode,
				}
			end
		end

		if not install_loadout_hook() then
			return { ok = false, code = "UNAVAILABLE", message = "systems.level.init hook could not be installed" }
		end
		loadout_explicit = {
			upgrades = parsed_upgrades,
			has_hero_override = has_hero_override,
			hero = parsed_hero,
			default_hero = default_hero,
			sandbox = sandbox,
			budget_mode = budget_mode,
			stage_level = using_stage and using_stage.stage_level or (sandbox and passed_stage or nil),
			stars_per_level = using_stage and using_stage.stars_per_level or (sandbox and passed_spl or nil),
			level_mode = passed_mode or (using_stage and using_stage.level_mode) or nil,
			slot_idx = slot_idx,
		}
		local effective_hero = parsed_hero or default_hero or (slot.heroes and slot.heroes.selected) or nil
		return {
			ok = true,
			code = "OK",
			message = "in-memory loadout override armed (save files untouched)",
			upgrades = parsed_upgrades and copy_upgrades(parsed_upgrades) or copy_upgrades(slot.upgrades or {}),
			hero = has_hero_override and (parsed_hero or "none") or nil,
			effective_hero = effective_hero,
			sandbox = sandbox,
			budget_mode = budget_mode,
			stage_level = using_stage and using_stage.stage_level or nil,
			stars_per_level = using_stage and using_stage.stars_per_level or nil,
			level_mode = passed_mode or (using_stage and using_stage.level_mode) or nil,
			stars_cost = calc_upgrade_stars(parsed_upgrades or slot.upgrades or {}),
			available_stars = total_stars,
			unlocked_level = unlocked_level,
			saves_suppressed = save_suppressed,
			persistence = "suppressed_in_memory_only",
		}
	end

	-- ========================================================================
	-- Raw static map
	-- ========================================================================

	local function handle_get_static_map(args)
		if not in_active_game() then
			error("not in active game")
		end
		local st = game.store

		-- Paths (center subpath p[1] holds the centerline)
		local paths_out = {}
		if P and P.paths then
			for pi, p in ipairs(P.paths) do
				local sp = p[1] or {}
				local nodes = {}
				for ni = 1, #sp do
					local pt = sp[ni]
					nodes[ni] = { pt.x, pt.y }
				end
				table.insert(paths_out, {
					id = pi,
					active = P.active_paths and (P.active_paths[pi] ~= false) or true,
					start_node = P:get_start_node(pi),
					end_node = P:get_end_node(pi),
					visible_start_node = P:get_visible_start_node(pi),
					visible_end_node = P:get_visible_end_node(pi),
					connected_to = P.path_connections and P.path_connections[pi] or nil,
					nodes = nodes,
				})
			end
		end

		-- Tower slots (holders + built towers + prebuilt special towers)
		local slots_out = {}
		local prebuilt_out = {}
		for _, e in pairs(st.entities) do
			if e.tower and e.tower.holder_id then
				local ro = e.tower.range_offset or { x = 0, y = 12 }
				local drp = e.tower.default_rally_pos
				local is_holder = (e.tower_holder ~= nil)
				local slot_entry = {
					slot_id = tostring(e.tower.holder_id),
					x = e.pos.x,
					y = e.pos.y,
					range_offset_x = ro.x or 0,
					range_offset_y = ro.y or 12,
					default_rally_pos = drp and { drp.x, drp.y } or nil,
					blocked = (is_holder and e.tower_holder.blocked == true) or false,
					unblock_price = (is_holder and e.tower_holder.unblock_price) or 0,
				}
				if not is_holder then
					local pb = {
						slot_id = tostring(e.tower.holder_id),
						template_name = e.template_name,
						tower_type = e.tower.type,
						level = e.tower.level or 1,
						can_be_sold = e.tower.can_be_sold == true,
						upgrade_options = get_upgrade_options(e, st),
					}
					slot_entry.prebuilt = pb
					table.insert(prebuilt_out, pb)
				elseif e.tower_holder.blocked == true then
					slot_entry.blocked_template = e.template_name
					slot_entry.unblock_options = get_upgrade_options(e, st)
				end
				table.insert(slots_out, slot_entry)
			end
		end

		table.sort(slots_out, sort_slots)
		table.sort(prebuilt_out, sort_slots)
		local empty_slots_out = {}
		local blocked_slots_out = {}
		for _, s in ipairs(slots_out) do
			if s.blocked then
				blocked_slots_out[#blocked_slots_out + 1] = s.slot_id
			elseif not s.prebuilt then
				empty_slots_out[#empty_slots_out + 1] = s.slot_id
			end
		end

		local upgrades_out = {}
		if UP and UP.levels then
			for k, v in pairs(UP.levels) do
				upgrades_out[tostring(k)] = tonumber(v) or 0
			end
		end

		local max_up_lv = (st.level and st.level.max_upgrade_level) or 5
		local b1 = E:get_template("tower_barrack_1")
		local rally_range = (b1 and b1.barrack and b1.barrack.rally_range) or 160

		return {
			game_version = "kr3",
			adapter = "kr3_adapter",
			level_idx = st.level_idx,
			level_name = st.level_name,
			level_mode = st.level_mode,
			level_difficulty = st.level_difficulty,
			ref_w = REF_W or 1024,
			ref_h = REF_H or 768,
			range_aspect = 0.7,
			barrack_rally_range = rally_range,
			max_upgrade_level = max_up_lv,
			locked_towers = sorted_locked_towers(st),
			locked_hero = (st.level and st.level.locked_hero == true) or false,
			locked_powers = sorted_locked_powers(st),
			upgrades = upgrades_out,
			prebuilt_towers = prebuilt_out,
			hero_spell = get_hero_spell_context(st),
			empty_slots = empty_slots_out,
			blocked_slots = blocked_slots_out,
			paths = paths_out,
			slots = slots_out,
		}
	end

	-- ========================================================================
	-- Raw battle state
	-- ========================================================================

	local function handle_get_state(args)
		if not in_active_game() then
			error("not in active game")
		end
		local st = game.store
		local fps = FPS or 30
		local tick_len = tonumber(st.tick_length) or tonumber(TICK_LENGTH) or (1 / fps)

		-- Next wave countdown
		local next_wave_ready = st.next_wave_group_ready
		local countdown_s = nil
		if next_wave_ready and (st.wave_group_number or 0) > 0 and next_wave_ready.interval then
			local interval_s = next_wave_ready.interval / fps
			local elapsed = (st.tick_ts or 0) - (st.last_wave_ts or 0)
			countdown_s = math.max(0, math.floor((interval_s - elapsed) * 100 + 0.5) / 100)
		end

		-- Peek at the upcoming wave even before next_wave_group_ready is set
		local preview_group = next_wave_ready
		if not preview_group and W and W.has_group then
			local next_idx = (st.wave_group_number or 0) + 1
			local ok_has, has = pcall(W.has_group, W, next_idx)
			if ok_has and has then
				local ok_g, g = pcall(W.get_group, W, next_idx)
				if ok_g and g then
					g.group_idx = next_idx
					preview_group = g
				end
			end
		end

		-- Global powers: lightning (1), reinforcements (2), hero_spell (3)
		local hero_ctx = get_hero_spell_context(st)
		local powers_out = {}
		if game.game_gui then
			for _, def in ipairs(POWER_DEFS) do
				local btn = game.game_gui[def.field]
				if btn then
					local ps = extract_power_state(def, btn, st, def.id == "hero_spell" and hero_ctx or nil)
					if ps then
						table.insert(powers_out, ps)
					end
				end
			end
		end

		-- Towers & enemies
		local towers_out = {}
		local enemies_out = {}
		for _, e in pairs(st.entities) do
			if not e.pending_removal then
				if e.tower and e.tower.holder_id then
					local is_empty = (e.tower_holder ~= nil)
					local is_building = (e.tower.type == "build_animation")
					local range = 0
					if e.attacks and e.attacks.range then
						range = e.attacks.range
					elseif e.barrack and e.barrack.rally_range then
						range = e.barrack.rally_range
					end

					local soldiers_alive, soldiers_max = 0, 0
					local rally_pos = nil
					if e.barrack then
						soldiers_max = e.barrack.max_soldiers or 0
						if type(e.barrack.soldiers) == "table" then
							for _, s in ipairs(e.barrack.soldiers) do
								if s and s.health and not s.health.dead then
									soldiers_alive = soldiers_alive + 1
								end
							end
						end
						if e.barrack.rally_pos then
							rally_pos = { e.barrack.rally_pos.x, e.barrack.rally_pos.y }
						end
					end

					local tower_powers = {}
					if type(e.powers) == "table" then
						for pname, p in pairs(e.powers) do
							tower_powers[tostring(pname)] = {
								level = p.level or 0,
								max_level = p.max_level or 0,
							}
						end
					end

					table.insert(towers_out, {
						slot_id = tostring(e.tower.holder_id),
						entity_id = e.id,
						template_name = e.template_name,
						tower_type = e.tower.type or (is_empty and "empty" or "unknown"),
						level = e.tower.level or 0,
						is_empty = is_empty,
						is_building = is_building,
						blocked = (e.tower_holder and e.tower_holder.blocked == true) or false,
						spent = e.tower.spent or 0,
						can_be_sold = (not is_empty) and (e.tower.can_be_sold == true),
						x = e.pos.x,
						y = e.pos.y,
						range = range,
						rally_pos = rally_pos,
						soldiers_alive = soldiers_alive,
						soldiers_max = soldiers_max,
						powers = next(tower_powers) and tower_powers or nil,
						upgrade_options = get_upgrade_options(e, st),
					})
				elseif e.enemy and e.health and not e.health.dead then
					local vis_flags = e.vis and e.vis.flags or 0
					local blockers = 0
					if type(e.enemy.blockers) == "table" then
						for _ in pairs(e.enemy.blockers) do
							blockers = blockers + 1
						end
					end
					local np = e.nav_path or {}
					table.insert(enemies_out, {
						id = e.id,
						template_name = e.template_name,
						x = e.pos.x,
						y = e.pos.y,
						path_id = np.pi or np.path_index or 1,
						subpath_id = np.spi or 1,
						node_idx = np.ni or 1,
						hp = e.health.hp or 0,
						hp_max = e.health.hp_max or 1,
						armor = e.health.armor or 0,
						magic_armor = e.health.magic_armor or 0,
						speed = e.motion and e.motion.max_speed or 0,
						flying = is_flag_set(vis_flags, F_FLYING),
						boss = is_flag_set(vis_flags, F_BOSS),
						lives_cost = e.enemy.lives_cost or 1,
						gold = e.enemy.gold or 0,
						blocked_by = blockers,
					})
				end
			end
		end

		table.sort(towers_out, sort_slots)
		local empty_slots_out = {}
		local blocked_slots_out = {}
		for _, t in ipairs(towers_out) do
			if t.blocked then
				blocked_slots_out[#blocked_slots_out + 1] = t.slot_id
			elseif t.is_empty then
				empty_slots_out[#empty_slots_out + 1] = t.slot_id
			end
		end

		-- Hero
		local hero_out = nil
		if st.main_hero and st.main_hero.hero then
			local h = st.main_hero
			local health = h.health or {}
			local hp = health.hp or 0
			local hp_max = health.hp_max or 1
			local is_dead = health.dead == true
			local respawn_rem = 0.0
			if is_dead and health.dead_lifetime then
				local elapsed = (st.tick_ts or 0) - (health.death_ts or st.tick_ts or 0)
				respawn_rem = math.max(0.0, math.floor((health.dead_lifetime - elapsed) * 10 + 0.5) / 10)
			end
			local in_combat = (h.soldier and h.soldier.target_id ~= nil) or false
			local rally = nil
			if h.nav_rally and h.nav_rally.pos then
				rally = { h.nav_rally.pos.x, h.nav_rally.pos.y }
			end
			hero_out = {
				id = h.id,
				template_name = h.template_name,
				level = h.hero.level or 1,
				xp = h.hero.xp or 0,
				x = h.pos.x,
				y = h.pos.y,
				hp = hp,
				hp_max = hp_max,
				dead = is_dead,
				respawn_remaining_s = respawn_rem,
				in_combat = in_combat,
				rally_pos = rally,
				ultimate = hero_ctx,
			}
		end

		return {
			game_version = "kr3",
			adapter = "kr3_adapter",
			macro = {
				gold = st.player_gold or 0,
				lives = st.lives or 0,
				tick = st.tick or 0,
				tick_ts = math.floor((st.tick_ts or 0) * 100 + 0.5) / 100,
				paused = st.paused == true,
				time_scale = game.DBG_TIME_MULT or 1,
				wave = st.wave_group_number or 0,
				wave_total = st.wave_group_total or 0,
				waves_finished = st.waves_finished == true,
				can_call_next_wave = next_wave_ready ~= nil,
				next_wave_countdown_s = countdown_s,
				tick_length = tick_len,
				outcome = st.game_outcome,
				level_idx = st.level_idx,
				level_name = st.level_name,
				level_mode = st.level_mode,
				level_difficulty = st.level_difficulty,
				max_upgrade_level = st.level and st.level.max_upgrade_level or nil,
			},
			powers = powers_out,
			towers = towers_out,
			enemies = enemies_out,
			hero = hero_out,
			next_wave = extract_wave_group(preview_group),
			empty_slots = empty_slots_out,
			blocked_slots = blocked_slots_out,
		}
	end

	bridge.handlers.get_raw_static_map = handle_get_static_map
	bridge.handlers.get_static_map = handle_get_static_map
	bridge.handlers.get_raw_state = handle_get_state
	bridge.handlers.get_state = handle_get_state

	-- ========================================================================
	-- Atomic action handlers (uniform result code contract)
	-- ========================================================================

	local function action_res(ok, code, message, extra)
		local r = { ok = ok, code = code, message = message or "" }
		if extra then
			for k, v in pairs(extra) do
				r[k] = v
			end
		end
		return r
	end

	local function find_slot_entity(store, slot_id)
		local sid = tostring(slot_id)
		for _, e in pairs(store.entities) do
			if not e.pending_removal and e.tower and e.tower.holder_id and tostring(e.tower.holder_id) == sid then
				return e
			end
		end
		return nil
	end

	local function tick_once(store)
		if game and game.simulation and type(game.simulation.do_tick) == "function" then
			local ok_t, err_t = pcall(function()
				game.simulation:do_tick()
			end)
			if not ok_t then
				return false, err_t
			end
		end
		return true
	end

	local function maybe_tick_if_paused(store)
		if store.paused then
			return tick_once(store)
		end
		return true
	end

	local function handle_build_or_upgrade(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local slot_id = args and args.slot_id
		local target = args and args.target
		if not slot_id or target == nil then
			return action_res(false, "INVALID_ARGS", "slot_id and target are required")
		end
		local target_s = tostring(target)

		local e = find_slot_entity(st, slot_id)
		if not e then
			return action_res(false, "NOT_FOUND", "slot not found: " .. tostring(slot_id))
		end
		if e.tower.type == "build_animation" then
			return action_res(false, "BUSY", "tower is currently under construction")
		end

		local options = get_upgrade_options(e, st)
		local matched = nil
		for _, opt in ipairs(options) do
			if tostring(opt.action_arg) == target_s or tostring(opt.result_template) == target_s then
				matched = opt
				break
			end
		end
		if not matched then
			return action_res(
				false,
				"INVALID_TARGET",
				"target '" .. target_s .. "' is not a valid upgrade for slot " .. tostring(slot_id)
			)
		end
		if not matched.affordable then
			return action_res(
				false,
				"INSUFFICIENT_GOLD",
				string.format("need %dg, have %dg", matched.price, st.player_gold or 0),
				{ price = matched.price, gold = st.player_gold or 0 }
			)
		end

		if matched.action == "upgrade_power" then
			local p = e.powers and e.powers[matched.action_arg]
			if not p or (p.level or 0) >= (p.max_level or 0) then
				return action_res(false, "INVALID_TARGET", "power already maxed or missing")
			end
			local price = matched.price
			p.level = (p.level or 0) + 1
			p.changed = true
			st.player_gold = (st.player_gold or 0) - price
			e.tower.spent = (e.tower.spent or 0) + price
			signal.emit("tower-power-upgraded", e, p)
			return action_res(true, "OK", "upgraded tower power " .. tostring(matched.action_arg), {
				slot_id = tostring(slot_id),
				target = matched.action_arg,
				level = p.level,
				price = price,
				gold_after = st.player_gold,
			})
		end

		-- tw_upgrade and tw_unblock both go through tower.upgrade_to in KR3.
		e.tower.upgrade_to = matched.action_arg
		signal.emit("tower-built")
		local ok_tick, tick_err = maybe_tick_if_paused(st)
		if not ok_tick then
			return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
		end
		return action_res(true, "OK", "scheduled build/upgrade to " .. tostring(matched.result_template), {
			slot_id = tostring(slot_id),
			target = matched.action_arg,
			result_template = matched.result_template,
			price = matched.price,
			gold_after = st.player_gold,
		})
	end

	bridge.handlers.act_build_or_upgrade = handle_build_or_upgrade
	bridge.handlers.build_tower = handle_build_or_upgrade
	bridge.handlers.upgrade_tower = handle_build_or_upgrade

	local function handle_sell_tower(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local slot_id = args and args.slot_id
		if not slot_id then
			return action_res(false, "INVALID_ARGS", "slot_id is required")
		end
		local e = find_slot_entity(st, slot_id)
		if not e then
			return action_res(false, "NOT_FOUND", "slot not found: " .. tostring(slot_id))
		end
		if e.tower_holder then
			return action_res(false, "INVALID_TARGET", "slot is already empty")
		end
		if not e.tower.can_be_sold then
			return action_res(false, "UNAVAILABLE", "tower cannot be sold")
		end
		e.tower.sell = true
		local ok_tick, tick_err = maybe_tick_if_paused(st)
		if not ok_tick then
			return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
		end
		return action_res(true, "OK", "sold tower on slot " .. tostring(slot_id), {
			slot_id = tostring(slot_id),
			gold_after = st.player_gold,
		})
	end

	bridge.handlers.act_sell_tower = handle_sell_tower
	bridge.handlers.sell_tower = handle_sell_tower

	local function handle_set_rally_point(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local slot_id = args and args.slot_id
		local wx = tonumber(args and args.x)
		local wy = tonumber(args and args.y)
		if not slot_id or not wx or not wy then
			return action_res(false, "INVALID_ARGS", "slot_id, x, y are required")
		end
		local e = find_slot_entity(st, slot_id)
		if not e then
			return action_res(false, "NOT_FOUND", "slot not found: " .. tostring(slot_id))
		end
		if not e.barrack then
			return action_res(false, "INVALID_TARGET", "tower on slot " .. tostring(slot_id) .. " is not a barrack")
		end

		local b = e.barrack
		local ro = e.tower.range_offset or { x = 0, y = 12 }
		local rc = V.v(e.pos.x + (ro.x or 0), e.pos.y + (ro.y or 12))
		if not U.is_inside_ellipse(V.v(wx, wy), rc, b.rally_range) then
			return action_res(false, "OUT_OF_RANGE", "rally point outside barrack rally range")
		end
		if not b.rally_anywhere then
			if not (P:valid_node_nearby(wx, wy, nil, NF_RALLY) and GR:cell_is_only(wx, wy, b.rally_terrains)) then
				return action_res(false, "INVALID_POS", "rally point is not on valid road/terrain")
			end
		end

		b.rally_pos = V.v(wx, wy)
		b.rally_new = true
		local ok_tick, tick_err = maybe_tick_if_paused(st)
		if not ok_tick then
			return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
		end
		return action_res(true, "OK", "set rally point", {
			slot_id = tostring(slot_id),
			x = wx,
			y = wy,
		})
	end

	bridge.handlers.act_set_rally_point = handle_set_rally_point
	bridge.handlers.set_rally = handle_set_rally_point

	local function fire_power_button(btn, wx, wy)
		local ok_f, err_f = pcall(function()
			btn:fire(wx, wy)
		end)
		return ok_f, err_f
	end

	local function handle_cast_power(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local power_id = args and args.power_id
		local wx = tonumber(args and args.x)
		local wy = tonumber(args and args.y)
		if not power_id or not wx or not wy then
			return action_res(false, "INVALID_ARGS", "power_id, x, y are required")
		end
		if not game.game_gui then
			return action_res(false, "UNAVAILABLE", "game_gui not initialized")
		end
		local key = string.lower(tostring(power_id))
		local def = POWER_ALIAS[key]
		if not def then
			return action_res(false, "NOT_FOUND", "unknown power_id: " .. tostring(power_id))
		end
		local btn = game.game_gui[def.field]
		if not btn then
			if def.id == "hero_spell" then
				return action_res(false, "LOCKED", "no hero spell is available in this level")
			end
			return action_res(false, "UNAVAILABLE", "power button not initialized: " .. tostring(power_id))
		end
		local mode = btn.mode or "locked"
		if mode == "locked" then
			return action_res(false, "LOCKED", string.format("power '%s' is locked in this level/mode", def.id), {
				power_id = def.id,
				gui_slot = def.gui_slot,
				mode = mode,
			})
		end
		if mode == "cooldown" or (type(btn.is_disabled) == "function" and btn:is_disabled()) then
			local remaining = 0
			local cd_total = tonumber(btn.cooldown_time) or 0
			if btn.cooldown_view and btn.cooldown_view.start_ts then
				remaining = math.max(0, cd_total - ((st.ts or 0) - btn.cooldown_view.start_ts))
			end
			return action_res(false, "ON_COOLDOWN", string.format("power '%s' is on cooldown", def.id), {
				power_id = def.id,
				gui_slot = def.gui_slot,
				mode = mode,
				cooldown_total = cd_total,
				cooldown_remaining = math.floor(remaining * 100 + 0.5) / 100,
			})
		end

		if def.id == "lightning" then
			local level = st.level
			local ok_pos = (not GR:cell_is(wx, wy, TERRAIN_CLIFF))
				and (not GR:cell_is(wx, wy, TERRAIN_FAERIE))
				and (
					P:valid_node_nearby(wx, wy, 1.4285714285714286, NF_POWER_1)
					or (level and level.fn_can_power and level:fn_can_power(st, GUI_MODE_POWER_1, V.v(wx, wy)))
					or GR:cell_is(wx, wy, TERRAIN_WATER)
				)
			if not ok_pos then
				return action_res(false, "INVALID_POS", "invalid target position for lightning")
			end
			local ok_f, err_f = fire_power_button(btn, wx, wy)
			if not ok_f then
				return action_res(false, "UNAVAILABLE", "power fire failed: " .. tostring(err_f))
			end
			local ok_tick, tick_err = maybe_tick_if_paused(st)
			if not ok_tick then
				return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
			end
			return action_res(true, "OK", "cast power lightning", {
				power_id = def.id,
				gui_slot = def.gui_slot,
				x = wx,
				y = wy,
				cooldown_total = btn.cooldown_time,
			})
		elseif def.id == "reinforcements" then
			local ok_pos = P:valid_node_nearby(wx, wy, nil, NF_RALLY)
				and GR:cell_is_only(wx, wy, bit.bor(TERRAIN_LAND, TERRAIN_ICE))
			if not ok_pos then
				return action_res(false, "INVALID_POS", "invalid target position for reinforcements")
			end
			local ok_f, err_f = fire_power_button(btn, wx, wy)
			if not ok_f then
				return action_res(false, "UNAVAILABLE", "power fire failed: " .. tostring(err_f))
			end
			local ok_tick, tick_err = maybe_tick_if_paused(st)
			if not ok_tick then
				return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
			end
			return action_res(true, "OK", "cast power reinforcements", {
				power_id = def.id,
				gui_slot = def.gui_slot,
				x = wx,
				y = wy,
				cooldown_total = btn.cooldown_time,
			})
		else
			-- hero_spell: KR3 power_3 creates the selected hero's ultimate
			-- controller at the clicked point. Let pending hero inserts settle
			-- first so game_gui:entity_by_id(hero_id) can find the hero.
			local ok_pre = tick_once(st)
			if not ok_pre then
				return action_res(false, "UNAVAILABLE", "simulation tick failed before hero spell")
			end
			local hero_ui = game.game_gui.heroes and game.game_gui.heroes[1]
			local he = hero_ui and game.game_gui:entity_by_id(hero_ui.hero_id) or nil
			if not he and st.main_hero then
				-- Fallback only when main_hero is already in the live entity table.
				he = st.entities[st.main_hero.id]
			end
			if not he or not he.hero then
				return action_res(false, "UNAVAILABLE", "hero entity is not available yet; try again after a simulation tick")
			end
			local u = he.hero.skills and he.hero.skills.ultimate
			if type(u) ~= "table" or not u.controller_name then
				return action_res(false, "NOT_FOUND", "selected hero has no ultimate controller")
			end
			local ut = E:get_template(u.controller_name)
			if not ut then
				return action_res(false, "NOT_FOUND", "ultimate controller template missing: " .. tostring(u.controller_name))
			end
			if type(ut.can_fire_fn) == "function" then
				local ok_c, can_fire = pcall(function()
					return ut:can_fire_fn(wx, wy, st)
				end)
				if not ok_c then
					return action_res(false, "UNAVAILABLE", "hero spell target check failed: " .. tostring(can_fire))
				end
				if not can_fire then
					return action_res(false, "INVALID_POS", "invalid target position for hero_spell", {
						power_id = def.id,
						hero = he.template_name,
						controller_name = u.controller_name,
						pointer_style = get_hero_spell_context(st) and get_hero_spell_context(st).pointer_style or nil,
					})
				end
			end
			local ok_f, err_f = fire_power_button(btn, wx, wy)
			if not ok_f then
				return action_res(false, "UNAVAILABLE", "hero spell fire failed: " .. tostring(err_f))
			end
			local mode_after = btn.mode
			local ok_tick, tick_err = maybe_tick_if_paused(st)
			if not ok_tick then
				return action_res(false, "UNAVAILABLE", "simulation tick failed after hero spell")
			end
			if mode_after ~= "cooldown" and btn.mode ~= "cooldown" then
				return action_res(false, "UNAVAILABLE", "hero spell did not enter cooldown")
			end
			local ctx = get_hero_spell_context(st)
			return action_res(true, "OK", "cast hero spell " .. tostring(u.key or u.controller_name), {
				power_id = def.id,
				gui_slot = def.gui_slot,
				hero = he.template_name,
				ability_key = u.key,
				controller_name = u.controller_name,
				pointer_style = ctx and ctx.pointer_style or nil,
				x = wx,
				y = wy,
				cooldown_total = btn.cooldown_time,
			})
		end
	end

	bridge.handlers.act_cast_power = handle_cast_power
	bridge.handlers.cast_power = handle_cast_power

	local function handle_move_hero(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local wx = tonumber(args and args.x)
		local wy = tonumber(args and args.y)
		if not wx or not wy then
			return action_res(false, "INVALID_ARGS", "x and y are required")
		end
		local h = st.main_hero
		if not h or not h.hero then
			return action_res(false, "NOT_FOUND", "no active hero in this level")
		end
		if h.health and h.health.dead then
			return action_res(false, "HERO_DEAD", "hero is currently dead/respawning")
		end

		local dest = V.v(wx, wy)
		local nav = h.nav_grid
		if h.nav_rally.requires_node_nearby and not P:valid_node_nearby(wx, wy, nil, NF_RALLY) then
			return action_res(false, "INVALID_POS", "hero target not near valid road node")
		end
		if nav and nav.valid_terrains_dest and not GR:cell_is_only(wx, wy, nav.valid_terrains_dest) then
			return action_res(false, "INVALID_POS", "hero target on invalid terrain")
		end
		if nav and not nav.ignore_waypoints then
			local wps = GR:find_waypoints(h.pos, h.nav_rally.pos, dest, nav.valid_terrains)
			if not wps then
				return action_res(false, "INVALID_POS", "no walkable path to hero target")
			end
			nav.waypoints = wps
		end

		h.nav_rally.new = true
		h.nav_rally.pos = dest
		h.nav_rally.center = V.vclone(dest)
		local ok_tick, tick_err = maybe_tick_if_paused(st)
		if not ok_tick then
			return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
		end
		return action_res(true, "OK", "hero moving to target", { x = wx, y = wy })
	end

	bridge.handlers.act_move_hero = handle_move_hero
	bridge.handlers.move_hero = handle_move_hero

	local function handle_call_next_wave(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		if not st.next_wave_group_ready then
			return action_res(false, "UNAVAILABLE", "next wave is not ready to be called")
		end
		st.send_next_wave = true
		local ok_tick, tick_err = maybe_tick_if_paused(st)
		if not ok_tick then
			return action_res(false, "UNAVAILABLE", "simulation tick failed: " .. tostring(tick_err))
		end
		return action_res(true, "OK", "next wave called", {
			wave = st.wave_group_number or 0,
			gold_after = st.player_gold or 0,
		})
	end

	bridge.handlers.act_call_next_wave = handle_call_next_wave
	bridge.handlers.call_next_wave = handle_call_next_wave
end

return {
	register = register,
}
