"""Interactive CLI for the Nexus AI Agent - the demo surface.

Run:
    python -m cli.chat                 # uses .env
    python -m cli.chat --preset autonomous --mode auto

Slash commands:
    /preset <name>   switch harness preset (enterprise_safe|autonomous|read_only|fast_batch)
    /roles <r...>    set the acting user's roles (RBAC), e.g. /roles HR.Manager Sales.Viewer
    /tools           show how many tools are registered (by module)
    /context         show cached enterprise context
    /audit           show recent tool-call telemetry
    /reset           start a fresh conversation
    /help            list commands
    /quit            exit
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

# Make ``src`` importable when run from the repo root without installation.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402

from nexus_agent.config import settings  # noqa: E402
from nexus_agent.fast import ACCELERATED  # noqa: E402
from nexus_agent.harness import Harness  # noqa: E402

console = Console()


def _banner(harness: Harness) -> None:
    accel = "Cython (native)" if ACCELERATED else "pure-Python fallback"
    backend = "MOCK (offline)" if harness.client.using_mock else settings.erp_base_url
    plugins = harness.plugins
    plug = f"{len(plugins.specs)} tools / {len(plugins.skills)} skills" if plugins else "none"
    console.print(Panel.fit(
        f"[bold cyan]Nexus Enterprise Agent[/]\n"
        f"Model: [green]{settings.llm_model}[/] (DeepSeek)   "
        f"Preset: [yellow]{harness.preset.name}[/]\n"
        f"ERP backend: {backend}   Tools: {harness.registry.count()}\n"
        f"Plugins: {plug}   Access: {harness.access_grant.describe()}\n"
        f"Acceleration: {accel}",
        title="ready", border_style="cyan",
    ))


def _render(resp) -> None:
    style = {
        "ok": "green", "needs_confirmation": "yellow", "needs_clarification": "yellow",
        "error": "red", "rate_limited": "red",
    }.get(resp.status, "white")
    console.print(Panel(resp.answer, title=f"[{style}]{resp.status}[/]", border_style=style))
    if resp.api_calls:
        t = Table("method", "url", "status", title="API calls", show_edge=False)
        for c in resp.api_calls:
            t.add_row(c.method, c.url, str(c.status))
        console.print(t)
    meta = []
    if resp.action_taken:
        meta.append(f"action: {resp.action_taken}")
    if resp.sources_used:
        meta.append("sources: " + ", ".join(resp.sources_used))
    meta.append(f"confidence: {resp.confidence:.2f}")
    if resp.caveats:
        meta.append("caveats: " + " | ".join(resp.caveats))
    if resp.next_step:
        meta.append(f"next: {resp.next_step}")
    console.print("[dim]" + "   ".join(meta) + "[/]")


async def _handle_command(cmd: str, harness: Harness) -> bool:
    """Return False to signal exit."""
    parts = cmd.split()
    name = parts[0].lower()
    if name in {"/quit", "/exit", "/q"}:
        return False
    if name == "/help":
        console.print(__doc__)
    elif name == "/preset" and len(parts) > 1:
        harness.switch_preset(parts[1])
        console.print(f"[green]Preset -> {harness.preset.name}[/]")
    elif name == "/tools":
        console.print(f"{harness.registry.count()} tools registered "
                      f"across modules: {harness.registry.module_counts()}")
    elif name == "/roles" and len(parts) > 1:
        harness.set_roles(parts[1:])
        console.print(f"[green]Roles -> {parts[1:]}  |  {harness.access_grant.describe()}[/]")
    elif name == "/context":
        await harness.context.warm()
        console.print("\n".join(harness.context.summary_lines()) or "(empty)")
    elif name == "/audit":
        t = Table("tool", "status", "ms", "ok", title="recent tool calls")
        for e in harness.audit.recent[-15:]:
            t.add_row(e.tool, str(e.status), str(e.duration_ms), "yes" if e.ok else "no")
        console.print(t)
    elif name == "/reset":
        harness.agent.session.messages.clear()
        harness.agent.session.system_set = False
        harness.agent.session.pending = None
        console.print("[green]Conversation reset.[/]")
    else:
        console.print(f"[red]Unknown command: {cmd}[/]")
    return True


async def run(preset: str | None, mode: str | None) -> None:
    harness = Harness.build(preset_name=preset, mode=mode, audit_path="audit/agent.jsonl")
    with console.status("Authenticating and loading enterprise context..."):
        await harness.warmup()
    _banner(harness)
    console.print("[dim]Type a prompt, or /help for commands.[/]\n")

    try:
        while True:
            try:
                user = console.input("[bold blue]you ›[/] ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user:
                continue
            if user.startswith("/"):
                if not await _handle_command(user, harness):
                    break
                continue
            with console.status("thinking..."):
                resp = await harness.chat(user)
            _render(resp)
    finally:
        await harness.aclose()
        console.print("\n[dim]Session closed.[/]")


def main() -> None:
    ap = argparse.ArgumentParser(description="Nexus AI Agent CLI")
    ap.add_argument("--preset", default=None, help="harness preset name")
    ap.add_argument("--mode", default=None, choices=["live", "mock", "auto"], help="ERP backend mode")
    args = ap.parse_args()
    asyncio.run(run(args.preset, args.mode))


if __name__ == "__main__":
    main()
