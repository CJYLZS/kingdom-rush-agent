"""Python client for the Kingdom Rush Lua TCP Bridge (NDJSON over localhost)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

DEFAULT_GAME_EXE = Path(r"D:\tools\steam\steamapps\common\Kingdom Rush\Kingdom Rush.exe")
KR3_GAME_EXE = Path(
    r"D:\tools\steam\steamapps\common\Kingdom Rush Origins\Kingdom Rush Origins.exe"
)
DEFAULT_LUA_DIR = Path(__file__).resolve().parent.parent / "lua"

# Per-game launch profiles. `game="kr1"` remains the default for backward compatibility.
GAME_PROFILES: dict[str, dict[str, Any]] = {
    "kr1": {
        "title": "Kingdom Rush",
        "game": "kr1",
        "exe": DEFAULT_GAME_EXE,
        "game_exe": DEFAULT_GAME_EXE,
        "steam_app_id": "246420",
        "adapter": "kr1_adapter",
    },
    "kr3": {
        "title": "Kingdom Rush Origins",
        "game": "kr3",
        "exe": KR3_GAME_EXE,
        "game_exe": KR3_GAME_EXE,
        "steam_app_id": "816340",
        "adapter": "kr3_adapter",
    },
}


class KRBridgeError(RuntimeError):
    """Raised when the Lua bridge returns an error or communication fails."""


def launch_game(
    game_exe: str | Path | None = None,
    lua_dir: str | Path = DEFAULT_LUA_DIR,
    *,
    game: str = "kr1",
    port: int = 17777,
    level: int | None = None,
    mode: int = 1,
    diff: int = 2,
    windowed: bool = True,
    width: int = 1280,
    height: int = 720,
    extra_args: list[str] | None = None,
) -> subprocess.Popen:
    """Launch a Kingdom Rush game with -custom_script kr_bridge (non-invasive).

    ``game`` selects one of :data:`GAME_PROFILES` (``"kr1"`` by default, or
    ``"kr3"`` for Kingdom Rush Origins).  An explicit ``game_exe`` still
    overrides the profile's default executable.  ``SteamAppId`` and
    ``KR_ADAPTER`` are derived from the selected profile.
    """
    game_key = str(game).strip().lower()
    profile = GAME_PROFILES.get(game_key)
    if profile is None:
        known = ", ".join(sorted(GAME_PROFILES))
        raise ValueError(f"Unknown Kingdom Rush game profile: {game!r} (expected one of: {known})")
    if game_exe is None:
        game_exe = profile["exe"]
    game_exe = Path(game_exe)
    lua_dir = Path(lua_dir)
    if not game_exe.is_file():
        raise FileNotFoundError(f"Kingdom Rush executable not found: {game_exe}")
    if not (lua_dir / "kr_bridge.lua").is_file():
        raise FileNotFoundError(f"kr_bridge.lua not found in: {lua_dir}")

    cmd = [str(game_exe), "-custom_script", "kr_bridge"]
    if windowed:
        cmd.append("-windowed")
    cmd.extend(["-width", str(width), "-height", str(height)])
    if level is not None:
        cmd.extend(["-level", str(level), "-mode", str(mode), "-diff", str(diff)])
    if extra_args:
        cmd.extend(extra_args)

    env = os.environ.copy()
    env["KR_BRIDGE_PORT"] = str(port)
    env["SteamAppId"] = str(profile["steam_app_id"])
    env["KR_ADAPTER"] = str(profile["adapter"])

    return subprocess.Popen(cmd, cwd=str(lua_dir), env=env)


class KRBridge:
    """Synchronous NDJSON client for Kingdom Rush's in-process Lua TCP server."""

    def __init__(self, host: str = "127.0.0.1", port: int = 17777, timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._rfile = None
        self._next_id = 1

    def connect(self, wait_timeout: float = 15.0, retry_interval: float = 0.25) -> None:
        deadline = time.monotonic() + wait_timeout
        last_err: Exception | None = None
        while True:
            try:
                s = socket.create_connection((self.host, self.port), timeout=self.timeout)
                s.settimeout(self.timeout)
                self._sock = s
                self._rfile = s.makefile("r", encoding="utf-8", newline="\n")
                return
            except OSError as exc:
                last_err = exc
                if time.monotonic() >= deadline:
                    raise KRBridgeError(
                        f"Could not connect to KR bridge at {self.host}:{self.port} within {wait_timeout}s: {last_err}"
                    ) from exc
                time.sleep(retry_interval)

    def close(self) -> None:
        if self._rfile is not None:
            try:
                self._rfile.close()
            except OSError:
                pass
            self._rfile = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> KRBridge:
        self.connect()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def call(self, cmd: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._sock is None or self._rfile is None:
            raise KRBridgeError("Bridge is not connected")

        req_id = self._next_id
        self._next_id += 1
        payload = json.dumps({"id": req_id, "cmd": cmd, "args": args or {}}, separators=(",", ":")) + "\n"
        self._sock.sendall(payload.encode("utf-8"))

        line = self._rfile.readline()
        if not line:
            raise KRBridgeError("Connection closed by game bridge")

        resp = json.loads(line)
        if not resp.get("ok"):
            raise KRBridgeError(f"Bridge error on '{cmd}': {resp.get('error')}")
        return resp.get("result", {})

    # ---- Phase 1 Core Control API ----

    def ping(self) -> dict[str, Any]:
        return self.call("ping")

    def get_scene_state(self) -> dict[str, Any]:
        return self.call("get_scene_state")

    def wait_for_scene(self, target_scene: str, timeout: float = 20.0, poll_interval: float = 0.2) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last_state: dict[str, Any] = {}
        while time.monotonic() < deadline:
            last_state = self.get_scene_state()
            if last_state.get("scene") == target_scene:
                return last_state
            time.sleep(poll_interval)
        raise KRBridgeError(
            f"Timed out waiting for scene '{target_scene}' (last state: {last_state})"
        )

    def pause(self) -> dict[str, Any]:
        return self.call("pause")

    def resume(self) -> dict[str, Any]:
        return self.call("resume")

    def step(self, ticks: int = 1) -> dict[str, Any]:
        return self.call("step", {"ticks": ticks})

    def set_time_scale(self, scale: int) -> dict[str, Any]:
        return self.call("set_time_scale", {"scale": scale})

    def start_level(
        self,
        level_idx: int = 1,
        level_mode: int = 1,
        level_difficulty: int = 2,
        slot_idx: int = 1,
    ) -> dict[str, Any]:
        return self.call(
            "start_level",
            {
                "level_idx": level_idx,
                "level_mode": level_mode,
                "level_difficulty": level_difficulty,
                "slot_idx": slot_idx,
            },
        )

    def restart_level(self) -> dict[str, Any]:
        return self.call("restart_level")

    # ---- Meta-Progression & Loadout API (Memory-Only Override) ----

    def get_meta_state(
        self,
        slot_idx: int = 1,
        stage_level: int | None = None,
        stars_per_level: int = 3,
        level_mode: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"slot_idx": int(slot_idx)}
        if stage_level is not None:
            payload["stage_level"] = int(stage_level)
            payload["stars_per_level"] = int(stars_per_level)
        if level_mode is not None:
            payload["level_mode"] = int(level_mode)
        return self.call("get_meta_state", payload)

    def set_loadout(
        self,
        upgrades: dict[str, int] | None = None,
        hero: str | None = None,
        sandbox: bool = False,
        clear: bool = False,
        slot_idx: int = 1,
        stage_level: int | None = None,
        stars_per_level: int = 3,
        level_mode: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"slot_idx": int(slot_idx), "sandbox": bool(sandbox)}
        if stage_level is not None:
            payload["stage_level"] = int(stage_level)
            payload["stars_per_level"] = int(stars_per_level)
        if level_mode is not None:
            payload["level_mode"] = int(level_mode)
        if clear:
            payload["clear"] = True
        else:
            if upgrades is not None:
                payload["upgrades"] = {str(k): int(v) for k, v in upgrades.items()}
            if hero is not None:
                payload["hero"] = str(hero)
        return self.call("set_loadout", payload)

    # ---- Phase 2 Raw Observation API (Adapter Contract) ----

    def get_raw_static_map(self) -> dict[str, Any]:
        return self.call("get_raw_static_map")

    def get_raw_state(self) -> dict[str, Any]:
        return self.call("get_raw_state")

    def get_combat_stats(self) -> dict[str, Any]:
        """Return P2 per-slot / per-bucket combat telemetry.

        Telemetry is optional: an older game adapter, an inactive hook or a
        transport error must never fail a run, so failures collapse to ``{}``.
        """
        try:
            result = self.call("get_combat_stats")
        except Exception:
            return {}
        return result if isinstance(result, dict) else {}

    # ---- Phase 3 Low-Level Atomic Action API (Adapter Contract) ----

    def act_build_or_upgrade(self, slot_id: str, target: str) -> dict[str, Any]:
        return self.call("act_build_or_upgrade", {"slot_id": str(slot_id), "target": str(target)})

    def act_sell_tower(self, slot_id: str) -> dict[str, Any]:
        return self.call("act_sell_tower", {"slot_id": str(slot_id)})

    def act_set_rally_point(self, slot_id: str, x: float, y: float) -> dict[str, Any]:
        return self.call("act_set_rally_point", {"slot_id": str(slot_id), "x": float(x), "y": float(y)})

    def act_cast_power(self, power_id: str, x: float, y: float) -> dict[str, Any]:
        return self.call("act_cast_power", {"power_id": str(power_id), "x": float(x), "y": float(y)})

    def act_cast_hero_spell(self, x: float, y: float) -> dict[str, Any]:
        """KR3: cast the third global power (the selected hero's active ultimate)."""
        return self.call("act_cast_power", {"power_id": "hero_spell", "x": float(x), "y": float(y)})

    def cast_hero_spell(self, x: float, y: float) -> dict[str, Any]:
        """Alias for :meth:`act_cast_hero_spell` (KR3 hero_spell RPC convenience)."""
        return self.act_cast_hero_spell(x, y)

    def cast_power(self, power_id: str, x: float, y: float) -> dict[str, Any]:
        """Alias for :meth:`act_cast_power` accepting the KR3 power ids as well."""
        return self.act_cast_power(power_id, x, y)

    def act_move_hero(self, x: float, y: float) -> dict[str, Any]:
        return self.call("act_move_hero", {"x": float(x), "y": float(y)})

    def act_call_next_wave(self) -> dict[str, Any]:
        return self.call("act_call_next_wave")

    def quit_game(self) -> dict[str, Any]:
        return self.call("quit")
