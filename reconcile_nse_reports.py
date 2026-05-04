from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.reconciliation import reconcile_reports


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--report-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    result = reconcile_reports(
        data_dir=Path(args.data_dir),
        report_dir=Path(args.report_dir),
        output_dir=Path(args.output_dir),
    )
    print(
        f"saved reconciliation summary_rows={result.summary_rows} "
        f"detail_rows={result.detail_rows} under {Path(args.output_dir)}"
    )


if __name__ == "__main__":
    main()
