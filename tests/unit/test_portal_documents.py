"""Unit tests for local additional documents, portal-fields builder, and upload staging."""

from __future__ import annotations

from pathlib import Path

import pytest

from tailrd.errors import OutputPathError, ProfileValidationError
from tailrd.models.profile import (
    Address,
    AnswerRecord,
    Contact,
    Extras,
    Link,
    Personal,
    Profile,
)
from tailrd.profile.documents import (
    add_additional_doc,
    build_portal_fields,
    clean_staged_files,
    find_application_pdfs,
    list_additional_docs,
    stage_upload_files,
)


def _synthetic_profile() -> Profile:
    return Profile(
        contact=Contact(
            full_name="Ada Example",
            email="ada@example.test",
            phone="+49 89 5550100",
            address=Address(
                street="Sample Str. 1", postal_code="80331", city="Munich", country="Germany"
            ),
            links=[
                Link(label="LinkedIn", url="https://linkedin.com/in/ada-example"),
                Link(label="GitHub", url="https://github.com/ada-example"),
                Link(label="Portfolio", url="https://ada.example.test"),
            ],
        ),
        extras=Extras(
            location="Munich, Germany",
            work_authorization="EU citizen",
            work_mode="Willing to work 4 days a week onsite",
            notice_period="1 month",
            salary_expectation="80000 EUR",
        ),
        personal=Personal(nationality="German", gender="female"),
    )


def test_list_and_add_additional_docs(tmp_path: Path) -> None:
    prof_docs = tmp_path / "profile_docs"
    extra_docs = tmp_path / "extra_docs"
    extra_docs.mkdir()

    src_pdf = tmp_path / "Master Transcript.pdf"
    src_pdf.write_bytes(b"%PDF-1.4 sample")
    saved = add_additional_doc(prof_docs, src_pdf)
    assert saved.is_file()

    (extra_docs / "Reference_Letter.pdf").write_bytes(b"%PDF-1.4 ref")
    (extra_docs / ".hidden.pdf").write_bytes(b"skip")
    (extra_docs / "ignored.exe").write_bytes(b"skip")

    docs = list_additional_docs(prof_docs, extra_docs)
    names = [d.name for d in docs]
    assert saved.name in names
    assert "Reference_Letter.pdf" in names
    assert ".hidden.pdf" not in names
    assert "ignored.exe" not in names

    bad = tmp_path / "script.sh"
    bad.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        add_additional_doc(prof_docs, bad)


def test_build_portal_fields_includes_contact_links_extras_and_docs(tmp_path: Path) -> None:
    prof = _synthetic_profile()
    doc_file = tmp_path / "Transcript.pdf"
    doc_file.write_bytes(b"%PDF-1.4")
    docs = list_additional_docs(tmp_path)
    answers = [
        AnswerRecord(
            id="ans-1",
            question_key="relocate",
            question="Willing to relocate?",
            answer="Yes within Germany",
            status="answered",
            save_to_profile=True,
        )
    ]

    data = build_portal_fields(
        prof,
        profile_id="default",
        profile_name="My profile",
        answers=answers,
        docs=docs,
    )
    contact = data["contact"]
    assert isinstance(contact, dict)
    assert contact["first_name"] == "Ada"
    assert contact["last_name"] == "Example"
    assert contact["email"] == "ada@example.test"
    assert contact["linkedin"] == "https://linkedin.com/in/ada-example"
    assert contact["github"] == "https://github.com/ada-example"
    assert contact["portfolio"] == "https://ada.example.test"

    extras = data["extras"]
    assert isinstance(extras, dict)
    assert extras["salary_expectation"] == "80000 EUR"
    assert extras["work_mode"] == "Willing to work 4 days a week onsite"

    extra_docs_out = data["additional_documents"]
    assert isinstance(extra_docs_out, list)
    assert len(extra_docs_out) == 1


def test_stage_and_clean_upload_files(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    run_dir = tmp_path / "external_link_dir" / "Acme" / "AI-Engineer"
    run_dir.mkdir(parents=True)
    (run_dir / "Ada_Example_CV_AI-Engineer_EN.pdf").write_bytes(b"%PDF-cv-en")
    (run_dir / "Ada_Example_CV_AI-Engineer_DE.pdf").write_bytes(b"%PDF-cv-de")
    (run_dir / "Ada_Example_CoverLetter_AI-Engineer_EN.pdf").write_bytes(b"%PDF-letter-en")

    extra_dir = tmp_path / "extra"
    extra_dir.mkdir()
    (extra_dir / "Degree_Certificate.pdf").write_bytes(b"%PDF-cert")
    (extra_dir / "Transcript.pdf").write_bytes(b"%PDF-transcript")
    docs = list_additional_docs(extra_dir)

    cv, letter = find_application_pdfs(run_dir, lang="en")
    assert cv is not None and cv.name == "Ada_Example_CV_AI-Engineer_EN.pdf"
    assert letter is not None and letter.name == "Ada_Example_CoverLetter_AI-Engineer_EN.pdf"

    staged = stage_upload_files(
        run_dir,
        Path(".playwright-mcp") / "upload",
        workspace_root=workspace,
        lang="en",
        docs=docs,
        doc_queries=["certificate"],
    )
    assert staged["cv_pdf"] is not None
    assert Path(str(staged["cv_pdf"])).is_file()
    assert Path(str(staged["letter_pdf"])).is_file()
    staged_docs = staged["additional_documents"]
    assert isinstance(staged_docs, list)
    assert len(staged_docs) == 1
    assert staged_docs[0]["name"] == "Degree_Certificate.pdf"

    removed = clean_staged_files(Path(".playwright-mcp") / "upload", workspace_root=workspace)
    assert removed == 3
    assert not (workspace / ".playwright-mcp" / "upload").exists()

    with pytest.raises(OutputPathError):
        stage_upload_files(run_dir, Path("../escape"), workspace_root=workspace)


def test_contact_first_and_last_name_sync() -> None:
    from tailrd.profile.edit import set_value, update_item

    # Legacy full_name-only profile auto-splits on last space.
    legacy = Contact(full_name="Mary Jane Watson")
    assert legacy.first_name == "Mary Jane"
    assert legacy.last_name == "Watson"
    assert legacy.full_name == "Mary Jane Watson"

    # Explicit first_name + last_name recompute full_name cleanly.
    explicit = Contact(first_name="Mary", last_name="Jane Watson")
    assert explicit.first_name == "Mary"
    assert explicit.last_name == "Jane Watson"
    assert explicit.full_name == "Mary Jane Watson"

    # Editing via set_value / update_item keeps full_name and parts in sync.
    prof = Profile(contact=explicit)
    edited = set_value(prof, "contact.first_name", "Ada")
    assert edited.contact.first_name == "Ada"
    assert edited.contact.last_name == "Jane Watson"
    assert edited.contact.full_name == "Ada Jane Watson"

    edited2 = update_item(edited, "contact", {"first_name": "Ada Marie", "last_name": "Lovelace"})
    assert edited2.contact.first_name == "Ada Marie"
    assert edited2.contact.last_name == "Lovelace"
    assert edited2.contact.full_name == "Ada Marie Lovelace"

    edited3 = set_value(edited2, "contact.full_name", "Grace Hopper")
    assert edited3.contact.first_name == "Grace"
    assert edited3.contact.last_name == "Hopper"
    assert edited3.contact.full_name == "Grace Hopper"


def test_staging_never_wipes_a_real_project_folder(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    code_dir = workspace / "src"
    code_dir.mkdir(parents=True)
    keep = code_dir / "keep.py"
    keep.write_text("x = 1\n", encoding="utf-8")
    run_dir = tmp_path / "Acme" / "Role"
    run_dir.mkdir(parents=True)
    (run_dir / "Ada_Example_CV_Role.pdf").write_bytes(b"%PDF-cv")

    with pytest.raises(OutputPathError):
        stage_upload_files(run_dir, Path("src"), workspace_root=workspace)
    with pytest.raises(OutputPathError):
        clean_staged_files(Path("src"), workspace_root=workspace)
    assert keep.is_file()

    # A custom folder Tailrd created itself (marker file) can be restaged and cleaned.
    custom = Path("tmp-upload")
    stage_upload_files(run_dir, custom, workspace_root=workspace)
    stage_upload_files(run_dir, custom, workspace_root=workspace)
    assert clean_staged_files(custom, workspace_root=workspace) == 1
    assert not (workspace / custom).exists()


def test_find_application_pdfs_never_guesses_role_or_language(tmp_path: Path) -> None:
    company = tmp_path / "Acme"
    run_dir = company / "Data-Engineer"
    run_dir.mkdir(parents=True)
    # Upload-ready copies in the company folder belong to whichever role ran last there.
    (company / "CV_Ada_Example.pdf").write_bytes(b"%PDF-other-role")
    assert find_application_pdfs(run_dir) == (None, None)
    with pytest.raises(ProfileValidationError):
        stage_upload_files(run_dir, Path("up"), workspace_root=tmp_path)

    (run_dir / "Ada_Example_CV_Data-Engineer_DE.pdf").write_bytes(b"%PDF-de")
    (run_dir / "Ada_Example_CV_Data-Engineer_EN.pdf").write_bytes(b"%PDF-en")
    with pytest.raises(ProfileValidationError, match="--lang de or --lang en"):
        find_application_pdfs(run_dir)
    cv, _ = find_application_pdfs(run_dir, lang="DE")
    assert cv is not None and cv.name.endswith("_DE.pdf")
    assert find_application_pdfs(run_dir, lang="fr") == (None, None)

    single = company / "Analyst"
    single.mkdir()
    (single / "Ada_Example_CV_Analyst.pdf").write_bytes(b"%PDF-single")
    cv, letter = find_application_pdfs(single, lang="en")
    assert cv is not None and cv.name == "Ada_Example_CV_Analyst.pdf" and letter is None


def test_portal_fields_include_references() -> None:
    from tailrd.models.profile import Personal, Reference

    profile = Profile(
        contact=Contact(full_name="Ada Lovelace"),
        personal=Personal(pronouns="He/Him"),
        references=[
            Reference(
                id="ref-1",
                name="Charles Babbage",
                relationship="Research collaborator",
                phone="+44 20 7946 0011",
                email="charles@example.org",
            )
        ],
    )
    fields = build_portal_fields(
        profile, profile_id="default", profile_name="Default", answers=[], docs=[]
    )
    assert fields["personal_optional"]["pronouns"] == "He/Him"  # type: ignore[index]
    assert fields["references"] == [
        {
            "id": "ref-1",
            "name": "Charles Babbage",
            "relationship": "Research collaborator",
            "phone": "+44 20 7946 0011",
            "email": "charles@example.org",
        }
    ]
