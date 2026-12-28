"""Interactive command-line entry point for flyover planned-vs-actual verification.

Purpose:
    Prompts the user for the planned baseline CSV and actual LiDAR scan file,
    validates both inputs before running, and invokes `pipeline.run()`.

Usage:
    python -m src.cli
"""
import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

from . import config as cfg
from . import pipeline
from .registration_engine import EXTENSIONS, read_points
from .schema_loader import load


def check_planned(path):
    """Validate that `path` is a `.csv` and passes full baseline schema loading."""
    if path.suffix.lower() != ".csv":
        raise ValueError("Planned file must be a .csv")
    load(path)  # Verifies existence, required columns, coordinates, and unique IDs


def check_actual(path):
    """Validate that `path` uses a supported extension and contains at least one point."""
    if path.suffix.lower() not in EXTENSIONS:
        raise ValueError(f"Actual file must be one of {', '.join(EXTENSIONS)}")
    if not len(read_points(path)[0]):
        raise ValueError("Actual file contains no points")


def ask(label, check, attempts=3):
    """Prompt the user up to `attempts` times for a valid non-empty file path."""
    for _ in range(attempts):
        # Strip surrounding quotes so dragged-and-dropped terminal paths work cleanly
        text = input(f"{label}\n> ").strip().strip("'\"")
        if not text:
            print("  Invalid: Please enter a file path.")
            continue
        path = Path(text).expanduser()
        try:
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"File is missing or empty: {path}")
            check(path)
            return path
        except (ValueError, FileNotFoundError, ImportError) as error:
            print(f"  Invalid: {error}")
    sys.exit("No valid file given")


def main(argv=None):
    """Parse CLI arguments, prompt for planned and actual input files, and run."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=cfg.ROOT / "output", help="directory for generated outputs")
    ap.add_argument("--timestamped", action="store_true", help="write into a timestamped subfolder")
    args = ap.parse_args(argv)
    logging.basicConfig(format="WARNING: %(message)s", level=logging.WARNING)

    planned = ask("1/2  Planned data file (.csv)", check_planned)
    actual = ask("2/2  Actual LiDAR data file (.csv / .ply / .las / .laz)", check_actual)

    # Point cfg.OUT to either the requested folder or a YYYYMMDD_HHMMSS run subfolder
    cfg.OUT = args.output / dt.datetime.now().strftime("%Y%m%d_%H%M%S") if args.timestamped else args.output
    pipeline.run(planned, actual)
    print(f"\nOutputs: {cfg.OUT}")


if __name__ == "__main__":
    main()
