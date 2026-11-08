import csv
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import Base, IngestionRun, Plan, PlanFeature, Source
from app.ingestion.plan_facts import COLUMNS, load, parse_file

# Placeholder values only: these are not real Zoho plan facts.
GOOD_ROW = {
    "product": "Zoho Books",
    "plan": "Plan A",
    "plan_order": "1",
    "feature": "Feature A",
    "feature_category": "sales",
    "availability": "included",
    "limit_value": "",
    "limit_unit": "",
    "region": "IN",
    "source_url": "https://www.zoho.com/in/example/",
    "source_type": "plan_comparison",
    "verified_at": "2026-10-01",
    "notes": "",
}


def row(**overrides) -> dict:
    return GOOD_ROW | overrides


def write_csv(tmp_path, rows, columns=COLUMNS):
    path = tmp_path / "facts.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


def facts(engine) -> list[PlanFeature]:
    with Session(engine) as session:
        return list(session.scalars(select(PlanFeature)))


def latest_run(engine) -> IngestionRun:
    with Session(engine) as session:
        return session.scalars(
            select(IngestionRun).order_by(IngestionRun.started_at.desc())
        ).first()


def test_valid_file_loads_with_links_and_run_record(engine, tmp_path):
    rows = [
        row(),
        row(plan="Plan B", plan_order="2", availability="limited", limit_value="10", limit_unit="users"),
    ]
    result = load(write_csv(tmp_path, rows), engine)

    assert result.status == "succeeded"
    assert result.counts["inserted"] == 2
    stored = facts(engine)
    assert {fact.availability for fact in stored} == {"included", "limited"}
    assert all(fact.verified_at == date(2026, 10, 1) and fact.region == "IN" for fact in stored)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Source)) == 1
        assert session.scalar(select(Source)).approved is True
        assert session.scalars(select(Plan.plan_order).order_by(Plan.plan_order)).all() == [1, 2]
    run = latest_run(engine)
    assert run.status == "succeeded" and run.finished_at is not None


def test_rerun_changes_nothing(engine, tmp_path):
    path = write_csv(tmp_path, [row()])
    load(path, engine)
    result = load(path, engine)
    assert result.counts == {"inserted": 0, "updated": 0, "unchanged": 1, "flagged_missing": 0}


def test_one_bad_row_stops_the_whole_file(engine, tmp_path):
    path = write_csv(tmp_path, [row(), row(plan="Plan B", plan_order="2", availability="yes")])
    result = load(path, engine)

    assert result.status == "failed"
    assert facts(engine) == []
    run = latest_run(engine)
    assert run.status == "failed" and "availability" in run.error


def test_all_errors_are_reported_with_line_numbers(tmp_path):
    path = write_csv(
        tmp_path,
        [row(availability="yes"), row(plan="Plan B", plan_order="2", region="US")],
    )
    _, errors = parse_file(path)
    assert any(e.startswith("line 2:") and "availability" in e for e in errors)
    assert any(e.startswith("line 3:") and "region" in e for e in errors)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"product": "Zoho Billings"}, "product"),
        ({"plan": " "}, "plan"),
        ({"plan_order": "0"}, "plan_order"),
        ({"feature": ""}, "feature"),
        ({"availability": ""}, "availability"),
        ({"availability": "Included"}, "availability"),
        ({"region": "US"}, "region"),
        ({"source_type": "blog"}, "source_type"),
        ({"source_url": "http://www.zoho.com/in/x/"}, "source_url"),
        ({"source_url": "https://zoho.com.example.org/x/"}, "source_url"),
        ({"source_url": "https://notzoho.com/x/"}, "source_url"),
        ({"verified_at": ""}, "verified_at"),
        ({"verified_at": "01/10/2026"}, "verified_at"),
        ({"verified_at": str(date.today() + timedelta(days=1))}, "verified_at"),
        ({"limit_value": "5"}, "limit"),
        ({"limit_unit": "users"}, "limit"),
        ({"limit_value": "-1", "limit_unit": "users"}, "limit_value"),
        ({"notes": "Coming soon"}, "pre-release"),
        ({"notes": "EARLY ACCESS", "availability": "limited"}, "pre-release"),
        ({"feature": "Scoring (Coming soon)", "availability": "included"}, "pre-release"),
    ],
)
def test_invalid_row_is_rejected(tmp_path, overrides, expected):
    _, errors = parse_file(write_csv(tmp_path, [row(**overrides)]))
    assert errors and expected in " ".join(errors)


def test_pre_release_feature_can_be_stored_as_unknown(tmp_path):
    _, errors = parse_file(write_csv(tmp_path, [row(availability="unknown", notes="Coming soon")]))
    assert errors == []


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        (row(), "duplicate"),
        (row(feature="FEATURE A"), "duplicate"),
        (row(feature="Feature B", plan_order="2"), "conflicting plan_order"),
        (row(plan="Plan B"), "used by two plans"),
        (row(feature="Feature B", source_type="help_doc"), "conflicting source_type"),
        (row(plan="PLAN A", feature="Feature B"), "differs from"),
    ],
)
def test_conflicting_rows_are_rejected(tmp_path, second, expected):
    _, errors = parse_file(write_csv(tmp_path, [row(), second]))
    assert expected in " ".join(errors)


def test_wrong_header_is_rejected(tmp_path):
    columns = tuple(name for name in COLUMNS if name != "notes")
    rows = [{k: v for k, v in row().items() if k != "notes"}]
    _, errors = parse_file(write_csv(tmp_path, rows, columns))
    assert "header" in errors[0]


def test_short_row_is_rejected(tmp_path):
    path = tmp_path / "facts.csv"
    path.write_text(",".join(COLUMNS) + "\nZoho Books,Plan A\n", encoding="utf-8")
    _, errors = parse_file(path)
    assert "wrong number of columns" in errors[0]


def test_empty_file_is_rejected_and_keeps_existing_facts_trusted(engine, tmp_path):
    load(write_csv(tmp_path, [row()]), engine)
    result = load(write_csv(tmp_path, []), engine)
    assert result.status == "failed"
    assert facts(engine)[0].needs_review is False


def test_excel_export_and_blank_lines_are_accepted(tmp_path):
    path = write_csv(tmp_path, [row()])
    content = path.read_text(encoding="utf-8") + ("," * (len(COLUMNS) - 1)) + "\n"
    path.write_text(content, encoding="utf-8-sig")
    rows, errors = parse_file(path)
    assert errors == [] and len(rows) == 1


def test_missing_file_is_reported(tmp_path):
    _, errors = parse_file(tmp_path / "missing.csv")
    assert "cannot read" in errors[0]


def test_dry_run_writes_nothing(engine, tmp_path):
    result = load(write_csv(tmp_path, [row()]), engine, dry_run=True)
    assert result.status == "valid" and result.counts == {"rows": 1}
    assert facts(engine) == [] and latest_run(engine) is None


def test_update_replaces_the_fact(engine, tmp_path):
    load(write_csv(tmp_path, [row()]), engine)
    result = load(
        write_csv(tmp_path, [row(availability="not_included", verified_at="2026-10-05")]), engine
    )
    assert result.counts["updated"] == 1
    assert facts(engine)[0].availability == "not_included"


def test_older_verification_is_rejected(engine, tmp_path):
    load(write_csv(tmp_path, [row()]), engine)
    result = load(
        write_csv(tmp_path, [row(availability="not_included", verified_at="2026-09-01")]), engine
    )
    assert result.status == "failed" and "older" in result.errors[0]
    assert facts(engine)[0].availability == "included"


def test_fact_missing_from_file_is_kept_but_flagged(engine, tmp_path):
    load(write_csv(tmp_path, [row(), row(feature="Feature B")]), engine)
    result = load(write_csv(tmp_path, [row()]), engine)

    assert result.counts["flagged_missing"] == 1
    flags = {fact.needs_review for fact in facts(engine)}
    assert len(facts(engine)) == 2 and flags == {True, False}


def test_review_flag_clears_only_on_newer_verification(engine, tmp_path):
    both = [row(), row(feature="Feature B")]
    load(write_csv(tmp_path, both), engine)
    load(write_csv(tmp_path, [row()]), engine)

    load(write_csv(tmp_path, both), engine)
    assert sum(fact.needs_review for fact in facts(engine)) == 1

    newer = [row(), row(feature="Feature B", verified_at="2026-10-05")]
    load(write_csv(tmp_path, newer), engine)
    assert sum(fact.needs_review for fact in facts(engine)) == 0


def test_flagged_count_does_not_repeat(engine, tmp_path):
    load(write_csv(tmp_path, [row(), row(feature="Feature B")]), engine)
    load(write_csv(tmp_path, [row()]), engine)
    assert load(write_csv(tmp_path, [row()]), engine).counts["flagged_missing"] == 0


def test_database_failure_rolls_back_and_is_recorded(engine, tmp_path):
    load(write_csv(tmp_path, [row(plan="Plan A", plan_order="1")]), engine)
    # Valid in the file, but collides with Plan A's stored order.
    result = load(write_csv(tmp_path, [row(plan="Plan B", plan_order="1")]), engine)

    assert result.status == "failed"
    assert len(facts(engine)) == 1
    assert latest_run(engine).status == "failed"
