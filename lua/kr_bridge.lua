-- Kingdom Rush (KR1/KR3) Non-blocking Local TCP Bridge (NDJSON)
-- Loaded via official CLI flag:
--   "Kingdom Rush.exe" -custom_script kr_bridge

local socket = require("socket")
local json = require("json")

local BRIDGE_HOST = os.getenv("KR_BRIDGE_HOST") or "127.0.0.1"
local BRIDGE_PORT = tonumber(os.getenv("KR_BRIDGE_PORT") or "17777") or 17777

local bridge = {
	server = nil,
	clients = {},
	handlers = {},
	pending_quit = false,
}

local function in_active_game()
	return director
		and director.active_item
		and director.active_item.item_name == "game"
		and game
		and game.store ~= nil
end

local function send_json(client, payload)
	local ok, encoded = pcall(json.encode, payload)
	if not ok then
		encoded = json.encode({
			id = payload.id,
			ok = false,
			error = "json.encode failed: " .. tostring(encoded),
		})
	end
	local line = encoded .. "\n"
	local total = #line
	local sent = 0
	-- Temporarily use a short send timeout to avoid partial writes on large snapshots
	client:settimeout(0.5)
	while sent < total do
		local n, err, last = client:send(line, sent + 1, total)
		if n then
			sent = n
		elseif last and last > sent then
			sent = last
		else
			client:settimeout(0)
			return false, err
		end
	end
	client:settimeout(0)
	return true
end

-- ============================================================================
-- Phase 1 Command Handlers
-- ============================================================================

bridge.handlers.ping = function()
	return {
		pong = true,
		kr_game = KR_GAME,
		adapter = bridge.adapter_name,
		version = version and version.string or "unknown",
		port = BRIDGE_PORT,
	}
end

bridge.handlers.get_scene_state = function()
	if not director and main and main.handler and main.handler.done_callback then
		return {
			scene = "settings_dialog",
			raw_item = "screen_settings",
		}
	end

	local raw_item = director and director.active_item and director.active_item.item_name or nil
	local scene = raw_item or "initializing"

	if raw_item == "game" and game and game.store then
		local st = game.store
		if st.game_outcome then
			scene = st.game_outcome.victory and "victory" or "defeat"
		else
			scene = "in_game"
		end

		return {
			scene = scene,
			raw_item = raw_item,
			level_idx = st.level_idx,
			level_name = st.level_name,
			level_mode = st.level_mode,
			level_difficulty = st.level_difficulty,
			paused = st.paused == true,
			time_scale = game.DBG_TIME_MULT or 1,
			tick = st.tick or 0,
			tick_ts = st.tick_ts or 0,
			gold = st.player_gold or 0,
			lives = st.lives or 0,
			wave = st.wave_group_number or 0,
			wave_total = st.wave_group_total or 0,
			waves_finished = st.waves_finished == true,
			outcome = st.game_outcome,
		}
	end

	return {
		scene = scene,
		raw_item = raw_item,
	}
end

bridge.handlers.pause = function()
	if not in_active_game() then
		error("not in active game")
	end
	game.store.paused = true
	return {
		paused = true,
		tick = game.store.tick or 0,
		tick_ts = game.store.tick_ts or 0,
	}
end

bridge.handlers.resume = function()
	if not in_active_game() then
		error("not in active game")
	end
	game.store.paused = false
	return {
		paused = false,
		tick = game.store.tick or 0,
		tick_ts = game.store.tick_ts or 0,
	}
end

bridge.handlers.step = function(args)
	if not in_active_game() then
		error("not in active game")
	end
	local ticks = tonumber(args and args.ticks or 1) or 1
	ticks = math.max(1, math.min(600, math.floor(ticks)))
	for _ = 1, ticks do
		game.simulation:do_tick()
	end
	return {
		stepped = ticks,
		paused = game.store.paused == true,
		tick = game.store.tick or 0,
		tick_ts = game.store.tick_ts or 0,
	}
end

bridge.handlers.set_time_scale = function(args)
	if not in_active_game() then
		error("not in active game")
	end
	local scale = tonumber(args and args.scale)
	if not scale or scale < 1 or scale > 16 then
		error("scale must be an integer between 1 and 16")
	end
	scale = math.floor(scale)
	game.DBG_TIME_MULT = (scale == 1) and nil or scale
	return {
		time_scale = scale,
	}
end

bridge.handlers.start_level = function(args)
	local level_idx = tonumber(args and args.level_idx or 1) or 1
	local level_mode = tonumber(args and args.level_mode or 1) or 1
	local level_difficulty = tonumber(args and args.level_difficulty or 2) or 2
	local slot_idx = tonumber(args and args.slot_idx or 1) or 1

	-- If sitting on the initial settings dialog, dismiss it first to initialize director
	if not director and main and main.handler and main.handler.done_callback then
		main.handler.done_callback()
	end

	if not director then
		error("director is not initialized")
	end

	local storage = require("storage")
	if not storage:load_slot(slot_idx) then
		storage:create_slot(slot_idx)
	end
	storage:set_active_slot(slot_idx)

	director.next_item_name = "game"
	director.next_item_args = {
		level_idx = level_idx,
		level_mode = level_mode,
		level_difficulty = level_difficulty,
	}
	director.force_reload = true

	return {
		starting = true,
		level_idx = level_idx,
		level_mode = level_mode,
		level_difficulty = level_difficulty,
		slot_idx = slot_idx,
	}
end

bridge.handlers.restart_level = function()
	if not in_active_game() then
		error("not in active game")
	end
	game:restart()
	return { restarted = true }
end

bridge.handlers.quit = function()
	bridge.pending_quit = true
	return { quitting = true }
end

-- P2 shared combat contribution telemetry.  Adapters also install the health
-- hook at register time and expose this handler; this fallback keeps the RPC
-- available even if an adapter was loaded without its own registration hook.
bridge.handlers.get_combat_stats = function()
	if not in_active_game() then
		error("not in active game")
	end
	local ok_c, cs = pcall(require, "combat_stats")
	if not (ok_c and type(cs) == "table") then
		error("combat_stats module unavailable: " .. tostring(cs))
	end
	local ok_s, systems = pcall(require, "systems")
	if ok_s then
		pcall(cs.install, systems)
	end
	local ok_g, stats = pcall(cs.get_stats, game.store)
	if not ok_g then
		error("get_combat_stats failed: " .. tostring(stats))
	end
	return stats
end

-- ============================================================================
-- Request Dispatch & Non-blocking Poll Loop
-- ============================================================================

local function handle_line(client, line)
	if not line or line == "" then
		return
	end
	local ok_dec, req = pcall(json.decode, line)
	if not ok_dec or type(req) ~= "table" then
		send_json(client, { ok = false, error = "invalid json request" })
		return
	end

	local req_id = req.id
	local cmd = req.cmd
	local args = req.args or {}

	local handler = bridge.handlers[cmd]
	if not handler then
		send_json(client, { id = req_id, ok = false, error = "unknown cmd: " .. tostring(cmd) })
		return
	end

	local ok_run, res = pcall(handler, args)
	if ok_run then
		send_json(client, { id = req_id, ok = true, result = res })
	else
		send_json(client, { id = req_id, ok = false, error = tostring(res) })
	end
end

function bridge:start()
	if self.server then
		return
	end
	local srv, err = socket.bind(BRIDGE_HOST, BRIDGE_PORT)
	if not srv then
		print(string.format("[kr_bridge] Failed to bind %s:%d: %s", BRIDGE_HOST, BRIDGE_PORT, tostring(err)))
		return
	end
	srv:settimeout(0)
	self.server = srv
	print(string.format("[kr_bridge] Listening on %s:%d", BRIDGE_HOST, BRIDGE_PORT))
end

function bridge:poll()
	if not self.server then
		return
	end

	-- Accept any pending connections without blocking
	while true do
		local c, err = self.server:accept()
		if not c then
			break
		end
		c:settimeout(0)
		table.insert(self.clients, { sock = c, buf = "" })
	end

	-- Process incoming lines from each connected client
	for i = #self.clients, 1, -1 do
		local entry = self.clients[i]
		local c = entry.sock
		local alive = true

		while alive do
			local line, err, partial = c:receive("*l")
			if line then
				local full = entry.buf .. line
				entry.buf = ""
				handle_line(c, full)
			elseif err == "timeout" then
				if partial and #partial > 0 then
					entry.buf = entry.buf .. partial
				end
				break
			else
				-- closed or error
				pcall(function() c:close() end)
				table.remove(self.clients, i)
				alive = false
			end
		end
	end

	if self.pending_quit then
		self.pending_quit = false
		for _, entry in ipairs(self.clients) do
			pcall(function() entry.sock:close() end)
		end
		self.clients = {}
		pcall(function() self.server:close() end)
		self.server = nil
		love.event.quit()
	end
end

-- Expose globally for future Phase 2/3 extension modules
KR_BRIDGE = bridge

-- Load game-version adapter.
-- Priority: explicit KR_ADAPTER env > "<KR_GAME>_adapter" (e.g. kr3_adapter) > kr1_adapter fallback.
local env_adapter = os.getenv("KR_ADAPTER")
if env_adapter == "" then
	env_adapter = nil
end
local adapter_name = env_adapter or (tostring(KR_GAME or "") .. "_adapter")
if adapter_name == "_adapter" then
	adapter_name = "kr1_adapter"
end
local ok_adapter, adapter = pcall(require, adapter_name)
if not (ok_adapter and type(adapter) == "table" and type(adapter.register) == "function") then
	print("[kr_bridge] Warning: adapter '" .. adapter_name .. "' not loaded: " .. tostring(adapter))
	if not env_adapter then
		local fallback_name = "kr1_adapter"
		if adapter_name ~= fallback_name then
			local ok_fb, fb = pcall(require, fallback_name)
			if ok_fb and type(fb) == "table" and type(fb.register) == "function" then
				adapter_name, adapter, ok_adapter = fallback_name, fb, true
				print("[kr_bridge] Falling back to adapter: " .. fallback_name)
			else
				ok_adapter, adapter = false, fb
				print("[kr_bridge] Warning: fallback adapter '" .. fallback_name .. "' not loaded: " .. tostring(fb))
			end
		end
	end
end
if ok_adapter and adapter and adapter.register then
	local ok_reg, err_reg = pcall(adapter.register, bridge)
	if ok_reg then
		bridge.adapter_name = adapter_name
		print("[kr_bridge] Registered adapter: " .. adapter_name)
	else
		print("[kr_bridge] Warning: adapter '" .. adapter_name .. "' register failed: " .. tostring(err_reg))
	end
else
	bridge.adapter_name = nil
end

-- Installs idempotently alongside the adapter's own registration attempt.
do
	local ok_cs, cs = pcall(require, "combat_stats")
	if ok_cs and type(cs) == "table" then
		local ok_sys, systems = pcall(require, "systems")
		if ok_sys then
			pcall(cs.install, systems)
		end
	end
end

-- Official Kingdom Rush custom_script hook table
custom_script = custom_script or {}

function custom_script:init()
	bridge:start()
end

function custom_script:update(dt)
	if bridge.on_update then
		pcall(bridge.on_update, dt)
	end
	bridge:poll()
end
