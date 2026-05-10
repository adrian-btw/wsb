from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from api.database import get_session
from api.models import DigestRun
from api.services.edgar_client import summarize_for_intel

router = APIRouter()


class EdgarProbeBody(BaseModel):
    cik: str


@router.get("/submissions/{cik}")
def edgar_submissions(cik: str) -> dict[str, Any]:
    """Return company filing index summary + recent 13F-HR viewer links (prototype)."""
    try:
        return summarize_for_intel(cik)
    except Exception as e:
        raise HTTPException(502, f"SEC EDGAR error: {e}") from e


@router.post("/snapshot")
def edgar_snapshot(
    body: EdgarProbeBody,
    session: Annotated[Session, Depends(get_session)],
) -> dict[str, Any]:
    """Fetch submission summary and persist a digest_run row for the feed UI."""
    try:
        data = summarize_for_intel(body.cik)
    except Exception as e:
        raise HTTPException(502, f"SEC EDGAR error: {e}") from e
    md_lines = [
        f"# EDGAR snapshot CIK {data.get('cik')}",
        f"**{data.get('name', '')}**",
        "",
        "## Recent 13F-HR",
    ]
    for row in data.get("recent_13f_hr") or []:
        md_lines.append(
            f"- {row.get('filing_date')} — [{row.get('accession_number')}]({row.get('viewer_url')})"
        )
    body_md = "\n".join(md_lines)
    row = DigestRun(
        kind="edgar",
        title=f"EDGAR CIK {body.cik}",
        body_markdown=body_md,
        meta_json=data,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return {"id": row.id, "digest_run_id": row.id, "data": data}
