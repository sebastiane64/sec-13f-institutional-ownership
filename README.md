# SEC 13F Institutional Ownership Reconstruction

Vendor terminals sell institutional ownership percentages as a finished number. This pilot rebuilds that number from the raw filings: Form 13F holdings from SEC EDGAR bulk XML and quarterly master indexes, divided by shares outstanding from XBRL Company Facts — with provenance tracking at every step.

**Status: pilot, not full coverage.** Executed scope is 5 companies (Microsoft, IBM, Intel, Cisco, Qualcomm) × 20 quarters (2010–2014), a 100-row security-quarter panel built from 106,556 holdings rows. The pipeline is designed to scale; the pilot validates it end-to-end on a bounded slice.

**Stack:** Python · pandas · requests · BeautifulSoup · SEC EDGAR (bulk XML datasets, master indexes, Company Facts XBRL API)

## What the pipeline handles

- **Provenance:** SHA-256 manifest of every downloaded file, so any output row traces back to an exact source artifact.
- **Amendment chains:** RESTATEMENT vs NEW HOLDINGS filings resolved so amended holdings replace, rather than double-count, originals.
- **CUSIP validation:** check-digit verification before joining holdings to securities.
- **Denominator discipline:** shares outstanding from XBRL instant facts — explicitly not EPS weighted-average shares, a common silent error.
- **Coverage/failure queues:** filings that fail parsing are logged and queued, not dropped silently. Parser output cross-validated against SEC bulk extraction on sampled filings.

## Limitations

Pilot scope only (5 issuers, 2010–2014); legacy-format filings require separate parsing paths; ownership % inherits any errors in filer-reported holdings. Results are a validated pipeline demonstration, not a research dataset.
