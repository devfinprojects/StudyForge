"""
StudyForge — M14: Content Summarizer
=====================================

Purpose:
    Provide extractive text summarization for content blocks and
    arbitrary text.  Uses TF-IDF sentence scoring to identify the
    most important sentences, with a configurable compression ratio.
    Also supports key-point extraction for quick-review cards.

Features Implemented:
    - I2: Content Summarization (extractive, TF-IDF based)

Dependencies:
    - M05: knowledge_manager (content block retrieval)
    - M03: constants          (Result dataclass, enums)
    - M32: logger             (centralised logging)

Layer: Intelligence (Level 5)
"""

import re
import math
import hashlib
import traceback
from typing import List, Dict, Any, Optional, Tuple, Set
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

# ---------------------------------------------------------------------------
# Optional ML dependency — graceful degradation
# ---------------------------------------------------------------------------
try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    import numpy as np
    SKLEARN_AVAILABLE = True
except ImportError:
    TfidfVectorizer = None
    cosine_similarity = None
    np = None
    SKLEARN_AVAILABLE = False

try:
    import spacy
    SPACY_AVAILABLE = True
except ImportError:
    spacy = None
    SPACY_AVAILABLE = False

from config.constants import (
    READING_WPM,
    Result,
)
from tools.logger import AppLogger

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------
MODULE_NAME: str = "summarizer"

DEFAULT_SUMMARY_RATIO: float = 0.30
MIN_SUMMARY_SENTENCES: int = 2
MAX_SUMMARY_SENTENCES: int = 50
MIN_SENTENCE_LENGTH: int = 15
MAX_SENTENCE_LENGTH: int = 600
MIN_TEXT_LENGTH: int = 50

# Stop words used by the fallback (non-sklearn) path
_ENGLISH_STOP_WORDS: Set[str] = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "will", "would",
    "could", "should", "may", "might", "shall", "can", "need", "dare",
    "ought", "used", "it", "its", "this", "that", "these", "those",
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves",
    "you", "your", "yours", "yourself", "yourselves", "he", "him",
    "his", "himself", "she", "her", "hers", "herself", "they", "them",
    "their", "theirs", "themselves", "what", "which", "who", "whom",
    "when", "where", "why", "how", "all", "each", "every", "both",
    "few", "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "just", "because",
    "as", "until", "while", "about", "between", "through", "during",
    "before", "after", "above", "below", "up", "down", "out", "off",
    "over", "under", "again", "further", "then", "once", "here", "there",
    "also", "if", "into", "s", "t", "don", "didn", "doesn", "hadn",
    "hasn", "haven", "isn", "wasn", "weren", "won", "wouldn",
}

# Bonus patterns — sentences matching these are weighted higher
_IMPORTANCE_PATTERNS: List[Tuple[str, float]] = [
    (r"\b(is defined as|are defined as|refers to|means that)\b", 0.35),
    (r"\b(in conclusion|to summarize|in summary|overall)\b", 0.30),
    (r"\b(importantly|significantly|notably|crucially)\b", 0.25),
    (r"\b(the main|the key|the primary|the most important)\b", 0.25),
    (r"\b(first|second|third|finally|furthermore|moreover)\b", 0.15),
    (r"\b(therefore|thus|hence|consequently|as a result)\b", 0.20),
    (r"\b(for example|for instance|such as|e\.g\.|i\.e\.)\b", 0.10),
    (r"\b(according to|research shows|studies indicate)\b", 0.20),
    (r"\b(discovered|invented|founded|established|developed)\b", 0.15),
    (r"\b(causes|results in|leads to|produces|requires)\b", 0.15),
]

# Positional weights — first and last sentences are more important
_POSITION_WEIGHT_FIRST: float = 0.20
_POSITION_WEIGHT_LAST: float = 0.10

# Length sweet-spot bonus (sentences of moderate length are preferred)
_IDEAL_SENTENCE_MIN: int = 40
_IDEAL_SENTENCE_MAX: int = 250
_LENGTH_BONUS: float = 0.10


# ---------------------------------------------------------------------------
# SummaryResult data container
# ---------------------------------------------------------------------------
@dataclass
class SummaryResult:
    """
    Container for summarization output.

    Attributes:
        summary_text:       The combined summary string.
        sentences:          Ordered list of selected sentences.
        sentence_scores:    Parallel list of relevance scores.
        original_count:     Total sentences in the input.
        summary_count:      Number of sentences in the summary.
        compression_ratio:  summary_count / original_count.
        word_count_original: Word count of the original text.
        word_count_summary:  Word count of the summary.
    """
    summary_text: str = ""
    sentences: List[str] = field(default_factory=list)
    sentence_scores: List[float] = field(default_factory=list)
    original_count: int = 0
    summary_count: int = 0
    compression_ratio: float = 0.0
    word_count_original: int = 0
    word_count_summary: int = 0


# ---------------------------------------------------------------------------
# spaCy singleton loader (shared pattern with M12)
# ---------------------------------------------------------------------------
class _SpacyLoader:
    """Load en_core_web_sm exactly once."""

    _nlp = None
    _tried: bool = False

    @classmethod
    def get(cls):
        if not cls._tried:
            cls._tried = True
            if SPACY_AVAILABLE:
                try:
                    cls._nlp = spacy.load("en_core_web_sm")
                except Exception:
                    cls._nlp = None
        return cls._nlp


# ═══════════════════════════════════════════════════════════════════════════
# Summarizer — public class
# ═══════════════════════════════════════════════════════════════════════════
class Summarizer:
    """
    Extractive text summarizer using TF-IDF sentence ranking.

    Selects the most important sentences from a body of text based
    on a composite score combining TF-IDF weight, positional cues,
    importance-pattern matches, and sentence length.  No generative
    AI is used — the summary is always a subset of the original text.
    """

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        """
        Initialise the summarizer.

        Args:
            logger: Optional AppLogger instance.
        """
        self._logger = logger
        self._log("DEBUG", "__init__", "Summarizer initialised")

    # ------------------------------------------------------------------ #
    # Internal helpers                                                     #
    # ------------------------------------------------------------------ #

    def _log(self, level: str, func: str, msg: str,
             details: Optional[Dict[str, Any]] = None) -> None:
        """Emit a log entry when a logger is available."""
        if self._logger is not None:
            self._logger.log(level, MODULE_NAME, func, msg, details)

    # ================================================================== #
    # PUBLIC API                                                           #
    # ================================================================== #

    def summarize_subtopic(
        self,
        subtopic_id: int,
        ratio: float = DEFAULT_SUMMARY_RATIO,
        knowledge_manager=None,
    ) -> Result:
        """
        Summarize all content blocks belonging to a subtopic.

        Concatenates every content block under *subtopic_id*, produces
        a summary, and optionally stores it back on each block's
        ``summary`` field.

        Args:
            subtopic_id:      subtopics.id to summarize.
            ratio:            Compression ratio (0.0–1.0).
            knowledge_manager: M05 KnowledgeManager instance.

        Returns:
            Result(data=summary_text: str) on success.
        """
        self._log("DEBUG", "summarize_subtopic",
                  f"Entered | subtopic_id={subtopic_id} ratio={ratio}")
        try:
            if knowledge_manager is None:
                return Result(
                    success=False,
                    error="Knowledge manager not provided",
                    error_code="MISSING_DEPENDENCY",
                )

            # Retrieve content blocks through the knowledge manager
            blocks = self._get_blocks(subtopic_id, knowledge_manager)
            if not blocks:
                return Result(
                    success=False,
                    error=f"No content blocks found for subtopic {subtopic_id}",
                    error_code="NO_CONTENT",
                )

            combined = "\n\n".join(
                b.get("content_text", "").strip()
                for b in blocks
                if b.get("content_text", "").strip()
            )

            if len(combined) < MIN_TEXT_LENGTH:
                return Result(
                    success=False,
                    error="Content too short to summarize",
                    error_code="TEXT_TOO_SHORT",
                )

            summary_text = self.summarize_text(combined, ratio)

            # Persist summary on content blocks if the manager supports it
            if summary_text:
                self._store_summaries(
                    blocks, summary_text, knowledge_manager)

            self._log("INFO", "summarize_subtopic",
                      f"Summary: {len(summary_text)} chars for "
                      f"subtopic {subtopic_id}")
            return Result(success=True, data=summary_text)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "summarize_subtopic",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(
                success=False,
                error=f"Summarization failed: {exc}",
                error_code="SUMMARIZE_ERROR",
            )

    # ------------------------------------------------------------------ #

    def summarize_text(
        self,
        text: str,
        ratio: float = DEFAULT_SUMMARY_RATIO,
    ) -> str:
        """
        Produce an extractive summary of arbitrary text.

        Args:
            text:  Raw input text.
            ratio: Fraction of sentences to retain (0.0–1.0).
                   Clamped to [0.05, 0.95].

        Returns:
            Summary string.  Empty string on failure or empty input.
        """
        self._log("DEBUG", "summarize_text",
                  f"Entered | text_len={len(text)} ratio={ratio}")
        if not text or not text.strip():
            return ""

        ratio = max(0.05, min(ratio, 0.95))

        sentences = self._segment_sentences(text)
        valid = [s for s in sentences if len(s.strip()) >= MIN_SENTENCE_LENGTH]
        if not valid:
            return text.strip()

        if len(valid) <= MIN_SUMMARY_SENTENCES:
            return " ".join(valid)

        # Determine how many sentences to keep
        keep = max(
            MIN_SUMMARY_SENTENCES,
            min(int(len(valid) * ratio), MAX_SUMMARY_SENTENCES),
        )

        scored = self._score_sentences(valid)

        # Select top-scoring sentences
        top = sorted(scored, key=lambda x: x[1], reverse=True)[:keep]

        # Re-order by original position for coherence
        top_set = {s for s, _ in top}
        ordered = [s for s in valid if s in top_set]

        summary = " ".join(ordered)
        self._log("DEBUG", "summarize_text",
                  f"Kept {len(ordered)}/{len(valid)} sentences")
        return summary

    # ------------------------------------------------------------------ #

    def extract_key_points(
        self,
        text: str,
        count: int = 5,
    ) -> List[str]:
        """
        Extract the top *count* key points from *text*.

        Each key point is a single high-scoring sentence, returned
        in descending order of importance.

        Args:
            text:  Input text.
            count: Number of key points desired (default 5).

        Returns:
            List of key-point strings.
        """
        self._log("DEBUG", "extract_key_points",
                  f"Entered | text_len={len(text)} count={count}")
        if not text or not text.strip():
            return []

        count = max(1, count)
        sentences = self._segment_sentences(text)
        valid = [s for s in sentences if len(s.strip()) >= MIN_SENTENCE_LENGTH]

        if not valid:
            return []
        if len(valid) <= count:
            return valid

        scored = self._score_sentences(valid)
        scored.sort(key=lambda x: x[1], reverse=True)

        points = [s for s, _ in scored[:count]]
        self._log("DEBUG", "extract_key_points",
                  f"Extracted {len(points)} key points")
        return points

    # ================================================================== #
    # PRIVATE — sentence segmentation                                      #
    # ================================================================== #

    def _segment_sentences(self, text: str) -> List[str]:
        """
        Split *text* into sentences using spaCy when available,
        otherwise a regex heuristic.

        Args:
            text: Raw input text.

        Returns:
            List of sentence strings.
        """
        nlp = _SpacyLoader.get()
        if nlp is not None:
            try:
                # Limit to 100k chars for safety
                doc = nlp(text[:100_000])
                sents = [s.text.strip() for s in doc.sents if s.text.strip()]
                if sents:
                    return sents
            except Exception as exc:
                self._log("WARNING", "_segment_sentences",
                          f"spaCy segmentation failed: {exc}")

        return self._regex_segment(text)

    @staticmethod
    def _regex_segment(text: str) -> List[str]:
        """
        Fallback sentence splitter using punctuation-based regex.

        Handles abbreviations (Mr., Dr., etc.) and decimal numbers
        to avoid false splits.
        """
        # Protect common abbreviations
        protected = text
        abbrevs = [
            "Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Sr.", "Jr.",
            "vs.", "etc.", "e.g.", "i.e.", "fig.", "eq.",
            "vol.", "no.", "p.", "pp.", "ch.",
        ]
        placeholder_map: Dict[str, str] = {}
        for i, ab in enumerate(abbrevs):
            ph = f"__ABBR{i}__"
            placeholder_map[ph] = ab
            protected = protected.replace(ab, ph)

        # Protect decimal numbers  (e.g.  3.14)
        protected = re.sub(
            r"(\d)\.(\d)", r"\1__DOT__\2", protected)

        # Split on sentence-ending punctuation
        raw = re.split(r"(?<=[.!?])\s+", protected)

        # Restore placeholders
        restored: List[str] = []
        for chunk in raw:
            for ph, ab in placeholder_map.items():
                chunk = chunk.replace(ph, ab)
            chunk = chunk.replace("__DOT__", ".")
            chunk = re.sub(r"\s+", " ", chunk).strip()
            if chunk and len(chunk) > 5:
                restored.append(chunk)

        return restored

    # ================================================================== #
    # PRIVATE — sentence scoring                                           #
    # ================================================================== #

    def _score_sentences(
        self,
        sentences: List[str],
    ) -> List[Tuple[str, float]]:
        """
        Assign a composite importance score to each sentence.

        Score components:
          1. TF-IDF weight  (or word-frequency fallback)
          2. Positional weight  (first / last sentences boosted)
          3. Importance-pattern match bonus
          4. Sentence-length sweet-spot bonus
          5. Named-entity density bonus

        Args:
            sentences: List of sentence strings.

        Returns:
            List of (sentence, score) tuples.
        """
        n = len(sentences)
        if n == 0:
            return []

        # --- Component 1: TF-IDF or word-frequency scores ---------------
        if SKLEARN_AVAILABLE and n >= 2:
            base_scores = self._tfidf_scores(sentences)
        else:
            base_scores = self._word_freq_scores(sentences)

        # --- Components 2–5: bonuses ------------------------------------
        scored: List[Tuple[str, float]] = []
        for idx, sent in enumerate(sentences):
            score = base_scores[idx] if idx < len(base_scores) else 0.0

            # 2) Positional weight
            if idx == 0:
                score += _POSITION_WEIGHT_FIRST
            elif idx == n - 1:
                score += _POSITION_WEIGHT_LAST
            elif idx < 3:
                score += _POSITION_WEIGHT_FIRST * 0.5

            # 3) Importance-pattern match
            for pattern, bonus in _IMPORTANCE_PATTERNS:
                if re.search(pattern, sent, re.IGNORECASE):
                    score += bonus

            # 4) Length sweet-spot
            slen = len(sent)
            if _IDEAL_SENTENCE_MIN <= slen <= _IDEAL_SENTENCE_MAX:
                score += _LENGTH_BONUS
            elif slen > MAX_SENTENCE_LENGTH:
                score -= 0.05

            # 5) NER density (lightweight proxy: capitalised-word ratio)
            words = sent.split()
            if words:
                caps = sum(
                    1 for w in words[1:]
                    if w and w[0].isupper() and w.isalpha()
                )
                ner_ratio = caps / len(words)
                score += ner_ratio * 0.15

            scored.append((sent, score))

        return scored

    # ------------------------------------------------------------------ #

    @staticmethod
    def _tfidf_scores(sentences: List[str]) -> List[float]:
        """
        Compute per-sentence TF-IDF importance as the sum of the
        sentence's TF-IDF vector, normalised to [0, 1].
        """
        try:
            vec = TfidfVectorizer(
                stop_words="english",
                max_features=5000,
                ngram_range=(1, 2),
                sublinear_tf=True,
            )
            mat = vec.fit_transform(sentences)
            raw = mat.sum(axis=1).A1.tolist()
            mx = max(raw) if raw else 1.0
            if mx == 0:
                mx = 1.0
            return [v / mx for v in raw]
        except Exception:
            return [0.0] * len(sentences)

    @staticmethod
    def _word_freq_scores(sentences: List[str]) -> List[float]:
        """
        Fallback scoring using simple word-frequency weighting
        when scikit-learn is unavailable.
        """
        # Build corpus-level word frequencies
        all_words: List[str] = []
        for s in sentences:
            tokens = re.findall(r"[a-z]+", s.lower())
            all_words.extend(
                t for t in tokens
                if t not in _ENGLISH_STOP_WORDS and len(t) > 2
            )

        if not all_words:
            return [0.0] * len(sentences)

        freq = Counter(all_words)
        max_freq = max(freq.values())
        if max_freq == 0:
            max_freq = 1

        scores: List[float] = []
        for s in sentences:
            tokens = re.findall(r"[a-z]+", s.lower())
            relevant = [
                t for t in tokens
                if t not in _ENGLISH_STOP_WORDS and len(t) > 2
            ]
            if not relevant:
                scores.append(0.0)
                continue
            sent_score = sum(freq[t] / max_freq for t in relevant)
            sent_score /= len(relevant)
            scores.append(sent_score)

        # Normalise to [0, 1]
        mx = max(scores) if scores else 1.0
        if mx == 0:
            mx = 1.0
        return [s / mx for s in scores]

    # ================================================================== #
    # PRIVATE — redundancy removal                                         #
    # ================================================================== #

    def _remove_redundant(
        self,
        sentences: List[str],
        threshold: float = 0.75,
    ) -> List[str]:
        """
        Remove near-duplicate sentences from *sentences* using
        cosine similarity (when sklearn is available).

        Args:
            sentences: Candidate sentences.
            threshold: Similarity above which a sentence is dropped.

        Returns:
            Deduplicated sentence list preserving original order.
        """
        if not SKLEARN_AVAILABLE or len(sentences) < 2:
            return sentences

        try:
            vec = TfidfVectorizer(stop_words="english")
            mat = vec.fit_transform(sentences)
            sim = cosine_similarity(mat)

            keep: List[bool] = [True] * len(sentences)
            for i in range(len(sentences)):
                if not keep[i]:
                    continue
                for j in range(i + 1, len(sentences)):
                    if not keep[j]:
                        continue
                    if sim[i][j] > threshold:
                        keep[j] = False

            result = [s for s, k in zip(sentences, keep) if k]
            if len(result) < len(sentences):
                self._log("DEBUG", "_remove_redundant",
                          f"Removed {len(sentences) - len(result)} "
                          f"redundant sentences")
            return result

        except Exception as exc:
            self._log("WARNING", "_remove_redundant",
                      f"Redundancy removal failed: {exc}")
            return sentences

    # ================================================================== #
    # PRIVATE — content-block helpers                                      #
    # ================================================================== #

    @staticmethod
    def _get_blocks(
        subtopic_id: int,
        knowledge_manager,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve content blocks for a subtopic from M05.

        Attempts the method name used in the knowledge_manager
        (get_content_blocks or search_content).
        """
        if hasattr(knowledge_manager, "get_content_blocks"):
            blocks = knowledge_manager.get_content_blocks(subtopic_id)
            if isinstance(blocks, list):
                return blocks

        # Fallback via search if direct method doesn't exist
        if hasattr(knowledge_manager, "search_content"):
            result = knowledge_manager.search_content(
                query="", subtopic_id=subtopic_id)
            if isinstance(result, list):
                return result

        return []

    @staticmethod
    def _store_summaries(
        blocks: List[Dict[str, Any]],
        summary_text: str,
        knowledge_manager,
    ) -> None:
        """
        Best-effort persist the summary back on content blocks.

        Stores the full summary on the first block of the subtopic.
        """
        if not blocks:
            return
        first_id = blocks[0].get("id")
        if first_id is None:
            return
        if hasattr(knowledge_manager, "update_content_block"):
            try:
                knowledge_manager.update_content_block(
                    first_id, summary=summary_text)
            except Exception:
                pass  # non-critical; log handled upstream

    # ================================================================== #
    # EXTENDED — multi-block aware summarization                           #
    # ================================================================== #

    def summarize_blocks(
        self,
        content_blocks: List[Dict[str, Any]],
        ratio: float = DEFAULT_SUMMARY_RATIO,
    ) -> Result:
        """
        Summarize a list of content-block dicts directly.

        Convenience wrapper that concatenates block text before
        calling ``summarize_text``.

        Args:
            content_blocks: List of dicts with ``content_text`` key.
            ratio: Compression ratio.

        Returns:
            Result(data=SummaryResult).
        """
        self._log("DEBUG", "summarize_blocks",
                  f"Entered | blocks={len(content_blocks)} ratio={ratio}")
        try:
            if not content_blocks:
                return Result(success=False,
                              error="No content blocks provided",
                              error_code="EMPTY_CONTENT")

            combined = "\n\n".join(
                b.get("content_text", "").strip()
                for b in content_blocks
                if b.get("content_text", "").strip()
            )

            if len(combined) < MIN_TEXT_LENGTH:
                return Result(success=False,
                              error="Combined text too short to summarize",
                              error_code="TEXT_TOO_SHORT")

            sentences = self._segment_sentences(combined)
            valid = [
                s for s in sentences
                if len(s.strip()) >= MIN_SENTENCE_LENGTH
            ]
            original_count = len(valid)

            summary_text = self.summarize_text(combined, ratio)
            summary_sents = self._segment_sentences(summary_text)

            sr = SummaryResult(
                summary_text=summary_text,
                sentences=summary_sents,
                sentence_scores=[],
                original_count=original_count,
                summary_count=len(summary_sents),
                compression_ratio=(
                    len(summary_sents) / original_count
                    if original_count > 0 else 0.0
                ),
                word_count_original=len(combined.split()),
                word_count_summary=len(summary_text.split()),
            )

            self._log("INFO", "summarize_blocks",
                      f"Summary: {sr.word_count_summary}/"
                      f"{sr.word_count_original} words, "
                      f"{sr.summary_count}/{sr.original_count} sentences")
            return Result(success=True, data=sr)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "summarize_blocks",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Block summarization failed: {exc}",
                          error_code="SUMMARIZE_ERROR")

    # ================================================================== #
    # EXTENDED — topic-level summarization                                 #
    # ================================================================== #

    def summarize_topic(
        self,
        topic_id: int,
        ratio: float = DEFAULT_SUMMARY_RATIO,
        knowledge_manager=None,
    ) -> Result:
        """
        Summarize all subtopics under a topic, producing a per-subtopic
        summary dict.

        Args:
            topic_id: topics.id
            ratio: Compression ratio.
            knowledge_manager: M05 instance.

        Returns:
            Result(data=Dict[subtopic_name, summary_text]).
        """
        self._log("DEBUG", "summarize_topic",
                  f"Entered | topic_id={topic_id} ratio={ratio}")
        try:
            if knowledge_manager is None:
                return Result(success=False,
                              error="Knowledge manager not provided",
                              error_code="MISSING_DEPENDENCY")

            subtopics = []
            if hasattr(knowledge_manager, "get_subtopics"):
                subtopics = knowledge_manager.get_subtopics(topic_id)
            if not subtopics:
                return Result(success=False,
                              error=f"No subtopics found for topic {topic_id}",
                              error_code="NO_SUBTOPICS")

            summaries: Dict[str, str] = {}
            warnings: List[str] = []

            for st in subtopics:
                st_id = st.get("id")
                st_name = st.get("name", f"Subtopic {st_id}")
                if st_id is None:
                    continue

                result = self.summarize_subtopic(
                    st_id, ratio, knowledge_manager)
                if result.success:
                    summaries[st_name] = result.data
                else:
                    warnings.append(
                        f"{st_name}: {result.error}")

            if not summaries:
                return Result(success=False,
                              error="Could not summarize any subtopic",
                              error_code="ALL_FAILED",
                              warnings=warnings)

            self._log("INFO", "summarize_topic",
                      f"Summarized {len(summaries)}/{len(subtopics)} "
                      f"subtopics for topic {topic_id}")
            return Result(success=True, data=summaries, warnings=warnings)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "summarize_topic",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Topic summarization failed: {exc}",
                          error_code="SUMMARIZE_ERROR")

    # ================================================================== #
    # EXTENDED — reading-time estimation (helper for I14)                  #
    # ================================================================== #

    @staticmethod
    def estimate_reading_time(text: str, wpm: int = READING_WPM) -> int:
        """
        Estimate reading time in minutes.

        Args:
            text: The text to estimate.
            wpm:  Words per minute (default from constants).

        Returns:
            Estimated minutes (minimum 1).
        """
        if not text:
            return 0
        word_count = len(text.split())
        if word_count == 0:
            return 0
        minutes = math.ceil(word_count / max(wpm, 1))
        return max(1, minutes)

    # ================================================================== #
    # EXTENDED — comparative summary                                       #
    # ================================================================== #

    def comparative_summary(
        self,
        texts: Dict[str, str],
        ratio: float = DEFAULT_SUMMARY_RATIO,
    ) -> Result:
        """
        Produce independent summaries for multiple named texts and
        return them as a labelled dict.

        Useful for comparing content across subtopics or books.

        Args:
            texts: {label: text_content}.
            ratio: Compression ratio.

        Returns:
            Result(data=Dict[label, summary_text]).
        """
        self._log("DEBUG", "comparative_summary",
                  f"Entered | {len(texts)} texts")
        try:
            if not texts:
                return Result(success=False,
                              error="No texts provided",
                              error_code="EMPTY_INPUT")

            results: Dict[str, str] = {}
            warnings: List[str] = []

            for label, text in texts.items():
                if not text or not text.strip():
                    warnings.append(f"{label}: empty text")
                    continue
                summary = self.summarize_text(text, ratio)
                if summary:
                    results[label] = summary
                else:
                    warnings.append(f"{label}: could not summarize")

            if not results:
                return Result(success=False,
                              error="No summaries produced",
                              error_code="ALL_FAILED",
                              warnings=warnings)

            return Result(success=True, data=results, warnings=warnings)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "comparative_summary",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Comparative summary failed: {exc}",
                          error_code="SUMMARIZE_ERROR")