# src/quantforge/cli/commands/add.py
"""
quantforge research add

Register a single paper by arXiv ID directly into the pipeline at APPROVED
state so it can be immediately acquired and processed.

Usage:
    quantforge research add --source arxiv --id 2412.14361
"""

from __future__ import annotations

import click

from quantforge.cli.common import json_output_option, print_json


@click.command("add")
@json_output_option
@click.option(
    "--source",
    required=True,
    type=click.Choice(["arxiv"], case_sensitive=False),
    help="Paper source (currently only 'arxiv' is supported).",
)
@click.option(
    "--id",
    "source_id",
    required=True,
    help="Source identifier — arXiv ID (e.g. 2412.14361).",
)
def add_cmd(output_json: bool, source: str, source_id: str) -> None:
    """Register a paper by arXiv ID and approve it for acquisition.

    Creates a PaperRecord at APPROVED state so that
    'quantforge research acquire --paper-id <UUID>' can download it immediately.
    If the paper already exists in the database its UUID is returned without
    creating a duplicate.
    """
    import httpx

    from quantforge.database.connection import get_session
    from quantforge.database.models.paper import PaperRecord
    from quantforge.database.repositories.paper import PaperRepository
    from quantforge.models.states import PaperState

    source = source.lower()

    with get_session() as session:
        repo = PaperRepository(session)

        # --- Check for existing record ---
        existing: PaperRecord | None = None
        if source == "arxiv":
            existing = repo.get_by_arxiv_id(source_id)

        if existing is not None:
            result = {
                "paper_id": str(existing.id),
                "arxiv_id": existing.arxiv_id,
                "title": existing.title,
                "state": existing.state,
                "created": False,
                "message": "Paper already exists in the database.",
            }
            if output_json:
                print_json(result)
            else:
                click.echo(f"\n📄  Paper already in DB")
                click.echo(f"    paper_id : {result['paper_id']}")
                click.echo(f"    arxiv_id : {result['arxiv_id']}")
                click.echo(f"    title    : {result['title'][:80]}")
                click.echo(f"    state    : {result['state']}\n")
            return

        # --- Fetch metadata from arXiv API ---
        arxiv_id_clean = source_id.strip()
        api_url = f"https://export.arxiv.org/abs/{arxiv_id_clean}"
        atom_url = (
            f"https://export.arxiv.org/api/query"
            f"?id_list={arxiv_id_clean}&max_results=1"
        )

        try:
            with httpx.Client(timeout=30) as client:
                resp = client.get(atom_url)
                resp.raise_for_status()
                xml_text = resp.text
        except httpx.HTTPError as exc:
            click.echo(f"Error: could not fetch arXiv metadata — {exc}", err=True)
            raise SystemExit(1)

        title, abstract = _parse_atom(xml_text)

        if not title:
            click.echo(
                f"Error: arXiv returned no entry for '{arxiv_id_clean}'. "
                "Check the ID and try again.",
                err=True,
            )
            raise SystemExit(1)

        # --- Create PaperRecord at APPROVED state ---
        record = PaperRecord(
            arxiv_id=arxiv_id_clean,
            title=title,
            abstract=abstract,
            state=PaperState.APPROVED.value,
            sources=[
                {
                    "source_name": "arxiv",
                    "source_id": arxiv_id_clean,
                    "source_url": f"https://arxiv.org/abs/{arxiv_id_clean}",
                }
            ],
            authors=[],
            keywords=[],
        )
        created = repo.create(record)

    result = {
        "paper_id": str(created.id),
        "arxiv_id": created.arxiv_id,
        "title": created.title,
        "state": created.state,
        "created": True,
        "message": "Paper registered. Run 'quantforge research acquire --paper-id <paper_id>' next.",
    }

    if output_json:
        print_json(result)
    else:
        click.echo(f"\n✅  Paper registered")
        click.echo(f"    paper_id : {result['paper_id']}")
        click.echo(f"    arxiv_id : {result['arxiv_id']}")
        click.echo(f"    title    : {result['title'][:80]}")
        click.echo(f"    state    : {result['state']}")
        click.echo()
        click.echo(f"    Next: quantforge research acquire --paper-id {result['paper_id']}")
        click.echo()


def _parse_atom(xml_text: str) -> tuple[str, str]:
    """Extract title and abstract from arXiv Atom XML response."""
    import xml.etree.ElementTree as ET

    NS = "http://www.w3.org/2005/Atom"
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return "", ""

    entry = root.find(f"{{{NS}}}entry")
    if entry is None:
        return "", ""

    title_el = entry.find(f"{{{NS}}}title")
    summary_el = entry.find(f"{{{NS}}}summary")

    title = (title_el.text or "").strip().replace("\n", " ") if title_el is not None else ""
    abstract = (summary_el.text or "").strip().replace("\n", " ") if summary_el is not None else ""

    return title, abstract
