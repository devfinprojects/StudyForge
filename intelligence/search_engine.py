"""
StudyForge — Intelligence: Search Engine Module (M16)

Purpose:
    Provides NLP-powered search functionality using TF-IDF vectorization,
    content similarity detection, and relevance-ranked search results.
    Supports full-text search across content blocks, questions, and concepts
    with optional topic/subtopic filtering.

Dependencies:
    - M05: knowledge_manager (content access)
    - M03: constants (enums, thresholds, settings keys)
    - M32: logger (centralized logging)

Features Implemented:
    - I6:  Content Similarity Grouping
    - I9:  Natural Language Search

Layer: Intelligence (Level 5)
"""

import json
import math
import re
import traceback
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from config.constants import (
    MODULE_NAMES,
    SIMILARITY_THRESHOLD,
    TABLE_NAMES,
)

MODULE_NAME = "search_engine"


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
# Search result containers
# ---------------------------------------------------------------------------

@dataclass
class SearchResult:
    """Represents a single search result with relevance score."""
    item_type: str        # "content", "question", "concept"
    item_id: int
    title: str
    snippet: str
    relevance_score: float
    topic_name: str
    subtopic_name: str
    topic_id: int
    subtopic_id: int
    metadata: Dict = field(default_factory=dict)


@dataclass
class SimilarityResult:
    """Represents a content similarity finding."""
    source_id: int
    target_id: int
    source_text_preview: str
    target_text_preview: str
    similarity_score: float
    source_subtopic: str
    target_subtopic: str


# ---------------------------------------------------------------------------
# TF-IDF Engine (self-contained, no sklearn dependency at init)
# ---------------------------------------------------------------------------

class TFIDFEngine:
    """
    Lightweight TF-IDF implementation for search and similarity.

    Uses sklearn's TfidfVectorizer when available, falls back to
    manual computation if needed. Maintains an in-memory index
    that can be rebuilt on demand.
    """

    def __init__(self, logger):
        """
        Initialize TF-IDF engine.

        Args:
            logger: AppLogger instance for logging.
        """
        self._logger = logger
        self._vectorizer = None
        self._tfidf_matrix = None
        self._doc_ids: List[int] = []
        self._doc_types: List[str] = []
        self._doc_texts: List[str] = []
        self._is_built = False
        self._sklearn_available = False
        self._vocabulary: Dict[str, int] = {}
        self._idf_values: Dict[str, float] = {}
        self._doc_vectors: List[Dict[str, float]] = []

        # Try to import sklearn
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.metrics.pairwise import cosine_similarity
            self._sklearn_available = True
            self._logger.log(
                "DEBUG", MODULE_NAME, "TFIDFEngine.__init__",
                "sklearn TF-IDF available"
            )
        except ImportError:
            self._sklearn_available = False
            self._logger.log(
                "WARNING", MODULE_NAME, "TFIDFEngine.__init__",
                "sklearn not available, using manual TF-IDF"
            )

    def build_index(
        self,
        documents: List[Dict[str, Any]]
    ) -> bool:
        """
        Build TF-IDF index from documents.

        Args:
            documents: List of dicts with keys:
                - id: document ID
                - type: document type ("content", "question", "concept")
                - text: document text content

        Returns:
            True if index built successfully, False otherwise.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "TFIDFEngine.build_index",
            f"Building index from {len(documents)} documents"
        )

        if not documents:
            self._logger.log(
                "WARNING", MODULE_NAME, "TFIDFEngine.build_index",
                "No documents to index"
            )
            self._is_built = False
            return False

        try:
            self._doc_ids = [d["id"] for d in documents]
            self._doc_types = [d["type"] for d in documents]
            self._doc_texts = [
                self._preprocess_text(d.get("text", ""))
                for d in documents
            ]

            # Filter out empty documents
            valid_indices = [
                i for i, t in enumerate(self._doc_texts) if t.strip()
            ]
            if not valid_indices:
                self._logger.log(
                    "WARNING", MODULE_NAME, "TFIDFEngine.build_index",
                    "All documents are empty after preprocessing"
                )
                self._is_built = False
                return False

            valid_texts = [self._doc_texts[i] for i in valid_indices]
            self._doc_ids = [self._doc_ids[i] for i in valid_indices]
            self._doc_types = [self._doc_types[i] for i in valid_indices]
            self._doc_texts = valid_texts

            if self._sklearn_available:
                self._build_sklearn_index()
            else:
                self._build_manual_index()

            self._is_built = True
            self._logger.log(
                "INFO", MODULE_NAME, "TFIDFEngine.build_index",
                f"Index built successfully: {len(self._doc_ids)} documents, "
                f"vocabulary size: {len(self._vocabulary)}"
            )
            return True

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "TFIDFEngine.build_index",
                f"Error building index: {e}",
                {"traceback": traceback.format_exc()}
            )
            self._is_built = False
            return False

    def search(
        self,
        query: str,
        top_k: int = 20
    ) -> List[Tuple[int, str, float]]:
        """
        Search the index for documents matching the query.

        Args:
            query: Search query string.
            top_k: Maximum number of results to return.

        Returns:
            List of tuples: (doc_id, doc_type, relevance_score)
            sorted by relevance descending.
        """
        if not self._is_built:
            self._logger.log(
                "WARNING", MODULE_NAME, "TFIDFEngine.search",
                "Index not built, returning empty results"
            )
            return []

        processed_query = self._preprocess_text(query)
        if not processed_query.strip():
            return []

        try:
            if self._sklearn_available:
                return self._search_sklearn(processed_query, top_k)
            else:
                return self._search_manual(processed_query, top_k)

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "TFIDFEngine.search",
                f"Search error: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    def find_similar(
        self,
        doc_index: int,
        top_k: int = 10,
        threshold: float = 0.3
    ) -> List[Tuple[int, str, float]]:
        """
        Find documents similar to the given document.

        Args:
            doc_index: Index into the internal document list.
            top_k: Maximum number of similar docs to return.
            threshold: Minimum similarity score to include.

        Returns:
            List of tuples: (doc_id, doc_type, similarity_score)
        """
        if not self._is_built:
            return []

        try:
            if self._sklearn_available:
                return self._similar_sklearn(doc_index, top_k, threshold)
            else:
                return self._similar_manual(doc_index, top_k, threshold)
        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "TFIDFEngine.find_similar",
                f"Similarity error: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    def get_doc_index_by_id(
        self, doc_id: int, doc_type: str
    ) -> Optional[int]:
        """
        Find the internal index for a document by its ID and type.

        Args:
            doc_id: Document ID.
            doc_type: Document type string.

        Returns:
            Internal index or None if not found.
        """
        for i, (did, dtype) in enumerate(
            zip(self._doc_ids, self._doc_types)
        ):
            if did == doc_id and dtype == doc_type:
                return i
        return None

    @property
    def is_built(self) -> bool:
        """Check if the index has been built."""
        return self._is_built

    @property
    def document_count(self) -> int:
        """Get the number of indexed documents."""
        return len(self._doc_ids) if self._is_built else 0

    @property
    def vocabulary_size(self) -> int:
        """Get the vocabulary size."""
        return len(self._vocabulary)

    # -------------------------------------------------------------------
    # sklearn-based implementation
    # -------------------------------------------------------------------

    def _build_sklearn_index(self):
        """Build index using sklearn TfidfVectorizer."""
        from sklearn.feature_extraction.text import TfidfVectorizer

        self._vectorizer = TfidfVectorizer(
            max_features=10000,
            stop_words="english",
            ngram_range=(1, 2),
            min_df=1,
            max_df=0.95,
            sublinear_tf=True,
        )
        self._tfidf_matrix = self._vectorizer.fit_transform(self._doc_texts)
        self._vocabulary = dict(self._vectorizer.vocabulary_)

    def _search_sklearn(
        self, query: str, top_k: int
    ) -> List[Tuple[int, str, float]]:
        """Search using sklearn cosine similarity."""
        from sklearn.metrics.pairwise import cosine_similarity

        query_vec = self._vectorizer.transform([query])
        similarities = cosine_similarity(
            query_vec, self._tfidf_matrix
        ).flatten()

        # Get top-k indices
        top_indices = similarities.argsort()[::-1][:top_k]
        results = []
        for idx in top_indices:
            score = float(similarities[idx])
            if score > 0.0:
                results.append((
                    self._doc_ids[idx],
                    self._doc_types[idx],
                    round(score, 4),
                ))
        return results

    def _similar_sklearn(
        self, doc_index: int, top_k: int, threshold: float
    ) -> List[Tuple[int, str, float]]:
        """Find similar documents using sklearn."""
        from sklearn.metrics.pairwise import cosine_similarity

        if doc_index < 0 or doc_index >= self._tfidf_matrix.shape[0]:
            return []

        doc_vec = self._tfidf_matrix[doc_index]
        similarities = cosine_similarity(
            doc_vec, self._tfidf_matrix
        ).flatten()

        top_indices = similarities.argsort()[::-1]
        results = []
        for idx in top_indices:
            if idx == doc_index:
                continue
            score = float(similarities[idx])
            if score >= threshold:
                results.append((
                    self._doc_ids[idx],
                    self._doc_types[idx],
                    round(score, 4),
                ))
            if len(results) >= top_k:
                break
        return results

    # -------------------------------------------------------------------
    # Manual TF-IDF implementation (fallback)
    # -------------------------------------------------------------------

    def _build_manual_index(self):
        """Build TF-IDF index manually without sklearn."""
        # Build vocabulary
        all_words: Set[str] = set()
        doc_word_counts: List[Counter] = []

        for text in self._doc_texts:
            words = text.lower().split()
            word_count = Counter(words)
            doc_word_counts.append(word_count)
            all_words.update(words)

        # Filter stop words
        stop_words = self._get_stop_words()
        all_words -= stop_words

        # Build vocabulary mapping
        self._vocabulary = {
            word: idx for idx, word in enumerate(sorted(all_words))
        }

        # Calculate IDF
        n_docs = len(self._doc_texts)
        doc_freq: Counter = Counter()
        for wc in doc_word_counts:
            for word in set(wc.keys()):
                if word in self._vocabulary:
                    doc_freq[word] += 1

        self._idf_values = {}
        for word, df in doc_freq.items():
            self._idf_values[word] = math.log(
                (n_docs + 1) / (df + 1)
            ) + 1.0

        # Build document TF-IDF vectors
        self._doc_vectors = []
        for wc in doc_word_counts:
            total_words = sum(wc.values())
            vec: Dict[str, float] = {}
            if total_words > 0:
                for word, count in wc.items():
                    if word in self._vocabulary and word not in stop_words:
                        tf = count / total_words
                        idf = self._idf_values.get(word, 1.0)
                        vec[word] = tf * idf
            # Normalize vector
            norm = math.sqrt(sum(v * v for v in vec.values()))
            if norm > 0:
                vec = {k: v / norm for k, v in vec.items()}
            self._doc_vectors.append(vec)

    def _search_manual(
        self, query: str, top_k: int
    ) -> List[Tuple[int, str, float]]:
        """Search using manual TF-IDF with cosine similarity."""
        stop_words = self._get_stop_words()
        query_words = query.lower().split()
        query_counter = Counter(query_words)
        total_q = sum(query_counter.values())

        # Build query vector
        query_vec: Dict[str, float] = {}
        if total_q > 0:
            for word, count in query_counter.items():
                if word in self._vocabulary and word not in stop_words:
                    tf = count / total_q
                    idf = self._idf_values.get(word, 1.0)
                    query_vec[word] = tf * idf

        # Normalize query vector
        q_norm = math.sqrt(sum(v * v for v in query_vec.values()))
        if q_norm > 0:
            query_vec = {k: v / q_norm for k, v in query_vec.items()}
        else:
            return []

        # Compute similarities
        scored: List[Tuple[int, float]] = []
        for i, doc_vec in enumerate(self._doc_vectors):
            score = self._cosine_sim(query_vec, doc_vec)
            if score > 0.0:
                scored.append((i, score))

        # Sort by score descending
        scored.sort(key=lambda x: x[1], reverse=True)

        results = []
        for idx, score in scored[:top_k]:
            results.append((
                self._doc_ids[idx],
                self._doc_types[idx],
                round(score, 4),
            ))
        return results

    def _similar_manual(
        self, doc_index: int, top_k: int, threshold: float
    ) -> List[Tuple[int, str, float]]:
        """Find similar documents using manual cosine similarity."""
        if doc_index < 0 or doc_index >= len(self._doc_vectors):
            return []

        source_vec = self._doc_vectors[doc_index]
        scored: List[Tuple[int, float]] = []

        for i, doc_vec in enumerate(self._doc_vectors):
            if i == doc_index:
                continue
            score = self._cosine_sim(source_vec, doc_vec)
            if score >= threshold:
                scored.append((i, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        results = []
        for idx, score in scored[:top_k]:
            results.append((
                self._doc_ids[idx],
                self._doc_types[idx],
                round(score, 4),
            ))
        return results

    # -------------------------------------------------------------------
    # Text preprocessing and utilities
    # -------------------------------------------------------------------

    def _preprocess_text(self, text: str) -> str:
        """
        Preprocess text for TF-IDF: lowercase, remove punctuation,
        normalize whitespace.

        Args:
            text: Raw text string.

        Returns:
            Cleaned text string.
        """
        if not text:
            return ""
        # Lowercase
        text = text.lower()
        # Remove special characters but keep alphanumeric and spaces
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        # Normalize whitespace
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _cosine_sim(
        self, vec1: Dict[str, float], vec2: Dict[str, float]
    ) -> float:
        """
        Compute cosine similarity between two sparse vectors.

        Args:
            vec1: First vector as word->weight dict.
            vec2: Second vector as word->weight dict.

        Returns:
            Cosine similarity (0.0 to 1.0).
        """
        if not vec1 or not vec2:
            return 0.0

        # Dot product (only on shared keys)
        common_keys = set(vec1.keys()) & set(vec2.keys())
        if not common_keys:
            return 0.0

        dot = sum(vec1[k] * vec2[k] for k in common_keys)
        # Vectors are already normalized, so dot product is cosine
        return max(0.0, min(1.0, dot))

    def _get_stop_words(self) -> Set[str]:
        """
        Return a set of common English stop words.

        Returns:
            Set of stop word strings.
        """
        return {
            "a", "an", "the", "and", "or", "but", "in", "on", "at",
            "to", "for", "of", "with", "by", "from", "as", "is", "was",
            "are", "were", "be", "been", "being", "have", "has", "had",
            "do", "does", "did", "will", "would", "could", "should",
            "may", "might", "shall", "can", "need", "dare", "ought",
            "used", "it", "its", "this", "that", "these", "those",
            "i", "me", "my", "myself", "we", "our", "ours", "ourselves",
            "you", "your", "yours", "yourself", "yourselves", "he", "him",
            "his", "himself", "she", "her", "hers", "herself", "they",
            "them", "their", "theirs", "themselves", "what", "which",
            "who", "whom", "when", "where", "why", "how", "all", "each",
            "every", "both", "few", "more", "most", "other", "some",
            "such", "no", "nor", "not", "only", "own", "same", "so",
            "than", "too", "very", "just", "because", "if", "then",
            "about", "up", "out", "off", "over", "under", "again",
            "further", "once", "here", "there", "also", "into",
        }


# ---------------------------------------------------------------------------
# SearchEngine class
# ---------------------------------------------------------------------------

class SearchEngine:
    """
    NLP-powered search engine for StudyForge.

    Provides full-text search across content blocks, questions, and concepts
    using TF-IDF vectorization and cosine similarity. Supports filtering
    by topic, subtopic, and item type.
    """

    def __init__(self, db_manager, logger):
        """
        Initialize the SearchEngine.

        Args:
            db_manager: Instance of DBManager (M20) for database access.
            logger: Instance of AppLogger (M32) for logging.
        """
        self._db = db_manager
        self._logger = logger
        self._tfidf = TFIDFEngine(logger)
        self._index_built_at: Optional[str] = None
        self._doc_metadata: Dict[Tuple[int, str], Dict] = {}

        self._logger.log(
            "DEBUG", MODULE_NAME, "__init__",
            "SearchEngine initialized"
        )

    # -------------------------------------------------------------------
    # I9: Natural Language Search
    # -------------------------------------------------------------------

    def search(
        self,
        query: str,
        scope: str = "all",
        filters: Optional[Dict] = None
    ) -> List[Dict[str, Any]]:
        """
        Search across content blocks, questions, and concepts.

        Args:
            query: Search query string.
            scope: "all", "content", "questions", "concepts"
            filters: Optional dict with:
                - topic_ids: List[int]
                - subtopic_ids: List[int]
                - max_results: int (default 20)

        Returns:
            List of search result dicts sorted by relevance.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "search",
            f"Entered with query='{query}', scope={scope}"
        )
        try:
            if not query or not query.strip():
                self._logger.log(
                    "WARNING", MODULE_NAME, "search",
                    "Empty search query"
                )
                return []

            filters = filters or {}
            max_results = filters.get("max_results", 20)
            topic_ids = filters.get("topic_ids", [])
            subtopic_ids = filters.get("subtopic_ids", [])

            # Ensure index is built
            if not self._tfidf.is_built:
                build_result = self.build_tfidf_index()
                if not build_result.success:
                    # Fallback to simple SQL LIKE search
                    return self._fallback_search(
                        query, scope, topic_ids, subtopic_ids, max_results
                    )

            # Perform TF-IDF search
            raw_results = self._tfidf.search(query, top_k=max_results * 3)

            if not raw_results:
                # Fallback to SQL search if TF-IDF returns nothing
                return self._fallback_search(
                    query, scope, topic_ids, subtopic_ids, max_results
                )

            # Filter and enrich results
            enriched: List[Dict[str, Any]] = []
            for doc_id, doc_type, score in raw_results:
                # Apply scope filter
                if scope != "all" and doc_type != scope.rstrip("s"):
                    if not (scope == "questions" and doc_type == "question"):
                        if not (scope == "concepts" and doc_type == "concept"):
                            if not (scope == "content" and doc_type == "content"):
                                continue

                # Get metadata
                meta_key = (doc_id, doc_type)
                metadata = self._doc_metadata.get(meta_key, {})

                # Apply topic/subtopic filters
                if topic_ids:
                    item_topic = metadata.get("topic_id")
                    if item_topic and item_topic not in topic_ids:
                        continue

                if subtopic_ids:
                    item_subtopic = metadata.get("subtopic_id")
                    if item_subtopic and item_subtopic not in subtopic_ids:
                        continue

                # Build result dict
                result_item = {
                    "item_type": doc_type,
                    "item_id": doc_id,
                    "title": metadata.get("title", ""),
                    "snippet": self._create_snippet(
                        metadata.get("text", ""), query
                    ),
                    "relevance_score": score,
                    "topic_name": metadata.get("topic_name", ""),
                    "subtopic_name": metadata.get("subtopic_name", ""),
                    "topic_id": metadata.get("topic_id", 0),
                    "subtopic_id": metadata.get("subtopic_id", 0),
                    "metadata": {
                        k: v for k, v in metadata.items()
                        if k not in ("text", "title")
                    },
                }
                enriched.append(result_item)

                if len(enriched) >= max_results:
                    break

            self._logger.log(
                "INFO", MODULE_NAME, "search",
                f"Search for '{query}': {len(enriched)} results "
                f"(scope={scope}, filters applied)"
            )
            return enriched

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "search",
                f"Search error: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # I6: Content Similarity Grouping
    # -------------------------------------------------------------------

    def find_similar_content(
        self, content_id: int, top_k: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Find content blocks similar to the specified one.

        Uses TF-IDF cosine similarity to identify related content.

        Args:
            content_id: ID of the source content block.
            top_k: Maximum number of similar items to return.

        Returns:
            List of dicts with similar content info and scores.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "find_similar_content",
            f"Entered with content_id={content_id}"
        )
        try:
            # Ensure index is built
            if not self._tfidf.is_built:
                build_result = self.build_tfidf_index()
                if not build_result.success:
                    self._logger.log(
                        "WARNING", MODULE_NAME, "find_similar_content",
                        "Cannot find similar content: index not built"
                    )
                    return []

            # Find document index
            doc_index = self._tfidf.get_doc_index_by_id(
                content_id, "content"
            )
            if doc_index is None:
                self._logger.log(
                    "WARNING", MODULE_NAME, "find_similar_content",
                    f"Content block {content_id} not found in index"
                )
                return []

            # Find similar documents
            threshold = SIMILARITY_THRESHOLD if SIMILARITY_THRESHOLD else 0.3
            similar = self._tfidf.find_similar(
                doc_index, top_k=top_k, threshold=threshold
            )

            # Enrich results
            results = []
            for sim_id, sim_type, sim_score in similar:
                if sim_type != "content":
                    continue

                meta_key = (sim_id, sim_type)
                metadata = self._doc_metadata.get(meta_key, {})

                results.append({
                    "content_id": sim_id,
                    "text_preview": (
                        metadata.get("text", "")[:200] + "..."
                        if len(metadata.get("text", "")) > 200
                        else metadata.get("text", "")
                    ),
                    "similarity_score": sim_score,
                    "subtopic_id": metadata.get("subtopic_id", 0),
                    "subtopic_name": metadata.get("subtopic_name", ""),
                    "topic_id": metadata.get("topic_id", 0),
                    "topic_name": metadata.get("topic_name", ""),
                })

            self._logger.log(
                "INFO", MODULE_NAME, "find_similar_content",
                f"Found {len(results)} similar content blocks for "
                f"content_id={content_id}"
            )
            return results

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "find_similar_content",
                f"Error finding similar content: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Index Building
    # -------------------------------------------------------------------

    def build_tfidf_index(self) -> Result:
        """
        Build or rebuild the TF-IDF search index from all content.

        Indexes content blocks, questions, and concepts into a single
        unified index for cross-type search.

        Returns:
            Result indicating success and index statistics.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "build_tfidf_index",
            "Entered"
        )
        try:
            documents: List[Dict[str, Any]] = []
            self._doc_metadata.clear()

            # Index content blocks
            content_query = """
                SELECT
                    cb.id,
                    cb.content_text,
                    cb.content_type,
                    cb.summary,
                    cb.tags,
                    cb.subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name
                FROM content_blocks cb
                JOIN subtopics st ON cb.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                ORDER BY cb.id
            """
            content_rows = self._db.fetch_all(content_query, ())
            for row in content_rows:
                text = row.get("content_text", "") or ""
                summary = row.get("summary", "") or ""
                combined_text = f"{text} {summary}".strip()
                if not combined_text:
                    continue

                doc_id = row["id"]
                documents.append({
                    "id": doc_id,
                    "type": "content",
                    "text": combined_text,
                })
                self._doc_metadata[(doc_id, "content")] = {
                    "text": text,
                    "title": text[:80] if text else "",
                    "content_type": row.get("content_type", "text"),
                    "subtopic_id": row["subtopic_id"],
                    "subtopic_name": row["subtopic_name"],
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                    "tags": row.get("tags", "[]"),
                }

            # Index questions
            question_query = """
                SELECT
                    q.id,
                    q.question_text,
                    q.correct_answer,
                    q.explanation,
                    q.question_type,
                    q.difficulty,
                    q.subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name
                FROM questions q
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE q.is_archived = 0
                ORDER BY q.id
            """
            question_rows = self._db.fetch_all(question_query, ())
            for row in question_rows:
                q_text = row.get("question_text", "") or ""
                answer = row.get("correct_answer", "") or ""
                explanation = row.get("explanation", "") or ""
                combined = f"{q_text} {answer} {explanation}".strip()
                if not combined:
                    continue

                doc_id = row["id"]
                documents.append({
                    "id": doc_id,
                    "type": "question",
                    "text": combined,
                })
                self._doc_metadata[(doc_id, "question")] = {
                    "text": q_text,
                    "title": q_text[:80] if q_text else "",
                    "question_type": row.get("question_type", ""),
                    "difficulty": row.get("difficulty", ""),
                    "subtopic_id": row["subtopic_id"],
                    "subtopic_name": row["subtopic_name"],
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                }

            # Index concepts
            concept_query = """
                SELECT
                    c.id,
                    c.term,
                    c.definition,
                    c.concept_type,
                    c.subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name
                FROM concepts c
                JOIN subtopics st ON c.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                ORDER BY c.id
            """
            concept_rows = self._db.fetch_all(concept_query, ())
            for row in concept_rows:
                term = row.get("term", "") or ""
                definition = row.get("definition", "") or ""
                combined = f"{term} {definition}".strip()
                if not combined:
                    continue

                doc_id = row["id"]
                documents.append({
                    "id": doc_id,
                    "type": "concept",
                    "text": combined,
                })
                self._doc_metadata[(doc_id, "concept")] = {
                    "text": definition,
                    "title": term,
                    "concept_type": row.get("concept_type", ""),
                    "subtopic_id": row["subtopic_id"],
                    "subtopic_name": row["subtopic_name"],
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                }

            # Build the index
            if not documents:
                self._logger.log(
                    "WARNING", MODULE_NAME, "build_tfidf_index",
                    "No documents found to index"
                )
                return Result(
                    success=True,
                    data={
                        "total_documents": 0,
                        "content_count": 0,
                        "question_count": 0,
                        "concept_count": 0,
                    },
                    warnings=["No documents found to index"],
                )

            success = self._tfidf.build_index(documents)
            if not success:
                return Result(
                    success=False,
                    error="Failed to build TF-IDF index",
                    error_code="INDEX_BUILD_FAILED",
                )

            self._index_built_at = datetime.now().isoformat()

            content_count = len(content_rows)
            question_count = len(question_rows)
            concept_count = len(concept_rows)

            stats = {
                "total_documents": len(documents),
                "content_count": content_count,
                "question_count": question_count,
                "concept_count": concept_count,
                "vocabulary_size": self._tfidf.vocabulary_size,
                "built_at": self._index_built_at,
            }

            self._logger.log(
                "INFO", MODULE_NAME, "build_tfidf_index",
                f"Index built: {len(documents)} docs "
                f"(content={content_count}, questions={question_count}, "
                f"concepts={concept_count}), "
                f"vocab={self._tfidf.vocabulary_size}"
            )
            return Result(success=True, data=stats)

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "build_tfidf_index",
                f"Error building index: {e}",
                {"traceback": traceback.format_exc()}
            )
            return Result(
                success=False,
                error=str(e),
                error_code="INDEX_BUILD_ERROR",
            )

    # -------------------------------------------------------------------
    # Similarity Matrix for Cross-Reference
    # -------------------------------------------------------------------

    def compute_subtopic_similarities(
        self, threshold: float = 0.5
    ) -> List[Dict[str, Any]]:
        """
        Compute similarity scores between all subtopic pairs.

        Used by M19 (cross_reference_engine) for cross-topic linking.

        Args:
            threshold: Minimum similarity to include in results.

        Returns:
            List of dicts with source_subtopic_id, target_subtopic_id,
            and similarity_score.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "compute_subtopic_similarities",
            f"Entered with threshold={threshold}"
        )
        try:
            # Aggregate content by subtopic
            query = """
                SELECT
                    st.id AS subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name,
                    GROUP_CONCAT(cb.content_text, ' ') AS combined_text
                FROM subtopics st
                JOIN topics t ON st.topic_id = t.id
                LEFT JOIN content_blocks cb ON cb.subtopic_id = st.id
                GROUP BY st.id, st.name, st.topic_id, t.name
                HAVING combined_text IS NOT NULL
                   AND LENGTH(combined_text) > 0
                ORDER BY st.id
            """
            rows = self._db.fetch_all(query, ())
            if len(rows) < 2:
                self._logger.log(
                    "INFO", MODULE_NAME,
                    "compute_subtopic_similarities",
                    "Fewer than 2 subtopics with content, skipping"
                )
                return []

            # Build subtopic-level TF-IDF
            subtopic_tfidf = TFIDFEngine(self._logger)
            documents = []
            subtopic_info: Dict[int, Dict] = {}

            for row in rows:
                sid = row["subtopic_id"]
                text = row["combined_text"] or ""
                if not text.strip():
                    continue
                documents.append({
                    "id": sid,
                    "type": "subtopic",
                    "text": text,
                })
                subtopic_info[sid] = {
                    "name": row["subtopic_name"],
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                }

            if len(documents) < 2:
                return []

            if not subtopic_tfidf.build_index(documents):
                return []

            # Compute pairwise similarities
            similarities: List[Dict[str, Any]] = []
            for i in range(len(documents)):
                similar_items = subtopic_tfidf.find_similar(
                    i, top_k=len(documents), threshold=threshold
                )
                source_id = documents[i]["id"]

                for target_id, _, score in similar_items:
                    # Avoid duplicate pairs (only keep where source < target)
                    if source_id >= target_id:
                        continue

                    source_info = subtopic_info.get(source_id, {})
                    target_info = subtopic_info.get(target_id, {})

                    similarities.append({
                        "source_subtopic_id": source_id,
                        "source_subtopic_name": source_info.get("name", ""),
                        "source_topic_id": source_info.get("topic_id", 0),
                        "source_topic_name": source_info.get(
                            "topic_name", ""
                        ),
                        "target_subtopic_id": target_id,
                        "target_subtopic_name": target_info.get("name", ""),
                        "target_topic_id": target_info.get("topic_id", 0),
                        "target_topic_name": target_info.get(
                            "topic_name", ""
                        ),
                        "similarity_score": score,
                    })

            # Sort by score descending
            similarities.sort(
                key=lambda x: x["similarity_score"], reverse=True
            )

            self._logger.log(
                "INFO", MODULE_NAME, "compute_subtopic_similarities",
                f"Computed {len(similarities)} subtopic similarity pairs "
                f"above threshold {threshold}"
            )
            return similarities

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "compute_subtopic_similarities",
                f"Error computing similarities: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Get Suggested Groupings (I6)
    # -------------------------------------------------------------------

    def get_suggested_groupings(
        self, threshold: float = 0.7
    ) -> List[Dict[str, Any]]:
        """
        Suggest content grouping assignments for ungrouped or
        loosely grouped content blocks.

        Uses TF-IDF similarity to find the best-matching subtopic
        for content blocks currently in "Uncategorized".

        Args:
            threshold: Minimum similarity score for suggestions.

        Returns:
            List of dicts with content_id, suggested_subtopic_id,
            suggested_subtopic_name, similarity_score.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_suggested_groupings",
            f"Entered with threshold={threshold}"
        )
        try:
            # Find uncategorized content blocks
            uncategorized_query = """
                SELECT cb.id, cb.content_text, cb.subtopic_id
                FROM content_blocks cb
                JOIN subtopics st ON cb.subtopic_id = st.id
                WHERE st.name = 'Uncategorized'
                  AND LENGTH(cb.content_text) > 50
            """
            uncat_rows = self._db.fetch_all(uncategorized_query, ())
            if not uncat_rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_suggested_groupings",
                    "No uncategorized content to group"
                )
                return []

            # Get all categorized subtopics with their content
            categorized_query = """
                SELECT
                    st.id AS subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name,
                    GROUP_CONCAT(cb.content_text, ' ') AS combined_text
                FROM subtopics st
                JOIN topics t ON st.topic_id = t.id
                JOIN content_blocks cb ON cb.subtopic_id = st.id
                WHERE st.name != 'Uncategorized'
                GROUP BY st.id
                HAVING LENGTH(combined_text) > 0
            """
            cat_rows = self._db.fetch_all(categorized_query, ())
            if not cat_rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_suggested_groupings",
                    "No categorized subtopics to compare against"
                )
                return []

            # Build mini index from categorized subtopics
            cat_tfidf = TFIDFEngine(self._logger)
            cat_docs = []
            cat_info: Dict[int, Dict] = {}

            for row in cat_rows:
                sid = row["subtopic_id"]
                cat_docs.append({
                    "id": sid,
                    "type": "subtopic",
                    "text": row["combined_text"],
                })
                cat_info[sid] = {
                    "name": row["subtopic_name"],
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                }

            if not cat_tfidf.build_index(cat_docs):
                return []

            # For each uncategorized block, find best matching subtopic
            suggestions = []
            for uncat in uncat_rows:
                block_id = uncat["id"]
                block_text = uncat["content_text"] or ""
                if not block_text.strip():
                    continue

                # Search for best match
                matches = cat_tfidf.search(block_text, top_k=3)
                if matches:
                    best_id, _, best_score = matches[0]
                    if best_score >= threshold:
                        info = cat_info.get(best_id, {})
                        suggestions.append({
                            "content_id": block_id,
                            "content_preview": (
                                block_text[:150] + "..."
                                if len(block_text) > 150
                                else block_text
                            ),
                            "current_subtopic_id": uncat["subtopic_id"],
                            "suggested_subtopic_id": best_id,
                            "suggested_subtopic_name": info.get(
                                "name", ""
                            ),
                            "suggested_topic_name": info.get(
                                "topic_name", ""
                            ),
                            "similarity_score": best_score,
                        })

            suggestions.sort(
                key=lambda x: x["similarity_score"], reverse=True
            )

            self._logger.log(
                "INFO", MODULE_NAME, "get_suggested_groupings",
                f"Generated {len(suggestions)} grouping suggestions "
                f"from {len(uncat_rows)} uncategorized blocks"
            )
            return suggestions

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_suggested_groupings",
                f"Error computing groupings: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Index Status & Maintenance
    # -------------------------------------------------------------------

    def get_index_status(self) -> Dict[str, Any]:
        """
        Get current index status information.

        Returns:
            Dict with index stats and build time.
        """
        return {
            "is_built": self._tfidf.is_built,
            "document_count": self._tfidf.document_count,
            "vocabulary_size": self._tfidf.vocabulary_size,
            "built_at": self._index_built_at,
            "metadata_count": len(self._doc_metadata),
        }

    def invalidate_index(self):
        """
        Invalidate the current index, forcing rebuild on next search.

        Called when content, questions, or concepts are modified.
        """
        self._logger.log(
            "INFO", MODULE_NAME, "invalidate_index",
            "Search index invalidated"
        )
        self._tfidf._is_built = False
        self._index_built_at = None

    # -------------------------------------------------------------------
    # Keyword Extraction
    # -------------------------------------------------------------------

    def extract_keywords(
        self, text: str, top_k: int = 10
    ) -> List[Tuple[str, float]]:
        """
        Extract top keywords from text using TF-IDF scoring.

        Args:
            text: Text to extract keywords from.
            top_k: Number of keywords to return.

        Returns:
            List of (keyword, score) tuples sorted by score descending.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "extract_keywords",
            f"Entered with text_len={len(text)}, top_k={top_k}"
        )
        try:
            if not text or not text.strip():
                return []

            # Preprocess
            processed = self._tfidf._preprocess_text(text)
            stop_words = self._tfidf._get_stop_words()
            words = processed.split()

            # Filter stop words and short words
            filtered = [
                w for w in words
                if w not in stop_words and len(w) > 2
            ]

            if not filtered:
                return []

            # Calculate term frequency
            word_counts = Counter(filtered)
            total_words = len(filtered)

            # Score by TF * (word length factor)
            scored = []
            for word, count in word_counts.items():
                tf = count / total_words
                # Boost longer words slightly as they tend to be more specific
                length_boost = min(len(word) / 8.0, 1.5)
                score = tf * length_boost
                scored.append((word, round(score, 4)))

            # Sort by score descending
            scored.sort(key=lambda x: x[1], reverse=True)

            result = scored[:top_k]
            self._logger.log(
                "DEBUG", MODULE_NAME, "extract_keywords",
                f"Extracted {len(result)} keywords"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "extract_keywords",
                f"Error extracting keywords: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Private: Fallback SQL Search
    # -------------------------------------------------------------------

    def _fallback_search(
        self,
        query: str,
        scope: str,
        topic_ids: List[int],
        subtopic_ids: List[int],
        max_results: int
    ) -> List[Dict[str, Any]]:
        """
        Fallback to simple SQL LIKE search when TF-IDF is unavailable.

        Args:
            query: Search query string.
            scope: Search scope.
            topic_ids: Topic filter.
            subtopic_ids: Subtopic filter.
            max_results: Max results.

        Returns:
            List of search result dicts.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "_fallback_search",
            f"Using fallback SQL search for '{query}'"
        )
        results = []
        search_pattern = f"%{query}%"

        try:
            # Search content blocks
            if scope in ("all", "content"):
                content_conditions = [
                    "cb.content_text LIKE ?"
                ]
                content_params: list = [search_pattern]

                if topic_ids:
                    placeholders = ",".join("?" * len(topic_ids))
                    content_conditions.append(
                        f"st.topic_id IN ({placeholders})"
                    )
                    content_params.extend(topic_ids)

                if subtopic_ids:
                    placeholders = ",".join("?" * len(subtopic_ids))
                    content_conditions.append(
                        f"cb.subtopic_id IN ({placeholders})"
                    )
                    content_params.extend(subtopic_ids)

                where = " AND ".join(content_conditions)
                content_params.append(max_results)

                cq = f"""
                    SELECT
                        cb.id, cb.content_text, cb.subtopic_id,
                        st.name AS subtopic_name, st.topic_id,
                        t.name AS topic_name
                    FROM content_blocks cb
                    JOIN subtopics st ON cb.subtopic_id = st.id
                    JOIN topics t ON st.topic_id = t.id
                    WHERE {where}
                    LIMIT ?
                """
                c_rows = self._db.fetch_all(cq, tuple(content_params))
                for row in c_rows:
                    text = row.get("content_text", "")
                    results.append({
                        "item_type": "content",
                        "item_id": row["id"],
                        "title": text[:80] if text else "",
                        "snippet": self._create_snippet(text, query),
                        "relevance_score": 0.5,
                        "topic_name": row.get("topic_name", ""),
                        "subtopic_name": row.get("subtopic_name", ""),
                        "topic_id": row.get("topic_id", 0),
                        "subtopic_id": row.get("subtopic_id", 0),
                        "metadata": {},
                    })

            # Search questions
            if scope in ("all", "questions"):
                q_conditions = [
                    "(q.question_text LIKE ? OR q.correct_answer LIKE ?)"
                ]
                q_params: list = [search_pattern, search_pattern]

                if topic_ids:
                    placeholders = ",".join("?" * len(topic_ids))
                    q_conditions.append(
                        f"st.topic_id IN ({placeholders})"
                    )
                    q_params.extend(topic_ids)

                if subtopic_ids:
                    placeholders = ",".join("?" * len(subtopic_ids))
                    q_conditions.append(
                        f"q.subtopic_id IN ({placeholders})"
                    )
                    q_params.extend(subtopic_ids)

                q_conditions.append("q.is_archived = 0")
                where = " AND ".join(q_conditions)
                q_params.append(max_results)

                qq = f"""
                    SELECT
                        q.id, q.question_text, q.subtopic_id,
                        q.question_type, q.difficulty,
                        st.name AS subtopic_name, st.topic_id,
                        t.name AS topic_name
                    FROM questions q
                    JOIN subtopics st ON q.subtopic_id = st.id
                    JOIN topics t ON st.topic_id = t.id
                    WHERE {where}
                    LIMIT ?
                """
                q_rows = self._db.fetch_all(qq, tuple(q_params))
                for row in q_rows:
                    q_text = row.get("question_text", "")
                    results.append({
                        "item_type": "question",
                        "item_id": row["id"],
                        "title": q_text[:80] if q_text else "",
                        "snippet": self._create_snippet(q_text, query),
                        "relevance_score": 0.5,
                        "topic_name": row.get("topic_name", ""),
                        "subtopic_name": row.get("subtopic_name", ""),
                        "topic_id": row.get("topic_id", 0),
                        "subtopic_id": row.get("subtopic_id", 0),
                        "metadata": {
                            "question_type": row.get("question_type", ""),
                            "difficulty": row.get("difficulty", ""),
                        },
                    })

            # Search concepts
            if scope in ("all", "concepts"):
                concept_conditions = [
                    "(c.term LIKE ? OR c.definition LIKE ?)"
                ]
                concept_params: list = [search_pattern, search_pattern]

                if topic_ids:
                    placeholders = ",".join("?" * len(topic_ids))
                    concept_conditions.append(
                        f"st.topic_id IN ({placeholders})"
                    )
                    concept_params.extend(topic_ids)

                if subtopic_ids:
                    placeholders = ",".join("?" * len(subtopic_ids))
                    concept_conditions.append(
                        f"c.subtopic_id IN ({placeholders})"
                    )
                    concept_params.extend(subtopic_ids)

                where = " AND ".join(concept_conditions)
                concept_params.append(max_results)

                conq = f"""
                    SELECT
                        c.id, c.term, c.definition, c.concept_type,
                        c.subtopic_id,
                        st.name AS subtopic_name, st.topic_id,
                        t.name AS topic_name
                    FROM concepts c
                    JOIN subtopics st ON c.subtopic_id = st.id
                    JOIN topics t ON st.topic_id = t.id
                    WHERE {where}
                    LIMIT ?
                """
                con_rows = self._db.fetch_all(conq, tuple(concept_params))
                for row in con_rows:
                    term = row.get("term", "")
                    definition = row.get("definition", "")
                    results.append({
                        "item_type": "concept",
                        "item_id": row["id"],
                        "title": term,
                        "snippet": self._create_snippet(
                            definition, query
                        ),
                        "relevance_score": 0.5,
                        "topic_name": row.get("topic_name", ""),
                        "subtopic_name": row.get("subtopic_name", ""),
                        "topic_id": row.get("topic_id", 0),
                        "subtopic_id": row.get("subtopic_id", 0),
                        "metadata": {
                            "concept_type": row.get("concept_type", ""),
                        },
                    })

            self._logger.log(
                "INFO", MODULE_NAME, "_fallback_search",
                f"Fallback search for '{query}': {len(results)} results"
            )
            return results[:max_results]

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "_fallback_search",
                f"Fallback search error: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Private: Snippet Creation
    # -------------------------------------------------------------------

    def _create_snippet(
        self, text: str, query: str, context_chars: int = 120
    ) -> str:
        """
        Create a context snippet around the query match in text.

        Args:
            text: Full text to extract snippet from.
            query: Query to highlight in snippet.
            context_chars: Characters of context around match.

        Returns:
            Snippet string with context around the query match.
        """
        if not text:
            return ""

        text_lower = text.lower()
        query_lower = query.lower().strip()
        query_words = query_lower.split()

        # Try to find the first query word in text
        best_pos = -1
        for word in query_words:
            pos = text_lower.find(word)
            if pos >= 0:
                best_pos = pos
                break

        if best_pos < 0:
            # No match found; return beginning of text
            snippet = text[:context_chars * 2]
            if len(text) > context_chars * 2:
                snippet += "..."
            return snippet

        # Extract context around match
        start = max(0, best_pos - context_chars)
        end = min(len(text), best_pos + len(query_words[0]) + context_chars)

        snippet = text[start:end].strip()

        # Add ellipsis indicators
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(text) else ""

        return f"{prefix}{snippet}{suffix}"

    # -------------------------------------------------------------------
    # Private: Quick Relevance Boost
    # -------------------------------------------------------------------

    def _boost_exact_matches(
        self,
        results: List[Dict[str, Any]],
        query: str
    ) -> List[Dict[str, Any]]:
        """
        Boost relevance scores for results with exact query matches.

        Args:
            results: List of search results.
            query: Original query string.

        Returns:
            Results with adjusted scores.
        """
        query_lower = query.lower().strip()
        for result in results:
            title = (result.get("title", "") or "").lower()
            snippet = (result.get("snippet", "") or "").lower()

            if query_lower in title:
                result["relevance_score"] = min(
                    result["relevance_score"] * 1.5, 1.0
                )
            elif query_lower in snippet:
                result["relevance_score"] = min(
                    result["relevance_score"] * 1.2, 1.0
                )

        # Re-sort by score
        results.sort(
            key=lambda x: x["relevance_score"], reverse=True
        )
        return results


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------

_search_engine_instance: Optional[SearchEngine] = None


def init_search_engine(db_manager, logger) -> SearchEngine:
    """
    Initialize the module-level SearchEngine instance.

    Args:
        db_manager: DBManager instance.
        logger: AppLogger instance.

    Returns:
        Initialized SearchEngine instance.
    """
    global _search_engine_instance
    _search_engine_instance = SearchEngine(db_manager, logger)
    return _search_engine_instance


def get_search_engine() -> Optional[SearchEngine]:
    """
    Get the current module-level SearchEngine instance.

    Returns:
        SearchEngine instance or None if not initialized.
    """
    return _search_engine_instance


def search(
    query: str,
    scope: str = "all",
    filters: Optional[Dict] = None
) -> List[Dict[str, Any]]:
    """Module-level convenience: perform search."""
    if _search_engine_instance:
        return _search_engine_instance.search(query, scope, filters)
    return []


def find_similar_content(
    content_id: int, top_k: int = 10
) -> List[Dict[str, Any]]:
    """Module-level convenience: find similar content."""
    if _search_engine_instance:
        return _search_engine_instance.find_similar_content(
            content_id, top_k
        )
    return []


def build_tfidf_index() -> Result:
    """Module-level convenience: build TF-IDF index."""
    if _search_engine_instance:
        return _search_engine_instance.build_tfidf_index()
    return Result(
        success=False,
        error="SearchEngine not initialized",
        error_code="NOT_INITIALIZED",
    )