"""Update an installed Zatopek while an AI app has it running. Used by the install checks in CI.

Run it with the installed copy's own Python:

    <install folder>/venv/bin/python tests/smoke_update.py <training folder>

It starts the server exactly as an AI app would, runs `zatopek update` while that server is still
connected, and checks that the update worked and the running server carried on. This is the case
that used to fail on Windows, where a running zatopek.exe can't be replaced.
"""
import asyncio
import subprocess
import sys

from mcp import Client, StdioServerParameters

from zatopek import connect


async def main(home: str) -> None:
    server = connect.server_command(home)
    update = [sys.executable, "-m", "zatopek", "update"] if connect.WINDOWS else [connect.program(), "update"]
    async with Client(StdioServerParameters(command=server[0], args=server[1:])) as client:
        before = (await client.call_tool("start_session", {})).content[0].text
        done = await asyncio.to_thread(subprocess.run, update, capture_output=True, text=True)
        print(done.stdout.strip())
        assert done.returncode == 0, done.stdout + done.stderr
        after = (await client.call_tool("start_session", {})).content[0].text
    assert "Now:" in before and "Now:" in after
    print("ok: updated while the server was running, and the server carried on")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
