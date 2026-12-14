"""Optional V4 arithmetic routing for standalone, balanced Auto requests."""

import re

POSITIVE = (
    "{}",
    "{}?",
    "{} = ?",
    "{} bằng mấy",
    "{} bằng bao nhiêu?",
    "{} = bao nhiêu",
    "tính {}",
    "kết quả của {} là gì?",
    "what is {}?",
    "calculate {}",
    "{} = mấy?",
)


def normalize(text):
    return re.sub(r"[0-9]+", "#", text.lower().replace("×", "*")).replace(" ", "").rstrip("?")


def eligible(req, model):
    """Abstain on contextual requests, unknown vocabulary and unbounded expressions."""
    if req.get("model", "auto") != "auto" or any(
        req.get(k)
        for k in (
            "system",
            "tools",
            "tool_choice",
            "choices",
            "response_format",
            "question",
            "request",
        )
    ):
        return False
    messages = req.get("messages") or []
    if not isinstance(messages, list) or len(messages) != 1 or not isinstance(messages[0], dict):
        return False
    if messages[0].get("role") != "user" or set(messages[0]) != {"role", "content"}:
        return False
    text = messages[0].get("content")
    if not isinstance(text, str) or len(text) > 64:
        return False
    text = text.strip()
    if not re.fullmatch(r"[^0-9+*×=\-?]*[0-9]{1,2} *[-+*×] *[0-9]{1,2}[^0-9+*×\-?]*\??", text):
        return False
    words = re.sub(r"[0-9]+", " ", text.lower().replace("×", "*"))
    if set(re.findall(r"\w+|[^\w ]", words)) - VOCABULARY:
        return False
    return bool(model.predict_proba([normalize(text)])[0, 1] >= 0.95)


VOCABULARY = {token for fmt in POSITIVE for token in re.findall(r"\w+|[^\w ]", fmt.format(""))}
VOCABULARY.update({"+", "-", "*"})


def decide(engine, req, pred, classifier, headers=None):
    profile = pred.get("profile")
    result = _decide(engine, req, pred, classifier, headers)
    if profile:
        labels = {k: profile[k] for k in ("domain", "task", "complexity", "risk", "context", "capability")}
        if result["reason"].startswith("simple_arithmetic:"):
            labels.update(complexity="easy", task="calculation")
        if "semantic_score" in profile:
            labels["semantic_score"] = profile["semantic_score"]
        result["signals"].update(labels)
        result["reason"] += " | " + " ".join(f"{k}={v}" for k, v in labels.items())
    return result


def _decide(engine, req, pred, classifier, headers):
    """Only override the default balanced decision if a cheaper qualified choice exists."""
    args = pred["P"], pred["p_group"]
    base = engine.decide(req, *args, headers, profile=pred.get("profile"))
    meta = base["client_metadata"]
    if (
        classifier is None
        or base["mode"] != "can_bang"
        or base["fallback"]
        or base["hitl_required"]
        or meta["tau"] is not None
        or meta["selection_rule"]
        or not eligible(req, classifier)
    ):
        return base
    trial = engine.decide(
        {**req, "metadata": {**(req.get("metadata") or {}), "selection_rule": "threshold"}}, *args, headers
    )
    costs = base["est_cost_usd"]
    if trial["fallback"] or costs[trial["model"]] >= costs[base["model"]]:
        return base
    return {**trial, "reason": "simple_arithmetic: " + trial["reason"]}
