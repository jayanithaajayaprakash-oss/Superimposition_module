"""Interactive command-line entry point for Module 2 flyover verification.

Purpose:
    Parses optional CLI flags (mock LiDAR generation, custom output folder,
    timestamped runs, skipping the repeatability epoch), prompts the user for
    the planned baseline CSV and actual LiDAR scan file (with defaults), validates
    both inputs before running, and invokes `pipeline.run()`.

Usage:
    python -m src.cli --generate-mock   # First time: synthesise input/mock_actual_lidar.csv
    python -m src.cli                   # Interactive prompts; press Enter for defaults
"""
import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

from . import config as cfg
from . import pipeline
from .mock_lidar_generator import generate
from .registration_engine import EXTENSIONS, read_points
from .schema_loader import load

# Default input paths shown when the user presses Enter at each prompt
DEFAULT_PLANNED = cfg.ROOT / "input" / "planned_3dvertices.csv"
DEFAULT_ACTUAL = cfg.ROOT / "input" / "mock_actual_lidar.csv"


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


def ask(label, default, check, attempts=3):
    """Prompt the user up to `attempts` times for a valid non-empty file path."""
    for _ in range(attempts):
        # Strip surrounding quotes so dragged-and-dropped terminal paths work cleanly
        text = input(f"{label}\n  [Enter = {default}]\n> ").strip().strip("'\"")
        path = Path(text).expanduser() if text else default
        try:
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"File is missing or empty: {path}")
            check(path)
            return path
        except (ValueError, FileNotFoundError, ImportError) as error:
            print(f"  Invalid: {error}")
    sys.exit("No valid file given")


def main(argv=None):
    """Parse CLI arguments, optionally generate mock LiDAR, prompt for inputs, and run."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--generate-mock", action="store_true", help="create the mock LiDAR file first")
    ap.add_argument("--baseline", type=Path, default=DEFAULT_PLANNED, help="planned file used by --generate-mock")
    ap.add_argument("--output", type=Path, default=cfg.ROOT / "output", help="directory for generated outputs")
    ap.add_argument("--timestamped", action="store_true", help="write into a timestamped subfolder")
    ap.add_argument("--no-repeat", action="store_true", help="skip the repeatability epoch (about 2x faster)")
    args = ap.parse_args(argv)
    logging.basicConfig(format="WARNING: %(message)s", level=logging.WARNING)

    if args.generate_mock:
        elements, supports, _ = load(args.baseline)
        generate(elements, supports, DEFAULT_ACTUAL)
        print(f"Mock LiDAR written to {DEFAULT_ACTUAL}")

    planned = ask("1/2  Planned data file (3dvertices.csv from Module 1)", DEFAULT_PLANNED, check_planned)
    actual = ask("2/2  Actual LiDAR data file (.csv / .ply / .las)", DEFAULT_ACTUAL, check_actual)

    # Point cfg.OUT to either the requested folder or a YYYYMMDD_HHMMSS run subfolder
    cfg.OUT = args.output / dt.datetime.now().strftime("%Y%m%d_%H%M%S") if args.timestamped else args.output
    pipeline.run(planned, actual, repeat=not args.no_repeat)
    print(f"\nOutputs: {cfg.OUT}")


if __name__ == "__main__":
    main()
