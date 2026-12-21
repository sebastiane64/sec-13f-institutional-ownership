# SEC 13F Institutional Ownership Reconstruction

![Tests](https://github.com/sebastiane64/sec-13f-institutional-ownership/actions/workflows/ci.yml/badge.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Vendor terminals sell institutional ownership percentages as a finished number. This pilot rebuilds that number from the raw filings: Form 13F holdings from SEC EDGAR bulk XML and quarterly master indexes, divided by shares outstanding from XBRL Company Facts — with provenance tracking and conservative quarantine checks at every step.

**Status: validated pilot, not full historical coverage.** Executed scope is 5 companies (Microsoft, IBM, Intel, Cisco, Qualcomm) × 20 quarters (2010–2014), a 100-row security-quarter panel built from **106,556 holdings rows** across **28,190 structured submissions** plus a 54-filing legacy-manager pilot (Vanguard, State Street, FMR).

**Stack:** Python · pandas · requests · BeautifulSoup · SEC EDGAR (bulk XML datasets, master indexes, Company Facts XBRL API) · pytest

<p align="center">
  <img src="assets/pilot_diagnostics.png" alt="Pilot diagnostics: structured submissions per quarter, legacy parse status, and XBRL denominator timing" width="96%" />
</p>

## Pilot diagnostics (from executed notebook run)

| Metric | Recorded value |
|---|---:|
| Target panel | 5 issuers × 20 quarters (`100` rows) |
| Target-security raw positions (bulk XML, 2013Q2–2015Q1 archives) | `105,768` |
| Total holdings rows exported (`holdings_detail.csv`, incl. legacy pilot) | `106,556` |
| In-scope structured 13F submissions | `28,190` |
| Legacy-era submissions discovered (master indexes, 2010Q1–2013Q2) | `49,233` (`49,095` absent from bulk XML) |
| Legacy pilot attempted / parsed in window | `54` / `50` (`26` ok · `23` value mismatch · `1` entry mismatch) |
| XBRL shares-outstanding denominators (`100` security-quarters) | `45` exact quarter-end · `55` prior-date proxy · `0` missing |
| Raw-XML vs. SEC bulk cross-validation (8 distinct managers) | `8 / 8` matched |
| Collection errors | `0` |

## What the pipeline handles

- **Provenance:** SHA-256 manifest of every downloaded file, so any output row traces back to an exact source artifact.
- **Amendment chains:** `RESTATEMENT` replaces and `NEW HOLDINGS` appends; orphan amendments, competing originals, and unknown types are quarantined as `ambiguous_chain`.
- **CUSIP validation:** 9-character check-digit verification (with 8-character checksum computation and `*`/`@`/`#` support) before joining holdings to securities.
- **Denominator discipline:** instantaneous shares outstanding from XBRL facts (`us-gaap:CommonStockSharesOutstanding` preferred over `dei:EntityCommonStockSharesOutstanding`) — explicitly rejecting duration facts such as EPS weighted-average shares.
- **Coverage & failure queues:** filings that fail parsing or reconciliation are logged and queued, never silently dropped or zero-filled.

## Repository layout

```text
├── src/sec13f/                              # Core CUSIP, 13F parser, amendment & XBRL modules
├── tests/                                   # Offline unit tests for core financial-data rules (pytest)
├── assets/                                  # Pilot diagnostics chart from recorded notebook outputs
├── historical_institutional_ownership.ipynb # Full EDGAR collection & validation notebook
├── requirements.txt                         # Runtime and test dependencies
└── .github/workflows/ci.yml                 # Automated pytest workflow
```

## Quickstart & tests

1. **Run offline unit tests (no downloads or API keys needed):**
   ```bash
   pip install pytest
   pytest -v
   ```
2. **Re-run the pilot notebook:** Install `requirements.txt`, set `SEC_USER_AGENT="Your Name you@example.com"`, and execute [`historical_institutional_ownership.ipynb`](historical_institutional_ownership.ipynb). Pilot cache can exceed 600 MB because EDGAR quarterly master indexes list all filings.

## Limitations

Pilot scope only (5 issuers, 2010–2014); the legacy pilot covers only Vanguard, State Street, and FMR so pre-2013Q2 final ownership percentages remain intentionally blank. Ownership percentages reflect as-reported 13F holdings and require shared-discretion / overlap review. Results are a validated pipeline demonstration, not a research dataset.

## Related projects

- [sec-8k-llm-extraction](https://github.com/sebastiane64/sec-8k-llm-extraction) — LLM extraction pipeline with deterministic evidence-grounded QA across 200 SEC 8-K filings
- [bitcoin-chainlet-prediction](https://github.com/sebastiane64/bitcoin-chainlet-prediction) — Leakage-safe chronological ML validation reporting an honest negative out-of-sample result

## About

Built by **Sebastian Esteban** — licensed Florida insurance agent (2-20) with an MS in Financial Technology (UCF) and BS in Statistics (Actuarial Science & Mathematics minors). Focused on risk/insurance analytics, AI quality assurance, and auditable financial data pipelines.
