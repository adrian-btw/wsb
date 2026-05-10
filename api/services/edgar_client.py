"""Minimal SEC EDGAR helpers (respect SEC fair-access: User-Agent required)."""

from __future__ import annotations

import os
import re
from typing import Any

import requests

DEFAULT_UA = os.environ.get(
    "INTEL_SEC_USER_AGENT",
    "investment-intel-local research@example.com",
)


def _cik_padded(cik: str) -> str:
    digits = re.sub(r"\D", "", cik)
    return digits.zfill(10)


def fetch_submissions_json(cik: str, timeout_s: float = 30.0) -> dict[str, Any]:
    """Company filings submission index (JSON). CIK may be un-padded."""
    cik10 = _cik_padded(cik)
    url = f"https://data.sec.gov/submissions/CIK{cik10}.json"
    r = requests.get(
        url,
        headers={"User-Agent": DEFAULT_UA, "Accept": "application/json"},
        timeout=timeout_s,
    )
    r.raise_for_status()
    return r.json()


def latest_form_urls(
    submissions: dict[str, Any], form_type: str = "13F-HR", limit: int = 5
) -> list[dict[str, Any]]:
    """
    Extract recent filing metadata for a given form from submissions JSON.
    SEC structure: filings.recent contains parallel arrays.
    """
    filings = submissions.get("filings", {}).get("recent", {})
    if not filings:
        return []
    forms = filings.get("form", [])
    accession = filings.get("accessionNumber", [])
    primary = filings.get("primaryDocument", [])
    filing_date = filings.get("filingDate", [])
    out: list[dict[str, Any]] = []
    for i, form in enumerate(forms):
        if form != form_type:
            continue
        acc = accession[i] if i < len(accession) else ""
        doc = primary[i] if i < len(primary) else ""
        fdate = filing_date[i] if i < len(filing_date) else ""
        # Viewer URL pattern (human-readable)
        cik_no_zeros = str(int(submissions.get("cik", "0") or 0))
        viewer = (
            f"https://www.sec.gov/cgi-bin/viewer?action=view&cik={cik_no_zeros}&accession_number={acc}&xbrl_type=v"
            if acc
            else ""
        )
        out.append(
            {
                "form": form,
                "filing_date": fdate,
                "accession_number": acc,
                "primary_document": doc,
                "viewer_url": viewer,
            }
        )
        if len(out) >= limit:
            break
    return out


def summarize_for_intel(cik: str) -> dict[str, Any]:
    """Prototype response for UI: company name + recent 13F-HR links."""
    sub = fetch_submissions_json(cik)
    name = sub.get("name", "")
    tickers = sub.get("tickers", []) or []
    recent_13f = latest_form_urls(sub, "13F-HR", limit=5)
    return {
        "cik": sub.get("cik"),
        "name": name,
        "tickers": tickers[:20],
        "recent_13f_hr": recent_13f,
        "note": "Links are SEC viewer/index entries; download index/data requires additional parsing.",
    }
