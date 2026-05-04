from __future__ import annotations

from pathlib import Path
import argparse

import pandas as pd

from src.trading.history_importer import NSEHistoryImporter


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--manifest", required=False, default="import_manifest.csv")
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    importer = NSEHistoryImporter()
    results = importer.import_directory(input_dir, output_dir, storage_format=args.storage_format)
    manifest_path = output_dir / "manifests" / args.manifest
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([result.__dict__ for result in results]).to_csv(manifest_path, index=False)
    for result in results:
        rendered_outputs = ", ".join(Path(path).name for path in result.output_paths)
        print(f"normalized {Path(result.source_path).name} -> {rendered_outputs} ({result.rows} rows)")
    print(f"manifest {manifest_path}")


if __name__ == "__main__":
    main()
