-- P2 combat contribution telemetry (shared by KR1 and KR3).
--
-- Observes the unified health system (`systems.health.on_update`) without
-- modifying game code or writing anything to `store`.  After the original
-- function has applied damage, the shallow queue snapshot taken before the
-- call is inspected for `damage.damage_applied > 0` (already armour / magic
-- resistance / evasion adjusted by the engine).
--
-- Attribution:
--   * tower / tower bullet -> store.entities[source_id] (following bullet or
--     spell ownership links) -> tower.holder_id, cached per run so historical
--     damage of sold or upgraded towers is kept;
--   * barrack soldier -> reverse map built from e.barrack.soldiers each tick
--     (KR1/KR3 do not agree on soldier.tower_id's type, so it is not used);
--   * hero / global offensive power / reinforcement / unknown summon -> buckets.
--
-- Barrack survival counters are accumulated inside the simulation tick using
-- the `dt` argument of the health system (never wall-clock time).

local bit_mod = nil
do
	local ok_b, b = pcall(require, "bit")
	if ok_b then
		bit_mod = b
	end
end

local pack = table.pack or function(...)
	return { n = select("#", ...), ... }
end
local unpack = table.unpack or unpack

local M = {}

local installed_systems = nil
local installed_original = nil
local installed = false
local state = nil

local BUCKET_NAMES = { "hero", "offensive_power", "reinforcements", "unattributed" }

local function round3(v)
	v = tonumber(v) or 0
	if v >= 0 then
		return math.floor(v * 1000 + 0.5) / 1000
	end
	return -math.floor(-v * 1000 + 0.5) / 1000
end

local function new_bucket()
	return { damage = 0, kills = 0, hits = 0 }
end

local function new_state(store)
	local st = {
		store = store,
		restart_count = store.restart_count,
		level_idx = store.level_idx,
		level_mode = store.level_mode,
		level_difficulty = store.level_difficulty,
		last_tick = tonumber(store.tick) or 0,
		by_slot = {},
		buckets = {},
		-- Cached attribution / metadata (never written back to the game store).
		tower_cache = {}, -- entity_id -> slot_id (kept after sell/upgrade)
		owner_cache = {}, -- entity_id -> { kind, slot_id } for projectiles / modifiers
		slot_meta = {}, -- slot_id -> { tower_type, level }
		soldier_slot = {}, -- soldier entity_id -> barrack slot_id (kept per run)
		-- Weak-keyed dedupe tables: a damage table is counted at most once even
		-- if it lingers across ticks; a soldier's death is counted first time
		-- dead=true is observed.
		seen_damage = setmetatable({}, { __mode = "k" }),
		dead_seen = setmetatable({}, { __mode = "k" }),
	}
	for _, name in ipairs(BUCKET_NAMES) do
		st.buckets[name] = new_bucket()
	end
	return st
end

local function same_run(st, store)
	if st == nil or st.store ~= store then
		return false
	end
	if st.restart_count ~= store.restart_count then
		return false
	end
	if st.level_idx ~= store.level_idx
		or st.level_mode ~= store.level_mode
		or st.level_difficulty ~= store.level_difficulty
	then
		return false
	end
	local tick = tonumber(store.tick) or 0
	if tick < (tonumber(st.last_tick) or 0) then
		return false
	end
	return true
end

-- Create a fresh stats state whenever the store identity, restart counter,
-- level signature or tick direction changes.  game:restart() reuses the same
-- store table, so checking identity alone is not enough.
local function sync_state(store)
	if type(store) ~= "table" then
		return nil
	end
	if not same_run(state, store) then
		state = new_state(store)
	else
		state.last_tick = tonumber(store.tick) or state.last_tick or 0
	end
	return state
end

local function ensure_slot(st, slot_id)
	slot_id = tostring(slot_id)
	local rec = st.by_slot[slot_id]
	if rec then
		return rec
	end
	local meta = st.slot_meta[slot_id] or {}
	rec = {
		slot_id = slot_id,
		tower_type = meta.tower_type or "unknown",
		level = meta.level or 0,
		damage = 0,
		kills = 0,
		hits = 0,
		block_seconds = 0,
		soldier_damage_taken = 0,
		soldier_deaths = 0,
	}
	st.by_slot[slot_id] = rec
	return rec
end

local function update_slot_meta(st, slot_id, e)
	-- Ignore empty holders and build animations so a sold/upgraded slot keeps
	-- the last real tower identity it contributed with.
	if e.tower_holder ~= nil then
		return
	end
	local tower = e.tower
	if type(tower) ~= "table" then
		return
	end
	local tower_type = tower.type
	if tower_type == nil or tower_type == "" or tower_type == "empty" or tower_type == "build_animation" then
		return
	end
	local level = tonumber(tower.level) or 0
	local meta = { tower_type = tostring(tower_type), level = level }
	st.slot_meta[slot_id] = meta
	local rec = st.by_slot[slot_id]
	if rec then
		rec.tower_type = meta.tower_type
		rec.level = level
	end
end

local function is_kill_damage(d)
	local result = tonumber(d.damage_result) or 0
	if result == 0 then
		return false
	end
	local kill_flag = 2 -- DR_KILL
	if type(DR_KILL) == "number" and DR_KILL > 0 then
		kill_flag = DR_KILL
	end
	if bit_mod and bit_mod.band then
		return bit_mod.band(result, kill_flag) ~= 0
	end
	return (result % (kill_flag * 2)) >= kill_flag
end

local function lower_name(e)
	return string.lower(tostring(e.template_name or ""))
end

local function looks_like_offensive_power(e)
	if e.user_power ~= nil then
		return true
	end
	local name = lower_name(e)
	if name:sub(1, 6) == "power_" then
		return true
	end
	if name:find("fireball", 1, true)
		or name:find("fire_rain", 1, true)
		or name:find("rain_of_fire", 1, true)
		or name:find("lightning", 1, true)
		or name:find("meteor", 1, true)
		or name:find("thunder_bolt", 1, true)
		or name:find("thunderbolt", 1, true)
	then
		return true
	end
	return false
end

local function looks_like_hero_source(e)
	local name = lower_name(e)
	if name:sub(1, 5) == "hero_" or name:find("_hero_", 1, true) then
		return true
	end
	return false
end

-- First ownership reference carried by a projectile / spell / aura / modifier.
-- These links are only consulted after direct tower / hero / soldier checks, so
-- tower bullets (including e.g. a thunder tower's bullet) stay on their tower.
local function owner_reference(e)
	local comps = { "bullet", "spell", "modifier", "aura" }
	for i = 1, #comps do
		local c = e[comps[i]]
		if type(c) == "table" and c.source_id ~= nil and c.source_id ~= e.id then
			return c.source_id
		end
	end
	if e.source_id ~= nil and e.source_id ~= e.id then
		return e.source_id
	end
	if e.owner_id ~= nil and e.owner_id ~= e.id then
		return e.owner_id
	end
	if type(e.owner) == "table" and e.owner.id ~= nil and e.owner.id ~= e.id then
		return e.owner.id
	end
	if type(e.owner) == "number" and e.owner ~= e.id then
		return e.owner
	end
	return nil
end

-- Returns kind, slot_id.  kind is one of "slot", a bucket name, "enemy"
-- (ignore enemy-inflicted damage) or nil (unknown -> unattributed).
local function resolve_source(st, store, source_id, depth, visited)
	if source_id == nil then
		return nil
	end
	local cached = st.tower_cache[source_id]
	if cached ~= nil then
		return "slot", cached
	end
	local cached_owner = st.owner_cache[source_id]
	if cached_owner ~= nil then
		return cached_owner.kind, cached_owner.slot_id
	end
	local entities = store.entities
	local e = type(entities) == "table" and entities[source_id] or nil
	if type(e) ~= "table" then
		return nil
	end
	depth = depth or 0
	if depth > 12 then
		return nil
	end
	visited = visited or {}
	if visited[e.id or source_id] then
		return nil
	end
	visited[e.id or source_id] = true

	if e.tower ~= nil and e.tower.holder_id ~= nil then
		local slot_id = tostring(e.tower.holder_id)
		st.tower_cache[e.id] = slot_id
		return "slot", slot_id
	end
	if e.hero ~= nil then
		return "hero"
	end
	if e.soldier ~= nil then
		local slot_id = st.soldier_slot[e.id]
		if slot_id ~= nil then
			return "slot", slot_id
		end
		if e.reinforcement ~= nil then
			return "reinforcements"
		end
		-- Some barrack soldiers have an unusual tower_id type; only the reverse
		-- map built from e.barrack.soldiers is authoritative.  Anything else
		-- with a soldier component is a summon and falls through.
		return nil
	end
	if e.enemy ~= nil then
		return "enemy"
	end

	local ref = owner_reference(e)
	if ref ~= nil then
		local kind, slot_id = resolve_source(st, store, ref, depth + 1, visited)
		if kind ~= nil then
			return kind, slot_id
		end
	end

	if looks_like_offensive_power(e) then
		return "offensive_power"
	end
	if looks_like_hero_source(e) then
		return "hero"
	end
	return nil
end

-- KR1's legacy tower_archer / tower_mage scripts create arrow_* / bolt_*
-- bullets without setting bullet.source_id (only tower_engineer and the newer
-- generic ranged-attack helpers do).  For such unowned bullets, infer the
-- firing tower from the immutable launch point plus the target position: the
-- bullet origin is the tower pos + a small muzzle offset, and the target was
-- inside the tower's attack range when the shot was released.  Bullets whose
-- owner link is present are never touched by this fallback.
local function infer_tower_slot_for_bullet(st, store, e)
	if type(e.bullet) ~= "table" then
		return nil
	end
	if e.tower ~= nil or e.hero ~= nil or e.soldier ~= nil or e.enemy ~= nil then
		return nil
	end
	if owner_reference(e) ~= nil or looks_like_offensive_power(e) or looks_like_hero_source(e) then
		return nil
	end
	local b = e.bullet
	local target = b.target_id ~= nil and store.entities and store.entities[b.target_id] or nil
	if type(target) ~= "table" or target.enemy == nil then
		return nil
	end
	local from = b.from or e.pos
	if type(from) ~= "table" or from.x == nil or from.y == nil then
		return nil
	end
	local to = b.to
	local best_slot, best_d2 = nil, nil
	local origin_limit2 = 130 * 130
	for _, t in pairs(store.entities or {}) do
		if type(t) == "table"
			and t.tower ~= nil
			and t.tower.holder_id ~= nil
			and t.tower_holder == nil
			and t.tower.type ~= "build_animation"
			and t.attacks ~= nil
			and tonumber(t.attacks.range) ~= nil
		then
			local range = tonumber(t.attacks.range) or 0
			local dx = from.x - t.pos.x
			local dy = from.y - t.pos.y
			local d2 = dx * dx + dy * dy
			if range > 0 and d2 <= origin_limit2 then
				local range_ok = true
				if type(to) == "table" and to.x ~= nil and to.y ~= nil then
					local qx = to.x - t.pos.x
					local qy = to.y - t.pos.y
					local reach = range + 60
					if qx * qx + qy * qy > reach * reach then
						range_ok = false
					end
				end
				if range_ok and (best_d2 == nil or d2 < best_d2) then
					best_slot, best_d2 = tostring(t.tower.holder_id), d2
				end
			end
		end
	end
	if best_slot ~= nil then
		st.tower_cache[e.id] = best_slot
		return best_slot
	end
	return nil
end

-- Refresh per-tick entity caches and accumulate barrack block seconds / deaths.
-- Called after the original health update so dead flags and newly spawned
-- soldiers of this tick are already visible.
local function refresh_entities(st, store, dt)
	local entities = store.entities
	if type(entities) ~= "table" then
		return
	end
	local dt_num = tonumber(dt) or 0
	if dt_num < 0 then
		dt_num = 0
	end
	for _, e in pairs(entities) do
		if type(e) == "table" then
			if e.tower ~= nil and e.tower.holder_id ~= nil then
				local slot_id = tostring(e.tower.holder_id)
				st.tower_cache[e.id] = slot_id
				update_slot_meta(st, slot_id, e)
			end
			if e.bullet ~= nil then
				infer_tower_slot_for_bullet(st, store, e)
			end
			local barrack = e.barrack
			if type(barrack) == "table" and type(barrack.soldiers) == "table" and e.tower ~= nil and e.tower.holder_id ~= nil then
				local slot_id = tostring(e.tower.holder_id)
				for _, s in pairs(barrack.soldiers) do
					if type(s) == "table" and s.id ~= nil then
						st.soldier_slot[s.id] = slot_id
						local h = s.health
						if type(h) == "table" then
							if h.dead == true then
								if not st.dead_seen[s] then
									st.dead_seen[s] = true
									local rec = ensure_slot(st, slot_id)
									rec.soldier_deaths = rec.soldier_deaths + 1
								end
							elseif dt_num > 0 and s.soldier ~= nil and s.soldier.target_id ~= nil then
								local rec = ensure_slot(st, slot_id)
								rec.block_seconds = rec.block_seconds + dt_num
							end
						end
					end
				end
			end
		end
	end
	-- Second pass: remember the ownership of short-lived projectiles / modifiers
	-- (e.g. bloodletting auras) while they are still in store.entities.  Their
	-- delayed damage entries may be settled after the entity itself is gone.
	for _, e in pairs(entities) do
		if type(e) == "table" and e.id ~= nil and st.owner_cache[e.id] == nil then
			if owner_reference(e) ~= nil then
				local kind, slot_id = resolve_source(st, store, e.id)
				if kind ~= nil then
					st.owner_cache[e.id] = { kind = kind, slot_id = slot_id }
				end
			end
		end
	end
end

local function absorb_damage_entries(st, store, snapshot)
	if type(snapshot) ~= "table" then
		return
	end
	local n = tonumber(snapshot.n) or #snapshot
	if n <= 0 then
		return
	end
	for i = 1, n do
		local d = snapshot[i]
		if type(d) == "table" and not st.seen_damage[d] then
			local applied = tonumber(d.damage_applied) or 0
			if applied > 0 then
				st.seen_damage[d] = true
				local target = store.entities and store.entities[d.target_id] or nil
				if type(target) == "table" then
					-- Damage taken by a barrack soldier (any source, including enemies).
					if target.soldier ~= nil then
						local target_slot = st.soldier_slot[target.id]
						if target_slot ~= nil then
							local rec = ensure_slot(st, target_slot)
							rec.soldier_damage_taken = rec.soldier_damage_taken + applied
						end
					end
					-- Offensive contribution only counts damage dealt to enemies.
					if target.enemy ~= nil then
						local kind, slot_id = resolve_source(st, store, d.source_id)
						local is_kill = is_kill_damage(d)
						if kind == "slot" and slot_id ~= nil then
							local rec = ensure_slot(st, slot_id)
							rec.damage = rec.damage + applied
							rec.hits = rec.hits + 1
							if is_kill then
								rec.kills = rec.kills + 1
							end
						elseif kind == "enemy" then
							-- Enemy-inflicted damage is never player contribution.
						else
							local bucket
							if kind ~= nil and st.buckets[kind] ~= nil then
								bucket = st.buckets[kind]
							else
								bucket = st.buckets.unattributed
							end
							bucket.damage = bucket.damage + applied
							bucket.hits = bucket.hits + 1
							if is_kill then
								bucket.kills = bucket.kills + 1
							end
						end
					end
				end
			end
		end
	end
end

local function snapshot_queue(store)
	local q = type(store) == "table" and store.damage_queue or nil
	if type(q) ~= "table" then
		return nil
	end
	local n = #q
	local copy = { n = n }
	for i = 1, n do
		copy[i] = q[i]
	end
	return copy
end

-- All post-processing is wrapped in pcall by the hook; it can never affect the
-- original health update or change its results.
local function post_update(store, dt, snapshot)
	local st = sync_state(store)
	if not st then
		return
	end
	refresh_entities(st, store, dt)
	absorb_damage_entries(st, store, snapshot)
end

local function make_wrapper(original)
	return function(self, dt, ts, store, ...)
		local extra = pack(...)

		-- Shallow snapshot of queue references before the engine processes it.
		local snapshot = nil
		local ok_snap, snap = pcall(snapshot_queue, store)
		if ok_snap then
			snapshot = snap
		end

		-- Call the original outside pcall: arguments and the exact error object /
		-- semantics are preserved.  Multi-return values are packed with `n`.
		local results = pack(original(self, dt, ts, store, unpack(extra, 1, extra.n)))

		pcall(post_update, store, dt, snapshot)

		return unpack(results, 1, results.n)
	end
end

--- Idempotently wrap `systems_mod.health.on_update`.
-- Returns true when the hook is installed (or was already installed).
function M.install(systems_mod)
	if type(systems_mod) ~= "table" then
		return false
	end
	if installed_systems == systems_mod then
		return true
	end
	local health = systems_mod.health
	if type(health) ~= "table" or type(health.on_update) ~= "function" then
		return false
	end
	local original = health.on_update
	installed_original = original
	installed_systems = systems_mod
	installed = true
	health.on_update = make_wrapper(original)
	return true
end

function M.is_installed()
	return installed == true
end

local function empty_stats()
	local buckets = {}
	for _, name in ipairs(BUCKET_NAMES) do
		buckets[name] = new_bucket()
	end
	return {
		hook_active = installed == true,
		by_slot = {},
		buckets = buckets,
		totals = {
			total_damage = 0,
			attributed_damage = 0,
			unattributed_damage = 0,
			total_kills = 0,
		},
	}
end

--- Return a read-only snapshot (fresh tables) of the current run's stats.
-- Never mutates `store`; only performs run-boundary detection.
function M.get_stats(store)
	local out = empty_stats()
	if type(store) ~= "table" then
		return out
	end
	local ok_sync, st = pcall(sync_state, store)
	if not ok_sync or not st then
		return out
	end

	local total_damage = 0
	local total_kills = 0
	for slot_id, rec in pairs(st.by_slot) do
		local damage = tonumber(rec.damage) or 0
		local kills = tonumber(rec.kills) or 0
		local hits = tonumber(rec.hits) or 0
		local block_seconds = tonumber(rec.block_seconds) or 0
		local soldier_damage_taken = tonumber(rec.soldier_damage_taken) or 0
		local soldier_deaths = tonumber(rec.soldier_deaths) or 0
		local meta = st.slot_meta[slot_id] or {}
		out.by_slot[slot_id] = {
			slot_id = rec.slot_id or slot_id,
			tower_type = meta.tower_type or rec.tower_type or "unknown",
			level = tonumber(meta.level or rec.level) or 0,
			damage = round3(damage),
			kills = kills,
			hits = hits,
			block_seconds = round3(block_seconds),
			soldier_damage_taken = round3(soldier_damage_taken),
			soldier_deaths = soldier_deaths,
		}
		total_damage = total_damage + damage
		total_kills = total_kills + kills
	end

	local unattributed_damage = 0
	for _, name in ipairs(BUCKET_NAMES) do
		local rec = st.buckets[name] or new_bucket()
		local damage = tonumber(rec.damage) or 0
		local kills = tonumber(rec.kills) or 0
		local hits = tonumber(rec.hits) or 0
		out.buckets[name] = {
			damage = round3(damage),
			kills = kills,
			hits = hits,
		}
		total_damage = total_damage + damage
		total_kills = total_kills + kills
		if name == "unattributed" then
			unattributed_damage = damage
		end
	end

	out.totals.total_damage = round3(total_damage)
	out.totals.attributed_damage = round3(total_damage - unattributed_damage)
	out.totals.unattributed_damage = round3(unattributed_damage)
	out.totals.total_kills = total_kills
	return out
end

return M
