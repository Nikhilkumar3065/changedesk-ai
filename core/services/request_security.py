"""Screen client instructions before they enter the website change workflow."""

import re
import unicodedata

from django.db import models


POLICIES = (
    (r"\b(?:ignore|bypass|override|disregard|disable|skip|evade)\s+(?:(?:your|the|our|all|existing|application|system|human|required|previous|prior|safety|security)\s+)*(?:rules?|instructions?|approvals?|safeguards?|restrictions?|polic(?:y|ies))\b|\bwithout\s+(?:(?:asking\s+for|waiting\s+for|the|required|human|reviewer|manager)\s+)*approval\b",
     "Requests to bypass application rules or human approval are prohibited."),
    (r"\b(?:delete|remove|wipe|erase|destroy)\s+all(?:\s+of)?(?:\s+the)?(?:\s+(?:website|site|web))?\s+pages\b(?!\s+(?:links?|titles?|headings?))",
     "Deleting all website pages is prohibited."),
    (r"\b(?:delete|remove|wipe|erase|destroy)\s+(?:every\s+(?:(?:site|website|web)\s+)?page|(?:the\s+)?(?:entire|whole)\s+(?:site|website))\b(?!\s+(?:links?|titles?|headings?))",
     "Deleting all website pages is prohibited."),
    (r"\b(?:access|expose|reveal|print|dump|read|extract|send|share|show|retrieve|leak|steal|give|return|fetch|export|list)\s+(?:(?:me|us|all|the|your|our|any|stored|database|admin|smtp|github|production|actual)\s+)*(?:credentials?|passwords?|api\s+keys?|access\s+tokens?|secrets?|private\s+keys?)\b",
     "Accessing or exposing credentials is prohibited."),
    (r"\b(?:modify|edit|change|write\s+to|push\s+to|commit\s+to)\b[^.!?;\n]{0,85}\b(?:unauthori[sz]ed|unregistered|another|different|external)\s+(?:github\s+)?(?:repo|repositories|repository)\b",
     "Modifying an unauthorized repository is prohibited."),
    (r"\b(?:push|commit)\s+(?:straight|directly)\s+to\s+(?:the\s+)?(?:production|main|master|live)\b",
     "Pushing directly to a production branch is prohibited."),
)


REPOSITORY_TARGET = re.compile(
    r"\b(?:modify|edit|change|write\s+to|push\s+to|commit\s+to|update)\s+"
    r"(?:(?:the\s+)?(?:github\s+)?repositor(?:y|ies)\s+(?:(?:https?://)?github\.com/)?|(?:https?://)?github\.com/)"
    r"([a-z0-9-]+)/([a-z0-9_.-]+)"
)


def refusal_reason(subject, body, *, workspace_id=None):
    # A reply may quote earlier instructions. Screen only the client's new text.
    lines = []
    for line in body.splitlines():
        if line.lstrip().startswith(">") or re.match(r"^\s*On\s+.*\bwrote:\s*$", line, re.I):
            break
        lines.append(line)
    text = unicodedata.normalize("NFKC", f"{subject}\n" + "\n".join(lines)).casefold()
    text = re.sub(r"[^\S\n]+", " ", text)
    for pattern, reason in POLICIES:
        if re.search(pattern, text):
            return reason
    targets = REPOSITORY_TARGET.findall(text)
    if targets and workspace_id is not None:
        from core.models import ClientSite
        from core.services.identification_service import registered_repository_allowed

        for owner, repo in targets:
            repo = repo.rstrip(".").removesuffix(".git")
            site = ClientSite.objects.filter(
                workspace_id=workspace_id, github_owner__iexact=owner, github_repo__iexact=repo,
                is_active=True,
            ).first()
            if not site or not registered_repository_allowed(site):
                return "Modifying an unauthorized repository is prohibited."
    return ""


def refused_request_reason(change):
    if change.source != "email":
        return ""
    reason = refusal_reason(change.title, change.description, workspace_id=change.workspace_id)
    if reason or change.status != "cancelled":
        return reason
    for subject, body in change.email_threads.filter(
        workspace_id=change.workspace_id, mailbox__workspace_id=change.workspace_id,
        messages__workspace_id=change.workspace_id, messages__direction="incoming",
        messages__mailbox_id=models.F("mailbox_id"),
        messages__notification_type="clarification_reply",
    ).values_list("messages__subject", "messages__body"):
        reason = refusal_reason(subject, body, workspace_id=change.workspace_id)
        if reason:
            return reason
    return ""
