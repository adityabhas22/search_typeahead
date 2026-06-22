"""Deep distribution analysis for the full ORCAS query corpus."""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from dataset_analysis import iter_orcas_rows, percentile, write_json_report

INTENT_PATTERNS = (
    "how to",
    "what is",
    "what are",
    "where is",
    "why is",
    "how do",
    "how many",
    "near me",
    " vs ",
    "best ",
    "free ",
    "download",
    "weather",
    "recipe",
    "price",
)

TRACKED_FIRST_WORDS = ("how", "what", "the", "best", "where", "why", "when", "can", "do", "is")


@dataclass
class PrefixLevelStats:
    unique_prefixes: int
    avg_queries_per_prefix: float
    max_queries_per_prefix: int
    max_prefix: str
    top_prefixes: list[tuple[str, int]] = field(default_factory=list)
    p50_queries_per_prefix: float = 0.0
    p90_queries_per_prefix: float = 0.0
    prefixes_with_over_1000_queries: int = 0
    prefixes_with_over_10000_queries: int = 0


@dataclass
class ORCASDistributionReport:
    total_queries: int
    unique_queries: int
    file_size_mb: float
    length_stats: dict[str, float]
    word_stats: dict[str, float]
    length_buckets: dict[str, int]
    word_buckets: dict[str, int]
    start_type_counts: dict[str, int]
    first_char_counts: dict[str, int]
    first_letter_counts: dict[str, int]
    top_first_tokens: list[tuple[str, int]]
    prefix_levels: dict[str, PrefixLevelStats]
    intent_pattern_counts: dict[str, int]
    second_token_after: dict[str, list[tuple[str, int]]]
    diversity_metrics: dict[str, float]
    concentration_metrics: dict[str, float]
    typeahead_insights: list[str]
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


def shannon_entropy(counter: Counter[str], total: int) -> float:
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        if count <= 0:
            continue
        p = count / total
        entropy -= p * math.log2(p)
    return entropy


def gini_coefficient(counter: Counter[str]) -> float:
    values = sorted(counter.values())
    n = len(values)
    if n == 0:
        return 0.0
    cumulative = 0.0
    sum_values = sum(values)
    if sum_values == 0:
        return 0.0
    for i, value in enumerate(values, start=1):
        cumulative += i * value
    return (2 * cumulative) / (n * sum_values) - (n + 1) / n


def top_share(counter: Counter[str], total: int, top_n: int) -> float:
    if total <= 0:
        return 0.0
    return sum(count for _, count in counter.most_common(top_n)) / total


def prefix_level_stats(prefix_counter: Counter[str], total: int, top_k: int = 15) -> PrefixLevelStats:
    counts = list(prefix_counter.values())
    per_prefix = sorted(counts)
    return PrefixLevelStats(
        unique_prefixes=len(prefix_counter),
        avg_queries_per_prefix=total / max(len(prefix_counter), 1),
        max_queries_per_prefix=max(counts) if counts else 0,
        max_prefix=prefix_counter.most_common(1)[0][0] if prefix_counter else "",
        top_prefixes=prefix_counter.most_common(top_k),
        p50_queries_per_prefix=percentile(per_prefix, 50) if per_prefix else 0.0,
        p90_queries_per_prefix=percentile(per_prefix, 90) if per_prefix else 0.0,
        prefixes_with_over_1000_queries=sum(1 for value in counts if value > 1000),
        prefixes_with_over_10000_queries=sum(1 for value in counts if value > 10000),
    )


def classify_start_char(char: str) -> str:
    if char.isalpha():
        return "letter"
    if char.isdigit():
        return "digit"
    return "other"


def analyze_orcas_distribution(path: Path) -> ORCASDistributionReport:
    lengths: list[int] = []
    word_counts: list[int] = []
    first_char = Counter[str]()
    first_letter = Counter[str]()
    first_token = Counter[str]()
    start_type = Counter[str]()
    prefix_counters: dict[int, Counter[str]] = {n: Counter() for n in range(1, 6)}
    intent_patterns = Counter[str]()
    second_token_after: dict[str, Counter[str]] = defaultdict(Counter)
    seen_queries: set[str] = set()
    unique_queries = 0

    for _, query in iter_orcas_rows(path):
        if not query:
            continue

        lowered = query.lower()
        normalized = re.sub(r"\s+", " ", lowered).strip()
        if normalized not in seen_queries:
            seen_queries.add(normalized)
            unique_queries += 1

        lengths.append(len(query))
        tokens = lowered.split()
        word_counts.append(len(tokens))

        first = lowered[0]
        first_char[first] += 1
        start_type[classify_start_char(first)] += 1
        if first.isalpha():
            first_letter[first] += 1

        token = tokens[0] if tokens else lowered
        first_token[token] += 1
        if token in TRACKED_FIRST_WORDS and len(tokens) > 1:
            second_token_after[token][tokens[1]] += 1

        for prefix_len in range(1, 6):
            if len(lowered) >= prefix_len:
                prefix_counters[prefix_len][lowered[:prefix_len]] += 1

        for pattern in INTENT_PATTERNS:
            if pattern in lowered:
                intent_patterns[pattern] += 1

    total = len(lengths)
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

    prefix_levels = {
        str(prefix_len): prefix_level_stats(prefix_counters[prefix_len], total)
        for prefix_len in range(1, 6)
    }

    diversity = {
        "first_char_entropy_bits": shannon_entropy(first_char, total),
        "first_letter_entropy_bits": shannon_entropy(first_letter, sum(first_letter.values())),
        "first_token_entropy_bits": shannon_entropy(first_token, total),
        "first_letter_gini": gini_coefficient(first_letter),
        "first_token_gini": gini_coefficient(first_token),
        "unique_first_chars": len(first_char),
        "unique_first_letters": len(first_letter),
        "unique_first_tokens": len(first_token),
    }

    concentration = {
        "top1_letter_share": top_share(first_letter, sum(first_letter.values()), 1),
        "top5_letter_share": top_share(first_letter, sum(first_letter.values()), 5),
        "top10_letter_share": top_share(first_letter, sum(first_letter.values()), 10),
        "top1_token_share": top_share(first_token, total, 1),
        "top5_token_share": top_share(first_token, total, 5),
        "top10_token_share": top_share(first_token, total, 10),
        "top20_token_share": top_share(first_token, total, 20),
    }

    insights = build_typeahead_insights(
        total=total,
        prefix_levels=prefix_levels,
        diversity=diversity,
        concentration=concentration,
        intent_patterns=intent_patterns,
        start_type=start_type,
    )

    return ORCASDistributionReport(
        total_queries=total,
        unique_queries=unique_queries,
        file_size_mb=path.stat().st_size / (1024 * 1024),
        length_stats={
            "min": float(min(lengths)),
            "max": float(max(lengths)),
            "mean": statistics.mean(lengths),
            "median": float(statistics.median(lengths)),
            "p25": percentile(lengths, 25),
            "p75": percentile(lengths, 75),
            "p90": percentile(lengths, 90),
            "p99": percentile(lengths, 99),
        },
        word_stats={
            "mean": statistics.mean(word_counts),
            "median": float(statistics.median(word_counts)),
            "p90": percentile(word_counts, 90),
        },
        length_buckets=dict(length_buckets),
        word_buckets=dict(word_buckets),
        start_type_counts=dict(start_type),
        first_char_counts=dict(first_char),
        first_letter_counts=dict(first_letter),
        top_first_tokens=first_token.most_common(50),
        prefix_levels=prefix_levels,
        intent_pattern_counts=dict(intent_patterns),
        second_token_after={
            word: counter.most_common(20) for word, counter in second_token_after.items()
        },
        diversity_metrics=diversity,
        concentration_metrics=concentration,
        typeahead_insights=insights,
    )


def build_typeahead_insights(
    total: int,
    prefix_levels: dict[str, PrefixLevelStats],
    diversity: dict[str, float],
    concentration: dict[str, float],
    intent_patterns: Counter[str],
    start_type: Counter[str],
) -> list[str]:
    p3 = prefix_levels["3"]
    letter_pct = 100 * start_type.get("letter", 0) / max(total, 1)
    how_what_pct = 100 * (
        intent_patterns.get("how to", 0)
        + intent_patterns.get("what is", 0)
        + intent_patterns.get("what are", 0)
    ) / max(total, 1)

    return [
        f"{letter_pct:.1f}% of queries start with a letter — strong fit for alphabetic prefix matching.",
        (
            f"Starting-letter entropy is {diversity['first_letter_entropy_bits']:.2f} bits "
            f"(max ~4.7 for 26 letters) — {'healthy spread' if diversity['first_letter_entropy_bits'] > 3.5 else 'moderate spread'}."
        ),
        (
            f"Top 5 starting letters cover {100 * concentration['top5_letter_share']:.1f}% of queries; "
            f"top 10 first words cover {100 * concentration['top10_token_share']:.1f}%."
        ),
        (
            f"At 3 typed characters, '{p3.max_prefix}' alone matches {p3.max_queries_per_prefix:,} queries "
            f"({100 * p3.max_queries_per_prefix / total:.1f}% of corpus) — ranking top-10 is essential."
        ),
        (
            f"Question-style intents (how to / what is / what are) appear in ~{how_what_pct:.1f}% of queries — "
            "natural language prefixes like 'how' and 'what' are high-traffic typeahead paths."
        ),
        (
            f"{p3.prefixes_with_over_1000_queries:,} three-character prefixes each match >1,000 queries — "
            "cache keys at prefix length 3 will be hot but manageable with consistent hashing."
        ),
        "No native popularity counts in this file: use uniform counts initially, then increment via POST /search during demo.",
    ]


def report_to_dict(report: ORCASDistributionReport) -> dict:
    payload = asdict(report)
    payload["prefix_levels"] = {
        key: asdict(value) for key, value in report.prefix_levels.items()
    }
    return payload


def save_orcas_distribution_report(report: ORCASDistributionReport, output_path: Path) -> None:
    write_json_report(output_path, report_to_dict(report))


def load_orcas_distribution_report(path: Path) -> ORCASDistributionReport:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    prefix_levels = {
        key: PrefixLevelStats(**value) for key, value in payload["prefix_levels"].items()
    }
    payload["prefix_levels"] = prefix_levels
    return ORCASDistributionReport(**payload)
