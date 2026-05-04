from __future__ import annotations

from datetime import datetime
from pathlib import Path
import argparse

from src.trading.nse_reference import NSEReferenceDataClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    client = NSEReferenceDataClient()
    files = client.save_reference_bundle(Path(args.output_dir))
    for item in files:
        print(f"saved {item.output_path} <- {item.source_url}")


if __name__ == "__main__":
    main()
