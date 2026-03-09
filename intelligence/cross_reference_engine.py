"""
StudyForge — Cross Reference Engine (M19)

Purpose: Cross-topic linking, prerequisite mapping, and multi-book
         cross-referencing using TF-IDF similarity and term analysis.
Dependencies: M05 (knowledge_manager), M16 (search_engine),
              M20 (db_manager), M03 (constants), M32 (logger)
Layer: Intelligence (Level 5)
"""

import traceback
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, List, Dict, Optional, Set, Tuple
from collections import defaultdict

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False

try:
    from thefuzz import fuzz
    THEFUZZ_AVAILABLE = True
except ImportError:
    THEFUZZ_AVAILABLE = False

MODULE_NAME = "cross_reference_engine"


@dataclass
class Result:
    """Standardized return object for all operations."""
    success: bool
    data: Any = None
    error: str = ""
    error_code: str = ""
    warnings: List[str] = field(default_factory=list)


@dataclass
class CrossReference:
    """Represents a cross-reference between two subtopics."""
    source_subtopic_id: int
    target_subtopic_id: int
    similarity_score: float
    relationship_type: str  # 'similar' or 'prerequisite' or 'extension'


@dataclass
class PrerequisiteLink:
    """Represents a prerequisite relationship."""
    prerequisite_id: int
    dependent_id: int
    strength: float  # 0.0 to 1.0
    shared_terms: List[str]


@dataclass
class MultiBookRef:
    """Represents a concept appearing across multiple books."""
    concept_id: int
    term: str
    occurrences: List[Dict]  # [{book_id, book_title, page, snippet}]


class CrossReferenceEngine:
    """
    Engine for detecting and managing cross-topic relationships,
    prerequisite chains, and multi-book concept references.

    Features Implemented:
        I16: Cross-Topic Linking via TF-IDF similarity
        I24: Multi-Book Cross-Reference via concept hash/fuzzy match
        I25: Prerequisite Mapper via term dependency analysis
    """

    def __init__(self, db_manager, knowledge_manager=None,
                 search_engine=None, logger=None):
        """
        Initialize CrossReferenceEngine.

        Args:
            db_manager: Database manager instance (M20)
            knowledge_manager: Knowledge manager instance (M05), optional
            search_engine: Search engine instance (M16), optional
            logger: Logger instance (M32), optional
        """
        self._db = db_manager
        self._knowledge = knowledge_manager
        self._search = search_engine
        self._logger = logger
        self._similarity_threshold = 0.5
        self._prerequisite_threshold = 0.3
        self._fuzzy_match_threshold = 85
        self._max_cross_refs_per_subtopic = 10
        self._tfidf_vectorizer = None
        self._subtopic_vectors = None
        self._subtopic_ids_index = []

        self._log("DEBUG", "__init__", "CrossReferenceEngine initialized")


    def _log(self, level: str, function: str, message: str,
             details: dict = None):
        """
        Internal logging helper.

        Args:
            level: Log level string
            function: Calling function name
            message: Log message
            details: Optional extra details dict
        """
        if self._logger:
            self._logger.log(level, MODULE_NAME, function, message, details)


    def _get_timestamp(self) -> str:
        """
        Get current ISO 8601 timestamp.

        Returns:
            str: Current timestamp in ISO format
        """
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


    def find_cross_references(self) -> Result:
        """
        Detect related subtopics using TF-IDF similarity (I16).

        Computes pairwise cosine similarity between all subtopics based
        on their content blocks. Creates cross_references records for
        pairs exceeding the similarity threshold.

        Returns:
            Result: success=True with data=count_created,
                    or success=False with error details

        Side Effects:
            Inserts new records into cross_references table.
            Removes stale cross_references of type 'similar' before recalculating.
        """
        self._log("DEBUG", "find_cross_references", "Entered")

        try:
            if not SKLEARN_AVAILABLE:
                self._log("WARNING", "find_cross_references",
                          "scikit-learn not available, cannot compute similarities")
                return Result(
                    success=False,
                    error="scikit-learn is required for cross-reference detection",
                    error_code="DEPENDENCY_MISSING"
                )

            subtopics_content = self._gather_subtopic_content()

            if len(subtopics_content) < 2:
                self._log("INFO", "find_cross_references",
                          "Fewer than 2 subtopics with content, skipping")
                return Result(success=True, data=0,
                              warnings=["Need at least 2 subtopics with content"])

            subtopic_ids = list(subtopics_content.keys())
            documents = [subtopics_content[sid] for sid in subtopic_ids]

            self._tfidf_vectorizer = TfidfVectorizer(
                max_features=5000,
                stop_words='english',
                min_df=1,
                max_df=0.95,
                ngram_range=(1, 2)
            )

            try:
                tfidf_matrix = self._tfidf_vectorizer.fit_transform(documents)
            except ValueError as ve:
                self._log("WARNING", "find_cross_references",
                          f"TF-IDF fitting failed: {ve}")
                return Result(success=True, data=0,
                              warnings=["Insufficient content for similarity analysis"])

            similarity_matrix = cosine_similarity(tfidf_matrix)

            self._subtopic_vectors = tfidf_matrix
            self._subtopic_ids_index = subtopic_ids

            self._remove_stale_references("similar")

            count_created = 0
            pairs_processed = set()

            for i in range(len(subtopic_ids)):
                for j in range(i + 1, len(subtopic_ids)):
                    pair_key = (min(subtopic_ids[i], subtopic_ids[j]),
                                max(subtopic_ids[i], subtopic_ids[j]))

                    if pair_key in pairs_processed:
                        continue
                    pairs_processed.add(pair_key)

                    score = float(similarity_matrix[i][j])

                    if score >= self._similarity_threshold:
                        created = self._create_cross_reference(
                            source_subtopic_id=subtopic_ids[i],
                            target_subtopic_id=subtopic_ids[j],
                            similarity_score=score,
                            relationship_type="similar"
                        )
                        if created:
                            count_created += 1

            self._log("INFO", "find_cross_references",
                      f"Created {count_created} cross-references",
                      {"total_subtopics": len(subtopic_ids),
                       "pairs_checked": len(pairs_processed)})

            return Result(success=True, data=count_created)

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "find_cross_references",
                      f"Error detecting cross-references: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="CROSS_REF_ERROR")


    def get_related_subtopics(self, subtopic_id: int) -> List[Dict]:
        """
        Get subtopics related to the given subtopic (I16).

        Queries the cross_references table for all relationships
        involving the specified subtopic.

        Args:
            subtopic_id: ID of the subtopic to find relations for

        Returns:
            List[Dict]: Each dict has keys:
                - subtopic_id: int
                - subtopic_name: str
                - topic_id: int
                - topic_name: str
                - score: float
                - type: str ('similar', 'prerequisite', 'extension')

        Side Effects:
            None (read-only query)
        """
        self._log("DEBUG", "get_related_subtopics",
                  f"Entered with subtopic_id={subtopic_id}")

        try:
            query = """
                SELECT
                    cr.id,
                    cr.source_subtopic_id,
                    cr.target_subtopic_id,
                    cr.similarity_score,
                    cr.relationship_type,
                    s.name AS subtopic_name,
                    s.id AS related_subtopic_id,
                    t.id AS topic_id,
                    t.name AS topic_name
                FROM cross_references cr
                JOIN subtopics s ON (
                    CASE
                        WHEN cr.source_subtopic_id = ? THEN cr.target_subtopic_id
                        ELSE cr.source_subtopic_id
                    END = s.id
                )
                JOIN topics t ON s.topic_id = t.id
                WHERE cr.source_subtopic_id = ? OR cr.target_subtopic_id = ?
                ORDER BY cr.similarity_score DESC
            """
            params = (subtopic_id, subtopic_id, subtopic_id)

            rows = self._db.fetch_all(query, params)
            if rows is None:
                rows = []

            results = []
            seen_ids = set()

            for row in rows:
                related_id = row.get("related_subtopic_id")
                if related_id == subtopic_id:
                    if row.get("source_subtopic_id") == subtopic_id:
                        related_id = row.get("target_subtopic_id")
                    else:
                        related_id = row.get("source_subtopic_id")

                if related_id in seen_ids:
                    continue
                seen_ids.add(related_id)

                sub_info = self._get_subtopic_info(related_id)
                if sub_info is None:
                    continue

                results.append({
                    "subtopic_id": related_id,
                    "subtopic_name": sub_info.get("name", "Unknown"),
                    "topic_id": sub_info.get("topic_id", 0),
                    "topic_name": sub_info.get("topic_name", "Unknown"),
                    "score": round(row.get("similarity_score", 0.0), 3),
                    "type": row.get("relationship_type", "similar")
                })

            self._log("DEBUG", "get_related_subtopics",
                      f"Found {len(results)} related subtopics for id={subtopic_id}")

            return results

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "get_related_subtopics",
                      f"Error getting related subtopics: {e}",
                      {"traceback": tb})
            return []


    def detect_prerequisites(self) -> Result:
        """
        Map prerequisite relationships between subtopics (I25).

        Analyzes subtopic dependencies by checking if content in
        Subtopic B references terms/concepts defined in Subtopic A.
        If so, marks A as a prerequisite of B.

        Returns:
            Result: success=True with data=count_created,
                    or success=False with error details

        Side Effects:
            Inserts new records into cross_references with type='prerequisite'.
            Removes stale prerequisite references before recalculating.
        """
        self._log("DEBUG", "detect_prerequisites", "Entered")

        try:
            subtopic_terms = self._extract_subtopic_key_terms()

            if len(subtopic_terms) < 2:
                self._log("INFO", "detect_prerequisites",
                          "Fewer than 2 subtopics with terms, skipping")
                return Result(success=True, data=0,
                              warnings=["Need at least 2 subtopics with terms"])

            subtopic_content = self._gather_subtopic_content()

            self._remove_stale_references("prerequisite")

            count_created = 0
            prerequisite_links = []

            subtopic_ids = list(subtopic_terms.keys())

            for potential_prereq_id in subtopic_ids:
                prereq_terms = subtopic_terms[potential_prereq_id]
                if not prereq_terms:
                    continue

                for dependent_id in subtopic_ids:
                    if dependent_id == potential_prereq_id:
                        continue

                    dependent_content = subtopic_content.get(dependent_id, "")
                    if not dependent_content:
                        continue

                    shared = self._find_shared_terms(
                        prereq_terms, dependent_content
                    )

                    if not shared:
                        continue

                    prereq_content = subtopic_content.get(potential_prereq_id, "")
                    strength = self._calculate_prerequisite_strength(
                        prereq_terms, shared, prereq_content, dependent_content
                    )

                    if strength >= self._prerequisite_threshold:
                        prerequisite_links.append(PrerequisiteLink(
                            prerequisite_id=potential_prereq_id,
                            dependent_id=dependent_id,
                            strength=strength,
                            shared_terms=list(shared)[:10]
                        ))

            prerequisite_links = self._resolve_prerequisite_conflicts(
                prerequisite_links
            )

            for link in prerequisite_links:
                if self._is_circular_prerequisite(link.prerequisite_id,
                                                   link.dependent_id,
                                                   prerequisite_links):
                    self._log("DEBUG", "detect_prerequisites",
                              f"Skipping circular prereq: {link.prerequisite_id} "
                              f"-> {link.dependent_id}")
                    continue

                created = self._create_cross_reference(
                    source_subtopic_id=link.prerequisite_id,
                    target_subtopic_id=link.dependent_id,
                    similarity_score=link.strength,
                    relationship_type="prerequisite"
                )
                if created:
                    count_created += 1

            self._log("INFO", "detect_prerequisites",
                      f"Created {count_created} prerequisite links",
                      {"total_subtopics": len(subtopic_ids),
                       "candidates_found": len(prerequisite_links)})

            return Result(success=True, data=count_created)

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "detect_prerequisites",
                      f"Error detecting prerequisites: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="PREREQUISITE_ERROR")


    def get_prerequisite_chain(self, subtopic_id: int) -> List[int]:
        """
        Get ordered learning path (prerequisite chain) for a subtopic (I25).

        Performs topological sort of all prerequisites leading to the
        given subtopic, returning the optimal learning order.

        Args:
            subtopic_id: Target subtopic ID

        Returns:
            List[int]: Ordered list of subtopic IDs to study.
                       First item should be studied first.
                       Last item is the target subtopic.

        Side Effects:
            None (read-only query)
        """
        self._log("DEBUG", "get_prerequisite_chain",
                  f"Entered with subtopic_id={subtopic_id}")

        try:
            graph = self._build_prerequisite_graph()

            if subtopic_id not in graph and not self._has_dependents(
                    subtopic_id, graph):
                self._log("DEBUG", "get_prerequisite_chain",
                          f"No prerequisites found for subtopic_id={subtopic_id}")
                return [subtopic_id]

            all_prereqs = self._collect_all_prerequisites(subtopic_id, graph)
            all_prereqs.add(subtopic_id)

            subgraph = {}
            for node_id in all_prereqs:
                subgraph[node_id] = [
                    prereq for prereq in graph.get(node_id, [])
                    if prereq in all_prereqs
                ]

            sorted_order = self._topological_sort(subgraph)

            if not sorted_order:
                self._log("WARNING", "get_prerequisite_chain",
                          "Topological sort failed (possible cycle), "
                          "returning flat list")
                result = list(all_prereqs - {subtopic_id})
                result.append(subtopic_id)
                return result

            self._log("DEBUG", "get_prerequisite_chain",
                      f"Chain for {subtopic_id}: {sorted_order}")

            return sorted_order

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "get_prerequisite_chain",
                      f"Error building prerequisite chain: {e}",
                      {"traceback": tb})
            return [subtopic_id]


    def find_multi_book_references(self, concept_id: int) -> List[Dict]:
        """
        Find where a concept appears across multiple books (I24).

        Searches library books for occurrences of the concept term
        using exact hash matching and fuzzy term matching.

        Args:
            concept_id: ID of the concept to search for

        Returns:
            List[Dict]: Each dict has keys:
                - book_id: int
                - book_title: str
                - page: int or None
                - snippet: str (context around the term)

        Side Effects:
            None (read-only queries)
        """
        self._log("DEBUG", "find_multi_book_references",
                  f"Entered with concept_id={concept_id}")

        try:
            concept = self._get_concept(concept_id)
            if concept is None:
                self._log("WARNING", "find_multi_book_references",
                          f"Concept not found: id={concept_id}")
                return []

            term = concept.get("term", "")
            concept_hash = concept.get("concept_hash", "")
            source_book_id = concept.get("source_book_id")

            occurrences = []

            hash_matches = self._find_by_concept_hash(concept_hash, concept_id)
            for match in hash_matches:
                occurrences.append(match)

            content_matches = self._find_term_in_content_blocks(
                term, exclude_concept_id=concept_id
            )
            for match in content_matches:
                if not self._is_duplicate_occurrence(match, occurrences):
                    occurrences.append(match)

            if THEFUZZ_AVAILABLE and len(occurrences) < 5:
                fuzzy_matches = self._find_term_fuzzy_in_books(
                    term, exclude_book_id=source_book_id
                )
                for match in fuzzy_matches:
                    if not self._is_duplicate_occurrence(match, occurrences):
                        occurrences.append(match)

            occurrences.sort(key=lambda x: x.get("book_title", ""))

            self._log("INFO", "find_multi_book_references",
                      f"Found {len(occurrences)} references for "
                      f"concept '{term}' (id={concept_id})")

            return occurrences

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "find_multi_book_references",
                      f"Error finding multi-book references: {e}",
                      {"traceback": tb})
            return []


    def get_cross_reference_summary(self) -> Dict:
        """
        Get summary statistics of all cross-references in the system.

        Returns:
            Dict: Summary with keys:
                - total_similar: int
                - total_prerequisite: int
                - total_extension: int
                - avg_similarity: float
                - most_connected_subtopic: dict or None
                - orphan_subtopics: List[int] (subtopics with no connections)
        """
        self._log("DEBUG", "get_cross_reference_summary", "Entered")

        try:
            summary = {
                "total_similar": 0,
                "total_prerequisite": 0,
                "total_extension": 0,
                "avg_similarity": 0.0,
                "most_connected_subtopic": None,
                "orphan_subtopics": []
            }

            count_query = """
                SELECT relationship_type, COUNT(*) as cnt,
                       AVG(similarity_score) as avg_score
                FROM cross_references
                GROUP BY relationship_type
            """
            rows = self._db.fetch_all(count_query, ())
            if rows:
                for row in rows:
                    rel_type = row.get("relationship_type", "")
                    cnt = row.get("cnt", 0)
                    if rel_type == "similar":
                        summary["total_similar"] = cnt
                    elif rel_type == "prerequisite":
                        summary["total_prerequisite"] = cnt
                    elif rel_type == "extension":
                        summary["total_extension"] = cnt

            avg_query = """
                SELECT AVG(similarity_score) as avg_score
                FROM cross_references
            """
            avg_row = self._db.fetch_one(avg_query, ())
            if avg_row and avg_row.get("avg_score") is not None:
                summary["avg_similarity"] = round(
                    avg_row["avg_score"], 3
                )

            connection_query = """
                SELECT subtopic_id, COUNT(*) as connections
                FROM (
                    SELECT source_subtopic_id AS subtopic_id
                    FROM cross_references
                    UNION ALL
                    SELECT target_subtopic_id AS subtopic_id
                    FROM cross_references
                ) grouped
                GROUP BY subtopic_id
                ORDER BY connections DESC
                LIMIT 1
            """
            top_row = self._db.fetch_one(connection_query, ())
            if top_row:
                sub_info = self._get_subtopic_info(
                    top_row.get("subtopic_id", 0)
                )
                if sub_info:
                    summary["most_connected_subtopic"] = {
                        "subtopic_id": top_row["subtopic_id"],
                        "name": sub_info.get("name", "Unknown"),
                        "connections": top_row.get("connections", 0)
                    }

            all_subtopics_query = "SELECT id FROM subtopics"
            all_subs = self._db.fetch_all(all_subtopics_query, ())
            if all_subs:
                connected_query = """
                    SELECT DISTINCT subtopic_id FROM (
                        SELECT source_subtopic_id AS subtopic_id
                        FROM cross_references
                        UNION
                        SELECT target_subtopic_id AS subtopic_id
                        FROM cross_references
                    )
                """
                connected = self._db.fetch_all(connected_query, ())
                connected_ids = {r.get("subtopic_id") for r in (connected or [])}
                all_ids = {r.get("id") for r in all_subs}
                summary["orphan_subtopics"] = list(all_ids - connected_ids)

            self._log("DEBUG", "get_cross_reference_summary",
                      f"Summary computed: {summary}")
            return summary

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "get_cross_reference_summary",
                      f"Error computing summary: {e}", {"traceback": tb})
            return {
                "total_similar": 0, "total_prerequisite": 0,
                "total_extension": 0, "avg_similarity": 0.0,
                "most_connected_subtopic": None, "orphan_subtopics": []
            }


    def refresh_all_references(self) -> Result:
        """
        Refresh all cross-references and prerequisites.

        Convenience method that runs both find_cross_references()
        and detect_prerequisites() in sequence.

        Returns:
            Result: success=True with data={'similar': count, 'prerequisites': count}
        """
        self._log("DEBUG", "refresh_all_references", "Entered")

        try:
            warnings_list = []

            similar_result = self.find_cross_references()
            similar_count = 0
            if similar_result.success:
                similar_count = similar_result.data or 0
            else:
                warnings_list.append(
                    f"Similar refs failed: {similar_result.error}"
                )

            if similar_result.warnings:
                warnings_list.extend(similar_result.warnings)

            prereq_result = self.detect_prerequisites()
            prereq_count = 0
            if prereq_result.success:
                prereq_count = prereq_result.data or 0
            else:
                warnings_list.append(
                    f"Prerequisites failed: {prereq_result.error}"
                )

            if prereq_result.warnings:
                warnings_list.extend(prereq_result.warnings)

            self._log("INFO", "refresh_all_references",
                      f"Refresh complete: {similar_count} similar, "
                      f"{prereq_count} prerequisites")

            return Result(
                success=True,
                data={"similar": similar_count,
                      "prerequisites": prereq_count},
                warnings=warnings_list
            )

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "refresh_all_references",
                      f"Error refreshing references: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="REFRESH_ERROR")


    def delete_cross_reference(self, ref_id: int) -> Result:
        """
        Delete a specific cross-reference record.

        Args:
            ref_id: ID of the cross_reference to delete

        Returns:
            Result: success=True if deleted, False if not found
        """
        self._log("DEBUG", "delete_cross_reference",
                  f"Entered with ref_id={ref_id}")

        try:
            check = self._db.fetch_one(
                "SELECT id FROM cross_references WHERE id = ?", (ref_id,)
            )
            if not check:
                return Result(success=False, error="Cross-reference not found",
                              error_code="NOT_FOUND")

            result = self._db.execute(
                "DELETE FROM cross_references WHERE id = ?", (ref_id,)
            )
            if result and result.success:
                self._log("INFO", "delete_cross_reference",
                          f"Deleted cross-reference id={ref_id}")
                return Result(success=True, data=ref_id)
            else:
                return Result(success=False, error="Delete operation failed",
                              error_code="DB_ERROR")

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "delete_cross_reference",
                      f"Error deleting cross-reference: {e}",
                      {"traceback": tb})
            return Result(success=False, error=str(e),
                          error_code="DELETE_ERROR")


    # ----------------------------------------------------------------
    # Private Helper Methods
    # ----------------------------------------------------------------

    def _gather_subtopic_content(self) -> Dict[int, str]:
        """
        Gather all content text for each subtopic, concatenated.

        Returns:
            Dict[int, str]: Mapping of subtopic_id to concatenated content text
        """
        self._log("DEBUG", "_gather_subtopic_content", "Gathering content")

        try:
            query = """
                SELECT subtopic_id, content_text
                FROM content_blocks
                WHERE content_type IN ('text', 'formula', 'study_note')
                ORDER BY subtopic_id, sort_order
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                return {}

            content_map = defaultdict(list)
            for row in rows:
                sid = row.get("subtopic_id")
                text = row.get("content_text", "")
                if sid is not None and text.strip():
                    content_map[sid].append(text.strip())

            result = {}
            for sid, texts in content_map.items():
                combined = " ".join(texts)
                if len(combined) >= 20:
                    result[sid] = combined

            self._log("DEBUG", "_gather_subtopic_content",
                      f"Gathered content for {len(result)} subtopics")
            return result

        except Exception as e:
            self._log("ERROR", "_gather_subtopic_content",
                      f"Error gathering content: {e}")
            return {}


    def _extract_subtopic_key_terms(self) -> Dict[int, Set[str]]:
        """
        Extract key terms (definitions, concepts) for each subtopic.

        Uses the concepts table and falls back to simple term
        extraction from content blocks.

        Returns:
            Dict[int, Set[str]]: Mapping of subtopic_id to set of key terms
        """
        self._log("DEBUG", "_extract_subtopic_key_terms",
                  "Extracting key terms")

        try:
            terms_map = defaultdict(set)

            concept_query = """
                SELECT subtopic_id, term
                FROM concepts
                WHERE subtopic_id IS NOT NULL
            """
            concept_rows = self._db.fetch_all(concept_query, ())
            if concept_rows:
                for row in concept_rows:
                    sid = row.get("subtopic_id")
                    term = row.get("term", "").strip().lower()
                    if sid is not None and term and len(term) > 2:
                        terms_map[sid].add(term)

            content_map = self._gather_subtopic_content()
            for sid, text in content_map.items():
                extracted = self._extract_terms_from_text(text)
                terms_map[sid].update(extracted)

            self._log("DEBUG", "_extract_subtopic_key_terms",
                      f"Extracted terms for {len(terms_map)} subtopics")
            return dict(terms_map)

        except Exception as e:
            self._log("ERROR", "_extract_subtopic_key_terms",
                      f"Error extracting key terms: {e}")
            return {}


    def _extract_terms_from_text(self, text: str) -> Set[str]:
        """
        Extract candidate key terms from text using simple heuristics.

        Looks for capitalized phrases, quoted terms, and terms
        following definition patterns like "X is defined as".

        Args:
            text: Source text to extract terms from

        Returns:
            Set[str]: Set of extracted terms (lowercased)
        """
        terms = set()

        import re

        definition_patterns = [
            r'(?:is defined as|refers to|is called|known as|means)\s+"?([^".]+)"?',
            r'"([^"]{3,50})"',
            r"'([^']{3,50})'",
        ]

        for pattern in definition_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            for match in matches:
                term = match.strip().lower()
                if 3 <= len(term) <= 60:
                    terms.add(term)

        words = text.split()
        i = 0
        while i < len(words):
            if words[i] and words[i][0].isupper() and not (i == 0 or
                    (i > 0 and words[i-1].endswith('.'))):
                phrase_parts = [words[i]]
                j = i + 1
                while j < len(words) and j < i + 5:
                    if words[j] and words[j][0].isupper():
                        phrase_parts.append(words[j])
                        j += 1
                    else:
                        break
                if len(phrase_parts) >= 2:
                    phrase = " ".join(phrase_parts).strip(".,;:!?")
                    cleaned = phrase.lower()
                    if 3 <= len(cleaned) <= 60:
                        terms.add(cleaned)
                i = j
            else:
                i += 1

        return terms


    def _find_shared_terms(self, prereq_terms: Set[str],
                           dependent_content: str) -> Set[str]:
        """
        Find which prerequisite terms appear in dependent content.

        Args:
            prereq_terms: Set of terms from the potential prerequisite
            dependent_content: Full text of the dependent subtopic

        Returns:
            Set[str]: Terms that appear in the dependent content
        """
        shared = set()
        content_lower = dependent_content.lower()

        for term in prereq_terms:
            if len(term) < 3:
                continue
            if term in content_lower:
                shared.add(term)

        return shared


    def _calculate_prerequisite_strength(
            self, prereq_terms: Set[str], shared_terms: Set[str],
            prereq_content: str, dependent_content: str) -> float:
        """
        Calculate how strongly one subtopic is a prerequisite of another.

        Factors:
            - Ratio of shared terms to total prerequisite terms
            - Whether shared terms appear more in prerequisite than dependent
            - Term specificity (longer terms weighted higher)

        Args:
            prereq_terms: All terms from the prerequisite subtopic
            shared_terms: Terms found in both
            prereq_content: Full text of prerequisite subtopic
            dependent_content: Full text of dependent subtopic

        Returns:
            float: Strength score from 0.0 to 1.0
        """
        if not prereq_terms or not shared_terms:
            return 0.0

        coverage_ratio = len(shared_terms) / max(len(prereq_terms), 1)

        specificity_sum = 0.0
        for term in shared_terms:
            term_len_factor = min(len(term) / 20.0, 1.0)
            specificity_sum += term_len_factor

        avg_specificity = specificity_sum / max(len(shared_terms), 1)

        prereq_lower = prereq_content.lower()
        dependent_lower = dependent_content.lower()

        definition_score = 0.0
        definition_markers = [
            "is defined as", "refers to", "is called", "means that",
            "is a type of", "is the process"
        ]

        for term in shared_terms:
            for marker in definition_markers:
                pattern = f"{term} {marker}"
                if pattern in prereq_lower:
                    definition_score += 0.2
                    break

        strength = (
            coverage_ratio * 0.4 +
            avg_specificity * 0.3 +
            min(definition_score, 0.3)
        )

        return min(max(strength, 0.0), 1.0)


    def _is_circular_prerequisite(self, prereq_id: int, dependent_id: int,
                                   all_links: List[PrerequisiteLink]) -> bool:
        """
        Check if adding a prerequisite link would create a cycle.

        Args:
            prereq_id: Proposed prerequisite subtopic ID
            dependent_id: Proposed dependent subtopic ID
            all_links: All proposed prerequisite links

        Returns:
            bool: True if adding this link would create a cycle
        """
        graph = defaultdict(set)
        for link in all_links:
            graph[link.dependent_id].add(link.prerequisite_id)

        graph[dependent_id].add(prereq_id)

        visited = set()
        rec_stack = set()

        def has_cycle(node):
            visited.add(node)
            rec_stack.add(node)

            for neighbor in graph.get(node, set()):
                if neighbor not in visited:
                    if has_cycle(neighbor):
                        return True
                elif neighbor in rec_stack:
                    return True

            rec_stack.discard(node)
            return False

        all_nodes = set()
        for node_id, deps in graph.items():
            all_nodes.add(node_id)
            all_nodes.update(deps)

        for node in all_nodes:
            if node not in visited:
                if has_cycle(node):
                    return True

        return False


    def _resolve_prerequisite_conflicts(
            self, links: List[PrerequisiteLink]) -> List[PrerequisiteLink]:
        """
        Resolve conflicts where A→B and B→A both detected.
        Keep only the stronger direction.

        Args:
            links: List of detected prerequisite links

        Returns:
            List[PrerequisiteLink]: Filtered list with conflicts resolved
        """
        pair_map = {}

        for link in links:
            pair_key = (min(link.prerequisite_id, link.dependent_id),
                        max(link.prerequisite_id, link.dependent_id))

            if pair_key not in pair_map:
                pair_map[pair_key] = link
            else:
                existing = pair_map[pair_key]
                if link.strength > existing.strength:
                    pair_map[pair_key] = link

        return list(pair_map.values())


    def _build_prerequisite_graph(self) -> Dict[int, List[int]]:
        """
        Build a graph of prerequisite relationships from the database.

        Returns:
            Dict[int, List[int]]: Mapping of subtopic_id to list of
                                   prerequisite subtopic IDs
        """
        try:
            query = """
                SELECT source_subtopic_id, target_subtopic_id
                FROM cross_references
                WHERE relationship_type = 'prerequisite'
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                return {}

            graph = defaultdict(list)
            for row in rows:
                prereq = row.get("source_subtopic_id")
                dependent = row.get("target_subtopic_id")
                if prereq is not None and dependent is not None:
                    graph[dependent].append(prereq)

            return dict(graph)

        except Exception as e:
            self._log("ERROR", "_build_prerequisite_graph",
                      f"Error building graph: {e}")
            return {}


    def _has_dependents(self, subtopic_id: int,
                        graph: Dict[int, List[int]]) -> bool:
        """
        Check if a subtopic is listed as a prerequisite for any other.

        Args:
            subtopic_id: Subtopic to check
            graph: Prerequisite graph (dependent → [prerequisites])

        Returns:
            bool: True if this subtopic is a prerequisite for at least one other
        """
        for deps in graph.values():
            if subtopic_id in deps:
                return True
        return False


    def _collect_all_prerequisites(self, subtopic_id: int,
                                    graph: Dict[int, List[int]]) -> Set[int]:
        """
        Recursively collect all prerequisites for a subtopic.

        Args:
            subtopic_id: Target subtopic
            graph: Prerequisite graph

        Returns:
            Set[int]: All prerequisite subtopic IDs (transitive closure)
        """
        all_prereqs = set()
        stack = list(graph.get(subtopic_id, []))
        visited = set()

        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            all_prereqs.add(current)

            for prereq in graph.get(current, []):
                if prereq not in visited:
                    stack.append(prereq)

        return all_prereqs


    def _topological_sort(self, graph: Dict[int, List[int]]) -> List[int]:
        """
        Perform topological sort on the prerequisite subgraph.

        Uses Kahn's algorithm for cycle-safe topological ordering.

        Args:
            graph: Mapping of node_id to list of prerequisite node_ids

        Returns:
            List[int]: Topologically sorted list (prerequisites first),
                       or empty list if cycle detected
        """
        all_nodes = set(graph.keys())
        for deps in graph.values():
            all_nodes.update(deps)

        in_degree = {node: 0 for node in all_nodes}
        adjacency = defaultdict(list)

        for node, prereqs in graph.items():
            for prereq in prereqs:
                adjacency[prereq].append(node)
                in_degree[node] = in_degree.get(node, 0) + 1

        queue = [n for n in all_nodes if in_degree.get(n, 0) == 0]
        queue.sort()

        sorted_order = []

        while queue:
            current = queue.pop(0)
            sorted_order.append(current)

            for neighbor in sorted(adjacency.get(current, [])):
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(sorted_order) != len(all_nodes):
            self._log("WARNING", "_topological_sort",
                      "Cycle detected in prerequisite graph")
            return []

        return sorted_order


    def _create_cross_reference(self, source_subtopic_id: int,
                                 target_subtopic_id: int,
                                 similarity_score: float,
                                 relationship_type: str) -> bool:
        """
        Insert a single cross-reference record into the database.

        Checks for existing duplicate before inserting.

        Args:
            source_subtopic_id: Source subtopic ID
            target_subtopic_id: Target subtopic ID
            similarity_score: Similarity or strength score
            relationship_type: 'similar', 'prerequisite', or 'extension'

        Returns:
            bool: True if successfully created, False otherwise
        """
        try:
            check_query = """
                SELECT id FROM cross_references
                WHERE source_subtopic_id = ? AND target_subtopic_id = ?
                  AND relationship_type = ?
            """
            existing = self._db.fetch_one(
                check_query,
                (source_subtopic_id, target_subtopic_id, relationship_type)
            )

            if existing:
                update_query = """
                    UPDATE cross_references
                    SET similarity_score = ?, created_at = ?
                    WHERE id = ?
                """
                self._db.execute(
                    update_query,
                    (similarity_score, self._get_timestamp(),
                     existing.get("id"))
                )
                return False

            insert_query = """
                INSERT INTO cross_references
                    (source_subtopic_id, target_subtopic_id,
                     similarity_score, relationship_type, created_at)
                VALUES (?, ?, ?, ?, ?)
            """
            result = self._db.execute(
                insert_query,
                (source_subtopic_id, target_subtopic_id,
                 similarity_score, relationship_type,
                 self._get_timestamp())
            )

            return result is not None and result.success

        except Exception as e:
            self._log("ERROR", "_create_cross_reference",
                      f"Error creating cross-reference: {e}")
            return False


    def _remove_stale_references(self, relationship_type: str):
        """
        Remove existing cross-references of a given type before refresh.

        Args:
            relationship_type: Type of references to remove
        """
        try:
            self._db.execute(
                "DELETE FROM cross_references WHERE relationship_type = ?",
                (relationship_type,)
            )
            self._log("DEBUG", "_remove_stale_references",
                      f"Removed stale '{relationship_type}' references")
        except Exception as e:
            self._log("WARNING", "_remove_stale_references",
                      f"Error removing stale references: {e}")


    def _get_subtopic_info(self, subtopic_id: int) -> Optional[Dict]:
        """
        Get basic subtopic information with topic name.

        Args:
            subtopic_id: Subtopic ID to look up

        Returns:
            Dict or None: Subtopic info with topic_name
        """
        try:
            query = """
                SELECT s.id, s.name, s.topic_id, t.name AS topic_name
                FROM subtopics s
                JOIN topics t ON s.topic_id = t.id
                WHERE s.id = ?
            """
            return self._db.fetch_one(query, (subtopic_id,))
        except Exception:
            return None


    def _get_concept(self, concept_id: int) -> Optional[Dict]:
        """
        Get concept details by ID.

        Args:
            concept_id: Concept ID to look up

        Returns:
            Dict or None: Concept record
        """
        try:
            query = """
                SELECT id, subtopic_id, concept_type, term, definition,
                       source_content_id, source_book_id, source_page,
                       concept_hash
                FROM concepts
                WHERE id = ?
            """
            return self._db.fetch_one(query, (concept_id,))
        except Exception:
            return None


    def _find_by_concept_hash(self, concept_hash: str,
                               exclude_concept_id: int) -> List[Dict]:
        """
        Find other concepts with matching hash (exact duplicates).

        Args:
            concept_hash: Hash to search for
            exclude_concept_id: Concept ID to exclude from results

        Returns:
            List[Dict]: Matching occurrences with book info
        """
        try:
            if not concept_hash:
                return []

            query = """
                SELECT c.id, c.term, c.source_book_id, c.source_page,
                       c.definition,
                       lb.title AS book_title, lb.id AS book_id
                FROM concepts c
                LEFT JOIN library_books lb ON c.source_book_id = lb.id
                WHERE c.concept_hash = ? AND c.id != ?
            """
            rows = self._db.fetch_all(query, (concept_hash, exclude_concept_id))
            if not rows:
                return []

            results = []
            for row in rows:
                book_id = row.get("book_id") or row.get("source_book_id")
                book_title = row.get("book_title", "Unknown Book")
                if not book_id:
                    continue

                snippet = (row.get("definition", "")[:150] + "..."
                           if len(row.get("definition", "")) > 150
                           else row.get("definition", ""))

                results.append({
                    "book_id": book_id,
                    "book_title": book_title,
                    "page": row.get("source_page"),
                    "snippet": snippet
                })

            return results

        except Exception as e:
            self._log("ERROR", "_find_by_concept_hash",
                      f"Error searching by hash: {e}")
            return []


    def _find_term_in_content_blocks(self, term: str,
                                      exclude_concept_id: int) -> List[Dict]:
        """
        Search content blocks across books for a term.

        Args:
            term: Term to search for
            exclude_concept_id: Concept to exclude

        Returns:
            List[Dict]: Occurrences with book info
        """
        try:
            if not term or len(term) < 3:
                return []

            query = """
                SELECT cb.id, cb.content_text, cb.page_number,
                       cb.source_file_id,
                       lb.id AS book_id, lb.title AS book_title
                FROM content_blocks cb
                LEFT JOIN import_history ih ON cb.source_file_id = ih.id
                LEFT JOIN library_books lb ON ih.file_path = lb.file_path
                WHERE LOWER(cb.content_text) LIKE ?
                LIMIT 20
            """
            search_term = f"%{term.lower()}%"
            rows = self._db.fetch_all(query, (search_term,))
            if not rows:
                return []

            results = []
            seen_books = set()

            for row in rows:
                book_id = row.get("book_id")
                if not book_id or book_id in seen_books:
                    continue
                seen_books.add(book_id)

                content = row.get("content_text", "")
                snippet = self._extract_snippet(content, term, context_chars=80)

                results.append({
                    "book_id": book_id,
                    "book_title": row.get("book_title", "Unknown Book"),
                    "page": row.get("page_number"),
                    "snippet": snippet
                })

            return results

        except Exception as e:
            self._log("ERROR", "_find_term_in_content_blocks",
                      f"Error searching content blocks: {e}")
            return []


    def _find_term_fuzzy_in_books(self, term: str,
                                   exclude_book_id: Optional[int]) -> List[Dict]:
        """
        Fuzzy-search for a term across book concepts.

        Args:
            term: Term to fuzzy-match
            exclude_book_id: Book ID to exclude from results

        Returns:
            List[Dict]: Fuzzy matches with book info
        """
        try:
            if not THEFUZZ_AVAILABLE or not term:
                return []

            query = """
                SELECT c.id, c.term, c.definition, c.source_book_id,
                       c.source_page,
                       lb.id AS book_id, lb.title AS book_title
                FROM concepts c
                LEFT JOIN library_books lb ON c.source_book_id = lb.id
            """
            params = ()

            if exclude_book_id is not None:
                query += " WHERE c.source_book_id != ? OR c.source_book_id IS NULL"
                params = (exclude_book_id,)

            rows = self._db.fetch_all(query, params)
            if not rows:
                return []

            results = []
            seen_books = set()

            for row in rows:
                candidate_term = row.get("term", "")
                if not candidate_term:
                    continue

                ratio = fuzz.ratio(term.lower(), candidate_term.lower())
                partial_ratio = fuzz.partial_ratio(
                    term.lower(), candidate_term.lower()
                )
                best_score = max(ratio, partial_ratio)

                if best_score >= self._fuzzy_match_threshold:
                    book_id = row.get("book_id") or row.get("source_book_id")
                    if not book_id or book_id in seen_books:
                        continue
                    seen_books.add(book_id)

                    snippet = (row.get("definition", "")[:150] + "..."
                               if len(row.get("definition", "")) > 150
                               else row.get("definition", ""))

                    results.append({
                        "book_id": book_id,
                        "book_title": row.get("book_title", "Unknown"),
                        "page": row.get("source_page"),
                        "snippet": snippet
                    })

            return results

        except Exception as e:
            self._log("ERROR", "_find_term_fuzzy_in_books",
                      f"Error in fuzzy search: {e}")
            return []


    def _extract_snippet(self, text: str, term: str,
                          context_chars: int = 80) -> str:
        """
        Extract a snippet of text around a search term.

        Args:
            text: Full text to extract from
            term: Term to center the snippet around
            context_chars: Number of characters of context on each side

        Returns:
            str: Snippet with ellipsis if truncated
        """
        if not text or not term:
            return text[:200] if text else ""

        lower_text = text.lower()
        lower_term = term.lower()
        pos = lower_text.find(lower_term)

        if pos == -1:
            return text[:200] + ("..." if len(text) > 200 else "")

        start = max(0, pos - context_chars)
        end = min(len(text), pos + len(term) + context_chars)

        snippet = text[start:end].strip()

        if start > 0:
            snippet = "..." + snippet
        if end < len(text):
            snippet = snippet + "..."

        return snippet


    def _is_duplicate_occurrence(self, new_match: Dict,
                                  existing: List[Dict]) -> bool:
        """
        Check if a match is a duplicate of an existing occurrence.

        Args:
            new_match: New match dict with book_id and page
            existing: List of existing match dicts

        Returns:
            bool: True if duplicate
        """
        new_book = new_match.get("book_id")
        new_page = new_match.get("page")

        for ex in existing:
            if ex.get("book_id") == new_book:
                if new_page is None or ex.get("page") is None:
                    return True
                if new_page == ex.get("page"):
                    return True

        return False


    def get_learning_order(self, topic_id: int) -> List[Dict]:
        """
        Get recommended learning order for all subtopics in a topic.

        Combines prerequisite chain ordering with subtopic sort_order
        for subtopics that have no prerequisite relationships.

        Args:
            topic_id: Topic ID to get learning order for

        Returns:
            List[Dict]: Ordered list of subtopic dicts with:
                - id, name, has_prerequisites, prerequisite_names
        """
        self._log("DEBUG", "get_learning_order",
                  f"Entered with topic_id={topic_id}")

        try:
            subtopics_query = """
                SELECT id, name, sort_order
                FROM subtopics
                WHERE topic_id = ?
                ORDER BY sort_order
            """
            subtopics = self._db.fetch_all(subtopics_query, (topic_id,))
            if not subtopics:
                return []

            subtopic_ids = {s["id"] for s in subtopics}
            subtopic_map = {s["id"]: s for s in subtopics}

            graph = self._build_prerequisite_graph()

            filtered_graph = {}
            for sid in subtopic_ids:
                prereqs = [p for p in graph.get(sid, []) if p in subtopic_ids]
                if prereqs:
                    filtered_graph[sid] = prereqs

            if filtered_graph:
                for sid in subtopic_ids:
                    if sid not in filtered_graph:
                        filtered_graph[sid] = []

                sorted_ids = self._topological_sort(filtered_graph)
            else:
                sorted_ids = [s["id"] for s in subtopics]

            if not sorted_ids:
                sorted_ids = [s["id"] for s in subtopics]

            results = []
            for sid in sorted_ids:
                if sid not in subtopic_map:
                    continue

                sub = subtopic_map[sid]
                prereq_ids = graph.get(sid, [])
                prereq_names = []
                for pid in prereq_ids:
                    if pid in subtopic_map:
                        prereq_names.append(subtopic_map[pid]["name"])

                results.append({
                    "id": sid,
                    "name": sub.get("name", "Unknown"),
                    "has_prerequisites": len(prereq_ids) > 0,
                    "prerequisite_names": prereq_names
                })

            self._log("DEBUG", "get_learning_order",
                      f"Learning order for topic {topic_id}: "
                      f"{[r['id'] for r in results]}")
            return results

        except Exception as e:
            tb = traceback.format_exc()
            self._log("ERROR", "get_learning_order",
                      f"Error getting learning order: {e}",
                      {"traceback": tb})
            return []


    def get_subtopic_connections_graph(self) -> Dict:
        """
        Get full connection graph data for visualization.

        Returns:
            Dict: Graph data with:
                - nodes: List[{id, name, topic_name, connections_count}]
                - edges: List[{source, target, score, type}]
        """
        self._log("DEBUG", "get_subtopic_connections_graph", "Entered")

        try:
            edges_query = """
                SELECT source_subtopic_id, target_subtopic_id,
                       similarity_score, relationship_type
                FROM cross_references
                ORDER BY similarity_score DESC
            """
            edge_rows = self._db.fetch_all(edges_query, ())

            node_ids = set()
            edges = []

            if edge_rows:
                for row in edge_rows:
                    src = row.get("source_subtopic_id")
                    tgt = row.get("target_subtopic_id")
                    if src is not None and tgt is not None:
                        node_ids.add(src)
                        node_ids.add(tgt)
                        edges.append({
                            "source": src,
                            "target": tgt,
                            "score": round(
                                row.get("similarity_score", 0.0), 3
                            ),
                            "type": row.get("relationship_type", "similar")
                        })

            nodes = []
            connection_count = defaultdict(int)
            for edge in edges:
                connection_count[edge["source"]] += 1
                connection_count[edge["target"]] += 1

            for nid in node_ids:
                info = self._get_subtopic_info(nid)
                nodes.append({
                    "id": nid,
                    "name": info.get("name", "Unknown") if info else "Unknown",
                    "topic_name": (info.get("topic_name", "Unknown")
                                   if info else "Unknown"),
                    "connections_count": connection_count.get(nid, 0)
                })

            self._log("DEBUG", "get_subtopic_connections_graph",
                      f"Graph: {len(nodes)} nodes, {len(edges)} edges")

            return {"nodes": nodes, "edges": edges}

        except Exception as e:
            self._log("ERROR", "get_subtopic_connections_graph",
                      f"Error building connections graph: {e}")
            return {"nodes": [], "edges": []}