"""Unit tests for finding tracked applications by company name."""

from __future__ import annotations

from tailrd.models.application import Application, Status
from tailrd.tracker.lookup import check_companies, company_key, tracked_companies


def _app(
    app_id: int, company: str, status: Status = "applied", role: str = "AI Engineer"
) -> Application:
    return Application(
        id=app_id, company=company, role=role, job_id=f"J{app_id}", jd_hash=f"h{app_id}",
        status=status,
    )  # fmt: skip


def test_company_key_ignores_case_punctuation_and_legal_form() -> None:
    assert company_key("Acme GmbH") == company_key("ACME") == "acme"
    assert company_key("Northwind Analytics Ltd.") == "northwind analytics"
    assert company_key("Foo & Bar Co. KG") == "foo bar"
    assert company_key("GmbH") == "gmbh"  # never collapse to an empty key


def test_check_companies_flags_applied_drafts_and_similar_names() -> None:
    apps = [
        _app(1, "Atira GmbH"),
        _app(2, "Siemens Healthineers AG", role="Data Scientist"),
        _app(3, "Draftco", status="draft"),
        _app(4, "Metabase Inc."),
    ]
    atira, siemens, draft, meta, new = check_companies(
        apps, ["atira", "Siemens", "Draftco SE", "Meta", "Brand New Startup"]
    )
    assert atira.already_applied and [a.id for a in atira.applications] == [1]
    assert not siemens.already_applied and [a.id for a in siemens.similar] == [2]
    assert draft.has_draft and not draft.already_applied
    assert not meta.applications and not meta.similar  # whole words only: Meta != Metabase
    assert not new.applications and not new.similar


def test_tracked_companies_groups_name_variants() -> None:
    listed = tracked_companies([_app(1, "Acme GmbH"), _app(2, "ACME", status="draft")])
    assert len(listed) == 1
    assert listed[0].names == ["ACME", "Acme GmbH"]
    assert listed[0].applied is True
