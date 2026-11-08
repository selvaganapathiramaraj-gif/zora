import pytest

from app.evaluation.retrieval import RunInfo, Score, last_run, load_questions, rank_changes, save_run


def info(run_id, note="change", questions_hash="abc"):
    return RunInfo(run_id, note, "questions.csv", questions_hash, 3, 5, 10, 100, "m", "rrf_k=60")


def scored(ranks, mode="hybrid"):
    return Score(mode, 0.0, 0.0, 0.0, [], ranks)


def test_saved_run_is_read_back_with_ranks(tmp_path):
    history, questions = tmp_path / "history.csv", tmp_path / "question_history.csv"
    save_run(info("run1"), [scored({"a": 1, "b": None})], history, questions)

    totals, ranks = last_run(history, questions, "questions.csv")

    assert totals["hybrid"]["note"] == "change" and totals["hybrid"]["pages"] == "10"
    assert ranks == {("hybrid", "a"): 1, ("hybrid", "b"): None}


def test_last_run_is_the_most_recent_for_that_question_set(tmp_path):
    history, questions = tmp_path / "history.csv", tmp_path / "question_history.csv"
    save_run(info("run1"), [scored({"a": 3})], history, questions)
    save_run(info("run2"), [scored({"a": 1})], history, questions)
    other = info("run3")
    other.question_set = "other.csv"
    save_run(other, [scored({"a": 5})], history, questions)

    totals, ranks = last_run(history, questions, "questions.csv")

    assert totals["hybrid"]["run_id"] == "run2" and ranks == {("hybrid", "a"): 1}


def test_no_history_means_nothing_to_compare(tmp_path):
    assert last_run(tmp_path / "h.csv", tmp_path / "q.csv", "questions.csv") is None


def test_rank_changes_report_better_worse_and_new_questions():
    previous = {("hybrid", "up"): 4, ("hybrid", "down"): 1, ("hybrid", "lost"): 2, ("hybrid", "same"): 1}
    current = scored({"up": 1, "down": 3, "lost": None, "same": 1, "fresh": 2})

    changes = {question: (kind, before, after) for kind, question, before, after in rank_changes(current, previous)}

    assert changes == {
        "up": ("better", 4, 1),
        "down": ("worse", 1, 3),
        "lost": ("worse", 2, None),
        "fresh": ("new", None, 2),
    }


def test_found_after_a_miss_is_better():
    changes = rank_changes(scored({"q": 5}), {("hybrid", "q"): None})
    assert changes == [("better", "q", None, 5)]


def test_duplicate_questions_are_rejected(tmp_path):
    path = tmp_path / "questions.csv"
    path.write_text("question,product,expected_urls\nsame,,https://x\nsame,,https://y\n")
    with pytest.raises(ValueError, match="unique"):
        load_questions(path)
