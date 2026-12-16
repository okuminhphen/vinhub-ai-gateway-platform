"""Bootstrap from a known template already approved for production."""

from src.models.policy import PolicyDraft, PolicyVersion


def bootstrap_candidate(application_id: str, template: PolicyVersion | None) -> PolicyDraft | None:
    if template is None or template.snapshot.scope != "global":
        return None
    fields = template.snapshot.model_dump(include=set(PolicyDraft.model_fields), exclude={"scope"})
    return PolicyDraft.model_validate({**fields, "application_id": application_id})

