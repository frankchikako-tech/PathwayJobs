"""Employer Talent Intelligence (Phase 3.2) — matches a specific
candidate's already-aggregated, already-privacy-scoped evidence
(`students/evidence.py`, Phase 3.0/3.1) against one specific opportunity's
required/preferred skills (`opportunities.Opportunity.required_skills`/
`preferred_skills`, unused for matching since Phase 2.3), and lets an
employer compare a handful of candidates for the same opportunity
side-by-side.

Deliberately not a new model, not a score, not a ranking. Every value here
is either a plain count/label or a direct reference back to an existing
evidence item. See ARCHITECTURE.md's "Employer Talent Intelligence" for
the full design rationale — in particular, why this reuses
`build_evidence_profile()` directly rather than re-deriving its own
privacy rules.
"""

from dataclasses import dataclass

from .evidence import build_evidence_profile

MAX_COMPARISON_CANDIDATES = 5


class EvidenceState:
    """A deliberately small, deterministic vocabulary — never a numeric
    score. Ranked only so multiple evidence items for the same skill can
    be collapsed to the single highest state for display in the
    requirement row (the full item list is still always shown alongside
    it — see Section 62 of the Phase 3.2 brief: never collapse multiple
    items into just one label with no explanation)."""

    NONE = "none"
    CLAIMED = "claimed"
    DEMONSTRATED = "demonstrated"
    EMPLOYER_CONFIRMED = "employer_confirmed"
    INDEPENDENTLY_VERIFIED = "independently_verified"

    LABELS = {
        NONE: "No evidence",
        CLAIMED: "Claimed",
        DEMONSTRATED: "Demonstrated",
        EMPLOYER_CONFIRMED: "Employer confirmed",
        INDEPENDENTLY_VERIFIED: "Independently verified",
    }

    RANK = {
        NONE: 0,
        CLAIMED: 1,
        DEMONSTRATED: 2,
        EMPLOYER_CONFIRMED: 3,
        INDEPENDENTLY_VERIFIED: 4,
    }

    # The floor below which evidence doesn't yet count as "the platform
    # observed this happen" — used only for the requirement-coverage
    # summary (Section 34), never to compute a score.
    DEMONSTRATED_OR_BETTER = {DEMONSTRATED, EMPLOYER_CONFIRMED, INDEPENDENTLY_VERIFIED}


@dataclass
class EvidenceItem:
    """One concrete evidence record supporting one skill. `detail_url` is
    always `None` in this phase — there is no dedicated per-item detail
    route yet (see ARCHITECTURE.md's Open Decisions); the item's own
    fields are already the detail, matching the brief's "reveal the
    underlying evidence" requirement without inventing a new page."""

    source: str
    source_label: str
    title: str
    state: str
    state_label: str
    detail: str
    date: object
    verification_level: str | None
    verification_label: str | None


@dataclass
class RequirementRow:
    skill_name: str
    priority: str  # "required" | "preferred"
    state: str
    state_label: str
    items: list


@dataclass
class EvidenceMatrix:
    opportunity_id: int
    opportunity_title: str
    student_id: int
    student_username: str
    requirements: list  # [RequirementRow, ...]
    evidence_sources: dict
    investigate: list  # [str, ...] — deterministic decision-support notes
    summary: dict


def _state_from_verification(default_state, verification):
    """`verification` is the Phase 3.1 badge already attached to a
    students/evidence.py card (`{level, level_label, explanation,
    verified_at}`) — never re-derived here. A stored verification can
    only ever raise the state shown, never lower it below what the card's
    own existence already implies."""
    level = verification["level"]
    if level == "independently_verified":
        return EvidenceState.INDEPENDENTLY_VERIFIED
    if level == "employer_confirmed":
        return EvidenceState.EMPLOYER_CONFIRMED
    return default_state


def _skill_evidence_index(evidence_profile):
    """{skill_name_lower: [EvidenceItem, ...]}, built once from the
    evidence profile dict already computed for this (student, viewer)
    pair — never a second database query per skill or per evidence
    source (see the Phase 3.2 brief's explicit N+1 warning). This is the
    one place "what evidence supports this skill" is answered — reused
    identically by the single-candidate view and the comparison view."""
    index = {}

    def add(skill_name, item):
        index.setdefault(skill_name.lower(), []).append(item)

    profile = evidence_profile["profile"]

    for skill in profile["skills"]:
        add(
            skill["name"],
            EvidenceItem(
                source="student_skill",
                source_label="Self-declared",
                title=skill["name"],
                state=EvidenceState.CLAIMED,
                state_label=EvidenceState.LABELS[EvidenceState.CLAIMED],
                detail=f"Self-reported proficiency: {skill['proficiency']}",
                date=None,
                verification_level=None,
                verification_label=None,
            ),
        )

    # Projects/self-reported experience are self-declared claims, never
    # promoted to "demonstrated" here — see ARCHITECTURE.md's "Projects
    # are self-declared unless another platform record supports them."
    # No link exists in this codebase between a self-reported Project/
    # Experience and a real ExperienceParticipation (deliberately, since
    # Phase 2.8), so there is nothing to promote them with.
    for project in profile["projects"]:
        for skill in project.skills_used.all():
            add(
                skill.name,
                EvidenceItem(
                    source="project",
                    source_label="Self-declared",
                    title=project.title,
                    state=EvidenceState.CLAIMED,
                    state_label=EvidenceState.LABELS[EvidenceState.CLAIMED],
                    detail=f'Project: "{project.title}"',
                    date=None,
                    verification_level=None,
                    verification_label=None,
                ),
            )

    for experience in profile["experiences"]:
        for skill in experience.skills_used.all():
            add(
                skill.name,
                EvidenceItem(
                    source="self_reported_experience",
                    source_label="Self-declared",
                    title=experience.job_title,
                    state=EvidenceState.CLAIMED,
                    state_label=EvidenceState.LABELS[EvidenceState.CLAIMED],
                    detail=(
                        f"Listed work history: {experience.job_title} at {experience.organization}"
                    ),
                    date=None,
                    verification_level=None,
                    verification_label=None,
                ),
            )

    for card in evidence_profile["assessments"]:
        state = _state_from_verification(EvidenceState.DEMONSTRATED, card["verification"])
        detail = card["status_label"]
        if card["percentage"] is not None:
            detail += f" — {card['percentage']}%"
        for skill_name in card["skills"]:
            add(
                skill_name,
                EvidenceItem(
                    source="assessment",
                    source_label=card["source_label"],
                    title=card["title"],
                    state=state,
                    state_label=EvidenceState.LABELS[state],
                    detail=detail,
                    date=card["completed_at"],
                    verification_level=card["verification"]["level"],
                    verification_label=card["verification"]["level_label"],
                ),
            )

    for card in evidence_profile["experiences"]:
        state = _state_from_verification(EvidenceState.DEMONSTRATED, card["verification"])
        for skill_name in card["skills"]:
            add(
                skill_name,
                EvidenceItem(
                    source="experience",
                    source_label=card["source_label"],
                    title=card["title"],
                    state=state,
                    state_label=EvidenceState.LABELS[state],
                    detail=f"Real-world experience — {card['employer_name']}",
                    date=card["completed_at"],
                    verification_level=card["verification"]["level"],
                    verification_label=card["verification"]["level_label"],
                ),
            )

    for card in evidence_profile["work_samples"]:
        state = _state_from_verification(EvidenceState.DEMONSTRATED, card["verification"])
        detail = f'Practical submission: "{card["task_title"]}"'
        if card["reviewed"]:
            detail += " (reviewed by employer)"
        for skill_name in card["skills"]:
            add(
                skill_name,
                EvidenceItem(
                    source="task_submission",
                    source_label=card["source_label"],
                    title=card["task_title"],
                    state=state,
                    state_label=EvidenceState.LABELS[state],
                    detail=detail,
                    date=card["submitted_at"],
                    verification_level=card["verification"]["level"],
                    verification_label=card["verification"]["level_label"],
                ),
            )

    for card in evidence_profile["evaluations"]:
        state = _state_from_verification(EvidenceState.EMPLOYER_CONFIRMED, card["verification"])
        for feedback in card["skill_feedback"]:
            add(
                feedback["skill"],
                EvidenceItem(
                    source="evaluation",
                    source_label=card["source_label"],
                    title=f"Employer evaluation — {card['experience_title']}",
                    state=state,
                    state_label=EvidenceState.LABELS[state],
                    detail=f"Rated {feedback['rating']}/5 for this skill",
                    date=card["submitted_at"],
                    verification_level=card["verification"]["level"],
                    verification_label=card["verification"]["level_label"],
                ),
            )

    return index


def _evidence_sources_summary(evidence_profile):
    """Plain counts only — mirrors students/evidence.py's own summary,
    plus certifications (which have no skill relationship in this data
    model at all — Certification carries no skills M2M, confirmed by
    inspection — so they can never appear in a per-skill requirement row,
    only here)."""
    certifications = evidence_profile["profile"]["certifications"]
    return {
        "assessments": len(evidence_profile["assessments"]),
        "experiences": len(evidence_profile["experiences"]),
        "work_samples": len(evidence_profile["work_samples"]),
        "evaluations": len(evidence_profile["evaluations"]),
        "certifications": len(certifications),
        "independently_verified_certifications": sum(1 for c in certifications if c.is_verified),
    }


def _opportunity_skill_priorities(opportunity):
    """[(Skill, "required"|"preferred"), ...], required first, deduplicated
    — a skill listed on both M2Ms (not prevented by any constraint) counts
    as required, the more prominent of the two."""
    ordered = {}
    for skill in opportunity.required_skills.all():
        ordered[skill.pk] = (skill, "required")
    for skill in opportunity.preferred_skills.all():
        ordered.setdefault(skill.pk, (skill, "preferred"))
    return list(ordered.values())


def _requirement_summary(rows):
    required = [r for r in rows if r.priority == "required"]
    preferred = [r for r in rows if r.priority == "preferred"]

    def with_evidence(group):
        return sum(1 for r in group if r.state in EvidenceState.DEMONSTRATED_OR_BETTER)

    def claimed_only(group):
        return sum(1 for r in group if r.state == EvidenceState.CLAIMED)

    def without_evidence(group):
        return sum(1 for r in group if r.state == EvidenceState.NONE)

    return {
        "required_total": len(required),
        "required_with_evidence": with_evidence(required),
        "required_claimed_only": claimed_only(required),
        "required_without_evidence": without_evidence(required),
        "preferred_total": len(preferred),
        "preferred_with_evidence": with_evidence(preferred),
    }


def _investigate_notes(rows, evidence_sources):
    """Deterministic, rule-based decision-support text — never
    AI-generated, never phrased as a verdict on the candidate (see the
    Phase 3.2 brief's explicit "absence of evidence is not proof of
    absence of skill" language rule)."""
    notes = []
    for row in rows:
        if row.priority != "required":
            continue
        if row.state == EvidenceState.NONE:
            notes.append(
                f'PathwayJobs currently has no evidence for "{row.skill_name}" — consider '
                f"a practical assessment or an interview question."
            )
        elif row.state == EvidenceState.CLAIMED:
            notes.append(
                f'"{row.skill_name}" currently has only self-declared evidence — consider '
                f"assessing it during the interview or a practical task."
            )
        elif row.state == EvidenceState.DEMONSTRATED and not any(
            item.source in ("experience", "task_submission") for item in row.items
        ):
            notes.append(
                f'Assessment evidence exists for "{row.skill_name}" but no real-world '
                f"experience evidence — review the practical submission, if one exists."
            )
    if evidence_sources["independently_verified_certifications"]:
        notes.append("An independently verified credential is available — see Certifications.")
    return notes


def build_evidence_matrix(opportunity, student_user, viewer_user):
    """Returns `None` if `viewer_user` cannot see this student's evidence
    at all (mirrors `build_evidence_profile`'s own None-means-404
    convention). In practice this never happens once the caller has
    already confirmed a real `Application` relationship for this
    opportunity (see students/intelligence_views.py) — kept as a
    defensive check anyway, not an assumption."""
    evidence_profile = build_evidence_profile(student_user, viewer_user)
    if evidence_profile is None:
        return None

    skill_index = _skill_evidence_index(evidence_profile)

    rows = []
    for skill, priority in _opportunity_skill_priorities(opportunity):
        items = skill_index.get(skill.name.lower(), [])
        state = max(
            (item.state for item in items),
            key=lambda s: EvidenceState.RANK[s],
            default=EvidenceState.NONE,
        )
        rows.append(
            RequirementRow(
                skill_name=skill.name,
                priority=priority,
                state=state,
                state_label=EvidenceState.LABELS[state],
                items=items,
            )
        )

    evidence_sources = _evidence_sources_summary(evidence_profile)
    return EvidenceMatrix(
        opportunity_id=opportunity.pk,
        opportunity_title=opportunity.title,
        student_id=student_user.pk,
        student_username=student_user.username,
        requirements=rows,
        evidence_sources=evidence_sources,
        investigate=_investigate_notes(rows, evidence_sources),
        summary=_requirement_summary(rows),
    )


def build_comparison(opportunity, student_users, viewer_user):
    """One `EvidenceMatrix` per candidate, same opportunity, same
    requirement order — the caller (students/intelligence_views.py) is
    responsible for validating the candidate count/eligibility *before*
    calling this; this function trusts `student_users` completely, the
    same "validation happens at the boundary" pattern used throughout
    this codebase. Returns `None` if any candidate's matrix can't be
    built (never silently drops one — see the Phase 3.2 brief's Section
    52 on not leaking partial results)."""
    matrices = []
    for student_user in student_users:
        matrix = build_evidence_matrix(opportunity, student_user, viewer_user=viewer_user)
        if matrix is None:
            return None
        matrices.append(matrix)
    return matrices
