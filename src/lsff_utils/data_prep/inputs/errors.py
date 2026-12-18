"""The error raised when the YAML inputs have problems, and the collector of problems."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import TracebackType


@dataclasses.dataclass(frozen=True)
class Problem:
    """One problem in the inputs, with the file and line it is at."""

    path: str
    """The file, relative to the inputs directory, such as `nigeria/wheat.yaml`."""
    line: int
    """The 1-based line in that file."""
    message: str
    """What is wrong and how to fix it."""

    def __str__(self) -> str:
        """The problem as `<path>:<line>: <message>`."""
        return f"{self.path}:{self.line}: {self.message}"


class InputError(ValueError):
    """Every problem found in the inputs, one per line of the message."""

    def __init__(self, problems: list[Problem]) -> None:
        """Keep the problems and join them into the error message."""
        self.problems = list(problems)
        super().__init__("\n".join(str(problem) for problem in self.problems))


class ProblemCollector:
    """Collects the problems of one stage, and raises them together at the end.

    Use it as a context manager around a stage. Pass it to each function that checks the
    inputs. A function adds its problems and goes on, so that one run reports every
    problem. When the block ends, it raises one InputError if any problem was added:

        with ProblemCollector() as problems:
            for need in needs:
                _resolve_need(need, problems)

    The error holds each distinct problem once, in the order it was first added. Two
    problems are the same if their path, line and message are equal. For example, a
    problem in a CSV file that several data needs of a group use is added once for each
    data need, and reported once.
    """

    def __init__(self) -> None:
        """Start with no problems."""
        self.problems: list[Problem] = []

    @property
    def count(self) -> int:
        """The number of problems added so far, where a repeated problem counts each time.

        A function can compare the count before and after a step to learn whether the
        step added a problem.
        """
        return len(self.problems)

    def add(self, path: str, line: int, message: str) -> None:
        """Add one problem at a line of a file."""
        self.problems.append(Problem(path, line, message))

    def __enter__(self) -> ProblemCollector:
        """Return the collector for the block."""
        return self

    def __exit__(
        self,
        error_type: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Raise one InputError with every distinct problem, in the order first added.

        Do not raise if another error ended the block.
        """
        if error_type is None and self.problems:
            # A dict keeps the first of each equal problem, in the order added
            raise InputError(list(dict.fromkeys(self.problems)))
