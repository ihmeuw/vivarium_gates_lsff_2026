"""The error raised when the YAML inputs have problems."""

import dataclasses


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
