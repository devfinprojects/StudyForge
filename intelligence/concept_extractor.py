"""
StudyForge — Intelligence: Concept Extractor Module (M17)

Purpose:
    Extracts key concepts, definitions, formulas, key terms, and principles
    from content blocks using spaCy NLP and pattern matching. Also provides
    auto-tagging of headings for import-time topic/subtopic detection.

Dependencies:
    - M05: knowledge_manager (content access)
    - M20: db_manager (database queries)
    - M03: constants (enums, thresholds, content types)
    - M32: logger (centralized logging)

Features Implemented:
    - I13: Auto-Tagging on Import
    - I22: Concept Extractor

Layer: Intelligence (Level 5)
"""

import hashlib
import json
import re
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from config.constants import (
    MODULE_NAMES,
    CONTENT_TYPES,
    TABLE_NAMES,
)

MODULE_NAME = "concept_extractor"


# ---------------------------------------------------------------------------
# Result dataclass (standardized return)
# ---------------------------------------------------------------------------

@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------

@dataclass
class Concept:
    """Represents an extracted concept."""
    concept_type: str       # definition / formula / key_term / principle
    term: str               # The concept name or term
    definition: str         # The concept explanation or formula text
    source_content_id: Optional[int] = None
    source_book_id: Optional[int] = None
    source_page: Optional[int] = None
    confidence: float = 0.0  # Extraction confidence 0.0-1.0


@dataclass
class HeadingInfo:
    """Represents a detected heading in content."""
    text: str
    level: int              # 1 = top (chapter/topic), 2 = section (subtopic)
    position: int           # Position index in block list
    block_ids: List[int] = field(default_factory=list)
    detection_method: str = ""  # caps / numbered / markdown / font


# ---------------------------------------------------------------------------
# Concept Extractor class
# ---------------------------------------------------------------------------

class ConceptExtractor:
    """
    Extracts key concepts, definitions, formulas, and key terms from
    study content. Also detects heading patterns for auto-tagging
    imported content into topic/subtopic hierarchies.

    Uses spaCy NLP for entity recognition and sentence parsing,
    with regex-based pattern matching as a complementary method.
    """

    def __init__(self, db_manager, logger):
        """
        Initialize the ConceptExtractor.

        Args:
            db_manager: Instance of DBManager (M20) for database access.
            logger: Instance of AppLogger (M32) for logging.
        """
        self._db = db_manager
        self._logger = logger
        self._nlp = None
        self._nlp_loaded = False
        self._nlp_load_attempted = False

        # Definition patterns (regex)
        self._definition_patterns = [
            # "X is defined as Y"
            re.compile(
                r'([A-Z][^.]{2,60}?)\s+(?:is|are)\s+defined\s+as\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X refers to Y"
            re.compile(
                r'([A-Z][^.]{2,60}?)\s+refers?\s+to\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X is the Y"
            re.compile(
                r'([A-Z][^.]{2,60}?)\s+(?:is|are)\s+(?:the|a|an)\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X means Y"
            re.compile(
                r'([A-Z][^.]{2,60}?)\s+means?\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X can be described as Y"
            re.compile(
                r'([A-Z][^.]{2,60}?)\s+can\s+be\s+described\s+as\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X, which is Y"
            re.compile(
                r'([A-Z][^.]{2,60}?),\s+which\s+(?:is|are)\s+(.+?)[,.]',
                re.IGNORECASE
            ),
            # "X: Y" (colon-based definition)
            re.compile(
                r'^([A-Z][^:]{2,60}?):\s+(.{15,}?)[.]',
                re.MULTILINE
            ),
            # "The term X refers to Y"
            re.compile(
                r'[Tt]he\s+(?:term|concept|word)\s+["\']?'
                r'([^"\']{2,60}?)["\']?\s+refers?\s+to\s+(.+?)[.]',
                re.IGNORECASE
            ),
            # "X is known as Y" (reversed)
            re.compile(
                r'(.{10,80}?)\s+(?:is|are)\s+known\s+as\s+'
                r'([A-Z][^.]{2,60}?)[.]',
                re.IGNORECASE
            ),
        ]

        # Formula patterns
        self._formula_patterns = [
            # Basic equation: X = Y
            re.compile(
                r'([A-Za-z_]\w*)\s*=\s*([^=\n]{3,80})',
            ),
            # Common math expressions
            re.compile(
                r'(?:formula|equation|expression)[\s:]+(.{5,120})',
                re.IGNORECASE
            ),
            # Patterns with mathematical operators
            re.compile(
                r'([A-Za-z]\w*\s*[=<>≤≥±×÷∑∫∏√]\s*[^.\n]{3,80})',
            ),
            # Parenthetical formula labels
            re.compile(
                r'\((?:eq(?:uation)?|formula)\s*\.?\s*\d*\)\s*(.{5,120})',
                re.IGNORECASE
            ),
        ]

        # Heading patterns for auto-tagging
        self._heading_patterns = {
            "numbered_chapter": re.compile(
                r'^(?:Chapter|CHAPTER|Ch\.?)\s*(\d+)\s*[:.]\s*(.+)$',
                re.MULTILINE
            ),
            "numbered_section": re.compile(
                r'^(\d+(?:\.\d+)?)\s+([A-Z][^\n]{3,80})$',
                re.MULTILINE
            ),
            "all_caps": re.compile(
                r'^([A-Z][A-Z\s]{4,60})$',
                re.MULTILINE
            ),
            "markdown_h1": re.compile(
                r'^#\s+(.+)$',
                re.MULTILINE
            ),
            "markdown_h2": re.compile(
                r'^##\s+(.+)$',
                re.MULTILINE
            ),
            "markdown_h3": re.compile(
                r'^###\s+(.+)$',
                re.MULTILINE
            ),
            "underlined_double": re.compile(
                r'^(.+)\n={3,}$',
                re.MULTILINE
            ),
            "underlined_single": re.compile(
                r'^(.+)\n-{3,}$',
                re.MULTILINE
            ),
            "bold_heading": re.compile(
                r'^\*\*(.+?)\*\*\s*$',
                re.MULTILINE
            ),
            "roman_numeral": re.compile(
                r'^(?:(?:I{1,3}|IV|V(?:I{0,3})?|IX|X)\.)?\s+'
                r'([A-Z][^\n]{3,60})$',
                re.MULTILINE
            ),
        }

        # Principle patterns
        self._principle_patterns = [
            re.compile(
                r'(?:principle|law|theorem|rule|axiom|postulate)\s+(?:of\s+)?'
                r'([A-Z][^.]{2,60}?)(?:\s+states?\s+that)?\s*[:.]\s*(.+?)[.]',
                re.IGNORECASE
            ),
            re.compile(
                r"([A-Z][^.]{2,40}?)'s\s+(?:law|principle|theorem|rule)"
                r'\s*[:.]\s*(.+?)[.]',
                re.IGNORECASE
            ),
            re.compile(
                r'(?:According\s+to|By)\s+(?:the\s+)?'
                r'([A-Z][^,]{2,40}?)(?:\s+(?:law|principle|theorem))?,\s*(.+?)[.]',
                re.IGNORECASE
            ),
        ]

        self._logger.log(
            "DEBUG", MODULE_NAME, "__init__",
            "ConceptExtractor initialized"
        )

    # -------------------------------------------------------------------
    # spaCy Loading
    # -------------------------------------------------------------------

    def _ensure_nlp_loaded(self) -> bool:
        """
        Lazy-load spaCy NLP model.

        Returns:
            True if model is loaded successfully, False otherwise.
        """
        if self._nlp_loaded:
            return True

        if self._nlp_load_attempted:
            return False

        self._nlp_load_attempted = True

        try:
            import spacy
            self._nlp = spacy.load("en_core_web_sm")
            self._nlp_loaded = True
            self._logger.log(
                "INFO", MODULE_NAME, "_ensure_nlp_loaded",
                "spaCy model 'en_core_web_sm' loaded successfully"
            )
            return True
        except ImportError:
            self._logger.log(
                "WARNING", MODULE_NAME, "_ensure_nlp_loaded",
                "spaCy not installed. NLP features will use regex fallback. "
                "Install with: pip install spacy && "
                "python -m spacy download en_core_web_sm"
            )
            return False
        except OSError:
            self._logger.log(
                "WARNING", MODULE_NAME, "_ensure_nlp_loaded",
                "spaCy model 'en_core_web_sm' not found. "
                "Run: python -m spacy download en_core_web_sm"
            )
            return False
        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "_ensure_nlp_loaded",
                f"Error loading spaCy: {e}",
                {"traceback": traceback.format_exc()}
            )
            return False

    # -------------------------------------------------------------------
    # I22: Concept Extraction from Subtopic
    # -------------------------------------------------------------------

    def extract_concepts(self, subtopic_id: int) -> Result:
        """
        Extract concepts from all content blocks in a subtopic.

        Extracts definitions, formulas, key terms, and principles.
        Stores results in the concepts table with deduplication.

        Args:
            subtopic_id: The subtopic to extract concepts from.

        Returns:
            Result with data=List[Concept] of newly extracted concepts.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "extract_concepts",
            f"Entered with subtopic_id={subtopic_id}"
        )
        try:
            # Fetch content blocks for this subtopic
            query = """
                SELECT id, content_text, content_type, page_number
                FROM content_blocks
                WHERE subtopic_id = ?
                  AND content_type = 'text'
                  AND LENGTH(content_text) > 20
                ORDER BY sort_order, id
            """
            rows = self._db.fetch_all(query, (subtopic_id,))
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "extract_concepts",
                    f"No content blocks found for subtopic {subtopic_id}"
                )
                return Result(
                    success=True,
                    data=[],
                    warnings=["No content blocks found for extraction"]
                )

            # Also get source book info if available
            book_query = """
                SELECT DISTINCT cb.source_file_id, lb.id AS book_id
                FROM content_blocks cb
                LEFT JOIN import_history ih ON cb.source_file_id = ih.id
                LEFT JOIN library_books lb ON lb.file_path = ih.file_path
                WHERE cb.subtopic_id = ?
                  AND cb.source_file_id IS NOT NULL
                LIMIT 1
            """
            book_row = self._db.fetch_one(book_query, (subtopic_id,))
            source_book_id = (
                book_row["book_id"]
                if book_row and book_row.get("book_id")
                else None
            )

            # Extract concepts from each block
            all_concepts: List[Concept] = []
            for row in rows:
                block_id = row["id"]
                text = row["content_text"] or ""
                page_num = row.get("page_number")

                if len(text.strip()) < 20:
                    continue

                block_concepts = self.extract_from_text(text)
                for concept in block_concepts:
                    concept.source_content_id = block_id
                    concept.source_book_id = source_book_id
                    concept.source_page = page_num

                all_concepts.extend(block_concepts)

            # Deduplicate and store
            stored_count = 0
            skipped_count = 0
            new_concepts: List[Dict] = []

            for concept in all_concepts:
                # Compute concept hash for dedup
                hash_input = f"{concept.term.lower().strip()}|{concept.concept_type}"
                concept_hash = hashlib.sha256(
                    hash_input.encode("utf-8")
                ).hexdigest()

                # Check for existing
                existing = self._db.fetch_one(
                    "SELECT id FROM concepts WHERE concept_hash = ?",
                    (concept_hash,)
                )
                if existing:
                    skipped_count += 1
                    continue

                # Insert new concept
                now_ts = datetime.now().isoformat()
                insert_query = """
                    INSERT INTO concepts
                        (subtopic_id, concept_type, term, definition,
                         source_content_id, source_book_id, source_page,
                         concept_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
                insert_result = self._db.execute(
                    insert_query,
                    (
                        subtopic_id,
                        concept.concept_type,
                        concept.term,
                        concept.definition,
                        concept.source_content_id,
                        concept.source_book_id,
                        concept.source_page,
                        concept_hash,
                        now_ts,
                    )
                )

                if insert_result and insert_result.success:
                    stored_count += 1
                    new_concepts.append({
                        "concept_type": concept.concept_type,
                        "term": concept.term,
                        "definition": concept.definition,
                        "source_content_id": concept.source_content_id,
                        "source_page": concept.source_page,
                        "confidence": concept.confidence,
                    })
                else:
                    self._logger.log(
                        "WARNING", MODULE_NAME, "extract_concepts",
                        f"Failed to insert concept '{concept.term}'"
                    )

            self._logger.log(
                "INFO", MODULE_NAME, "extract_concepts",
                f"Concept extraction for subtopic {subtopic_id}: "
                f"found={len(all_concepts)}, stored={stored_count}, "
                f"skipped_duplicates={skipped_count}"
            )

            return Result(
                success=True,
                data=new_concepts,
                warnings=(
                    [f"Skipped {skipped_count} duplicate concepts"]
                    if skipped_count > 0 else []
                ),
            )

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "extract_concepts",
                f"Error extracting concepts: {e}",
                {"traceback": traceback.format_exc()}
            )
            return Result(
                success=False,
                error=str(e),
                error_code="CONCEPT_EXTRACTION_ERROR"
            )

    # -------------------------------------------------------------------
    # I22: Extract from Arbitrary Text
    # -------------------------------------------------------------------

    def extract_from_text(self, text: str) -> List[Concept]:
        """
        Extract concepts from arbitrary text.

        Combines regex pattern matching with spaCy NLP (if available)
        to extract definitions, formulas, key terms, and principles.

        Args:
            text: The text to extract concepts from.

        Returns:
            List of Concept objects extracted from the text.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "extract_from_text",
            f"Entered with text_len={len(text)}"
        )
        try:
            if not text or len(text.strip()) < 20:
                return []

            concepts: List[Concept] = []
            seen_terms: Set[str] = set()

            # Extract definitions (regex)
            definitions = self._extract_definitions(text)
            for term, defn, confidence in definitions:
                normalized = term.lower().strip()
                if normalized not in seen_terms and len(normalized) > 1:
                    seen_terms.add(normalized)
                    concepts.append(Concept(
                        concept_type="definition",
                        term=term.strip(),
                        definition=defn.strip(),
                        confidence=confidence,
                    ))

            # Extract formulas (regex)
            formulas = self._extract_formulas(text)
            for term, formula_text, confidence in formulas:
                normalized = term.lower().strip()
                if normalized not in seen_terms and len(normalized) > 1:
                    seen_terms.add(normalized)
                    concepts.append(Concept(
                        concept_type="formula",
                        term=term.strip(),
                        definition=formula_text.strip(),
                        confidence=confidence,
                    ))

            # Extract principles (regex)
            principles = self._extract_principles(text)
            for term, statement, confidence in principles:
                normalized = term.lower().strip()
                if normalized not in seen_terms and len(normalized) > 1:
                    seen_terms.add(normalized)
                    concepts.append(Concept(
                        concept_type="principle",
                        term=term.strip(),
                        definition=statement.strip(),
                        confidence=confidence,
                    ))

            # Extract key terms using spaCy NER
            if self._ensure_nlp_loaded():
                key_terms = self._extract_key_terms_nlp(text)
                for term, context, confidence in key_terms:
                    normalized = term.lower().strip()
                    if normalized not in seen_terms and len(normalized) > 1:
                        seen_terms.add(normalized)
                        concepts.append(Concept(
                            concept_type="key_term",
                            term=term.strip(),
                            definition=context.strip(),
                            confidence=confidence,
                        ))
            else:
                # Fallback: extract key terms via regex heuristics
                key_terms_fb = self._extract_key_terms_regex(text)
                for term, context, confidence in key_terms_fb:
                    normalized = term.lower().strip()
                    if normalized not in seen_terms and len(normalized) > 1:
                        seen_terms.add(normalized)
                        concepts.append(Concept(
                            concept_type="key_term",
                            term=term.strip(),
                            definition=context.strip(),
                            confidence=confidence,
                        ))

            self._logger.log(
                "DEBUG", MODULE_NAME, "extract_from_text",
                f"Extracted {len(concepts)} concepts "
                f"(defs={sum(1 for c in concepts if c.concept_type == 'definition')}, "
                f"formulas={sum(1 for c in concepts if c.concept_type == 'formula')}, "
                f"principles={sum(1 for c in concepts if c.concept_type == 'principle')}, "
                f"terms={sum(1 for c in concepts if c.concept_type == 'key_term')})"
            )
            return concepts

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "extract_from_text",
                f"Error extracting from text: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # I13: Auto-Tag Headings
    # -------------------------------------------------------------------

    def auto_tag_headings(
        self, content_blocks: List[Dict]
    ) -> List[Dict[str, Any]]:
        """
        Detect heading patterns in content blocks for auto-tagging.

        Analyzes text for chapter headings (→ Topics) and section
        headings (→ Subtopics). Returns a structured list of detected
        headings with their associated content block IDs.

        Args:
            content_blocks: List of dicts with keys:
                - id: int (block ID, can be temporary)
                - content_text: str
                - page_number: int (optional)

        Returns:
            List of dicts with structure:
            {
                "heading": str,
                "level": int (1=topic, 2=subtopic),
                "block_index": int,
                "block_ids": List[int],
                "detection_method": str,
            }
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "auto_tag_headings",
            f"Entered with {len(content_blocks)} content blocks"
        )
        try:
            if not content_blocks:
                return []

            headings: List[Dict[str, Any]] = []
            heading_indices: Set[int] = set()

            # Pass 1: Detect headings in each block
            for idx, block in enumerate(content_blocks):
                text = block.get("content_text", "") or ""
                if not text.strip():
                    continue

                # Check each heading pattern
                detected = self._detect_heading_in_text(text, idx)
                if detected:
                    headings.append(detected)
                    heading_indices.add(idx)

            if not headings:
                # Fallback: try to detect headings from first line of blocks
                for idx, block in enumerate(content_blocks):
                    text = block.get("content_text", "") or ""
                    lines = text.strip().split("\n")
                    if lines:
                        first_line = lines[0].strip()
                        if self._is_likely_heading(first_line):
                            headings.append({
                                "heading": first_line,
                                "level": 2,
                                "block_index": idx,
                                "block_ids": [],
                                "detection_method": "heuristic",
                            })
                            heading_indices.add(idx)

            if not headings:
                self._logger.log(
                    "INFO", MODULE_NAME, "auto_tag_headings",
                    "No headings detected in content blocks"
                )
                return []

            # Sort headings by their position
            headings.sort(key=lambda h: h["block_index"])

            # Assign level 1 (topic) to prominent headings
            self._assign_heading_levels(headings)

            # Pass 2: Assign content blocks to their nearest heading
            for i, heading in enumerate(headings):
                start_idx = heading["block_index"]
                # End is just before the next heading
                if i + 1 < len(headings):
                    end_idx = headings[i + 1]["block_index"]
                else:
                    end_idx = len(content_blocks)

                # Collect block IDs between this heading and next
                block_ids = []
                for j in range(start_idx, end_idx):
                    if j not in heading_indices or j == start_idx:
                        block_item = content_blocks[j]
                        bid = block_item.get("id")
                        if bid is not None:
                            block_ids.append(bid)

                heading["block_ids"] = block_ids

            self._logger.log(
                "INFO", MODULE_NAME, "auto_tag_headings",
                f"Detected {len(headings)} headings "
                f"(level1={sum(1 for h in headings if h['level'] == 1)}, "
                f"level2={sum(1 for h in headings if h['level'] == 2)})"
            )
            return headings

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "auto_tag_headings",
                f"Error detecting headings: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Private: Definition Extraction
    # -------------------------------------------------------------------

    def _extract_definitions(
        self, text: str
    ) -> List[Tuple[str, str, float]]:
        """
        Extract definition-style concepts from text using regex patterns.

        Args:
            text: Source text.

        Returns:
            List of (term, definition, confidence) tuples.
        """
        definitions: List[Tuple[str, str, float]] = []
        seen: Set[str] = set()

        for pattern in self._definition_patterns:
            matches = pattern.finditer(text)
            for match in matches:
                groups = match.groups()
                if len(groups) >= 2:
                    term = groups[0].strip()
                    defn = groups[1].strip()

                    # Validate extraction quality
                    if not self._is_valid_term(term):
                        continue
                    if len(defn) < 10:
                        continue
                    if len(defn) > 500:
                        defn = defn[:500] + "..."

                    normalized = term.lower()
                    if normalized in seen:
                        continue
                    seen.add(normalized)

                    # Confidence based on pattern specificity
                    confidence = 0.7
                    if "defined as" in match.group().lower():
                        confidence = 0.9
                    elif "refers to" in match.group().lower():
                        confidence = 0.85
                    elif "means" in match.group().lower():
                        confidence = 0.8

                    definitions.append((term, defn, confidence))

        return definitions

    # -------------------------------------------------------------------
    # Private: Formula Extraction
    # -------------------------------------------------------------------

    def _extract_formulas(
        self, text: str
    ) -> List[Tuple[str, str, float]]:
        """
        Extract formula-style concepts from text using regex patterns.

        Args:
            text: Source text.

        Returns:
            List of (term, formula_text, confidence) tuples.
        """
        formulas: List[Tuple[str, str, float]] = []
        seen: Set[str] = set()

        # Look for labeled formulas
        for pattern in self._formula_patterns:
            matches = pattern.finditer(text)
            for match in matches:
                groups = match.groups()
                if len(groups) >= 1:
                    formula_text = groups[0].strip()

                    # Determine if this looks like a real formula
                    if not self._looks_like_formula(formula_text):
                        continue

                    # Extract term name
                    if len(groups) >= 2:
                        term = groups[0].strip()
                        formula_text = groups[1].strip()
                    else:
                        # Try to extract variable name from equation
                        term = self._extract_formula_name(
                            formula_text, text, match.start()
                        )

                    if not term or len(term) < 1:
                        term = formula_text[:30]

                    normalized = term.lower()
                    if normalized in seen:
                        continue
                    seen.add(normalized)

                    confidence = 0.6
                    if "=" in formula_text:
                        confidence = 0.75
                    if re.search(
                        r'formula|equation', text[max(0, match.start() - 50):match.start()],
                        re.IGNORECASE
                    ):
                        confidence = 0.85

                    formulas.append((term, formula_text, confidence))

        return formulas

    # -------------------------------------------------------------------
    # Private: Principle Extraction
    # -------------------------------------------------------------------

    def _extract_principles(
        self, text: str
    ) -> List[Tuple[str, str, float]]:
        """
        Extract principles, laws, and theorems from text.

        Args:
            text: Source text.

        Returns:
            List of (term, statement, confidence) tuples.
        """
        principles: List[Tuple[str, str, float]] = []
        seen: Set[str] = set()

        for pattern in self._principle_patterns:
            matches = pattern.finditer(text)
            for match in matches:
                groups = match.groups()
                if len(groups) >= 2:
                    term = groups[0].strip()
                    statement = groups[1].strip()

                    if not self._is_valid_term(term):
                        continue
                    if len(statement) < 10:
                        continue
                    if len(statement) > 500:
                        statement = statement[:500] + "..."

                    normalized = term.lower()
                    if normalized in seen:
                        continue
                    seen.add(normalized)

                    confidence = 0.75
                    match_lower = match.group().lower()
                    if "law" in match_lower:
                        confidence = 0.85
                    elif "theorem" in match_lower:
                        confidence = 0.85
                    elif "principle" in match_lower:
                        confidence = 0.8

                    principles.append((term, statement, confidence))

        return principles

    # -------------------------------------------------------------------
    # Private: Key Term Extraction (spaCy)
    # -------------------------------------------------------------------

    def _extract_key_terms_nlp(
        self, text: str
    ) -> List[Tuple[str, str, float]]:
        """
        Extract key terms using spaCy NER and noun chunk analysis.

        Args:
            text: Source text.

        Returns:
            List of (term, context_sentence, confidence) tuples.
        """
        if not self._nlp:
            return []

        key_terms: List[Tuple[str, str, float]] = []
        seen: Set[str] = set()

        try:
            # Process with spaCy (limit text length for performance)
            max_chars = 50000
            process_text = text[:max_chars] if len(text) > max_chars else text
            doc = self._nlp(process_text)

            # Extract named entities
            for ent in doc.ents:
                if ent.label_ in (
                    "PERSON", "ORG", "GPE", "DATE", "CARDINAL",
                    "MONEY", "PERCENT", "TIME", "ORDINAL"
                ):
                    # Skip common entity types not useful as study concepts
                    continue

                term = ent.text.strip()
                if len(term) < 2 or len(term) > 60:
                    continue

                normalized = term.lower()
                if normalized in seen:
                    continue
                seen.add(normalized)

                # Get the sentence containing this entity
                context = ""
                for sent in doc.sents:
                    if ent.start >= sent.start and ent.end <= sent.end:
                        context = sent.text.strip()
                        break

                if not context:
                    context = text[
                        max(0, ent.start_char - 50):
                        min(len(text), ent.end_char + 100)
                    ].strip()

                confidence = 0.6
                if ent.label_ in ("WORK_OF_ART", "EVENT", "LAW"):
                    confidence = 0.75
                elif ent.label_ in ("PRODUCT", "NORP", "FAC"):
                    confidence = 0.65

                key_terms.append((term, context, confidence))

            # Extract significant noun chunks
            noun_chunks_seen: Set[str] = set()
            for chunk in doc.noun_chunks:
                # Filter to meaningful multi-word noun phrases
                chunk_text = chunk.text.strip()
                if len(chunk_text.split()) < 2:
                    continue
                if len(chunk_text) < 4 or len(chunk_text) > 60:
                    continue

                normalized = chunk_text.lower()
                if normalized in seen or normalized in noun_chunks_seen:
                    continue

                # Check if the chunk root is a significant word
                if chunk.root.pos_ not in ("NOUN", "PROPN"):
                    continue
                if chunk.root.is_stop:
                    continue

                noun_chunks_seen.add(normalized)

                # Count occurrences for importance
                count = process_text.lower().count(normalized)
                if count < 2:
                    continue

                # Get context sentence
                context = ""
                for sent in doc.sents:
                    if chunk.start >= sent.start and chunk.end <= sent.end:
                        context = sent.text.strip()
                        break

                if not context:
                    context = chunk_text

                confidence = min(0.5 + (count * 0.05), 0.85)
                seen.add(normalized)
                key_terms.append((chunk_text, context, confidence))

            # Limit to top terms
            key_terms.sort(key=lambda x: x[2], reverse=True)
            return key_terms[:30]

        except Exception as e:
            self._logger.log(
                "WARNING", MODULE_NAME, "_extract_key_terms_nlp",
                f"spaCy extraction error: {e}"
            )
            return []

    # -------------------------------------------------------------------
    # Private: Key Term Extraction (Regex Fallback)
    # -------------------------------------------------------------------

    def _extract_key_terms_regex(
        self, text: str
    ) -> List[Tuple[str, str, float]]:
        """
        Extract key terms using regex heuristics when spaCy is unavailable.

        Looks for:
        - Capitalized multi-word phrases
        - Bold/italic marked terms
        - Terms in quotes
        - Frequently repeated technical-looking words

        Args:
            text: Source text.

        Returns:
            List of (term, context_sentence, confidence) tuples.
        """
        key_terms: List[Tuple[str, str, float]] = []
        seen: Set[str] = set()

        # Pattern: capitalized multi-word terms (likely proper nouns/concepts)
        cap_pattern = re.compile(
            r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b'
        )
        for match in cap_pattern.finditer(text):
            term = match.group(1).strip()
            if len(term) < 4 or len(term) > 60:
                continue

            normalized = term.lower()
            if normalized in seen:
                continue
            seen.add(normalized)

            # Get surrounding context
            start = max(0, match.start() - 50)
            end = min(len(text), match.end() + 100)
            context = text[start:end].strip()

            key_terms.append((term, context, 0.5))

        # Pattern: terms in quotes or bold
        quoted_pattern = re.compile(
            r'["\u201c]([^"\u201d]{3,60})["\u201d]'
        )
        for match in quoted_pattern.finditer(text):
            term = match.group(1).strip()
            normalized = term.lower()
            if normalized in seen:
                continue
            if not self._is_valid_term(term):
                continue
            seen.add(normalized)

            start = max(0, match.start() - 50)
            end = min(len(text), match.end() + 100)
            context = text[start:end].strip()

            key_terms.append((term, context, 0.6))

        # Bold markdown terms
        bold_pattern = re.compile(r'\*\*([^*]{3,60})\*\*')
        for match in bold_pattern.finditer(text):
            term = match.group(1).strip()
            normalized = term.lower()
            if normalized in seen:
                continue
            if not self._is_valid_term(term):
                continue
            seen.add(normalized)

            start = max(0, match.start() - 50)
            end = min(len(text), match.end() + 100)
            context = text[start:end].strip()

            key_terms.append((term, context, 0.65))

        # Frequent technical words (appear 3+ times)
        words = re.findall(r'\b([a-z]{4,})\b', text.lower())
        word_freq = {}
        for w in words:
            word_freq[w] = word_freq.get(w, 0) + 1

        stop_words = {
            "that", "this", "with", "from", "have", "been", "were",
            "their", "which", "when", "where", "what", "they", "them",
            "than", "each", "will", "would", "could", "should", "also",
            "into", "more", "most", "some", "such", "very", "just",
            "about", "between", "through", "during", "before", "after",
            "above", "below", "other", "these", "those", "being",
            "does", "doing", "because", "only",
        }

        for word, freq in sorted(
            word_freq.items(), key=lambda x: x[1], reverse=True
        ):
            if freq < 3:
                break
            if word in stop_words or word in seen:
                continue
            if len(word) < 5:
                continue

            seen.add(word)
            # Find a sentence containing this word
            pattern = re.compile(
                r'[^.]*\b' + re.escape(word) + r'\b[^.]*\.',
                re.IGNORECASE
            )
            ctx_match = pattern.search(text)
            context = ctx_match.group(0).strip() if ctx_match else word

            confidence = min(0.4 + (freq * 0.03), 0.7)
            key_terms.append((word.title(), context, confidence))

            if len(key_terms) >= 30:
                break

        key_terms.sort(key=lambda x: x[2], reverse=True)
        return key_terms[:20]

    # -------------------------------------------------------------------
    # Private: Heading Detection
    # -------------------------------------------------------------------

    def _detect_heading_in_text(
        self, text: str, block_index: int
    ) -> Optional[Dict[str, Any]]:
        """
        Detect if a content block contains a heading.

        Args:
            text: Block text.
            block_index: Index of the block.

        Returns:
            Heading info dict or None.
        """
        text_stripped = text.strip()
        lines = text_stripped.split("\n")
        if not lines:
            return None

        first_line = lines[0].strip()

        # Check for chapter-level headings (level 1)
        chapter_match = self._heading_patterns["numbered_chapter"].match(
            first_line
        )
        if chapter_match:
            heading_text = chapter_match.group(2).strip()
            return {
                "heading": heading_text,
                "level": 1,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "numbered_chapter",
            }

        # Check markdown H1
        md_h1_match = self._heading_patterns["markdown_h1"].match(first_line)
        if md_h1_match:
            return {
                "heading": md_h1_match.group(1).strip(),
                "level": 1,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "markdown_h1",
            }

        # Check markdown H2
        md_h2_match = self._heading_patterns["markdown_h2"].match(first_line)
        if md_h2_match:
            return {
                "heading": md_h2_match.group(1).strip(),
                "level": 2,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "markdown_h2",
            }

        # Check markdown H3
        md_h3_match = self._heading_patterns["markdown_h3"].match(first_line)
        if md_h3_match:
            return {
                "heading": md_h3_match.group(1).strip(),
                "level": 2,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "markdown_h3",
            }

        # Check ALL CAPS heading
        caps_match = self._heading_patterns["all_caps"].match(first_line)
        if caps_match and len(first_line) > 3:
            heading_text = caps_match.group(1).strip()
            # Avoid false positives: must be short and not a sentence
            if len(heading_text.split()) <= 8 and len(heading_text) < 70:
                return {
                    "heading": heading_text.title(),
                    "level": 1,
                    "block_index": block_index,
                    "block_ids": [],
                    "detection_method": "all_caps",
                }

        # Check numbered section (e.g., "1.2 Section Title")
        section_match = self._heading_patterns["numbered_section"].match(
            first_line
        )
        if section_match:
            number = section_match.group(1)
            heading_text = section_match.group(2).strip()
            level = 1 if "." not in number else 2
            return {
                "heading": heading_text,
                "level": level,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "numbered_section",
            }

        # Check underlined headings
        if len(lines) >= 2:
            underline_double = self._heading_patterns[
                "underlined_double"
            ].match(text_stripped)
            if underline_double:
                return {
                    "heading": underline_double.group(1).strip(),
                    "level": 1,
                    "block_index": block_index,
                    "block_ids": [],
                    "detection_method": "underlined_double",
                }

            underline_single = self._heading_patterns[
                "underlined_single"
            ].match(text_stripped)
            if underline_single:
                return {
                    "heading": underline_single.group(1).strip(),
                    "level": 2,
                    "block_index": block_index,
                    "block_ids": [],
                    "detection_method": "underlined_single",
                }

        # Check bold heading
        bold_match = self._heading_patterns["bold_heading"].match(first_line)
        if bold_match:
            return {
                "heading": bold_match.group(1).strip(),
                "level": 2,
                "block_index": block_index,
                "block_ids": [],
                "detection_method": "bold_heading",
            }

        return None

    def _is_likely_heading(self, text: str) -> bool:
        """
        Heuristic check if a line of text looks like a heading.

        Args:
            text: The line of text.

        Returns:
            True if it looks like a heading.
        """
        if not text or len(text) < 3:
            return False

        stripped = text.strip()

        # Too long for a heading
        if len(stripped) > 80:
            return False

        # Ends with period → likely a sentence, not heading
        if stripped.endswith("."):
            return False

        # All uppercase words
        words = stripped.split()
        if len(words) <= 8:
            if all(w[0].isupper() for w in words if len(w) > 1):
                return True

        # Starts with a number followed by title-cased text
        if re.match(r'^\d+\.?\s+[A-Z]', stripped):
            return True

        # Short and title-cased
        if len(words) <= 6 and stripped == stripped.title():
            return True

        return False

    def _assign_heading_levels(
        self, headings: List[Dict[str, Any]]
    ) -> None:
        """
        Refine heading levels by analyzing the heading hierarchy.

        If all headings are level 2, promote the most prominent ones
        to level 1 based on detection method and position.

        Args:
            headings: List of heading dicts (modified in-place).
        """
        if not headings:
            return

        # If we already have mixed levels, respect them
        levels = set(h["level"] for h in headings)
        if 1 in levels and 2 in levels:
            return

        # All same level: try to differentiate
        method_priority = {
            "numbered_chapter": 1,
            "all_caps": 1,
            "markdown_h1": 1,
            "underlined_double": 1,
            "numbered_section": 2,
            "markdown_h2": 2,
            "markdown_h3": 2,
            "underlined_single": 2,
            "bold_heading": 2,
            "heuristic": 2,
        }

        for heading in headings:
            method = heading.get("detection_method", "heuristic")
            heading["level"] = method_priority.get(method, 2)

        # If still all same level, make first few level 1
        levels = set(h["level"] for h in headings)
        if len(levels) == 1 and len(headings) > 3:
            # Promote headings with shorter text or detected at wider intervals
            avg_gap = len(headings) / max(
                sum(1 for h in headings if h["level"] == 1), 1
            )
            for i, h in enumerate(headings):
                if i == 0:
                    h["level"] = 1
                elif len(h["heading"].split()) <= 3:
                    h["level"] = 1

    # -------------------------------------------------------------------
    # Private: Validation Helpers
    # -------------------------------------------------------------------

    def _is_valid_term(self, term: str) -> bool:
        """
        Validate if extracted text is a valid concept term.

        Args:
            term: The extracted term.

        Returns:
            True if valid.
        """
        if not term or len(term.strip()) < 2:
            return False

        stripped = term.strip()

        # Too long
        if len(stripped) > 80:
            return False

        # Only numbers
        if stripped.replace(" ", "").isdigit():
            return False

        # Common false positive words
        false_positives = {
            "it", "they", "this", "that", "these", "those",
            "he", "she", "we", "you", "the", "there", "here",
            "which", "what", "when", "where", "who", "how",
            "also", "however", "therefore", "moreover", "thus",
            "example", "figure", "table", "chapter", "section",
            "note", "see", "page", "above", "below",
        }
        if stripped.lower() in false_positives:
            return False

        # Must contain at least one letter
        if not re.search(r'[a-zA-Z]', stripped):
            return False

        return True

    def _looks_like_formula(self, text: str) -> bool:
        """
        Check if text looks like a mathematical formula.

        Args:
            text: The text to check.

        Returns:
            True if it appears to be a formula.
        """
        if not text or len(text) < 3:
            return False

        # Must contain an equals sign or mathematical operator
        math_chars = set("=<>≤≥±×÷∑∫∏√^")
        if any(c in text for c in math_chars):
            return True

        # Contains common math patterns
        if re.search(r'[a-zA-Z]\s*[+\-*/]\s*[a-zA-Z0-9]', text):
            return True

        # Contains parentheses with variables
        if re.search(r'[a-zA-Z]\([^)]+\)', text):
            return True

        return False

    def _extract_formula_name(
        self, formula_text: str, full_text: str, match_pos: int
    ) -> str:
        """
        Extract a descriptive name for a formula from surrounding context.

        Args:
            formula_text: The formula itself.
            full_text: Full source text.
            match_pos: Position of formula in full text.

        Returns:
            Extracted name or a generated label.
        """
        # Look backwards for a label phrase
        prefix = full_text[max(0, match_pos - 100):match_pos]
        label_patterns = [
            re.compile(r'(?:formula|equation)\s+(?:for\s+)?(.+?)(?:\s*[:=])',
                        re.IGNORECASE),
            re.compile(r'(?:The|A)\s+(.+?)\s+(?:formula|equation)',
                        re.IGNORECASE),
        ]

        for pat in label_patterns:
            m = pat.search(prefix)
            if m:
                name = m.group(1).strip()
                if self._is_valid_term(name) and len(name) < 50:
                    return name

        # Fallback: use the left side of equals if present
        if "=" in formula_text:
            left_side = formula_text.split("=")[0].strip()
            if left_side and len(left_side) < 30:
                return left_side

        return formula_text[:30]

    # -------------------------------------------------------------------
    # Concept Retrieval
    # -------------------------------------------------------------------

    def get_concepts_for_subtopic(
        self, subtopic_id: int
    ) -> List[Dict[str, Any]]:
        """
        Retrieve all concepts stored for a subtopic.

        Args:
            subtopic_id: The subtopic ID.

        Returns:
            List of concept dicts.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_concepts_for_subtopic",
            f"Entered with subtopic_id={subtopic_id}"
        )
        try:
            query = """
                SELECT
                    c.id, c.concept_type, c.term, c.definition,
                    c.source_content_id, c.source_book_id,
                    c.source_page, c.created_at
                FROM concepts c
                WHERE c.subtopic_id = ?
                ORDER BY c.concept_type, c.term
            """
            rows = self._db.fetch_all(query, (subtopic_id,))
            result = [dict(r) for r in rows]

            self._logger.log(
                "DEBUG", MODULE_NAME, "get_concepts_for_subtopic",
                f"Retrieved {len(result)} concepts for subtopic {subtopic_id}"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_concepts_for_subtopic",
                f"Error retrieving concepts: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    def get_concept_by_term(
        self, term: str
    ) -> List[Dict[str, Any]]:
        """
        Search for concepts by term name (fuzzy-ish match).

        Args:
            term: The term to search for.

        Returns:
            List of matching concept dicts.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_concept_by_term",
            f"Entered with term='{term}'"
        )
        try:
            query = """
                SELECT
                    c.id, c.subtopic_id, c.concept_type,
                    c.term, c.definition,
                    c.source_content_id, c.source_book_id,
                    c.source_page, c.created_at,
                    st.name AS subtopic_name,
                    t.name AS topic_name
                FROM concepts c
                JOIN subtopics st ON c.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE c.term LIKE ?
                ORDER BY c.term
            """
            pattern = f"%{term}%"
            rows = self._db.fetch_all(query, (pattern,))
            return [dict(r) for r in rows]

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_concept_by_term",
                f"Error searching concepts: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    def get_all_concepts_summary(self) -> Dict[str, Any]:
        """
        Get summary statistics for all extracted concepts.

        Returns:
            Dict with counts by type and total.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_all_concepts_summary",
            "Entered"
        )
        try:
            query = """
                SELECT
                    concept_type,
                    COUNT(*) AS count
                FROM concepts
                GROUP BY concept_type
                ORDER BY concept_type
            """
            rows = self._db.fetch_all(query, ())
            by_type = {r["concept_type"]: r["count"] for r in rows}
            total = sum(by_type.values())

            return {
                "total": total,
                "by_type": by_type,
                "definitions": by_type.get("definition", 0),
                "formulas": by_type.get("formula", 0),
                "key_terms": by_type.get("key_term", 0),
                "principles": by_type.get("principle", 0),
            }

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_all_concepts_summary",
                f"Error getting concept summary: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {"total": 0, "by_type": {}}


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------

_extractor_instance: Optional[ConceptExtractor] = None


def init_concept_extractor(db_manager, logger) -> ConceptExtractor:
    """
    Initialize the module-level ConceptExtractor instance.

    Args:
        db_manager: DBManager instance.
        logger: AppLogger instance.

    Returns:
        Initialized ConceptExtractor instance.
    """
    global _extractor_instance
    _extractor_instance = ConceptExtractor(db_manager, logger)
    return _extractor_instance


def get_concept_extractor() -> Optional[ConceptExtractor]:
    """
    Get the current module-level ConceptExtractor instance.

    Returns:
        ConceptExtractor instance or None if not initialized.
    """
    return _extractor_instance


def extract_concepts(subtopic_id: int) -> Result:
    """Module-level convenience: extract concepts from subtopic."""
    if _extractor_instance:
        return _extractor_instance.extract_concepts(subtopic_id)
    return Result(
        success=False,
        error="ConceptExtractor not initialized",
        error_code="NOT_INITIALIZED",
    )


def extract_from_text(text: str) -> List[Concept]:
    """Module-level convenience: extract concepts from text."""
    if _extractor_instance:
        return _extractor_instance.extract_from_text(text)
    return []


def auto_tag_headings(content_blocks: List[Dict]) -> List[Dict[str, Any]]:
    """Module-level convenience: detect headings in content blocks."""
    if _extractor_instance:
        return _extractor_instance.auto_tag_headings(content_blocks)
    return []