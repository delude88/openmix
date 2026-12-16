"""Read-only client for the external Ableton Live MCP server."""

import asyncio
import json
import shutil
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def check_set(info, expected: Path):
    actual = info.get("file_path")
    if not actual or Path(actual).resolve() != expected.resolve(strict=True):
        raise ValueError("Live has a different or unsaved set open.")


async def query(expected: Path | None = None, files: tuple[Path, Path] | None = None):
    command = shutil.which("mcp-server-ableton-live")
    if not command:
        raise RuntimeError(
            "Install mcp-server-ableton-live and add its directory to PATH."
        )
    async with stdio_client(StdioServerParameters(command=command)) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()

            async def call(name, **args):
                result = await client.call_tool(name, args)
                if result.isError:
                    raise RuntimeError(result.content[0].text)
                return json.loads(result.content[0].text)

            if files:
                a, b = (str(path.resolve(strict=True)) for path in files)
                return await call("compare_audio_files", path_a=a, path_b=b)
            info = await call("get_session_info", include_locators=True)
            if expected:
                check_set(info, expected)
            snapshot = await call("get_session_snapshot")
            after = await call("get_session_info")
            if info.get("file_path") != after.get("file_path") or info[
                "track_count"
            ] != len(snapshot["tracks"]):
                raise RuntimeError("Set changed during inspection. Retry.")
            locators = info.get("locators", [])
            if isinstance(locators, dict):
                locators = locators.get("locators", [])
            return {
                "set_name": info.get("set_name"),
                "live_version": info["live_version"],
                "bridge_version": info["bridge_version"],
                "track_count": info["track_count"],
                "tempo": info["tempo"],
                "playing": info["is_playing"],
                "recording": info["record_mode"],
                "locators": locators,
                "tracks": [
                    {
                        k: t.get(k)
                        for k in ("index", "name", "type", "muted", "armed", "soloed")
                    }
                    for t in snapshot["tracks"]
                ],
            }


def run_query(**kwargs):
    async def timed():
        async with asyncio.timeout(90):
            return await query(**kwargs)

    return asyncio.run(timed())
