"""Hermes holds a company's customer-support chat for you.

Hermes opens the chat in its own browser, talks to the support agent for as long as it takes,
and comes back to you only for decisions: agreeing to an offer, paying, cancelling, or sharing a
detail you did not list as shareable. It ends with the outcome and a saved transcript.
"""

from __future__ import annotations

from . import consent, handlers, phone_tools


def register(ctx) -> None:
    handlers.bind(ctx)
    for schema, handler, emoji in handlers.TOOLS:
        ctx.register_tool(
            name=schema["name"],
            toolset="support_chat",
            schema=schema,
            handler=handler,
            description=schema["description"],
            emoji=emoji,
        )
    for schema, handler, emoji in phone_tools.TOOLS:
        ctx.register_tool(
            name=schema["name"],
            toolset="support_call",
            schema=schema,
            handler=handler,
            description=schema["description"],
            emoji=emoji,
        )
    ctx.register_hook("pre_llm_call", handlers.pre_llm_call)
    ctx.register_hook("pre_llm_call", consent.pre_llm_call)
    ctx.register_hook("pre_tool_call", handlers.pre_tool_call)
    ctx.register_hook("pre_tool_call", phone_tools.pre_tool_call)
    ctx.register_hook("pre_tool_call", consent.pre_tool_call)
    ctx.register_hook("post_approval_response", consent.post_approval_response)
    ctx.register_hook("post_tool_call", consent.post_tool_call)
    ctx.register_hook("post_tool_call", handlers.post_tool_call)
    ctx.register_hook("post_tool_call", phone_tools.post_tool_call)
    ctx.register_hook("on_session_finalize", handlers.on_session_finalize)
    ctx.register_hook("on_session_finalize", phone_tools.on_session_finalize)
