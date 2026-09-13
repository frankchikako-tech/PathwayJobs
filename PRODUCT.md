# Product

## Status

Draft product specification. This is the source of truth for scope. Architecture, database, and roadmap should be validated against this document, not the other way around. Update it as real students and employers give you feedback — assume parts of this are wrong until tested.

---

## 1. What PathwayJobs Is

PathwayJobs is a talent pipeline platform, not a job board. It targets a specific market failure: BYU-Pathway students (and later, other non-traditional students) have credentials and skills but lack the "years of professional experience" employers filter on. Meanwhile some employers would rather train a promising, lower-cost candidate than pay a premium for someone already experienced — but have no structured, low-risk way to do that at scale.

The core loop: **LEARN → PRACTICE → WORK → PROVE → GAIN EXPERIENCE → GET HIRED.**

This only works as a differentiator if the platform actually forces engagement through practice and proof, not just applications. If PathwayJobs lets employers post plain "3 years required" listings and students just apply and wait, it has quietly become a worse-resourced Indeed. Every product decision below is a guard against that drift.

## 2. Users

Three user types, as you specified: Students, Employers, Administrators. The full capability lists in your brief are directionally right but include V2+ items (verified skills, employer reputation scores, training program management tooling). See Section 6 for what's actually in V1 — don't build the full lists below on day one.

## 3. Opportunity Types — What Belongs in V1

| Type | V1? | Reasoning |
|---|---|---|
| Full-time employment | Yes | Needed as the pipeline's end state, and as familiar bait to get employers in the door at all. |
| Part-time employment | Yes | Same reasoning, low additional cost to support. |
| Internship | Yes | Culturally well-understood; easiest on-ramp for employers not ready for a full training program. |
| Training-to-hire | Yes | This is the actual product. If this isn't in V1, you haven't built the differentiator. |
| Real-world project | Yes | Lowest-commitment way for an employer to test a student with no hiring intent required — your best cold-start wedge (see Section 4). |
| Apprenticeship | No — postpone | In the US, "apprenticeship" is a regulated term (DOL registered apprenticeships) with compliance and reporting obligations. Using the label without the legal structure is a liability; building the real structure is out of scope for an MVP. |
| Freelance | No — postpone | This is Upwork/Fiverr's product: escrow, milestone payments, dispute resolution. Different trust model, different legal exposure (contractor classification), different UI. Building it dilutes focus and won't be a strength on day one. |
| Volunteer | No — postpone | Doesn't build toward paid employment, hard to justify an employer evaluation as "real" experience, and doesn't help you prove the training-to-hire loop. |
| Mentorship | No — postpone | Valuable, but it's a relationship-pairing feature, not an opportunity/hiring flow. It can strengthen retention later without needing to exist for launch. |

## 4. The Differentiator — Critical Analysis

**What's strong:**
- It targets a real, specific failure (the experience catch-22) that generic job boards structurally ignore.
- It creates an asset neither LinkedIn nor Indeed have: a structured, employer-attributed performance record tied to real work, not a self-reported resume line or a LinkedIn recommendation anyone can request from a friend.
- It has a natural, narrow beachhead: BYU-Pathway already has a captive, aligned student population and (presumably) some employer relationships to leverage, which most two-sided marketplaces don't get for free.

**What's weak:**
- It requires far more employer effort than posting a job ad. Reviewing resumes is cheap; designing training, assigning real work, and writing evaluations is not. That's a heavier ask precisely when you have zero track record to justify it — the cold start is harder than a normal job board's, not easier.
- "Training-to-hire" is legally adjacent to unpaid-internship territory. In the US, having a student do real, production-value work for a for-profit company without pay is a wage-and-hour risk (the work has to primarily benefit the intern, not the company, to be legally unpaid — and most useful "real projects" fail that test). This needs to be a hard constraint in the data model (see Section 10), not a policy footnote.
- Performance evaluations are subjective, hard to standardize, and legally sensitive once they start affecting whether someone gets hired elsewhere. An unstructured "how'd they do" text box exposes you to the same problems as employment references — inconsistency, bias, and a written record that can be disputed. This needs a fixed rubric plus a student-side visibility control (Section 11).
- Completion risk is real: a student who drops training halfway through (needs paid work now, gets a better offer) burns the employer's invested time and damages their trust in the platform — this failure mode doesn't exist for a normal job posting.

**What could easily fail:** an employer accepts a cohort of students into "training," never delivers real structure or evaluation, and the students get nothing — this looks exactly like the exploitative pattern the concept was designed to avoid, and one bad public case could taint the platform's credibility with your entire beachhead population.

**What employers would dislike:** the time cost of supervising unproven people; unclear legal/pay obligations; risk of investing weeks in someone who leaves before finishing; no guarantee the "best" trained candidate is better than someone they could've just hired with experience.

**What students would dislike:** unpaid or underpaid training with no guaranteed job at the end; effectively competing against cohort peers for one role ("hunger games" framing); ambiguity about how much of this is a real opportunity versus free labor; time invested that may not convert.

**What would make employers actually use it:** a templated, low-effort way to define a training-to-hire program (so they're not designing one from scratch); a pre-screened pool (BYU-Pathway's existing credentialing does real work here); a clear cost-of-doing-this that's visibly lower than a bad hire or a recruiter's placement fee; explicit compliance guardrails (a required minimum stipend, a standard agreement) so they're not exposed to legal risk either.

**What would make students return:** even a "no-hire" outcome leaves them with something durable (a verified, portable evaluation); transparent expectations set before they commit time; being treated as a person building a track record, not disposable trial labor.

**What could make this hard to scale:** every training-to-hire engagement is bespoke — different skills, duration, and evaluation criteria — which resists the "post once, get 500 applicants" leverage that makes normal job boards scale cheaply. Expect this to require real human account management on the employer side well past MVP.

**Existing platforms doing something similar:** Multiverse (structured apprenticeship-style placements with corporate partners), bootcamp-to-hire pipelines (General Assembly, Correlation One, Springboard/2U-style partnerships) that pair training with placement, and Handshake (deep university/employer relationships, though it's a conventional job board rather than a training-to-hire structure). Upwork/Fiverr solve a related-but-different problem (freelance trust, not employment pipeline). I don't have reliable, current information on "TalentStorehouse" or "Bloom" as you named them — rather than guess at their positioning, treat that as a gap to research directly before finalizing the competitive section.

**What would make PathwayJobs meaningfully different:** being a matchmaking-and-verification layer on top of an existing accredited education provider, rather than owning a curriculum (lower cost structure than a bootcamp, extensible to other schools later); the verified-evaluation object being portable and durable even without a hire (unlike an ephemeral freelance rating); and a deliberate focus on non-traditional/career-changing adult students rather than the traditional-4-year-grad population Handshake already serves well.

## 5. The Pipeline Model — Critical Evaluation

The Company → Discover → Train → Evaluate → Hire and Student → Learn → Practice → Work → Prove → Experience → Employment framing is directionally sound, but two things will break it in practice if unaddressed:

1. **If PathwayJobs only matches and doesn't shape the training/evaluation structure, it degrades into a job board with an extra label.** The rubric and program template (Section 10/11) are what keep the pipeline from collapsing into "regular job, plus a buzzword."
2. **Not every opportunity should be forced through the full pipeline.** Some employers will want to post a normal full-time role with no training component, and some students will want to apply for it directly. That's fine — don't require every listing to pretend it's a training program. Let opportunity type determine which stages apply.

## 6. MVP Scope

**A. MUST HAVE FOR V1**
- Student account and profile: headline, about, education, skills, certifications, projects, work experience, resume upload, availability, desired opportunity types, location/remote preference.
- Employer account and company profile: name, industry, description, location, website, size, verification status.
- Manual (admin-reviewed, not automated) company verification.
- Opportunity posting for the five V1 types (Section 3), with required fields including compensation/stipend (see Section 10 — this field cannot be optional).
- Search and filter opportunities (type, skill, location/remote).
- Save an opportunity.
- Apply (resume + short note; optional screening questions).
- A single application status field: Applied → Reviewed → Shortlisted → In Progress (interview/training/project, tracked as one stage) → Hired / Not Selected.
- Employer-side applicant review, shortlist, and basic messaging.
- Structured end-of-engagement evaluation form (fixed rubric + free text + would-rehire flag), visible on the student's profile once submitted, with student opt-in visibility control.
- Admin panel: verify companies, moderate/remove listings, suspend accounts, manage the skills taxonomy.
- Email notifications for status changes and messages.

**B. SHOULD HAVE AFTER V1**
- In-app threaded messaging with read receipts.
- A structured training-program builder (multi-step definition of skills, milestones, duration).
- Skill assessments producing a "verified skill" badge.
- Employer-side funnel analytics (time-to-hire, conversion).
- Portfolio media (links, embeds, images) on student profiles.
- Saved searches / opportunity alerts.
- Visible employer stats (students trained, students hired) — once there's real data; showing "0 students hired" at launch undermines trust more than hiding the stat.
- Evaluation dispute/appeal workflow for students.

**C. FUTURE**
- Compliant apprenticeship postings (with the actual regulatory structure, not just a label).
- Freelance/project marketplace with escrow and payments.
- Mentorship matching.
- Multi-institution partnerships beyond BYU-Pathway.
- AI-assisted matching/recommendations.
- In-platform video interviews.
- Native mobile app.

**D. DO NOT BUILD YET**
- Payments or escrow processing.
- Automated identity/background verification.
- A generalized workflow/rules engine for stage transitions — a single status enum is enough until real usage proves you need more.
- Localization/multi-language support.
- Public API or third-party integrations.
- Gamification, badges beyond the evaluation itself, leaderboards.
- Any automated resume screening or applicant ranking — this is a bias and legal-exposure risk to introduce before you have real outcome data to validate it against.

## 7. Student Profile — V1 Fields

**Include in V1:** name, professional headline, about, education, skills, certifications, projects, work experience (including experience gained through PathwayJobs itself), resume upload, availability, desired opportunity types, location/remote preference, and — critically — **employer evaluations and completed engagements**. These last two are the actual differentiator; they cannot be deferred to V2 without deferring the entire point of the product.

**Defer:** portfolio media embeds, languages, "verified skills" badges (requires an assessment engine you haven't built), and any reputation scoring beyond the raw evaluation records themselves.

## 8. Employer Profile — V1 Fields

**Include in V1:** company name, industry, description, location, website, company size, verification status, active opportunities.

**Defer:** students-trained / students-hired counts and any "company reputation" score. At launch these will read as zero or near-zero, which reads worse than not showing them at all. Introduce them once there's real data to show (V1.1+), derived automatically from evaluation records rather than self-reported.

## 9. Application Flow — V1 Simplification

The full flow you outlined (Find → View → Apply → Review → Shortlist → Interview → Assessment/Project → Training → Evaluation → Hire) is right conceptually but is too many discrete states to build and track for an MVP. V1 should collapse Interview, Assessment, and Training into a single "In Progress" status that the employer manually advances — the actual interviewing/training happens off-platform (email, video calls, the employer's own systems). PathwayJobs's job in V1 is to originate the match and capture the outcome (evaluation + hire decision), not to run the workflow in between. Building an in-platform multi-stage workflow engine before you know real employers want it is the single biggest feature-creep risk in this spec.

## 10. Training-to-Hire — Minimum Viable Version

An employer creates a Training-to-Hire opportunity with: skills to be taught, duration (weeks), **compensation or stipend (required, non-zero by default — a $0 option should require explicit admin approval, not be a normal dropdown choice)**, number of openings, and a short program description. Students apply through the normal flow. The employer manually selects candidates — no cohort/batch tooling needed in V1. Training delivery itself happens off-platform; PathwayJobs is not an LMS in V1. At the end, the employer submits one structured evaluation per participant (rubric + hire/no-hire decision). That closes the loop. Do not build milestone tracking, in-platform assignment submission, or cohort messaging for V1 — these are natural V1.1 additions once you've watched a handful of real programs run manually.

The compensation requirement is the most important guardrail in this section: it's what keeps "training-to-hire" from becoming a euphemism for unpaid labor, and it's the detail most likely to get skipped under launch pressure.

## 11. Verified Experience

This is arguably more valuable than the opportunity listings themselves — it's the proprietary data asset that neither LinkedIn nor Indeed have, and it's what makes a "no-hire" outcome still worth a student's time.

**V1 design:** a fixed rubric (e.g., technical skill, communication, reliability, each rated on a defined scale), a short free-text summary, an explicit completion flag and date range, and a "would hire again" boolean. The evaluation is attributed to the employer (non-anonymous, for accountability) and is not editable by the student.

**Two things your original framing missed:**
- A negative or lukewarm evaluation is functionally a written employment reference, permanently hosted on your platform. That carries real defamation-adjacent liability. V1 should keep the format strictly rubric-plus-short-text (not open-ended narrative) and require employer agreement to fair-use/accuracy terms before submission.
- Evaluations should default to visible to the student privately first, with a student-controlled toggle for whether it's shown publicly on their profile — involuntary broadcast of a bad evaluation is both a legal risk and a trust-destroying experience for the very users you need to retain. A dispute/appeal process is a reasonable V1.1 addition, not a launch blocker.

## 12. Business Model

Don't charge students, ever, for core access. The entire value proposition to employers is aggregating a large, credentialed student pool — charging students undermines both trust and the accessibility mission BYU-Pathway itself is built on.

For employers, don't start with a subscription (too much commitment before you've proven anything) and don't start with a success/hiring fee (you have no reliable way to attribute a hire to the platform yet — that's a real engineering and trust problem, not just a pricing one). 

**Recommendation:** run a fully free pilot phase for both sides (first ~90 days or first N employers) to prove the end-to-end loop with zero friction. Once you have real usage, test a modest flat posting fee specifically on Training-to-Hire and Project listings (these carry the most value and the fee doubles as a seriousness filter), while keeping standard job/internship posts and all student-side features free. Only pursue a success/hiring fee once you can actually attribute a hire to the platform with confidence — that's a Phase 2+ decision, not a launch decision.

## 13. Competitive Landscape

| Platform | Does well | Does poorly | Serves | Where PathwayJobs differs |
|---|---|---|---|---|
| LinkedIn | Network scale, professional identity, passive discovery | No structured trial/training path; experience claims are self-reported and unverifiable | Broad professional population | Verified, employer-attributed evaluation vs. self-reported history |
| Indeed | Listing volume, search reach | Pure keyword/filter matching; no support for "will train" as a structured category | Anyone job-hunting | Purpose-built categories and workflow for training-to-hire, not a bolt-on tag |
| Handshake | Deep university/career-center relationships, strong with traditional 4-year grads | Still fundamentally a job board; no training-to-hire structure | Mostly traditional university students | Focus on non-traditional/adult learners; training-to-hire as a first-class flow |
| Upwork / Fiverr | Trust infrastructure for freelance work (escrow, ratings, disputes) | Not an employment pipeline; no path to W-2 hire or verified employer evaluation | Freelancers and clients | Employment-track outcome, not gig/project-only |

I don't have confident, current information on TalentStorehouse or Bloom to analyze responsibly here — research these directly rather than relying on my guess before you finalize this section.

## 14. Core Loop and Network Effects

There is a genuine effect here, but it's not a clean, global two-sided network effect — it's a **local liquidity effect plus a data moat**. More employers in a given skill/geo niche attract students interested in that niche; more students with strong verified evaluations attract employers in that niche. This only compounds within overlapping skill/geo segments, not globally — which means cold start needs to be tackled vertical-by-vertical (e.g., "entry-level web development, remote, US") rather than all at once. The durable moat is the accumulating body of verified evaluation data — something a new competitor can't replicate on day one even if they copy the feature set.

## 15. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Chicken-and-egg (no employers without students, no students without opportunities) | Launch inside BYU-Pathway's existing population and any existing employer relationships rather than open marketplace; manually recruit the first cohort of each side rather than relying on self-serve signup |
| Employer acquisition | Direct relationship-based outreach for the first 5–10 employers; a founding-employer free tier during pilot |
| Student acquisition | Distribute through BYU-Pathway's own channels (advisors, program communications, alumni network) |
| Fake jobs / fake companies | Manual admin verification before a company can post; no self-serve unverified posting in V1 |
| Poor student quality / mismatch | Structured profile requirements + BYU-Pathway's existing credentialing as an implicit pre-filter |
| Employers exploiting unpaid labor | Required, non-zero compensation field on Training-to-Hire/Project types, with $0 requiring explicit admin approval |
| Students not completing training | Set expectations explicitly at application time; track and eventually surface completion-rate data per employer once volume exists |
| Low employer retention | Keep the ask low-friction in V1 (no complex tooling required); show clear time-to-candidate value |
| Trust / verification | Non-anonymous, rubric-based evaluations; manual company verification; visible verification badges |
| Legal/regulatory exposure (wage-and-hour, defamation-adjacent evaluations) | Compensation floor on training programs; structured rubric instead of open narrative for evaluations; legal review before public launch |
| Data privacy | Minimize collected fields to what's used; standard access controls on resumes and evaluation data |
| Competition | Focus on the verified-evaluation data asset and the BYU-Pathway beachhead rather than trying to out-list Indeed/LinkedIn |
| Monetization | Free pilot first; fee testing only after real usage exists |
| Scaling | Accept that Training-to-Hire will stay high-touch/manual longer than a normal job board; don't over-invest in automation before volume justifies it |

## 16. Launch Strategy

- **Initial users:** BYU-Pathway students specifically — a captive, mission-aligned population reachable through existing institutional channels.
- **Initial employer segment:** small-to-midsize companies already familiar with or favorable toward BYU-Pathway graduates, and remote-friendly employers (this decouples employer recruiting from a single geography while still reaching a globally distributed student base).
- **Initial geographic market:** anchor employer outreach regionally (Utah/Idaho, given BYU-Pathway's institutional footprint) while allowing remote opportunities to reach students wherever they are.
- **Pilot scale:** roughly 50–100 students and 5–10 committed employers — enough to generate real signal, small enough to manage manually and catch failures before they become reputational damage.
- **First opportunity categories:** roles aligned with BYU-Pathway's existing certificate programs (IT/web development, business/administrative, customer operations).
- **Getting first employers:** direct, relationship-based outreach — not self-serve signup — leveraging any existing BYU-Pathway employer or career-services relationships.
- **Getting first students:** distribution through BYU-Pathway's own communication channels (program leads, mentors, alumni network).
- **Metrics tracked from day one:** see Section 17.

## 17. Success Metrics (MVP Stage)

Registered-user counts are vanity metrics at this stage — prioritize these instead:

1. % of students completing a full profile (activation)
2. Active employers (posted at least one opportunity in the last 30 days)
3. Applications per opportunity (marketplace liquidity)
4. Time to first employer response
5. Training-to-hire completion rate (started vs. finished)
6. Evaluations submitted per completed engagement (proves employers follow through)
7. Hire rate from Training-to-Hire/Internship/Project engagements
8. 30/60/90-day retention, both sides

## 18. Final Product Definition

- **One sentence:** PathwayJobs is a talent pipeline platform where employers train and evaluate emerging talent through real work, and students convert that proven performance into verified experience and employment.
- **The problem:** capable students without traditional professional experience are filtered out by experience requirements, while employers who'd train promising candidates have no structured, low-risk way to do so.
- **Target users:** BYU-Pathway students and graduates initially; employers willing to train instead of requiring prior experience; administrators moderating both sides.
- **The solution:** a platform purpose-built around training-to-hire, internships, and real-world projects — not just job listings — that captures the outcome as a structured, portable, employer-attributed evaluation.
- **The core differentiator:** verified, employer-attributed performance evaluations tied to real work — a data asset LinkedIn and Indeed do not have.
- **Student value proposition:** legitimate, verifiable professional experience and a path to employment, even without a hire at the end of any single engagement.
- **Employer value proposition:** access to a pre-screened, credentialed talent pool and a lower-risk way to evaluate candidates through real work before committing to a permanent hire.
- **MVP:** Section 6, list A only.
- **Business model to test first:** free pilot for both sides; posting fees on Training-to-Hire/Project listings once usage is proven; success fees deferred until attribution is solvable.
- **Competitive advantage:** the verified-evaluation data asset plus the BYU-Pathway beachhead — not listing volume.
- **Biggest risks:** employer cold-start difficulty (this ask is heavier than posting a job), unpaid-labor legal exposure in training programs, and evaluation-as-liability if left unstructured.
- **Launch strategy:** narrow, relationship-driven pilot inside the BYU-Pathway population and its adjacent employer network — not an open, general marketplace launch.
- **Key metrics:** Section 17.
- **Recommended roadmap:** Pilot (Section 6A, manual/high-touch, free) → prove the loop with a handful of real Training-to-Hire engagements end to end → V1.1 (Section 6B: messaging, program builder, assessments, funnel analytics) once real usage validates demand → only then evaluate expansion beyond BYU-Pathway or beyond the opportunity types in Section 3.

## Open Questions Still Unresolved

- Who owns the compensation floor policy for Training-to-Hire (a fixed minimum PathwayJobs sets, or employer-declared with admin approval below a threshold)?
- What's the actual legal review process before allowing a Training-to-Hire listing to go live, and who signs off?
- Does BYU-Pathway have existing employer relationships to seed the pilot, or does employer acquisition start from zero?
- What's the plan if a Training-to-Hire program goes badly in public (a bad-faith employer, students who feel exploited) during the pilot — is there a moderation/response playbook before launch, not after?
