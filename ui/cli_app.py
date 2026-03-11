"""
StudyForge - CLI Application Interface (M27)

Purpose: Full-featured command-line interface using Typer for command routing
         and Rich for beautiful terminal output.  Provides interactive menus,
         study mode sessions, import, settings management, diagnostics, and
         all tool commands as an alternative to the GUI.

Dependencies: M02 (settings_manager), M04-M11 (engines), M03 (constants)
Layer: Presentation (Level 7)
"""

import sys
import os
import time
import json
import traceback
from typing import Optional, List, Dict, Any, Callable
from datetime import datetime
from pathlib import Path

try:
    import typer
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
    from rich.prompt import Prompt, IntPrompt, Confirm
    from rich.text import Text
    from rich.columns import Columns
    from rich.tree import Tree
    from rich.layout import Layout
    from rich.markdown import Markdown
    from rich import box
except ImportError as exc:
    # Minimal CLI safety: print a friendly error and exit if dependencies missing
    print("\n  [ERROR] CLI dependencies missing: " + str(exc))
    print("          Please run: pip install -r requirements.txt\n")
    sys.exit(1)

# Module identification
MODULE_NAME = "cli_app"
MODULE_ID = "M27"


# ============================================================================
# CLI App Context holder (populated by main.py before CLI launch)
# ============================================================================

class CLIContext:
    """
    Holds references to all subsystems so CLI commands can access them.
    Populated by main.py before calling run_cli().

    Mirrors the gui_app.AppContext but kept separate so the CLI module
    does not import gui_app.
    """

    def __init__(self):
        self.settings_manager = None      # M02
        self.logger = None                # M32
        self.db_manager = None            # M20
        self.schema = None                # M21
        self.backup_manager = None        # M22
        self.knowledge_manager = None     # M05
        self.question_manager = None      # M06
        self.question_cache = None        # M33
        self.import_engine = None         # M04
        self.learning_engine = None       # M09
        self.book_reader_engine = None    # M10
        self.flashcard_engine = None      # M11
        self.practice_engine = None       # M08
        self.exam_engine = None           # M07
        self.question_generator = None    # M12
        self.ai_question_generator = None # M13
        self.summarizer = None            # M14
        self.analyzer = None              # M15
        self.search_engine = None         # M16
        self.concept_extractor = None     # M17
        self.study_planner = None         # M18
        self.cross_reference_engine = None # M19
        self.diagnostics = None           # M29
        self.debugger = None              # M30
        self.reset_tool = None            # M31
        self.theme_manager = None         # M28


# Global context — set by main.py before CLI runs
_ctx: Optional[CLIContext] = None
_console: Optional[Any] = None


def _get_console():
    """Lazily create and return a Rich Console."""
    global _console
    if _console is None and Console is not None:
        _console = Console()
    return _console


def _log(level: str, func: str, msg: str, details: dict = None):
    """Safe logging through the context's logger."""
    if _ctx and _ctx.logger:
        log_fn = getattr(_ctx.logger, level.lower(), None)
        if log_fn:
            log_fn(MODULE_NAME, func, msg, details)


# ============================================================================
# Typer application
# ============================================================================

app = typer.Typer(
    name="studyforge",
    help="StudyForge — Local Study & Knowledge Management System",
    no_args_is_help=True,
    add_completion=False,
)


# ============================================================================
# Helper utilities
# ============================================================================

def _ensure_ctx(fn_name: str) -> bool:
    """Check that the global context is populated. Print error if not."""
    c = _get_console()
    if _ctx is None:
        if c:
            c.print("[red]Error: CLI context not initialised. "
                    "Run via main.py.[/red]")
        return False
    return True


def _result_ok(result) -> bool:
    """Return True if *result* looks successful."""
    if result is None:
        return False
    return getattr(result, "success", False)


def _result_data(result):
    """Extract .data from a Result-like object."""
    return getattr(result, "data", None) if result else None


def _result_error(result) -> str:
    """Extract .error from a Result-like object."""
    return getattr(result, "error", "Unknown error") if result else "No result"


def _print_header(title: str):
    c = _get_console()
    if c:
        c.print()
        c.print(Panel(f"[bold cyan]{title}[/bold cyan]",
                       box=box.DOUBLE_EDGE, expand=False))
        c.print()


def _print_success(msg: str):
    c = _get_console()
    if c:
        c.print(f"[green]✓[/green] {msg}")


def _print_error(msg: str):
    c = _get_console()
    if c:
        c.print(f"[red]✗[/red] {msg}")


def _print_warning(msg: str):
    c = _get_console()
    if c:
        c.print(f"[yellow]⚠[/yellow] {msg}")


def _print_info(msg: str):
    c = _get_console()
    if c:
        c.print(f"[blue]ℹ[/blue] {msg}")


def _select_topics(allow_all: bool = True) -> List[int]:
    """Interactive multi-select of topics. Returns list of topic IDs."""
    c = _get_console()
    if not (_ctx and _ctx.knowledge_manager):
        return []
    try:
        topics = _ctx.knowledge_manager.get_all_topics()
    except Exception:
        topics = []
    if not topics:
        _print_warning("No topics found. Import content first.")
        return []

    table = Table(title="Available Topics", box=box.SIMPLE)
    table.add_column("#", style="cyan", width=5)
    table.add_column("Topic", style="white")
    table.add_column("ID", style="dim")
    for idx, t in enumerate(topics, 1):
        table.add_row(str(idx), t.get("name", "?"), str(t.get("id", "?")))
    if c:
        c.print(table)

    if allow_all:
        raw = Prompt.ask("Select topic numbers (comma-separated, or 'all')",
                         default="all")
        if raw.strip().lower() == "all":
            return [t["id"] for t in topics]
    else:
        raw = Prompt.ask("Select topic numbers (comma-separated)")

    selected = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part)
            if 1 <= idx <= len(topics):
                selected.append(topics[idx - 1]["id"])
    return selected


def _select_subtopics(topic_ids: List[int],
                      allow_all: bool = True) -> List[int]:
    """Interactive multi-select of subtopics under given topic_ids."""
    c = _get_console()
    if not (_ctx and _ctx.knowledge_manager):
        return []
    subs = []
    for tid in topic_ids:
        try:
            s = _ctx.knowledge_manager.get_subtopics(tid)
            if s:
                subs.extend(s)
        except Exception:
            pass
    if not subs:
        _print_warning("No subtopics found for selected topics.")
        return []

    table = Table(title="Available Subtopics", box=box.SIMPLE)
    table.add_column("#", style="cyan", width=5)
    table.add_column("Subtopic", style="white")
    table.add_column("Topic ID", style="dim")
    for idx, s in enumerate(subs, 1):
        table.add_row(str(idx), s.get("name", "?"),
                      str(s.get("topic_id", "?")))
    if c:
        c.print(table)

    if allow_all:
        raw = Prompt.ask("Select subtopic numbers (comma-separated, or 'all')",
                         default="all")
        if raw.strip().lower() == "all":
            return [s["id"] for s in subs]
    else:
        raw = Prompt.ask("Select subtopic numbers (comma-separated)")

    selected = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            idx = int(part)
            if 1 <= idx <= len(subs):
                selected.append(subs[idx - 1]["id"])
    return selected


# ============================================================================
# Command: run  (interactive mode)
# ============================================================================

@app.command()
def run():
    """Launch interactive CLI mode with a main menu loop."""
    if not _ensure_ctx("run"):
        raise typer.Exit(1)
    _log("INFO", "run", "CLI interactive mode started")

    c = _get_console()

    # Welcome
    _print_header("📚 StudyForge — Interactive CLI")
    _show_welcome_info()

    # Main loop
    while True:
        c.print()
        c.print("[bold]MAIN MENU[/bold]")
        menu_items = [
            ("1", "📊 Dashboard / Stats"),
            ("2", "📥 Import File"),
            ("3", "📚 Knowledge Base (Topics)"),
            ("4", "❓ Question Bank"),
            ("5", "📖 Learning Mode"),
            ("6", "📕 Library / Book Reader"),
            ("7", "🃏 Flashcard Mode"),
            ("8", "🎯 Practice Mode"),
            ("9", "📝 Exam Mode"),
            ("10", "⚙️  Settings"),
            ("11", "🔧 Diagnostics"),
            ("12", "💾 Backup / Restore"),
            ("13", "📤 Export Data"),
            ("0", "❌ Exit"),
        ]
        for num, label in menu_items:
            c.print(f"  [cyan]{num:>2}[/cyan]  {label}")

        choice = Prompt.ask("\nSelect option", default="0")

        dispatch = {
            "1": _interactive_stats,
            "2": _interactive_import,
            "3": _interactive_topics,
            "4": _interactive_question_bank,
            "5": _interactive_learning,
            "6": _interactive_library,
            "7": _interactive_flashcard,
            "8": _interactive_practice,
            "9": _interactive_exam,
            "10": _interactive_settings,
            "11": _interactive_diagnostics,
            "12": _interactive_backup,
            "13": _interactive_export,
            "0": None,
        }
        handler = dispatch.get(choice)
        if choice == "0":
            if Confirm.ask("Exit StudyForge?", default=True):
                _print_info("Goodbye! 📚")
                _log("INFO", "run", "CLI interactive mode exited")
                break
        elif handler:
            try:
                handler()
            except KeyboardInterrupt:
                c.print("\n[yellow]Interrupted.[/yellow]")
            except Exception as exc:
                _print_error(f"Error: {exc}")
                _log("ERROR", "run", str(exc),
                     {"traceback": traceback.format_exc()})
        else:
            _print_warning("Invalid selection.")


def _show_welcome_info():
    """Print streak, alerts, and recommendation on CLI launch."""
    c = _get_console()
    if not c:
        return

    # Study streak
    if _ctx and _ctx.analyzer:
        try:
            heatmap = _ctx.analyzer.get_knowledge_heatmap()
            data = _result_data(heatmap) if _result_ok(heatmap) else (
                heatmap if isinstance(heatmap, dict) else None)
            if data:
                _print_info(f"Topics tracked: {len(data)}")
        except Exception:
            pass

    # Forgetting alerts
    if _ctx and _ctx.study_planner:
        try:
            alerts_r = _ctx.study_planner.get_forgetting_alerts()
            alerts = _result_data(alerts_r) if _result_ok(alerts_r) else (
                alerts_r if isinstance(alerts_r, list) else [])
            if alerts:
                c.print(f"\n[yellow]⚠ {len(alerts)} review alert(s):[/yellow]")
                for a in alerts[:3]:
                    name = a.get("subtopic_name", "Unknown")
                    c.print(f"   → Review: [bold]{name}[/bold]")
        except Exception:
            pass

    # Session recommendation
    if _ctx and _ctx.study_planner:
        try:
            plan_r = _ctx.study_planner.generate_daily_plan()
            plan = _result_data(plan_r) if _result_ok(plan_r) else None
            if plan and hasattr(plan, "items") or isinstance(plan, list):
                items = plan if isinstance(plan, list) else plan.get(
                    "items", []) if isinstance(plan, dict) else []
                if items:
                    c.print("\n[cyan]📋 Today's Recommendation:[/cyan]")
                    for it in items[:3]:
                        if isinstance(it, dict):
                            c.print(f"   • {it.get('mode_recommended', '?')}"
                                    f": {it.get('subtopic_name', '?')}"
                                    f" ({it.get('duration_min', '?')} min)")
        except Exception:
            pass


# ============================================================================
# Command: import
# ============================================================================

@app.command(name="import")
def import_file(
    path: str = typer.Argument(..., help="File path to import"),
):
    """Import a file (PDF/XLSX/XLS/CSV/TXT/MD/JSON) into the knowledge base."""
    if not _ensure_ctx("import_file"):
        raise typer.Exit(1)
    _log("INFO", "import_file", f"CLI import: {path}")
    _do_import(path)


def _do_import(path: str):
    """Shared import logic for command and interactive mode."""
    c = _get_console()
    if not (_ctx and _ctx.import_engine):
        _print_error("Import engine not available.")
        return

    if not os.path.exists(path):
        _print_error(f"File not found: {path}")
        return

    _print_header(f"Importing: {os.path.basename(path)}")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=c,
    ) as progress:
        task = progress.add_task("Importing...", total=100)

        def progress_cb(pct: float, msg: str = ""):
            progress.update(task, completed=int(pct),
                            description=msg or "Processing...")

        try:
            result = _ctx.import_engine.import_file(path,
                                                    progress_callback=progress_cb)
            progress.update(task, completed=100, description="Done")
        except TypeError:
            # import_file may not accept progress_callback
            try:
                result = _ctx.import_engine.import_file(path)
                progress.update(task, completed=100, description="Done")
            except Exception as exc:
                progress.update(task, completed=100, description="Failed")
                _print_error(f"Import failed: {exc}")
                return

    if _result_ok(result):
        data = _result_data(result) or {}
        blocks = data.get("content_blocks_created", "?") if isinstance(
            data, dict) else "?"
        _print_success(f"Import completed. Content blocks: {blocks}")
    else:
        _print_error(f"Import failed: {_result_error(result)}")


def _interactive_import():
    """Interactive import: prompt for file path."""
    path = Prompt.ask("Enter file path")
    path = path.strip().strip('"').strip("'")
    _do_import(path)


# ============================================================================
# Command: topics
# ============================================================================

@app.command()
def topics():
    """List all topics and subtopics in the knowledge base."""
    if not _ensure_ctx("topics"):
        raise typer.Exit(1)
    _interactive_topics()


def _interactive_topics():
    """Display topic tree and offer CRUD operations."""
    c = _get_console()
    if not (_ctx and _ctx.knowledge_manager):
        _print_error("Knowledge manager not available.")
        return

    _print_header("📚 Knowledge Base")

    all_topics = _ctx.knowledge_manager.get_all_topics()
    if not all_topics:
        _print_warning("No topics found. Import content first.")
        return

    tree = Tree("📚 [bold]Knowledge Base[/bold]")
    for t in all_topics:
        t_node = tree.add(
            f"📁 [cyan]{t.get('name', '?')}[/cyan] (ID: {t.get('id', '?')})")
        try:
            subs = _ctx.knowledge_manager.get_subtopics(t["id"])
            if subs:
                for s in subs:
                    mastery = s.get("mastery_pct", 0)
                    color = "green" if mastery > 70 else (
                        "yellow" if mastery > 40 else "red")
                    t_node.add(
                        f"📄 {s.get('name', '?')} "
                        f"[{color}]({mastery:.0f}% mastery)[/{color}]")
        except Exception:
            t_node.add("[dim]Could not load subtopics[/dim]")

    c.print(tree)
    c.print()

    # Sub-menu
    c.print("[bold]Actions:[/bold]")
    c.print("  [cyan]1[/cyan]  Create new topic")
    c.print("  [cyan]2[/cyan]  Create new subtopic")
    c.print("  [cyan]3[/cyan]  Search content")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")
    if choice == "1":
        name = Prompt.ask("Topic name")
        desc = Prompt.ask("Description (optional)", default="")
        r = _ctx.knowledge_manager.create_topic(name, desc)
        if _result_ok(r):
            _print_success(f"Topic '{name}' created (ID: {_result_data(r)})")
        else:
            _print_error(f"Failed: {_result_error(r)}")
    elif choice == "2":
        tid = IntPrompt.ask("Parent Topic ID")
        name = Prompt.ask("Subtopic name")
        desc = Prompt.ask("Description (optional)", default="")
        r = _ctx.knowledge_manager.create_subtopic(tid, name, desc)
        if _result_ok(r):
            _print_success(
                f"Subtopic '{name}' created (ID: {_result_data(r)})")
        else:
            _print_error(f"Failed: {_result_error(r)}")
    elif choice == "3":
        query = Prompt.ask("Search query")
        results = _ctx.knowledge_manager.search_content(query)
        if isinstance(results, list) and results:
            table = Table(title="Search Results", box=box.SIMPLE)
            table.add_column("ID", style="cyan", width=6)
            table.add_column("Content Preview", style="white")
            table.add_column("Subtopic", style="dim")
            for r in results[:20]:
                preview = str(r.get("content_text", ""))[:80]
                table.add_row(str(r.get("id", "?")), preview,
                              str(r.get("subtopic_id", "?")))
            c.print(table)
        else:
            _print_warning("No results found.")


# ============================================================================
# Command: practice
# ============================================================================

@app.command()
def practice():
    """Start an interactive practice session."""
    if not _ensure_ctx("practice"):
        raise typer.Exit(1)
    _interactive_practice()


def _interactive_practice():
    """Configure and run a practice session in the terminal."""
    c = _get_console()
    if not (_ctx and _ctx.practice_engine and _ctx.question_manager):
        _print_error("Practice engine not available.")
        return

    _print_header("🎯 Practice Mode")

    # Configuration
    topic_ids = _select_topics()
    if not topic_ids:
        return
    subtopic_ids = _select_subtopics(topic_ids)
    count = IntPrompt.ask("Number of questions", default=10)
    timer_sec = IntPrompt.ask("Seconds per question (0 = no timer)",
                              default=60)
    diff = Prompt.ask("Difficulty (all/easy/medium/hard)", default="all")

    config = {
        "topic_ids": topic_ids,
        "subtopic_ids": subtopic_ids,
        "total_questions": count,
        "time_per_question": timer_sec if timer_sec > 0 else None,
        "difficulty_filter": diff,
        "type_filter": "all",
    }

    r = _ctx.practice_engine.create_practice_session(config)
    if not _result_ok(r):
        _print_error(f"Could not create session: {_result_error(r)}")
        return

    session_id = _result_data(r)
    _print_success(f"Session {session_id} created. Starting...\n")

    _run_question_loop(session_id, "practice", count)


# ============================================================================
# Command: exam
# ============================================================================

@app.command()
def exam():
    """Start an interactive exam session."""
    if not _ensure_ctx("exam"):
        raise typer.Exit(1)
    _interactive_exam()


def _interactive_exam():
    """Configure and run an exam session."""
    c = _get_console()
    if not (_ctx and _ctx.exam_engine and _ctx.question_manager):
        _print_error("Exam engine not available.")
        return

    _print_header("📝 Exam Mode")

    topic_ids = _select_topics()
    if not topic_ids:
        return
    subtopic_ids = _select_subtopics(topic_ids)
    count = IntPrompt.ask("Number of questions", default=20)
    timer_sec = IntPrompt.ask("Seconds per question (0 = no timer)",
                              default=60)
    diff = Prompt.ask("Difficulty (all/easy/medium/hard)", default="all")
    strict = Confirm.ask("Strict mode? (no going back)", default=True)

    config = {
        "topic_ids": topic_ids,
        "subtopic_ids": subtopic_ids,
        "total_questions": count,
        "time_per_question": timer_sec if timer_sec > 0 else None,
        "difficulty_filter": diff,
        "type_filter": "all",
        "strict_mode": strict,
    }

    r = _ctx.exam_engine.create_exam_session(config)
    if not _result_ok(r):
        _print_error(f"Could not create session: {_result_error(r)}")
        return

    session_id = _result_data(r)
    _print_success(f"Exam session {session_id} created. Starting...\n")

    _run_question_loop(session_id, "exam", count)


# ============================================================================
# Shared question loop for practice & exam
# ============================================================================

def _run_question_loop(session_id: int, mode: str, total: int):
    """
    Present questions one at a time, collect answers, show results.

    Args:
        session_id: The session ID from the engine.
        mode:       ``'practice'`` or ``'exam'``.
        total:      Expected question count.
    """
    c = _get_console()
    engine = _ctx.practice_engine if mode == "practice" else _ctx.exam_engine
    answers_collected: List[dict] = []

    for q_num in range(1, total + 1):
        try:
            q = engine.get_next_question(session_id)
        except Exception as exc:
            _print_error(f"Error fetching question: {exc}")
            break

        if q is None:
            _print_info("No more questions.")
            break

        c.print(f"\n[bold]Question {q_num}/{total}[/bold]  "
                f"[dim](ID: {q.get('id', '?')}, "
                f"Difficulty: {q.get('difficulty', '?')})[/dim]")
        c.print(f"  {q.get('question_text', '(no text)')}\n")

        q_type = q.get("question_type", "short_answer")
        options = q.get("options", [])
        if isinstance(options, str):
            try:
                options = json.loads(options)
            except (json.JSONDecodeError, TypeError):
                options = []

        # Display options for MCQ / True-False
        if q_type == "mcq" and options:
            labels = "ABCDEFGH"
            for idx, opt in enumerate(options):
                lbl = labels[idx] if idx < len(labels) else str(idx + 1)
                c.print(f"    [cyan]{lbl})[/cyan] {opt}")
            c.print()
            user_ans = Prompt.ask("Your answer (letter or text)",
                                  default="").strip()
            # Map letter back to option text
            if len(user_ans) == 1 and user_ans.upper() in labels:
                li = labels.index(user_ans.upper())
                if li < len(options):
                    user_ans = options[li]
        elif q_type == "true_false":
            c.print("    [cyan]T)[/cyan] True")
            c.print("    [cyan]F)[/cyan] False\n")
            raw = Prompt.ask("Your answer (T/F)", default="").strip().upper()
            user_ans = "True" if raw.startswith("T") else "False"
        elif q_type == "fill_blank":
            user_ans = Prompt.ask("Fill in the blank", default="").strip()
        else:
            user_ans = Prompt.ask("Your answer", default="").strip()

        start_ts = time.time()

        # Submit
        try:
            sr = engine.submit_answer(
                session_id, q["id"], user_ans,
                time_spent=int(time.time() - start_ts),
                confidence=None,
            )
        except Exception as exc:
            _print_error(f"Submit error: {exc}")
            sr = None

        # Practice → instant feedback
        if mode == "practice" and sr and _result_ok(sr):
            fb = _result_data(sr)
            if isinstance(fb, dict):
                if fb.get("is_correct"):
                    _print_success("Correct! ✓")
                else:
                    _print_error(f"Wrong ✗  Correct answer: "
                                 f"{fb.get('correct_answer', '?')}")
                expl = fb.get("explanation", "")
                if expl:
                    c.print(f"  [dim]{expl}[/dim]")

        answers_collected.append({
            "question_id": q["id"],
            "user_answer": user_ans,
        })

    # Finalise session
    c.print()
    if mode == "exam":
        if Confirm.ask("Submit exam?", default=True):
            try:
                fr = engine.submit_exam(session_id)
                if _result_ok(fr):
                    _print_success("Exam submitted.")
                else:
                    _print_warning(f"Submit issue: {_result_error(fr)}")
            except Exception as exc:
                _print_error(f"Submit error: {exc}")

    # Show results
    _show_session_results(session_id, mode, total)


def _show_session_results(session_id: int, mode: str, total: int):
    """Fetch and display results for the completed session."""
    c = _get_console()
    engine = _ctx.practice_engine if mode == "practice" else _ctx.exam_engine
    try:
        if mode == "practice":
            res = engine.get_practice_result(session_id)
        else:
            res = engine.get_exam_result(session_id)
    except Exception as exc:
        _print_error(f"Could not fetch results: {exc}")
        return

    data = _result_data(res) if _result_ok(res) else (
        res if isinstance(res, dict) else None)
    if not data and hasattr(res, "__dict__"):
        data = vars(res)
    if not isinstance(data, dict):
        _print_info("Session completed.")
        return

    _print_header(f"{'Exam' if mode == 'exam' else 'Practice'} Results")

    score = data.get("score", data.get("score_pct", 0))
    correct = data.get("correct_count", 0)
    wrong = data.get("wrong_count", 0)
    skipped = data.get("skipped_count", 0)
    time_taken = data.get("time_taken_sec", 0)

    table = Table(box=box.ROUNDED, show_header=False)
    table.add_column("Metric", style="bold")
    table.add_column("Value", style="cyan")
    table.add_row("Score", f"{score:.1f}%")
    table.add_row("Correct", str(correct))
    table.add_row("Wrong", str(wrong))
    table.add_row("Skipped", str(skipped))
    if time_taken:
        mins = time_taken // 60
        secs = time_taken % 60
        table.add_row("Time", f"{mins}m {secs}s")
    c.print(table)


# ============================================================================
# Command: flashcard
# ============================================================================

@app.command()
def flashcard():
    """Start an interactive flashcard session."""
    if not _ensure_ctx("flashcard"):
        raise typer.Exit(1)
    _interactive_flashcard()


def _interactive_flashcard():
    """Configure and run a flashcard session."""
    c = _get_console()
    if not (_ctx and _ctx.flashcard_engine):
        _print_error("Flashcard engine not available.")
        return

    _print_header("🃏 Flashcard Mode")

    topic_ids = _select_topics()
    if not topic_ids:
        return
    count = IntPrompt.ask("Number of cards", default=20)
    ordering = Prompt.ask("Ordering (random/smart/spaced)",
                          default="random")

    config = {
        "topic_ids": topic_ids,
        "subtopic_ids": [],
        "total_cards": count,
        "ordering": ordering,
    }

    r = _ctx.flashcard_engine.create_flashcard_session(config)
    if not _result_ok(r):
        _print_error(f"Could not create session: {_result_error(r)}")
        return

    session_id = _result_data(r)
    _print_success(f"Session {session_id} created.\n")

    card_num = 0
    while True:
        card_num += 1
        try:
            card = _ctx.flashcard_engine.get_next_card(session_id)
        except Exception as exc:
            _print_error(f"Error: {exc}")
            break
        if card is None:
            break

        c.print(f"\n[bold]Card {card_num}/{count}[/bold]")
        front = card.get("front", card.get("question_text", "(no text)"))
        c.print(Panel(front, title="FRONT", border_style="cyan"))

        Prompt.ask("[dim]Press Enter to flip[/dim]", default="")

        back = card.get("back", card.get("correct_answer", "(no answer)"))
        expl = card.get("explanation", "")
        back_text = back
        if expl:
            back_text += f"\n\n[dim]{expl}[/dim]"
        c.print(Panel(back_text, title="BACK", border_style="green"))

        rating = Prompt.ask(
            "Rate: [green]K[/green]now / [red]D[/red]on't Know / "
            "[yellow]P[/yellow]artial",
            default="k",
        ).strip().lower()

        rating_map = {"k": "know", "d": "dont_know", "p": "partial"}
        rating_val = rating_map.get(rating[0] if rating else "k", "know")

        try:
            _ctx.flashcard_engine.rate_card(
                session_id, card.get("id", card.get("question_id", 0)),
                rating_val)
        except Exception as exc:
            _print_warning(f"Rating error: {exc}")

    # Summary
    try:
        summary = _ctx.flashcard_engine.get_session_summary(session_id)
        data = _result_data(summary) if _result_ok(summary) else (
            summary if isinstance(summary, dict) else None)
        if data and hasattr(data, "__dict__"):
            data = vars(data)
        if isinstance(data, dict):
            c.print()
            _print_header("Flashcard Results")
            c.print(f"  Know:       [green]{data.get('know_count', 0)}[/green]")
            c.print(f"  Don't Know: [red]{data.get('dont_know_count', 0)}"
                    f"[/red]")
            c.print(f"  Partial:    [yellow]{data.get('partial_count', 0)}"
                    f"[/yellow]")
            c.print(f"  Mastery:    {data.get('mastery_pct', 0):.1f}%")
    except Exception:
        _print_info("Session completed.")


# ============================================================================
# Command: learn
# ============================================================================

@app.command()
def learn():
    """Start an interactive learning session."""
    if not _ensure_ctx("learn"):
        raise typer.Exit(1)
    _interactive_learning()


def _interactive_learning():
    """Sequential reading of content blocks with progress tracking."""
    c = _get_console()
    if not (_ctx and _ctx.learning_engine):
        _print_error("Learning engine not available.")
        return

    _print_header("📖 Learning Mode")

    topic_ids = _select_topics(allow_all=False)
    if not topic_ids:
        return
    subtopic_ids = _select_subtopics(topic_ids, allow_all=False)
    if not subtopic_ids:
        return

    sid = subtopic_ids[0]
    try:
        blocks = _ctx.learning_engine.get_content_sequence(sid)
    except Exception as exc:
        _print_error(f"Error: {exc}")
        return

    if not blocks:
        _print_warning("No content found for this subtopic.")
        return

    _print_info(f"Total blocks: {len(blocks)}")

    for idx, block in enumerate(blocks):
        c.print(f"\n[bold]Block {idx + 1}/{len(blocks)}[/bold]")
        text = block.get("content_text", "(empty)")
        c.print(Panel(text[:2000], border_style="blue"))

        action = Prompt.ask(
            "[green]R[/green]ead / [cyan]U[/cyan]nderstood / "
            "[yellow]N[/yellow]ext / [red]Q[/red]uit",
            default="n"
        ).strip().lower()

        if action.startswith("r"):
            try:
                _ctx.learning_engine.mark_block_read(block["id"])
                _print_success("Marked as read")
            except Exception:
                pass
        elif action.startswith("u"):
            try:
                _ctx.learning_engine.mark_block_understood(block["id"])
                _print_success("Marked as understood")
            except Exception:
                pass
        elif action.startswith("q"):
            break

    _print_info("Learning session ended.")


# ============================================================================
# Command: library
# ============================================================================

@app.command()
def library():
    """List and manage books in the library."""
    if not _ensure_ctx("library"):
        raise typer.Exit(1)
    _interactive_library()


def _interactive_library():
    """Display library and offer management actions."""
    c = _get_console()
    if not (_ctx and _ctx.book_reader_engine):
        _print_error("Book reader engine not available.")
        return

    _print_header("📕 Library")

    try:
        books = _ctx.book_reader_engine.get_library()
    except Exception as exc:
        _print_error(f"Error: {exc}")
        return

    if not books:
        _print_warning("Library is empty. Add a PDF with 'add book'.")
    else:
        table = Table(title="Your Books", box=box.SIMPLE)
        table.add_column("ID", style="cyan", width=5)
        table.add_column("Title", style="white")
        table.add_column("Pages", width=7)
        table.add_column("Progress", width=10)
        table.add_column("Last Read", style="dim", width=12)
        for b in books:
            pct = b.get("reading_pct", 0)
            bar = "█" * int(pct / 10) + "░" * (10 - int(pct / 10))
            table.add_row(
                str(b.get("id", "?")),
                b.get("title", "?")[:40],
                str(b.get("total_pages", "?")),
                f"{bar} {pct:.0f}%",
                str(b.get("last_read_at", "Never"))[:10],
            )
        c.print(table)

    c.print("\n[bold]Actions:[/bold]")
    c.print("  [cyan]1[/cyan]  Add book (PDF)")
    c.print("  [cyan]2[/cyan]  Remove book")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")
    if choice == "1":
        path = Prompt.ask("PDF file path").strip().strip('"').strip("'")
        try:
            r = _ctx.book_reader_engine.add_book(path)
            if _result_ok(r):
                _print_success(f"Book added (ID: {_result_data(r)})")
            else:
                _print_error(f"Failed: {_result_error(r)}")
        except Exception as exc:
            _print_error(str(exc))
    elif choice == "2":
        bid = IntPrompt.ask("Book ID to remove")
        if Confirm.ask(f"Remove book {bid}?", default=False):
            try:
                r = _ctx.book_reader_engine.remove_book(bid)
                if _result_ok(r):
                    _print_success("Book removed.")
                else:
                    _print_error(f"Failed: {_result_error(r)}")
            except Exception as exc:
                _print_error(str(exc))


# ============================================================================
# Command: settings
# ============================================================================

@app.command()
def settings():
    """View and edit application settings."""
    if not _ensure_ctx("settings"):
        raise typer.Exit(1)
    _interactive_settings()


def _interactive_settings():
    """Display settings table and offer editing."""
    c = _get_console()
    if not (_ctx and _ctx.settings_manager):
        _print_error("Settings manager not available.")
        return

    _print_header("⚙️  Settings")

    all_settings = _ctx.settings_manager.load_all_settings()
    if isinstance(all_settings, dict):
        table = Table(title="Current Settings", box=box.SIMPLE)
        table.add_column("Key", style="cyan")
        table.add_column("Value", style="white")
        for k, v in sorted(all_settings.items()):
            display_v = str(v)
            if "key" in k.lower() and "encrypted" in k.lower():
                display_v = "****" if v else "(empty)"
            table.add_row(k, display_v[:50])
        c.print(table)

    c.print("\n[bold]Actions:[/bold]")
    c.print("  [cyan]1[/cyan]  Edit a setting")
    c.print("  [cyan]2[/cyan]  Reset to defaults")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")
    if choice == "1":
        key = Prompt.ask("Setting key")
        current = _ctx.settings_manager.get_setting(key)
        c.print(f"  Current value: [yellow]{current}[/yellow]")
        new_val = Prompt.ask("New value")
        r = _ctx.settings_manager.set_setting(key, new_val)
        if _result_ok(r):
            _print_success(f"'{key}' updated to '{new_val}'")
        else:
            _print_error(f"Failed: {_result_error(r)}")
    elif choice == "2":
        if Confirm.ask("Reset all settings to defaults?", default=False):
            r = _ctx.settings_manager.reset_to_defaults()
            if _result_ok(r):
                _print_success("Settings reset to defaults.")
            else:
                _print_error(f"Failed: {_result_error(r)}")


# ============================================================================
# Command: diagnose
# ============================================================================

@app.command()
def diagnose():
    """Run system diagnostics and display results."""
    if not _ensure_ctx("diagnose"):
        raise typer.Exit(1)
    _interactive_diagnostics()


def _interactive_diagnostics():
    """Run diagnostics and print colour-coded results."""
    c = _get_console()
    if not (_ctx and _ctx.diagnostics):
        _print_error("Diagnostics module not available.")
        return

    _print_header("🔧 System Diagnostics")

    with Progress(
        SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
        console=c,
    ) as progress:
        task = progress.add_task("Running checks...", total=None)
        try:
            result = _ctx.diagnostics.run_full_diagnostic()
        except Exception as exc:
            progress.update(task, description="Failed")
            _print_error(f"Diagnostic error: {exc}")
            return
        progress.update(task, description="Complete")

    checks = _result_data(result) if _result_ok(result) else (
        result if isinstance(result, list) else [])
    if not isinstance(checks, list):
        checks = []

    if not checks:
        _print_info("No diagnostic results returned.")
        return

    pass_ct = sum(1 for ch in checks
                  if (ch.get("status") if isinstance(ch, dict) else
                      getattr(ch, "status", "")) == "pass")
    fail_ct = sum(1 for ch in checks
                  if (ch.get("status") if isinstance(ch, dict) else
                      getattr(ch, "status", "")) == "fail")
    warn_ct = len(checks) - pass_ct - fail_ct

    for ch in checks:
        if isinstance(ch, dict):
            st = ch.get("status", "?")
            nm = ch.get("check_name", "?")
            ms = ch.get("message", "")
        elif hasattr(ch, "status"):
            st = ch.status
            nm = getattr(ch, "check_name", "?")
            ms = getattr(ch, "message", "")
        else:
            continue

        icon = {"pass": "[green]PASS[/green]",
                "fail": "[red]FAIL[/red]",
                "warning": "[yellow]WARN[/yellow]"}.get(st, f"[dim]{st}[/dim]")
        c.print(f"  [{icon}] {nm}: {ms}")

    c.print(f"\n  Total: {len(checks)} checks  |  "
            f"[green]{pass_ct} passed[/green]  |  "
            f"[red]{fail_ct} failed[/red]  |  "
            f"[yellow]{warn_ct} warnings[/yellow]")


# ============================================================================
# Command: debug
# ============================================================================

@app.command()
def debug():
    """Run the debug/test suite."""
    if not _ensure_ctx("debug"):
        raise typer.Exit(1)

    c = _get_console()
    if not (_ctx and _ctx.debugger):
        _print_error("Debugger module not available.")
        raise typer.Exit(1)

    _print_header("🐛 Debug Suite")

    with Progress(
        SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
        console=c,
    ) as progress:
        task = progress.add_task("Running debug suite...", total=None)
        try:
            result = _ctx.debugger.run_debug_suite()
        except Exception as exc:
            progress.update(task, description="Failed")
            _print_error(f"Debug error: {exc}")
            return
        progress.update(task, description="Complete")

    data = _result_data(result) if _result_ok(result) else (
        result if isinstance(result, dict) else None)
    if data and hasattr(data, "__dict__"):
        data = vars(data)
    if isinstance(data, dict):
        c.print(f"  Tests: {data.get('total_tests', '?')}")
        c.print(f"  [green]Passed: {data.get('passed', '?')}[/green]")
        c.print(f"  [red]Failed: {data.get('failed', '?')}[/red]")
        tests = data.get("test_results", [])
        for t in tests:
            if isinstance(t, dict):
                st = t.get("status", "?")
                color = "green" if st == "pass" else "red"
                c.print(f"    [{color}]{st.upper()}[/{color}] "
                        f"{t.get('name', '?')}: {t.get('message', '')}")
    else:
        _print_info("Debug suite completed.")


# ============================================================================
# Command: reset
# ============================================================================

@app.command()
def reset():
    """Reset the system (full or data-only)."""
    if not _ensure_ctx("reset"):
        raise typer.Exit(1)

    c = _get_console()
    if not (_ctx and _ctx.reset_tool):
        _print_error("Reset tool not available.")
        raise typer.Exit(1)

    _print_header("🗑️  System Reset")
    c.print("[red]WARNING: This action is irreversible![/red]\n")
    c.print("  [cyan]1[/cyan]  Full reset (delete ALL data + settings)")
    c.print("  [cyan]2[/cyan]  Data-only reset (keep settings)")
    c.print("  [cyan]0[/cyan]  Cancel")

    choice = Prompt.ask("Select", default="0")

    if choice == "1":
        confirm = Prompt.ask(
            "[red]Type RESET to confirm full reset[/red]")
        r = _ctx.reset_tool.full_reset(confirm)
        if _result_ok(r):
            _print_success("Full reset completed.")
        else:
            _print_error(f"Reset failed: {_result_error(r)}")
    elif choice == "2":
        confirm = Prompt.ask(
            "[red]Type RESET_DATA to confirm data reset[/red]")
        r = _ctx.reset_tool.reset_data_only(confirm)
        if _result_ok(r):
            _print_success("Data reset completed.")
        else:
            _print_error(f"Reset failed: {_result_error(r)}")


# ============================================================================
# Command: backup
# ============================================================================

@app.command()
def backup():
    """Create a manual backup of the database."""
    if not _ensure_ctx("backup"):
        raise typer.Exit(1)
    _interactive_backup()


def _interactive_backup():
    """Backup / restore sub-menu."""
    c = _get_console()
    if not (_ctx and _ctx.backup_manager):
        _print_error("Backup manager not available.")
        return

    _print_header("💾 Backup & Restore")

    # List existing
    try:
        backups = _ctx.backup_manager.list_backups()
    except Exception:
        backups = []

    if backups:
        table = Table(title="Available Backups", box=box.SIMPLE)
        table.add_column("#", style="cyan", width=4)
        table.add_column("File", style="white")
        table.add_column("Date", style="dim")
        table.add_column("Size", style="dim")
        for idx, b in enumerate(backups, 1):
            table.add_row(
                str(idx),
                str(b.get("path", "?")).split(os.sep)[-1],
                str(b.get("date", "?"))[:19],
                f"{b.get('size', 0):.1f} MB"
                if isinstance(b.get("size"), (int, float)) else "?",
            )
        c.print(table)
    else:
        _print_info("No backups found.")

    c.print("\n[bold]Actions:[/bold]")
    c.print("  [cyan]1[/cyan]  Create backup")
    c.print("  [cyan]2[/cyan]  Restore from backup")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")
    if choice == "1":
        label = Prompt.ask("Backup label", default="manual")
        r = _ctx.backup_manager.create_backup(label)
        if _result_ok(r):
            _print_success(f"Backup created: {_result_data(r)}")
        else:
            _print_error(f"Failed: {_result_error(r)}")
    elif choice == "2":
        if not backups:
            _print_warning("No backups to restore.")
            return
        idx = IntPrompt.ask("Backup # to restore")
        if 1 <= idx <= len(backups):
            bpath = backups[idx - 1].get("path", "")
            confirm = Prompt.ask(
                "[red]Type RESTORE to confirm[/red]")
            if confirm == "RESTORE":
                r = _ctx.backup_manager.restore_backup(bpath)
                if _result_ok(r):
                    _print_success("Backup restored.")
                else:
                    _print_error(f"Failed: {_result_error(r)}")
            else:
                _print_warning("Cancelled.")
        else:
            _print_warning("Invalid selection.")


# ============================================================================
# Command: restore
# ============================================================================

@app.command()
def restore(
    path: str = typer.Argument(..., help="Backup file path"),
):
    """Restore the database from a backup file."""
    if not _ensure_ctx("restore"):
        raise typer.Exit(1)

    c = _get_console()
    if not (_ctx and _ctx.backup_manager):
        _print_error("Backup manager not available.")
        raise typer.Exit(1)

    if not os.path.exists(path):
        _print_error(f"Backup file not found: {path}")
        raise typer.Exit(1)

    confirm = Prompt.ask("[red]Type RESTORE to confirm[/red]")
    if confirm != "RESTORE":
        _print_warning("Cancelled.")
        raise typer.Exit(0)

    r = _ctx.backup_manager.restore_backup(path)
    if _result_ok(r):
        _print_success("Backup restored successfully.")
    else:
        _print_error(f"Restore failed: {_result_error(r)}")


# ============================================================================
# Command: export
# ============================================================================

@app.command(name="export")
def export_data(
    fmt: str = typer.Argument("csv", help="Export format: csv/json/xlsx"),
):
    """Export question bank or knowledge base data."""
    if not _ensure_ctx("export_data"):
        raise typer.Exit(1)
    _interactive_export(fmt)


def _interactive_export(fmt: str = None):
    """Interactive export menu."""
    c = _get_console()
    _print_header("📤 Export Data")

    c.print("  [cyan]1[/cyan]  Export Question Bank")
    c.print("  [cyan]2[/cyan]  Export Knowledge Base")
    c.print("  [cyan]3[/cyan]  Export Settings")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")
    if choice == "0":
        return

    if fmt is None:
        fmt = Prompt.ask("Format (csv/json)", default="csv")

    out_dir = Prompt.ask("Output directory", default=".")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if choice == "1":
        _export_questions(fmt, out_dir, timestamp)
    elif choice == "2":
        _export_knowledge(out_dir, timestamp)
    elif choice == "3":
        _export_settings(out_dir, timestamp)


def _export_questions(fmt: str, out_dir: str, timestamp: str):
    """Export question bank to CSV or JSON."""
    c = _get_console()
    if not (_ctx and _ctx.question_manager):
        _print_error("Question manager not available.")
        return

    try:
        questions = _ctx.question_manager.get_questions()
    except Exception as exc:
        _print_error(f"Error: {exc}")
        return

    if not questions:
        _print_warning("No questions to export.")
        return

    os.makedirs(out_dir, exist_ok=True)

    if fmt.lower() == "json":
        fpath = os.path.join(out_dir, f"questions_{timestamp}.json")
        with open(fpath, "w", encoding="utf-8") as f:
            json.dump(questions, f, indent=2, default=str)
    else:
        import csv as csv_mod
        fpath = os.path.join(out_dir, f"questions_{timestamp}.csv")
        if questions:
            keys = list(questions[0].keys())
            with open(fpath, "w", newline="", encoding="utf-8") as f:
                writer = csv_mod.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                writer.writerows(questions)

    _print_success(f"Exported {len(questions)} questions to {fpath}")


def _export_knowledge(out_dir: str, timestamp: str):
    """Export full knowledge hierarchy to JSON."""
    c = _get_console()
    if not (_ctx and _ctx.knowledge_manager):
        _print_error("Knowledge manager not available.")
        return

    try:
        topics_list = _ctx.knowledge_manager.get_all_topics()
        export = []
        for t in topics_list:
            t_data = dict(t)
            subs = _ctx.knowledge_manager.get_subtopics(t["id"])
            t_data["subtopics"] = list(subs) if subs else []
            export.append(t_data)
    except Exception as exc:
        _print_error(f"Error: {exc}")
        return

    os.makedirs(out_dir, exist_ok=True)
    fpath = os.path.join(out_dir, f"knowledge_{timestamp}.json")
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(export, f, indent=2, default=str)
    _print_success(f"Exported knowledge base to {fpath}")


def _export_settings(out_dir: str, timestamp: str):
    """Export settings to JSON."""
    if not (_ctx and _ctx.settings_manager):
        _print_error("Settings manager not available.")
        return

    try:
        json_str = _ctx.settings_manager.export_settings()
    except Exception as exc:
        _print_error(f"Error: {exc}")
        return

    os.makedirs(out_dir, exist_ok=True)
    fpath = os.path.join(out_dir, f"settings_{timestamp}.json")
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(json_str if isinstance(json_str, str) else json.dumps(
            json_str, indent=2, default=str))
    _print_success(f"Settings exported to {fpath}")


# ============================================================================
# Command: stats
# ============================================================================

@app.command()
def stats():
    """Show analytics and study statistics."""
    if not _ensure_ctx("stats"):
        raise typer.Exit(1)
    _interactive_stats()


def _interactive_stats():
    """Render dashboard-style analytics in the terminal."""
    c = _get_console()
    _print_header("📊 Dashboard / Statistics")

    # Weak areas
    if _ctx and _ctx.analyzer:
        try:
            wa_r = _ctx.analyzer.get_weak_areas(5)
            wa = _result_data(wa_r) if _result_ok(wa_r) else (
                wa_r if isinstance(wa_r, list) else [])
            if isinstance(wa, list) and wa:
                c.print("[bold]Weak Areas:[/bold]")
                for item in wa:
                    if isinstance(item, dict):
                        name = item.get("subtopic_name",
                                        item.get("subtopic", "?"))
                        score = item.get("score",
                                         item.get("weighted_accuracy", 0))
                        c.print(f"  [red]•[/red] {name}: {score:.1f}%")
                c.print()
        except Exception:
            pass

    # Knowledge heatmap (text form)
    if _ctx and _ctx.analyzer:
        try:
            hm_r = _ctx.analyzer.get_knowledge_heatmap()
            hm = _result_data(hm_r) if _result_ok(hm_r) else (
                hm_r if isinstance(hm_r, dict) else None)
            if isinstance(hm, dict) and hm:
                c.print("[bold]Knowledge Heatmap:[/bold]")
                for topic_name, subs in hm.items():
                    c.print(f"  [cyan]{topic_name}[/cyan]")
                    if isinstance(subs, dict):
                        for sub_name, pct in subs.items():
                            pct_f = float(pct) if pct else 0
                            color = ("green" if pct_f > 70 else
                                     "yellow" if pct_f > 40 else "red")
                            bar = "█" * int(pct_f / 10) + "░" * (
                                10 - int(pct_f / 10))
                            c.print(f"    [{color}]{bar}[/{color}] "
                                    f"{sub_name} ({pct_f:.0f}%)")
                c.print()
        except Exception:
            pass

    # Learning velocity
    if _ctx and _ctx.study_planner:
        try:
            vel_r = _ctx.study_planner.get_learning_velocity()
            vel = _result_data(vel_r) if _result_ok(vel_r) else (
                vel_r if isinstance(vel_r, dict) else None)
            if vel and hasattr(vel, "__dict__"):
                vel = vars(vel)
            if isinstance(vel, dict):
                rate = vel.get("subtopics_per_week", "?")
                c.print(f"[bold]Learning Velocity:[/bold] "
                        f"{rate} subtopics/week")
        except Exception:
            pass

    # Recent sessions
    if _ctx and _ctx.db_manager:
        try:
            sessions = _ctx.db_manager.fetch_all(
                "SELECT mode, score, started_at FROM exam_sessions "
                "ORDER BY started_at DESC LIMIT 5", ())
            if sessions:
                c.print("\n[bold]Recent Sessions:[/bold]")
                table = Table(box=box.SIMPLE)
                table.add_column("Mode", style="cyan")
                table.add_column("Score", style="white")
                table.add_column("Date", style="dim")
                for s in sessions:
                    sc = s.get("score")
                    sc_str = f"{sc:.1f}%" if sc is not None else "—"
                    table.add_row(
                        str(s.get("mode", "?")),
                        sc_str,
                        str(s.get("started_at", "?"))[:16],
                    )
                c.print(table)
        except Exception:
            pass

    _print_info("Use individual commands for detailed analytics.")


# ============================================================================
# Interactive question bank
# ============================================================================

def _interactive_question_bank():
    """Browse, create, and manage questions."""
    c = _get_console()
    if not (_ctx and _ctx.question_manager):
        _print_error("Question manager not available.")
        return

    _print_header("❓ Question Bank")

    try:
        total = _ctx.question_manager.get_question_count({})
    except Exception:
        total = 0
    _print_info(f"Total questions in bank: {total}")

    c.print("\n[bold]Actions:[/bold]")
    c.print("  [cyan]1[/cyan]  List questions (latest 20)")
    c.print("  [cyan]2[/cyan]  Create question manually")
    c.print("  [cyan]3[/cyan]  Bulk import from CSV/XLSX")
    c.print("  [cyan]0[/cyan]  Back")

    choice = Prompt.ask("Select", default="0")

    if choice == "1":
        try:
            qs = _ctx.question_manager.get_questions(count=20)
        except Exception as exc:
            _print_error(f"Error: {exc}")
            return
        if not qs:
            _print_warning("No questions found.")
            return
        table = Table(title="Questions", box=box.SIMPLE)
        table.add_column("ID", style="cyan", width=5)
        table.add_column("Type", width=10)
        table.add_column("Question", style="white")
        table.add_column("Diff", width=7)
        table.add_column("Acc%", width=6)
        for q in qs:
            table.add_row(
                str(q.get("id", "?")),
                q.get("question_type", "?"),
                str(q.get("question_text", ""))[:50],
                q.get("difficulty", "?"),
                f"{q.get('accuracy_rate', 0):.0f}",
            )
        c.print(table)

    elif choice == "2":
        q_type = Prompt.ask("Type (mcq/true_false/fill_blank/short_answer)",
                            default="mcq")
        q_text = Prompt.ask("Question text")
        options = []
        if q_type == "mcq":
            for lbl in ["A", "B", "C", "D"]:
                opt = Prompt.ask(f"Option {lbl}")
                options.append(opt)
        answer = Prompt.ask("Correct answer")
        explanation = Prompt.ask("Explanation (optional)", default="")
        difficulty = Prompt.ask("Difficulty (easy/medium/hard)",
                                default="medium")
        sub_id = IntPrompt.ask("Subtopic ID", default=1)

        try:
            r = _ctx.question_manager.create_question(
                subtopic_id=sub_id, question_type=q_type,
                question_text=q_text, options=json.dumps(options),
                correct_answer=answer, explanation=explanation,
                hint="", difficulty=difficulty, source_type="manual",
                source_book_id=None, source_page=None,
            )
            if _result_ok(r):
                _print_success(f"Question created (ID: {_result_data(r)})")
            else:
                _print_error(f"Failed: {_result_error(r)}")
        except Exception as exc:
            _print_error(str(exc))

    elif choice == "3":
        path = Prompt.ask("File path (CSV/XLSX)").strip().strip('"')
        fmt = "csv" if path.lower().endswith(".csv") else "xlsx"
        try:
            r = _ctx.question_manager.bulk_import_questions(path, fmt)
            if _result_ok(r):
                data = _result_data(r) or {}
                _print_success(
                    f"Imported: {data.get('imported', '?')}, "
                    f"Skipped: {data.get('skipped_duplicate', 0)}, "
                    f"Errors: {data.get('skipped_invalid', 0)}")
            else:
                _print_error(f"Failed: {_result_error(r)}")
        except Exception as exc:
            _print_error(str(exc))


# ============================================================================
# Public initialisation function (called by main.py)
# ============================================================================

def init_cli(ctx: CLIContext):
    """
    Set the global CLI context.  Must be called before ``run_cli()``.

    Args:
        ctx: A populated CLIContext with all subsystem references.
    """
    global _ctx
    _ctx = ctx
    _log("INFO", "init_cli", "CLI context initialised")


def run_cli():
    """
    Entry point invoked by main.py to start the CLI.

    Launches the Typer application which parses sys.argv and routes
    to the appropriate command.
    """
    _log("INFO", "run_cli", "Starting CLI application")
    if typer is None:
        print("ERROR: typer package not installed. "
              "Run: pip install typer rich")
        sys.exit(1)
    app()


def run_interactive():
    """
    Convenience wrapper that directly enters the interactive menu loop
    (equivalent to ``studyforge run``).
    """
    if not _ensure_ctx("run_interactive"):
        return
    run()


# ============================================================================
# Wizard support for first-run in CLI mode
# ============================================================================

def run_first_run_wizard():
    """
    Interactive first-run setup wizard for the CLI.

    Collects: theme, AI config, study prefs, feature toggles.
    Mirrors the GUI wizard (M26 StartupWizardDialog).
    """
    c = _get_console()
    if not c:
        print("Rich console not available.")
        return

    if not (_ctx and _ctx.settings_manager):
        _print_error("Settings manager not available for wizard.")
        return

    _print_header("🧙 StudyForge First-Run Setup")

    # Step 1: Welcome
    c.print("Welcome to StudyForge! Let's configure your setup.\n")

    # Step 2: Display
    theme = Prompt.ask("Theme (dark/light)", default="dark")
    font_size = IntPrompt.ask("Font size", default=14)

    # Step 3: AI
    ai_provider = Prompt.ask(
        "AI provider (off/local/openai/claude/gemini)", default="off")
    ai_model = ""
    ai_key = ""
    if ai_provider != "off":
        ai_model = Prompt.ask("AI model name", default="llama3")
        if ai_provider not in ("off", "local"):
            ai_key = Prompt.ask("API key (will be encrypted)", default="")

    # Step 4: Study prefs
    timer = IntPrompt.ask("Default seconds per question", default=60)
    q_count = IntPrompt.ask("Default questions per session", default=20)

    # Step 5: Feature toggles — use defaults
    c.print("\n[dim]Feature toggles set to recommended defaults.[/dim]")

    # Step 6: Import settings
    chunk_size = IntPrompt.ask("PDF chunk size (pages per batch)",
                               default=50)

    # Step 7: Confirm
    c.print("\n[bold]Summary:[/bold]")
    c.print(f"  Theme:        {theme}")
    c.print(f"  AI Provider:  {ai_provider}")
    c.print(f"  Timer:        {timer}s")
    c.print(f"  Questions:    {q_count}")
    c.print(f"  Chunk Size:   {chunk_size}")

    if not Confirm.ask("\nInitialise with these settings?", default=True):
        _print_warning("Setup cancelled. Using defaults.")
        return

    wizard_data = {
        "theme_mode": theme,
        "font_size": str(font_size),
        "ai_provider": ai_provider,
        "ai_model": ai_model,
        "default_timer_sec": str(timer),
        "default_question_count": str(q_count),
        "import_chunk_size": str(chunk_size),
    }

    r = _ctx.settings_manager.collect_wizard_settings(wizard_data)
    if _result_ok(r):
        _print_success("Setup complete! 🎉")
    else:
        _print_warning(f"Partial setup: {_result_error(r)}")

    _log("INFO", "run_first_run_wizard", "First-run wizard completed")