"""End-to-end smoke test: drive the server over the real MCP stdio protocol.

Run from the project root with the project venv:
    .venv/Scripts/python.exe tests/smoke.py
"""

import asyncio
import os
import pathlib
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

KEY = os.environ.get("ONEBOUND_KEY", "")
SECRET = os.environ.get("ONEBOUND_SECRET", "")
SRC = str(pathlib.Path(__file__).resolve().parent.parent / "src")

# Exercise the installed package when there is one, otherwise the working tree.
USE_SRC = os.environ.get("SMOKE_USE_SRC", "1") == "1"


async def main() -> int:
    env = {**os.environ, "ONEBOUND_KEY": "", "ONEBOUND_SECRET": ""}
    if USE_SRC:
        env["PYTHONPATH"] = SRC
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ob_mcp", "--key", KEY, "--secret", SECRET],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print("server:", init.server_info.name, "| protocol:", init.protocol_version)

            tools = (await session.list_tools()).tools
            print(f"\ntools ({len(tools)}):")
            for tool in tools:
                schema = tool.input_schema or {}
                required = schema.get("required", [])
                print(f"  - {tool.name}({', '.join(required)})")

            print("\n--- onebound_params_reference ---")
            res = await session.call_tool("onebound_params_reference", {})
            print(res.content[0].text[:400])

            print("\n--- taobao_item_get(num_iid=974408101673) ---")
            res = await session.call_tool(
                "taobao_item_get", {"num_iid": "974408101673", "is_promotion": 1}
            )
            text = res.content[0].text
            print("isError:", res.is_error)
            print(text[:1200])

            print("\n--- onebound_call(foobar_bogus) sanity on path guard ---")
            res = await session.call_tool(
                "onebound_call", {"api_type": "taobao", "endpoint": "../../evil", "params": {}}
            )
            print("isError:", res.is_error, "|", res.content[0].text[:200])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
