"""
StudyForge — Intelligence: Analyzer Module (M15)

Purpose:
    Provides analytics, weak area identification, difficulty calibration,
    mistake pattern analysis, confidence analysis, knowledge heatmap generation,
    and adaptive difficulty recommendations. Core intelligence module that
    powers the dashboard analytics and intelligent study features.

Dependencies:
    - M20: db_manager (database queries)
    - M03: constants (enums, thresholds, settings keys)
    - M32: logger (centralized logging)

Features Implemented:
    - I4:  Weak Area Predictor
    - I7:  Difficulty Auto-Calibration
    - I10: Adaptive Difficulty (Live)
    - I11: Knowledge Gap Heatmap
    - I15: Confidence Scoring Analysis
    - I26: Mistake Pattern Analyzer
    - I29: Question Difficulty Predictor
"""

import math
import json
import traceback
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from config.constants import (
    MODULE_NAMES,
    DIFFICULTY_LEVELS,
    DEFAULT_SETTINGS,
    LOG_LEVELS,
    TABLE_NAMES,
)

MODULE_NAME = "analyzer"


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
class WeakArea:
    """Represents a weak subtopic with its weakness score."""
    subtopic_id: int
    subtopic_name: str
    topic_id: int
    topic_name: str
    weighted_accuracy: float
    total_attempts: int
    recent_accuracy: float
    weakness_score: float


@dataclass
class HeatmapCell:
    """Represents one cell in the knowledge heatmap."""
    topic_id: int
    topic_name: str
    subtopic_id: int
    subtopic_name: str
    mastery_pct: float
    total_questions: int
    accuracy_rate: float
    color_category: str  # "red", "yellow", "green"


@dataclass
class MistakePattern:
    """Categorized mistake pattern for a subtopic."""
    pattern_type: str  # conceptual_gap / careless_error / time_pressure
    count: int
    percentage: float
    description: str
    example_question_ids: List[int]


@dataclass
class ConfidenceEntry:
    """Confidence vs accuracy analysis entry."""
    question_id: int
    question_text: str
    subtopic_name: str
    confidence_level: int
    is_correct: bool
    category: str  # overconfident / underconfident / calibrated


# ---------------------------------------------------------------------------
# Analyzer class
# ---------------------------------------------------------------------------

class Analyzer:
    """
    Core analytics engine for StudyForge.

    Provides weak area detection, knowledge heatmap generation,
    difficulty calibration, mistake pattern analysis, confidence
    scoring analysis, and adaptive difficulty recommendations.
    """

    def __init__(self, db_manager, logger):
        """
        Initialize the Analyzer.

        Args:
            db_manager: Instance of DBManager (M20) for database access.
            logger: Instance of AppLogger (M32) for logging.
        """
        self._db = db_manager
        self._logger = logger
        self._logger.log(
            "DEBUG", MODULE_NAME, "__init__",
            "Analyzer initialized"
        )

    # -------------------------------------------------------------------
    # I4: Weak Area Predictor
    # -------------------------------------------------------------------

    def get_weak_areas(self, user_limit: int = 10) -> List[Dict]:
        """
        Identify the weakest subtopics based on weighted recent accuracy.

        Uses recency-weighted accuracy: more recent attempts count more.
        Formula: weighted_accuracy = sum(is_correct * recency_weight) / sum(recency_weight)
        where recency_weight = 1 / (days_since_attempt + 1)

        Args:
            user_limit: Maximum number of weak areas to return.

        Returns:
            List of dicts with subtopic info and weakness scores,
            sorted from weakest to strongest.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_weak_areas",
            f"Entered with user_limit={user_limit}"
        )
        try:
            # Fetch all exam answers joined with questions and subtopics
            query = """
                SELECT
                    ea.is_correct,
                    ea.time_spent_sec,
                    ea.confidence_level,
                    es.completed_at,
                    q.id AS question_id,
                    q.subtopic_id,
                    q.difficulty,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name,
                    st.mastery_pct
                FROM exam_answers ea
                JOIN exam_sessions es ON ea.session_id = es.id
                JOIN questions q ON ea.question_id = q.id
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE es.status = 'completed'
                ORDER BY es.completed_at DESC
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_weak_areas",
                    "No exam data available for weak area analysis"
                )
                return []

            # Group by subtopic and compute weighted accuracy
            subtopic_data: Dict[int, Dict] = {}
            now = datetime.now()

            for row in rows:
                sid = row["subtopic_id"]
                if sid not in subtopic_data:
                    subtopic_data[sid] = {
                        "subtopic_id": sid,
                        "subtopic_name": row["subtopic_name"],
                        "topic_id": row["topic_id"],
                        "topic_name": row["topic_name"],
                        "mastery_pct": row["mastery_pct"] or 0.0,
                        "weighted_correct_sum": 0.0,
                        "weight_sum": 0.0,
                        "total_attempts": 0,
                        "recent_correct": 0,
                        "recent_total": 0,
                    }

                # Calculate recency weight
                completed_at = row.get("completed_at")
                days_since = 0
                if completed_at:
                    try:
                        completed_dt = datetime.fromisoformat(completed_at)
                        delta = now - completed_dt
                        days_since = max(delta.days, 0)
                    except (ValueError, TypeError):
                        days_since = 30  # fallback for parse errors

                recency_weight = 1.0 / (days_since + 1)
                is_correct = int(row["is_correct"] or 0)

                entry = subtopic_data[sid]
                entry["weighted_correct_sum"] += is_correct * recency_weight
                entry["weight_sum"] += recency_weight
                entry["total_attempts"] += 1

                # Track last 10 attempts for recent accuracy
                if entry["recent_total"] < 10:
                    entry["recent_total"] += 1
                    entry["recent_correct"] += is_correct

            # Calculate weakness scores
            weak_areas = []
            for sid, data in subtopic_data.items():
                if data["weight_sum"] > 0:
                    weighted_accuracy = (
                        data["weighted_correct_sum"] / data["weight_sum"]
                    )
                else:
                    weighted_accuracy = 0.0

                if data["recent_total"] > 0:
                    recent_accuracy = (
                        data["recent_correct"] / data["recent_total"]
                    )
                else:
                    recent_accuracy = 0.0

                # Weakness score: lower accuracy = higher weakness
                # Combine weighted accuracy (70%) with mastery (30%)
                mastery_factor = data["mastery_pct"] / 100.0
                weakness_score = 1.0 - (
                    0.7 * weighted_accuracy + 0.3 * mastery_factor
                )
                weakness_score = max(0.0, min(1.0, weakness_score))

                weak_areas.append({
                    "subtopic_id": data["subtopic_id"],
                    "subtopic_name": data["subtopic_name"],
                    "topic_id": data["topic_id"],
                    "topic_name": data["topic_name"],
                    "weighted_accuracy": round(weighted_accuracy * 100, 1),
                    "recent_accuracy": round(recent_accuracy * 100, 1),
                    "total_attempts": data["total_attempts"],
                    "mastery_pct": round(data["mastery_pct"], 1),
                    "weakness_score": round(weakness_score, 3),
                })

            # Sort by weakness_score descending (weakest first)
            weak_areas.sort(key=lambda x: x["weakness_score"], reverse=True)

            # Limit results
            result_list = weak_areas[:user_limit]

            self._logger.log(
                "INFO", MODULE_NAME, "get_weak_areas",
                f"Identified {len(result_list)} weak areas from "
                f"{len(subtopic_data)} subtopics analyzed"
            )
            return result_list

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_weak_areas",
                f"Error identifying weak areas: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # I11: Knowledge Gap Heatmap
    # -------------------------------------------------------------------

    def get_knowledge_heatmap(self) -> Dict[str, Dict[str, float]]:
        """
        Generate heatmap data showing mastery across all topics and subtopics.

        Returns a nested dict: topic_name -> subtopic_name -> mastery_pct
        Each cell is also categorized: red (<40%), yellow (40-70%), green (>70%).

        Returns:
            Dict with structure:
            {
                "topics": [...],
                "grid": {topic_name: {subtopic_name: {"mastery_pct": float, "color": str, ...}}},
                "summary": {"total_topics": int, "total_subtopics": int, ...}
            }
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_knowledge_heatmap",
            "Entered"
        )
        try:
            # Fetch all subtopics with their topics and question stats
            query = """
                SELECT
                    t.id AS topic_id,
                    t.name AS topic_name,
                    t.color_code,
                    st.id AS subtopic_id,
                    st.name AS subtopic_name,
                    st.mastery_pct,
                    (SELECT COUNT(*) FROM questions q
                     WHERE q.subtopic_id = st.id AND q.is_archived = 0)
                        AS total_questions,
                    (SELECT COALESCE(AVG(q2.accuracy_rate), 0.0)
                     FROM questions q2
                     WHERE q2.subtopic_id = st.id
                       AND q2.is_archived = 0
                       AND q2.times_asked > 0)
                        AS avg_accuracy
                FROM subtopics st
                JOIN topics t ON st.topic_id = t.id
                ORDER BY t.sort_order, t.name, st.sort_order, st.name
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_knowledge_heatmap",
                    "No subtopics found for heatmap"
                )
                return {
                    "topics": [],
                    "grid": {},
                    "summary": {
                        "total_topics": 0,
                        "total_subtopics": 0,
                        "avg_mastery": 0.0,
                        "red_count": 0,
                        "yellow_count": 0,
                        "green_count": 0,
                    }
                }

            # Build grid structure
            grid: Dict[str, Dict[str, Dict]] = {}
            topics_seen: List[Dict] = []
            topic_ids_seen = set()
            red_count = 0
            yellow_count = 0
            green_count = 0
            total_mastery = 0.0
            total_subtopics = 0

            for row in rows:
                topic_name = row["topic_name"]
                subtopic_name = row["subtopic_name"]
                mastery = float(row["mastery_pct"] or 0.0)
                accuracy = float(row["avg_accuracy"] or 0.0)
                total_q = int(row["total_questions"] or 0)

                # Effective mastery combines mastery_pct and accuracy
                if total_q > 0:
                    effective_mastery = 0.6 * mastery + 0.4 * accuracy
                else:
                    effective_mastery = mastery

                # Categorize color
                if effective_mastery < 40.0:
                    color_cat = "red"
                    red_count += 1
                elif effective_mastery < 70.0:
                    color_cat = "yellow"
                    yellow_count += 1
                else:
                    color_cat = "green"
                    green_count += 1

                total_mastery += effective_mastery
                total_subtopics += 1

                # Track unique topics
                tid = row["topic_id"]
                if tid not in topic_ids_seen:
                    topic_ids_seen.add(tid)
                    topics_seen.append({
                        "topic_id": tid,
                        "topic_name": topic_name,
                        "color_code": row["color_code"],
                    })

                # Populate grid
                if topic_name not in grid:
                    grid[topic_name] = {}
                grid[topic_name][subtopic_name] = {
                    "subtopic_id": row["subtopic_id"],
                    "mastery_pct": round(mastery, 1),
                    "accuracy_rate": round(accuracy, 1),
                    "effective_mastery": round(effective_mastery, 1),
                    "total_questions": total_q,
                    "color_category": color_cat,
                }

            avg_mastery = (
                total_mastery / total_subtopics if total_subtopics > 0 else 0.0
            )

            result = {
                "topics": topics_seen,
                "grid": grid,
                "summary": {
                    "total_topics": len(topics_seen),
                    "total_subtopics": total_subtopics,
                    "avg_mastery": round(avg_mastery, 1),
                    "red_count": red_count,
                    "yellow_count": yellow_count,
                    "green_count": green_count,
                },
            }

            self._logger.log(
                "INFO", MODULE_NAME, "get_knowledge_heatmap",
                f"Heatmap generated: {len(topics_seen)} topics, "
                f"{total_subtopics} subtopics, avg mastery={avg_mastery:.1f}%"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_knowledge_heatmap",
                f"Error generating heatmap: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "topics": [],
                "grid": {},
                "summary": {
                    "total_topics": 0,
                    "total_subtopics": 0,
                    "avg_mastery": 0.0,
                    "red_count": 0,
                    "yellow_count": 0,
                    "green_count": 0,
                }
            }

    # -------------------------------------------------------------------
    # I7: Difficulty Auto-Calibration
    # -------------------------------------------------------------------

    def calibrate_difficulties(self) -> Result:
        """
        Auto-adjust question difficulties based on observed accuracy rates.

        Rules:
        - If accuracy > 80% over last 50 attempts → upgrade difficulty
        - If accuracy < 40% over last 50 attempts → downgrade difficulty
        - Otherwise → maintain current difficulty

        Only calibrates questions with at least 5 attempts.

        Returns:
            Result with data={"adjusted_count": int, "upgrades": int, "downgrades": int}
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "calibrate_difficulties",
            "Entered"
        )
        try:
            # Fetch questions with enough data for calibration
            query = """
                SELECT id, difficulty, accuracy_rate, times_asked
                FROM questions
                WHERE is_archived = 0 AND times_asked >= 5
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "calibrate_difficulties",
                    "No questions with sufficient attempts for calibration"
                )
                return Result(
                    success=True,
                    data={"adjusted_count": 0, "upgrades": 0, "downgrades": 0}
                )

            difficulty_order = [
                DIFFICULTY_LEVELS.EASY,
                DIFFICULTY_LEVELS.MEDIUM,
                DIFFICULTY_LEVELS.HARD,
            ]
            difficulty_index = {d: i for i, d in enumerate(difficulty_order)}

            upgrades = 0
            downgrades = 0
            adjusted_count = 0
            update_batch = []

            for row in rows:
                qid = row["id"]
                current_diff = row["difficulty"]
                accuracy = float(row["accuracy_rate"] or 0.0)

                if current_diff not in difficulty_index:
                    continue

                current_idx = difficulty_index[current_diff]
                new_idx = current_idx

                # Check accuracy thresholds
                if accuracy > 80.0 and current_idx < len(difficulty_order) - 1:
                    new_idx = current_idx + 1
                    upgrades += 1
                elif accuracy < 40.0 and current_idx > 0:
                    new_idx = current_idx - 1
                    downgrades += 1

                if new_idx != current_idx:
                    new_difficulty = difficulty_order[new_idx]
                    now_ts = datetime.now().isoformat()
                    update_batch.append((new_difficulty, now_ts, qid))
                    adjusted_count += 1

            # Apply updates in batch
            if update_batch:
                update_query = """
                    UPDATE questions
                    SET difficulty = ?, updated_at = ?
                    WHERE id = ?
                """
                result = self._db.execute_many(update_query, update_batch)
                if not result.success:
                    self._logger.log(
                        "ERROR", MODULE_NAME, "calibrate_difficulties",
                        f"Failed to update difficulties: {result.error}"
                    )
                    return Result(
                        success=False,
                        error=result.error,
                        error_code="CALIBRATION_UPDATE_FAILED"
                    )

            calibration_data = {
                "adjusted_count": adjusted_count,
                "upgrades": upgrades,
                "downgrades": downgrades,
                "total_evaluated": len(rows),
            }

            self._logger.log(
                "INFO", MODULE_NAME, "calibrate_difficulties",
                f"Calibration complete: {adjusted_count} adjusted "
                f"({upgrades} up, {downgrades} down) out of {len(rows)} evaluated"
            )
            return Result(success=True, data=calibration_data)

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "calibrate_difficulties",
                f"Calibration error: {e}",
                {"traceback": traceback.format_exc()}
            )
            return Result(
                success=False,
                error=str(e),
                error_code="CALIBRATION_ERROR"
            )

    # -------------------------------------------------------------------
    # I26: Mistake Pattern Analyzer
    # -------------------------------------------------------------------

    def analyze_mistake_patterns(
        self, subtopic_id: int
    ) -> Dict[str, Any]:
        """
        Analyze wrong answers for a subtopic and categorize mistake patterns.

        Categories:
        - "conceptual_gap": consistently wrong on the same subtopic
        - "careless_error": correct concept but picked wrong option (close to correct)
        - "time_pressure": wrong only when time_spent < avg_time/2

        Args:
            subtopic_id: The subtopic to analyze.

        Returns:
            Dict with pattern categories and their counts, percentages, and examples.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "analyze_mistake_patterns",
            f"Entered with subtopic_id={subtopic_id}"
        )
        try:
            # Fetch wrong answers for this subtopic
            query = """
                SELECT
                    ea.id AS answer_id,
                    ea.question_id,
                    ea.user_answer,
                    ea.is_correct,
                    ea.time_spent_sec,
                    ea.confidence_level,
                    q.question_text,
                    q.correct_answer,
                    q.options,
                    q.question_type,
                    q.difficulty,
                    q.times_asked,
                    q.accuracy_rate
                FROM exam_answers ea
                JOIN questions q ON ea.question_id = q.id
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE q.subtopic_id = ?
                  AND es.status = 'completed'
                ORDER BY es.completed_at DESC
            """
            rows = self._db.fetch_all(query, (subtopic_id,))
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "analyze_mistake_patterns",
                    f"No exam data for subtopic {subtopic_id}"
                )
                return {
                    "subtopic_id": subtopic_id,
                    "total_answers": 0,
                    "total_wrong": 0,
                    "patterns": {},
                }

            # Separate wrong and correct answers
            wrong_answers = [r for r in rows if not r["is_correct"]]
            total_answers = len(rows)
            total_wrong = len(wrong_answers)

            if total_wrong == 0:
                self._logger.log(
                    "INFO", MODULE_NAME, "analyze_mistake_patterns",
                    f"No wrong answers for subtopic {subtopic_id}"
                )
                return {
                    "subtopic_id": subtopic_id,
                    "total_answers": total_answers,
                    "total_wrong": 0,
                    "patterns": {},
                }

            # Calculate average time for correct answers
            correct_times = [
                r["time_spent_sec"] for r in rows
                if r["is_correct"] and r["time_spent_sec"]
                and r["time_spent_sec"] > 0
            ]
            avg_correct_time = (
                sum(correct_times) / len(correct_times)
                if correct_times else 30.0
            )

            # Classify each wrong answer
            conceptual_gap = []
            careless_error = []
            time_pressure = []

            for wrong in wrong_answers:
                qid = wrong["question_id"]
                time_spent = wrong["time_spent_sec"] or 0
                user_answer = wrong["user_answer"] or ""
                correct = wrong["correct_answer"] or ""
                q_accuracy = float(wrong["accuracy_rate"] or 50.0)

                classified = False

                # Time pressure: wrong only when rushing
                if time_spent > 0 and time_spent < (avg_correct_time / 2.0):
                    time_pressure.append(qid)
                    classified = True

                # Careless error: user answer is close to correct
                if not classified and user_answer and correct:
                    similarity = self._string_similarity(user_answer, correct)
                    if similarity > 0.5 and q_accuracy > 50.0:
                        careless_error.append(qid)
                        classified = True

                    # Also check if user picked adjacent option for MCQ
                    if not classified and wrong["question_type"] == "mcq":
                        options_str = wrong.get("options", "[]")
                        try:
                            options = json.loads(options_str)
                            if isinstance(options, list):
                                if (correct in options and user_answer in options):
                                    correct_idx = options.index(correct)
                                    user_idx = options.index(user_answer)
                                    if abs(correct_idx - user_idx) == 1:
                                        careless_error.append(qid)
                                        classified = True
                        except (json.JSONDecodeError, ValueError):
                            pass

                # Default: conceptual gap
                if not classified:
                    conceptual_gap.append(qid)

            # Build pattern results
            patterns = {}
            if conceptual_gap:
                pct = (len(conceptual_gap) / total_wrong) * 100
                patterns["conceptual_gap"] = {
                    "count": len(conceptual_gap),
                    "percentage": round(pct, 1),
                    "description": (
                        "Consistently wrong on this subtopic — "
                        "indicates a need for re-learning the core concepts."
                    ),
                    "example_question_ids": conceptual_gap[:5],
                }

            if careless_error:
                pct = (len(careless_error) / total_wrong) * 100
                patterns["careless_error"] = {
                    "count": len(careless_error),
                    "percentage": round(pct, 1),
                    "description": (
                        "Correct concept understood but wrong option selected — "
                        "indicates need for more careful reading."
                    ),
                    "example_question_ids": careless_error[:5],
                }

            if time_pressure:
                pct = (len(time_pressure) / total_wrong) * 100
                patterns["time_pressure"] = {
                    "count": len(time_pressure),
                    "percentage": round(pct, 1),
                    "description": (
                        "Wrong answers correlated with rushing — "
                        "indicates need for more practice to build speed."
                    ),
                    "example_question_ids": time_pressure[:5],
                }

            result = {
                "subtopic_id": subtopic_id,
                "total_answers": total_answers,
                "total_wrong": total_wrong,
                "wrong_rate": round((total_wrong / total_answers) * 100, 1),
                "avg_correct_time_sec": round(avg_correct_time, 1),
                "patterns": patterns,
            }

            self._logger.log(
                "INFO", MODULE_NAME, "analyze_mistake_patterns",
                f"Analyzed {total_wrong} mistakes for subtopic {subtopic_id}: "
                f"conceptual={len(conceptual_gap)}, "
                f"careless={len(careless_error)}, "
                f"time_pressure={len(time_pressure)}"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "analyze_mistake_patterns",
                f"Error analyzing mistakes: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "subtopic_id": subtopic_id,
                "total_answers": 0,
                "total_wrong": 0,
                "patterns": {},
            }

    # -------------------------------------------------------------------
    # I29: Question Difficulty Predictor
    # -------------------------------------------------------------------

    def predict_difficulty(self, question_id: int) -> float:
        """
        Predict difficulty of a question for the current user.

        Based on:
        - User's accuracy on the same subtopic
        - Question complexity (word count, option similarity)
        - Similar question performance

        Args:
            question_id: The question to predict difficulty for.

        Returns:
            Float 0.0-1.0 representing probability of getting it wrong.
            Higher = harder for this user.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "predict_difficulty",
            f"Entered with question_id={question_id}"
        )
        try:
            # Fetch question details
            q_query = """
                SELECT
                    q.id, q.subtopic_id, q.question_type, q.question_text,
                    q.options, q.difficulty, q.accuracy_rate, q.times_asked
                FROM questions q
                WHERE q.id = ?
            """
            question = self._db.fetch_one(q_query, (question_id,))
            if not question:
                self._logger.log(
                    "WARNING", MODULE_NAME, "predict_difficulty",
                    f"Question {question_id} not found"
                )
                return 0.5  # default medium difficulty

            subtopic_id = question["subtopic_id"]

            # Factor 1: User's accuracy on this subtopic (weight: 0.4)
            subtopic_query = """
                SELECT
                    COALESCE(AVG(ea.is_correct), 0.5) AS avg_correct
                FROM exam_answers ea
                JOIN questions q ON ea.question_id = q.id
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE q.subtopic_id = ?
                  AND es.status = 'completed'
            """
            subtopic_row = self._db.fetch_one(subtopic_query, (subtopic_id,))
            user_subtopic_accuracy = float(
                subtopic_row["avg_correct"]
                if subtopic_row and subtopic_row["avg_correct"] is not None
                else 0.5
            )
            # Convert accuracy to difficulty: low accuracy = high difficulty
            subtopic_factor = 1.0 - user_subtopic_accuracy

            # Factor 2: Question complexity (weight: 0.3)
            q_text = question["question_text"] or ""
            word_count = len(q_text.split())
            # Normalize word count: 0-10 words = simple, 50+ = complex
            complexity = min(word_count / 50.0, 1.0)

            # Check option similarity for MCQ (similar options = harder)
            option_similarity = 0.0
            if question["question_type"] == "mcq":
                try:
                    options = json.loads(question["options"] or "[]")
                    if isinstance(options, list) and len(options) >= 2:
                        # Calculate average pairwise similarity
                        similarities = []
                        for i in range(len(options)):
                            for j in range(i + 1, len(options)):
                                sim = self._string_similarity(
                                    str(options[i]), str(options[j])
                                )
                                similarities.append(sim)
                        if similarities:
                            option_similarity = sum(similarities) / len(
                                similarities
                            )
                except (json.JSONDecodeError, TypeError):
                    pass

            complexity_factor = 0.6 * complexity + 0.4 * option_similarity

            # Factor 3: Global accuracy of this question (weight: 0.2)
            global_accuracy = float(question["accuracy_rate"] or 50.0) / 100.0
            global_factor = 1.0 - global_accuracy

            # Factor 4: Intrinsic difficulty label (weight: 0.1)
            difficulty_map = {
                DIFFICULTY_LEVELS.EASY: 0.2,
                DIFFICULTY_LEVELS.MEDIUM: 0.5,
                DIFFICULTY_LEVELS.HARD: 0.8,
            }
            intrinsic = difficulty_map.get(
                question["difficulty"], 0.5
            )

            # Weighted combination
            predicted = (
                0.4 * subtopic_factor
                + 0.3 * complexity_factor
                + 0.2 * global_factor
                + 0.1 * intrinsic
            )
            predicted = max(0.0, min(1.0, predicted))

            self._logger.log(
                "DEBUG", MODULE_NAME, "predict_difficulty",
                f"Question {question_id}: predicted={predicted:.3f} "
                f"(subtopic={subtopic_factor:.2f}, complexity={complexity_factor:.2f}, "
                f"global={global_factor:.2f}, intrinsic={intrinsic:.2f})"
            )
            return round(predicted, 3)

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "predict_difficulty",
                f"Error predicting difficulty: {e}",
                {"traceback": traceback.format_exc()}
            )
            return 0.5

    # -------------------------------------------------------------------
    # I15: Confidence Scoring Analysis
    # -------------------------------------------------------------------

    def get_confidence_analysis(self) -> Dict[str, Any]:
        """
        Analyze relationship between self-reported confidence and actual accuracy.

        Categories:
        - overconfident: high confidence (4-5) + wrong
        - underconfident: low confidence (1-2) + correct
        - calibrated: confidence matches outcome

        Returns:
            Dict with categorized lists and summary statistics.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_confidence_analysis",
            "Entered"
        )
        try:
            query = """
                SELECT
                    ea.question_id,
                    ea.is_correct,
                    ea.confidence_level,
                    q.question_text,
                    q.subtopic_id,
                    st.name AS subtopic_name
                FROM exam_answers ea
                JOIN questions q ON ea.question_id = q.id
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE ea.confidence_level IS NOT NULL
                  AND ea.confidence_level > 0
                  AND es.status = 'completed'
                ORDER BY es.completed_at DESC
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_confidence_analysis",
                    "No confidence data available"
                )
                return {
                    "overconfident": [],
                    "underconfident": [],
                    "calibrated": [],
                    "summary": {
                        "total_entries": 0,
                        "overconfident_count": 0,
                        "underconfident_count": 0,
                        "calibrated_count": 0,
                        "calibration_score": 0.0,
                    }
                }

            overconfident = []
            underconfident = []
            calibrated = []

            for row in rows:
                confidence = int(row["confidence_level"])
                is_correct = bool(row["is_correct"])
                q_text = row["question_text"] or ""
                # Truncate long question text for display
                display_text = (
                    q_text[:100] + "..." if len(q_text) > 100 else q_text
                )

                entry = {
                    "question_id": row["question_id"],
                    "question_text": display_text,
                    "subtopic_name": row["subtopic_name"],
                    "confidence_level": confidence,
                    "is_correct": is_correct,
                }

                if confidence >= 4 and not is_correct:
                    entry["category"] = "overconfident"
                    overconfident.append(entry)
                elif confidence <= 2 and is_correct:
                    entry["category"] = "underconfident"
                    underconfident.append(entry)
                else:
                    entry["category"] = "calibrated"
                    calibrated.append(entry)

            total = len(rows)
            calibrated_count = len(calibrated)
            calibration_score = (
                (calibrated_count / total) * 100 if total > 0 else 0.0
            )

            result = {
                "overconfident": overconfident[:50],  # Limit for display
                "underconfident": underconfident[:50],
                "calibrated": calibrated[:50],
                "summary": {
                    "total_entries": total,
                    "overconfident_count": len(overconfident),
                    "overconfident_pct": round(
                        (len(overconfident) / total) * 100, 1
                    ) if total > 0 else 0.0,
                    "underconfident_count": len(underconfident),
                    "underconfident_pct": round(
                        (len(underconfident) / total) * 100, 1
                    ) if total > 0 else 0.0,
                    "calibrated_count": calibrated_count,
                    "calibrated_pct": round(calibration_score, 1),
                    "calibration_score": round(calibration_score, 1),
                },
            }

            self._logger.log(
                "INFO", MODULE_NAME, "get_confidence_analysis",
                f"Confidence analysis: {total} entries — "
                f"overconfident={len(overconfident)}, "
                f"underconfident={len(underconfident)}, "
                f"calibrated={calibrated_count}"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_confidence_analysis",
                f"Error in confidence analysis: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "overconfident": [],
                "underconfident": [],
                "calibrated": [],
                "summary": {
                    "total_entries": 0,
                    "overconfident_count": 0,
                    "underconfident_count": 0,
                    "calibrated_count": 0,
                    "calibration_score": 0.0,
                },
            }

    # -------------------------------------------------------------------
    # I10: Adaptive Difficulty (Live)
    # -------------------------------------------------------------------

    def get_adaptive_next_difficulty(
        self, session_answers: List[bool]
    ) -> str:
        """
        Determine next question difficulty based on rolling window of answers.

        Rules:
        - If last 3+ answers all correct → prefer harder questions
        - If last 2+ answers all wrong → prefer easier questions
        - Otherwise → maintain medium

        The rolling window considers only the last 5 answers.

        Args:
            session_answers: List of booleans (True=correct, False=wrong)
                           in chronological order.

        Returns:
            Difficulty string: "easy", "medium", or "hard"
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_adaptive_next_difficulty",
            f"Entered with {len(session_answers)} answers"
        )
        try:
            if not session_answers:
                self._logger.log(
                    "DEBUG", MODULE_NAME, "get_adaptive_next_difficulty",
                    "No answers yet, returning medium"
                )
                return DIFFICULTY_LEVELS.MEDIUM

            # Use rolling window of last 5 answers
            window_size = 5
            window = session_answers[-window_size:]

            # Count trailing correct/wrong streak
            trailing_correct = 0
            for answer in reversed(window):
                if answer:
                    trailing_correct += 1
                else:
                    break

            trailing_wrong = 0
            for answer in reversed(window):
                if not answer:
                    trailing_wrong += 1
                else:
                    break

            # Decision logic
            if trailing_correct >= 3:
                result = DIFFICULTY_LEVELS.HARD
            elif trailing_wrong >= 2:
                result = DIFFICULTY_LEVELS.EASY
            else:
                # Check overall window accuracy
                correct_in_window = sum(1 for a in window if a)
                accuracy = correct_in_window / len(window)
                if accuracy >= 0.7:
                    result = DIFFICULTY_LEVELS.HARD
                elif accuracy <= 0.3:
                    result = DIFFICULTY_LEVELS.EASY
                else:
                    result = DIFFICULTY_LEVELS.MEDIUM

            self._logger.log(
                "DEBUG", MODULE_NAME, "get_adaptive_next_difficulty",
                f"Adaptive result: {result} (trailing_correct={trailing_correct}, "
                f"trailing_wrong={trailing_wrong}, window={window})"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_adaptive_next_difficulty",
                f"Error in adaptive difficulty: {e}",
                {"traceback": traceback.format_exc()}
            )
            return DIFFICULTY_LEVELS.MEDIUM

    # -------------------------------------------------------------------
    # Analytics: Overall Statistics
    # -------------------------------------------------------------------

    def get_overall_stats(self) -> Dict[str, Any]:
        """
        Get comprehensive overall statistics for the dashboard.

        Returns:
            Dict with overall score, total sessions, streaks, and trend data.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_overall_stats",
            "Entered"
        )
        try:
            stats = {}

            # Overall average score from exam sessions
            score_query = """
                SELECT
                    COALESCE(AVG(score), 0.0) AS avg_score,
                    COUNT(*) AS total_sessions,
                    COALESCE(SUM(correct_count), 0) AS total_correct,
                    COALESCE(SUM(wrong_count), 0) AS total_wrong,
                    COALESCE(SUM(skipped_count), 0) AS total_skipped
                FROM exam_sessions
                WHERE status = 'completed'
            """
            score_row = self._db.fetch_one(score_query, ())
            if score_row:
                stats["avg_score"] = round(
                    float(score_row["avg_score"] or 0.0), 1
                )
                stats["total_sessions"] = int(
                    score_row["total_sessions"] or 0
                )
                stats["total_correct"] = int(
                    score_row["total_correct"] or 0
                )
                stats["total_wrong"] = int(score_row["total_wrong"] or 0)
                stats["total_skipped"] = int(
                    score_row["total_skipped"] or 0
                )
            else:
                stats.update({
                    "avg_score": 0.0,
                    "total_sessions": 0,
                    "total_correct": 0,
                    "total_wrong": 0,
                    "total_skipped": 0,
                })

            # Recent score trend (last 10 sessions)
            trend_query = """
                SELECT score, completed_at
                FROM exam_sessions
                WHERE status = 'completed' AND score IS NOT NULL
                ORDER BY completed_at DESC
                LIMIT 10
            """
            trend_rows = self._db.fetch_all(trend_query, ())
            stats["score_trend"] = [
                {
                    "score": round(float(r["score"] or 0), 1),
                    "date": r["completed_at"],
                }
                for r in reversed(trend_rows)
            ]

            # Determine trend direction
            if len(stats["score_trend"]) >= 2:
                recent_scores = [s["score"] for s in stats["score_trend"]]
                half = len(recent_scores) // 2
                first_half_avg = (
                    sum(recent_scores[:half]) / half if half > 0 else 0
                )
                second_half_avg = (
                    sum(recent_scores[half:]) / (len(recent_scores) - half)
                    if (len(recent_scores) - half) > 0
                    else 0
                )
                if second_half_avg > first_half_avg + 2:
                    stats["trend_direction"] = "improving"
                elif second_half_avg < first_half_avg - 2:
                    stats["trend_direction"] = "declining"
                else:
                    stats["trend_direction"] = "stable"
            else:
                stats["trend_direction"] = "insufficient_data"

            # Study streak
            streak_query = """
                SELECT date, total_minutes
                FROM study_streaks
                ORDER BY date DESC
                LIMIT 60
            """
            streak_rows = self._db.fetch_all(streak_query, ())
            stats["current_streak"] = self._calculate_streak(streak_rows)
            stats["total_study_minutes"] = sum(
                int(r["total_minutes"] or 0) for r in streak_rows
            )

            # Content statistics
            content_query = """
                SELECT
                    (SELECT COUNT(*) FROM topics) AS topic_count,
                    (SELECT COUNT(*) FROM subtopics) AS subtopic_count,
                    (SELECT COUNT(*) FROM content_blocks) AS content_count,
                    (SELECT COUNT(*) FROM questions WHERE is_archived = 0)
                        AS question_count,
                    (SELECT COUNT(*) FROM library_books) AS book_count,
                    (SELECT COUNT(*) FROM concepts) AS concept_count
            """
            content_row = self._db.fetch_one(content_query, ())
            if content_row:
                stats["topic_count"] = int(
                    content_row["topic_count"] or 0
                )
                stats["subtopic_count"] = int(
                    content_row["subtopic_count"] or 0
                )
                stats["content_count"] = int(
                    content_row["content_count"] or 0
                )
                stats["question_count"] = int(
                    content_row["question_count"] or 0
                )
                stats["book_count"] = int(
                    content_row["book_count"] or 0
                )
                stats["concept_count"] = int(
                    content_row["concept_count"] or 0
                )

            self._logger.log(
                "INFO", MODULE_NAME, "get_overall_stats",
                f"Stats computed: avg_score={stats.get('avg_score')}, "
                f"streak={stats.get('current_streak')}, "
                f"sessions={stats.get('total_sessions')}"
            )
            return stats

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_overall_stats",
                f"Error computing stats: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "avg_score": 0.0,
                "total_sessions": 0,
                "current_streak": 0,
                "trend_direction": "error",
            }

    # -------------------------------------------------------------------
    # Analytics: Per-Topic Breakdown
    # -------------------------------------------------------------------

    def get_topic_performance(self) -> List[Dict[str, Any]]:
        """
        Get performance breakdown per topic.

        Returns:
            List of dicts with topic name, accuracy, attempt count, and mastery.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_topic_performance",
            "Entered"
        )
        try:
            query = """
                SELECT
                    t.id AS topic_id,
                    t.name AS topic_name,
                    t.color_code,
                    COALESCE(AVG(st.mastery_pct), 0.0) AS avg_mastery,
                    COUNT(DISTINCT q.id) AS total_questions,
                    COALESCE(SUM(q.times_asked), 0) AS total_attempts,
                    COALESCE(AVG(
                        CASE WHEN q.times_asked > 0
                        THEN q.accuracy_rate ELSE NULL END
                    ), 0.0) AS avg_accuracy
                FROM topics t
                LEFT JOIN subtopics st ON st.topic_id = t.id
                LEFT JOIN questions q ON q.subtopic_id = st.id
                    AND q.is_archived = 0
                GROUP BY t.id, t.name, t.color_code
                ORDER BY t.sort_order, t.name
            """
            rows = self._db.fetch_all(query, ())
            result = []
            for row in rows:
                result.append({
                    "topic_id": row["topic_id"],
                    "topic_name": row["topic_name"],
                    "color_code": row["color_code"],
                    "avg_mastery": round(
                        float(row["avg_mastery"] or 0.0), 1
                    ),
                    "total_questions": int(row["total_questions"] or 0),
                    "total_attempts": int(row["total_attempts"] or 0),
                    "avg_accuracy": round(
                        float(row["avg_accuracy"] or 0.0), 1
                    ),
                })

            self._logger.log(
                "INFO", MODULE_NAME, "get_topic_performance",
                f"Topic performance computed for {len(result)} topics"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_topic_performance",
                f"Error computing topic performance: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Analytics: Session History
    # -------------------------------------------------------------------

    def get_session_history(
        self,
        mode: Optional[str] = None,
        limit: int = 20
    ) -> List[Dict[str, Any]]:
        """
        Get recent session history with details.

        Args:
            mode: Filter by mode ("exam"/"practice") or None for all.
            limit: Max sessions to return.

        Returns:
            List of session dicts with scores and metadata.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_session_history",
            f"Entered with mode={mode}, limit={limit}"
        )
        try:
            conditions = ["es.status = 'completed'"]
            params: List[Any] = []

            if mode and mode in ("exam", "practice"):
                conditions.append("es.mode = ?")
                params.append(mode)

            where_clause = " AND ".join(conditions)
            params.append(limit)

            query = f"""
                SELECT
                    es.id,
                    es.mode,
                    es.total_questions,
                    es.score,
                    es.correct_count,
                    es.wrong_count,
                    es.skipped_count,
                    es.time_taken_sec,
                    es.difficulty_filter,
                    es.started_at,
                    es.completed_at,
                    es.topic_ids
                FROM exam_sessions es
                WHERE {where_clause}
                ORDER BY es.completed_at DESC
                LIMIT ?
            """
            rows = self._db.fetch_all(query, tuple(params))
            sessions = []
            for row in rows:
                # Resolve topic names
                topic_names = []
                topic_ids_str = row.get("topic_ids", "[]")
                try:
                    topic_ids = json.loads(topic_ids_str)
                    if isinstance(topic_ids, list) and topic_ids:
                        placeholders = ",".join("?" * len(topic_ids))
                        t_query = f"""
                            SELECT name FROM topics
                            WHERE id IN ({placeholders})
                        """
                        t_rows = self._db.fetch_all(
                            t_query, tuple(topic_ids)
                        )
                        topic_names = [r["name"] for r in t_rows]
                except (json.JSONDecodeError, TypeError):
                    pass

                sessions.append({
                    "session_id": row["id"],
                    "mode": row["mode"],
                    "total_questions": row["total_questions"],
                    "score": round(float(row["score"] or 0), 1),
                    "correct_count": int(row["correct_count"] or 0),
                    "wrong_count": int(row["wrong_count"] or 0),
                    "skipped_count": int(row["skipped_count"] or 0),
                    "time_taken_sec": int(row["time_taken_sec"] or 0),
                    "difficulty_filter": row["difficulty_filter"],
                    "started_at": row["started_at"],
                    "completed_at": row["completed_at"],
                    "topic_names": topic_names,
                })

            self._logger.log(
                "INFO", MODULE_NAME, "get_session_history",
                f"Retrieved {len(sessions)} session records"
            )
            return sessions

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_session_history",
                f"Error fetching session history: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Analytics: Daily Study Activity
    # -------------------------------------------------------------------

    def get_daily_activity(self, days: int = 30) -> List[Dict[str, Any]]:
        """
        Get daily study activity for the last N days.

        Args:
            days: Number of days to look back.

        Returns:
            List of dicts with date, minutes, modes, questions answered.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_daily_activity",
            f"Entered with days={days}"
        )
        try:
            cutoff_date = (
                datetime.now() - timedelta(days=days)
            ).strftime("%Y-%m-%d")

            query = """
                SELECT
                    date,
                    total_minutes,
                    modes_used,
                    questions_answered,
                    content_read
                FROM study_streaks
                WHERE date >= ?
                ORDER BY date ASC
            """
            rows = self._db.fetch_all(query, (cutoff_date,))
            activity = []
            for row in rows:
                modes = []
                try:
                    modes = json.loads(row.get("modes_used", "[]"))
                except (json.JSONDecodeError, TypeError):
                    pass

                activity.append({
                    "date": row["date"],
                    "total_minutes": int(row["total_minutes"] or 0),
                    "modes_used": modes,
                    "questions_answered": int(
                        row["questions_answered"] or 0
                    ),
                    "content_read": int(row["content_read"] or 0),
                })

            self._logger.log(
                "INFO", MODULE_NAME, "get_daily_activity",
                f"Retrieved {len(activity)} days of activity data"
            )
            return activity

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_daily_activity",
                f"Error fetching daily activity: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # Analytics: Update Study Streak
    # -------------------------------------------------------------------

    def update_study_streak(
        self,
        minutes: int = 0,
        mode: str = "",
        questions: int = 0,
        content_read: int = 0
    ) -> Result:
        """
        Update today's study streak record.

        Creates the record if it doesn't exist for today.
        Adds to existing totals if it does.

        Args:
            minutes: Minutes to add.
            mode: Mode used (exam/practice/flashcard/learning/reading).
            questions: Questions answered to add.
            content_read: Content blocks read to add.

        Returns:
            Result indicating success.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "update_study_streak",
            f"Entered with minutes={minutes}, mode={mode}, "
            f"questions={questions}, content_read={content_read}"
        )
        try:
            today = datetime.now().strftime("%Y-%m-%d")

            # Check if today's record exists
            existing = self._db.fetch_one(
                "SELECT * FROM study_streaks WHERE date = ?", (today,)
            )

            if existing:
                # Update existing record
                current_modes = []
                try:
                    current_modes = json.loads(
                        existing.get("modes_used", "[]")
                    )
                except (json.JSONDecodeError, TypeError):
                    current_modes = []

                if mode and mode not in current_modes:
                    current_modes.append(mode)

                new_minutes = int(existing["total_minutes"] or 0) + minutes
                new_questions = (
                    int(existing["questions_answered"] or 0) + questions
                )
                new_content = (
                    int(existing["content_read"] or 0) + content_read
                )

                update_query = """
                    UPDATE study_streaks
                    SET total_minutes = ?,
                        modes_used = ?,
                        questions_answered = ?,
                        content_read = ?
                    WHERE date = ?
                """
                result = self._db.execute(
                    update_query,
                    (
                        new_minutes,
                        json.dumps(current_modes),
                        new_questions,
                        new_content,
                        today,
                    ),
                )
            else:
                # Create new record
                modes_list = [mode] if mode else []
                insert_query = """
                    INSERT INTO study_streaks
                        (date, total_minutes, modes_used,
                         questions_answered, content_read)
                    VALUES (?, ?, ?, ?, ?)
                """
                result = self._db.execute(
                    insert_query,
                    (
                        today,
                        minutes,
                        json.dumps(modes_list),
                        questions,
                        content_read,
                    ),
                )

            if result and not result.success:
                self._logger.log(
                    "ERROR", MODULE_NAME, "update_study_streak",
                    f"Failed to update streak: {result.error}"
                )
                return Result(
                    success=False,
                    error=result.error,
                    error_code="STREAK_UPDATE_FAILED",
                )

            self._logger.log(
                "INFO", MODULE_NAME, "update_study_streak",
                f"Streak updated for {today}: +{minutes}min, mode={mode}"
            )
            return Result(success=True)

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "update_study_streak",
                f"Error updating streak: {e}",
                {"traceback": traceback.format_exc()}
            )
            return Result(
                success=False,
                error=str(e),
                error_code="STREAK_ERROR",
            )

    # -------------------------------------------------------------------
    # Analytics: Export Report Data
    # -------------------------------------------------------------------

    def get_report_data(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        topic_ids: Optional[List[int]] = None
    ) -> Dict[str, Any]:
        """
        Compile all analytics data for report export.

        Args:
            date_from: ISO date string for start of range.
            date_to: ISO date string for end of range.
            topic_ids: Optional list of topic IDs to filter.

        Returns:
            Dict containing all report sections.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_report_data",
            f"Entered with date_from={date_from}, date_to={date_to}, "
            f"topic_ids={topic_ids}"
        )
        try:
            report = {
                "generated_at": datetime.now().isoformat(),
                "date_range": {
                    "from": date_from,
                    "to": date_to,
                },
                "overall_stats": self.get_overall_stats(),
                "topic_performance": self.get_topic_performance(),
                "weak_areas": self.get_weak_areas(user_limit=10),
                "heatmap": self.get_knowledge_heatmap(),
                "confidence_analysis": self.get_confidence_analysis(),
                "daily_activity": self.get_daily_activity(days=30),
                "session_history": self.get_session_history(limit=50),
            }

            # Add mistake patterns for weak areas
            weak_patterns = []
            for wa in report["weak_areas"][:5]:
                patterns = self.analyze_mistake_patterns(
                    wa["subtopic_id"]
                )
                weak_patterns.append({
                    "subtopic_id": wa["subtopic_id"],
                    "subtopic_name": wa["subtopic_name"],
                    "patterns": patterns,
                })
            report["mistake_patterns"] = weak_patterns

            self._logger.log(
                "INFO", MODULE_NAME, "get_report_data",
                "Report data compiled successfully"
            )
            return report

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_report_data",
                f"Error compiling report data: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "generated_at": datetime.now().isoformat(),
                "error": str(e),
            }

    # -------------------------------------------------------------------
    # Private Helper Methods
    # -------------------------------------------------------------------

    def _calculate_streak(
        self, streak_rows: List[Dict]
    ) -> int:
        """
        Calculate current consecutive study streak in days.

        Args:
            streak_rows: List of study_streaks records, sorted by date DESC.

        Returns:
            Number of consecutive days studied (including today).
        """
        if not streak_rows:
            return 0

        streak = 0
        today = datetime.now().date()

        for i, row in enumerate(streak_rows):
            try:
                row_date = datetime.strptime(
                    row["date"], "%Y-%m-%d"
                ).date()
            except (ValueError, TypeError):
                break

            expected_date = today - timedelta(days=i)
            if row_date == expected_date:
                minutes = int(row.get("total_minutes", 0) or 0)
                if minutes > 0:
                    streak += 1
                else:
                    break
            else:
                break

        return streak

    def _string_similarity(self, str1: str, str2: str) -> float:
        """
        Calculate simple string similarity ratio.

        Uses character-level comparison (Jaccard-like) for lightweight
        similarity without importing thefuzz.

        Args:
            str1: First string.
            str2: Second string.

        Returns:
            Float 0.0-1.0 where 1.0 is identical.
        """
        if not str1 or not str2:
            return 0.0
        s1 = str1.lower().strip()
        s2 = str2.lower().strip()
        if s1 == s2:
            return 1.0

        # Use word-level Jaccard similarity
        words1 = set(s1.split())
        words2 = set(s2.split())
        if not words1 and not words2:
            return 1.0
        if not words1 or not words2:
            return 0.0

        intersection = words1 & words2
        union = words1 | words2
        return len(intersection) / len(union) if union else 0.0

    def _compute_recency_weight(
        self, timestamp_str: Optional[str]
    ) -> float:
        """
        Compute recency weight for a timestamp.

        Formula: 1 / (days_since + 1)

        Args:
            timestamp_str: ISO timestamp string or None.

        Returns:
            Float weight value.
        """
        if not timestamp_str:
            return 0.01  # Very low weight for missing timestamps

        try:
            ts = datetime.fromisoformat(timestamp_str)
            days = max((datetime.now() - ts).days, 0)
            return 1.0 / (days + 1)
        except (ValueError, TypeError):
            return 0.01


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------

_analyzer_instance: Optional[Analyzer] = None


def init_analyzer(db_manager, logger) -> Analyzer:
    """
    Initialize the module-level Analyzer instance.

    Args:
        db_manager: DBManager instance.
        logger: AppLogger instance.

    Returns:
        Initialized Analyzer instance.
    """
    global _analyzer_instance
    _analyzer_instance = Analyzer(db_manager, logger)
    return _analyzer_instance


def get_analyzer() -> Optional[Analyzer]:
    """
    Get the current module-level Analyzer instance.

    Returns:
        Analyzer instance or None if not initialized.
    """
    return _analyzer_instance


def get_weak_areas(user_limit: int = 10) -> List[Dict]:
    """Module-level convenience: get weak areas."""
    if _analyzer_instance:
        return _analyzer_instance.get_weak_areas(user_limit)
    return []


def get_knowledge_heatmap() -> Dict[str, Dict[str, float]]:
    """Module-level convenience: get knowledge heatmap."""
    if _analyzer_instance:
        return _analyzer_instance.get_knowledge_heatmap()
    return {"topics": [], "grid": {}, "summary": {}}


def calibrate_difficulties() -> Result:
    """Module-level convenience: calibrate difficulties."""
    if _analyzer_instance:
        return _analyzer_instance.calibrate_difficulties()
    return Result(success=False, error="Analyzer not initialized")


def analyze_mistake_patterns(subtopic_id: int) -> Dict[str, Any]:
    """Module-level convenience: analyze mistake patterns."""
    if _analyzer_instance:
        return _analyzer_instance.analyze_mistake_patterns(subtopic_id)
    return {"subtopic_id": subtopic_id, "total_answers": 0, "patterns": {}}


def predict_difficulty(question_id: int) -> float:
    """Module-level convenience: predict difficulty."""
    if _analyzer_instance:
        return _analyzer_instance.predict_difficulty(question_id)
    return 0.5


def get_confidence_analysis() -> Dict[str, Any]:
    """Module-level convenience: get confidence analysis."""
    if _analyzer_instance:
        return _analyzer_instance.get_confidence_analysis()
    return {"overconfident": [], "underconfident": [], "calibrated": []}


def get_adaptive_next_difficulty(session_answers: List[bool]) -> str:
    """Module-level convenience: get adaptive next difficulty."""
    if _analyzer_instance:
        return _analyzer_instance.get_adaptive_next_difficulty(session_answers)
    return DIFFICULTY_LEVELS.MEDIUM