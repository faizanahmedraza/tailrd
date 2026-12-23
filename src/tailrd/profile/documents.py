"""Local-only additional documents and portal form-fill helpers.

Files here (transcripts, degree certificates, reference letters, work permits, portfolios) and
personal contact fields are strictly local: they never enter `GuardedLlmClient` payloads.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from tailrd.errors import OutputPathError, ProfileValidationError
from tailrd.fsutil import ensure_inside, write_atomic
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.output.naming import sanitize_component
from tailrd.output.writer import letter_needs_edit

ALLOWED_DOC_SUFFIXES = frozenset(
    {".pdf", ".docx", ".doc", ".png", ".jpg", ".jpeg", ".webp", ".txt"}
)
DEFAULT_STAGE_DIR = Path(".playwright-mcp") / "upload"
STAGE_MARKER = ".tailrd-staging"


def default_stage_dir(own_id: str) -> Path:
    """The upload folder; a profile that keeps its own things has its own (next to the main one)."""
    return DEFAULT_STAGE_DIR.with_name(f"upload-{own_id}") if own_id else DEFAULT_STAGE_DIR


_LANG_SUFFIX = re.compile(r"_(de|en)\.pdf$", re.IGNORECASE)


@dataclass(frozen=True)
class AdditionalDoc:
    name: str
    stem: str
    ext: str
    path: Path
    size_bytes: int
    source: str  # "profile" or "extra_docs_dir"


def _scan_dir(folder: Path, source: str, seen: set[str]) -> list[AdditionalDoc]:
    if not folder.is_dir():
        return []
    found: list[AdditionalDoc] = []
    candidates: list[Path] = []
    for entry in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if entry.name.startswith("."):
            continue
        if entry.is_file():
            candidates.append(entry)
        elif entry.is_dir():
            for child in sorted(entry.iterdir(), key=lambda p: p.name.casefold()):
                if not child.name.startswith(".") and child.is_file():
                    candidates.append(child)
    for path in candidates:
        ext = path.suffix.lower()
        if ext not in ALLOWED_DOC_SUFFIXES:
            continue
        key = path.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        try:
            size = path.stat().st_size
        except OSError:
            continue
        found.append(
            AdditionalDoc(
                name=path.name,
                stem=path.stem,
                ext=ext,
                path=path.resolve(),
                size_bytes=size,
                source=source,
            )
        )
    return found


def list_additional_docs(
    profile_docs_dir: Path,
    extra_docs_dir: Path | None = None,
) -> list[AdditionalDoc]:
    """List additional user documents from the active profile and optional TAILRD_EXTRA_DOCS_DIR."""
    seen: set[str] = set()
    docs = _scan_dir(profile_docs_dir, "profile", seen)
    if extra_docs_dir is not None:
        docs.extend(_scan_dir(extra_docs_dir, "extra_docs_dir", seen))
    return docs


def add_additional_doc(profile_docs_dir: Path, source_file: Path) -> Path:
    """Copy a local file into the active profile's `documents/` folder safely."""
    if not source_file.is_file():
        raise ProfileValidationError(f"Document not found: {source_file}")
    ext = source_file.suffix.lower()
    if ext not in ALLOWED_DOC_SUFFIXES:
        allowed = ", ".join(sorted(ALLOWED_DOC_SUFFIXES))
        raise ProfileValidationError(f"Unsupported document type '{ext}'. Allowed: {allowed}.")
    safe_name = f"{sanitize_component(source_file.stem, fallback='document')}{ext}"
    target = ensure_inside(profile_docs_dir, profile_docs_dir / safe_name)
    write_atomic(target, source_file.read_bytes())
    return target


def _link_lookup(profile: Profile) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in profile.contact.links:
        label = item.label.strip().lower()
        url = item.url.strip()
        lower_url = url.lower()
        if "linkedin" in label or "linkedin.com" in lower_url:
            found.setdefault("linkedin", url)
        elif "github" in label or "github.com" in lower_url:
            found.setdefault("github", url)
        elif any(k in label for k in ("portfolio", "website", "web", "blog")):
            found.setdefault("portfolio", url)
    return found


def build_portal_fields(
    profile: Profile,
    *,
    profile_id: str,
    profile_name: str,
    answers: list[AnswerRecord],
    docs: list[AdditionalDoc],
) -> dict[str, object]:
    """Structured active-profile data for local browser form-filling (never sent to Tailrd LLM)."""
    first_name = profile.contact.first_name
    last_name = profile.contact.last_name
    named_links = _link_lookup(profile)
    addr = profile.contact.address
    ext = profile.extras
    per = profile.personal
    return {
        "profile_id": profile_id,
        "profile_name": profile_name,
        "contact": {
            "full_name": profile.contact.full_name,
            "first_name": first_name,
            "last_name": last_name,
            "email": profile.contact.email or "",
            "phone": profile.contact.phone or "",
            "address": {
                "street": addr.street or "",
                "postal_code": addr.postal_code or "",
                "city": addr.city or "",
                "country": addr.country or "",
            },
            "linkedin": named_links.get("linkedin", ""),
            "github": named_links.get("github", ""),
            "portfolio": named_links.get("portfolio", ""),
            "links": [{"label": ln.label, "url": ln.url} for ln in profile.contact.links],
        },
        "extras": {
            "location": ext.location or "",
            "work_authorization": ext.work_authorization or "",
            "eu_work_permit": ext.eu_work_permit or "",
            "relocation": ext.relocation or "",
            "work_mode": ext.work_mode or "",
            "notice_period": ext.notice_period or "",
            "earliest_start": ext.earliest_start or "",
            "salary_expectation": ext.salary_expectation or "",
            "salary_rule": ext.salary_rule or "",
            "permit_expires_on": ext.permit_expires_on.isoformat() if ext.permit_expires_on else "",
            "future_sponsorship": ext.future_sponsorship or "",
            "consent_talent_pool": ext.consent_talent_pool or "",
            "consent_marketing": ext.consent_marketing or "",
            "consent_automated_screening": ext.consent_automated_screening or "",
        },
        "languages": [{"language": lg.language, "level": lg.level} for lg in profile.languages],
        "education": [
            {
                "institution": ed.institution,
                "degree": ed.degree,
                "field": ed.field or "",
                "grade": ed.grade or "",
                "start": f"{ed.start.year}-{ed.start.month:02d}"
                if ed.start and ed.start.month
                else (str(ed.start.year) if ed.start else ""),
                "end": f"{ed.end.year}-{ed.end.month:02d}"
                if ed.end and ed.end.month
                else (str(ed.end.year) if ed.end else ""),
            }
            for ed in profile.education
        ],
        "experience": [
            {
                "company": ex.company,
                "title": ex.title,
                "location": ex.location or "",
                "start": f"{ex.start.year}-{ex.start.month:02d}"
                if ex.start.month
                else str(ex.start.year),
                "end": (f"{ex.end.year}-{ex.end.month:02d}" if ex.end.month else str(ex.end.year))
                if ex.end
                else "present",
                "include": ex.include,
            }
            for ex in profile.experience
        ],
        "personal_optional": {
            "birth_date": per.birth_date.isoformat() if per.birth_date else "",
            "birth_place": per.birth_place or "",
            "nationality": per.nationality or "",
            "marital_status": per.marital_status or "",
            "gender": per.gender or "",
            "pronouns": per.pronouns or "",
            "sexual_orientation": per.sexual_orientation or "",
            "disability": per.disability or "",
            "veteran_status": per.veteran_status or "",
            "race": per.race or "",
            "children_count": per.children_count or "",
        },
        "references": [
            {
                "id": r.id,
                "name": r.name,
                "relationship": r.relationship or "",
                "phone": r.phone or "",
                "email": r.email or "",
            }
            for r in profile.references
        ],
        "saved_answers": [
            {"key": r.question_key, "question": r.question, "answer": r.answer or ""}
            for r in answers
            if r.status == "answered" and r.answer
        ],
        "additional_documents": [
            {
                "name": d.name,
                "stem": d.stem,
                "ext": d.ext,
                "path": str(d.path),
                "size_bytes": d.size_bytes,
                "source": d.source,
            }
            for d in docs
        ],
    }


def find_application_pdfs(run_dir: Path, lang: str = "") -> tuple[Path | None, Path | None]:
    """Locate the CV PDF and cover letter PDF in a generated application's archive folder.

    Matches Tailrd's archive naming (`<Person>_CV_<Role>[_EN].pdf`, `<Person>_CoverLetter_...`)
    and older `CV_<...>.pdf` names. Only `run_dir` is searched: the company folder above it holds
    the latest run of *any* role there, which could be the wrong CV. A bilingual run needs `lang`.
    """
    if not run_dir.is_dir():
        return None, None
    want = lang.strip().lower()

    def _is_kind(name: str, kind: str) -> bool:
        low = name.lower()
        if kind == "cv":
            return low.startswith("cv_") or "_cv_" in low or "_cv." in low
        return low.startswith("coverletter_") or "_coverletter_" in low or "_coverletter." in low

    def _pick(kind: str) -> Path | None:
        matches = sorted(
            p
            for p in run_dir.iterdir()
            if p.is_file() and p.suffix.lower() == ".pdf" and _is_kind(p.name, kind)
        )
        if not matches:
            return None
        by_lang = {
            m.group(1).lower(): path
            for path in matches
            if (m := _LANG_SUFFIX.search(path.name)) is not None
        }
        if want:
            # Untagged files come from a single-language run: they are the only choice there.
            return by_lang.get(want) or (None if by_lang else matches[0])
        if len(by_lang) > 1:
            langs = " or ".join(f"--lang {code}" for code in sorted(by_lang))
            raise ProfileValidationError(
                f"This application has documents in several languages; pass {langs}."
            )
        return matches[0]

    return _pick("cv"), _pick("letter")


def _select_docs(
    docs: list[AdditionalDoc],
    doc_queries: list[str] | None,
    include_all_docs: bool,
) -> list[AdditionalDoc]:
    if include_all_docs:
        return list(docs)
    if not doc_queries:
        return []
    wanted = [q.strip().casefold() for q in doc_queries if q.strip()]
    selected: list[AdditionalDoc] = []
    for d in docs:
        hay = d.name.casefold()
        if any(q in hay for q in wanted):
            selected.append(d)
    return selected


def stage_upload_files(
    run_dir: Path,
    staging_dir: Path,
    *,
    workspace_root: Path | None = None,
    lang: str = "",
    docs: list[AdditionalDoc] | None = None,
    doc_queries: list[str] | None = None,
    include_all_docs: bool = False,
) -> dict[str, object]:
    """Copy an application's PDFs and selected additional docs into a workspace-local staging dir."""
    target_dir = _staging_target(staging_dir, workspace_root)
    cv_src, letter_src = find_application_pdfs(run_dir, lang=lang)
    if cv_src is None:
        which = f" in language '{lang}'" if lang.strip() else ""
        raise ProfileValidationError(f"No generated CV PDF{which} found in {run_dir}.")
    if target_dir.exists():
        _wipe_staging_dir(target_dir, workspace_root)
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / STAGE_MARKER).write_text("Temporary Tailrd upload staging folder.\n", "utf-8")

    cv_dst = target_dir / cv_src.name
    shutil.copy2(cv_src, cv_dst)
    cv_staged = str(cv_dst.resolve())
    letter_staged: str | None = None
    letter_warning: str | None = None
    if letter_src is not None:
        letter_dst = target_dir / letter_src.name
        shutil.copy2(letter_src, letter_dst)
        letter_staged = str(letter_dst.resolve())
        if letter_needs_edit(run_dir, letter_src.stem):
            letter_warning = (
                "This cover letter is only a plain template, not ready to send. "
                "Write it again (tailrd job letter <id>) or edit it first."
            )

    staged_docs: list[dict[str, str]] = []
    for doc in _select_docs(docs or [], doc_queries, include_all_docs):
        dst = target_dir / doc.name
        shutil.copy2(doc.path, dst)
        staged_docs.append({"name": doc.name, "path": str(dst.resolve())})

    return {
        "staging_dir": str(target_dir.resolve()),
        "cv_pdf": cv_staged,
        "letter_pdf": letter_staged,
        "letter_warning": letter_warning,
        "additional_documents": staged_docs,
    }


def clean_staged_files(staging_dir: Path, *, workspace_root: Path | None = None) -> int:
    """Remove all temporarily staged upload files and return the count deleted."""
    target_dir = _staging_target(staging_dir, workspace_root)
    if not target_dir.exists():
        return 0
    count = sum(1 for p in target_dir.rglob("*") if p.is_file() and p.name != STAGE_MARKER)
    _wipe_staging_dir(target_dir, workspace_root)
    return count


def _staging_target(staging_dir: Path, workspace_root: Path | None) -> Path:
    root = (workspace_root or Path.cwd()).resolve()
    target_dir = ensure_inside(
        root, staging_dir if staging_dir.is_absolute() else root / staging_dir
    )
    if target_dir == root:
        raise OutputPathError("Staging directory must be a subfolder inside the workspace.")
    return target_dir


def _wipe_staging_dir(target_dir: Path, workspace_root: Path | None) -> None:
    """Delete a staging folder, but only the default one, one Tailrd created (marker file) or an
    empty one: guards against `--dest src` or similar wiping real project folders."""
    if not target_dir.is_dir():
        raise OutputPathError(f"Staging path is not a folder: {target_dir}")
    default_dir = ((workspace_root or Path.cwd()) / DEFAULT_STAGE_DIR).resolve()
    is_ours = target_dir == default_dir or (target_dir / STAGE_MARKER).is_file()
    if not is_ours and any(target_dir.iterdir()):
        raise OutputPathError(
            f"Refusing to clear {target_dir}: it is not a Tailrd staging folder. "
            "Pick an empty or new folder for --dest."
        )
    shutil.rmtree(target_dir)
