import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from coordinator.store import Handoff, Store


def refresh_inbox(store: Store, directory: Path, recipient: str) -> Path:
    """Rebuild one recipient's inbox file. The database stays the only record."""
    messages = [
        {**asdict(handoff), "state": state}
        for handoff, state in store.pending_handoffs(recipient)
    ]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{recipient}.json"
    draft = directory / f"{recipient}.{uuid4()}.tmp"
    draft.write_text(json.dumps(messages, indent=2), encoding="utf-8")
    os.replace(draft, path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Send and receive agent handoffs.")
    parser.add_argument("--db", type=Path, default=Path("agent-sdlc.sqlite3"))
    parser.add_argument("--inboxes", type=Path, default=Path("agent-sdlc-inboxes"))
    commands = parser.add_subparsers(dest="command", required=True)
    send = commands.add_parser("send", help="Store and deliver a handoff.")
    send.add_argument("--id", default=None, help="Reuse an ID to retry a send safely.")
    send.add_argument("--project", required=True)
    send.add_argument("--task", required=True)
    send.add_argument("--from", dest="author", required=True)
    send.add_argument("--to", action="append", required=True)
    send.add_argument("--evidence", action="append", required=True)
    send.add_argument("body")
    inbox = commands.add_parser("inbox", help="Rebuild and print an inbox.")
    inbox.add_argument("recipient")
    for name, text in (
        ("start", "Claim the requested action. Fails if it was already claimed."),
        ("ack", "Record that the recipient is finished with the handoff."),
        ("receipts", "Show each recipient's state."),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("id")
        if name != "receipts":
            command.add_argument("recipient")
    options = parser.parse_args()
    store = Store(options.db)
    try:
        if options.command == "send":
            handoff = Handoff(
                options.id or str(uuid4()),
                options.project,
                options.task,
                options.author,
                options.body,
                tuple(options.evidence),
            )
            store.send_handoff(handoff, tuple(options.to))
            for recipient in options.to:
                refresh_inbox(store, options.inboxes, recipient)
            print(handoff.id)
        elif options.command == "receipts":
            print(json.dumps(store.handoff_receipts(options.id)))
        elif options.command == "inbox":
            path = refresh_inbox(store, options.inboxes, options.recipient)
            print(path.read_text(encoding="utf-8"))
        else:
            if options.command == "ack":
                store.acknowledge_handoff(options.id, options.recipient)
            elif not store.start_handoff(options.id, options.recipient):
                print("Already started. Check its evidence first.", file=sys.stderr)
                return 1
            refresh_inbox(store, options.inboxes, options.recipient)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
