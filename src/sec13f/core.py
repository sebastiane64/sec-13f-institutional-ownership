"""Core CUSIP, 13F parsing, amendment-chain, and XBRL denominator logic.

Extracted faithfully from ``historical_institutional_ownership.ipynb`` using
only the Python standard library so all unit tests run cleanly offline.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from html.parser import HTMLParser
from typing import Any

PILOT_COMPANIES: tuple[dict[str, str], ...] = (
    {"company_name": "Microsoft Corporation", "company_cik": "0000789019", "cusip": "594918104", "ticker": "MSFT"},
    {"company_name": "International Business Machines Corporation", "company_cik": "0000051143", "cusip": "459200101", "ticker": "IBM"},
    {"company_name": "Intel Corporation", "company_cik": "0000050863", "cusip": "458140100", "ticker": "INTC"},
    {"company_name": "Cisco Systems, Inc.", "company_cik": "0000858877", "cusip": "17275R102", "ticker": "CSCO"},
    {"company_name": "QUALCOMM Incorporated", "company_cik": "0000804328", "cusip": "747525103", "ticker": "QCOM"},
)

_SPECIAL_CUSIP_VALUES = {"*": 36, "@": 37, "#": 38}
_LEGACY_ROW_RX = re.compile(
    r"(?<![A-Z0-9])([A-Z0-9*@#]{8,9})\s+\$?([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s*(SH|PRN)\b(.*)",
    re.I,
)


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase SHA-256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def source_url(cik: str | int, accession: str) -> str:
    """Build the canonical SEC EDGAR filing text URL from CIK and accession."""
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}.txt"


def _cusip_checksum_digit(eight_chars: str) -> str:
    total = 0
    for i, ch in enumerate(eight_chars):
        if ch.isdigit():
            val = int(ch)
        elif ch.isalpha():
            val = ord(ch) - 55
        else:
            val = _SPECIAL_CUSIP_VALUES[ch]
        if i % 2:
            val *= 2
        total += val // 10 + val % 10
    return str((10 - total % 10) % 10)


def norm_cusip(value: str) -> str:
    """Normalize a CUSIP string and compute the 9th check digit when 8 chars are given."""
    cleaned = re.sub(r"[^A-Z0-9*@#]", "", str(value).upper())
    if len(cleaned) == 8:
        cleaned += _cusip_checksum_digit(cleaned)
    return cleaned


def cusip_valid(cusip: str) -> bool:
    """Return True if ``cusip`` is a 9-character string with a valid check digit."""
    if len(cusip) != 9 or not cusip[-1].isdigit():
        return False
    if any(ch not in _SPECIAL_CUSIP_VALUES and not ch.isalnum() for ch in cusip[:8]):
        return False
    return _cusip_checksum_digit(cusip[:8]) == cusip[-1]


def extract_xml_field(text: str, tag: str) -> str:
    """Extract the stripped inner text of an optional-namespace XML tag."""
    match = re.search(rf"<(?:\w+:)?{tag}\b[^>]*>([^<]*)", text, re.I)
    return match.group(1).strip() if match else ""


class _TableRowExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[str] = []
        self._in_cell = False
        self._current_cells: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low == "tr":
            self._current_cells = []
        elif low in ("td", "th"):
            self._in_cell = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in ("td", "th") and self._in_cell:
            self._current_cells.append(re.sub(r"\s+", " ", "".join(self._buf)).strip())
            self._in_cell = False
        elif low == "tr" and self._current_cells:
            self.rows.append("  ".join(self._current_cells))
            self._current_cells = []


def parse_13f_text(raw: bytes, rec: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Parse raw SEC 13F XML, HTML table, or fixed-width SGML/text filing bytes.

    Applies conservative acceptance checks: parsed entry counts and reported
    value totals must reconcile before ``parse_status`` is marked ``"ok"``.
    """
    text = raw.decode("latin1")
    meta: dict[str, Any] = dict(rec)
    rows: list[dict[str, str]] = []

    period_match = re.search(r"CONFORMED PERIOD OF REPORT:\s*(\d{8})", text)
    if not period_match:
        raise ValueError("Missing report-period header")
    ymd = period_match.group(1)
    meta["quarter_end"] = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
    meta["source_format"] = "legacy"
    meta["is_amendment"] = "Y" if str(rec.get("form", "")).endswith("/A") else "N"

    typ = extract_xml_field(text, "amendmentType")
    if not typ:
        if re.search(r"\[\s*x\s*\]\s*(?:is a )?restatement", text, re.I):
            typ = "RESTATEMENT"
        elif re.search(r"\[\s*x\s*\].{0,30}adds new holdings", text, re.I):
            typ = "NEW HOLDINGS"
    meta["amendment_type"] = typ.upper()
    meta["confidential_omitted"] = "UNKNOWN"

    for tag, label, key in (
        ("tableEntryTotal", "Entry", "reported_entry_count"),
        ("tableValueTotal", "Value", "reported_value_total"),
    ):
        val = extract_xml_field(text, tag)
        if not val:
            mm = re.search(
                rf"(?:Information\s+Table\s+)?{label}\s+Total\s*:?\s*\$?\s*([\d,]+)",
                text,
                re.I,
            )
            val = mm.group(1) if mm else ""
        meta[key] = int(val.replace(",", "")) if val else None

    blocks = re.findall(r"<(?:\w+:)?infoTable\b[^>]*>.*?</(?:\w+:)?infoTable>", text, re.I | re.S)
    if blocks:
        meta["source_format"] = "raw_xml"
        for i, block in enumerate(blocks):
            rows.append(
                {
                    "cusip": norm_cusip(extract_xml_field(block, "cusip")),
                    "issuer_name_as_filed": extract_xml_field(block, "nameOfIssuer"),
                    "class_as_filed": extract_xml_field(block, "titleOfClass"),
                    "shares_held": extract_xml_field(block, "sshPrnamt"),
                    "share_type": extract_xml_field(block, "sshPrnamtType"),
                    "put_call": extract_xml_field(block, "putCall"),
                    "other_manager": extract_xml_field(block, "otherManager"),
                    "investment_discretion": extract_xml_field(block, "investmentDiscretion"),
                    "reported_value": extract_xml_field(block, "value"),
                    "source_row_id": str(i + 1),
                }
            )
    else:
        lines: list[str] = []
        for table_body in re.findall(r"<TABLE\b[^>]*>(.*?)</TABLE>", text, re.I | re.S):
            if re.search(r"<t[dh]\b", table_body, re.I):
                parser = _TableRowExtractor()
                parser.feed(f"<table>{table_body}</table>")
                lines.extend(parser.rows)
            else:
                lines.extend(re.sub(r"<[^>]+>", "", table_body).splitlines())
        if not lines:
            lines = text.splitlines()
        for i, line in enumerate(lines):
            mm = _LEGACY_ROW_RX.search(line)
            if not mm:
                continue
            cusip, value, shares, unit, tail = mm.groups()
            pc = re.search(r"\b(PUT|CALL)\b", tail, re.I)
            disc = re.search(r"\b(SOLE|SHARED|DEFINED|OTHER|DFND|OTR)\b", tail, re.I)
            rows.append(
                {
                    "cusip": norm_cusip(cusip),
                    "issuer_name_as_filed": line[: mm.start()].strip(),
                    "class_as_filed": "UNRESOLVED_LEGACY_LABEL",
                    "shares_held": shares.replace(",", ""),
                    "share_type": unit.upper(),
                    "put_call": pc.group(1).upper() if pc else "",
                    "other_manager": "UNKNOWN",
                    "investment_discretion": disc.group(1).upper() if disc else "UNKNOWN",
                    "reported_value": value.replace(",", ""),
                    "source_row_id": str(i + 1),
                    "raw_row": line,
                }
            )

    meta["parsed_entry_count"] = len(rows)
    meta["parsed_value_total"] = sum(
        float(r["reported_value"].replace(",", "") or 0) for r in rows
    )
    meta["parse_status"] = "ok"
    if meta["reported_entry_count"] is None:
        meta["parse_status"] = "missing_entry_total"
    elif len(rows) != meta["reported_entry_count"]:
        meta["parse_status"] = "entry_count_mismatch"
    if not rows:
        meta["parse_status"] = "no_rows"
    if (
        meta["reported_value_total"] is not None
        and abs(meta["parsed_value_total"] - meta["reported_value_total"]) > 1
    ):
        meta["parse_status"] = "value_total_mismatch"
    return meta, rows


def resolve_amendment_chain(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Resolve RESTATEMENT vs. NEW HOLDINGS chains per (manager_cik, quarter_end).

    Each output record gains ``include_filing`` (bool) and ``amendment_resolution``
    (``"active"``, ``"superseded"``, or ``"ambiguous_chain"``).
    """
    deduped: dict[str, dict[str, Any]] = {}
    for rec in records:
        acc = str(rec["form_13f_accession_number"])
        if acc not in deduped:
            deduped[acc] = dict(rec)

    ordered = sorted(
        deduped.values(),
        key=lambda r: (
            str(r["manager_cik"]),
            str(r["quarter_end"]),
            str(r["filed"]),
            str(r["form_13f_accession_number"]),
        ),
    )

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in ordered:
        key = (str(rec["manager_cik"]), str(rec["quarter_end"]))
        groups.setdefault(key, []).append(rec)

    results: list[dict[str, Any]] = []
    for group in groups.values():
        active: list[int] = []
        problem = False
        for i, rec in enumerate(group):
            is_amend = str(rec.get("is_amendment", "")).upper() in ("Y", "TRUE", "1")
            amend_type = str(rec.get("amendment_type", "")).upper().strip()
            if not is_amend:
                if active:
                    problem = True
                active.append(i)
            elif amend_type == "RESTATEMENT":
                active = [i]
                problem = False
            elif amend_type == "NEW HOLDINGS":
                if not active:
                    problem = True
                active.append(i)
            else:
                problem = True
        if not active:
            problem = True

        for i, rec in enumerate(group):
            if problem:
                rec["amendment_resolution"] = "ambiguous_chain"
                rec["include_filing"] = False
            elif i in active:
                rec["amendment_resolution"] = "active"
                rec["include_filing"] = True
            else:
                rec["amendment_resolution"] = "superseded"
                rec["include_filing"] = False
            results.append(rec)
    return results


def select_xbrl_denominator(
    facts: Iterable[Mapping[str, Any]],
    quarter_end: date,
    cutoff: date,
    max_age_days: int = 100,
) -> dict[str, Any]:
    """Select an instantaneous XBRL shares-outstanding denominator for a quarter end.

    Explicitly excludes duration facts (any fact with a ``"start"`` key, such as
    EPS weighted-average shares). Prefers ``us-gaap:CommonStockSharesOutstanding``
    over ``dei:EntityCommonStockSharesOutstanding`` on the same fact date.
    """
    eligible_forms = {"10-K", "10-Q", "10-K/A", "10-Q/A"}
    candidates: list[dict[str, Any]] = []
    for fact in facts:
        if fact.get("form") not in eligible_forms:
            continue
        if "start" in fact:
            continue
        val = fact.get("val")
        if val is None or val <= 0:
            continue
        filed = date.fromisoformat(str(fact["filed"]))
        end = date.fromisoformat(str(fact["end"]))
        if filed > cutoff:
            continue
        if end > quarter_end or end < quarter_end - timedelta(days=max_age_days):
            continue
        if filed > quarter_end + timedelta(days=max_age_days):
            continue
        candidates.append({**fact, "_end": end, "_filed": filed})

    if not candidates:
        return {"denominator_status": "missing", "shares_outstanding": None}

    latest_end = max(c["_end"] for c in candidates)
    on_date = [c for c in candidates if c["_end"] == latest_end]
    preferred = [c for c in on_date if c.get("concept") == "us-gaap:CommonStockSharesOutstanding"]
    pool = preferred if preferred else on_date
    earliest_filed = min(c["_filed"] for c in pool)
    final_pool = [c for c in pool if c["_filed"] == earliest_filed]

    if len({c["val"] for c in final_pool}) != 1:
        return {"denominator_status": "conflicting_facts", "shares_outstanding": None}

    chosen = sorted(final_pool, key=lambda c: str(c.get("accn", "")))[0]
    return {
        "denominator_status": "exact_quarter_end" if latest_end == quarter_end else "prior_date_proxy",
        "shares_outstanding": int(chosen["val"]),
        "shares_outstanding_date": latest_end.isoformat(),
        "shares_outstanding_concept": chosen.get("concept"),
        "shares_outstanding_accession_number": chosen.get("accn"),
        "shares_outstanding_filed": chosen["filed"],
        "denominator_age_days": (quarter_end - latest_end).days,
    }
