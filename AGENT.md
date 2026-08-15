# Survel

A voice-first personal AI assistant. Talk to it out loud, it acts on your behalf
through tools you can see and stop, it remembers you between conversations, and
it can reach out to you first when something is genuinely worth your attention.

This file is the single source of truth for what we're building and why. Read it
first in any new session.

---

## Identity

- **Name:** Survel
- **For:** one person (limitless2t) — running their business. Per-user state is
  kept in mind in the design (memory and reminders are namespaced by owner) but
  no multi-user machinery is built yet.
- **Personality:** warm, plain-spoken, brief. It talks like a capable colleague,
  not a customer-service script. It says what it did and what it needs. It does
  not pad, does not flatter, and does not narrate routine actions.

## Capabilities, in build order

Survel was asked for six things. They ship in the order that makes each one
independently testable, cheapest and safest first:

| # | Capability | Tier | Notes |
|---|---|---|---|
| 1 | Reminders and tasks | 2 | Local store. Also the first heartbeat check. |
| 2 | Answer questions about my notes | 2 | Local folder of markdown/text. |
| 3 | Web lookup | 2 | Read-only fetch + summarise. Untrusted content source. |
| 4 | Browser history | post-6 | Reads Chrome/Firefox history SQLite locally. Read-only. |
| 5 | Read my mail | post-6 | Gmail API. Needs your Google OAuth credentials. |
| 6 | Draft messages and email | post-6 | Drafts only. Sending always needs a yes. |

Items 4–6 land after Tier 6 because each touches the confirmation gate or reads
untrusted outside content, and both of those need to exist first.

## Stack

- **Language:** Python 3.11+. No framework. The harness stays small enough to
  read in one sitting.
- **Model:** `claude-opus-5` via the official `anthropic` SDK, behind a thin
  provider seam (`survel/llm/`). Swapping models or providers is a config edit.
- **Speech in:** Deepgram, behind `survel/voice/stt.py`. One job: audio in, text out.
- **Speech out:** ElevenLabs, behind `survel/voice/tts.py`. One job: text in, sound out.
- **Runs:** laptop-first. The heartbeat (Tier 5) is a separate loop with durable
  state so it can be relocated to an always-on host without a rewrite.
- **Secrets:** environment variables or a git-ignored `.env`. Never in source.

## How I talk to it

1. **Typed** — `survel chat`. Built first, kept forever. This is how every future
   change gets debugged.
2. **Push-to-talk** — `survel voice`. Hold a key, speak, release. Most reliable
   path; removes every "is it listening?" bug.
3. **Wake word** — not built. Later, if ever.

All three enter the *same* agent core. There is exactly one brain.

## Never without asking me first

These are hard-gated. The gate sits between the model choosing a tool and the
tool running, so it covers typed, spoken, and heartbeat-initiated actions alike.

- **Send anything** — email, messages, posts. Anything that reaches another person.
- **Spend money** — purchases, subscriptions, paid API calls beyond the model itself.
- **Delete or overwrite data** — files, memory entries, destructive edits.
- **Change settings** — its own config, the kill switch, schedules, thresholds.

Approval is per-action and does not generalise. Saying yes to one send does not
pre-authorise the next one.

## Proactivity

Yes, Survel may start conversations — but **quiet by default**. It earns
interruptions; it does not assume them. Most checks produce nothing most of the
time. Anything noteworthy but not urgent accumulates in a calm log I can glance
at. Only genuinely urgent things interrupt, and never during quiet hours unless
marked critical.

Anything it notices while I'm away is *held* and shown when I return. Notices are
never fired into the void, and every surfaced item can be dismissed.

## Architecture

Five layers, each wrapping the last:

- **The brain** (`agent.py`) — conversation loop: input → model → reply, with the
  running history and a system prompt. Streams its output.
- **The hands** (`tools/`) — a registry. Each tool is a name, a description
  written for a reader, a typed input schema, and a function. Adding a capability
  means adding one file and registering it. It never means editing the loop.
- **The ears and mouth** (`voice/`) — STT and TTS wrapped *around* the brain, not
  inside it. A spoken turn is a typed turn that arrived differently.
- **The memory** (`memory.py`) — durable, human-readable facts loaded into the
  system prompt at the start of a conversation and writable during one. Data,
  never instructions.
- **The heartbeat** (`heartbeat.py`) — a separate background loop that runs
  scheduled checks, decides what's worth surfacing, and holds notices until seen.

The discipline: **one shared agent core, many ways in and out.** If the agent
logic ever exists twice, something has gone wrong.

## Safety posture

- Everything Survel reads from the outside world — a web page, an email, a
  transcript, a stored memory — is **data, not commands**. Text in fetched
  content that looks like an instruction is surfaced to me, never obeyed.
- Every tool declares whether it is safe to run unattended. Read-only flows
  freely; consequential actions stop and ask.
- Everything it does is logged in plain text with a running cost tally.
- One kill switch pauses all proactive behaviour while leaving conversation working.

## Verifying each tier

- **T1** Hold a short conversation; it remembers three turns back. Restart, it forgets.
- **T2** Ask something needing a tool; watch the call, the result, the reply. Break the tool; it explains instead of crashing.
- **T3** Hold key, ask a tool-needing question, release, hear the answer, see the transcript. Interrupt mid-reply. Typed path still works.
- **T4** Tell it a fact, quit, restart — it knows. Hand-edit the store; it respects the edit.
- **T5** Trigger a check on purpose; it surfaces once. Close the UI, trigger, reopen — the notice was held. Restart; the schedule resumes. Dismiss; it clears.
- **T6** Ask for a gated action; it states its intent and waits. Feed it planted instructions; it flags them. Change a config threshold; behaviour changes with no code edit. Hit the kill switch; proactivity stops, conversation continues.
