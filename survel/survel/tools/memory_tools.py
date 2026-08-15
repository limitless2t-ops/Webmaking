"""Letting Survel manage its own long-term memory.

"Remember that I prefer morning meetings" should still be true next week. These
tools are how a fact gets in, gets corrected, and gets thrown away.

Note which of these is consequential: forgetting deletes data, and deleting
data is on the owner's never-without-asking list.
"""

from __future__ import annotations

from ..memory import Memory
from . import Registry, ToolContext, ToolError


def memory_for(ctx: ToolContext) -> Memory:
    """The shared Memory instance, or one built on the spot."""
    existing = ctx.get("memory")
    if existing is not None:
        return existing
    return Memory(
        ctx.cfg.data_dir / "memory.json",
        owner=ctx.cfg.get("assistant.owner", "the owner"),
        max_in_prompt=ctx.cfg.get("memory.max_in_prompt", 40),
    )


def register(registry: Registry) -> None:
    @registry.tool(
        "remember",
        "Use this to record something durable about the owner or their world -- "
        "a preference, an identity, a decision, a standing fact. Write it as one "
        "short plain statement, in the third person, that will still make sense "
        "read on its own in six months. Do not record the play-by-play of this "
        "conversation; the conversation already covers that.",
        {
            "type": "object",
            "properties": {
                "fact": {
                    "type": "string",
                    "description": "One fact, as a single plain sentence. "
                    "e.g. 'Prefers morning meetings, before 11am.'",
                },
                "tags": {
                    "type": "array",
                    "description": "Optional short labels, e.g. ['schedule'].",
                },
            },
            "required": ["fact"],
        },
    )
    def remember(ctx: ToolContext, fact: str, tags: list | None = None) -> str:
        text = fact.strip()
        if not text:
            raise ToolError("A memory needs something in it.")
        if len(text) > 500:
            raise ToolError(
                "That is too long for one memory. Break it into separate facts -- "
                "one clear statement each."
            )
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        stored = memory_for(ctx).add(text, clean_tags)
        return f"Remembered ({stored['id'][:6]}): {stored['text']}"

    @registry.tool(
        "list_memories",
        "Use this to see what you currently remember about the owner, for "
        "example before correcting something or when they ask what you know.",
        {"type": "object", "properties": {}, "required": []},
    )
    def list_memories(ctx: ToolContext) -> str:
        facts = memory_for(ctx).all()
        if not facts:
            return "Nothing remembered yet."
        return "\n".join(f"{f['id'][:6]}  {f['text']}" for f in facts)

    @registry.tool(
        "update_memory",
        "Use this when something you remember has become wrong or out of date. "
        "Takes the short id from list_memories and the corrected statement.",
        {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "The memory's short id."},
                "fact": {"type": "string", "description": "The corrected statement."},
            },
            "required": ["id", "fact"],
        },
    )
    def update_memory(ctx: ToolContext, id: str, fact: str) -> str:
        text = fact.strip()
        if not text:
            raise ToolError("The replacement statement is empty.")
        updated = memory_for(ctx).update(id, text)
        if updated is None:
            raise ToolError(f"No memory starts with {id!r}. Try list_memories.")
        return f"Updated ({updated['id'][:6]}): {updated['text']}"

    @registry.tool(
        "forget",
        "Use this to permanently delete something you remember, when the owner "
        "asks you to forget it. This cannot be undone.",
        {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "The memory's short id."}
            },
            "required": ["id"],
        },
        # Deleting data is on the never-without-asking list.
        consequential=True,
        confirm_template="permanently delete the memory with id {id}",
    )
    def forget(ctx: ToolContext, id: str) -> str:
        removed = memory_for(ctx).remove(id)
        if removed is None:
            raise ToolError(f"No memory starts with {id!r}. Try list_memories.")
        return f"Forgotten: {removed['text']}"
