"""Stage files on the same volume so interrupted saves keep the old data."""
from contextlib import contextmanager
from pathlib import Path
import tempfile


@contextmanager
def staged_file(destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, prefix=f".{destination.stem}-",
        suffix=destination.suffix, delete=False,
    ) as output:
        temp = Path(output.name)
    try:
        yield temp
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
