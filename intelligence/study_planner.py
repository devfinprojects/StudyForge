"""
StudyForge — Intelligence: Study Planner Module (M18)

Purpose:
    Generates personalized study plans, schedules review sessions based on
    forgetting curves, tracks learning velocity, estimates completion times,
    and provides session recommendations. Combines weak area analysis,
    spaced repetition data, and learning progress to create optimal
    daily study plans.

Dependencies:
    - M15: analyzer (weak areas, performance data)
    - M20: db_manager (database queries)
    - M03: constants (enums, intervals, settings keys)
    - M32: logger (centralized logging)

Features Implemented:
    - I8:  Study Plan Generator
    - I14: Reading Time Estimator
    - I17: Forgetting Curve Alerts
    - I18: Session Recommender
    - I27: Active Recall Scheduler
    - I30: Learning Velocity Tracker

Layer: Intelligence (Level 5)
"""

import json
import math
import traceback
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, date
from typing import Any, Dict, List, Optional, Tuple

from config.constants import (
    MODULE_NAMES,
    LEITNER_INTERVALS,
    DIFFICULTY_LEVELS,
    DEFAULT_SETTINGS,
    READING_WPM,
)

MODULE_NAME = "study_planner"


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
class StudyPlanItem:
    """Represents one item in a daily study plan."""
    subtopic_id: int
    subtopic_name: str
    topic_name: str
    mode_recommended: str       # practice / flashcard / learning / reading
    duration_min: int
    priority: int               # 1 = highest
    reason: str                 # Why this is recommended
    urgency: str                # critical / high / medium / low
    question_count: Optional[int] = None
    metadata: Dict = field(default_factory=dict)


@dataclass
class StudyPlan:
    """Complete daily study plan."""
    date: str                   # ISO date
    total_duration_min: int
    items: List[StudyPlanItem]
    streak_days: int
    streak_message: str
    generated_at: str


@dataclass
class ForgettingAlert:
    """Alert for content at risk of being forgotten."""
    subtopic_id: int
    subtopic_name: str
    topic_name: str
    retention_pct: float        # Current estimated retention
    days_since_review: int
    stability: float            # Memory stability factor
    urgency: str                # critical / high / medium
    recommended_action: str


@dataclass
class VelocityData:
    """Learning velocity metrics."""
    subtopics_mastered_per_week: float
    accuracy_improvement_rate: float    # pct points per week
    avg_time_to_mastery_days: float
    current_pace: str                   # fast / moderate / slow
    trend: str                          # accelerating / steady / decelerating
    weekly_data: List[Dict]             # Per-week breakdown


# ---------------------------------------------------------------------------
# StudyPlanner class
# ---------------------------------------------------------------------------

class StudyPlanner:
    """
    Generates personalized study plans combining weak area analysis,
    spaced repetition scheduling, forgetting curve modeling, and
    learning velocity tracking to optimize study sessions.
    """

    def __init__(self, db_manager, logger, analyzer=None):
        """
        Initialize the StudyPlanner.

        Args:
            db_manager: Instance of DBManager (M20) for database access.
            logger: Instance of AppLogger (M32) for logging.
            analyzer: Optional Analyzer instance (M15) for weak area data.
        """
        self._db = db_manager
        self._logger = logger
        self._analyzer = analyzer

        # Default study session duration (minutes)
        self._default_session_min = 35

        # Forgetting curve parameters
        self._base_stability = 1.0      # Initial memory stability (days)
        self._retention_threshold = 0.5  # Alert when below this

        self._logger.log(
            "DEBUG", MODULE_NAME, "__init__",
            "StudyPlanner initialized"
        )

    def set_analyzer(self, analyzer):
        """
        Set or update the analyzer reference.

        Args:
            analyzer: Analyzer instance (M15).
        """
        self._analyzer = analyzer

    # -------------------------------------------------------------------
    # I8 / I18: Daily Study Plan Generator
    # -------------------------------------------------------------------

    def generate_daily_plan(
        self, target_duration_min: Optional[int] = None
    ) -> StudyPlan:
        """
        Generate today's personalized study plan.

        Combines:
        - Weak areas (lowest accuracy subtopics)
        - Forgetting curve alerts (overdue reviews)
        - Unread content (learning progress)
        - Spaced repetition due cards
        - Study streak momentum

        Allocates time proportionally based on priority.

        Args:
            target_duration_min: Target study duration. If None, uses
                average of recent sessions or default.

        Returns:
            StudyPlan object with prioritized study items.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "generate_daily_plan",
            f"Entered with target_duration_min={target_duration_min}"
        )
        try:
            # Determine target duration
            if target_duration_min is None:
                target_duration_min = self._estimate_session_duration()

            items: List[StudyPlanItem] = []
            now = datetime.now()
            today_str = now.strftime("%Y-%m-%d")

            # 1. Forgetting curve alerts (highest priority)
            forgetting_alerts = self.get_forgetting_alerts()
            critical_alerts = [
                a for a in forgetting_alerts if a["urgency"] == "critical"
            ]
            high_alerts = [
                a for a in forgetting_alerts if a["urgency"] == "high"
            ]

            for alert in critical_alerts[:3]:
                items.append(StudyPlanItem(
                    subtopic_id=alert["subtopic_id"],
                    subtopic_name=alert["subtopic_name"],
                    topic_name=alert.get("topic_name", ""),
                    mode_recommended="flashcard",
                    duration_min=0,  # Allocated later
                    priority=1,
                    reason=(
                        f"Forgetting risk: {alert['retention_pct']:.0f}% "
                        f"retention ({alert['days_since_review']} days ago)"
                    ),
                    urgency="critical",
                    question_count=10,
                    metadata={"retention_pct": alert["retention_pct"]},
                ))

            for alert in high_alerts[:2]:
                items.append(StudyPlanItem(
                    subtopic_id=alert["subtopic_id"],
                    subtopic_name=alert["subtopic_name"],
                    topic_name=alert.get("topic_name", ""),
                    mode_recommended="flashcard",
                    duration_min=0,
                    priority=2,
                    reason=(
                        f"Review needed: {alert['retention_pct']:.0f}% "
                        f"retention"
                    ),
                    urgency="high",
                    question_count=8,
                    metadata={"retention_pct": alert["retention_pct"]},
                ))

            # 2. Weak areas (high priority)
            weak_areas = self._get_weak_areas_data()
            seen_subtopics = {item.subtopic_id for item in items}

            for wa in weak_areas[:3]:
                sid = wa["subtopic_id"]
                if sid in seen_subtopics:
                    continue
                seen_subtopics.add(sid)

                accuracy = wa.get("weighted_accuracy", 0)
                items.append(StudyPlanItem(
                    subtopic_id=sid,
                    subtopic_name=wa["subtopic_name"],
                    topic_name=wa.get("topic_name", ""),
                    mode_recommended="practice",
                    duration_min=0,
                    priority=2,
                    reason=f"Weak area: {accuracy:.0f}% accuracy",
                    urgency="high" if accuracy < 40 else "medium",
                    question_count=10,
                    metadata={"accuracy": accuracy},
                ))

            # 3. Spaced repetition due cards
            due_cards = self._get_due_review_count()
            if due_cards > 0:
                # Find which subtopics have due cards
                due_subtopics = self._get_due_review_subtopics()
                for ds in due_subtopics[:2]:
                    sid = ds["subtopic_id"]
                    if sid in seen_subtopics:
                        continue
                    seen_subtopics.add(sid)

                    items.append(StudyPlanItem(
                        subtopic_id=sid,
                        subtopic_name=ds["subtopic_name"],
                        topic_name=ds.get("topic_name", ""),
                        mode_recommended="flashcard",
                        duration_min=0,
                        priority=3,
                        reason=f"Spaced repetition: {ds['due_count']} cards due",
                        urgency="medium",
                        question_count=ds["due_count"],
                        metadata={"due_count": ds["due_count"]},
                    ))

            # 4. Unread content (medium priority)
            unread = self._get_unread_subtopics()
            for ur in unread[:2]:
                sid = ur["subtopic_id"]
                if sid in seen_subtopics:
                    continue
                seen_subtopics.add(sid)

                items.append(StudyPlanItem(
                    subtopic_id=sid,
                    subtopic_name=ur["subtopic_name"],
                    topic_name=ur.get("topic_name", ""),
                    mode_recommended="learning",
                    duration_min=0,
                    priority=4,
                    reason=(
                        f"Unread content: {ur['unread_blocks']} blocks "
                        f"({ur['progress_pct']:.0f}% complete)"
                    ),
                    urgency="low",
                    metadata={
                        "unread_blocks": ur["unread_blocks"],
                        "progress_pct": ur["progress_pct"],
                    },
                ))

            # 5. Book reading progress (low priority)
            reading = self._get_in_progress_books()
            for book in reading[:1]:
                items.append(StudyPlanItem(
                    subtopic_id=0,
                    subtopic_name=book["title"],
                    topic_name="Reading",
                    mode_recommended="reading",
                    duration_min=0,
                    priority=5,
                    reason=(
                        f"Continue reading: {book['reading_pct']:.0f}% "
                        f"complete (page {book['current_page']}/{book['total_pages']})"
                    ),
                    urgency="low",
                    metadata={
                        "book_id": book["id"],
                        "current_page": book["current_page"],
                        "reading_pct": book["reading_pct"],
                    },
                ))

            # Allocate time to items
            if items:
                self._allocate_time(items, target_duration_min)

            # Get streak info
            streak_days = self._get_current_streak()
            streak_message = self._get_streak_message(streak_days)

            plan = StudyPlan(
                date=today_str,
                total_duration_min=target_duration_min,
                items=items,
                streak_days=streak_days,
                streak_message=streak_message,
                generated_at=now.isoformat(),
            )

            self._logger.log(
                "INFO", MODULE_NAME, "generate_daily_plan",
                f"Plan generated: {len(items)} items, "
                f"total={target_duration_min}min, "
                f"streak={streak_days} days"
            )

            return plan

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "generate_daily_plan",
                f"Error generating plan: {e}",
                {"traceback": traceback.format_exc()}
            )
            return StudyPlan(
                date=datetime.now().strftime("%Y-%m-%d"),
                total_duration_min=0,
                items=[],
                streak_days=0,
                streak_message="",
                generated_at=datetime.now().isoformat(),
            )

    # -------------------------------------------------------------------
    # I17: Forgetting Curve Alerts
    # -------------------------------------------------------------------

    def get_forgetting_alerts(self) -> List[Dict[str, Any]]:
        """
        Calculate forgetting curve retention for all studied subtopics.

        Uses Ebbinghaus model: retention = e^(-t/S)
        where t = time since last review, S = stability (based on
        review count and performance).

        Returns alerts for subtopics with retention below threshold.

        Returns:
            List of dicts with subtopic info, retention, and urgency.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_forgetting_alerts",
            "Entered"
        )
        try:
            # Get last review data per subtopic
            query = """
                SELECT
                    st.id AS subtopic_id,
                    st.name AS subtopic_name,
                    st.topic_id,
                    t.name AS topic_name,
                    st.mastery_pct,
                    MAX(es.completed_at) AS last_review_at,
                    COUNT(DISTINCT es.id) AS review_count,
                    COALESCE(AVG(ea.is_correct), 0.0) AS avg_accuracy
                FROM subtopics st
                JOIN topics t ON st.topic_id = t.id
                JOIN questions q ON q.subtopic_id = st.id
                JOIN exam_answers ea ON ea.question_id = q.id
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE es.status = 'completed'
                GROUP BY st.id, st.name, st.topic_id, t.name, st.mastery_pct
                HAVING last_review_at IS NOT NULL
                ORDER BY last_review_at ASC
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                self._logger.log(
                    "INFO", MODULE_NAME, "get_forgetting_alerts",
                    "No review data available for forgetting analysis"
                )
                return []

            alerts: List[Dict[str, Any]] = []
            now = datetime.now()

            for row in rows:
                last_review_str = row.get("last_review_at")
                if not last_review_str:
                    continue

                try:
                    last_review = datetime.fromisoformat(last_review_str)
                except (ValueError, TypeError):
                    continue

                days_since = max((now - last_review).days, 0)
                review_count = int(row.get("review_count", 1) or 1)
                avg_accuracy = float(row.get("avg_accuracy", 0.5) or 0.5)

                # Calculate stability
                # More reviews and higher accuracy = higher stability
                stability = self._calculate_stability(
                    review_count, avg_accuracy
                )

                # Calculate retention using Ebbinghaus formula
                if stability > 0:
                    retention = math.exp(-days_since / stability)
                else:
                    retention = 0.0

                retention = max(0.0, min(1.0, retention))

                # Only alert if below threshold
                if retention < self._retention_threshold:
                    # Determine urgency
                    if retention < 0.2:
                        urgency = "critical"
                    elif retention < 0.35:
                        urgency = "high"
                    else:
                        urgency = "medium"

                    recommended_action = self._get_review_recommendation(
                        retention, review_count, avg_accuracy
                    )

                    alerts.append({
                        "subtopic_id": row["subtopic_id"],
                        "subtopic_name": row["subtopic_name"],
                        "topic_id": row["topic_id"],
                        "topic_name": row["topic_name"],
                        "retention_pct": round(retention * 100, 1),
                        "days_since_review": days_since,
                        "stability": round(stability, 2),
                        "review_count": review_count,
                        "avg_accuracy": round(avg_accuracy * 100, 1),
                        "urgency": urgency,
                        "recommended_action": recommended_action,
                    })

            # Sort by retention ascending (most urgent first)
            alerts.sort(key=lambda a: a["retention_pct"])

            self._logger.log(
                "INFO", MODULE_NAME, "get_forgetting_alerts",
                f"Generated {len(alerts)} forgetting alerts "
                f"from {len(rows)} studied subtopics"
            )
            return alerts

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_forgetting_alerts",
                f"Error computing forgetting alerts: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # I27: Active Recall Schedule
    # -------------------------------------------------------------------

    def get_review_schedule(self) -> List[Dict[str, Any]]:
        """
        Generate combined review schedule using Leitner system,
        forgetting curve, and confidence scores.

        Combines:
        - Leitner box due dates (spaced repetition)
        - Forgetting curve urgency
        - Confidence calibration (high confidence + low accuracy = urgent)

        Returns:
            List of dicts with question_id, review_date, and priority.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_review_schedule",
            "Entered"
        )
        try:
            now = datetime.now()
            now_str = now.isoformat()

            # Get questions due for Leitner review
            leitner_query = """
                SELECT
                    q.id AS question_id,
                    q.question_text,
                    q.subtopic_id,
                    q.leitner_box,
                    q.next_review_at,
                    q.accuracy_rate,
                    q.times_asked,
                    st.name AS subtopic_name,
                    t.name AS topic_name
                FROM questions q
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE q.is_archived = 0
                  AND q.times_asked > 0
                  AND (q.next_review_at IS NULL OR q.next_review_at <= ?)
                ORDER BY q.leitner_box ASC, q.accuracy_rate ASC
                LIMIT 100
            """
            leitner_rows = self._db.fetch_all(leitner_query, (now_str,))

            # Get confidence data for prioritization
            confidence_query = """
                SELECT
                    ea.question_id,
                    AVG(ea.confidence_level) AS avg_confidence,
                    AVG(ea.is_correct) AS avg_correct
                FROM exam_answers ea
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE es.status = 'completed'
                  AND ea.confidence_level IS NOT NULL
                  AND ea.confidence_level > 0
                GROUP BY ea.question_id
            """
            confidence_rows = self._db.fetch_all(confidence_query, ())
            confidence_map = {}
            for cr in confidence_rows:
                confidence_map[cr["question_id"]] = {
                    "avg_confidence": float(cr["avg_confidence"] or 3),
                    "avg_correct": float(cr["avg_correct"] or 0.5),
                }

            # Build schedule entries
            schedule: List[Dict[str, Any]] = []
            for row in leitner_rows:
                qid = row["question_id"]
                leitner_box = int(row["leitner_box"] or 1)
                accuracy = float(row["accuracy_rate"] or 0.0)
                q_text = row["question_text"] or ""

                # Calculate priority score (lower = more urgent)
                priority_score = self._calculate_review_priority(
                    leitner_box, accuracy, confidence_map.get(qid)
                )

                # Determine review urgency
                next_review = row.get("next_review_at")
                overdue_days = 0
                if next_review:
                    try:
                        next_dt = datetime.fromisoformat(next_review)
                        overdue_days = max((now - next_dt).days, 0)
                    except (ValueError, TypeError):
                        overdue_days = 0

                schedule.append({
                    "question_id": qid,
                    "question_text": (
                        q_text[:100] + "..."
                        if len(q_text) > 100 else q_text
                    ),
                    "subtopic_id": row["subtopic_id"],
                    "subtopic_name": row["subtopic_name"],
                    "topic_name": row["topic_name"],
                    "leitner_box": leitner_box,
                    "accuracy_rate": round(accuracy, 1),
                    "overdue_days": overdue_days,
                    "priority_score": round(priority_score, 3),
                    "review_date": now.strftime("%Y-%m-%d"),
                    "confidence_data": confidence_map.get(qid),
                })

            # Sort by priority score ascending (most urgent first)
            schedule.sort(key=lambda s: s["priority_score"])

            self._logger.log(
                "INFO", MODULE_NAME, "get_review_schedule",
                f"Review schedule: {len(schedule)} questions due"
            )
            return schedule

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_review_schedule",
                f"Error generating review schedule: {e}",
                {"traceback": traceback.format_exc()}
            )
            return []

    # -------------------------------------------------------------------
    # I30: Learning Velocity Tracker
    # -------------------------------------------------------------------

    def get_learning_velocity(self) -> Dict[str, Any]:
        """
        Measure learning speed and predict completion timelines.

        Tracks:
        - New subtopics mastered per week
        - Accuracy improvement rate
        - Time-to-mastery per subtopic
        - Pace trend (accelerating/steady/decelerating)

        Returns:
            VelocityData dict with metrics and trend analysis.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_learning_velocity",
            "Entered"
        )
        try:
            now = datetime.now()
            weeks_to_analyze = 8

            # Get weekly mastery data
            weekly_data: List[Dict] = []
            for week_offset in range(weeks_to_analyze):
                week_end = now - timedelta(weeks=week_offset)
                week_start = week_end - timedelta(weeks=1)

                # Count subtopics that reached >70% mastery in this week
                mastery_query = """
                    SELECT COUNT(DISTINCT q.subtopic_id) AS mastered_count
                    FROM questions q
                    JOIN exam_answers ea ON ea.question_id = q.id
                    JOIN exam_sessions es ON ea.session_id = es.id
                    WHERE es.status = 'completed'
                      AND es.completed_at >= ?
                      AND es.completed_at < ?
                    GROUP BY q.subtopic_id
                    HAVING AVG(ea.is_correct) >= 0.7
                """
                mastery_rows = self._db.fetch_all(
                    mastery_query,
                    (week_start.isoformat(), week_end.isoformat())
                )
                mastered = len(mastery_rows) if mastery_rows else 0

                # Get average accuracy this week
                accuracy_query = """
                    SELECT COALESCE(AVG(ea.is_correct), 0.0) AS avg_accuracy,
                           COUNT(*) AS total_answers
                    FROM exam_answers ea
                    JOIN exam_sessions es ON ea.session_id = es.id
                    WHERE es.status = 'completed'
                      AND es.completed_at >= ?
                      AND es.completed_at < ?
                """
                acc_row = self._db.fetch_one(
                    accuracy_query,
                    (week_start.isoformat(), week_end.isoformat())
                )
                avg_acc = float(
                    acc_row["avg_accuracy"] if acc_row else 0.0
                ) * 100
                total_answers = int(
                    acc_row["total_answers"] if acc_row else 0
                )

                # Study minutes this week
                study_query = """
                    SELECT COALESCE(SUM(total_minutes), 0) AS total_min
                    FROM study_streaks
                    WHERE date >= ? AND date < ?
                """
                study_row = self._db.fetch_one(
                    study_query,
                    (
                        week_start.strftime("%Y-%m-%d"),
                        week_end.strftime("%Y-%m-%d"),
                    )
                )
                study_min = int(
                    study_row["total_min"] if study_row else 0
                )

                weekly_data.append({
                    "week_number": weeks_to_analyze - week_offset,
                    "week_start": week_start.strftime("%Y-%m-%d"),
                    "week_end": week_end.strftime("%Y-%m-%d"),
                    "subtopics_mastered": mastered,
                    "avg_accuracy": round(avg_acc, 1),
                    "total_answers": total_answers,
                    "study_minutes": study_min,
                })

            # Reverse so oldest first
            weekly_data.reverse()

            # Calculate velocity metrics
            recent_weeks = weekly_data[-4:] if len(weekly_data) >= 4 else weekly_data
            older_weeks = weekly_data[:4] if len(weekly_data) >= 4 else []

            # Subtopics mastered per week (recent average)
            recent_mastered = [w["subtopics_mastered"] for w in recent_weeks]
            mastered_per_week = (
                sum(recent_mastered) / len(recent_mastered)
                if recent_mastered else 0.0
            )

            # Accuracy improvement rate
            if len(weekly_data) >= 2:
                valid_weeks = [
                    w for w in weekly_data if w["total_answers"] > 0
                ]
                if len(valid_weeks) >= 2:
                    first_acc = valid_weeks[0]["avg_accuracy"]
                    last_acc = valid_weeks[-1]["avg_accuracy"]
                    n_weeks = len(valid_weeks)
                    accuracy_improvement = (
                        (last_acc - first_acc) / max(n_weeks, 1)
                    )
                else:
                    accuracy_improvement = 0.0
            else:
                accuracy_improvement = 0.0

            # Average time to mastery
            mastery_time = self._calculate_avg_time_to_mastery()

            # Determine pace
            total_recent_answers = sum(
                w["total_answers"] for w in recent_weeks
            )
            total_recent_minutes = sum(
                w["study_minutes"] for w in recent_weeks
            )

            if total_recent_answers > 50:
                pace = "fast"
            elif total_recent_answers > 20:
                pace = "moderate"
            else:
                pace = "slow"

            # Determine trend
            if older_weeks and recent_weeks:
                older_avg = sum(
                    w["total_answers"] for w in older_weeks
                ) / max(len(older_weeks), 1)
                recent_avg = sum(
                    w["total_answers"] for w in recent_weeks
                ) / max(len(recent_weeks), 1)

                if recent_avg > older_avg * 1.2:
                    trend = "accelerating"
                elif recent_avg < older_avg * 0.8:
                    trend = "decelerating"
                else:
                    trend = "steady"
            else:
                trend = "insufficient_data"

            velocity_result = {
                "subtopics_mastered_per_week": round(mastered_per_week, 2),
                "accuracy_improvement_rate": round(accuracy_improvement, 2),
                "avg_time_to_mastery_days": round(mastery_time, 1),
                "current_pace": pace,
                "trend": trend,
                "weekly_data": weekly_data,
                "total_study_minutes_recent": total_recent_minutes,
                "total_answers_recent": total_recent_answers,
            }

            self._logger.log(
                "INFO", MODULE_NAME, "get_learning_velocity",
                f"Velocity: {mastered_per_week:.1f} subtopics/week, "
                f"accuracy rate={accuracy_improvement:+.1f}%/week, "
                f"pace={pace}, trend={trend}"
            )
            return velocity_result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_learning_velocity",
                f"Error computing velocity: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "subtopics_mastered_per_week": 0.0,
                "accuracy_improvement_rate": 0.0,
                "avg_time_to_mastery_days": 0.0,
                "current_pace": "unknown",
                "trend": "error",
                "weekly_data": [],
            }

    # -------------------------------------------------------------------
    # I30: Completion Estimation
    # -------------------------------------------------------------------

    def estimate_completion(self, topic_id: int) -> Dict[str, Any]:
        """
        Predict completion date for a topic based on current learning pace.

        Args:
            topic_id: The topic to estimate completion for.

        Returns:
            Dict with estimated days, date, and confidence level.
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "estimate_completion",
            f"Entered with topic_id={topic_id}"
        )
        try:
            # Get topic subtopics with mastery
            query = """
                SELECT
                    st.id AS subtopic_id,
                    st.name AS subtopic_name,
                    st.mastery_pct,
                    t.name AS topic_name
                FROM subtopics st
                JOIN topics t ON st.topic_id = t.id
                WHERE st.topic_id = ?
                ORDER BY st.sort_order, st.name
            """
            rows = self._db.fetch_all(query, (topic_id,))
            if not rows:
                return {
                    "topic_id": topic_id,
                    "est_days": 0,
                    "est_date": datetime.now().strftime("%Y-%m-%d"),
                    "confidence": "no_data",
                    "message": "No subtopics found for this topic",
                }

            topic_name = rows[0].get("topic_name", "")
            total_subtopics = len(rows)
            mastered = sum(
                1 for r in rows
                if float(r.get("mastery_pct", 0) or 0) >= 70.0
            )
            remaining = total_subtopics - mastered

            if remaining <= 0:
                return {
                    "topic_id": topic_id,
                    "topic_name": topic_name,
                    "est_days": 0,
                    "est_date": datetime.now().strftime("%Y-%m-%d"),
                    "confidence": "high",
                    "message": f"Topic '{topic_name}' is already mastered!",
                    "total_subtopics": total_subtopics,
                    "mastered": mastered,
                    "remaining": 0,
                }

            # Get velocity data
            velocity = self.get_learning_velocity()
            mastered_per_week = velocity.get(
                "subtopics_mastered_per_week", 0
            )

            if mastered_per_week > 0:
                est_weeks = remaining / mastered_per_week
                est_days = int(math.ceil(est_weeks * 7))
                confidence = "medium"
                if len(velocity.get("weekly_data", [])) >= 4:
                    confidence = "high"
            else:
                # Fallback: assume 1 subtopic per week
                est_days = remaining * 7
                confidence = "low"

            est_date = (
                datetime.now() + timedelta(days=est_days)
            ).strftime("%Y-%m-%d")

            result = {
                "topic_id": topic_id,
                "topic_name": topic_name,
                "est_days": est_days,
                "est_date": est_date,
                "confidence": confidence,
                "total_subtopics": total_subtopics,
                "mastered": mastered,
                "remaining": remaining,
                "mastered_per_week": round(mastered_per_week, 2),
                "message": (
                    f"At current pace, you'll complete '{topic_name}' "
                    f"in ~{est_days} days ({est_date})"
                ),
            }

            self._logger.log(
                "INFO", MODULE_NAME, "estimate_completion",
                f"Topic '{topic_name}': {remaining} remaining, "
                f"est {est_days} days (confidence={confidence})"
            )
            return result

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "estimate_completion",
                f"Error estimating completion: {e}",
                {"traceback": traceback.format_exc()}
            )
            return {
                "topic_id": topic_id,
                "est_days": 0,
                "est_date": "",
                "confidence": "error",
                "message": f"Error: {e}",
            }

    # -------------------------------------------------------------------
    # I14: Reading Time Estimator
    # -------------------------------------------------------------------

    def get_reading_time_estimate(self, subtopic_id: int) -> int:
        """
        Estimate remaining reading time for a subtopic in minutes.

        Counts words in unread content blocks and divides by
        average reading speed (READING_WPM constant, default 200).

        Args:
            subtopic_id: The subtopic to estimate.

        Returns:
            Estimated minutes remaining (integer).
        """
        self._logger.log(
            "DEBUG", MODULE_NAME, "get_reading_time_estimate",
            f"Entered with subtopic_id={subtopic_id}"
        )
        try:
            # Get unread content blocks
            query = """
                SELECT cb.content_text
                FROM content_blocks cb
                LEFT JOIN learning_progress lp
                    ON lp.subtopic_id = cb.subtopic_id
                WHERE cb.subtopic_id = ?
                  AND cb.is_understood = 0
                  AND cb.content_type = 'text'
            """
            rows = self._db.fetch_all(query, (subtopic_id,))
            if not rows:
                return 0

            # Count words in unread blocks
            total_words = 0
            for row in rows:
                text = row.get("content_text", "") or ""
                total_words += len(text.split())

            # Calculate reading time
            wpm = READING_WPM if READING_WPM else 200
            minutes = max(1, math.ceil(total_words / wpm))

            self._logger.log(
                "DEBUG", MODULE_NAME, "get_reading_time_estimate",
                f"Subtopic {subtopic_id}: {total_words} words, "
                f"~{minutes} min at {wpm} WPM"
            )
            return minutes

        except Exception as e:
            self._logger.log(
                "ERROR", MODULE_NAME, "get_reading_time_estimate",
                f"Error estimating reading time: {e}",
                {"traceback": traceback.format_exc()}
            )
            return 0

    # -------------------------------------------------------------------
    # Private: Helpers
    # -------------------------------------------------------------------

    def _estimate_session_duration(self) -> int:
        """
        Estimate target session duration from recent study history.

        Returns:
            Minutes for today's session.
        """
        try:
            query = """
                SELECT COALESCE(AVG(total_minutes), 0) AS avg_min
                FROM study_streaks
                WHERE total_minutes > 0
                ORDER BY date DESC
                LIMIT 14
            """
            row = self._db.fetch_one(query, ())
            if row and float(row["avg_min"] or 0) > 0:
                return max(15, int(float(row["avg_min"])))
            return self._default_session_min
        except Exception:
            return self._default_session_min

    def _get_weak_areas_data(self) -> List[Dict]:
        """Get weak areas from analyzer or direct query."""
        if self._analyzer:
            return self._analyzer.get_weak_areas(user_limit=5)

        # Direct query fallback
        try:
            query = """
                SELECT
                    q.subtopic_id,
                    st.name AS subtopic_name,
                    t.name AS topic_name,
                    AVG(q.accuracy_rate) AS weighted_accuracy
                FROM questions q
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE q.is_archived = 0
                  AND q.times_asked >= 3
                GROUP BY q.subtopic_id
                HAVING weighted_accuracy < 60
                ORDER BY weighted_accuracy ASC
                LIMIT 5
            """
            rows = self._db.fetch_all(query, ())
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_due_review_count(self) -> int:
        """Get count of questions due for spaced repetition review."""
        try:
            now_str = datetime.now().isoformat()
            query = """
                SELECT COUNT(*) AS due_count
                FROM questions
                WHERE is_archived = 0
                  AND times_asked > 0
                  AND (next_review_at IS NULL OR next_review_at <= ?)
            """
            row = self._db.fetch_one(query, (now_str,))
            return int(row["due_count"]) if row else 0
        except Exception:
            return 0

    def _get_due_review_subtopics(self) -> List[Dict]:
        """Get subtopics with due review cards."""
        try:
            now_str = datetime.now().isoformat()
            query = """
                SELECT
                    q.subtopic_id,
                    st.name AS subtopic_name,
                    t.name AS topic_name,
                    COUNT(*) AS due_count
                FROM questions q
                JOIN subtopics st ON q.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE q.is_archived = 0
                  AND q.times_asked > 0
                  AND (q.next_review_at IS NULL OR q.next_review_at <= ?)
                GROUP BY q.subtopic_id
                ORDER BY due_count DESC
                LIMIT 5
            """
            rows = self._db.fetch_all(query, (now_str,))
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_unread_subtopics(self) -> List[Dict]:
        """Get subtopics with unread content."""
        try:
            query = """
                SELECT
                    lp.subtopic_id,
                    st.name AS subtopic_name,
                    t.name AS topic_name,
                    lp.total_blocks,
                    lp.read_blocks,
                    lp.progress_pct,
                    (lp.total_blocks - lp.read_blocks) AS unread_blocks
                FROM learning_progress lp
                JOIN subtopics st ON lp.subtopic_id = st.id
                JOIN topics t ON st.topic_id = t.id
                WHERE lp.total_blocks > 0
                  AND lp.progress_pct < 100.0
                ORDER BY lp.progress_pct ASC
                LIMIT 5
            """
            rows = self._db.fetch_all(query, ())
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_in_progress_books(self) -> List[Dict]:
        """Get books currently being read."""
        try:
            query = """
                SELECT id, title, current_page, total_pages,
                       reading_pct, last_read_at
                FROM library_books
                WHERE reading_pct > 0 AND reading_pct < 100
                ORDER BY last_read_at DESC
                LIMIT 3
            """
            rows = self._db.fetch_all(query, ())
            return [dict(r) for r in rows]
        except Exception:
            return []

    def _get_current_streak(self) -> int:
        """Calculate current study streak in consecutive days."""
        try:
            query = """
                SELECT date, total_minutes
                FROM study_streaks
                WHERE total_minutes > 0
                ORDER BY date DESC
                LIMIT 60
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                return 0

            streak = 0
            today = datetime.now().date()
            for i, row in enumerate(rows):
                try:
                    row_date = datetime.strptime(
                        row["date"], "%Y-%m-%d"
                    ).date()
                except (ValueError, TypeError):
                    break
                expected = today - timedelta(days=i)
                if row_date == expected:
                    streak += 1
                else:
                    break
            return streak
        except Exception:
            return 0

    def _get_streak_message(self, streak: int) -> str:
        """Generate motivational streak message."""
        if streak == 0:
            return "Start your streak today! 🎯"
        elif streak == 1:
            return "Day 1! Great start! 🌱"
        elif streak < 7:
            return f"🔥 {streak} day streak! Keep it up!"
        elif streak < 14:
            return f"🔥🔥 {streak} days! You're on fire!"
        elif streak < 30:
            return f"⚡ {streak} day streak! Incredible commitment!"
        elif streak < 60:
            return f"🏆 {streak} days! You're a study champion!"
        elif streak < 100:
            return f"💎 {streak} days! Legendary dedication!"
        else:
            return f"👑 {streak} days! Unstoppable! You're a master!"

    def _calculate_stability(
        self, review_count: int, avg_accuracy: float
    ) -> float:
        """
        Calculate memory stability factor for forgetting curve.

        Higher review count and accuracy = higher stability = slower forgetting.

        Args:
            review_count: Number of review sessions.
            avg_accuracy: Average accuracy (0.0-1.0).

        Returns:
            Stability value in days.
        """
        # Base stability increases with each review
        # S = base * (1 + review_factor) * accuracy_factor
        base = self._base_stability
        review_factor = math.log(review_count + 1) * 2.0
        accuracy_factor = 0.5 + (avg_accuracy * 1.5)

        stability = base * (1 + review_factor) * accuracy_factor
        return max(0.5, stability)

    def _calculate_review_priority(
        self,
        leitner_box: int,
        accuracy: float,
        confidence_data: Optional[Dict]
    ) -> float:
        """
        Calculate review priority score (lower = more urgent).

        Args:
            leitner_box: Current Leitner box (1-5).
            accuracy: Question accuracy rate.
            confidence_data: Optional confidence info.

        Returns:
            Priority score (float, lower = more urgent).
        """
        # Base priority from Leitner box (lower box = more urgent)
        box_priority = leitner_box / 5.0

        # Accuracy factor (lower accuracy = more urgent)
        acc_factor = accuracy / 100.0

        # Confidence calibration adjustment
        conf_adjustment = 0.0
        if confidence_data:
            avg_conf = confidence_data.get("avg_confidence", 3)
            avg_correct = confidence_data.get("avg_correct", 0.5)

            # High confidence + low accuracy = overconfident = URGENT
            if avg_conf >= 4 and avg_correct < 0.5:
                conf_adjustment = -0.3
            # Low confidence + high accuracy = underconfident = less urgent
            elif avg_conf <= 2 and avg_correct > 0.7:
                conf_adjustment = 0.2

        priority = (
            0.4 * box_priority
            + 0.4 * acc_factor
            + 0.2 * (1.0 + conf_adjustment)
        )
        return max(0.0, min(1.0, priority))

    def _get_review_recommendation(
        self,
        retention: float,
        review_count: int,
        avg_accuracy: float
    ) -> str:
        """
        Generate review action recommendation based on forgetting state.

        Args:
            retention: Current retention percentage (0.0-1.0).
            review_count: Number of previous reviews.
            avg_accuracy: Average accuracy.

        Returns:
            Recommendation string.
        """
        if retention < 0.2:
            if avg_accuracy < 0.4:
                return (
                    "Re-learn this topic from scratch. "
                    "Start with Learning Mode, then Practice."
                )
            return (
                "Urgent review needed. Do a focused Flashcard session "
                "with at least 15 cards."
            )
        elif retention < 0.35:
            return (
                "Review with Practice Mode (10-15 questions). "
                "Focus on understanding, not speed."
            )
        else:
            return (
                "Quick review with Flashcards (8-10 cards) to "
                "maintain retention."
            )

    def _allocate_time(
        self, items: List[StudyPlanItem], total_min: int
    ) -> None:
        """
        Allocate study time across plan items based on priority.

        Higher priority items get proportionally more time.
        Minimum 5 minutes per item.

        Args:
            items: List of StudyPlanItems (modified in-place).
            total_min: Total minutes to distribute.
        """
        if not items:
            return

        # Calculate priority weights (inverse priority = higher weight)
        max_priority = max(item.priority for item in items)
        weights = []
        for item in items:
            weight = (max_priority + 1 - item.priority)
            # Boost critical items
            if item.urgency == "critical":
                weight *= 2.0
            elif item.urgency == "high":
                weight *= 1.5
            weights.append(weight)

        total_weight = sum(weights)
        if total_weight <= 0:
            # Equal distribution
            per_item = max(5, total_min // len(items))
            for item in items:
                item.duration_min = per_item
            return

        # Distribute proportionally
        for i, item in enumerate(items):
            proportion = weights[i] / total_weight
            allocated = max(5, int(total_min * proportion))
            item.duration_min = allocated

        # Adjust to match total (trim or pad last item)
        current_total = sum(item.duration_min for item in items)
        diff = total_min - current_total
        if diff != 0 and items:
            items[-1].duration_min = max(
                5, items[-1].duration_min + diff
            )

    def _calculate_avg_time_to_mastery(self) -> float:
        """
        Calculate average time (days) from first attempt to mastery
        across all subtopics.

        Returns:
            Average days to mastery, or 0 if insufficient data.
        """
        try:
            query = """
                SELECT
                    q.subtopic_id,
                    MIN(es.completed_at) AS first_attempt,
                    MAX(es.completed_at) AS last_attempt,
                    AVG(q.accuracy_rate) AS current_accuracy
                FROM questions q
                JOIN exam_answers ea ON ea.question_id = q.id
                JOIN exam_sessions es ON ea.session_id = es.id
                WHERE es.status = 'completed'
                  AND q.is_archived = 0
                GROUP BY q.subtopic_id
                HAVING current_accuracy >= 70
            """
            rows = self._db.fetch_all(query, ())
            if not rows:
                return 0.0

            total_days = 0.0
            count = 0
            for row in rows:
                first = row.get("first_attempt")
                last = row.get("last_attempt")
                if first and last:
                    try:
                        first_dt = datetime.fromisoformat(first)
                        last_dt = datetime.fromisoformat(last)
                        days = max((last_dt - first_dt).days, 1)
                        total_days += days
                        count += 1
                    except (ValueError, TypeError):
                        continue

            return total_days / count if count > 0 else 0.0

        except Exception:
            return 0.0


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------

_planner_instance: Optional[StudyPlanner] = None


def init_study_planner(
    db_manager, logger, analyzer=None
) -> StudyPlanner:
    """
    Initialize the module-level StudyPlanner instance.

    Args:
        db_manager: DBManager instance.
        logger: AppLogger instance.
        analyzer: Optional Analyzer instance (M15).

    Returns:
        Initialized StudyPlanner instance.
    """
    global _planner_instance
    _planner_instance = StudyPlanner(db_manager, logger, analyzer)
    return _planner_instance


def get_study_planner() -> Optional[StudyPlanner]:
    """
    Get the current module-level StudyPlanner instance.

    Returns:
        StudyPlanner instance or None if not initialized.
    """
    return _planner_instance


def generate_daily_plan(
    target_duration_min: Optional[int] = None
) -> StudyPlan:
    """Module-level convenience: generate daily plan."""
    if _planner_instance:
        return _planner_instance.generate_daily_plan(target_duration_min)
    return StudyPlan(
        date=datetime.now().strftime("%Y-%m-%d"),
        total_duration_min=0,
        items=[],
        streak_days=0,
        streak_message="",
        generated_at=datetime.now().isoformat(),
    )


def get_forgetting_alerts() -> List[Dict[str, Any]]:
    """Module-level convenience: get forgetting curve alerts."""
    if _planner_instance:
        return _planner_instance.get_forgetting_alerts()
    return []


def get_review_schedule() -> List[Dict[str, Any]]:
    """Module-level convenience: get review schedule."""
    if _planner_instance:
        return _planner_instance.get_review_schedule()
    return []


def get_learning_velocity() -> Dict[str, Any]:
    """Module-level convenience: get learning velocity."""
    if _planner_instance:
        return _planner_instance.get_learning_velocity()
    return {}


def estimate_completion(topic_id: int) -> Dict[str, Any]:
    """Module-level convenience: estimate completion."""
    if _planner_instance:
        return _planner_instance.estimate_completion(topic_id)
    return {"est_days": 0, "est_date": "", "confidence": "not_initialized"}


def get_reading_time_estimate(subtopic_id: int) -> int:
    """Module-level convenience: get reading time estimate."""
    if _planner_instance:
        return _planner_instance.get_reading_time_estimate(subtopic_id)
    return 0