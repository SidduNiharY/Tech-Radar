"""Task names for background worker jobs."""

ASK = "ask"
SAVE_ANSWER = "save_answer"

# --- Phase 3 ---
SAVE_TAKE = "save_take"
QUIZ = "quiz"
CARDS = "cards"
MISTAKES_PAGE = "mistakes_page"
MAKE_CHAPTER_CARDS = "make_chapter_cards"
GRAMMAR_SET = "grammar_set"
# Phase 3 Task 3: links, PDFs and pasted text from the owner (the bot defers, the worker does)
OWNER_LINK = "owner_link"
OWNER_FILE = "owner_file"
# Phase 8 Task 5: a `mock` scorecard the bot saved in data/telegram-in/mock
OWNER_MOCK = "owner_mock"

# --- Phase 5 ---
# `/skill` vault frontmatter updates deferred from bot so `bot` never mounts `data/vault`
SET_SKILL_STATUS = "set_skill_status_job"

# The queue of every night-window job (Phase 7 Task 1). One worker serves it with concurrency 1,
# so two heavy night jobs never share the GPU.
NIGHT_QUEUE = "night"

# --- Phase 7 ---
PREDICTIONS_SYNC = "predictions_sync_job"
# Task 8: the bot defers the check (queue llm) and, after the owner's tap, the save (queue io).
FACT_CHECK = "fact_check_job"
SAVE_CHECK = "save_check_job"

# --- Phase 6: English practice ---
POLISH = "polish_job"
ESSAY_REPLY = "essay_reply_job"
REFLECTION_SAVE = "reflection_save_job"

# --- Phase 6: voice notes ---
# analyse_voice runs on the `voice` queue (one at a time: the future voice-worker serves it with
# concurrency 1); the bot defers it by name on this queue.
VOICE_QUEUE = "voice"
ANALYSE_VOICE = "analyse_voice"
CLEANUP_VOICE = "cleanup_voice_job"

# --- Phase 12: Jarvis ---
# Served by the main worker (`--queues=...,jarvis`): no separate jarvis container.
JARVIS_QUEUE = "jarvis"
JARVIS_TURN = "jarvis_turn"
JARVIS_VOICE_TURN = "jarvis_voice_turn"
JARVIS_SLOW = "jarvis_slow"
JARVIS_DELIVER = "jarvis_deliver"
JARVIS_REMEMBER = "jarvis_remember"
CLEANUP_JARVIS = "cleanup_jarvis_job"

# Canonical map from Procrastinate task name to the worker queue that serves it.
# Services like `api` and `bot` defer jobs by name without importing `techradar.worker.tasks`;
# without passing `queue=queue_for_task(name)`, Procrastinate enqueues onto `"default"`,
# which no worker container listens on.
TASK_QUEUES: dict[str, str] = {
    ANALYSE_VOICE: VOICE_QUEUE,
    ASK: "llm",
    "ask_night": NIGHT_QUEUE,
    "bench_job": NIGHT_QUEUE,
    "briefing_job": "io",
    "capsule_job": "io",
    CARDS: "io",
    "chains_job": NIGHT_QUEUE,
    CLEANUP_JARVIS: "io",
    CLEANUP_VOICE: "io",
    "close_stale_sessions_job": "io",
    "collect_bulk_results_job": "bulk",
    "compute_mastery_job": "io",
    "deep_dive_job": NIGHT_QUEUE,
    "digest_job": "io",
    "econ_collect_job": "io",
    "english_reminder_job": "io",
    "essay_prompt_job": "io",
    ESSAY_REPLY: "llm",
    "exam_inbox_job": "io",
    "exam_poll_job": "io",
    "fact_changes_job": "io",
    FACT_CHECK: "llm",
    "find_patterns_job": NIGHT_QUEUE,
    "formula_sheets_job": NIGHT_QUEUE,
    "fsrs_optimize_job": NIGHT_QUEUE,
    "glossary_job": NIGHT_QUEUE,
    "grammar_job": "llm",
    GRAMMAR_SET: "io",
    "greeting_job": "io",
    "group_gd_topic_job": "io",
    "group_leaderboard_job": "io",
    "group_quiz_job": "io",
    "health_job": "io",
    "index_library_chapters_job": "llm",
    JARVIS_DELIVER: JARVIS_QUEUE,
    JARVIS_REMEMBER: JARVIS_QUEUE,
    JARVIS_SLOW: JARVIS_QUEUE,
    JARVIS_TURN: JARVIS_QUEUE,
    JARVIS_VOICE_TURN: VOICE_QUEUE,
    "know_yourself_job": NIGHT_QUEUE,
    "live_sessions_scan_job": VOICE_QUEUE,
    MAKE_CHAPTER_CARDS: "llm",
    "make_mcqs_job": "llm",
    MISTAKES_PAGE: "io",
    "mock_collect_job": "llm",
    OWNER_FILE: "io",
    OWNER_LINK: "io",
    OWNER_MOCK: "io",
    "pair_job": "llm",
    "plan_doc_job": "bulk",
    POLISH: "llm",
    "prediction_reminder_job": "io",
    PREDICTIONS_SYNC: "io",
    QUIZ: "io",
    "reading_quiz_job": "llm",
    "reflection_prompt_job": "io",
    REFLECTION_SAVE: "io",
    "resume_bulk_job": "bulk",
    SAVE_ANSWER: "llm",
    SAVE_CHECK: "io",
    SAVE_TAKE: "io",
    SET_SKILL_STATUS: "io",
    "sources_digest_job": "io",
    "suggest_topic_sources_job": NIGHT_QUEUE,
    "summarize_chapters_job": NIGHT_QUEUE,
    "syllabus_sync_job": "io",
    "techradar.worker.tasks.collect_and_process": "llm",
    "techradar.worker.tasks.index_sync": "io",
    "techradar.worker.tasks.retention": "io",
    "timelines_job": NIGHT_QUEUE,
    "trends_job": "io",
    "tune_books_job": "io",
    "vault_edits_job": "io",
    "vocab_job": "llm",
    "weekly_report_job": "llm",
    "weekly_review_job": "io",
}


def queue_for_task(task_name: str, *, default: str = "io") -> str:
    """Return the worker queue that serves `task_name`."""
    return TASK_QUEUES.get(task_name, default)
