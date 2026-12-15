import argparse
import hashlib
from collections import Counter
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from playtest.telemetry import FRAME, UnityRunInput, redact_message


def prepare_archive(log, project, build, platform, source, frame):
    content = log.read_bytes()
    lines = content.decode("utf-8-sig", errors="replace").splitlines()
    messages = Counter()
    for message, stack in zip(lines, lines[1:]):
        exception, separator, _ = message.partition(":")
        if not separator or not exception.endswith(("Exception", "Error")) or " " in exception:
            continue
        match = FRAME.match(stack)
        if match and match["name"].replace("::", ".") == frame:
            messages[redact_message(message)[:1200]] += 1
    if not messages:
        raise ValueError(f"No matching events for {frame}")
    archive_identity = hashlib.sha256(content).hexdigest()
    identity = uuid5(NAMESPACE_URL, f"playtest:{project.casefold()}:{source}:{platform}:{build}:{frame}:{archive_identity}")
    return UnityRunInput(id=identity, project=project, source=source, capture_kind="archive", build=build,
                         platform=platform, scenario="Log arşivi",
                         events=[dict(kind="Exception", message=message, stack_trace=f"{frame} ()", repeat_count=count)
                                 for message, count in messages.most_common(128)],
                         dropped_events=sum(count for _, count in messages.most_common()[128:]))


def main():
    parser = argparse.ArgumentParser(description="Convert a selected Unity exception from an existing log to importable JSON.")
    parser.add_argument("log", type=Path)
    parser.add_argument("--frame", required=True, help="Exact method, without arguments or local source paths")
    parser.add_argument("--project", required=True)
    parser.add_argument("--build", default="archive-unknown")
    parser.add_argument("--source", required=True, choices=("editor", "player"))
    parser.add_argument("--platform", default="Windows")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        archive = prepare_archive(args.log, args.project, args.build, args.platform, args.source, args.frame)
        args.output.write_text(archive.model_dump_json(indent=2), encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"{sum(item.repeat_count for item in archive.events)} archived occurrences exported.")


if __name__ == "__main__":
    main()
