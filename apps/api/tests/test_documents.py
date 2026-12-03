"""Grounded generation, citations and the fact check (doc 06 jobs 4 and 5)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.applications.models import ApplicationDocument
from app.documents.facts import (
    Fact,
    build_facts,
    cited_ids,
    render_fact_block,
    strip_citations,
)
from app.documents.generate import check_citations, fact_check
from app.documents.render import render_cover_letter_pdf, render_cv_pdf, tex_escape
from app.documents.schemas import (
    Claim,
    FactCheckResult,
    GeneratedCoverLetter,
    GeneratedCv,
)
from app.documents.service import (
    claims_from_markdown,
    cover_letter_to_markdown,
    cv_to_markdown,
    documents_hash,
)
from app.llm.base import LLMError, LLMResult
from app.profiles.models import (
    CandidateProfile,
    Education,
    Experience,
    Project,
)


def doc(kind: str, version: int, content: str) -> ApplicationDocument:
    """A real ApplicationDocument, unattached to any session."""
    return ApplicationDocument(
        id=uuid.uuid4(), kind=kind, version=version, content_md=content
    )


def sample_facts() -> list[Fact]:
    """Real ORM objects, built in memory so no session is needed."""
    profile = CandidateProfile(
        headline="Junior Backend Engineer",
        summary="Builds Python APIs.",
        location_country="ET",
        years_experience=Decimal("3"),
        seniority="junior",
    )
    experience = Experience(
        id=uuid.uuid4(),
        title="Backend Engineer",
        company="Nova Systems",
        start_date=date(2023, 3, 1),
        bullets=["Built FastAPI services handling 50k requests per day"],
    )
    project = Project(
        id=uuid.uuid4(), name="E-Receipt", description="Receipts app", tech=["React"]
    )
    education = Education(id=uuid.uuid4(), institution="AAU", degree="BSc", end_year=2022)
    return build_facts(
        profile,
        experiences=[experience],
        projects=[project],
        educations=[education],
        skills=["Python", "FastAPI"],
    )


# -- the fact list ---------------------------------------------------------

def test_facts_are_numbered_from_one_without_gaps() -> None:
    facts = sample_facts()
    assert [f.id for f in facts] == [f"F{i + 1}" for i in range(len(facts))]
    assert all(f.text for f in facts)


def test_every_profile_section_becomes_a_fact() -> None:
    kinds = {f.kind for f in sample_facts()}
    assert kinds >= {"profile", "experience", "project", "education", "skill"}


def test_an_open_ended_role_reads_as_to_present() -> None:
    facts = sample_facts()
    text = render_fact_block(facts)
    assert "to present" in text
    assert "Nova Systems" in text


def test_an_empty_profile_yields_no_facts() -> None:
    facts = build_facts(
        CandidateProfile(), experiences=[], projects=[], educations=[], skills=[]
    )
    assert facts == []


# -- citations -------------------------------------------------------------

def test_citations_are_parsed_and_stripped() -> None:
    line = "Built FastAPI services handling 50k requests per day [F4, F7]."
    assert cited_ids(line) == ["F4", "F7"]
    assert strip_citations(line) == "Built FastAPI services handling 50k requests per day."


def test_stripping_leaves_no_double_spaces_or_stray_punctuation() -> None:
    assert strip_citations("Did a thing [F1] and another [F2].") == (
        "Did a thing and another."
    )


def test_duplicate_citations_collapse() -> None:
    assert cited_ids("a [F1] b [F2,F1] c [F1]") == ["F1", "F2"]


# -- deterministic citation check -----------------------------------------

def test_a_claim_with_no_citation_is_unsupported() -> None:
    """The commonest hallucination shape, and it needs no model to catch."""
    claims = check_citations(["Led a team of twelve engineers."], sample_facts())
    assert claims[0].verdict == "unsupported"
    assert claims[0].note is not None and "No fact cited" in claims[0].note


def test_a_claim_citing_a_nonexistent_fact_is_unsupported() -> None:
    claims = check_citations(["Scaled to a million users [F99]."], sample_facts())
    assert claims[0].verdict == "unsupported"
    assert claims[0].note is not None and "F99" in claims[0].note


def test_a_claim_citing_a_real_fact_passes_the_first_gate() -> None:
    claims = check_citations(["Built FastAPI services [F6]."], sample_facts())
    assert claims[0].verdict == "supported"
    assert claims[0].facts == ["F6"]


# -- the model pass --------------------------------------------------------

class CheckModel:
    def __init__(self, verdicts: list[str] | None = None, fail: bool = False) -> None:
        self.verdicts = verdicts or []
        self.fail = fail
        self.calls = 0

    async def complete(self, **kw: Any) -> LLMResult:  # pragma: no cover
        raise AssertionError("json path only")

    async def complete_json(
        self, *, model: str, prompt: str, schema: dict[str, Any], system: str | None = None
    ) -> LLMResult:
        self.calls += 1
        if self.fail:
            raise LLMError("fact check backend down")
        import json

        claims = [
            {"text": f"claim {i}", "facts": [], "verdict": v}
            for i, v in enumerate(self.verdicts)
        ]
        return LLMResult(text=json.dumps({"claims": claims}), model=model)

    async def embed(self, **kw: Any) -> Any:  # pragma: no cover
        raise AssertionError("not used")

    async def aclose(self) -> None:
        return None


async def test_the_model_can_downgrade_a_cited_claim() -> None:
    """Citing a real fact is not enough: the fact has to actually say it."""
    from app.llm.gateway import LLMGateway

    model = CheckModel(verdicts=["unsupported"])
    result = await fact_check(
        LLMGateway(provider=model),
        claims=["Grew revenue by 40 percent [F1]."],
        facts=sample_facts(),
    )
    assert result.claims[0].verdict == "unsupported"
    assert not result.is_clean


async def test_a_failed_fact_check_flags_rather_than_passes() -> None:
    """Silently approving an unchecked claim is the one outcome to avoid."""
    from app.llm.gateway import LLMGateway

    result = await fact_check(
        LLMGateway(provider=CheckModel(fail=True)),
        claims=["Built FastAPI services [F6]."],
        facts=sample_facts(),
    )
    assert result.claims[0].verdict == "unsupported"
    assert result.claims[0].note is not None
    assert "review" in result.claims[0].note.lower()


async def test_claims_the_deterministic_pass_rejected_never_reach_the_model() -> None:
    from app.llm.gateway import LLMGateway

    model = CheckModel(verdicts=[])
    await fact_check(
        LLMGateway(provider=model),
        claims=["No citation at all here."],
        facts=sample_facts(),
    )
    assert model.calls == 0


# -- markdown and claims ---------------------------------------------------

def test_cv_markdown_keeps_citations_for_the_review_screen() -> None:
    md = cv_to_markdown(
        GeneratedCv(
            headline="Junior Backend Engineer",
            summary="Builds Python APIs [F1].",
            experience_bullets=["Built FastAPI services [F6]."],
            project_bullets=["E-Receipt with React [F8]."],
            skills=["Python", "FastAPI"],
        )
    )
    assert "[F6]" in md
    assert "## Experience" in md


def test_headings_and_short_lines_are_not_treated_as_claims() -> None:
    md = (
        "# Title\n\nBuilds Python APIs [F1].\n\n"
        "## Experience\n\n- Short\n- Built FastAPI services [F6]."
    )
    claims = claims_from_markdown(md)
    assert "# Title" not in claims
    assert "## Experience" not in claims
    assert "Short" not in claims
    assert any("FastAPI" in c for c in claims)


def test_cover_letter_markdown_joins_paragraphs() -> None:
    md = cover_letter_to_markdown(
        GeneratedCoverLetter(
            paragraphs=["First para [F1].", "  ", "Second para [F2]."]
        )
    )
    assert md == "First para [F1].\n\nSecond para [F2]."


# -- the approval hash -----------------------------------------------------

def test_the_hash_is_stable_and_order_independent() -> None:
    a = doc("cv", 1, "content a")
    b = doc("cover_letter", 1, "content b")
    assert documents_hash([a, b]) == documents_hash([b, a])


def test_editing_content_changes_the_hash() -> None:
    """This is what makes doc 02 rule 2 work."""
    before = documents_hash([doc("cv", 1, "original")])
    after = documents_hash([doc("cv", 2, "edited")])
    assert before != after


def test_a_version_bump_alone_changes_the_hash() -> None:
    a = documents_hash([doc("cv", 1, "same text")])
    b = documents_hash([doc("cv", 2, "same text")])
    assert a != b


def test_the_hash_is_long_enough_to_be_a_real_digest() -> None:
    assert len(documents_hash([doc("cv", 1, "x")])) == 64


# -- rendering -------------------------------------------------------------

def test_a_cv_renders_to_a_real_pdf() -> None:
    pdf, renderer = render_cv_pdf(
        {
            "name": "Kahsay Kinfe",
            "headline": "Junior Backend Engineer",
            "contact": "Addis Ababa",
            "summary": "Builds Python APIs.",
            "experience_bullets": ["Built FastAPI services."],
            "project_bullets": [],
            "educations": [],
            "skills": ["Python"],
        }
    )
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000
    assert renderer in ("weasyprint", "latex")


def test_a_cover_letter_renders_to_a_real_pdf() -> None:
    pdf, _ = render_cover_letter_pdf(
        {
            "name": "Kahsay Kinfe",
            "headline": "",
            "contact": "Addis Ababa",
            "company": "Acme",
            "job_title": "Backend Engineer",
            "paragraphs": ["I am applying for this role."],
        }
    )
    assert pdf.startswith(b"%PDF-")


def test_html_in_profile_text_cannot_inject_into_the_pdf() -> None:
    """Template autoescaping: a CV field is user text, not markup."""
    pdf, _ = render_cv_pdf(
        {
            "name": "<script>alert(1)</script>",
            "headline": "",
            "contact": "",
            "summary": "",
            "experience_bullets": ["<b>bold</b> attempt"],
            "project_bullets": [],
            "educations": [],
            "skills": [],
        }
    )
    assert pdf.startswith(b"%PDF-")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("100%", r"100\%"), ("C#", r"C\#"), ("a_b", r"a\_b"), ("{x}", r"\{x\}")],
)
def test_tex_escaping(raw: str, expected: str) -> None:
    assert tex_escape(raw) == expected


def test_fact_check_result_helpers() -> None:
    clean = FactCheckResult(
        claims=[Claim(text="a", facts=["F1"], verdict="supported")]
    )
    assert clean.is_clean
    dirty = FactCheckResult(
        claims=[Claim(text="a", facts=[], verdict="unsupported")]
    )
    assert not dirty.is_clean
    assert len(dirty.unsupported) == 1


def test_the_country_fact_is_unambiguous() -> None:
    """Regression: "Based in ET" was rendered by a model as "Eastern Time"."""
    facts = build_facts(
        CandidateProfile(location_country="ET"),
        experiences=[],
        projects=[],
        educations=[],
        skills=[],
    )
    text = render_fact_block(facts)
    assert "Ethiopia" in text
    assert "country code ET" in text


def test_generation_schemas_reject_an_empty_reply() -> None:
    """A section schema must not be satisfiable by returning nothing.

    With default_factory=list an empty object validates, so the gateway's
    retry never fires: the cover letter came back with zero paragraphs in
    three seconds for exactly that reason.
    """
    import pydantic

    from app.documents.schemas import (
        GeneratedCvExperience,
        GeneratedCvSkills,
    )

    for cls in (GeneratedCoverLetter, GeneratedCvExperience, GeneratedCvSkills):
        with pytest.raises(pydantic.ValidationError):
            cls.model_validate({})


def test_a_repeated_subject_is_not_listed_twice() -> None:
    """Extraction puts "BSc Software Engineering" in degree and repeats the
    subject in field, which read as a duplicate in the fact list."""
    facts = build_facts(
        CandidateProfile(),
        experiences=[],
        projects=[],
        educations=[
            Education(
                id=uuid.uuid4(),
                degree="BSc Software Engineering",
                field="Software Engineering",
                institution="AAU",
                end_year=2022,
            )
        ],
        skills=[],
    )
    text = render_fact_block(facts)
    assert text.count("Software Engineering") == 1
    assert "AAU" in text


# -- the overlap shortcut --------------------------------------------------
#
# Asked about a claim quoting its cited fact almost verbatim, a 3B model still
# answered "unsupported". A false positive here makes Approve unreachable, so
# claims already covered by their facts never reach the model.

def test_a_claim_covered_by_its_fact_needs_no_model() -> None:
    from app.documents.generate import overlap_supported

    fact = "Summary: Backend engineer with 3 years building Python APIs and data services."
    assert overlap_supported(
        "Backend engineer with 3 years building Python APIs and data services [F2].",
        [fact],
    )
    assert overlap_supported(
        "Software Engineering Intern at Zemen Tech [F7]",
        ["Software Engineering Intern at Zemen Tech from 2022-06-01 to 2023-02-01"],
    )


def test_an_invented_claim_is_not_waved_through_by_overlap() -> None:
    from app.documents.generate import overlap_supported

    fact = "Summary: Backend engineer with 3 years building Python APIs."
    assert not overlap_supported(
        "Led a team of twelve engineers and grew revenue 40 percent [F2]", [fact]
    )
    assert not overlap_supported("Experienced senior architect with 10 years [F2]", [fact])


def test_overlap_ignores_citations_and_filler_words() -> None:
    from app.documents.generate import overlap_supported

    fact = "Project Transit Tracker: realtime bus tracking with Python and Redis"
    assert overlap_supported(
        "Transit Tracker, realtime bus tracking with Python and Redis [F9]", [fact]
    )


def test_overlap_with_no_facts_is_not_supported() -> None:
    from app.documents.generate import overlap_supported

    assert not overlap_supported("Anything at all [F1]", [])
    assert not overlap_supported("[F1]", ["some fact"])


async def test_a_claim_needing_judgement_is_asked_about_on_its_own() -> None:
    """One call per claim: the earlier version mapped a list of verdicts back
    by position, which misaligned whenever the model returned a different count.
    """
    from app.llm.gateway import LLMGateway

    class OneAtATime:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        async def complete(self, **kw: Any) -> LLMResult:  # pragma: no cover
            raise AssertionError("json path only")

        async def complete_json(
            self, *, model: str, prompt: str, schema: dict[str, Any], system: str | None = None
        ) -> LLMResult:
            self.prompts.append(prompt)
            assert set(schema.get("properties", {})) == {"supported", "reason"}
            return LLMResult(
                text='{"supported": false, "reason": "the facts do not say this"}',
                model=model,
            )

        async def embed(self, **kw: Any) -> Any:  # pragma: no cover
            raise AssertionError("not used")

        async def aclose(self) -> None:
            return None

    model = OneAtATime()
    facts = sample_facts()
    result = await fact_check(
        LLMGateway(provider=model),
        claims=[
            "Led a team of twelve engineers [F1]",
            "Grew revenue by 40 percent [F2]",
        ],
        facts=facts,
    )
    # One call per uncertain claim, and each prompt carries a single claim.
    assert len(model.prompts) == 2
    assert all(p.count("Claim:") == 1 for p in model.prompts)
    assert all(c.verdict == "unsupported" for c in result.claims)
