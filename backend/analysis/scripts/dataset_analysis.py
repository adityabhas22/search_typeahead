"""Streaming analysis helpers for ORCAS and AOL typeahead datasets."""

from __future__ import annotations

import csv
import json
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator


ASSIGNMENT_COLUMNS = ("query", "count")


@dataclass
class CleanlinessReport:
    total_rows: int = 0
    empty_queries: int = 0
    whitespace_only: int = 0
    leading_space: int = 0
    trailing_space: int = 0
    non_alnum_start: int = 0
    contains_digits: int = 0
    contains_special_chars: int = 0
    non_ascii: int = 0
    replacement_char: int = 0
    duplicate_query_rows: int = 0
    unique_queries: int = 0
    malformed_rows: int = 0


@dataclass
class DistributionReport:
    min_length: int = 0
    max_length: int = 0
    mean_length: float = 0.0
    median_length: float = 0.0
    p25_length: float = 0.0
    p75_length: float = 0.0
    p90_length: float = 0.0
    p99_length: float = 0.0
    mean_words: float = 0.0
    median_words: float = 0.0
    length_buckets: dict[str, int] = field(default_factory=dict)
    word_buckets: dict[str, int] = field(default_factory=dict)
    top_first_tokens: list[tuple[str, int]] = field(default_factory=list)
    prefix_fanout_1: int = 0
    prefix_fanout_2: int = 0
    prefix_fanout_3: int = 0
    top_prefixes_3: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class DatasetProfile:
    name: str
    source_path: str
    schema: str
    file_size_mb: float
    total_rows: int
    has_native_counts: bool
    count_column_meaning: str
    cleanliness: CleanlinessReport
    distribution: DistributionReport
    top_queries: list[tuple[str, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def percentile(values: list[int | float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(int(len(ordered) * p / 100), len(ordered) - 1)
    return float(ordered[idx])


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().lower())


SPECIAL_CHAR_PATTERN = re.compile(r"[^a-zA-Z0-9\s.\-']")


def assess_query(query: str, cleanliness: CleanlinessReport) -> None:
    if not query:
        cleanliness.empty_queries += 1
        return
    if not query.strip():
        cleanliness.whitespace_only += 1
        return
    if query.startswith(" "):
        cleanliness.leading_space += 1
    if query.endswith(" "):
        cleanliness.trailing_space += 1
    if query and not query[0].isalnum():
        cleanliness.non_alnum_start += 1
    if re.search(r"\d", query):
        cleanliness.contains_digits += 1
    if SPECIAL_CHAR_PATTERN.search(query):
        cleanliness.contains_special_chars += 1
    if not query.isascii():
        cleanliness.non_ascii += 1
    if "�" in query:
        cleanliness.replacement_char += 1


def build_distribution(
    lengths: list[int],
    word_counts: list[int],
    prefix_1: Counter[str],
    prefix_2: Counter[str],
    prefix_3: Counter[str],
    first_tokens: Counter[str],
) -> DistributionReport:
    length_buckets = Counter()
    for length in lengths:
        if length <= 5:
            length_buckets["1-5"] += 1
        elif length <= 10:
            length_buckets["6-10"] += 1
        elif length <= 20:
            length_buckets["11-20"] += 1
        elif length <= 50:
            length_buckets["21-50"] += 1
        else:
            length_buckets["51+"] += 1

    word_buckets = Counter()
    for words in word_counts:
        if words == 1:
            word_buckets["1 word"] += 1
        elif words == 2:
            word_buckets["2 words"] += 1
        elif words <= 4:
            word_buckets["3-4 words"] += 1
        else:
            word_buckets["5+ words"] += 1

    return DistributionReport(
        min_length=min(lengths) if lengths else 0,
        max_length=max(lengths) if lengths else 0,
        mean_length=statistics.mean(lengths) if lengths else 0.0,
        median_length=statistics.median(lengths) if lengths else 0.0,
        p25_length=percentile(lengths, 25),
        p75_length=percentile(lengths, 75),
        p90_length=percentile(lengths, 90),
        p99_length=percentile(lengths, 99),
        mean_words=statistics.mean(word_counts) if word_counts else 0.0,
        median_words=statistics.median(word_counts) if word_counts else 0.0,
        length_buckets=dict(length_buckets),
        word_buckets=dict(word_buckets),
        top_first_tokens=first_tokens.most_common(20),
        prefix_fanout_1=len(prefix_1),
        prefix_fanout_2=len(prefix_2),
        prefix_fanout_3=len(prefix_3),
        top_prefixes_3=prefix_3.most_common(10),
    )


def iter_orcas_rows(path: Path) -> Iterator[tuple[int, str]]:
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.rstrip("\n\r")
            if not line:
                continue
            parts = line.split("\t", 1)
            if len(parts) != 2:
                continue
            qid_str, query = parts
            try:
                qid = int(qid_str)
            except ValueError:
                continue
            yield qid, query.strip()


def analyze_orcas(path: Path, top_k: int = 20) -> DatasetProfile:
    cleanliness = CleanlinessReport()
    lengths: list[int] = []
    word_counts: list[int] = []
    prefix_1: Counter[str] = Counter()
    prefix_2: Counter[str] = Counter()
    prefix_3: Counter[str] = Counter()
    first_tokens: Counter[str] = Counter()
    seen_queries: set[str] = set()
    top_queries: list[tuple[int, str]] = []

    for qid, query in iter_orcas_rows(path):
        cleanliness.total_rows += 1
        assess_query(query, cleanliness)

        if not query:
            continue

        normalized = normalize_query(query)
        if normalized in seen_queries:
            cleanliness.duplicate_query_rows += 1
        else:
            seen_queries.add(normalized)

        lengths.append(len(query))
        word_counts.append(len(query.split()))
        lowered = query.lower()
        first_tokens[(lowered.split() or [lowered])[0]] += 1
        if len(lowered) >= 1:
            prefix_1[lowered[:1]] += 1
        if len(lowered) >= 2:
            prefix_2[lowered[:2]] += 1
        if len(lowered) >= 3:
            prefix_3[lowered[:3]] += 1

        top_queries.append((qid, query))
        top_queries.sort(reverse=True)
        if len(top_queries) > top_k:
            top_queries.pop()

    cleanliness.unique_queries = len(seen_queries)
    distribution = build_distribution(
        lengths, word_counts, prefix_1, prefix_2, prefix_3, first_tokens
    )

    return DatasetProfile(
        name="ORCAS Doctrain Queries",
        source_path=str(path),
        schema="qid<TAB>query",
        file_size_mb=path.stat().st_size / (1024 * 1024),
        total_rows=cleanliness.total_rows,
        has_native_counts=False,
        count_column_meaning=(
            "Column 1 is query ID (qid), not search frequency. "
            "Use AOL counts or join ORCAS click logs for popularity."
        ),
        cleanliness=cleanliness,
        distribution=distribution,
        top_queries=[(query, qid) for qid, query in top_queries],
        notes=[
            "Microsoft MS MARCO ORCAS dataset; research use only.",
            "10.4M unique English web queries from Bing (k-anonymized, filtered).",
            "No native popularity counts in this file.",
            "Ideal for prefix vocabulary coverage; poor for count-based ranking alone.",
        ],
    )


def iter_aol_rows(path: Path) -> Iterator[dict[str, str]]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            yield row


def analyze_aol(path: Path, top_k: int = 20) -> tuple[DatasetProfile, Counter[str]]:
    cleanliness = CleanlinessReport()
    query_counts: Counter[str] = Counter()
    lengths: list[int] = []
    word_counts: list[int] = []
    prefix_1: Counter[str] = Counter()
    prefix_2: Counter[str] = Counter()
    prefix_3: Counter[str] = Counter()
    first_tokens: Counter[str] = Counter()
    click_rows = 0
    query_only_rows = 0

    for row in iter_aol_rows(path):
        cleanliness.total_rows += 1
        query = (row.get("Query") or "").strip()
        assess_query(query, cleanliness)
        if not query:
            continue

        query_counts[query] += 1
        if row.get("ClickURL"):
            click_rows += 1
        else:
            query_only_rows += 1

        lengths.append(len(query))
        word_counts.append(len(query.split()))
        lowered = query.lower()
        first_tokens[(lowered.split() or [lowered])[0]] += 1
        if len(lowered) >= 1:
            prefix_1[lowered[:1]] += 1
        if len(lowered) >= 2:
            prefix_2[lowered[:2]] += 1
        if len(lowered) >= 3:
            prefix_3[lowered[:3]] += 1

    cleanliness.unique_queries = len(query_counts)
    cleanliness.duplicate_query_rows = cleanliness.total_rows - cleanliness.unique_queries
    distribution = build_distribution(
        lengths, word_counts, prefix_1, prefix_2, prefix_3, first_tokens
    )
    top_queries = query_counts.most_common(top_k)

    profile = DatasetProfile(
        name="AOL User Click-Through Collection",
        source_path=str(path),
        schema="AnonID<TAB>Query<TAB>QueryTime<TAB>ItemRank<TAB>ClickURL",
        file_size_mb=path.stat().st_size / (1024 * 1024),
        total_rows=cleanliness.total_rows,
        has_native_counts=True,
        count_column_meaning=(
            "Counts are derived by aggregating repeated Query values across log events."
        ),
        cleanliness=cleanliness,
        distribution=distribution,
        top_queries=top_queries,
        notes=[
            "AOL 500k user session subset (Mar-May 2006); non-commercial research only.",
            f"Click-through rows: {click_rows:,}; query-only rows: {query_only_rows:,}.",
            "Queries are case-normalized and partially cleaned by AOL.",
            "Contains unfiltered adult/explicit content; handle carefully in demos.",
            "Best fit for assignment because query+count can be produced directly.",
        ],
    )
    return profile, query_counts


def export_assignment_tsv(
    output_path: Path,
    query_counts: Counter[str] | dict[str, int],
    min_count: int = 1,
    limit: int | None = None,
) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(query_counts.items(), key=lambda item: (-item[1], item[0].lower()))
    if min_count > 1:
        rows = [row for row in rows if row[1] >= min_count]
    if limit is not None:
        rows = rows[:limit]

    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(ASSIGNMENT_COLUMNS)
        for query, count in rows:
            writer.writerow([query, count])
    return len(rows)


def export_orcas_queries_only(output_path: Path, path: Path, limit: int | None = None) -> int:
    """Export ORCAS queries with count=1 for assignment-compatible loading demos."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(ASSIGNMENT_COLUMNS)
        for _, query in iter_orcas_rows(path):
            if not query:
                continue
            writer.writerow([query, 1])
            written += 1
            if limit is not None and written >= limit:
                break
    return written


def profile_to_dict(profile: DatasetProfile) -> dict:
    return asdict(profile)


def write_json_report(output_path: Path, payload: dict) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)


def comparison_summary(orcas: DatasetProfile, aol: DatasetProfile) -> dict:
    return {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "assignment_required_format": "query<TAB>count",
        "assignment_minimum_queries": 100_000,
        "datasets": {
            "orcas": {
                "unique_queries": orcas.cleanliness.unique_queries,
                "has_native_counts": orcas.has_native_counts,
                "recommended_for_assignment": False,
                "primary_use": "Large-scale prefix vocabulary and HLD scale discussion",
            },
            "aol": {
                "unique_queries": aol.cleanliness.unique_queries,
                "has_native_counts": aol.has_native_counts,
                "recommended_for_assignment": True,
                "primary_use": "Query popularity, trending, and count-sorted typeahead demo",
            },
        },
        "recommendation": (
            "Use AOL aggregated counts as the primary assignment dataset. "
            "Use ORCAS optionally for scale testing or as a secondary corpus "
            "without meaningful popularity ranking unless click data is joined."
        ),
        "processed_outputs": {
            "aol_query_counts": "backend/analysis/processed/aol_query_counts.tsv",
            "aol_top_100k": "backend/analysis/processed/aol_top_100k_query_counts.tsv",
            "orcas_uniform_counts": "backend/analysis/processed/orcas_uniform_query_counts.tsv",
            "comparison_json": "backend/analysis/processed/dataset_comparison_summary.json",
        },
    }
