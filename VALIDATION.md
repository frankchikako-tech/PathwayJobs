# Validation

## Status

Pre-build validation pass. This document treats [PRODUCT.md](PRODUCT.md) as a hypothesis, not a decided plan. Nothing here overrides PRODUCT.md automatically — where they conflict, this document should win until the conflicts are resolved and PRODUCT.md is updated.

---

## 1. The Ten Biggest Assumptions (Ranked Highest Risk to Lowest)

| # | Assumption | Why we believe it | Why it might be wrong | Importance | How to test |
|---|---|---|---|---|---|
| 1 | Employers will actually invest real supervisory/training time in exchange for lower-cost, unproven talent | Apprenticeship/bootcamp-partner models exist elsewhere | Training costs (a senior person's time) often exceed the cost of just hiring someone experienced or using a contractor; "we'd love to train someone" is a common thing to say and a rare thing to actually staff | Existential — if false, there's no training-to-hire product, only a job board | Get 3-5 real employers to commit to running one actual (manual, unpaid-by-you) training-to-hire program and see if they show up with real hours, not just enthusiasm |
| 2 | Legal/compliance exposure (wage-and-hour, worker classification, evaluation-as-reference liability) is manageable, not a blocker | Assumed a compensation floor and a structured rubric solve it | Worker classification and unpaid-training rules are fact-specific and vary by jurisdiction; platform disclaimers don't necessarily shield the employer or PathwayJobs from liability | Existential — this is a legal risk, not a product risk, and can't be tested by user research | Get professional legal review before any real engagement goes live — do not substitute product policy for legal counsel here |
| 3 | A structured evaluation carries real, portable hiring value to a third-party employer who didn't do the training | Assumed as the core differentiator | Hiring managers already distrust generic platform ratings (see how little LinkedIn recommendations actually move hiring decisions); no employer has agreed to weight this | This IS the differentiator's central claim — if false, the whole "durable value even without a hire" pitch is decorative | Ask target employers directly whether they'd weight a structured evaluation from another company, and in the pilot, test whether any evaluation actually changes a real hiring decision |
| 4 | BYU-Pathway will provide meaningful distribution and/or employer relationships | Assumed institutional synergy | Explicitly unconfirmed — no partnership, endorsement, or employer relationship has been independently verified | Load-bearing for the entire launch strategy in PRODUCT.md Section 16 | Get an explicit answer (ideally in writing) before building a launch plan that depends on it |
| 5 | Sufficient employer demand exists for trainable junior talent in the specific skill areas BYU-Pathway covers | General "talent shortage" narrative | Junior-level tech hiring in particular has been oversupplied in recent cycles; "will train" demand may be much smaller than assumed | High — determines whether there's a market at all in the chosen niche | Post real (even fake/test) training-to-hire descriptions and gauge organic, non-relationship-driven employer interest |
| 6 | The diagnosed root cause — "experience requirement" is the actual blocker — is correct | Anecdotal/self-reported by students | Employers may reject for other reasons (portfolio quality, interview performance, stack mismatch) where "years of experience" is a proxy, not the real objection — meaning training-to-hire wouldn't fix the actual rejection reason | High — if the diagnosis is wrong, the solution doesn't address the real problem | Interview hiring managers who recently rejected BYU-Pathway-type candidates and ask what actually drove the decision |
| 7 | Students will accept unpaid/low-paid, uncertain-outcome engagements in exchange for experience + evaluation | Internships already work this way in many industries | BYU-Pathway students skew toward working adults with existing jobs/families, not traditional students who can absorb unpaid risk | High — no student supply, no marketplace | Interview real BYU-Pathway students about willingness; test real application rates against a paid vs. unpaid posting |
| 8 | Students will complete training programs rather than drop out for paid work elsewhere | Assumed commitment | The population most likely to need a platform like this is also the population most likely to need money now | Medium-high — completion is what produces the evaluation asset at all | Track completion rate explicitly as a headline metric in the manual pilot (Section 9) |
| 9 | Employers will actually complete the evaluation step after an engagement ends | Assumed as "the payoff" for employers | Busy hiring managers already ghost applicants on every existing platform; a post-engagement evaluation is unpaid admin work with no direct benefit to them if they've already made their hire/no-hire call | Medium-high — without evaluations, there's no differentiator output at all | Measure evaluation completion rate as its own explicit metric in the pilot, without heavy manual chasing |
| 10 | The platform adds value beyond what employers/students already get through informal channels (referrals, university career centers, direct outreach) | Assumed aggregation/matching value | Relationship-based hiring may work just as well without a new platform, especially at small scale | Medium — determines whether this is a "nice to have" or a genuine unlock | Ask employers who already informally train juniors what a platform would add that they don't already have |

## 2. Challenge the Core Differentiator

**Current positioning:** "PathwayJobs is a talent pipeline where employers can train and evaluate emerging talent through real work, while students turn proven performance into verified experience and employment."

- **Is it differentiated?** Conceptually, yes — no mainstream platform makes a verified, employer-attributed performance record the central object. But the differentiation lives entirely in execution (real adoption of the evaluation step, real employer follow-through), not in the concept statement. It's easy to write, hard to operationalize — and the concept alone is not a moat.
- **Valuable enough for employers?** Conditionally. Only if running training is clearly cheaper than a bad hire or a recruiter fee, and only if they trust the pre-screening. Large companies already have structured intern pipelines or use Handshake; small companies may not have the management bandwidth to run training at all, regardless of the (assumed) cost savings.
- **Valuable enough for students?** Yes, but only if paid and if there's a credible chance of a hire at the end. Without both, it reads as an unpaid audition — something most working adults will reasonably avoid.
- **Would an employer change their hiring process to use this?** Unlikely without proof. Behavior change happens when the cost of not changing is high, not because a new platform exists. The right early employers are ones already in pain — already trying to run informal trainee programs but lacking a matching pool — not employers you have to convince from zero.
- **Could LinkedIn, Handshake, or Indeed easily copy it?** The feature (a "training-to-hire" listing type plus an evaluation form) is trivial for any of them to bolt on. What's not easily copyable is accumulated trust and a track record of employers actually completing evaluations — a behavioral and data asset, not a feature. If PathwayJobs doesn't build that asset fast, a larger platform entering the space neutralizes the advantage overnight.
- **What would make the differentiation defensible?** The accumulating body of completed, structured evaluations — data a competitor can't replicate retroactively even if they copy the feature. Deep focus on one narrow population and skill set (rather than trying to be general) buys time to build that asset before a bigger player decides it's worth entering.

**Is the positioning weak?** Not fundamentally wrong, but it overclaims "platform" when the real V1 is "matchmaking plus a rubric," and it undersells the actual asset (the evaluation) in favor of the process (the pipeline). A tighter framing:

> "PathwayJobs turns real work into portable, employer-verified proof of performance — so students without a resume full of experience can get discovered and tested, and companies can de-risk hiring junior talent."

Or shorter: **"Hire on proof, not just resume."** This centers the evaluation as the product, not the pipeline as the product — the pipeline is just how the evaluation gets produced.

## 3. Challenge the Training-to-Hire Model

This is the section most likely to hurt someone if it's wrong, so it should be treated more conservatively than the original spec did.

- **Compensation:** No unpaid tier, full stop — not even with admin approval. The earlier draft's "$0 with admin approval" exception should be removed. A discretionary unpaid path is exactly the mechanism that turns into the exploitative pattern you explicitly said you want to avoid, and it puts a judgment call on an admin instead of a clean, defensible policy.
- **Internships:** Paid only, for the same reason. The legal test for unpaid internships is strict and fact-specific; a platform that mediates unpaid work at scale is a magnet for regulatory attention.
- **Training:** Keep delivery off-platform for V1, but require a written description of what training will be provided, expected weekly hours, and duration before a student applies — informed consent is itself a protection, and it's cheap to require.
- **Real-world projects:** Cap duration/scope explicitly (e.g., a fixed deliverable within a bounded number of weeks) and require compensation even if nominal. Otherwise "project" becomes the loophole employers use to route around internship/training rules.
- **Employer obligations:** Disclose pay before applications open; commit to submitting an evaluation at the end as a condition of continued platform access (not optional); every engagement must have a defined end date after which the employer makes an explicit hire/no-hire decision — no indefinite "still training" limbo.
- **Student protections:** Mandatory pay floor; expectations in writing before starting; a way to report a bad-faith employer; ability to exit an engagement without it damaging their profile; visibility control over negative evaluations (private-first, student opts into public display).
- **Evaluation:** Structured rubric only, no open narrative — reduces both inconsistency and legal exposure.
- **Hiring expectations:** Every Training-to-Hire listing must state how many people will be trained versus how many will realistically be hired (e.g., "training 5, hiring 1-2"). Ambiguity here is itself a trust failure, and transparency here doubles as a differentiator.

**Recommended safest V1 model:** paid-only across all three engagement types, explicit train-vs-hire ratio disclosure, a mandatory defined end date, and evaluation submission treated as a platform obligation rather than a courtesy.

**Areas requiring professional legal review, not product policy:** worker classification rules across every state/country you plan to operate in; minimum wage/stipend compliance for training-type engagements specifically; potential joint-employer liability for PathwayJobs itself; and defamation-adjacent exposure from evaluations functioning as de facto employment references. None of this should be resolved by product decisions alone.

## 4. Challenge the MVP

Reclassified more aggressively than the original PRODUCT.md Section 6, per your instruction to remove unnecessary complexity:

| Feature | Original classification | Revised classification | Why |
|---|---|---|---|
| Student profile (core fields) | Must have | Must have | Unchanged — needed to apply at all |
| Employer profile + manual verification | Must have | Must have | Needed for trust/anti-fraud from day one |
| Opportunity posting — Full-time/Part-time | Must have | **Remove from V1** | These don't test the differentiator; a hire should emerge as an outcome of a Training-to-Hire/Internship/Project engagement, not a separately posted listing type indistinguishable from any job board |
| Opportunity posting — Internship, Training-to-Hire, Project | Must have | Must have | These are the actual product |
| Search/filter | Must have | **Downgrade to should have** | With a handful of pilot listings, a simple list view is enough; faceted search adds build cost with no validation value yet |
| Save opportunity | Must have | **Remove for V1** | Low value at pilot scale; adds nothing to the core loop being tested |
| Apply flow | Must have | Must have | Core to the loop |
| Single status field | Must have | Must have | Minimum viable tracking |
| Employer messaging (in-platform) | Must have | **Remove for V1** | Email/off-platform contact after shortlist is sufficient; in-platform messaging is real build cost for no validation benefit |
| Structured evaluation form | Must have | Must have | This is the core asset — non-negotiable |
| Admin panel | Must have | **Downgrade to minimal internal tool** | Needs to exist once real listings are live, but doesn't need to be polished product UI |
| Email notifications | Must have | Must have (minimal set only) | Application received, status change, evaluation submitted — nothing more |

Everything in the original "Should Have After V1" and "Future" lists (training-program builder, skill assessments, analytics, portfolio media, employer reputation stats, dispute workflow) stays deferred, and should stay deferred until the manual experiment (Section 9) shows the core loop actually works.

## 5. Challenge the Marketplace Strategy

**Which side first?** Employers, but in a concentrated, non-scaled way — 1-3 anchor employers with a real, committed program, recruited before any broad student acquisition. A pool of student profiles with nothing to apply to kills retention on first impression; a single unmatched employer listing is comparatively low-cost to have sitting idle. But don't try to acquire employers at volume first either — the value employers bring only exists once matched to real students, so acquisition should be paired and sequenced tightly, not fully sequential.

- **First 10 employers:** direct, founder-led relationship outreach — personal networks, LinkedIn outreach to hiring managers at companies known to have hired BYU-Pathway grads before, a concierge pitch ("we'll help you design the training program, free, as a founding partner").
- **First 50 employers:** referrals and case studies from the first 10, outreach through regional business associations/chambers of commerce, targeted outreach in the specific skill niches proven to work in the pilot.
- **First 100 students:** invite-only against live opportunities (not open signup), sourced through BYU-Pathway program communications/mentors/career services if accessible, or informal BYU-Pathway alumni/student groups.
- **First 500 students:** open self-serve signup, once there's a track record (completed engagements, real evaluations, at least a few hires) to show — this is where organic/referral growth should start doing real work.

**Biggest cold-start problem:** getting the first employer to commit real supervisory time and real money with zero social proof that the platform works. This is a trust problem, not a discovery problem — no amount of UI polish fixes "why should I trust an unproven platform with my hiring process." It only gets solved through pre-existing personal/relationship trust, not product features.

## 6. Challenge the BYU-Pathway Strategy

- **Genuine competitive advantage, or just a niche?** Mostly a distribution/beachhead advantage, not a durable moat. A cheaply reachable, aligned population is valuable for cold start, but any competitor could target the same population once its value is visible — this isn't defensible long-term on its own.
- **Potential limitation:** BYU-Pathway students are often geographically dispersed, working adults with existing jobs and family obligations — a population that may actually resist the flexible, trial-like time commitment training-to-hire engagements assume. This could narrow viable opportunity design to remote, part-time, flexible-schedule programs specifically, not a general template. There's also an optics consideration worth naming directly: tying the platform tightly to one religious-affiliated institution (BYU-Pathway is LDS/BYU-affiliated) could constrain employer perception or expansion appeal, and any resulting concentration of hires within one demographic/network is worth being deliberate about, not accidental.
- **Do not assume institutional endorsement, promotion, or employer relationships exist** — this has already been flagged and should be independently confirmed before the launch plan in PRODUCT.md Section 16 is treated as executable. If no such relationship exists, the "distribution advantage" evaporates and acquisition reverts to founder-led outreach with a themed but not institutionally-backed audience.
- **Before expanding beyond BYU-Pathway:** you need proven completion rates, proven hire conversion, proven employer retention/repeat usage, and ideally a couple of public case studies. Expansion should be evidence-triggered, not calendar-triggered.

## 7. Challenge the Business Model

- **What should be free:** the entire student side, permanently — core profile, applying, evaluations. Also, employer registration/verification and posting a single Internship/Project should stay free through the entire early phase, since posting friction directly damages liquidity, which matters more right now than revenue.
- **What should eventually be paid:** employer-side features that signal seriousness or scale — posting multiple simultaneous Training-to-Hire programs, proactive candidate search (browsing the student pool rather than waiting for applicants), analytics/dashboards, or a placement fee tied to a confirmed hire.
- **Who should pay:** employers only. This isn't just a pricing choice — it protects trust with the side you're most short on (students willing to accept uncertain engagements and expose evaluations, including negative ones).
- **When to start charging:** not on a calendar — trigger on a behavior signal, specifically the first organic (non-founder-sourced) employer signup, i.e., a company that heard about PathwayJobs and created a listing without a sales conversation. That's the real signal that demand exists independent of your personal relationship capital.
- **What behavior indicates willingness to pay:** employers proactively asking for more candidate visibility ("can I search the whole student pool, not just applicants?"), asking to post multiple programs at once, referring other employers, or asking "what does this cost" before you've raised pricing. The absence of any of these after real usage means the free pilot hasn't yet proven willingness to pay — charging earlier than that risks killing nascent liquidity.

## 8. The Single Most Important Product Loop

The originally proposed loop (post → apply → select → work → evaluate → verified experience → hire) actually conflates two different things: the per-engagement pipeline, and the platform's real growth loop. The pipeline description is fine as a description of what happens inside one opportunity — but it isn't the thing that proves PathwayJobs is working.

**The loop that actually needs to be proven is narrower:**

> Student completes real work → employer submits an honest evaluation → **that evaluation demonstrably changes a real hiring decision** → this becomes visible proof that pulls in the next employer and the next student.

The critical, unproven link is "evaluation → changes a hiring outcome." If that link doesn't hold — if evaluations get submitted but don't actually influence what happens next, for that employer or a different one — the entire premise is decorative and everything else in the pipeline is just plumbing around a non-functioning core. This is the one thing the validation experiment (Section 9) needs to test directly, not just the completion of the pipeline steps around it.

## 9. The MVP Experiment (Before Writing Software)

**Recommendation: do not build the coded platform yet.** Run this manually first.

- **Students:** 10-15, hand-picked, spanning a couple of skill areas, chosen so you can realistically interview them afterward.
- **Employers:** 3-5 anchor employers, recruited through direct relationship/concierge outreach, willing to commit real supervisory hours — not cold self-serve signups.
- **Opportunity types:** Training-to-Hire and Project only. Skip Internship and any employment-only listing for this experiment — they don't test the part of the model that's actually in question.
- **How opportunities are created:** manually, in a shared document you fill in directly with each employer — no posting UI needed.
- **How applications happen:** a simple form (e.g., a basic web form) per opportunity, manually reviewed and forwarded by you.
- **How evaluation happens:** a structured form (rubric + short text + hire/no-hire), sent by you at the defined end date, compiled manually.
- **What you manually handle:** matching, communication, reminders, scheduling, verifying the employer is legitimate, confirming compensation is actually being paid, and collecting evaluation results.
- **What you should NOT automate:** messaging, search/filtering, profile-building beyond a simple intake form, admin tooling, notifications. None of this needs software at this stage.
- **Duration:** one full cycle end-to-end — likely 8-12 weeks, matching a realistic training period — plus a few weeks of follow-up interviews with both sides.
- **Metrics that determine success:** did employers pay real compensation without being pushed into it; completion rate of the training/project engagements; evaluation submission rate without heavy manual chasing; and — the critical one — did any evaluation actually influence a real hiring decision, either by the training employer or by a different one you show it to as a direct test.

**Should you build the full platform before validating the marketplace?** No. The two highest-risk assumptions in Section 1 — that employers will invest real time, and that evaluations actually change hiring outcomes — cost nothing to test manually and everything to discover after software is built. Build software only once this manual experiment produces real signal on both.

## 10. Final Recommendation

**A. KEEP**
- The core insight: the experience-requirement catch-22 is real and underserved.
- The verified-evaluation-as-portable-asset idea — this is the one genuinely differentiated concept in the spec.
- Paid-only engagement model.
- A narrow beachhead approach rather than a broad launch.
- Free-for-students as a permanent principle.

**B. CHANGE**
- Drop standalone Full-time/Part-time listing types from V1 — a hire should be an outcome of an engagement, not a separate listing type indistinguishable from a normal job board.
- Remove the "$0 with admin approval" unpaid exception entirely — paid-only, no discretionary exceptions.
- Narrow V1 opportunity types to Training-to-Hire, Project, and Internship only.
- Treat the BYU-Pathway relationship as unconfirmed and requiring direct validation, not an assumed asset the launch plan can lean on.
- Reframe the core loop around "evaluation changes a hiring decision," not the full seven-step pipeline.
- Tighten positioning toward "proof-of-work hiring" rather than "talent pipeline platform."

**C. REMOVE (for now)**
- In-platform messaging.
- Save-opportunity feature.
- Search/filter complexity beyond a basic list.
- Polished admin UI (a minimal internal tool is enough).
- Any coded software at all, until the manual experiment validates the model.
- Cohort/program-builder tooling, employer reputation stats, skill assessments.

**D. TEST FIRST**
- Whether employers will actually invest real training time, not just express interest.
- Whether a structured evaluation changes a real hiring decision.
- Whether BYU-Pathway will actually provide distribution or employer relationships.
- Whether students will accept paid-but-uncertain-outcome engagements.
- Real completion rates for training/project engagements.
- Whether employers will complete evaluations without being heavily chased.

**E. FINAL V1 (only after the manual experiment validates the model)**
Minimal student profile and intake; minimal employer profile with manual verification; Training-to-Hire/Project/Internship posting with mandatory paid compensation and a defined end date; a simple apply flow; a single status field; a mandatory structured evaluation form; minimal internal admin tooling. No messaging, no search complexity, no analytics, no reputation scores.

**F. BUILD / DON'T BUILD**

| Component | Decision |
|---|---|
| Manual experiment (Section 9) | **BUILD NOW** — it's a process, not software |
| Core coded platform (profiles, posting, apply, evaluation) | **BUILD AFTER VALIDATION** |
| Minimal admin tooling | **BUILD AFTER VALIDATION** — needed once real listings go live, not before |
| In-platform messaging, program builder, analytics, reputation scores | **DO NOT BUILD** until retention data justifies it, well past V1 |
| Payments/escrow, apprenticeship compliance workflow, freelance marketplace, mentorship matching | **DO NOT BUILD** |
