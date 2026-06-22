"""Export assignment-ready query/count files from raw datasets."""

from __future__ import annotations

import argparse

from dataset_analysis import (
    analyze_aol,
    analyze_orcas,
    comparison_summary,
    export_assignment_tsv,
    export_orcas_queries_only,
    profile_to_dict,
    write_json_report,
)
from paths import (
    AOL_COUNTS_PATH,
    AOL_PATH,
    AOL_TOP_100K_PATH,
    COMPARISON_SUMMARY_PATH,
    ORCAS_PATH,
    ORCAS_UNIFORM_COUNTS_PATH,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--orcas-limit",
        type=int,
        default=100_000,
        help="Max ORCAS rows to export with uniform count=1 (full set is 10.4M).",
    )
    args = parser.parse_args()

    print("Analyzing ORCAS...")
    orcas_profile = analyze_orcas(ORCAS_PATH)
    print("Analyzing AOL...")
    aol_profile, aol_counts = analyze_aol(AOL_PATH)

    print("Exporting AOL query counts (full)...")
    aol_full = export_assignment_tsv(AOL_COUNTS_PATH, aol_counts)
    print(f"  wrote {aol_full:,} rows")

    print("Exporting AOL top 100k...")
    aol_top = export_assignment_tsv(AOL_TOP_100K_PATH, aol_counts, limit=100_000)
    print(f"  wrote {aol_top:,} rows")

    print(f"Exporting ORCAS uniform counts (limit={args.orcas_limit:,})...")
    orcas_rows = export_orcas_queries_only(
        ORCAS_UNIFORM_COUNTS_PATH, ORCAS_PATH, limit=args.orcas_limit
    )
    print(f"  wrote {orcas_rows:,} rows")

    summary = comparison_summary(orcas_profile, aol_profile)
    summary["profiles"] = {
        "orcas": profile_to_dict(orcas_profile),
        "aol": profile_to_dict(aol_profile),
    }
    summary["export_counts"] = {
        "aol_query_counts": aol_full,
        "aol_top_100k_query_counts": aol_top,
        "orcas_uniform_query_counts": orcas_rows,
    }

    write_json_report(COMPARISON_SUMMARY_PATH, summary)
    print(f"Wrote summary to {COMPARISON_SUMMARY_PATH}")


if __name__ == "__main__":
    main()
