"""Shared paths for dataset analysis under backend/analysis/."""

from __future__ import annotations

from pathlib import Path

ANALYSIS_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ANALYSIS_ROOT / "scripts"
RAW_DIR = ANALYSIS_ROOT / "raw"
PROCESSED_DIR = ANALYSIS_ROOT / "processed"
NOTEBOOKS_DIR = ANALYSIS_ROOT / "notebooks"
DOCS_DIR = ANALYSIS_ROOT / "docs"

ORCAS_PATH = RAW_DIR / "ORCAS Doctrain Queries.tsv"
AOL_PATH = RAW_DIR / "AOL-user-ct-collection" / "user-ct-test-collection-01.txt"

ORCAS_REPORT_DIR = PROCESSED_DIR / "orcas"
ORCAS_REPORT_PATH = ORCAS_REPORT_DIR / "orcas_distribution_report.json"
COMPARISON_SUMMARY_PATH = PROCESSED_DIR / "dataset_comparison_summary.json"

AOL_COUNTS_PATH = PROCESSED_DIR / "aol_query_counts.tsv"
AOL_TOP_100K_PATH = PROCESSED_DIR / "aol_top_100k_query_counts.tsv"
ORCAS_UNIFORM_COUNTS_PATH = PROCESSED_DIR / "orcas_uniform_query_counts.tsv"


def find_analysis_root(start: Path | None = None) -> Path:
    start = start or Path.cwd()
    for candidate in (start, *start.parents):
        if (candidate / "scripts" / "dataset_analysis.py").exists():
            return candidate
    raise FileNotFoundError(
        "Could not locate backend/analysis. Run notebooks from backend/analysis/notebooks "
        "or set the working directory to backend/analysis."
    )
