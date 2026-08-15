# Survel

A voice-first personal assistant you can talk to out loud, that acts through
tools you can see and stop, remembers you between conversations, and reaches
out first only when it is genuinely worth your attention.

The spec — what it is for, whose it is, and what it must never do without
asking — lives in [`../AGENT.md`](../AGENT.md). Read that first.

## Getting started

```bash
pip install -r requirements.txt
cp config.example.toml config.toml
cp .env.example .env          # then put your keys in .env (it is git-ignored)
python -m survel chat
```

Only `ANTHROPIC_API_KEY` is needed to talk to it by typing. Deepgram and
ElevenLabs keys are needed for `survel voice`.

### Try it without any keys at all

```bash
SURVEL_PROVIDER=mock python -m survel chat
```

The mock provider is how the test suite exercises every tier. Its replies
report what conversation it was handed, which makes the classic "history is not
being passed back" bug visible instead of subtle.

## Commands

| Command | What it does |
|---|---|
| `survel chat` | Typed conversation. Built first, kept forever, and how you debug everything else. |
| `survel voice` | Push-to-talk. Hold the key, speak, release. |
| `survel notices` | What Survel has surfaced. `--dismiss ID` or `--dismiss-all` to clear. |
| `survel pause` | Kill switch: stops all proactive behaviour. Conversation keeps working. |
| `survel resume` | Undo the pause. |
| `survel log` | What it did and what it cost. `--kind confirm` to see just the gate. |

## How it fits together

```
                    ┌──────────────────────────────────────────┐
  typed turn ─────► │                                          │
  spoken turn ────► │            agent.py  (the brain)         │ ◄── memory.py
  heartbeat turn ─► │        ONE loop, one entry point         │     (long-term)
                    └───────────────────┬──────────────────────┘
                                        │  model wants a tool
                                        ▼
                             confirm.py  (the gate)
                          consequential? stop and ask
                                        │
                                        ▼
                              tools/  (the registry)
                       reminders · notes · web · memory
                                        │
                                        ▼
                    safety.py  wraps untrusted output as data
```

Around the edges: `voice/` turns speech into a turn and a turn into speech,
`heartbeat.py` starts turns nobody asked for, `audit.py` writes down everything
that happened.

The discipline that holds it together: **one shared agent core, many ways in
and out.** If the agent logic ever exists twice, something has gone wrong.

## Adding a capability

One file in `tools/`, one `register()` call. The agent loop is never touched.

```python
def register(registry):
    @registry.tool(
        "check_stock",
        "Use this to see how many units of a product are left. Give it the "
        "product name as the owner would say it.",
        {
            "type": "object",
            "properties": {"product": {"type": "string"}},
            "required": ["product"],
        },
    )
    def check_stock(ctx, product):
        return f"{product}: 14 units"
```

Then add the module name to `tools.modules` in `config.toml`. If it sends,
spends, deletes, or changes a setting, pass `consequential=True` and a
`confirm_template` — that is what makes the gate state your intent in words
rather than printing a function call.

## Running the tests

```bash
for t in tests/test_tier*.py; do python "$t"; done
```

No API key, no network, no microphone required. Each file corresponds to one
tier and can be run on its own.

## What is not verified here

Built and unit-tested, but never run against the live services, because this
environment has no API keys and no audio hardware:

- Real Claude calls (streaming, tool-use, refusal handling) — the provider seam
  is exercised only through the mock.
- Deepgram transcription and ElevenLabs speech — the voice loop is verified
  end to end against a scripted mic, transcriber, and printing speaker.
- Microphone capture and push-to-talk key handling.

Everything else — the tool loop, memory, the heartbeat, the gate, the audit
trail — is verified by the suite and by the walkthroughs in the commit history.
