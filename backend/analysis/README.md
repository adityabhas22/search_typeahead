# Dataset Analysis

All dataset exploration, notebooks, raw sources, and processed exports live here.

## Layout

```
analysis/
├── raw/                  # Source datasets (ORCAS, AOL)
├── processed/            # Exported query<TAB>count files and JSON reports
├── scripts/              # Streaming analysis and export utilities
├── notebooks/            # Jupyter notebooks
└── docs/                 # Assignment reference
```

## Setup

From the `backend/` directory:

```bash
uv sync
uv run python -m ipykernel install --user --name search-typeahead --display-name "Python 3 (search-typeahead)"
```

## Notebooks

```bash
cd backend
uv run jupyter notebook analysis/notebooks/dataset_comparison.ipynb
uv run jupyter notebook analysis/notebooks/orcas_distribution_analysis.ipynb
```

## Export processed files

```bash
cd backend
uv run python analysis/scripts/export_processed.py
```

## Recommended ingestion file

`processed/aol_top_100k_query_counts.tsv` — real counts, fast for local demos.

For ORCAS-only work, use `raw/ORCAS Doctrain Queries.tsv` (no native counts; initialize with `count=1`).
