import asyncio
import os
import sys
import time
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

CHILD = (
    "import faulthandler, runpy; "
    "faulthandler.dump_traceback_later(30, repeat=True); "
    "runpy.run_path('servers/sandbox_server.py', run_name='__main__')"
)


async def stage(name, coro, limit=60):
    t0 = time.time()
    print(f"\n=== {name} ===", flush=True)
    try:
        out = await asyncio.wait_for(coro, limit)
        print(f"    ok ({time.time() - t0:.1f}s)", flush=True)
        return out
    except asyncio.TimeoutError:
        print(f"    STUCK: no answer after {limit}s  <-- this is the problem step", flush=True)
        raise SystemExit(1)


async def main():
    params = StdioServerParameters(command=sys.executable, args=["-c", CHILD], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await stage("A. start MCP server + handshake", session.initialize())
            tools = await stage("B. list tools", session.list_tools())
            print("    tools:", [t.name for t in tools.tools])
            res = await stage(
                "C. setup_sandbox (same call the agent makes)",
                session.call_tool(
                    "setup_sandbox",
                    {"repo_path": "examples/toy_repo", "base_commit": None},
                    read_timeout_seconds=timedelta(seconds=60),
                ),
                limit=75,
            )
            print("    result:", res.content[0].text[:300])
            res = await stage(
                "D. run_tests",
                session.call_tool("run_tests", {"test_command": "pytest -x -q -rfE tests", "timeout_seconds": 60},
                                  read_timeout_seconds=timedelta(seconds=90)),
                limit=100,
            )
            print("    result:", res.content[0].text[:200])
            await session.call_tool("reset_repo", {})
    print("\nALL MCP STAGES PASSED")


asyncio.run(main())