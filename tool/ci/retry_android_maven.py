"""Retry hosted Android commands only after Maven Central dependency HTTP 429."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence


# Maven Central rate limits can outlast a short burst. Keep the retry budget
# bounded and finite while allowing a wall of 429s longer than a few retries.
MAX_ATTEMPTS = 5
BACKOFF_SECONDS = (15, 30, 60, 90)
CLASSIFIER_LIMIT = 64 * 1024
READ_SIZE = 8192

_FAILURE_HEADER = re.compile(rb"(?m)^\* What went wrong:[ \t]*\r?$")
_FAILURE_END = re.compile(rb"(?m)^\* (?:Try:|Get more help\b)")
_RESOLUTION_FAILURE = re.compile(
    rb"(?m)^[ \t]*>[ \t]+Could not resolve all (?:files|artifacts|dependencies) "
    rb"for configuration '[^'\r\n]+'\.[ \t]*\r?$"
)
_MAVEN_429 = re.compile(
    rb"(?m)^[ \t]*>[ \t]+Could not (?:GET|HEAD) "
    rb"'https://repo\.maven\.apache\.org/maven2/[^'\r\n \t]+'\.[ \t]+"
    rb"Received status code 429 from server: Too Many Requests\.?[ \t]*\r?$"
)
_HARD_FAILURE = re.compile(
    rb"(?mi)^[ \t]*>[ \t]+(?:Compilation (?:error|failed)\b|There were failing tests\b)"
)


class _FailureTail:
    """Keep only a bounded tail of one attempt's output for classification."""

    def __init__(self) -> None:
        self.data = bytearray()
        self.lost_failure_context = False

    def append(self, chunk: bytes) -> None:
        if len(chunk) > CLASSIFIER_LIMIT:
            self.lost_failure_context = True
        self.data.extend(chunk[-CLASSIFIER_LIMIT:])
        if len(self.data) > CLASSIFIER_LIMIT:
            removed = len(self.data) - CLASSIFIER_LIMIT
            if any(header.start() < removed for header in _FAILURE_HEADER.finditer(self.data)):
                self.lost_failure_context = True
            del self.data[:removed]

    def is_maven_429(self) -> bool:
        # Every retained Gradle failure block must describe the targeted
        # dependency failure. Mixed compiler/test failures must fail directly.
        if self.lost_failure_context:
            return False
        headers = list(_FAILURE_HEADER.finditer(self.data))
        if not headers:
            return False
        for index, header in enumerate(headers):
            next_start = headers[index + 1].start() if index + 1 < len(headers) else len(self.data)
            block = bytes(self.data[header.end():next_start])
            end = _FAILURE_END.search(block)
            if end is not None:
                block = block[:end.start()]
            resolution = _RESOLUTION_FAILURE.search(block)
            if _HARD_FAILURE.search(block) is not None or resolution is None:
                return False
            if _MAVEN_429.search(block, resolution.end()) is None:
                return False
        return True


def run_android_command(command: Sequence[str]) -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("cloud-only: command execution is restricted to GitHub Actions")
    if not command:
        raise ValueError("missing command")
    argv = list(command)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        tail = _FailureTail()
        try:
            process = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
        except OSError as error:
            print(f"Could not start Android command: {type(error).__name__}", file=sys.stderr)
            return 127
        with process:
            assert process.stdout is not None
            while chunk := process.stdout.read1(READ_SIZE):
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
                tail.append(chunk)
            result = process.wait()
        if result == 0 or attempt == MAX_ATTEMPTS or not tail.is_maven_429():
            return result
        delay = BACKOFF_SECONDS[attempt - 1]
        print(
            "Maven Central returned HTTP 429 while resolving Android dependencies; "
            f"retrying command (attempt {attempt + 1}/{MAX_ATTEMPTS}) in {delay}s.",
            flush=True,
        )
        time.sleep(delay)
    raise AssertionError("unreachable retry state")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("missing command")
    raise SystemExit(run_android_command(command))


if __name__ == "__main__":
    main()
