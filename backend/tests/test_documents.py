from datetime import date

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import (
    Base,
    Document,
    DocumentChunk,
    Feature,
    IngestionRun,
    Plan,
    PlanFeature,
    Product,
    Source,
)
from app.ingestion.chunking import (
    MAX_TOKENS,
    ContentError,
    chunk_page,
    clean_html,
)
from app.ingestion.documents import (
    ROBOTS_URL,
    fetch_page,
    FetchError,
    parse_sources,
    run,
)

URL_A = "https://www.zoho.com/in/books/help/a.html"
URL_B = "https://www.zoho.com/in/books/help/b.html"
BODY = "This paragraph explains how the example workflow behaves for an organization. " * 4


def html_page(title="Purchase Orders", body=BODY, classes="edition-in"):
    return f"""<html><body class="{classes}">
    <header>Site header text</header>
    <div class="resource-content-wrap">
      <script>var x = 1;</script>
      <div class="table-of-contents">Contents list</div>
      <div class="header-label"><h1>{title}</h1><span class="header-label-badge">ENTERPRISE EDITION</span></div>
      <div class="zfc-help-additional-data no-print hide-in-webapp">
        <div class="llm-popover">Open in ChatGPT</div>
        <table class="pricing-limit-table"><tr><td>Standard</td></tr><tr><td>Premium</td></tr></table>
      </div>
      <p>{body}</p>
      <div class="rating-section no-print">Was this document helpful? Yes No</div>
      <h2>Create <b>Orders</b></h2>
      <p>Inline <a href="/x">link text</a> stays in place.</p>
      <ul><li>First step</li><li>Second step</li></ul>
      <div class="tips-scenario">Scenario text in a div.</div>
      <h3>Details</h3>
      <table><tr><th>Name</th><th>Value</th></tr><tr><td>One</td><td>1</td></tr></table>
      <p style="display:none">Hidden edition text</p>
      <div class="center-popup-wizard-backdrop center-popup-wizard-ask-zia-style" id="center-popup-wizard-backdrop">
        <div class="center-popup-wizard-container"><span class="center-popup-wizard-header-title">Ask Zia</span>
        <p class="center-popup-wizard-ai-disclaimer">Ask Zia is powered by AI.</p></div>
      </div>
      <img src="x.png" alt="ignored">
    </div>
    <footer>Site footer text</footer></body></html>"""


class FakeSite:
    def __init__(self, pages=None, robots="User-agent: *\nAllow: /\n"):
        self.pages = pages or {}
        self.robots = robots
        self.requests = []

    def __call__(self, request):
        url = str(request.url)
        self.requests.append(url)
        if url == ROBOTS_URL:
            return httpx.Response(200, text=self.robots)
        page = self.pages.get(url, httpx.Response(404))
        return page if isinstance(page, httpx.Response) else httpx.Response(200, text=page)


def client_for(site):
    return httpx.Client(transport=httpx.MockTransport(site))


def source_file(tmp_path, urls):
    path = tmp_path / "sources.csv"
    lines = ["product,url,source_type"] + [f"Zoho Books,{url},help_doc" for url in urls]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def ingest(engine, tmp_path, site, urls=(URL_A,), **options):
    return run(
        source_file(tmp_path, urls), engine, client_for(site), tmp_path / "raw", delay=0, **options
    )


def count(engine, model, **filters):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(model).filter_by(**filters))


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


# Cleaning


def test_clean_keeps_content_in_order_and_drops_clutter():
    page = clean_html(html_page())
    assert page.title == "Purchase Orders"
    assert [s.headings for s in page.sections] == [
        ("Purchase Orders",),
        ("Purchase Orders", "Create Orders"),
        ("Purchase Orders", "Create Orders", "Details"),
    ]
    text_out = page.text
    assert "Inline link text stays in place." in text_out
    assert "- Second step" in text_out
    assert "Scenario text in a div." in text_out
    for clutter in (
        "var x",
        "Contents list",
        "Site header",
        "Site footer",
        "Hidden edition",
        "helpful",
        "ChatGPT",
        "ENTERPRISE EDITION",
        "Standard",
        "Ask Zia",
    ):
        assert clutter not in text_out


def test_clean_renders_tables_with_a_header():
    table = clean_html(html_page()).sections[-1].blocks[0]
    assert table.is_table
    assert table.text == "| Name | Value |\n| --- | --- |\n| One | 1 |"


def test_heading_stack_returns_to_a_higher_level():
    page = clean_html(html_page().replace("<h3>Details</h3>", "<h2>Details</h2>"))
    assert page.sections[-1].headings == ("Purchase Orders", "Details")


@pytest.mark.parametrize(
    "html",
    [
        html_page(classes="edition-us"),
        "<html><body class='edition-in'><p>Other layout</p></body></html>",
        "<html><body class='edition-in'><div class='resource-content-wrap'><h1>T</h1></div></body></html>",
    ],
)
def test_pages_that_cannot_be_trusted_are_rejected(html):
    with pytest.raises(ContentError):
        clean_html(html)


# Chunking


def test_chunks_carry_their_heading_path():
    chunks = chunk_page(clean_html(html_page()))
    assert chunks[1].heading_path == "Purchase Orders > Create Orders"
    assert chunks[1].content.startswith("Purchase Orders > Create Orders\n\n")


def test_long_section_is_split_within_the_limit_with_nothing_lost():
    sentences = [f"Sentence number {n} describes one distinct behaviour here." for n in range(300)]
    chunks = chunk_page(clean_html(html_page(body=" ".join(sentences))))
    assert len(chunks) > 3
    assert all(chunk.token_count <= MAX_TOKENS for chunk in chunks)
    joined = " ".join(chunk.content for chunk in chunks)
    assert all(sentence in joined for sentence in sentences)


def test_a_text_with_no_sentence_breaks_is_still_split():
    chunks = chunk_page(clean_html(html_page(body="x" * 5000)))
    assert all(chunk.token_count <= MAX_TOKENS for chunk in chunks)
    assert sum(chunk.content.count("x") for chunk in chunks) >= 5000


def test_small_table_stays_whole():
    chunks = chunk_page(clean_html(html_page()))
    assert any("| Name | Value |\n| --- | --- |\n| One | 1 |" in c.content for c in chunks)


def test_oversized_table_splits_between_rows_and_repeats_the_header():
    rows = "".join(f"<tr><td>Row {n} long descriptive value</td><td>{n}</td></tr>" for n in range(200))
    html = html_page().replace("<tr><td>One</td><td>1</td></tr>", rows)
    table_chunks = [c for c in chunk_page(clean_html(html)) if "| Name | Value |" in c.content]
    assert len(table_chunks) > 1
    for chunk in table_chunks:
        assert "| --- | --- |" in chunk.content
        assert chunk.token_count <= MAX_TOKENS
    joined = " ".join(c.content for c in table_chunks)
    assert all(f"| Row {n} long descriptive value | {n} |" in joined for n in range(200))


# Source list


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Zoho Billings,https://www.zoho.com/in/billing/help/,help_doc", "product"),
        ("Zoho Books,https://www.zoho.com/books/help/,help_doc", "url"),
        ("Zoho Books,https://example.com/in/books/,help_doc", "url"),
        ("Zoho Books,https://www.zoho.com/in/books/pricing/,pricing", "source_type"),
        ("Zoho Books,https://www.zoho.com/in/books/help/", "columns"),
    ],
)
def test_invalid_source_is_rejected(tmp_path, line, expected):
    path = tmp_path / "s.csv"
    path.write_text(f"product,url,source_type\n{line}\n", encoding="utf-8")
    _, errors = parse_sources(path)
    assert errors and expected in errors[0]


def test_duplicate_and_empty_source_lists_are_rejected(tmp_path):
    assert "duplicate" in parse_sources(source_file(tmp_path, [URL_A, URL_A]))[1][0]
    assert "no sources" in parse_sources(source_file(tmp_path, []))[1][0]


def test_invalid_list_fetches_nothing(engine, tmp_path):
    site = FakeSite()
    result = ingest(engine, tmp_path, site, urls=["https://www.zoho.com/books/help/"])
    assert result.status == "failed" and site.requests == []


# Pipeline


def test_new_page_is_stored_with_metadata(engine, tmp_path):
    result = ingest(engine, tmp_path, FakeSite({URL_A: html_page()}))

    assert result.status == "succeeded" and result.counts["new"] == 1
    with Session(engine) as session:
        source = session.scalar(select(Source))
        document = session.scalar(select(Document))
        chunks = session.scalars(select(DocumentChunk).order_by(DocumentChunk.chunk_index)).all()
        product = session.scalar(select(Product))
    assert source.approved and source.title == "Purchase Orders" and source.region == "IN"
    assert document.is_current and document.status == "processed"
    assert (tmp_path / "raw" / "zoho_books").is_dir()
    assert document.raw_path.endswith(".html")
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(
        c.product_id == product.id and c.region == "IN" and c.document_type == "help_doc"
        and c.embedding is None
        for c in chunks
    )


def test_rerun_changes_nothing(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    with Session(engine) as session:
        before = session.scalars(select(DocumentChunk.id).order_by(DocumentChunk.id)).all()

    result = ingest(engine, tmp_path, site)

    assert result.counts["unchanged"] == 1 and result.counts["new"] == 0
    with Session(engine) as session:
        assert session.scalars(select(DocumentChunk.id).order_by(DocumentChunk.id)).all() == before
    assert count(engine, Document) == 1


def test_changes_outside_the_content_do_not_count_as_a_change(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    site.pages[URL_A] = html_page().replace("Site footer text", "Different footer")
    assert ingest(engine, tmp_path, site).counts["unchanged"] == 1


def test_changed_page_replaces_chunks_and_keeps_history(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    site.pages[URL_A] = html_page(body="Replacement wording. " + BODY)

    result = ingest(engine, tmp_path, site)

    assert result.counts["changed"] == 1
    assert count(engine, Document) == 2 and count(engine, Document, is_current=True) == 1
    with Session(engine) as session:
        contents = session.scalars(select(DocumentChunk.content)).all()
        current = session.scalar(select(Document).filter_by(is_current=True))
        chunk_documents = set(session.scalars(select(DocumentChunk.document_id)))
    assert any("Replacement wording" in content for content in contents)
    assert chunk_documents == {current.id}


def test_page_reverting_to_old_content_works(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    site.pages[URL_A] = html_page(body="Changed wording. " + BODY)
    ingest(engine, tmp_path, site)
    site.pages[URL_A] = html_page()

    result = ingest(engine, tmp_path, site)

    assert result.status == "succeeded" and result.counts["changed"] == 1
    assert count(engine, Document) == 2 and count(engine, Document, is_current=True) == 1


def test_changed_page_flags_plan_facts_citing_it(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    with Session(engine) as session, session.begin():
        source = session.scalar(select(Source))
        product = session.scalar(select(Product))
        plan = Plan(product_id=product.id, name="Plan", plan_order=1)
        feature = Feature(product_id=product.id, name="Feature")
        session.add_all([plan, feature])
        session.flush()
        session.add(
            PlanFeature(
                plan_id=plan.id,
                feature_id=feature.id,
                availability="included",
                source_id=source.id,
                verified_at=date(2026, 10, 1),
            )
        )

    site.pages[URL_A] = html_page(body="New wording. " + BODY)
    ingest(engine, tmp_path, site)

    assert count(engine, PlanFeature, needs_review=True) == 1


def test_force_rebuilds_chunks_without_flagging_a_change(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    result = ingest(engine, tmp_path, site, force=True)
    assert result.counts["rechunked"] == 1 and count(engine, Document) == 1
    assert count(engine, DocumentChunk) > 0


def test_one_failed_page_does_not_stop_the_others(engine, tmp_path):
    site = FakeSite({URL_B: html_page()})
    result = ingest(engine, tmp_path, site, urls=[URL_A, URL_B])

    assert result.status == "failed"
    assert result.counts["failed"] == 1 and result.counts["new"] == 1
    assert URL_A in result.errors[0] and "404" in result.errors[0]
    with Session(engine) as session:
        record = session.scalar(select(IngestionRun))
    assert record.status == "failed" and URL_A in record.error


def test_bad_layout_is_recorded_and_keeps_existing_chunks(engine, tmp_path):
    site = FakeSite({URL_A: html_page()})
    ingest(engine, tmp_path, site)
    before = count(engine, DocumentChunk)
    site.pages[URL_A] = "<html><body class='edition-in'><p>New layout</p></body></html>"

    result = ingest(engine, tmp_path, site)

    assert result.status == "failed"
    assert count(engine, DocumentChunk) == before
    assert count(engine, Document, status="failed") == 1
    assert count(engine, Document, is_current=True) == 1


def test_failed_page_succeeds_on_retry(engine, tmp_path):
    site = FakeSite()
    ingest(engine, tmp_path, site)
    site.pages[URL_A] = html_page()
    assert ingest(engine, tmp_path, site).counts["new"] == 1


def test_source_removed_from_list_leaves_search(engine, tmp_path):
    site = FakeSite({URL_A: html_page(), URL_B: html_page()})
    ingest(engine, tmp_path, site, urls=[URL_A, URL_B])
    with Session(engine) as session:
        kept = session.scalar(select(Source).filter_by(url=URL_A)).id
        kept_doc = session.scalar(select(Document).filter_by(source_id=kept)).id

    result = ingest(engine, tmp_path, site, urls=[URL_A])

    assert result.counts["retired"] == 1
    assert count(engine, Source, approved=True) == 1
    with Session(engine) as session:
        assert set(session.scalars(select(DocumentChunk.document_id))) == {kept_doc}


def test_plan_comparison_source_is_not_retired(engine, tmp_path):
    with Session(engine) as session, session.begin():
        session.add(
            Source(url="https://www.zoho.com/in/x/", source_type="plan_comparison", approved=True)
        )
    ingest(engine, tmp_path, FakeSite({URL_A: html_page()}))
    assert count(engine, Source, source_type="plan_comparison", approved=True) == 1


def test_robots_blocked_page_is_never_fetched(engine, tmp_path):
    site = FakeSite({URL_A: html_page()}, robots="User-agent: *\nDisallow: /in/books/\n")
    result = ingest(engine, tmp_path, site)
    assert URL_A not in site.requests
    assert "robots" in result.errors[0] and count(engine, DocumentChunk) == 0


def test_unreadable_robots_stops_the_run(engine, tmp_path):
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(503)

    result = run(source_file(tmp_path, [URL_A]), engine, client_for(handler), tmp_path / "raw", delay=0)

    assert result.status == "failed" and requests == [ROBOTS_URL]
    with Session(engine) as session:
        assert session.scalar(select(IngestionRun)).status == "failed"


def test_redirect_away_from_india_is_rejected():
    def handler(request):
        if request.url.path.startswith("/in/"):
            return httpx.Response(302, headers={"location": "https://www.zoho.com/books/help/"})
        return httpx.Response(200, text=html_page())

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    with pytest.raises(FetchError, match="redirected"):
        fetch_page(client, URL_A, 0)


def test_transient_failure_is_retried_but_404_is_not():
    calls = []

    def flaky(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, text="ok")

    assert fetch_page(httpx.Client(transport=httpx.MockTransport(flaky)), URL_A, 0) == "ok"
    assert len(calls) == 2

    calls.clear()

    def missing(request):
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(FetchError):
        fetch_page(httpx.Client(transport=httpx.MockTransport(missing)), URL_A, 0)
    assert len(calls) == 1
