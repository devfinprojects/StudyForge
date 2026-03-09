"""
StudyForge — M12: Question Generator (NLP Rule-Based)
=====================================================

Purpose:
    Generate questions from content text using rule-based NLP techniques
    including spaCy NER, sentence parsing, TF-IDF scoring, and pattern
    matching.  Supports MCQ, True/False, Fill-in-the-Blank, and Short
    Answer generation without any AI / LLM dependency.

    Falls back gracefully to regex heuristics when spaCy or scikit-learn
    are unavailable, so the module never crashes on a missing optional
    dependency.

Dependencies:
    - M06: question_manager  (question type validation, bank insertion)
    - M05: knowledge_manager (content access patterns)
    - M03: constants          (enums, thresholds, Result dataclass)
    - M32: logger             (centralised logging)

Layer: Intelligence (Level 5)
"""

import re
import random
import hashlib
import traceback
from typing import List, Dict, Any, Optional, Tuple, Set
from dataclasses import dataclass, field
from datetime import datetime

# ---------------------------------------------------------------------------
# Optional NLP / ML dependencies — graceful degradation when missing
# ---------------------------------------------------------------------------
try:
    import spacy
    SPACY_AVAILABLE = True
except ImportError:
    spacy = None                                  # type: ignore[assignment]
    SPACY_AVAILABLE = False

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    import numpy as np                            # bundled with sklearn
    SKLEARN_AVAILABLE = True
except ImportError:
    TfidfVectorizer = None                        # type: ignore[assignment,misc]
    np = None                                     # type: ignore[assignment]
    SKLEARN_AVAILABLE = False

from config.constants import (
    QUESTION_TYPES,
    DIFFICULTY_LEVELS,
    SOURCE_TYPES,
    MAX_CONTENT_BLOCK_SIZE,
    FUZZY_MATCH_THRESHOLD,
    Result,
)
from tools.logger import AppLogger

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------
MODULE_NAME: str = "question_generator"

# Sentence length bounds (characters)
MIN_SENTENCE_LEN: int = 30
MAX_SENTENCE_LEN: int = 500

# Minimum distractor count required to emit an MCQ
MIN_DISTRACTORS: int = 3

# Fraction of ranked sentences to retain
TFIDF_TOP_RATIO: float = 0.4

# Named-entity labels suitable for fill-in-the-blank removal
BLANK_ENTITY_LABELS: Set[str] = {
    "PERSON", "ORG", "GPE", "DATE", "EVENT", "WORK_OF_ART",
    "LAW", "PRODUCT", "NORP", "FAC", "LOC", "QUANTITY",
    "ORDINAL", "CARDINAL", "PERCENT", "MONEY", "TIME",
}

# Part-of-speech tags used as fallback blanks when NER yields nothing
BLANK_POS_TAGS: Set[str] = {"NOUN", "PROPN", "NUM"}

# Regex patterns that mark a sentence as *factual* (suitable for T/F)
FACTUAL_PATTERNS: List[str] = [
    r"\b(is|are|was|were|has|have|had|can|will|does|do)\b",
    r"\b(defined as|known as|referred to as|called)\b",
    r"\b(consists of|composed of|made up of|contains)\b",
    r"\b(discovered|invented|founded|established|created)\b",
    r"\b(causes|results in|leads to|produces|generates)\b",
]

# Verb → negated-verb map used to produce FALSE statements
NEGATION_MAP: Dict[str, str] = {
    "is": "is not", "are": "are not", "was": "was not",
    "were": "were not", "has": "does not have",
    "have": "do not have", "had": "did not have",
    "can": "cannot", "will": "will not",
    "does": "does not", "do": "do not",
}

# Human-readable entity-type hints
ENTITY_TYPE_HINTS: Dict[str, str] = {
    "PERSON": "This is a person's name.",
    "ORG": "This is an organisation.",
    "GPE": "This is a geographical or political entity.",
    "DATE": "This is a date or time period.",
    "EVENT": "This is an event.",
    "QUANTITY": "This is a quantity or measurement.",
    "CARDINAL": "This is a number.",
    "LOC": "This is a location.",
    "MONEY": "This is a monetary value.",
    "PERCENT": "This is a percentage.",
}

# Regex patterns that extract definition-style sentences for Short Answer
DEFINITION_PATTERNS: List[Tuple[str, str]] = [
    (r"(.+?)\s+(?:is|are)\s+(?:defined as|known as)\s+(.+)",
     "What is {0}?"),
    (r"(.+?)\s+(?:refers to|means)\s+(.+)",
     "What does {0} refer to?"),
    (r"(.+?)\s+(?:is|are)\s+(?:a|an|the)\s+(.+)",
     "What is {0}?"),
    (r"The\s+(.+?)\s+(?:of|in|for)\s+(.+?)\s+(?:is|are|was|were)\s+(.+)",
     "What is the {0} of {1}?"),
]


# ---------------------------------------------------------------------------
# QuestionDraft — lightweight container for a not-yet-persisted question
# ---------------------------------------------------------------------------
@dataclass
class QuestionDraft:
    """
    A generated question that has not yet been inserted into the DB.

    Attributes:
        question_type:     QUESTION_TYPES enum value.
        question_text:     Full question string presented to the user.
        options:           Option list (MCQ/Match).  Empty for other types.
        correct_answer:    Correct answer text.
        explanation:       Why the answer is correct.
        hint:              Optional hint shown before answering.
        difficulty:        easy / medium / hard.
        source_type:       Always SOURCE_TYPES.NLP_GENERATED for this module.
        source_content_id: Originating content_block id (nullable).
        source_page:       Source page number (nullable).
        confidence_score:  Generator's confidence in quality (0.0–1.0).
    """

    question_type: str = ""
    question_text: str = ""
    options: List[str] = field(default_factory=list)
    correct_answer: str = ""
    explanation: str = ""
    hint: str = ""
    difficulty: str = "medium"
    source_type: str = "nlp_generated"
    source_content_id: Optional[int] = None
    source_page: Optional[int] = None
    confidence_score: float = 0.0


# ---------------------------------------------------------------------------
# Singleton spaCy model loader
# ---------------------------------------------------------------------------
class _NLPModelManager:
    """Load the spaCy English model exactly once, thread-safe by GIL."""

    _nlp = None
    _attempted: bool = False
    _error: Optional[str] = None

    @classmethod
    def get_nlp(cls):
        """Return the loaded model (or None if loading failed)."""
        if not cls._attempted:
            cls._try_load()
        return cls._nlp

    @classmethod
    def is_available(cls) -> bool:
        """True when the model is usable."""
        if not cls._attempted:
            cls._try_load()
        return cls._nlp is not None

    @classmethod
    def get_error(cls) -> Optional[str]:
        """Human-readable load-error message, or None on success."""
        if not cls._attempted:
            cls._try_load()
        return cls._error

    @classmethod
    def _try_load(cls) -> None:
        cls._attempted = True
        if not SPACY_AVAILABLE:
            cls._error = "spaCy package is not installed."
            return
        try:
            cls._nlp = spacy.load("en_core_web_sm")
        except OSError:
            cls._error = (
                "spaCy model 'en_core_web_sm' not found. "
                "Run: python -m spacy download en_core_web_sm"
            )
        except Exception as exc:                         # pragma: no cover
            cls._error = f"Failed to load spaCy: {exc}"


# ═══════════════════════════════════════════════════════════════════════════
# QuestionGenerator — main public class
# ═══════════════════════════════════════════════════════════════════════════
class QuestionGenerator:
    """
    Rule-based NLP question generator.

    Generates Fill-in-the-Blank, MCQ, True/False and Short Answer
    questions from raw content using spaCy NER, TF-IDF sentence ranking
    and deterministic pattern matching.  No LLM / API calls involved.
    """

    # ------------------------------------------------------------------ #
    # Construction / internal helpers                                      #
    # ------------------------------------------------------------------ #

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        """
        Initialise the generator.

        Args:
            logger: Optional AppLogger.  When None, logging is silently
                    skipped (useful for unit-testing).
        """
        self._logger = logger
        self._nlp = None
        self._log("DEBUG", "__init__", "QuestionGenerator initialised")

    def _log(self, level: str, func: str, msg: str,
             details: Optional[Dict[str, Any]] = None) -> None:
        """Emit a log entry if a logger is attached."""
        if self._logger is not None:
            self._logger.log(level, MODULE_NAME, func, msg, details)

    def _ensure_nlp(self) -> bool:
        """Lazy-load the spaCy model; return True when available."""
        if self._nlp is not None:
            return True
        if _NLPModelManager.is_available():
            self._nlp = _NLPModelManager.get_nlp()
            return True
        self._log("WARNING", "_ensure_nlp",
                  f"NLP unavailable: {_NLPModelManager.get_error()}")
        return False

    # ================================================================== #
    #  PUBLIC API — six functions defined in the PRD Function Registry     #
    # ================================================================== #

    def generate_from_content(
        self,
        content_blocks: List[Dict[str, Any]],
        types: Optional[List[str]] = None,
        count: int = 10,
        difficulty: str = "medium",
    ) -> Result:
        """
        Main entry point: generate questions from content blocks.

        Args:
            content_blocks: List of dicts, each containing at minimum
                ``content_text``; optionally ``id``, ``subtopic_id``,
                ``page_number``.
            types:  Question-type codes to produce.  Defaults to
                    [mcq, true_false, fill_blank].
            count:  Approximate total number of questions desired.
            difficulty: Target difficulty (easy / medium / hard).

        Returns:
            Result(success=True, data=List[QuestionDraft]) on success.
            Result(success=False, error=str) on failure.

        Raises:
            Never raises — all exceptions are caught and returned in the
            Result envelope.
        """
        self._log("DEBUG", "generate_from_content",
                  f"Entered | blocks={len(content_blocks)} "
                  f"types={types} count={count} difficulty={difficulty}")
        try:
            # ---- input validation --------------------------------------
            if not content_blocks:
                return Result(success=False,
                              error="No content blocks provided",
                              error_code="EMPTY_CONTENT")

            if types is None:
                types = [QUESTION_TYPES.MCQ, QUESTION_TYPES.TRUE_FALSE,
                         QUESTION_TYPES.FILL_BLANK]

            valid_types = {
                QUESTION_TYPES.MCQ, QUESTION_TYPES.TRUE_FALSE,
                QUESTION_TYPES.FILL_BLANK, QUESTION_TYPES.SHORT_ANSWER,
                QUESTION_TYPES.MATCH,
            }
            types = [t for t in types if t in valid_types]
            if not types:
                return Result(success=False,
                              error="No valid question types specified",
                              error_code="NO_VALID_TYPES")

            if difficulty not in (DIFFICULTY_LEVELS.EASY,
                                  DIFFICULTY_LEVELS.MEDIUM,
                                  DIFFICULTY_LEVELS.HARD):
                difficulty = DIFFICULTY_LEVELS.MEDIUM

            # ---- text extraction & sentence ranking --------------------
            all_text = self._combine_blocks(content_blocks)
            if not all_text.strip():
                return Result(success=False,
                              error="No extractable text in content blocks",
                              error_code="NO_TEXT_CONTENT")

            sentences = self._split_sentences(all_text)
            if not sentences:
                return Result(success=False,
                              error="Could not extract any sentences",
                              error_code="NO_SENTENCES")

            key_sents = self.extract_key_sentences(all_text)
            self._log("INFO", "generate_from_content",
                      f"Extracted {len(sentences)} total, "
                      f"{len(key_sents)} key sentences")

            # ---- NLP entity extraction ---------------------------------
            nlp_ok = self._ensure_nlp()
            ent_map: Dict[str, List[str]] = {}
            all_ents: List[str] = []
            docs: List[Any] = []
            if nlp_ok and self._nlp is not None:
                ent_map, all_ents, docs = self._entities_and_docs(key_sents)
                self._log("DEBUG", "generate_from_content",
                          f"Entities: {len(all_ents)} across "
                          f"{len(ent_map)} types")

            # ---- distribute count across types -------------------------
            tcounts = self._distribute_counts(types, count)
            block_map = self._build_block_map(content_blocks, key_sents)
            all_drafts: List[QuestionDraft] = []
            warnings: List[str] = []

            # ---- generate per type -------------------------------------
            gen_spec: List[Tuple[str, Any]] = [
                (QUESTION_TYPES.FILL_BLANK,
                 lambda t: self.generate_fill_blank(key_sents, all_ents, docs)),
                (QUESTION_TYPES.MCQ,
                 lambda t: self.generate_mcq(
                     key_sents, ent_map, all_ents, docs)),
                (QUESTION_TYPES.TRUE_FALSE,
                 lambda t: self.generate_true_false(
                     key_sents, all_ents, docs)),
                (QUESTION_TYPES.SHORT_ANSWER,
                 lambda t: self._gen_short_answer(
                     key_sents, all_ents, docs)),
            ]

            for qtype, gen_fn in gen_spec:
                if qtype not in tcounts:
                    continue
                target = tcounts[qtype]
                drafts = gen_fn(qtype)
                drafts = self._apply_difficulty(drafts, difficulty)[:target]
                self._assign_sources(drafts, block_map)
                all_drafts.extend(drafts)
                if len(drafts) < target:
                    warnings.append(
                        f"{qtype}: generated {len(drafts)}/{target}")

            # ---- dedup & shuffle ---------------------------------------
            all_drafts = self._deduplicate(all_drafts)
            random.shuffle(all_drafts)

            summary = {
                t: sum(1 for d in all_drafts if d.question_type == t)
                for t in types
            }
            self._log("INFO", "generate_from_content",
                      f"Total generated: {len(all_drafts)}", summary)

            return Result(success=True, data=all_drafts, warnings=warnings)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_from_content",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Question generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ------------------------------------------------------------------ #

    def extract_key_sentences(self, text: str) -> List[str]:
        """
        Rank sentences by importance and return the top tier.

        Uses TF-IDF when scikit-learn is available, otherwise falls
        back to heuristic scoring (position + patterns).

        Args:
            text: Raw input text.

        Returns:
            Sentences ordered by descending importance.
        """
        self._log("DEBUG", "extract_key_sentences", "Entered")
        if not text or not text.strip():
            return []

        sents = self._split_sentences(text)
        valid = [s for s in sents
                 if MIN_SENTENCE_LEN <= len(s) <= MAX_SENTENCE_LEN]
        if not valid:
            valid = [s for s in sents if len(s) >= MIN_SENTENCE_LEN // 2]
        if len(valid) <= 3:
            return valid

        # TF-IDF path
        if SKLEARN_AVAILABLE:
            try:
                scored = self._tfidf_rank(valid)
                keep = max(3, int(len(scored) * TFIDF_TOP_RATIO))
                result = [s for s, _ in scored[:keep]]
                self._log("DEBUG", "extract_key_sentences",
                          f"TF-IDF kept {len(result)}/{len(valid)}")
                return result
            except Exception as exc:
                self._log("WARNING", "extract_key_sentences",
                          f"TF-IDF failed, using heuristic: {exc}")

        return self._heuristic_rank(valid)

    # ------------------------------------------------------------------ #

    def generate_fill_blank(
        self,
        sentences: List[str],
        entities: Optional[List[str]] = None,
        docs: Optional[List[Any]] = None,
    ) -> List[QuestionDraft]:
        """
        Generate fill-in-the-blank questions.

        Removes a key entity (or important noun as fallback) from
        each sentence.  The removed text becomes the correct answer.

        Args:
            sentences: Candidate sentences.
            entities:  Flat entity list (used for hint generation).
            docs:      Parallel list of spaCy Doc objects (or None).

        Returns:
            List[QuestionDraft] — may be empty if no blanks could be made.
        """
        self._log("DEBUG", "generate_fill_blank",
                  f"Entered | {len(sentences)} sentences")
        drafts: List[QuestionDraft] = []
        used_ans: Set[str] = set()

        for idx, sent in enumerate(sentences):
            doc = docs[idx] if docs and idx < len(docs) else None

            blank = self._entity_blank(sent, doc)
            if blank is None:
                blank = self._noun_blank(sent, doc)
            if blank is None:
                continue

            blanked_text, answer, hint = blank
            ans_key = answer.lower().strip()
            if ans_key in used_ans or len(ans_key) < 2:
                continue
            used_ans.add(ans_key)

            drafts.append(QuestionDraft(
                question_type=QUESTION_TYPES.FILL_BLANK,
                question_text=f"Fill in the blank: {blanked_text}",
                correct_answer=answer,
                explanation=f'The complete sentence is: "{sent}"',
                hint=hint,
                difficulty=self._diff_blank(answer, sent),
                source_type=SOURCE_TYPES.NLP_GENERATED,
                confidence_score=self._conf_blank(answer, sent, doc),
            ))

        self._log("DEBUG", "generate_fill_blank",
                  f"Produced {len(drafts)} questions")
        return drafts

    # ------------------------------------------------------------------ #

    def generate_mcq(
        self,
        sentences: List[str],
        entities_by_type: Optional[Dict[str, List[str]]] = None,
        all_entities: Optional[List[str]] = None,
        docs: Optional[List[Any]] = None,
    ) -> List[QuestionDraft]:
        """
        Generate multiple-choice questions.

        The correct answer is a named entity extracted from the
        sentence.  Distractors are other entities of the same type
        (Feature I19).

        Args:
            sentences:        Candidate sentences.
            entities_by_type: ``{entity_label: [entity_texts]}``.
            all_entities:     Flat entity list for distractor fallback.
            docs:             Parallel spaCy Doc list.

        Returns:
            List[QuestionDraft] — may be empty when entity coverage
            is too sparse for distractor generation.
        """
        self._log("DEBUG", "generate_mcq",
                  f"Entered | {len(sentences)} sentences")
        if entities_by_type is None:
            entities_by_type = {}
        if all_entities is None:
            all_entities = []

        drafts: List[QuestionDraft] = []
        used: Set[str] = set()

        for idx, sent in enumerate(sentences):
            doc = docs[idx] if docs and idx < len(docs) else None
            if doc is None:
                if not self._ensure_nlp() or self._nlp is None:
                    continue
                doc = self._nlp(sent)

            sent_ents = [
                (e.text, e.label_) for e in doc.ents
                if len(e.text.strip()) > 1
            ]

            # Fallback: MCQ from noun chunks
            if not sent_ents:
                fb = self._mcq_from_nouns(sent, doc, all_entities)
                if fb is not None:
                    key = fb.question_text.lower()
                    if key not in used:
                        used.add(key)
                        drafts.append(fb)
                continue

            for ent_text, ent_type in sent_ents:
                pool = entities_by_type.get(ent_type, []) + all_entities
                distractors = self.generate_distractors(ent_text, pool)
                if len(distractors) < MIN_DISTRACTORS:
                    continue

                q_body = sent.replace(ent_text, "________", 1)
                q_text = ("What correctly fills the blank in the "
                          f"following statement?\n\"{q_body}\"")
                q_key = q_text.lower()
                if q_key in used:
                    continue
                used.add(q_key)

                options = [ent_text] + distractors[:3]
                random.shuffle(options)

                drafts.append(QuestionDraft(
                    question_type=QUESTION_TYPES.MCQ,
                    question_text=q_text,
                    options=options,
                    correct_answer=ent_text,
                    explanation=(f'The correct answer is "{ent_text}". '
                                 f'Original: "{sent}"'),
                    hint=ENTITY_TYPE_HINTS.get(
                        ent_type,
                        f"This is a {ent_type.lower().replace('_', ' ')}.",
                    ),
                    difficulty=self._diff_mcq(ent_text, distractors),
                    source_type=SOURCE_TYPES.NLP_GENERATED,
                    confidence_score=self._conf_mcq(
                        ent_text, distractors, sent),
                ))

        self._log("DEBUG", "generate_mcq",
                  f"Produced {len(drafts)} questions")
        return drafts

    # ------------------------------------------------------------------ #

    def generate_true_false(
        self,
        sentences: List[str],
        entities: Optional[List[str]] = None,
        docs: Optional[List[Any]] = None,
    ) -> List[QuestionDraft]:
        """
        Generate True/False questions from factual sentences.

        TRUE questions use the original sentence verbatim.  FALSE
        questions apply one of three mutation strategies: verb
        negation, entity swap, or number swap.

        Args:
            sentences: Candidate sentences.
            entities:  Entity pool for swap strategy.
            docs:      Parallel spaCy Doc list.

        Returns:
            List[QuestionDraft].
        """
        self._log("DEBUG", "generate_true_false",
                  f"Entered | {len(sentences)} sentences")
        if entities is None:
            entities = []

        drafts: List[QuestionDraft] = []
        used: Set[str] = set()
        factual = self._filter_factual(sentences)

        for idx, sent in enumerate(factual):
            key = sent.lower().strip()
            if key in used:
                continue
            used.add(key)

            doc = docs[idx] if docs and idx < len(docs) else None
            make_true = random.random() < 0.5

            if make_true:
                drafts.append(QuestionDraft(
                    question_type=QUESTION_TYPES.TRUE_FALSE,
                    question_text=f"True or False: {sent}",
                    options=["True", "False"],
                    correct_answer="True",
                    explanation="This statement is TRUE as stated in the text.",
                    hint="Consider whether this matches what you studied.",
                    difficulty=self._diff_tf(sent, True),
                    source_type=SOURCE_TYPES.NLP_GENERATED,
                    confidence_score=0.80,
                ))
            else:
                false_sent = self._make_false(sent, entities, doc)
                if false_sent is not None and false_sent != sent:
                    drafts.append(QuestionDraft(
                        question_type=QUESTION_TYPES.TRUE_FALSE,
                        question_text=f"True or False: {false_sent}",
                        options=["True", "False"],
                        correct_answer="False",
                        explanation=(f'This is FALSE. The correct statement '
                                     f'is: "{sent}"'),
                        hint="Look carefully at the key facts.",
                        difficulty=self._diff_tf(false_sent, False),
                        source_type=SOURCE_TYPES.NLP_GENERATED,
                        confidence_score=0.70,
                    ))

        self._log("DEBUG", "generate_true_false",
                  f"Produced {len(drafts)} questions")
        return drafts

    # ------------------------------------------------------------------ #

    def generate_distractors(
        self,
        correct: str,
        entity_pool: List[str],
    ) -> List[str]:
        """
        Select plausible wrong options for an MCQ (Feature I19).

        Ranks candidates by a composite quality score favouring
        moderate similarity and similar string length to *correct*.

        Args:
            correct:     The correct answer text.
            entity_pool: Candidate distractor texts.

        Returns:
            Up to 5 distractor strings ordered by quality.
        """
        self._log("DEBUG", "generate_distractors",
                  f"Entered | correct='{correct}' pool={len(entity_pool)}")
        if not entity_pool:
            return []

        c_low = correct.lower().strip()
        c_words = set(c_low.split())
        seen: Set[str] = set()
        scored: List[Tuple[str, float]] = []

        for raw in entity_pool:
            e = raw.strip()
            if not e:
                continue
            e_low = e.lower()
            if e_low == c_low or e_low in c_low or c_low in e_low:
                continue
            if e_low in seen:
                continue
            seen.add(e_low)

            e_words = set(e_low.split())
            union = c_words | e_words
            overlap = len(c_words & e_words) / len(union) if union else 0.0
            if overlap > 0.7:
                continue

            len_ratio = (min(len(correct), len(e))
                         / max(len(correct), len(e), 1))
            quality = 0.3 * overlap + 0.4 * len_ratio + 0.3 * (1 - overlap)
            scored.append((e, quality))

        scored.sort(key=lambda x: x[1], reverse=True)
        result = [t for t, _ in scored[:5]]
        self._log("DEBUG", "generate_distractors",
                  f"Selected {len(result)} distractors")
        return result

    # ================================================================== #
    #  PRIVATE — text extraction & ranking                                 #
    # ================================================================== #

    def _combine_blocks(self, blocks: List[Dict[str, Any]]) -> str:
        """Join content_text values from *blocks* with paragraph breaks."""
        parts: List[str] = []
        for b in blocks:
            t = b.get("content_text", "")
            if t and t.strip():
                parts.append(t.strip())
        return "\n\n".join(parts)

    def _split_sentences(self, text: str) -> List[str]:
        """Sentence-segment *text* via spaCy, with regex fallback."""
        if self._ensure_nlp() and self._nlp is not None:
            try:
                doc = self._nlp(text[:100_000])
                return [s.text.strip() for s in doc.sents if s.text.strip()]
            except Exception as exc:
                self._log("WARNING", "_split_sentences",
                          f"spaCy segmentation failed: {exc}")
        return self._regex_split(text)

    @staticmethod
    def _regex_split(text: str) -> List[str]:
        """Naive sentence splitter for environments without spaCy."""
        raw = re.split(r"(?<=[.!?])\s+", text)
        return [re.sub(r"\s+", " ", s.strip())
                for s in raw if len(s.strip()) > 10]

    def _tfidf_rank(
        self, sents: List[str],
    ) -> List[Tuple[str, float]]:
        """Score sentences by the sum of their TF-IDF vector entries."""
        if len(sents) < 2:
            return [(s, 1.0) for s in sents]
        vec = TfidfVectorizer(
            stop_words="english", max_features=5000, ngram_range=(1, 2))
        try:
            mat = vec.fit_transform(sents)
        except ValueError:
            return [(s, 1.0) for s in sents]
        scores: List[float] = mat.sum(axis=1).A1.tolist()
        paired = list(zip(sents, scores))
        paired.sort(key=lambda x: x[1], reverse=True)
        return paired

    def _heuristic_rank(self, sents: List[str]) -> List[str]:
        """Position + pattern-based ranking when TF-IDF is unavailable."""
        total = max(len(sents), 1)
        scored: List[Tuple[str, float]] = []
        for i, s in enumerate(sents):
            sc = (1.0 - i / total) * 0.30
            ln = len(s)
            if 50 <= ln <= 200:
                sc += 0.30
            elif 30 <= ln <= 300:
                sc += 0.15
            if re.search(
                r"\b(is|are|was|were)\s+(defined as|known as|a|an|the)\b",
                s, re.I,
            ):
                sc += 0.40
            if re.search(r"\d+", s):
                sc += 0.10
            words = s.split()
            if any(w[0].isupper() for w in words[1:] if w):
                sc += 0.15
            scored.append((s, sc))
        scored.sort(key=lambda x: x[1], reverse=True)
        keep = max(3, int(len(scored) * TFIDF_TOP_RATIO))
        return [s for s, _ in scored[:keep]]

    # ================================================================== #
    #  PRIVATE — entity helpers                                            #
    # ================================================================== #

    def _entities_and_docs(
        self, sents: List[str],
    ) -> Tuple[Dict[str, List[str]], List[str], List[Any]]:
        """Return ``(by_type, flat_list, docs)`` from spaCy NER."""
        by_type: Dict[str, List[str]] = {}
        flat: List[str] = []
        docs: List[Any] = []
        seen: Set[str] = set()

        for s in sents:
            if self._nlp is not None:
                doc = self._nlp(s)
                docs.append(doc)
                for ent in doc.ents:
                    txt = ent.text.strip()
                    if len(txt) < 2:
                        continue
                    low = txt.lower()
                    if low in seen:
                        continue
                    seen.add(low)
                    flat.append(txt)
                    by_type.setdefault(ent.label_, []).append(txt)
            else:
                docs.append(None)

        return by_type, flat, docs

    # ================================================================== #
    #  PRIVATE — fill-blank helpers                                        #
    # ================================================================== #

    @staticmethod
    def _entity_blank(
        sent: str, doc: Any,
    ) -> Optional[Tuple[str, str, str]]:
        """Remove the most significant NER entity → (blanked, answer, hint)."""
        if doc is None:
            return None
        ok = [e for e in doc.ents
              if e.label_ in BLANK_ENTITY_LABELS and len(e.text.strip()) > 1]
        if not ok:
            return None
        chosen = max(ok, key=lambda e: len(e.text))
        answer = chosen.text.strip()
        blanked = sent.replace(answer, "___", 1)
        hint = ENTITY_TYPE_HINTS.get(
            chosen.label_, f"This is a {chosen.label_.lower()}.")
        return blanked, answer, hint

    @staticmethod
    def _noun_blank(
        sent: str, doc: Any,
    ) -> Optional[Tuple[str, str, str]]:
        """Fallback blank from an important noun or proper noun."""
        if doc is not None:
            nouns = [t for t in doc
                     if t.pos_ in BLANK_POS_TAGS
                     and len(t.text) > 2
                     and not t.is_stop and t.is_alpha]
            if nouns:
                ch = max(nouns, key=lambda t: len(t.text))
                return (sent.replace(ch.text, "___", 1),
                        ch.text,
                        f"The answer is a {ch.pos_.lower()}.")

        words = sent.split()
        caps = [w for w in words
                if len(w) > 4 and w[0].isupper() and w.isalpha()]
        if not caps:
            caps = [w for w in words if len(w) > 5 and w.isalpha()]
        if caps:
            pick = random.choice(caps)
            return (sent.replace(pick, "___", 1),
                    pick,
                    f"The answer starts with '{pick[0]}'.")
        return None

    # ================================================================== #
    #  PRIVATE — MCQ noun-chunk fallback                                   #
    # ================================================================== #

    def _mcq_from_nouns(
        self, sent: str, doc: Any, pool: List[str],
    ) -> Optional[QuestionDraft]:
        """Build an MCQ from noun chunks when NER entities are absent."""
        if doc is None:
            return None
        chunks = [c.text.strip() for c in doc.noun_chunks
                  if len(c.text.strip()) > 2
                  and not all(t.is_stop for t in c)]
        if not chunks:
            return None
        target = max(chunks, key=len)
        dist = self.generate_distractors(target, pool + chunks)
        if len(dist) < MIN_DISTRACTORS:
            return None
        q_body = sent.replace(target, "________", 1)
        q_text = (f"What correctly completes the following statement?"
                  f"\n\"{q_body}\"")
        opts = [target] + dist[:3]
        random.shuffle(opts)
        return QuestionDraft(
            question_type=QUESTION_TYPES.MCQ,
            question_text=q_text, options=opts,
            correct_answer=target,
            explanation=f'The complete statement is: "{sent}"',
            hint=f"The answer has {len(target.split())} word(s).",
            difficulty=DIFFICULTY_LEVELS.MEDIUM,
            source_type=SOURCE_TYPES.NLP_GENERATED,
            confidence_score=0.55,
        )

    # ================================================================== #
    #  PRIVATE — True/False helpers                                        #
    # ================================================================== #

    @staticmethod
    def _filter_factual(sents: List[str]) -> List[str]:
        """Keep sentences matching at least one factual pattern."""
        out: List[str] = []
        for s in sents:
            if s.endswith("?") or len(s.split()) < 5:
                continue
            for pat in FACTUAL_PATTERNS:
                if re.search(pat, s, re.I):
                    out.append(s)
                    break
        return out

    def _make_false(
        self, sent: str, entities: List[str], doc: Any,
    ) -> Optional[str]:
        """Apply a random mutation strategy to produce a false sentence."""
        strategies = ["negate", "swap_entity", "swap_number"]
        random.shuffle(strategies)
        for strat in strategies:
            if strat == "negate":
                r = self._negate(sent)
            elif strat == "swap_entity":
                r = self._swap_entity(sent, entities, doc)
            else:
                r = self._swap_number(sent)
            if r is not None and r != sent:
                return r
        # absolute fallback
        return self._negate(sent)

    @staticmethod
    def _negate(sent: str) -> Optional[str]:
        """Insert negation on the first matching verb."""
        for verb, neg in NEGATION_MAP.items():
            pat = r"\b" + re.escape(verb) + r"\b"
            if re.search(pat, sent, re.I):
                return re.sub(pat, neg, sent, count=1, flags=re.I)
        return None

    @staticmethod
    def _swap_entity(
        sent: str, entities: List[str], doc: Any,
    ) -> Optional[str]:
        """Replace one entity with a random different entity."""
        if doc is not None:
            targets = [e.text for e in doc.ents if len(e.text) > 1]
        else:
            targets = [w for w in sent.split()
                       if w[0].isupper() and len(w) > 2 and w.isalpha()]
        if not targets:
            return None
        pick = random.choice(targets)
        alts = [e for e in entities
                if e.lower() != pick.lower() and len(e) > 1]
        if not alts:
            return None
        return sent.replace(pick, random.choice(alts), 1)

    @staticmethod
    def _swap_number(sent: str) -> Optional[str]:
        """Replace a number with a plausibly wrong number."""
        nums = re.findall(r"\b(\d+(?:\.\d+)?)\b", sent)
        if not nums:
            return None
        pick = random.choice(nums)
        try:
            n = float(pick)
            factor = random.choice([0.5, 0.8, 1.2, 1.5, 2.0])
            new_val = n * factor
            if "." not in pick:
                new_val = int(new_val)
                if new_val == int(n):
                    new_val = int(n) + random.randint(1, 5)
            return sent.replace(pick, str(new_val), 1)
        except (ValueError, TypeError):
            return None

    # ================================================================== #
    #  PRIVATE — Short Answer generator                                    #
    # ================================================================== #

    def _gen_short_answer(
        self,
        sentences: List[str],
        entities: Optional[List[str]] = None,
        docs: Optional[List[Any]] = None,
    ) -> List[QuestionDraft]:
        """Create short-answer questions from definition-style sentences."""
        self._log("DEBUG", "_gen_short_answer",
                  f"Entered | {len(sentences)} sentences")
        drafts: List[QuestionDraft] = []
        used: Set[str] = set()

        for sent in sentences:
            for pattern, template in DEFINITION_PATTERNS:
                m = re.match(pattern, sent, re.I)
                if m is None:
                    continue
                groups = m.groups()
                try:
                    q_text = template.format(*groups)
                except (IndexError, KeyError):
                    continue
                q_key = q_text.lower()
                if q_key in used:
                    continue
                used.add(q_key)

                answer = groups[-1].rstrip(".").strip() if groups else sent
                drafts.append(QuestionDraft(
                    question_type=QUESTION_TYPES.SHORT_ANSWER,
                    question_text=q_text,
                    correct_answer=answer,
                    explanation=f'From the text: "{sent}"',
                    hint=f"The answer has {len(answer.split())} word(s).",
                    difficulty=DIFFICULTY_LEVELS.MEDIUM,
                    source_type=SOURCE_TYPES.NLP_GENERATED,
                    confidence_score=0.65,
                ))
                break  # one question per sentence

        self._log("DEBUG", "_gen_short_answer",
                  f"Produced {len(drafts)} questions")
        return drafts

    # ================================================================== #
    #  PRIVATE — difficulty & confidence estimators                        #
    # ================================================================== #

    @staticmethod
    def _diff_blank(answer: str, sent: str) -> str:
        """Heuristic difficulty for fill-blank based on lengths."""
        aw = len(answer.split())
        sw = len(sent.split())
        if aw == 1 and sw < 15:
            return DIFFICULTY_LEVELS.EASY
        if aw >= 3 or sw > 25:
            return DIFFICULTY_LEVELS.HARD
        return DIFFICULTY_LEVELS.MEDIUM

    @staticmethod
    def _diff_mcq(correct: str, distractors: List[str]) -> str:
        """Heuristic difficulty for MCQ based on distractor overlap."""
        if not distractors:
            return DIFFICULTY_LEVELS.EASY
        c_w = set(correct.lower().split())
        avg = 0.0
        for d in distractors:
            dw = set(d.lower().split())
            u = c_w | dw
            avg += (len(c_w & dw) / len(u)) if u else 0.0
        avg /= len(distractors)
        if avg > 0.4:
            return DIFFICULTY_LEVELS.HARD
        if avg > 0.15:
            return DIFFICULTY_LEVELS.MEDIUM
        return DIFFICULTY_LEVELS.EASY

    @staticmethod
    def _diff_tf(sent: str, is_true: bool) -> str:
        """Heuristic difficulty for True/False."""
        wc = len(sent.split())
        if not is_true:
            return DIFFICULTY_LEVELS.HARD if wc > 20 else DIFFICULTY_LEVELS.MEDIUM
        if wc < 12:
            return DIFFICULTY_LEVELS.EASY
        if wc > 25:
            return DIFFICULTY_LEVELS.HARD
        return DIFFICULTY_LEVELS.MEDIUM

    @staticmethod
    def _conf_blank(answer: str, sent: str, doc: Any) -> float:
        """Confidence score for a fill-blank question (0.0–1.0)."""
        sc = 0.50
        if doc is not None:
            for e in doc.ents:
                if e.text == answer:
                    sc += 0.30
                    break
        if len(answer.split()) > 3:
            sc -= 0.10
        if sent and sent[0].isupper() and sent[-1] in ".!?":
            sc += 0.10
        return max(0.10, min(sc, 1.0))

    @staticmethod
    def _conf_mcq(correct: str, dist: List[str], sent: str) -> float:
        """Confidence score for an MCQ question (0.0–1.0)."""
        sc = 0.50
        if len(dist) >= 3:
            sc += 0.20
        if correct and correct[0].isupper():
            sc += 0.10
        if len(sent.split()) >= 8:
            sc += 0.10
        return max(0.10, min(sc, 1.0))

    # ================================================================== #
    #  PRIVATE — utility / structural helpers                              #
    # ================================================================== #

    @staticmethod
    def _distribute_counts(types: List[str], total: int) -> Dict[str, int]:
        """Divide *total* as evenly as possible across *types*."""
        if not types:
            return {}
        base, rem = divmod(total, len(types))
        return {t: base + (1 if i < rem else 0)
                for i, t in enumerate(types)}

    @staticmethod
    def _build_block_map(
        blocks: List[Dict[str, Any]],
        sentences: List[str],
    ) -> Dict[str, Dict[str, Any]]:
        """Map each key sentence back to its originating content block."""
        mp: Dict[str, Dict[str, Any]] = {}
        for b in blocks:
            txt = b.get("content_text", "")
            for s in sentences:
                if s in txt:
                    mp[s] = {
                        "content_id": b.get("id"),
                        "subtopic_id": b.get("subtopic_id"),
                        "page_number": b.get("page_number"),
                    }
        return mp

    @staticmethod
    def _assign_sources(
        drafts: List[QuestionDraft],
        bmap: Dict[str, Dict[str, Any]],
    ) -> None:
        """Attach source content-block metadata to each draft in-place."""
        for d in drafts:
            clean_q = d.question_text.replace("___", "").replace(
                "________", "").strip()
            for sent, src in bmap.items():
                prefix = sent[:50]
                if (prefix in d.question_text
                        or prefix in d.explanation
                        or clean_q[:40] in sent):
                    d.source_content_id = src.get("content_id")
                    d.source_page = src.get("page_number")
                    break

    @staticmethod
    def _apply_difficulty(
        drafts: List[QuestionDraft], target: str,
    ) -> List[QuestionDraft]:
        """Sort drafts so matching-difficulty items appear first."""
        if target == "all":
            return drafts
        match = [d for d in drafts if d.difficulty == target]
        rest = [d for d in drafts if d.difficulty != target]
        for d in rest:
            d.difficulty = target
        return match + rest

    @staticmethod
    def _deduplicate(drafts: List[QuestionDraft]) -> List[QuestionDraft]:
        """Remove drafts whose normalised question text hashes collide."""
        seen: Set[str] = set()
        out: List[QuestionDraft] = []
        for d in drafts:
            norm = re.sub(r"\s+", " ", d.question_text.lower().strip())
            h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
            if h not in seen:
                seen.add(h)
                out.append(d)
        return out