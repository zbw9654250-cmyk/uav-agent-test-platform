"""Dependency-free BM25 tokenizer, index builder and scorer."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence


STOPWORDS = {
    "你", "我", "他", "她", "它", "是", "谁", "什么", "如何", "请", "的", "了", "吗", "和", "与", "及",
    "怎么", "为什么", "你是", "是谁", "你是谁",
}
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")


def tokens(text: str) -> list[str]:
    """Tokenize English identifiers and Chinese words/n-grams.

    Chinese text is kept as contiguous runs and also expanded to 2/3-grams so
    domain phrases remain searchable without requiring a third-party segmenter.
    ASCII identifiers such as ``g3_ground_multilevel_v1`` remain intact.
    """
    result: list[str] = []
    for match in TOKEN_RE.finditer(text.lower()):
        piece = match.group(0)
        if piece.isascii():
            if piece not in STOPWORDS:
                result.append(piece)
            continue
        if piece not in STOPWORDS:
            result.append(piece)
        for width in (2, 3):
            if len(piece) >= width:
                result.extend(
                    piece[offset:offset + width]
                    for offset in range(len(piece) - width + 1)
                    if piece[offset:offset + width] not in STOPWORDS
                )
    return result


def build_index_payload(rows: Sequence[Mapping[str, Any]], k1: float = 1.2,
                        b: float = 0.75) -> dict[str, Any]:
    """Build a deterministic BM25 index payload from chunk records."""
    chunk_ids: list[str] = []
    doc_lengths: list[int] = []
    term_frequencies: list[dict[str, int]] = []
    document_frequency: Counter[str] = Counter()
    inverted: dict[str, list[int]] = defaultdict(list)

    for index, row in enumerate(rows):
        chunk_ids.append(str(row["chunk_id"]))
        terms = Counter(tokens(str(row.get("text", "")) + " " + str(row.get("section", ""))))
        frequencies = dict(sorted(terms.items()))
        term_frequencies.append(frequencies)
        doc_lengths.append(sum(frequencies.values()))
        for term in frequencies:
            document_frequency[term] += 1
            inverted[term].append(index)

    average_length = sum(doc_lengths) / max(1, len(doc_lengths))
    return {
        "schema": "bm25_index_v1",
        "k1": float(k1),
        "b": float(b),
        "chunks": chunk_ids,
        "doc_lengths": doc_lengths,
        "avg_doc_length": average_length,
        "term_frequencies": term_frequencies,
        "document_frequency": dict(sorted(document_frequency.items())),
        "inverted": {term: positions for term, positions in sorted(inverted.items())},
    }


def score_documents(query: str, candidate_positions: Mapping[str, int],
                    index: Mapping[str, Any]) -> dict[str, float]:
    """Return raw BM25 scores for candidate chunk IDs."""
    query_terms = set(tokens(query))
    if not query_terms:
        return {}
    chunk_ids = list(index.get("chunks", []))
    frequencies = index.get("term_frequencies", [])
    lengths = index.get("doc_lengths", [])
    document_frequency = index.get("document_frequency", {})
    document_count = max(1, len(chunk_ids))
    average_length = max(1e-9, float(index.get("avg_doc_length", 0.0)))
    k1 = float(index.get("k1", 1.2))
    b = float(index.get("b", 0.75))
    scores: dict[str, float] = {}

    for chunk_id, position in candidate_positions.items():
        if position < 0 or position >= len(frequencies) or position >= len(lengths):
            continue
        term_frequency = frequencies[position]
        document_length = max(0, int(lengths[position]))
        score = 0.0
        for term in query_terms:
            tf = float(term_frequency.get(term, 0))
            if not tf:
                continue
            df = float(document_frequency.get(term, 0))
            idf = math.log1p((document_count - df + 0.5) / (df + 0.5))
            denominator = tf + k1 * (1.0 - b + b * document_length / average_length)
            score += idf * (tf * (k1 + 1.0)) / max(1e-9, denominator)
        if score > 0:
            scores[chunk_id] = score
    return scores
