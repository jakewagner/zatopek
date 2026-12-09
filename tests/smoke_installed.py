"""Talk to an installed Zatopek the way an AI app would. Used by the install checks in CI.

    python tests/smoke_installed.py <path to the zatopek command> <training folder>
"""
import asyncio
import sys

from mcp import Client, StdioServerParameters


async def main(program: str, home: str) -> None:
    params = StdioServerParameters(command=program, args=["--home", home, "serve"])
    async with Client(params) as client:
        tools = [tool.name for tool in (await client.list_tools()).tools]
        briefing = (await client.call_tool("start_session", {})).content[0].text
        plan = await client.call_tool("check_plan", {"path": "plans/EXAMPLE_week.md"})
    assert len(tools) == 10, tools
    assert "SETUP IS NOT FINISHED" in briefing, briefing[:300]
    assert not plan.is_error, plan.content[0].text
    print(f"ok: {len(tools)} tools, first-time setup offered, example plan checks out")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
