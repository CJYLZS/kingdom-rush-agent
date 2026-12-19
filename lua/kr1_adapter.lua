-- KR1-specific Lua Adapter for the Kingdom Rush Bridge.
-- Exports version-agnostic RawStaticMap and RawBattleState payloads.
-- Swapping to KR2/KR3/KR4 only requires replacing/adapting this adapter.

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

local ok_map_data, map_data_mod = pcall(require, "data.map_data")
if not ok_map_data then
	map_data_mod = nil
end

local HERO_UNLOCK_FALLBACK = {
	hero_gerald = 4,
	hero_alleria = 6,
	hero_malik = 8,
	hero_bolin = 8,
	hero_magnus = 9,
	hero_ignus = 11,
	hero_denas = 12,
	hero_elora = 12,
	hero_ingvar = 12,
	hero_hacksaw = 12,
	hero_oni = 12,
	hero_thor = 12,
	hero_10yr = 12,
}

local function get_hero_unlock_levels()
	local res = {}
	if not map_data_mod then
		local ok_m, md = pcall(require, "data.map_data")
		if ok_m then map_data_mod = md end
	end
	if map_data_mod and map_data_mod.hero_data then
		for _, d in ipairs(map_data_mod.hero_data) do
			if d.name and d.available_level then
				res[tostring(d.name)] = tonumber(d.available_level) or 1
			end
		end
	else
		for k, v in pairs(HERO_UNLOCK_FALLBACK) do
			res[k] = v
		end
	end
	return res
end

local UPGRADE_COSTS = {
	archers = { 1, 1, 2, 2, 3 },
	barracks = { 1, 1, 2, 2, 3 },
	mages = { 1, 1, 2, 2, 3 },
	engineers = { 1, 1, 2, 3, 3 },
	rain = { 2, 2, 3, 3, 3 },
	reinforcements = { 2, 3, 3, 3, 4 },
}

local function calc_upgrade_stars(levels)
	if not levels then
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

local loadout_override = nil
local sys_level_hooked = false
local save_guard_installed = false
local save_suppressed = 0

local function install_save_guard()
	if save_guard_installed then
		return
	end
	if not storage then
		local ok_st, st_mod = pcall(require, "storage")
		if ok_st then storage = st_mod end
	end
	if not storage or type(storage.save_slot) ~= "function" then
		return
	end
	save_guard_installed = true
	local orig_save_slot = storage.save_slot
	storage.save_slot = function(st_self, data_table, idx, should_sync, ...)
		if os.getenv("KR_ALLOW_SAVE") ~= "1" then
			save_suppressed = save_suppressed + 1
			return false
		end
		return orig_save_slot(st_self, data_table, idx, should_sync, ...)
	end
end

local function install_loadout_hook()
	install_save_guard()
	if not systems_mod then
		local ok_s, sm = pcall(require, "systems")
		if ok_s then systems_mod = sm end
	end
	if not storage then
		local ok_st, st_mod = pcall(require, "storage")
		if ok_st then storage = st_mod end
	end
	if sys_level_hooked or not systems_mod or not systems_mod.level or not systems_mod.level.init or not storage then
		return
	end
	sys_level_hooked = true
	local orig_level_init = systems_mod.level.init
	systems_mod.level.init = function(self, store, ...)
		if not loadout_override then
			return orig_level_init(self, store, ...)
		end
		local orig_load_slot = storage.load_slot
		storage.load_slot = function(st_self, idx, force)
			local s = orig_load_slot(st_self, idx, force)
			if not s or not loadout_override then
				return s
			end
			-- Deepclone so neither storage cache nor slot_*.lua on disk is ever mutated
			local cloned = table.deepclone(s)
			if loadout_override.upgrades and cloned.upgrades then
				for k, v in pairs(loadout_override.upgrades) do
					if cloned.upgrades[k] ~= nil then
						cloned.upgrades[k] = v
					end
				end
			end
			if loadout_override.has_hero_override and cloned.heroes then
				cloned.heroes.selected = loadout_override.hero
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
end

local combat_stats_mod = nil

local function ensure_combat_stats_hook()
	local ok_c, cs = pcall(require, "combat_stats")
	if ok_c and type(cs) == "table" then
		combat_stats_mod = cs
	end
	if not systems_mod then
		local ok_s, sm = pcall(require, "systems")
		if ok_s then
			systems_mod = sm
		end
	end
	if combat_stats_mod and systems_mod then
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

local function get_template_price(template_name)
	local t = E:get_template(template_name)
	if not t then
		return 0
	end
	if t.tower and t.tower.type == "build_animation" and t.build_name then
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

	local ttype = entity.tower.type
	local tlevel = entity.tower.level or 1
	local menu_key = ttype
	if entity.tower_holder then
		menu_key = entity.tower_holder.blocked and entity.template_name or "holder"
	end

	local menu_group = tower_menus_data[menu_key]
	local items = nil
	if menu_group then
		items = menu_group[tlevel] or menu_group[1]
	end
	if not items then
		return options
	end

	local locked = store.level and store.level.locked_towers or nil
	local gold = store.player_gold or 0

	for _, item in ipairs(items) do
		if item.action == "tw_upgrade" and item.action_arg then
			local target = item.action_arg
			local is_locked = false
			if locked then
				for _, lt in ipairs(locked) do
					if lt == target then
						is_locked = true
						break
					end
				end
			end
			if not is_locked then
				local price = get_template_price(target)
				-- Normalize build_animation template to actual tower name for readability
				local t = E:get_template(target)
				local result_template = (t and t.build_name) or target
				table.insert(options, {
					action = "upgrade",
					action_arg = target,
					result_template = result_template,
					price = price,
					affordable = gold >= price,
				})
			end
		elseif item.action == "tw_unblock" and item.action_arg then
			local price = (entity.tower_holder and entity.tower_holder.unblock_price) or 0
			table.insert(options, {
				action = "unblock",
				action_arg = item.action_arg,
				result_template = item.action_arg,
				price = price,
				affordable = gold >= price,
			})
		elseif item.action == "upgrade_power" and item.action_arg and entity.powers then
			local p = entity.powers[item.action_arg]
			if p and p.level < p.max_level then
				local price = (p.level == 0) and p.price_base or p.price_inc
				table.insert(options, {
					action = "upgrade_power",
					action_arg = item.action_arg,
					result_template = item.action_arg,
					next_level = p.level + 1,
					max_level = p.max_level,
					price = price or 0,
					affordable = gold >= (price or 0),
				})
			end
		end
	end

	return options
end

local function extract_power_state(id, btn, store)
	if not btn then
		return nil
	end
	local mode = btn.mode or "locked"
	local cd_total = btn.cooldown_time or 0
	local cd_rem = 0
	if mode == "cooldown" and btn.cooldown_view and btn.cooldown_view.start_ts then
		local elapsed = (store.ts or 0) - btn.cooldown_view.start_ts
		cd_rem = math.max(0, cd_total - elapsed)
	end
	local ready = (not btn:is_disabled()) and mode ~= "locked" and mode ~= "cooldown"
	return {
		id = id,
		mode = mode,
		ready = ready,
		cooldown_total = cd_total,
		cooldown_remaining = math.floor(cd_rem * 100 + 0.5) / 100,
	}
end

local function extract_wave_group(group)
	if not group or not group.waves then
		return nil
	end
	local fps = FPS or 30
	local waves_out = {}
	for _, w in ipairs(group.waves) do
		local spawns_out = {}
		if w.spawns then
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

local function register(bridge)
	install_loadout_hook()
	ensure_combat_stats_hook()
	bridge.auto_dismiss_popups = true
	local last_noti_dismiss_time = 0

	bridge.on_update = function(dt)
		if not bridge.auto_dismiss_popups then
			return
		end
		-- Auto-dismiss modal tutorial/help NotificationView popups that pause simulation
		if in_active_game() and game.store and not game.store.game_outcome and game.game_gui then
			local nv = game.game_gui.notiview
			if nv and not nv.hidden and game.store.paused then
				local now = love.timer and love.timer.getTime() or 0
				if now - last_noti_dismiss_time >= 0.5 then
					last_noti_dismiss_time = now
					pcall(function() nv:hide() end)
				end
			end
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

	bridge.handlers.get_meta_state = function(args)
		if not storage then
			error("storage module unavailable")
		end
		local slot_idx = tonumber(args and args.slot_idx) or storage.active_slot_idx or 1
		local slot = storage:load_slot(slot_idx)
		if not slot then
			error("save slot not found: " .. tostring(slot_idx))
		end
		local slot_total_stars = 0
		if storage.get_slot_progress then
			local ok_p, st_val = pcall(function() return storage:get_slot_progress(slot) end)
			if ok_p and type(st_val) == "number" then
				slot_total_stars = st_val
			end
		end
		local slot_unlocked_level = (slot.levels and #slot.levels) or 0
		local stage_level = tonumber(args and args.stage_level)
		local stars_per_level = tonumber(args and args.stars_per_level) or 3
		local raw_level_mode = tonumber(args and args.level_mode)
		local level_mode = raw_level_mode and math.floor(raw_level_mode) or 1
		local has_level_mode = raw_level_mode ~= nil
		local budget_mode = "slot"
		local total_stars = slot_total_stars
		local unlocked_level = slot_unlocked_level
		if stage_level and stage_level >= 1 then
			budget_mode = "stage_budget"
			local star_levels = math.floor(stage_level) - 1
			if level_mode == 2 or level_mode == 3 then
				-- Heroic / Iron require clearing the campaign level with 3 stars first:
				-- the compliant budget therefore includes this level's campaign stars.
				star_levels = math.floor(stage_level)
			end
			total_stars = math.max(slot_total_stars, math.max(0, star_levels) * math.max(0, math.floor(stars_per_level)))
			unlocked_level = math.max(slot_unlocked_level, math.floor(stage_level))
		end
		local upgrades_out = {}
		if slot.upgrades then
			for k, v in pairs(slot.upgrades) do
				upgrades_out[tostring(k)] = tonumber(v) or 0
			end
		end
		local unlock_map = get_hero_unlock_levels()
		local all_heroes = {}
		local unlocked_heroes = {}
		if slot.heroes and slot.heroes.status then
			for k, _ in pairs(slot.heroes.status) do
				local hname = tostring(k)
				table.insert(all_heroes, hname)
				local req_lv = unlock_map[hname] or 1
				if unlocked_level >= req_lv then
					table.insert(unlocked_heroes, hname)
				end
			end
			table.sort(all_heroes)
			table.sort(unlocked_heroes)
		end
		return {
			game_version = "kr1",
			slot_idx = slot_idx,
			budget_mode = budget_mode,
			stage_level = stage_level,
			level_mode = has_level_mode and level_mode or nil,
			unlocked_level = unlocked_level,
			total_stars = total_stars,
			slot_unlocked_level = slot_unlocked_level,
			slot_total_stars = slot_total_stars,
			spent_stars = calc_upgrade_stars(upgrades_out),
			upgrades = upgrades_out,
			selected_hero = slot.heroes and slot.heroes.selected or nil,
			unlocked_heroes = unlocked_heroes,
			all_heroes = all_heroes,
			hero_unlock_levels = unlock_map,
			saves_suppressed = save_suppressed,
			active_override = loadout_override and {
				upgrades = loadout_override.upgrades,
				hero = loadout_override.has_hero_override and (loadout_override.hero or "none") or nil,
				sandbox = loadout_override.sandbox == true,
				budget_mode = loadout_override.budget_mode,
				level_mode = loadout_override.level_mode,
			} or nil,
		}
	end

	bridge.handlers.set_loadout = function(args)
		if args and args.clear then
			loadout_override = nil
			local clear_res = { ok = true, code = "OK", message = "loadout override cleared" }
			local clear_mode = tonumber(args.level_mode)
			if clear_mode ~= nil then
				clear_res.level_mode = math.floor(clear_mode)
			end
			return clear_res
		end
		if not storage then
			return { ok = false, code = "UNAVAILABLE", message = "storage module unavailable" }
		end
		local slot_idx = tonumber(args and args.slot_idx) or storage.active_slot_idx or 1
		local slot = storage:load_slot(slot_idx)
		if not slot then
			return { ok = false, code = "NOT_FOUND", message = "save slot not found: " .. tostring(slot_idx) }
		end
		local sandbox = (args and args.sandbox == true)
		local slot_total_stars = 0
		if storage.get_slot_progress then
			local ok_p, st_val = pcall(function() return storage:get_slot_progress(slot) end)
			if ok_p and type(st_val) == "number" then
				slot_total_stars = st_val
			end
		end
		local slot_unlocked_level = (slot.levels and #slot.levels) or 0
		local stage_level = tonumber(args and args.stage_level)
		local stars_per_level = tonumber(args and args.stars_per_level) or 3
		local raw_level_mode = tonumber(args and args.level_mode)
		local level_mode = raw_level_mode and math.floor(raw_level_mode) or 1
		local has_level_mode = raw_level_mode ~= nil
		local budget_mode = sandbox and "sandbox" or "slot"
		local total_stars = slot_total_stars
		local unlocked_level = slot_unlocked_level
		if (not sandbox) and stage_level and stage_level >= 1 then
			budget_mode = "stage_budget"
			local star_levels = math.floor(stage_level) - 1
			if level_mode == 2 or level_mode == 3 then
				-- Heroic / Iron require clearing the campaign level with 3 stars first.
				star_levels = math.floor(stage_level)
			end
			total_stars = math.max(slot_total_stars, math.max(0, star_levels) * math.max(0, math.floor(stars_per_level)))
			unlocked_level = math.max(slot_unlocked_level, math.floor(stage_level))
		end

		local req_upgrades = args and args.upgrades
		local parsed_upgrades = nil
		if req_upgrades ~= nil then
			if type(req_upgrades) ~= "table" then
				return { ok = false, code = "INVALID_ARGS", message = "upgrades must be a dict" }
			end
			parsed_upgrades = {}
			-- Start from current saved upgrades for any unspecified tracks unless full dict provided
			for k, v in pairs(slot.upgrades or {}) do
				parsed_upgrades[tostring(k)] = tonumber(v) or 0
			end
			for k, v in pairs(req_upgrades) do
				local key = tostring(k)
				if not UPGRADE_COSTS[key] then
					return { ok = false, code = "INVALID_ARGS", message = "unknown upgrade track: " .. key }
				end
				local lv = math.floor(tonumber(v) or -1)
				if lv < 0 or lv > #UPGRADE_COSTS[key] then
					return { ok = false, code = "INVALID_ARGS", message = "upgrade level out of range (0..5) for " .. key }
				end
				parsed_upgrades[key] = lv
			end
			local cost = calc_upgrade_stars(parsed_upgrades)
			if (not sandbox) and cost > total_stars then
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

		local has_hero_override = false
		local parsed_hero = nil
		if args and args.hero ~= nil then
			has_hero_override = true
			local h_req = tostring(args.hero)
			if h_req == "" or h_req == "none" or h_req == "null" then
				parsed_hero = nil
			else
				local valid_hero = slot.heroes and slot.heroes.status and slot.heroes.status[h_req] ~= nil
				if not valid_hero then
					return { ok = false, code = "INVALID_TARGET", message = "unknown hero template: " .. h_req }
				end
				local unlock_map = get_hero_unlock_levels()
				local req_lv = unlock_map[h_req] or 1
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
			end
		end

		install_loadout_hook()
		loadout_override = {
			upgrades = parsed_upgrades,
			has_hero_override = has_hero_override,
			hero = parsed_hero,
			sandbox = sandbox,
			budget_mode = budget_mode,
			stage_level = stage_level,
			stars_per_level = stars_per_level,
			level_mode = level_mode,
		}
		return {
			ok = true,
			code = "OK",
			message = "in-memory loadout override armed (save file untouched)",
			upgrades = parsed_upgrades,
			hero = has_hero_override and (parsed_hero or "none") or nil,
			sandbox = sandbox,
			budget_mode = budget_mode,
			level_mode = has_level_mode and level_mode or nil,
			stage_level = stage_level,
			stars_cost = parsed_upgrades and calc_upgrade_stars(parsed_upgrades) or nil,
			available_stars = total_stars,
			unlocked_level = unlocked_level,
			saves_suppressed = save_suppressed,
		}
	end

	bridge.handlers.get_raw_static_map = function()
		if not in_active_game() then
			error("not in active game")
		end
		local st = game.store

		-- Paths (center subpath p[1])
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

		-- Tower slots (from all entities with tower component)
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

		table.sort(slots_out, function(a, b)
			local na, nb = tonumber(a.slot_id), tonumber(b.slot_id)
			if na and nb then
				return na < nb
			end
			return a.slot_id < b.slot_id
		end)
		table.sort(prebuilt_out, function(a, b)
			local na, nb = tonumber(a.slot_id), tonumber(b.slot_id)
			if na and nb then
				return na < nb
			end
			return a.slot_id < b.slot_id
		end)

		local upgrades_out = {}
		if UP and UP.levels then
			for k, v in pairs(UP.levels) do
				upgrades_out[tostring(k)] = tonumber(v) or 0
			end
		end
		local locked_out = {}
		if st.level and st.level.locked_towers then
			for _, lt in ipairs(st.level.locked_towers) do
				table.insert(locked_out, tostring(lt))
			end
			table.sort(locked_out)
		end
		local max_up_lv = (st.level and st.level.max_upgrade_level) or 5
		local b1 = E:get_template("tower_barrack_1")
		local rally_range = (b1 and b1.barrack and b1.barrack.rally_range) or 145

		return {
			game_version = "kr1",
			level_idx = st.level_idx,
			level_name = st.level_name,
			level_mode = st.level_mode,
			level_difficulty = st.level_difficulty,
			ref_w = REF_W or 1024,
			ref_h = REF_H or 768,
			range_aspect = 0.7,
			barrack_rally_range = rally_range,
			max_upgrade_level = max_up_lv,
			locked_towers = locked_out,
			locked_hero = (st.level and st.level.locked_hero == true) or false,
			upgrades = upgrades_out,
			prebuilt_towers = prebuilt_out,
			paths = paths_out,
			slots = slots_out,
		}
	end

	bridge.handlers.get_raw_state = function()
		if not in_active_game() then
			error("not in active game")
		end
		local st = game.store
		local fps = FPS or 30

		-- Next wave countdown
		local next_wave_ready = st.next_wave_group_ready
		local countdown_s = nil
		if next_wave_ready and (st.wave_group_number or 0) > 0 and next_wave_ready.interval then
			local interval_s = next_wave_ready.interval / fps
			local elapsed = (st.tick_ts or 0) - (st.last_wave_ts or 0)
			countdown_s = math.max(0, math.floor((interval_s - elapsed) * 100 + 0.5) / 100)
		end

		-- Also allow peeking upcoming wave even before next_wave_group_ready is set
		local preview_group = next_wave_ready
		if not preview_group and W and W.has_group then
			local next_idx = (st.wave_group_number or 0) + 1
			if W:has_group(next_idx) then
				local g = W:get_group(next_idx)
				if g then
					g.group_idx = next_idx
					preview_group = g
				end
			end
		end

		-- Powers
		local powers_out = {}
		if game.game_gui then
			local p1 = extract_power_state("fire_rain", game.game_gui.power_1, st)
			if p1 then table.insert(powers_out, p1) end
			local p2 = extract_power_state("reinforcements", game.game_gui.power_2, st)
			if p2 then table.insert(powers_out, p2) end
			local p3 = extract_power_state("hero_ultimate", game.game_gui.power_3, st)
			if p3 then table.insert(powers_out, p3) end
		end

		-- Towers & Enemies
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
						if e.barrack.soldiers then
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
					if e.powers then
						for pname, p in pairs(e.powers) do
							tower_powers[pname] = {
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
					if e.enemy.blockers then
						for _ in pairs(e.enemy.blockers) do
							blockers = blockers + 1
						end
					end
					table.insert(enemies_out, {
						id = e.id,
						template_name = e.template_name,
						x = e.pos.x,
						y = e.pos.y,
						path_id = e.nav_path and e.nav_path.pi or 1,
						subpath_id = e.nav_path and e.nav_path.spi or 1,
						node_idx = e.nav_path and e.nav_path.ni or 1,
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

		table.sort(towers_out, function(a, b)
			local na, nb = tonumber(a.slot_id), tonumber(b.slot_id)
			if na and nb then
				return na < nb
			end
			return a.slot_id < b.slot_id
		end)

		-- Hero
		local hero_out = nil
		if st.main_hero and st.main_hero.hero then
			local h = st.main_hero
			local hp = h.health and h.health.hp or 0
			local hp_max = h.health and h.health.hp_max or 1
			local is_dead = h.health and h.health.dead == true or false
			local respawn_rem = 0.0
			if is_dead and h.health and h.health.dead_lifetime then
				local elapsed = (st.tick_ts or 0) - (h.health.death_ts or st.tick_ts or 0)
				respawn_rem = math.max(0.0, math.floor((h.health.dead_lifetime - elapsed) * 10 + 0.5) / 10)
			end
			local in_combat = (h.soldier and h.soldier.target_id ~= nil) or false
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
				rally_pos = h.nav_rally and h.nav_rally.pos and { h.nav_rally.pos.x, h.nav_rally.pos.y } or nil,
			}
		end

		return {
			game_version = "kr1",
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
				outcome = st.game_outcome,
			},
			powers = powers_out,
			towers = towers_out,
			enemies = enemies_out,
			hero = hero_out,
			next_wave = extract_wave_group(preview_group),
		}
	end

	-- ========================================================================
	-- Phase 3 Low-Level Atomic Action Handlers (Uniform Result Code Contract)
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

	local function maybe_tick_if_paused(store)
		if store.paused and game and game.simulation then
			game.simulation:do_tick()
		end
	end

	bridge.handlers.act_build_or_upgrade = function(args)
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		local slot_id = args and args.slot_id
		local target = args and args.target
		if not slot_id or not target then
			return action_res(false, "INVALID_ARGS", "slot_id and target are required")
		end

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
			if opt.action_arg == target or opt.result_template == target then
				matched = opt
				break
			end
		end

		if not matched then
			return action_res(false, "INVALID_TARGET", "target '" .. tostring(target) .. "' is not a valid upgrade for slot " .. tostring(slot_id))
		end

		if not matched.affordable then
			return action_res(false, "INSUFFICIENT_GOLD", string.format("need %dg, have %dg", matched.price, st.player_gold or 0), {
				price = matched.price,
				gold = st.player_gold or 0,
			})
		end

		if matched.action == "upgrade_power" then
			local p = e.powers and e.powers[matched.action_arg]
			if not p or p.level >= p.max_level then
				return action_res(false, "INVALID_TARGET", "power already maxed or missing")
			end
			p.level = p.level + 1
			p.changed = true
			st.player_gold = st.player_gold - matched.price
			e.tower.spent = (e.tower.spent or 0) + matched.price
			signal.emit("tower-power-upgraded", e, p)
			return action_res(true, "OK", "upgraded tower power " .. matched.action_arg, {
				slot_id = tostring(slot_id),
				target = matched.action_arg,
				level = p.level,
				price = matched.price,
				gold_after = st.player_gold,
			})
		else
			e.tower.upgrade_to = matched.action_arg
			signal.emit("tower-built")
			maybe_tick_if_paused(st)
			return action_res(true, "OK", "scheduled build/upgrade to " .. matched.result_template, {
				slot_id = tostring(slot_id),
				target = matched.action_arg,
				result_template = matched.result_template,
				price = matched.price,
				gold_after = st.player_gold,
			})
		end
	end

	bridge.handlers.act_sell_tower = function(args)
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
		maybe_tick_if_paused(st)
		return action_res(true, "OK", "sold tower on slot " .. tostring(slot_id), {
			slot_id = tostring(slot_id),
			gold_after = st.player_gold,
		})
	end

	bridge.handlers.act_set_rally_point = function(args)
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
		maybe_tick_if_paused(st)
		return action_res(true, "OK", "set rally point", {
			slot_id = tostring(slot_id),
			x = wx,
			y = wy,
		})
	end

	bridge.handlers.act_cast_power = function(args)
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

		local btn = nil
		if power_id == "fire_rain" then
			btn = game.game_gui.power_1
		elseif power_id == "reinforcements" then
			btn = game.game_gui.power_2
		elseif power_id == "hero_ultimate" then
			btn = game.game_gui.power_3
		end
		if not btn then
			return action_res(false, "NOT_FOUND", "unknown power_id: " .. tostring(power_id))
		end
		if btn.mode == "locked" then
			return action_res(false, "LOCKED", "power is locked: " .. tostring(power_id))
		end
		if btn:is_disabled() or btn.mode == "cooldown" then
			return action_res(false, "ON_COOLDOWN", "power is on cooldown: " .. tostring(power_id))
		end

		if power_id == "fire_rain" then
			local level = st.level
			local ok_pos = (not GR:cell_is(wx, wy, TERRAIN_CLIFF))
				and (not GR:cell_is(wx, wy, TERRAIN_FAERIE))
				and (
					P:valid_node_nearby(wx, wy, 1.4285714285714286, NF_POWER_1)
					or (level and level.fn_can_power and level:fn_can_power(st, GUI_MODE_POWER_1, V.v(wx, wy)))
					or GR:cell_is(wx, wy, TERRAIN_WATER)
				)
			if not ok_pos then
				return action_res(false, "INVALID_POS", "invalid target position for fire_rain")
			end
		elseif power_id == "reinforcements" then
			local ok_pos = P:valid_node_nearby(wx, wy, nil, NF_RALLY)
				and GR:cell_is_only(wx, wy, bit.bor(TERRAIN_LAND, TERRAIN_ICE))
			if not ok_pos then
				return action_res(false, "INVALID_POS", "invalid target position for reinforcements")
			end
		end

		btn:fire(wx, wy)
		maybe_tick_if_paused(st)
		return action_res(true, "OK", "cast power " .. tostring(power_id), {
			power_id = power_id,
			x = wx,
			y = wy,
		})
	end

	bridge.handlers.act_move_hero = function(args)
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
		if h.nav_rally.requires_node_nearby and not P:valid_node_nearby(wx, wy, nil, NF_RALLY) then
			return action_res(false, "INVALID_POS", "hero target not near valid road node")
		end
		if not GR:cell_is_only(wx, wy, h.nav_grid.valid_terrains_dest) then
			return action_res(false, "INVALID_POS", "hero target on invalid terrain")
		end

		if not h.nav_grid.ignore_waypoints then
			local wps = GR:find_waypoints(h.pos, h.nav_rally.pos, dest, h.nav_grid.valid_terrains)
			if not wps then
				return action_res(false, "INVALID_POS", "no walkable path to hero target")
			end
			h.nav_grid.waypoints = wps
		end

		h.nav_rally.new = true
		h.nav_rally.pos = dest
		h.nav_rally.center = V.vclone(dest)
		maybe_tick_if_paused(st)
		return action_res(true, "OK", "hero moving to target", { x = wx, y = wy })
	end

	bridge.handlers.act_call_next_wave = function()
		if not in_active_game() then
			return action_res(false, "NOT_IN_GAME", "not in active game")
		end
		local st = game.store
		if not st.next_wave_group_ready then
			return action_res(false, "UNAVAILABLE", "next wave is not ready to be called")
		end
		st.send_next_wave = true
		maybe_tick_if_paused(st)
		return action_res(true, "OK", "next wave called", {
			wave = st.wave_group_number or 0,
			gold_after = st.player_gold or 0,
		})
	end
end

return {
	register = register,
}
