"""
StudyForge Knowledge Manager Module (M05)
==========================================
Manages the Topic → Subtopic → Content Block hierarchy.
Provides full CRUD operations for organizing study materials.

Dependencies: M20 (db_manager), M03 (constants), M32 (logger)
Layer: Domain (Level 4)

Hierarchy:
    Topic (e.g., "Physics")
    ├── Subtopic (e.g., "Thermodynamics")
    │   ├── Content Block 1 (text from import)
    │   ├── Content Block 2 (text from import)
    │   └── Content Block 3 (manual entry)
    └── Subtopic (e.g., "Mechanics")
        └── ...

Features:
- Full CRUD for topics, subtopics, and content blocks
- Move, merge, and split subtopics
- Protected defaults: Topic "General" (id=1), Subtopic "Uncategorized" (id=1)
- Content deduplication via SHA256 hash
- Full-text search with optional topic/subtopic filters
- Tag management for content blocks
- Read/understood tracking per content block
- Learning progress updates per subtopic
- Cascade delete with configurable behavior

Author: StudyForge Team
Version: 1.3.0
"""

# ============================================================
# STANDARD LIBRARY IMPORTS
# ============================================================
import json
import hashlib
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# STUDYFORGE IMPORTS (Level 0-1)
# ============================================================
from config.constants import (
    MODULE_NAMES,
    TABLE_NAMES,
    PROTECTED_TOPIC_ID,
    PROTECTED_SUBTOPIC_ID,
    MAX_CONTENT_BLOCK_SIZE,
    ContentTypes,
)
from tools.logger import get_logger, Result


# ============================================================
# MODULE IDENTITY
# ============================================================
MODULE_NAME = "knowledge_manager"
MODULE_ID = "M05"


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def _get_timestamp() -> str:
    """Get current ISO 8601 timestamp."""
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _compute_content_hash(text: str) -> str:
    """
    Compute SHA256 hash of normalized content text.

    Normalization: lowercase, strip whitespace, collapse multiple spaces.

    Args:
        text: Content text to hash.

    Returns:
        Hex digest of SHA256 hash.
    """
    normalized = " ".join(text.lower().strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ============================================================
# KNOWLEDGE MANAGER CLASS
# ============================================================

class KnowledgeManager:
    """
    Manages the knowledge hierarchy: Topics → Subtopics → Content Blocks.

    Provides all CRUD operations plus organizational features like
    moving, merging, and splitting subtopics.

    Protected items:
    - Topic "General" (id=1) cannot be deleted
    - Subtopic "Uncategorized" (id=1) cannot be deleted

    Usage:
        km = KnowledgeManager(db_manager)
        km.create_topic("Physics", "Science of matter", "#4A90D9")
        km.create_subtopic(1, "Mechanics", "Motion and forces")
        km.create_content_block(1, "Newton's first law states...", "text")
    """

    def __init__(self, db_manager) -> None:
        """
        Initialize KnowledgeManager with database manager.

        Args:
            db_manager: Active DBManager instance (M20).
        """
        self._logger = get_logger()
        self._db = db_manager

        self._logger.debug(
            MODULE_NAME, "__init__", "Knowledge Manager initialized"
        )

    # ============================================================
    # TOPIC OPERATIONS
    # ============================================================

    def create_topic(
        self,
        name: str,
        description: str = "",
        color_code: str = "#4A90D9"
    ) -> Result:
        """
        Create a new topic.

        Args:
            name: Topic name (must be unique, non-empty).
            description: Optional topic description.
            color_code: Hex color code for display.

        Returns:
            Result: success=True with data=topic_id.

        Side Effects:
            - Inserts a new row into topics table.
        """
        self._logger.debug(
            MODULE_NAME, "create_topic", f"Creating topic: '{name}'"
        )

        # Validate
        if not name or not name.strip():
            return Result(
                success=False,
                error="Topic name cannot be empty",
                error_code="VALIDATION_ERROR"
            )

        name = name.strip()

        # Check unique
        existing = self._db.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['topics']} WHERE name = ?",
            (name,)
        )

        if existing:
            return Result(
                success=False,
                error=f"Topic '{name}' already exists (id={existing['id']})",
                error_code="DUPLICATE"
            )

        now = _get_timestamp()

        # Get next sort order
        max_sort = self._db.fetch_scalar(
            f"SELECT COALESCE(MAX(sort_order), -1) FROM {TABLE_NAMES['topics']}"
        )
        sort_order = (max_sort or 0) + 1

        result = self._db.execute(
            f"""
            INSERT INTO {TABLE_NAMES['topics']}
            (name, description, color_code, sort_order, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, description, color_code, sort_order, now, now)
        )

        if result.success:
            topic_id = result.data.lastrowid
            self._logger.info(
                MODULE_NAME, "create_topic",
                f"Created topic: '{name}' (id={topic_id})"
            )
            return Result(success=True, data=topic_id)
        else:
            return Result(
                success=False,
                error=f"Failed to create topic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def update_topic(self, topic_id: int, **fields) -> Result:
        """
        Update a topic's fields.

        Args:
            topic_id: ID of the topic to update.
            **fields: Fields to update. Supported: name, description,
                     color_code, sort_order.

        Returns:
            Result: success=True if updated.

        Side Effects:
            - Updates the topic row in the database.
        """
        self._logger.debug(
            MODULE_NAME, "update_topic",
            f"Updating topic {topic_id}: {list(fields.keys())}"
        )

        # Check exists
        existing = self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['topics']} WHERE id = ?",
            (topic_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Topic not found: id={topic_id}",
                error_code="NOT_FOUND"
            )

        # Filter allowed fields
        allowed = {"name", "description", "color_code", "sort_order"}
        update_fields = {k: v for k, v in fields.items() if k in allowed}

        if not update_fields:
            return Result(
                success=False,
                error="No valid fields to update",
                error_code="VALIDATION_ERROR"
            )

        # If renaming, check unique
        if "name" in update_fields:
            new_name = update_fields["name"].strip()
            if not new_name:
                return Result(
                    success=False,
                    error="Topic name cannot be empty",
                    error_code="VALIDATION_ERROR"
                )

            dup = self._db.fetch_one(
                f"SELECT id FROM {TABLE_NAMES['topics']} "
                f"WHERE name = ? AND id != ?",
                (new_name, topic_id)
            )
            if dup:
                return Result(
                    success=False,
                    error=f"Topic name '{new_name}' already exists",
                    error_code="DUPLICATE"
                )

            update_fields["name"] = new_name

        # Build UPDATE query
        update_fields["updated_at"] = _get_timestamp()
        set_clause = ", ".join(f"{k} = ?" for k in update_fields)
        values = list(update_fields.values()) + [topic_id]

        result = self._db.execute(
            f"UPDATE {TABLE_NAMES['topics']} SET {set_clause} WHERE id = ?",
            tuple(values)
        )

        if result.success:
            self._logger.info(
                MODULE_NAME, "update_topic",
                f"Updated topic {topic_id}: {list(fields.keys())}"
            )
            return Result(success=True, data=topic_id)
        else:
            return Result(
                success=False,
                error=f"Failed to update topic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def delete_topic(self, topic_id: int, cascade: bool = False) -> Result:
        """
        Delete a topic.

        Args:
            topic_id: ID of the topic to delete.
            cascade: If True, delete all subtopics, content, and questions.
                    If False, move subtopics to "General" topic.

        Returns:
            Result: success=True if deleted.

        Side Effects:
            - If cascade: deletes subtopics, content blocks, and questions.
            - If not cascade: moves subtopics to topic id=1 (General).
            - Deletes the topic row.
        """
        self._logger.debug(
            MODULE_NAME, "delete_topic",
            f"Deleting topic {topic_id} (cascade={cascade})"
        )

        # Check protected
        if topic_id == PROTECTED_TOPIC_ID:
            return Result(
                success=False,
                error="Cannot delete protected topic 'General' (id=1)",
                error_code="PROTECTED"
            )

        # Check exists
        existing = self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['topics']} WHERE id = ?",
            (topic_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Topic not found: id={topic_id}",
                error_code="NOT_FOUND"
            )

        topic_name = existing["name"]

        if cascade:
            # Get all subtopics for this topic
            subtopics = self._db.fetch_all(
                f"SELECT id FROM {TABLE_NAMES['subtopics']} WHERE topic_id = ?",
                (topic_id,)
            )

            if subtopics:
                sub_ids = [s["id"] for s in subtopics]
                placeholders = ",".join("?" * len(sub_ids))

                # Delete content blocks
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['content_blocks']} "
                    f"WHERE subtopic_id IN ({placeholders})",
                    tuple(sub_ids)
                )

                # Delete questions
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['questions']} "
                    f"WHERE subtopic_id IN ({placeholders})",
                    tuple(sub_ids)
                )

                # Delete concepts
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['concepts']} "
                    f"WHERE subtopic_id IN ({placeholders})",
                    tuple(sub_ids)
                )

                # Delete learning progress
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['learning_progress']} "
                    f"WHERE subtopic_id IN ({placeholders})",
                    tuple(sub_ids)
                )

                # Delete cross references
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['cross_references']} "
                    f"WHERE source_subtopic_id IN ({placeholders}) "
                    f"OR target_subtopic_id IN ({placeholders})",
                    tuple(sub_ids + sub_ids)
                )

                # Delete subtopics
                self._db.execute(
                    f"DELETE FROM {TABLE_NAMES['subtopics']} "
                    f"WHERE topic_id = ?",
                    (topic_id,)
                )

            self._logger.info(
                MODULE_NAME, "delete_topic",
                f"Cascade deleted subtopics for topic '{topic_name}'"
            )
        else:
            # Move subtopics to General topic
            self._db.execute(
                f"UPDATE {TABLE_NAMES['subtopics']} "
                f"SET topic_id = ?, updated_at = ? WHERE topic_id = ?",
                (PROTECTED_TOPIC_ID, _get_timestamp(), topic_id)
            )

            self._logger.info(
                MODULE_NAME, "delete_topic",
                f"Moved subtopics from '{topic_name}' to 'General'"
            )

        # Delete the topic
        result = self._db.execute(
            f"DELETE FROM {TABLE_NAMES['topics']} WHERE id = ?",
            (topic_id,)
        )

        if result.success:
            self._logger.info(
                MODULE_NAME, "delete_topic",
                f"Deleted topic: '{topic_name}' (id={topic_id})"
            )
            return Result(success=True, data={"name": topic_name})
        else:
            return Result(
                success=False,
                error=f"Failed to delete topic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def get_all_topics(self) -> List[Dict]:
        """
        Get all topics ordered by sort_order.

        Returns:
            List of topic dicts with subtopic counts.
            Each dict includes: id, name, description, color_code,
            sort_order, created_at, updated_at, subtopic_count.
        """
        self._logger.debug(MODULE_NAME, "get_all_topics", "Fetching all topics")

        rows = self._db.fetch_all(
            f"""
            SELECT t.*,
                   COUNT(s.id) as subtopic_count
            FROM {TABLE_NAMES['topics']} t
            LEFT JOIN {TABLE_NAMES['subtopics']} s ON s.topic_id = t.id
            GROUP BY t.id
            ORDER BY t.sort_order ASC, t.name ASC
            """
        )

        return rows if rows else []

    def get_topic(self, topic_id: int) -> Optional[Dict]:
        """
        Get a single topic by ID.

        Args:
            topic_id: Topic ID.

        Returns:
            Topic dict or None if not found.
        """
        self._logger.debug(
            MODULE_NAME, "get_topic", f"Fetching topic {topic_id}"
        )

        return self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['topics']} WHERE id = ?",
            (topic_id,)
        )

    def get_topic_by_name(self, name: str) -> Optional[Dict]:
        """
        Get a topic by its name.

        Args:
            name: Topic name (case-sensitive).

        Returns:
            Topic dict or None if not found.
        """
        return self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['topics']} WHERE name = ?",
            (name.strip(),)
        )

    # ============================================================
    # SUBTOPIC OPERATIONS
    # ============================================================

    def create_subtopic(
        self,
        topic_id: int,
        name: str,
        description: str = ""
    ) -> Result:
        """
        Create a new subtopic under a topic.

        Args:
            topic_id: Parent topic ID (must exist).
            name: Subtopic name (must be unique within topic).
            description: Optional subtopic description.

        Returns:
            Result: success=True with data=subtopic_id.

        Side Effects:
            - Inserts a new row into subtopics table.
        """
        self._logger.debug(
            MODULE_NAME, "create_subtopic",
            f"Creating subtopic: '{name}' under topic {topic_id}"
        )

        # Validate name
        if not name or not name.strip():
            return Result(
                success=False,
                error="Subtopic name cannot be empty",
                error_code="VALIDATION_ERROR"
            )

        name = name.strip()

        # Check topic exists
        topic = self.get_topic(topic_id)
        if not topic:
            return Result(
                success=False,
                error=f"Parent topic not found: id={topic_id}",
                error_code="NOT_FOUND"
            )

        # Check unique (topic_id + name)
        existing = self._db.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['subtopics']} "
            f"WHERE topic_id = ? AND name = ?",
            (topic_id, name)
        )

        if existing:
            return Result(
                success=False,
                error=f"Subtopic '{name}' already exists under topic "
                      f"'{topic['name']}' (id={existing['id']})",
                error_code="DUPLICATE"
            )

        now = _get_timestamp()

        # Get next sort order within topic
        max_sort = self._db.fetch_scalar(
            f"SELECT COALESCE(MAX(sort_order), -1) FROM {TABLE_NAMES['subtopics']} "
            f"WHERE topic_id = ?",
            (topic_id,)
        )
        sort_order = (max_sort or 0) + 1

        result = self._db.execute(
            f"""
            INSERT INTO {TABLE_NAMES['subtopics']}
            (topic_id, name, description, sort_order, mastery_pct,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (topic_id, name, description, sort_order, 0.0, now, now)
        )

        if result.success:
            subtopic_id = result.data.lastrowid
            self._logger.info(
                MODULE_NAME, "create_subtopic",
                f"Created subtopic: '{name}' (id={subtopic_id}) "
                f"under topic '{topic['name']}'"
            )
            return Result(success=True, data=subtopic_id)
        else:
            return Result(
                success=False,
                error=f"Failed to create subtopic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def update_subtopic(self, subtopic_id: int, **fields) -> Result:
        """
        Update a subtopic's fields.

        Args:
            subtopic_id: ID of the subtopic to update.
            **fields: Fields to update. Supported: name, description,
                     sort_order, mastery_pct.

        Returns:
            Result: success=True if updated.
        """
        self._logger.debug(
            MODULE_NAME, "update_subtopic",
            f"Updating subtopic {subtopic_id}: {list(fields.keys())}"
        )

        existing = self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (subtopic_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Subtopic not found: id={subtopic_id}",
                error_code="NOT_FOUND"
            )

        allowed = {"name", "description", "sort_order", "mastery_pct"}
        update_fields = {k: v for k, v in fields.items() if k in allowed}

        if not update_fields:
            return Result(
                success=False,
                error="No valid fields to update",
                error_code="VALIDATION_ERROR"
            )

        # If renaming, check unique within topic
        if "name" in update_fields:
            new_name = update_fields["name"].strip()
            if not new_name:
                return Result(
                    success=False,
                    error="Subtopic name cannot be empty",
                    error_code="VALIDATION_ERROR"
                )

            dup = self._db.fetch_one(
                f"SELECT id FROM {TABLE_NAMES['subtopics']} "
                f"WHERE topic_id = ? AND name = ? AND id != ?",
                (existing["topic_id"], new_name, subtopic_id)
            )
            if dup:
                return Result(
                    success=False,
                    error=f"Subtopic name '{new_name}' already exists "
                          f"in this topic",
                    error_code="DUPLICATE"
                )

            update_fields["name"] = new_name

        update_fields["updated_at"] = _get_timestamp()
        set_clause = ", ".join(f"{k} = ?" for k in update_fields)
        values = list(update_fields.values()) + [subtopic_id]

        result = self._db.execute(
            f"UPDATE {TABLE_NAMES['subtopics']} SET {set_clause} WHERE id = ?",
            tuple(values)
        )

        if result.success:
            self._logger.info(
                MODULE_NAME, "update_subtopic",
                f"Updated subtopic {subtopic_id}"
            )
            return Result(success=True, data=subtopic_id)
        else:
            return Result(
                success=False,
                error=f"Failed to update subtopic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def delete_subtopic(self, subtopic_id: int, cascade: bool = False) -> Result:
        """
        Delete a subtopic.

        Args:
            subtopic_id: ID of the subtopic to delete.
            cascade: If True, delete content blocks and questions.
                    If False, move them to "Uncategorized" subtopic.

        Returns:
            Result: success=True if deleted.
        """
        self._logger.debug(
            MODULE_NAME, "delete_subtopic",
            f"Deleting subtopic {subtopic_id} (cascade={cascade})"
        )

        if subtopic_id == PROTECTED_SUBTOPIC_ID:
            return Result(
                success=False,
                error="Cannot delete protected subtopic 'Uncategorized' (id=1)",
                error_code="PROTECTED"
            )

        existing = self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (subtopic_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Subtopic not found: id={subtopic_id}",
                error_code="NOT_FOUND"
            )

        subtopic_name = existing["name"]

        if cascade:
            # Delete content blocks
            self._db.execute(
                f"DELETE FROM {TABLE_NAMES['content_blocks']} "
                f"WHERE subtopic_id = ?",
                (subtopic_id,)
            )

            # Delete questions
            self._db.execute(
                f"DELETE FROM {TABLE_NAMES['questions']} "
                f"WHERE subtopic_id = ?",
                (subtopic_id,)
            )

            # Delete concepts
            self._db.execute(
                f"DELETE FROM {TABLE_NAMES['concepts']} "
                f"WHERE subtopic_id = ?",
                (subtopic_id,)
            )

            # Delete learning progress
            self._db.execute(
                f"DELETE FROM {TABLE_NAMES['learning_progress']} "
                f"WHERE subtopic_id = ?",
                (subtopic_id,)
            )

            # Delete cross references
            self._db.execute(
                f"DELETE FROM {TABLE_NAMES['cross_references']} "
                f"WHERE source_subtopic_id = ? OR target_subtopic_id = ?",
                (subtopic_id, subtopic_id)
            )
        else:
            now = _get_timestamp()

            # Move content blocks to Uncategorized
            self._db.execute(
                f"UPDATE {TABLE_NAMES['content_blocks']} "
                f"SET subtopic_id = ? WHERE subtopic_id = ?",
                (PROTECTED_SUBTOPIC_ID, subtopic_id)
            )

            # Move questions to Uncategorized
            self._db.execute(
                f"UPDATE {TABLE_NAMES['questions']} "
                f"SET subtopic_id = ? WHERE subtopic_id = ?",
                (PROTECTED_SUBTOPIC_ID, subtopic_id)
            )

            # Move concepts to Uncategorized
            self._db.execute(
                f"UPDATE {TABLE_NAMES['concepts']} "
                f"SET subtopic_id = ? WHERE subtopic_id = ?",
                (PROTECTED_SUBTOPIC_ID, subtopic_id)
            )

        # Delete subtopic
        result = self._db.execute(
            f"DELETE FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (subtopic_id,)
        )

        if result.success:
            self._logger.info(
                MODULE_NAME, "delete_subtopic",
                f"Deleted subtopic: '{subtopic_name}' (id={subtopic_id})"
            )
            return Result(success=True, data={"name": subtopic_name})
        else:
            return Result(
                success=False,
                error=f"Failed to delete subtopic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def get_subtopics(self, topic_id: int) -> List[Dict]:
        """
        Get all subtopics for a topic.

        Args:
            topic_id: Parent topic ID.

        Returns:
            List of subtopic dicts with content block counts.
        """
        self._logger.debug(
            MODULE_NAME, "get_subtopics",
            f"Fetching subtopics for topic {topic_id}"
        )

        rows = self._db.fetch_all(
            f"""
            SELECT s.*,
                   COUNT(cb.id) as content_count
            FROM {TABLE_NAMES['subtopics']} s
            LEFT JOIN {TABLE_NAMES['content_blocks']} cb
                ON cb.subtopic_id = s.id
            WHERE s.topic_id = ?
            GROUP BY s.id
            ORDER BY s.sort_order ASC, s.name ASC
            """,
            (topic_id,)
        )

        return rows if rows else []

    def get_all_subtopics(self) -> List[Dict]:
        """
        Get all subtopics across all topics.

        Returns:
            List of subtopic dicts with topic name included.
        """
        self._logger.debug(
            MODULE_NAME, "get_all_subtopics", "Fetching all subtopics"
        )

        rows = self._db.fetch_all(
            f"""
            SELECT s.*, t.name as topic_name
            FROM {TABLE_NAMES['subtopics']} s
            JOIN {TABLE_NAMES['topics']} t ON t.id = s.topic_id
            ORDER BY t.sort_order ASC, s.sort_order ASC
            """
        )

        return rows if rows else []

    def get_subtopic(self, subtopic_id: int) -> Optional[Dict]:
        """
        Get a single subtopic by ID.

        Args:
            subtopic_id: Subtopic ID.

        Returns:
            Subtopic dict with topic name, or None if not found.
        """
        return self._db.fetch_one(
            f"""
            SELECT s.*, t.name as topic_name
            FROM {TABLE_NAMES['subtopics']} s
            JOIN {TABLE_NAMES['topics']} t ON t.id = s.topic_id
            WHERE s.id = ?
            """,
            (subtopic_id,)
        )

    def move_subtopic(self, subtopic_id: int, new_topic_id: int) -> Result:
        """
        Move a subtopic to a different topic.

        Args:
            subtopic_id: ID of subtopic to move.
            new_topic_id: ID of destination topic.

        Returns:
            Result: success=True if moved.

        Side Effects:
            - Updates subtopic's topic_id.
            - Content blocks and questions stay attached.
        """
        self._logger.debug(
            MODULE_NAME, "move_subtopic",
            f"Moving subtopic {subtopic_id} to topic {new_topic_id}"
        )

        # Validate subtopic exists
        subtopic = self.get_subtopic(subtopic_id)
        if not subtopic:
            return Result(
                success=False,
                error=f"Subtopic not found: id={subtopic_id}",
                error_code="NOT_FOUND"
            )

        # Validate target topic exists
        target = self.get_topic(new_topic_id)
        if not target:
            return Result(
                success=False,
                error=f"Target topic not found: id={new_topic_id}",
                error_code="NOT_FOUND"
            )

        # Check name uniqueness in target topic
        dup = self._db.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['subtopics']} "
            f"WHERE topic_id = ? AND name = ? AND id != ?",
            (new_topic_id, subtopic["name"], subtopic_id)
        )

        if dup:
            return Result(
                success=False,
                error=f"Subtopic '{subtopic['name']}' already exists "
                      f"in topic '{target['name']}'",
                error_code="DUPLICATE"
            )

        result = self._db.execute(
            f"UPDATE {TABLE_NAMES['subtopics']} "
            f"SET topic_id = ?, updated_at = ? WHERE id = ?",
            (new_topic_id, _get_timestamp(), subtopic_id)
        )

        if result.success:
            self._logger.info(
                MODULE_NAME, "move_subtopic",
                f"Moved '{subtopic['name']}' from "
                f"'{subtopic['topic_name']}' to '{target['name']}'"
            )
            return Result(success=True, data=subtopic_id)
        else:
            return Result(
                success=False,
                error=f"Failed to move subtopic: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def merge_subtopics(self, source_id: int, target_id: int) -> Result:
        """
        Merge source subtopic into target subtopic.

        Moves all content blocks, questions, and concepts from source
        to target, then deletes the source subtopic.

        Args:
            source_id: ID of subtopic to merge FROM (will be deleted).
            target_id: ID of subtopic to merge INTO (receives content).

        Returns:
            Result: success=True with data containing moved counts.
        """
        self._logger.debug(
            MODULE_NAME, "merge_subtopics",
            f"Merging subtopic {source_id} into {target_id}"
        )

        if source_id == target_id:
            return Result(
                success=False,
                error="Cannot merge a subtopic into itself",
                error_code="VALIDATION_ERROR"
            )

        if source_id == PROTECTED_SUBTOPIC_ID:
            return Result(
                success=False,
                error="Cannot merge protected subtopic 'Uncategorized'",
                error_code="PROTECTED"
            )

        # Validate both exist
        source = self.get_subtopic(source_id)
        target = self.get_subtopic(target_id)

        if not source:
            return Result(
                success=False,
                error=f"Source subtopic not found: id={source_id}",
                error_code="NOT_FOUND"
            )

        if not target:
            return Result(
                success=False,
                error=f"Target subtopic not found: id={target_id}",
                error_code="NOT_FOUND"
            )

        now = _get_timestamp()

        # Move content blocks
        self._db.execute(
            f"UPDATE {TABLE_NAMES['content_blocks']} "
            f"SET subtopic_id = ? WHERE subtopic_id = ?",
            (target_id, source_id)
        )

        # Move questions
        self._db.execute(
            f"UPDATE {TABLE_NAMES['questions']} "
            f"SET subtopic_id = ?, updated_at = ? WHERE subtopic_id = ?",
            (target_id, now, source_id)
        )

        # Move concepts
        self._db.execute(
            f"UPDATE {TABLE_NAMES['concepts']} "
            f"SET subtopic_id = ? WHERE subtopic_id = ?",
            (target_id, source_id)
        )

        # Delete learning progress for source
        self._db.execute(
            f"DELETE FROM {TABLE_NAMES['learning_progress']} "
            f"WHERE subtopic_id = ?",
            (source_id,)
        )

        # Update cross references
        self._db.execute(
            f"UPDATE {TABLE_NAMES['cross_references']} "
            f"SET source_subtopic_id = ? WHERE source_subtopic_id = ?",
            (target_id, source_id)
        )
        self._db.execute(
            f"UPDATE {TABLE_NAMES['cross_references']} "
            f"SET target_subtopic_id = ? WHERE target_subtopic_id = ?",
            (target_id, source_id)
        )

        # Delete source subtopic
        self._db.execute(
            f"DELETE FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (source_id,)
        )

        # Recalculate target learning progress
        self._update_learning_progress(target_id)

        self._logger.info(
            MODULE_NAME, "merge_subtopics",
            f"Merged '{source['name']}' into '{target['name']}'"
        )

        return Result(
            success=True,
            data={
                "source": source["name"],
                "target": target["name"],
            }
        )

    def split_subtopic(
        self,
        subtopic_id: int,
        block_ids: List[int],
        new_name: str
    ) -> Result:
        """
        Split a subtopic by moving selected content blocks to a new subtopic.

        Creates a new subtopic under the same topic, then moves the
        specified content blocks to it.

        Args:
            subtopic_id: ID of the subtopic to split FROM.
            block_ids: List of content block IDs to move to new subtopic.
            new_name: Name for the new subtopic.

        Returns:
            Result: success=True with data=new_subtopic_id.
        """
        self._logger.debug(
            MODULE_NAME, "split_subtopic",
            f"Splitting subtopic {subtopic_id}: {len(block_ids)} blocks "
            f"→ '{new_name}'"
        )

        if not block_ids:
            return Result(
                success=False,
                error="No content blocks specified for split",
                error_code="VALIDATION_ERROR"
            )

        if not new_name or not new_name.strip():
            return Result(
                success=False,
                error="New subtopic name cannot be empty",
                error_code="VALIDATION_ERROR"
            )

        # Get source subtopic
        source = self.get_subtopic(subtopic_id)
        if not source:
            return Result(
                success=False,
                error=f"Source subtopic not found: id={subtopic_id}",
                error_code="NOT_FOUND"
            )

        # Create new subtopic under same topic
        create_result = self.create_subtopic(
            source["topic_id"], new_name.strip()
        )

        if not create_result.success:
            return create_result

        new_subtopic_id = create_result.data

        # Move content blocks
        placeholders = ",".join("?" * len(block_ids))
        self._db.execute(
            f"UPDATE {TABLE_NAMES['content_blocks']} "
            f"SET subtopic_id = ? "
            f"WHERE id IN ({placeholders}) AND subtopic_id = ?",
            tuple([new_subtopic_id] + block_ids + [subtopic_id])
        )

        # Recalculate learning progress for both subtopics
        self._update_learning_progress(subtopic_id)
        self._update_learning_progress(new_subtopic_id)

        self._logger.info(
            MODULE_NAME, "split_subtopic",
            f"Split {len(block_ids)} blocks from '{source['name']}' "
            f"into new subtopic '{new_name}' (id={new_subtopic_id})"
        )

        return Result(success=True, data=new_subtopic_id)

    # ============================================================
    # CONTENT BLOCK OPERATIONS
    # ============================================================

    def create_content_block(
        self,
        subtopic_id: int,
        content_text: str,
        content_type: str = "text",
        source_file_id: Optional[int] = None,
        page_number: Optional[int] = None,
        summary: str = "",
        tags: Optional[List[str]] = None
    ) -> Result:
        """
        Create a new content block.

        Args:
            subtopic_id: Parent subtopic ID (must exist).
            content_text: The actual content text.
            content_type: Type of content (text/table/image_ref/formula).
            source_file_id: Import history reference (optional).
            page_number: Source page number (optional).
            summary: AI-generated summary (optional).
            tags: List of tag strings (optional).

        Returns:
            Result: success=True with data=block_id.

        Side Effects:
            - Inserts content block row.
            - Updates learning progress for the subtopic.
        """
        self._logger.debug(
            MODULE_NAME, "create_content_block",
            f"Creating content block in subtopic {subtopic_id} "
            f"(type={content_type})"
        )

        # Validate content
        if not content_text or not content_text.strip():
            return Result(
                success=False,
                error="Content text cannot be empty",
                error_code="VALIDATION_ERROR"
            )

        content_text = content_text.strip()

        # Validate content type
        if content_type not in ContentTypes.all_values():
            return Result(
                success=False,
                error=f"Invalid content type: '{content_type}'. "
                      f"Must be one of: {ContentTypes.all_values()}",
                error_code="VALIDATION_ERROR"
            )

        # Check subtopic exists
        subtopic = self._db.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['subtopics']} WHERE id = ?",
            (subtopic_id,)
        )

        if not subtopic:
            return Result(
                success=False,
                error=f"Subtopic not found: id={subtopic_id}",
                error_code="NOT_FOUND"
            )

        # Enforce max block size
        if len(content_text) > MAX_CONTENT_BLOCK_SIZE:
            self._logger.warning(
                MODULE_NAME, "create_content_block",
                f"Content exceeds max size ({len(content_text)} > "
                f"{MAX_CONTENT_BLOCK_SIZE}), truncating"
            )
            content_text = content_text[:MAX_CONTENT_BLOCK_SIZE]

        # Compute hash for dedup
        content_hash = _compute_content_hash(content_text)

        # Check duplicate
        existing = self._db.fetch_one(
            f"SELECT id FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE content_hash = ? AND subtopic_id = ?",
            (content_hash, subtopic_id)
        )

        if existing:
            return Result(
                success=False,
                error=f"Duplicate content block exists "
                      f"(id={existing['id']})",
                error_code="DUPLICATE"
            )

        now = _get_timestamp()
        tags_json = json.dumps(tags if tags else [])

        # Get next sort order
        max_sort = self._db.fetch_scalar(
            f"SELECT COALESCE(MAX(sort_order), -1) "
            f"FROM {TABLE_NAMES['content_blocks']} WHERE subtopic_id = ?",
            (subtopic_id,)
        )
        sort_order = (max_sort or 0) + 1

        result = self._db.execute(
            f"""
            INSERT INTO {TABLE_NAMES['content_blocks']}
            (subtopic_id, source_file_id, content_type, content_text,
             summary, page_number, sort_order, is_highlighted, is_understood,
             tags, content_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                subtopic_id, source_file_id, content_type, content_text,
                summary, page_number, sort_order, 0, 0,
                tags_json, content_hash, now
            )
        )

        if result.success:
            block_id = result.data.lastrowid

            # Update learning progress
            self._update_learning_progress(subtopic_id)

            self._logger.info(
                MODULE_NAME, "create_content_block",
                f"Created content block {block_id} in subtopic {subtopic_id}"
            )
            return Result(success=True, data=block_id)
        else:
            return Result(
                success=False,
                error=f"Failed to create content block: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def create_content_blocks_batch(
        self,
        subtopic_id: int,
        blocks: List[Dict]
    ) -> Result:
        """
        Create multiple content blocks at once.

        More efficient than calling create_content_block in a loop.
        Skips duplicates silently.

        Args:
            subtopic_id: Parent subtopic ID.
            blocks: List of dicts with keys:
                   content_text (required), content_type, source_file_id,
                   page_number, summary, tags.

        Returns:
            Result: success=True with data containing counts.
        """
        self._logger.debug(
            MODULE_NAME, "create_content_blocks_batch",
            f"Batch creating {len(blocks)} blocks in subtopic {subtopic_id}"
        )

        created = 0
        skipped = 0
        errors = []

        for i, block in enumerate(blocks):
            content_text = block.get("content_text", "")

            if not content_text or not content_text.strip():
                skipped += 1
                continue

            result = self.create_content_block(
                subtopic_id=subtopic_id,
                content_text=content_text,
                content_type=block.get("content_type", "text"),
                source_file_id=block.get("source_file_id"),
                page_number=block.get("page_number"),
                summary=block.get("summary", ""),
                tags=block.get("tags"),
            )

            if result.success:
                created += 1
            elif result.error_code == "DUPLICATE":
                skipped += 1
            else:
                errors.append(f"Block {i}: {result.error}")

        self._logger.info(
            MODULE_NAME, "create_content_blocks_batch",
            f"Batch complete: {created} created, {skipped} skipped, "
            f"{len(errors)} errors"
        )

        result = Result(
            success=True,
            data={
                "created": created,
                "skipped": skipped,
                "errors": len(errors),
            }
        )

        for err in errors:
            result.add_warning(err)

        return result

    def update_content_block(self, block_id: int, **fields) -> Result:
        """
        Update a content block's fields.

        Args:
            block_id: ID of the content block.
            **fields: Fields to update. Supported: content_text,
                     content_type, summary, sort_order, is_highlighted,
                     is_understood, tags.

        Returns:
            Result: success=True if updated.
        """
        self._logger.debug(
            MODULE_NAME, "update_content_block",
            f"Updating content block {block_id}"
        )

        existing = self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['content_blocks']} WHERE id = ?",
            (block_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Content block not found: id={block_id}",
                error_code="NOT_FOUND"
            )

        allowed = {
            "content_text", "content_type", "summary",
            "sort_order", "is_highlighted", "is_understood", "tags"
        }
        update_fields = {k: v for k, v in fields.items() if k in allowed}

        if not update_fields:
            return Result(
                success=False,
                error="No valid fields to update",
                error_code="VALIDATION_ERROR"
            )

        # If content_text changed, recompute hash
        if "content_text" in update_fields:
            text = update_fields["content_text"]
            if not text or not text.strip():
                return Result(
                    success=False,
                    error="Content text cannot be empty",
                    error_code="VALIDATION_ERROR"
                )
            update_fields["content_text"] = text.strip()
            update_fields["content_hash"] = _compute_content_hash(text)

        # Convert tags list to JSON
        if "tags" in update_fields:
            if isinstance(update_fields["tags"], list):
                update_fields["tags"] = json.dumps(update_fields["tags"])

        # Build query
        set_clause = ", ".join(f"{k} = ?" for k in update_fields)
        values = list(update_fields.values()) + [block_id]

        result = self._db.execute(
            f"UPDATE {TABLE_NAMES['content_blocks']} "
            f"SET {set_clause} WHERE id = ?",
            tuple(values)
        )

        if result.success:
            # Update learning progress if understood changed
            if "is_understood" in fields:
                self._update_learning_progress(existing["subtopic_id"])

            self._logger.info(
                MODULE_NAME, "update_content_block",
                f"Updated content block {block_id}"
            )
            return Result(success=True, data=block_id)
        else:
            return Result(
                success=False,
                error=f"Failed to update content block: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def delete_content_block(self, block_id: int) -> Result:
        """
        Delete a content block.

        Args:
            block_id: ID of the content block.

        Returns:
            Result: success=True if deleted.
        """
        self._logger.debug(
            MODULE_NAME, "delete_content_block",
            f"Deleting content block {block_id}"
        )

        existing = self._db.fetch_one(
            f"SELECT subtopic_id FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE id = ?",
            (block_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Content block not found: id={block_id}",
                error_code="NOT_FOUND"
            )

        subtopic_id = existing["subtopic_id"]

        result = self._db.execute(
            f"DELETE FROM {TABLE_NAMES['content_blocks']} WHERE id = ?",
            (block_id,)
        )

        if result.success:
            # Update learning progress
            self._update_learning_progress(subtopic_id)

            self._logger.info(
                MODULE_NAME, "delete_content_block",
                f"Deleted content block {block_id}"
            )
            return Result(success=True, data=block_id)
        else:
            return Result(
                success=False,
                error=f"Failed to delete content block: {result.error}",
                error_code="DB_QUERY_ERROR"
            )

    def get_content_blocks(
        self,
        subtopic_id: int,
        include_understood: bool = True
    ) -> List[Dict]:
        """
        Get all content blocks for a subtopic.

        Args:
            subtopic_id: Parent subtopic ID.
            include_understood: If False, exclude understood blocks.

        Returns:
            List of content block dicts ordered by sort_order.
        """
        self._logger.debug(
            MODULE_NAME, "get_content_blocks",
            f"Fetching content for subtopic {subtopic_id}"
        )

        query = (
            f"SELECT * FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE subtopic_id = ?"
        )
        params = [subtopic_id]

        if not include_understood:
            query += " AND is_understood = 0"

        query += " ORDER BY sort_order ASC"

        rows = self._db.fetch_all(query, tuple(params))
        return rows if rows else []

    def get_content_block(self, block_id: int) -> Optional[Dict]:
        """
        Get a single content block by ID.

        Args:
            block_id: Content block ID.

        Returns:
            Content block dict or None.
        """
        return self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['content_blocks']} WHERE id = ?",
            (block_id,)
        )

    # ============================================================
    # CONTENT INTERACTION
    # ============================================================

    def mark_content_read(self, block_id: int) -> Result:
        """
        Mark a content block as read.

        Updates the learning progress for the parent subtopic.

        Args:
            block_id: Content block ID.

        Returns:
            Result: success=True if marked.
        """
        self._logger.debug(
            MODULE_NAME, "mark_content_read",
            f"Marking block {block_id} as read"
        )

        existing = self._db.fetch_one(
            f"SELECT subtopic_id FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE id = ?",
            (block_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Content block not found: id={block_id}",
                error_code="NOT_FOUND"
            )

        subtopic_id = existing["subtopic_id"]

        # Update learning progress (read count)
        self._update_learning_progress(subtopic_id, mark_read_block=block_id)

        self._logger.info(
            MODULE_NAME, "mark_content_read",
            f"Marked block {block_id} as read"
        )

        return Result(success=True, data=block_id)

    def mark_content_understood(self, block_id: int) -> Result:
        """
        Mark a content block as understood.

        Sets is_understood=1 on the block and updates learning progress.

        Args:
            block_id: Content block ID.

        Returns:
            Result: success=True if marked.
        """
        self._logger.debug(
            MODULE_NAME, "mark_content_understood",
            f"Marking block {block_id} as understood"
        )

        existing = self._db.fetch_one(
            f"SELECT subtopic_id, is_understood "
            f"FROM {TABLE_NAMES['content_blocks']} WHERE id = ?",
            (block_id,)
        )

        if not existing:
            return Result(
                success=False,
                error=f"Content block not found: id={block_id}",
                error_code="NOT_FOUND"
            )

        # Set is_understood on the content block
        self._db.execute(
            f"UPDATE {TABLE_NAMES['content_blocks']} "
            f"SET is_understood = 1 WHERE id = ?",
            (block_id,)
        )

        # Update learning progress
        self._update_learning_progress(existing["subtopic_id"])

        self._logger.info(
            MODULE_NAME, "mark_content_understood",
            f"Marked block {block_id} as understood"
        )

        return Result(success=True, data=block_id)

    def tag_content(self, block_id: int, tags: List[str]) -> Result:
        """
        Set tags on a content block.

        Replaces existing tags with the provided list.

        Args:
            block_id: Content block ID.
            tags: List of tag strings.

        Returns:
            Result: success=True if tags updated.
        """
        self._logger.debug(
            MODULE_NAME, "tag_content",
            f"Tagging block {block_id}: {tags}"
        )

        return self.update_content_block(block_id, tags=tags)

    def highlight_content(self, block_id: int, highlighted: bool = True) -> Result:
        """
        Set or remove highlight on a content block.

        Args:
            block_id: Content block ID.
            highlighted: True to highlight, False to remove.

        Returns:
            Result: success=True if updated.
        """
        return self.update_content_block(
            block_id, is_highlighted=1 if highlighted else 0
        )

    # ============================================================
    # SEARCH
    # ============================================================

    def search_content(
        self,
        query: str,
        topic_id: Optional[int] = None,
        subtopic_id: Optional[int] = None,
        limit: int = 50
    ) -> List[Dict]:
        """
        Search content blocks by text.

        Uses SQLite LIKE for simple text matching.
        For advanced NLP search, use M16 (search_engine).

        Args:
            query: Search query string.
            topic_id: Optional filter by topic.
            subtopic_id: Optional filter by subtopic.
            limit: Maximum results to return.

        Returns:
            List of matching content block dicts with topic/subtopic names.
        """
        self._logger.debug(
            MODULE_NAME, "search_content",
            f"Searching: '{query}' (topic={topic_id}, sub={subtopic_id})"
        )

        if not query or not query.strip():
            return []

        search_term = f"%{query.strip()}%"

        sql = f"""
            SELECT cb.*, s.name as subtopic_name, t.name as topic_name
            FROM {TABLE_NAMES['content_blocks']} cb
            JOIN {TABLE_NAMES['subtopics']} s ON s.id = cb.subtopic_id
            JOIN {TABLE_NAMES['topics']} t ON t.id = s.topic_id
            WHERE cb.content_text LIKE ?
        """
        params = [search_term]

        if subtopic_id is not None:
            sql += " AND cb.subtopic_id = ?"
            params.append(subtopic_id)
        elif topic_id is not None:
            sql += " AND s.topic_id = ?"
            params.append(topic_id)

        sql += " ORDER BY cb.sort_order ASC LIMIT ?"
        params.append(limit)

        rows = self._db.fetch_all(sql, tuple(params))
        return rows if rows else []

    # ============================================================
    # STATISTICS
    # ============================================================

    def get_topic_stats(self, topic_id: int) -> Dict:
        """
        Get statistics for a topic.

        Args:
            topic_id: Topic ID.

        Returns:
            Dict with subtopic_count, content_count, question_count,
            avg_mastery.
        """
        self._logger.debug(
            MODULE_NAME, "get_topic_stats",
            f"Getting stats for topic {topic_id}"
        )

        subtopic_count = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['subtopics']} "
            f"WHERE topic_id = ?",
            (topic_id,)
        ) or 0

        content_count = self._db.fetch_scalar(
            f"""
            SELECT COUNT(*) FROM {TABLE_NAMES['content_blocks']} cb
            JOIN {TABLE_NAMES['subtopics']} s ON s.id = cb.subtopic_id
            WHERE s.topic_id = ?
            """,
            (topic_id,)
        ) or 0

        question_count = self._db.fetch_scalar(
            f"""
            SELECT COUNT(*) FROM {TABLE_NAMES['questions']} q
            JOIN {TABLE_NAMES['subtopics']} s ON s.id = q.subtopic_id
            WHERE s.topic_id = ?
            """,
            (topic_id,)
        ) or 0

        avg_mastery_row = self._db.fetch_one(
            f"""
            SELECT COALESCE(AVG(mastery_pct), 0.0) as avg_mastery
            FROM {TABLE_NAMES['subtopics']}
            WHERE topic_id = ?
            """,
            (topic_id,)
        )

        avg_mastery = avg_mastery_row["avg_mastery"] if avg_mastery_row else 0.0

        return {
            "topic_id": topic_id,
            "subtopic_count": subtopic_count,
            "content_count": content_count,
            "question_count": question_count,
            "avg_mastery": round(avg_mastery, 1),
        }

    def get_content_count(self, subtopic_id: int) -> int:
        """
        Get count of content blocks in a subtopic.

        Args:
            subtopic_id: Subtopic ID.

        Returns:
            Integer count.
        """
        count = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE subtopic_id = ?",
            (subtopic_id,)
        )
        return count or 0

    # ============================================================
    # LEARNING PROGRESS
    # ============================================================

    def _update_learning_progress(
        self,
        subtopic_id: int,
        mark_read_block: Optional[int] = None
    ) -> None:
        """
        Recalculate and update learning progress for a subtopic.

        Called internally after content block changes.

        Args:
            subtopic_id: Subtopic ID to update.
            mark_read_block: If provided, count this block as read
                           in the progress calculation.
        """
        self._logger.debug(
            MODULE_NAME, "_update_learning_progress",
            f"Updating progress for subtopic {subtopic_id}"
        )

        # Count total blocks
        total = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE subtopic_id = ?",
            (subtopic_id,)
        ) or 0

        # Count understood blocks
        understood = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['content_blocks']} "
            f"WHERE subtopic_id = ? AND is_understood = 1",
            (subtopic_id,)
        ) or 0

        # Calculate progress
        progress_pct = 0.0
        if total > 0:
            progress_pct = round((understood / total) * 100, 1)

        now = _get_timestamp()

        # Check if learning_progress record exists
        existing = self._db.fetch_one(
            f"SELECT id, read_blocks FROM {TABLE_NAMES['learning_progress']} "
            f"WHERE subtopic_id = ?",
            (subtopic_id,)
        )

        # Calculate read blocks
        read_blocks = 0
        if existing:
            read_blocks = existing.get("read_blocks", 0) or 0

        if mark_read_block is not None:
            read_blocks += 1
            # Cap at total
            if read_blocks > total:
                read_blocks = total

        if existing:
            self._db.execute(
                f"""
                UPDATE {TABLE_NAMES['learning_progress']}
                SET total_blocks = ?, read_blocks = ?,
                    understood_blocks = ?, progress_pct = ?,
                    last_accessed_at = ?
                WHERE subtopic_id = ?
                """,
                (total, read_blocks, understood, progress_pct,
                 now, subtopic_id)
            )
        else:
            self._db.execute(
                f"""
                INSERT INTO {TABLE_NAMES['learning_progress']}
                (subtopic_id, total_blocks, read_blocks,
                 understood_blocks, progress_pct, last_accessed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (subtopic_id, total, read_blocks, understood,
                 progress_pct, now)
            )

        # Also update subtopic mastery_pct
        self._db.execute(
            f"UPDATE {TABLE_NAMES['subtopics']} "
            f"SET mastery_pct = ?, updated_at = ? WHERE id = ?",
            (progress_pct, now, subtopic_id)
        )

    def get_learning_progress(self, subtopic_id: int) -> Optional[Dict]:
        """
        Get learning progress for a subtopic.

        Args:
            subtopic_id: Subtopic ID.

        Returns:
            Learning progress dict or None.
        """
        return self._db.fetch_one(
            f"SELECT * FROM {TABLE_NAMES['learning_progress']} "
            f"WHERE subtopic_id = ?",
            (subtopic_id,)
        )

    # ============================================================
    # STATUS
    # ============================================================

    def get_status(self) -> Dict:
        """
        Get knowledge base status information.

        Returns:
            Dict with counts and statistics.
        """
        topic_count = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['topics']}"
        ) or 0

        subtopic_count = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['subtopics']}"
        ) or 0

        content_count = self._db.fetch_scalar(
            f"SELECT COUNT(*) FROM {TABLE_NAMES['content_blocks']}"
        ) or 0

        return {
            "topic_count": topic_count,
            "subtopic_count": subtopic_count,
            "content_count": content_count,
        }

    def __str__(self) -> str:
        """Human-readable string representation."""
        status = self.get_status()
        return (
            f"KnowledgeManager(topics={status['topic_count']}, "
            f"subtopics={status['subtopic_count']}, "
            f"content={status['content_count']})"
        )


# ============================================================
# END OF KNOWLEDGE MANAGER MODULE
# ============================================================