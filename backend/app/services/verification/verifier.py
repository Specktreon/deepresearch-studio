"""Stage 4: evidence and verification engine.

The LLM consolidates per-source claims; the *labels* are then assigned by transparent, deterministic
rules in `assess_strength` (counting independent domains, contradictions and claim nature). No numeric
confidence scores are produced.
"""

from __future__ import annotations

import logging

from sqlalchemy import select

from app.models import ClaimEvidence, EvidenceClaim, ProjectSource, TaskStatus
from app.schemas.ai import ConsolidatedClaim, VerificationResult
from app.services.ai import prompts
from app.services.ai.ollama import AIError
from app.services.research.context import RunContext

log = logging.getLogger(__name__)

MAX_CLAIMS_FOR_VERIFICATION = 220

STRENGTH_RULES = {
    "strong": "Supported by 3+ independent sources (distinct domains) with no contradicting evidence, "
              "and not solely vendor/marketing material.",
    "moderate": "Supported by 2 independent sources with no contradicting evidence.",
    "limited": "Supported by a single source (or only by sources from the same domain/vendor).",
    "contested": "At least one retrieved source contradicts the claim.",
}
CONFIDENCE_RULES = {
    "high": "Strong evidence that includes official, peer-reviewed or measured sources.",
    "medium": "Moderate or strong evidence without primary/official sources.",
    "low": "Limited or contested evidence, or marketing claims.",
}
_PRIMARY_AUTHORITY = {"official_documentation", "peer_reviewed", "government_or_standards_body"}
_WEAK_AUTHORITY = {"vendor_marketing", "personal_blog", "community", "unknown"}


def assess_strength(*, supporting: list[ProjectSource], contradicting: list[ProjectSource], nature: str) -> tuple[str, str, int, str | None]:
    """Return (evidence_strength, confidence, independent_source_count, note)."""
    domains = {l.source.domain for l in supporting if l.source}
    n = len(domains)
    authorities = {l.authority for l in supporting}
    notes: list[str] = []
    if contradicting:
        strength = "contested"
    elif n >= 3:
        strength = "strong"
    elif n == 2:
        strength = "moderate"
    else:
        strength = "limited"
    if strength in ("strong", "moderate") and authorities and authorities <= {"vendor_marketing"}:
        strength = "limited"
        notes.append("only vendor/marketing sources support this")
    if nature == "marketing_claim":
        notes.append("marketing claim; not independently measured")

    if strength == "strong" and (authorities & _PRIMARY_AUTHORITY or nature == "measured_result") and nature != "marketing_claim":
        confidence = "high"
    elif strength in ("strong", "moderate") and nature != "marketing_claim":
        confidence = "medium"
    else:
        confidence = "low"
    if strength != "contested" and authorities and authorities <= _WEAK_AUTHORITY and confidence == "high":
        confidence = "medium"
    return strength, confidence, n, "; ".join(notes) or None


def gather_raw_claims(ctx: RunContext) -> tuple[list[dict], dict[str, ProjectSource]]:
    links = ctx.db.execute(
        select(ProjectSource).where(ProjectSource.project_id == ctx.project.id, ProjectSource.status == "analyzed")
    ).scalars().all()
    by_key = {l.citation_key: l for l in links}
    rank = {"high": 0, "medium": 1, "low": 2, "none": 3}
    claims: list[dict] = []
    for l in sorted(links, key=lambda x: rank.get(x.relevance or "low", 2)):
        if l.relevance == "none":
            continue
        sq_key = next((s.key for s in ctx.project.subquestions if s.id == l.subquestion_id), None)
        for c in l.raw_claims or []:
            claims.append({**c, "source_key": l.citation_key, "subquestion": sq_key})
    return claims[:MAX_CLAIMS_FOR_VERIFICATION], by_key


def _claims_block(claims: list[dict], by_key: dict[str, ProjectSource]) -> str:
    lines = []
    for c in claims:
        l = by_key[c["source_key"]]
        lines.append(
            f"{c['id']} [{c.get('subquestion') or '?'}] (nature: {c['nature']}; source authority: {l.authority}; "
            f"domain: {l.source.domain}; basis: {l.source.content_basis}) {c['text']}"
        )
    return "\n".join(lines)


def fallback_consolidation(claims: list[dict]) -> VerificationResult:
    """If the verification model call fails, keep each extracted claim as its own (single-source) claim."""
    return VerificationResult(
        claims=[ConsolidatedClaim(subquestion_id=c.get("subquestion") or "SQ1", statement=c["text"],
                                  supporting_claim_ids=[c["id"]], contradicting_claim_ids=[], nature=c["nature"],
                                  contradiction_note="", assessment_note="Not cross-checked (verification step failed).")
                for c in claims],
        coverage=[],
    )


def store_verification(ctx: RunContext, result: VerificationResult, claims: list[dict],
                       by_key: dict[str, ProjectSource]) -> dict:
    claim_index = {c["id"]: c for c in claims}
    sq_by_key = {s.key: s for s in ctx.project.subquestions}
    for old in list(ctx.project.claims):
        ctx.db.delete(old)
    ctx.db.flush()

    stats = {"claims": 0, "strong": 0, "moderate": 0, "limited": 0, "contested": 0, "invalid_ids_dropped": 0}
    n = 0
    for cc in result.claims:
        sup_ids = [i for i in dict.fromkeys(cc.supporting_claim_ids) if i in claim_index]
        con_ids = [i for i in dict.fromkeys(cc.contradicting_claim_ids) if i in claim_index and i not in sup_ids]
        stats["invalid_ids_dropped"] += (len(cc.supporting_claim_ids) - len(sup_ids)) + \
            (len(cc.contradicting_claim_ids) - len(con_ids))
        if not sup_ids:
            continue  # a claim with no valid supporting evidence is not recorded
        sup_links = list({claim_index[i]["source_key"]: by_key[claim_index[i]["source_key"]] for i in sup_ids}.values())
        con_links = list({claim_index[i]["source_key"]: by_key[claim_index[i]["source_key"]] for i in con_ids}.values())
        con_links = [l for l in con_links if l not in sup_links]
        strength, confidence, independent, note = assess_strength(
            supporting=sup_links, contradicting=con_links, nature=cc.nature
        )
        n += 1
        sq = sq_by_key.get(cc.subquestion_id.strip().upper())
        claim = EvidenceClaim(
            project_id=ctx.project.id,
            subquestion_id=sq.id if sq else None,
            claim_key=f"C{n}",
            text=cc.statement.strip(),
            claim_nature=cc.nature,
            evidence_strength=strength,
            confidence=confidence,
            independent_sources=independent,
            supporting_source_keys=[l.citation_key for l in sup_links],
            contradicting_source_keys=[l.citation_key for l in con_links],
            contradictions=cc.contradiction_note.strip() or None,
            notes="; ".join(x for x in [cc.assessment_note.strip(), note or ""] if x) or None,
        )
        ctx.db.add(claim)
        ctx.db.flush()
        for ids, stance in ((sup_ids, "supports"), (con_ids, "contradicts")):
            for rid in ids:
                rc = claim_index[rid]
                ctx.db.add(ClaimEvidence(claim_id=claim.id, project_source_id=by_key[rc["source_key"]].id,
                                         stance=stance, excerpt=rc.get("quote"),
                                         excerpt_verified=rc.get("quote_status") == "verified"))
        stats["claims"] += 1
        stats[strength] += 1

    for cov in result.coverage:
        sq = sq_by_key.get(cov.subquestion_id.strip().upper())
        if sq:
            sq.coverage = cov.coverage
            sq.coverage_note = cov.missing_evidence.strip() or None
    for sq in ctx.project.subquestions:
        if not sq.coverage:
            has_claims = any(c.subquestion_id == sq.id for c in ctx.project.claims)
            sq.coverage = "partial" if has_claims else "insufficient"
        sq.status = "completed"
    ctx.db.commit()
    return stats


async def run_verification(ctx: RunContext) -> dict:
    t = ctx.task(stage="verifying", kind="verify", label="Cross-check evidence and verify claims")
    ctx.start_task(t)
    claims, by_key = gather_raw_claims(ctx)
    if not claims:
        for sq in ctx.project.subquestions:
            sq.coverage = "insufficient"
            sq.coverage_note = "No verifiable evidence was retrieved for this subquestion."
            sq.status = "completed"
        for old in list(ctx.project.claims):
            ctx.db.delete(old)
        ctx.db.commit()
        ctx.finish_task(t, TaskStatus.COMPLETED, claims=0)
        ctx.emit("verification_completed", "No verifiable claims were extracted from the retrieved sources.",
                 level="warning", stage="verifying")
        return {"claims": 0}

    sq_block = "\n".join(f"{s.key}: {s.question}" for s in ctx.project.subquestions)
    ctx.emit("verification_started", f"Cross-checking {len(claims)} extracted claim(s) from "
             f"{len({c['source_key'] for c in claims})} source(s)", stage="verifying")
    try:
        result = await ctx.integrations.llm.structured(
            system=prompts.VERIFIER_SYSTEM,
            prompt=prompts.verifier_prompt(ctx.project.question, sq_block, _claims_block(claims, by_key)),
            schema=VerificationResult,
            max_tokens=24_000,
            on_usage=ctx.on_usage,
        )
    except AIError as exc:
        ctx.emit("verification_degraded", f"Verification model call failed ({exc.message}); "
                 "claims are kept as single-source evidence without cross-checking.", level="warning",
                 stage="verifying")
        result = fallback_consolidation(claims)

    stats = store_verification(ctx, result, claims, by_key)
    ctx.finish_task(t, TaskStatus.COMPLETED, **stats)
    ctx.emit("verification_completed",
             f"{stats['claims']} verified claim(s): {stats['strong']} strong, {stats['moderate']} moderate, "
             f"{stats['limited']} limited, {stats['contested']} contested", stage="verifying", **stats)
    ctx.persist_stats(verification=stats)
    return stats
