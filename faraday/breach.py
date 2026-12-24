"""
Offline check against a list of leaked passwords the user has downloaded.

The list is the SHA-1 edition of Pwned Passwords from Have I Been Pwned: one
``<40 hex digits>:<times seen>`` per line, sorted by hash. It is tens of
gigabytes, so it is searched where it lies: about 35 short reads per password,
no index and nothing loaded into memory. SHA-1 is only how the list names
passwords; it protects nothing here. Nothing in this module uses the network.

A list that is unsorted, cut short or of another kind would quietly report
leaked passwords as fine. So it is sampled before it is used, and every "not
in the list" is proven on the spot: the lines around the place must be in order
and closer together than a missing piece would leave them.
"""

import bisect
import hashlib
import os
import re
import secrets
from typing import Callable, Dict, Iterable, Optional, Tuple

_LINE = re.compile(rb"([0-9A-Fa-f]{40}):(\d{1,15})\r?\n?")
_BLOCK = 128      # longer than any line
_SAMPLES = 200    # lines looked at, spread over the file, before it is trusted
_COMPLETE = 5     # a whole list starts with this many zeros and ends with this many Fs
_AROUND = 8192    # bytes read on both sides of where a password would be: about 180 lines, well over _GAP
_GAP = 50         # times the average distance between two hashes; chance alone does it once in 10^20 lookups
SMALLEST = 10 ** 10  # bytes; the first public edition was larger, and it only grows


class BreachFileError(ValueError):
    """The chosen file cannot be used; the message says why and is shown as it is."""


class Cancelled(Exception):
    pass


class BreachFile:
    """A sorted list of SHA-1 hashes on disk. Use it in a ``with`` block."""

    def __init__(self, path: str):
        self._file = open(path, "rb", buffering=0)
        try:
            self._size = os.fstat(self._file.fileno()).st_size
            self._check()
        except BaseException:
            self._file.close()
            raise

    def __enter__(self) -> "BreachFile":
        return self

    def __exit__(self, *_exc) -> None:
        self._file.close()

    def _line_from(self, position: int) -> Optional[Tuple[int, int, bytes, int]]:
        """(start, end, hash, count) of the first line that starts at or after ``position``."""
        start = position
        if position:
            self._file.seek(position - 1)
            block = self._file.read(_BLOCK)
            newline = block.find(b"\n")
            if newline < 0:
                if position - 1 + len(block) < self._size:
                    raise BreachFileError(NOT_A_LIST)
                return None
            start = position + newline
        if start >= self._size:
            return None
        self._file.seek(start)
        block = self._file.read(_BLOCK)
        end = block.find(b"\n") + 1 or len(block)
        match = _LINE.fullmatch(block[:end])
        if not match:
            raise BreachFileError(NOT_A_LIST)
        return start, start + end, match[1].upper(), int(match[2])

    def _check(self) -> None:
        first = self._line_from(0)
        if first is None:
            raise BreachFileError("That file is empty.")
        last, step = first, max(1, self._size // _SAMPLES)
        for position in [*range(step, self._size, step), max(0, self._size - _BLOCK // 2)]:
            line = self._line_from(position)
            if line is None:
                continue
            if line[0] > last[0] and line[2] <= last[2] or line[0] < last[0] and line[2] >= last[2]:
                raise BreachFileError(NOT_SORTED)
            last = max(last, line)
        while (line := self._line_from(last[1])) is not None:
            last = line
        if not first[2].startswith(b"0" * _COMPLETE) or not last[2].startswith(b"F" * _COMPLETE):
            raise BreachFileError(NOT_COMPLETE)
        if self._size < SMALLEST:
            raise BreachFileError(NOT_COMPLETE)

    def count(self, password: str) -> int:
        """How many times ``password`` was seen in leaks, 0 if it is not in the list."""
        wanted = hashlib.sha1(password.encode("utf-8", "surrogatepass"), usedforsecurity=False).hexdigest()
        wanted = wanted.upper().encode("ascii")
        low, high = 0, self._size
        while low < high:
            middle = (low + high) // 2
            line = self._line_from(middle)
            if line is None or line[0] >= high:
                high = middle
            elif line[2] == wanted:
                return max(1, line[3])
            elif line[2] < wanted:
                low = line[1]
            else:
                high = middle
        self._prove_missing(wanted, low)
        return 0

    def _prove_missing(self, wanted: bytes, position: int) -> None:
        """Raise unless the lines around ``position`` show that ``wanted`` is really not in the list."""
        start, end = max(0, position - _AROUND), min(self._size, position + _AROUND)
        self._file.seek(start)
        block = b""
        while len(block) < end - start and (more := self._file.read(end - start - len(block))):
            block += more
        lines = block.splitlines(keepends=True)
        if start:
            del lines[0]  # most likely only the end of a line
        if end < self._size:
            del lines[-1]
        found = [_LINE.fullmatch(line) for line in lines]
        if not found or None in found:
            raise BreachFileError(NOT_A_LIST)
        hashes = [match[1].upper() for match in found]
        after = bisect.bisect(hashes, wanted)
        if (any(a >= b for a, b in zip(hashes, hashes[1:])) or wanted in hashes
                or after == 0 and start or after == len(hashes) and end < self._size):
            raise BreachFileError(NOT_SORTED)
        below = int(hashes[after - 1], 16) if after else 0
        above = int(hashes[after], 16) if after < len(hashes) else 1 << 160
        in_file = self._size * len(lines) // sum(map(len, lines))
        if (above - below) * in_file > _GAP << 160:
            raise BreachFileError(NOT_COMPLETE)


NOT_A_LIST = ("That is not the leaked-password list Faraday can read. It needs the SHA-1 edition from "
              "Have I Been Pwned, unpacked, as one text file.")
NOT_SORTED = "That list is not sorted by hash. Faraday needs the edition that is ordered by hash."
NOT_COMPLETE = "That list is not complete, so a leaked password could be missed. Download it again."


class Result:
    """Which passwords were checked and which were found, as digests under a key that is never stored."""

    def __init__(self):
        self._key = secrets.token_bytes(32)
        self._seen: Dict[bytes, int] = {}

    def _digest(self, password: str) -> bytes:
        return hashlib.blake2b(password.encode("utf-8", "surrogatepass"), key=self._key).digest()

    def add(self, password: str, count: int) -> None:
        self._seen[self._digest(password)] = count

    def count(self, password: str) -> Optional[int]:
        """Times seen in leaks, or None if this password was not part of the check."""
        return self._seen.get(self._digest(password))


def passwords_of(entries: Iterable) -> set:
    return {e.password for e in entries if e.get_entry_type() in ("credential", "wifi") and e.password}


def check(path: str, passwords: Iterable[str], cancelled: Callable[[], bool] = lambda: False) -> Result:
    """Look every password up in the list at ``path``. Raises BreachFileError, OSError or Cancelled."""
    result = Result()
    with BreachFile(path) as leaked:
        for password in passwords:
            if cancelled():
                raise Cancelled()
            result.add(password, leaked.count(password))
    return result
