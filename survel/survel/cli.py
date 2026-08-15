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
from .memory import Memory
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

    return VoiceSession(
        agent,
        mic,
        transcriber,
        speaker,
        show_transcript=cfg.get("voice.show_transcript", True),
    ).run()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="survel", description="Survel, a voice-first assistant.")
    parser.add_argument("-c", "--config", help="path to config.toml")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("chat", help="typed conversation (default)")
    sub.add_parser("voice", help="push-to-talk conversation")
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
    agent = Agent(cfg, build_provider(cfg), registry, ToolContext(cfg=cfg), memory)

    if args.command == "voice":
        return voice_loop(cfg, agent)
    return chat_loop(cfg, agent)
