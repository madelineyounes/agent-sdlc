import argparse
import subprocess  # nosec B404: Runs git only.


def problems(message):
    lines = message.rstrip("\r\n").splitlines()
    subject = lines[0] if lines else ""
    errors = []
    if not subject.strip():
        errors.append("add a nonempty commit subject")
    if subject != subject.strip() or len(subject) > 100:
        errors.append(
            "keep the subject to 100 characters without surrounding whitespace"
        )
    if subject.startswith(("fixup! ", "squash! ", "amend! ")):
        errors.append("squash fixup commits before merging")
    if len(lines) > 1 and lines[1] != "":
        errors.append("separate the subject and body with a blank line")
    return errors


def main():
    parser = argparse.ArgumentParser(
        description="Check the subject and body of each new non-merge commit."
    )
    parser.add_argument("base")
    parser.add_argument("head")
    args = parser.parse_args()
    log = subprocess.check_output(  # nosec B603 B607: No shell; CI passes commit ids.
        [
            "git",
            "log",
            "--no-merges",
            "-z",
            "--encoding=UTF-8",
            "--format=tformat:%h%x00%B",
            f"{args.base}..{args.head}",
            "--",
        ],
        text=True,
        encoding="utf-8",
    )
    entries = log.removesuffix("\0").split("\0") if log else []
    failed = False
    for commit, message in zip(entries[::2], entries[1::2], strict=True):
        for error in problems(message):
            print(f"{commit} {error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
