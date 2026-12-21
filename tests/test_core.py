"""Offline unit tests for CUSIP validation, 13F parsing, amendment chains, and XBRL denominators."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sec13f import (
    PILOT_COMPANIES,
    cusip_valid,
    norm_cusip,
    parse_13f_text,
    resolve_amendment_chain,
    select_xbrl_denominator,
    source_url,
)


class TestCusipAndUrls:
    def test_all_pilot_cusips_are_valid(self) -> None:
        assert all(cusip_valid(c["cusip"]) for c in PILOT_COMPANIES)

    def test_norm_cusip_computes_check_digit(self) -> None:
        assert norm_cusip("59491810") == "594918104"  # MSFT
        assert norm_cusip("17275r-10") == "17275R102"  # CSCO

    def test_invalid_check_digit_and_short_strings_rejected(self) -> None:
        assert not cusip_valid("594918105")
        assert not cusip_valid("59491810")
        assert not cusip_valid("59491810X")

    def test_source_url_strips_dashes(self) -> None:
        url = source_url("0000102909", "0000932471-10-001490")
        assert url == (
            "https://www.sec.gov/Archives/edgar/data/102909/"
            "000093247110001490/0000932471-10-001490.txt"
        )


class TestAmendmentChains:
    def _rec(self, acc: str, filed: str, is_amend: str = "N", typ: str = "") -> dict[str, str]:
        return {
            "manager_cik": "0000102909",
            "quarter_end": "2014-12-31",
            "filed": filed,
            "form_13f_accession_number": acc,
            "is_amendment": is_amend,
            "amendment_type": typ,
        }

    def test_restatement_supersedes_original(self) -> None:
        out = resolve_amendment_chain(
            [
                self._rec("0001", "2015-02-10", "N"),
                self._rec("0002", "2015-03-01", "Y", "RESTATEMENT"),
            ]
        )
        by_acc = {r["form_13f_accession_number"]: r for r in out}
        assert by_acc["0001"]["amendment_resolution"] == "superseded"
        assert by_acc["0001"]["include_filing"] is False
        assert by_acc["0002"]["amendment_resolution"] == "active"
        assert by_acc["0002"]["include_filing"] is True

    def test_new_holdings_appends_to_active_base(self) -> None:
        out = resolve_amendment_chain(
            [
                self._rec("0001", "2015-02-10", "N"),
                self._rec("0002", "2015-03-01", "Y", "NEW HOLDINGS"),
            ]
        )
        assert all(r["amendment_resolution"] == "active" and r["include_filing"] for r in out)

    def test_orphan_new_holdings_is_ambiguous(self) -> None:
        out = resolve_amendment_chain([self._rec("0002", "2015-03-01", "Y", "NEW HOLDINGS")])
        assert out[0]["amendment_resolution"] == "ambiguous_chain"
        assert out[0]["include_filing"] is False

    def test_competing_originals_are_ambiguous(self) -> None:
        out = resolve_amendment_chain(
            [self._rec("0001", "2015-02-10", "N"), self._rec("0002", "2015-02-14", "N")]
        )
        assert all(r["amendment_resolution"] == "ambiguous_chain" for r in out)

    def test_unknown_amendment_type_is_ambiguous(self) -> None:
        out = resolve_amendment_chain(
            [self._rec("0001", "2015-02-10", "N"), self._rec("0002", "2015-02-20", "Y", "")]
        )
        assert all(r["amendment_resolution"] == "ambiguous_chain" for r in out)


class TestParse13FText:
    def test_parses_raw_xml_and_reconciles_totals(self) -> None:
        xml = """
        CONFORMED PERIOD OF REPORT: 20130630
        <tableEntryTotal>2</tableEntryTotal>
        <tableValueTotal>500</tableValueTotal>
        <ns1:infoTable>
          <ns1:nameOfIssuer>MICROSOFT CORP</ns1:nameOfIssuer>
          <ns1:titleOfClass>COM</ns1:titleOfClass>
          <ns1:cusip>59491810</ns1:cusip>
          <ns1:value>300</ns1:value>
          <ns1:shrsOrPrnAmt><ns1:sshPrnamt>10000</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt>
          <ns1:investmentDiscretion>SOLE</ns1:investmentDiscretion>
        </ns1:infoTable>
        <ns1:infoTable>
          <ns1:nameOfIssuer>INTEL CORP</ns1:nameOfIssuer>
          <ns1:titleOfClass>COM</ns1:titleOfClass>
          <ns1:cusip>458140100</ns1:cusip>
          <ns1:value>200</ns1:value>
          <ns1:shrsOrPrnAmt><ns1:sshPrnamt>5000</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt>
          <ns1:putCall>CALL</ns1:putCall>
          <ns1:investmentDiscretion>DFND</ns1:investmentDiscretion>
        </ns1:infoTable>
        """.encode("latin1")
        meta, rows = parse_13f_text(xml, {"form": "13F-HR", "filed": "2013-08-14"})
        assert meta["source_format"] == "raw_xml"
        assert meta["parse_status"] == "ok"
        assert meta["quarter_end"] == "2013-06-30"
        assert rows[0]["cusip"] == "594918104"  # 8-char CUSIP normalized
        assert rows[1]["put_call"] == "CALL"

    def test_quarantines_value_mismatch(self) -> None:
        xml = """
        CONFORMED PERIOD OF REPORT: 20130630
        <tableEntryTotal>1</tableEntryTotal>
        <tableValueTotal>999</tableValueTotal>
        <infoTable>
          <nameOfIssuer>CISCO SYS INC</nameOfIssuer>
          <cusip>17275R102</cusip>
          <value>100</value>
          <sshPrnamt>500</sshPrnamt>
          <sshPrnamtType>SH</sshPrnamtType>
        </infoTable>
        """.encode("latin1")
        meta, _ = parse_13f_text(xml, {"form": "13F-HR", "filed": "2013-08-14"})
        assert meta["parse_status"] == "value_total_mismatch"

    def test_parses_legacy_fixed_width_with_attached_sh(self) -> None:
        legacy = """
        CONFORMED PERIOD OF REPORT: 20120331
        Information Table Entry Total: 1
        Information Table Value Total: $125
        <TABLE>
        MICROSOFT CORP    COM    59491810    125    4,000SH    SOLE
        </TABLE>
        """.encode("latin1")
        meta, rows = parse_13f_text(legacy, {"form": "13F-HR", "filed": "2012-05-14"})
        assert meta["source_format"] == "legacy"
        assert meta["parse_status"] == "ok"
        assert rows[0]["cusip"] == "594918104"
        assert rows[0]["shares_held"] == "4000"
        assert rows[0]["share_type"] == "SH"


class TestXbrlDenominatorSelection:
    def test_excludes_duration_eps_shares_and_prefers_us_gaap(self) -> None:
        facts = [
            # Duration fact (EPS weighted-avg) — MUST be ignored
            {"form": "10-Q", "start": "2014-01-01", "end": "2014-03-31", "filed": "2014-04-24", "val": 9_999_999_999, "concept": "us-gaap:CommonStockSharesOutstanding", "accn": "A0"},
            {"form": "10-Q", "end": "2014-03-31", "filed": "2014-04-24", "val": 8_250_000_000, "concept": "dei:EntityCommonStockSharesOutstanding", "accn": "A1"},
            {"form": "10-Q", "end": "2014-03-31", "filed": "2014-04-24", "val": 8_240_000_000, "concept": "us-gaap:CommonStockSharesOutstanding", "accn": "A2"},
        ]
        res = select_xbrl_denominator(facts, date(2014, 3, 31), date(2015, 3, 31))
        assert res["denominator_status"] == "exact_quarter_end"
        assert res["shares_outstanding"] == 8_240_000_000
        assert res["shares_outstanding_concept"] == "us-gaap:CommonStockSharesOutstanding"

    def test_labels_prior_cover_page_as_proxy(self) -> None:
        facts = [
            {"form": "10-Q", "end": "2014-03-20", "filed": "2014-04-25", "val": 5_000_000_000, "concept": "dei:EntityCommonStockSharesOutstanding", "accn": "B1"},
        ]
        res = select_xbrl_denominator(facts, date(2014, 3, 31), date(2015, 3, 31))
        assert res["denominator_status"] == "prior_date_proxy"
        assert res["denominator_age_days"] == 11

    def test_flags_conflicting_facts_same_date_and_filing(self) -> None:
        facts = [
            {"form": "10-Q", "end": "2014-03-31", "filed": "2014-04-25", "val": 5_000_000_000, "concept": "us-gaap:CommonStockSharesOutstanding", "accn": "C1"},
            {"form": "10-Q", "end": "2014-03-31", "filed": "2014-04-25", "val": 5_001_000_000, "concept": "us-gaap:CommonStockSharesOutstanding", "accn": "C2"},
        ]
        res = select_xbrl_denominator(facts, date(2014, 3, 31), date(2015, 3, 31))
        assert res["denominator_status"] == "conflicting_facts"
        assert res["shares_outstanding"] is None
