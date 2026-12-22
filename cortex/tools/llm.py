"""Helper para tools que geram texto com o LLM (via router do loop)."""

from __future__ import annotations

from cortex.tools.base import ToolContext


class LLMUnavailable(RuntimeError):
    pass


async def generate(ctx: ToolContext, prompt: str, task: str = "chat") -> str:
    from cortex.models.local import ChatMessage

    if getattr(ctx, "router", None) is None:
        raise LLMUnavailable("esta tool precisa do LLM; use pelo chat ou Telegram")
    result = await ctx.router.route(task, [ChatMessage(role="user", content=prompt)])
    return result.text.strip()
