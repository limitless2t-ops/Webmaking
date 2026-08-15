"""The typed interface.

Built first, kept forever. This is how every future change gets debugged, and
it is the graceful fallback whenever audio misbehaves.
"""

from __future__ import annotations

import argparse
import sys

from .agent import Agent
from .config import Config, load_config, load_dotenv
from .llm import build_provider
from .audit import Audit, format_event
from .checks import build_check_registry
from .confirm import HEARTBEAT, VOICE, build_confirmer
from .heartbeat import Heartbeat
from .memory import Memory
from .notices import Notices
from .tools import ToolContext, build_registry

BANNER = """{name} -- typed session. Ctrl-C or /quit to leave.
  /reset   forget this conversation
  /help    show commands
"""


def _print_text(chunk: str) -> None:
    sys.stdout.write(chunk)
    sys.stdout.flush()


class Console:
    """Terminal I/O for one conversation. Knows nothing about thinking."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._thinking_shown = False
        self._started_text = False

    def on_event(self, event: str) -> None:
        # Show *something* the moment we start waiting, so a silence never
        # reads as "it broke".
        if event.startswith("running:"):
            # Show which tool is running, so a pause is explained rather than
            # mysterious.
            sys.stdout.write(f"\n  [{event.split(':', 1)[1]}]\n")
            sys.stdout.flush()
            self._started_text = False
            return
        if event == "thinking" and not self._thinking_shown:
            self._thinking_shown = True
            sys.stdout.write("(thinking...)")
            sys.stdout.flush()

    def on_text(self, chunk: str) -> None:
        if not self._started_text:
            self._started_text = True
            if self._thinking_shown:
                sys.stdout.write("\r" + " " * 14 + "\r")
            sys.stdout.write(f"{self.name}: ")
        _print_text(chunk)

    def finish(self, reply: str) -> None:
        if not self._started_text and reply:
            if self._thinking_shown:
                sys.stdout.write("\r" + " " * 14 + "\r")
            sys.stdout.write(f"{self.name}: {reply}")
        sys.stdout.write("\n\n")
        sys.stdout.flush()
        self._thinking_shown = False
        self._started_text = False


def chat_loop(cfg: Config, agent: Agent) -> int:
    name = cfg.get("assistant.name", "Survel")
    print(BANNER.format(name=name))
    console = Console(name)

    while True:
        try:
            user = input("you: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye.")
            return 0

        if not user:
            continue
        if user in {"/quit", "/exit"}:
            print("bye.")
            return 0
        if user == "/reset":
            agent.reset()
            print("(conversation cleared)\n")
            continue
        if user == "/help":
            print(BANNER.format(name=name))
            continue

        reply = agent.send(user, on_text=console.on_text, on_event=console.on_event)
        console.finish(reply)


def voice_loop(cfg: Config, agent: Agent) -> int:
    """Push-to-talk. The typed interface stays available; this is a second door."""
    from .voice import PushToTalkMic, VoiceSession, build_speaker, build_transcriber
    from .voice.tts import PrintSpeaker, SpeechError

    name = cfg.get("assistant.name", "Survel")
    mic = PushToTalkMic(key=cfg.get("voice.key", "space"))

    try:
        transcriber = build_transcriber(cfg)
    except Exception as exc:
        print(f"Voice needs working ears: {exc}")
        print("The typed interface still works: survel chat")
        return 1

    try:
        speaker = build_speaker(cfg)
    except SpeechError as exc:
        # Losing the voice is not losing the assistant.
        print(f"(no speech output: {exc})")
        print("(falling back to printing replies)\n")
        speaker = PrintSpeaker()

    print(f"{name} -- voice session.")
    if not mic.has_key_listener:
        print("  (pynput not available, so it is Enter-to-start / Enter-to-stop)")
    print()

    # In a voice session the gate must be heard, not just printed.
    agent.confirmer = build_confirmer(cfg, speak=speaker.say)
    agent.origin = VOICE

    return VoiceSession(
        agent,
        mic,
        transcriber,
        speaker,
        show_transcript=cfg.get("voice.show_transcript", True),
    ).run()


def show_held_notices(heartbeat: Heartbeat) -> None:
    """Catch up on anything noticed while the interface was closed."""
    held = heartbeat.catch_up()
    if not held:
        return
    word = "thing" if len(held) == 1 else "things"
    print(f"While you were away, {len(held)} {word} came up:\n")
    for notice in held:
        print(notice.format())
    print("\n  (dismiss with: survel notices --dismiss <id>, or --dismiss-all)\n")


def notices_command(cfg: Config, notices: Notices, args) -> int:
    if args.dismiss_all:
        count = notices.dismiss_all()
        print(f"Cleared {count} notice(s).")
        return 0
    if args.dismiss:
        cleared = notices.dismiss(args.dismiss)
        print(f"Cleared: {cleared.title}" if cleared else f"No open notice starts with {args.dismiss!r}.")
        return 0 if cleared else 1

    open_notices = notices.open()
    if not open_notices:
        print("Nothing waiting.")
        return 0
    print(f"{len(open_notices)} open notice(s):\n")
    for notice in open_notices:
        print(notice.format())
    return 0


def log_command(audit: Audit, args) -> int:
    """The audit trail: what Survel did, and what it cost."""
    events = audit.tail(args.count, kind=args.kind)
    if not events:
        print("Nothing logged yet.")
        return 0
    for event in events:
        print(format_event(event))
    print(f"\nTotal model cost so far: ${audit.total_cost():.4f}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="survel", description="Survel, a voice-first assistant.")
    parser.add_argument("-c", "--config", help="path to config.toml")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("chat", help="typed conversation (default)")
    sub.add_parser("voice", help="push-to-talk conversation")

    notices = sub.add_parser("notices", help="see and clear what Survel has surfaced")
    notices.add_argument("--dismiss", metavar="ID", help="clear one notice")
    notices.add_argument("--dismiss-all", action="store_true", help="clear everything")

    pause = sub.add_parser("pause", help="kill switch: stop all proactive behaviour")
    pause.add_argument("--reason", help="a note to your future self")
    sub.add_parser("resume", help="undo pause")

    log = sub.add_parser("log", help="what Survel did, and what it cost")
    log.add_argument("-n", "--count", type=int, default=40, help="how many events")
    log.add_argument(
        "--kind",
        choices=["tool", "confirm", "model", "notice", "injection_flagged"],
        help="filter to one kind of event",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv()
    cfg = load_config(args.config)
    registry = build_registry(cfg)
    memory = Memory(
        cfg.data_dir / "memory.json",
        owner=cfg.get("assistant.owner", "the owner"),
        max_in_prompt=cfg.get("memory.max_in_prompt", 40),
    )
    audit = Audit(cfg.data_dir / "audit.jsonl", prices=cfg.section("pricing") or None)
    agent = Agent(
        cfg,
        build_provider(cfg),
        registry,
        ToolContext(cfg=cfg),
        memory,
        confirmer=build_confirmer(cfg),
        audit=audit,
    )
    notices = Notices(cfg.data_dir / "notices.json")
    heartbeat = Heartbeat(
        cfg,
        build_check_registry(cfg),
        notices,
        on_notice=lambda n: audit.notice_surfaced(n.title, n.level, n.source),
    )

    if args.command == "notices":
        return notices_command(cfg, notices, args)
    if args.command == "log":
        return log_command(audit, args)
    if args.command == "pause":
        heartbeat.pause(args.reason or "")
        print("Proactive behaviour paused. You can still talk to me normally.")
        print(f"  (resume with: survel resume)")
        return 0
    if args.command == "resume":
        heartbeat.resume()
        print("Proactive behaviour resumed.")
        return 0

    if cfg.get("heartbeat.enabled", True):
        heartbeat.prime()
        heartbeat.start()
    show_held_notices(heartbeat)

    if args.command == "voice":
        return voice_loop(cfg, agent)
    return chat_loop(cfg, agent)
