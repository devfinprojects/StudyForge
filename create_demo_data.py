#!/usr/bin/env python3
"""
StudyForge - Demo Data Creator

Purpose: Populate the database with sample data for testing the dashboard
and other UI components. This script can be run standalone to create
demo data for development and testing purposes.

Usage: python create_demo_data.py
"""

import os
import sys
import sqlite3
from datetime import datetime, timedelta
import random

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

def create_demo_data():
    """Create sample data for testing the dashboard and UI components."""

    db_path = os.path.join(PROJECT_ROOT, "data_store", "studyforge.db")

    if not os.path.exists(db_path):
        print("Error: Database not found. Please run main.py first to initialize the database.")
        return False

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        print("Creating demo data...")

        # 1. Create some topics
        topics = [
            ("Mathematics", "Mathematical concepts and problem solving"),
            ("Science", "Scientific principles and experiments"),
            ("History", "Historical events and figures"),
            ("Literature", "Literary works and analysis"),
            ("Programming", "Software development and coding")
        ]

        for name, description in topics:
            cursor.execute("""
                INSERT OR IGNORE INTO topics (name, description, created_at, updated_at)
                VALUES (?, ?, ?, ?)
            """, (name, description, datetime.now(), datetime.now()))

        conn.commit()
        print("✓ Created topics")

        # 2. Create subtopics for each topic
        subtopics_data = [
            # Mathematics
            ("Algebra", "Algebraic expressions and equations", 1),
            ("Geometry", "Geometric shapes and theorems", 1),
            ("Calculus", "Differential and integral calculus", 1),
            ("Statistics", "Data analysis and probability", 1),

            # Science
            ("Biology", "Living organisms and life processes", 2),
            ("Chemistry", "Chemical reactions and compounds", 2),
            ("Physics", "Physical laws and phenomena", 2),
            ("Astronomy", "Celestial objects and space", 2),

            # History
            ("Ancient History", "Early civilizations", 3),
            ("Medieval History", "Middle ages period", 3),
            ("Modern History", "Contemporary historical events", 3),

            # Literature
            ("Poetry", "Poetic forms and analysis", 4),
            ("Fiction", "Novels and short stories", 4),
            ("Drama", "Plays and theatrical works", 4),

            # Programming
            ("Python", "Python programming language", 5),
            ("JavaScript", "JavaScript and web development", 5),
            ("Algorithms", "Data structures and algorithms", 5),
            ("Databases", "Database design and SQL", 5)
        ]

        for name, description, topic_id in subtopics_data:
            cursor.execute("""
                INSERT OR IGNORE INTO subtopics (name, description, topic_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
            """, (name, description, topic_id, datetime.now(), datetime.now()))

        conn.commit()
        print("✓ Created subtopics")

        # 3. Create content blocks
        content_samples = [
            "Introduction to algebraic expressions and variables",
            "Solving linear equations step by step",
            "Understanding geometric shapes and their properties",
            "Basic calculus concepts: derivatives and integrals",
            "Introduction to statistical analysis and data interpretation",
            "Cell structure and function in biology",
            "Chemical bonding and molecular structures",
            "Newton's laws of motion in physics",
            "The solar system and celestial mechanics",
            "Ancient Egyptian civilization and pyramids",
            "The Renaissance period in European history",
            "World War II key events and figures",
            "Shakespearean sonnets and their themes",
            "Modern poetry techniques and forms",
            "Introduction to Python programming syntax",
            "JavaScript fundamentals for web development",
            "Sorting algorithms and their efficiency",
            "SQL queries and database management"
        ]

        # Get all subtopic IDs
        cursor.execute("SELECT id FROM subtopics")
        subtopic_ids = [row[0] for row in cursor.fetchall()]

        for i, content_text in enumerate(content_samples):
            subtopic_id = subtopic_ids[i % len(subtopic_ids)]
            content_hash = str(hash(content_text))  # Simple hash for demo
            cursor.execute("""
                INSERT INTO content_blocks (
                    subtopic_id, content_text, content_type,
                    created_at, is_understood, content_hash
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (
                subtopic_id, content_text, "text",
                datetime.now(), random.choice([0, 1]), content_hash
            ))

        conn.commit()
        print("✓ Created content blocks")

        # 4. Create questions
        question_samples = [
            ("What is the value of x in the equation 2x + 5 = 15?", "Multiple Choice", "Medium", 1),
            ("Which planet is known as the Red Planet?", "Multiple Choice", "Easy", 2),
            ("Who wrote 'Romeo and Juliet'?", "Multiple Choice", "Easy", 4),
            ("What does HTML stand for?", "Fill in the Blank", "Easy", 5),
            ("True or False: Python is a compiled language.", "True/False", "Medium", 5),
            ("Solve: What is the derivative of x^2?", "Short Answer", "Hard", 1),
            ("List the three states of matter.", "Short Answer", "Easy", 2),
            ("What year did World War II end?", "Fill in the Blank", "Medium", 3),
            ("Match the following programming languages with their paradigms.", "Match", "Medium", 5),
            ("Explain the concept of photosynthesis.", "Short Answer", "Hard", 2)
        ]

        for question_text, question_type, difficulty, subtopic_id in question_samples:
            question_hash = str(hash(question_text))  # Simple hash for demo
            cursor.execute("""
                INSERT INTO questions (
                    subtopic_id, question_text, question_type, difficulty,
                    correct_answer, explanation, created_at, updated_at,
                    times_asked, times_correct, accuracy_rate, question_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                subtopic_id, question_text, question_type, difficulty,
                "Sample answer", "Sample explanation",
                datetime.now(), datetime.now(),
                random.randint(5, 50), random.randint(0, 50),
                round(random.uniform(0, 100), 1), question_hash
            ))

        conn.commit()
        print("✓ Created questions")

        # 5. Create exam sessions (for dashboard analytics)
        modes = ["exam", "practice", "flashcard"]

        for i in range(20):
            mode = random.choice(modes)
            total_questions = random.randint(5, 20)
            correct_count = random.randint(0, total_questions)
            score = round((correct_count / total_questions) * 100, 1)

            start_time = datetime.now() - timedelta(days=random.randint(1, 30))
            end_time = start_time + timedelta(minutes=random.randint(10, 60))

            cursor.execute("""
                INSERT INTO exam_sessions (
                    mode, total_questions, correct_count, score,
                    started_at, completed_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                mode, total_questions, correct_count, score,
                start_time, end_time, "completed"
            ))

        conn.commit()
        print("✓ Created exam sessions")

        # 6. Create study streaks
        today = datetime.now().date()

        for i in range(30):
            date = today - timedelta(days=i)
            total_minutes = random.randint(10, 120)
            modes_used = random.choice(['["exam"]', '["practice"]', '["flashcard"]', '["exam", "practice"]'])
            questions_answered = random.randint(5, 50)
            content_read = random.randint(1, 10)

            cursor.execute("""
                INSERT OR REPLACE INTO study_streaks (
                    date, total_minutes, modes_used, questions_answered, content_read
                ) VALUES (?, ?, ?, ?, ?)
            """, (date, total_minutes, modes_used, questions_answered, content_read))

        conn.commit()
        print("✓ Created study streaks")

        # 7. Create import history
        import_files = [
            ("sample_math.pdf", "pdf", 50, 50, "completed"),
            ("science_notes.docx", "docx", 30, 30, "completed"),
            ("history_chapter.txt", "txt", 25, 25, "completed"),
            ("literature_analysis.pdf", "pdf", 40, 40, "completed"),
            ("programming_guide.docx", "docx", 60, 60, "completed")
        ]

        for file_name, file_type, pages_processed, total_pages, status in import_files:
            file_path = f"/sample/files/{file_name}"  # Demo file path
            file_hash = str(hash(file_name))  # Demo hash
            file_size_mb = round(random.uniform(1.0, 10.0), 2)  # Random file size
            questions_generated = random.randint(0, 20)  # Random questions generated

            cursor.execute("""
                INSERT INTO import_history (
                    file_name, file_path, file_type, file_hash, file_size_mb,
                    total_pages, pages_processed, status, content_blocks_created,
                    questions_generated, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                file_name, file_path, file_type, file_hash, file_size_mb,
                total_pages, pages_processed, status, random.randint(10, 100),
                questions_generated, datetime.now() - timedelta(hours=random.randint(1, 24)),
                datetime.now()
            ))

        conn.commit()
        print("✓ Created import history")

        # 8. Update some subtopic mastery levels
        cursor.execute("SELECT id FROM subtopics")
        subtopic_ids = [row[0] for row in cursor.fetchall()]

        for subtopic_id in subtopic_ids:
            mastery_pct = random.randint(20, 90)
            cursor.execute("""
                UPDATE subtopics
                SET mastery_pct = ?
                WHERE id = ?
            """, (mastery_pct, subtopic_id))

        conn.commit()
        print("✓ Updated subtopic mastery levels")

        conn.close()

        print("\n🎉 Demo data creation completed successfully!")
        print("\nSample data includes:")
        print("- 5 topics with 18 subtopics")
        print("- 18 content blocks")
        print("- 10 questions")
        print("- 20 exam sessions")
        print("- 30 days of study streaks")
        print("- 5 import history entries")

        return True

    except Exception as e:
        print(f"Error creating demo data: {e}")
        if 'conn' in locals():
            conn.close()
        return False

if __name__ == "__main__":
    success = create_demo_data()
    if success:
        print("\nYou can now run 'python main.py' to see the dashboard with demo data!")
    else:
        print("\nFailed to create demo data. Please check the database connection.")
        sys.exit(1)