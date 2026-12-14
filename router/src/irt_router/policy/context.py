"""V5 experimental context signals. No client-supplied domain, difficulty or score."""

import re
from bisect import bisect

LEVELS = ("easy", "medium", "hard", "very_hard", "extreme")
DEFINITION = re.compile(r"(?:[\w -]{1,48} là gì|what is [\w -]{1,48})[?.!]*", re.IGNORECASE)
SIMPLE = re.compile(
    r"""(?:dịch (?:sang tiếng (?:anh|việt): .+|["“].+["”] sang tiếng (?:anh|việt).?)"""
    r"|translate .+ (?:to|into) (?:english|vietnamese).?|xin chào[!.]?|chào bạn[!.]?"
    r"|chuyển [\w ]+ sang chữ (?:hoa|thường): .+|trích xuất ngày trong câu sau: .+)",
    re.IGNORECASE,
)
LIVE = re.compile(r"\b(hôm nay|hiện tại|mới nhất|bây giờ|đơn hàng của tôi|today|latest|real.time|current price)\b")
SENSITIVE = re.compile(
    r"\b(liều dùng|kê đơn|chẩn đoán|điều trị|tư vấn pháp lý|kiện tụng|bồi thường|ghi nợ|đầu tư|"
    r"tái cơ cấu nợ|diagnos\w*|dosage|prescri\w*|legal advice|investment advice)\b"
)
COMPLEX = re.compile(
    r"\b(chứng minh|tối ưu hóa|phân tích|thiết kế|kiểm tra xung đột|đánh giá rủi ro|"
    r"mọi nghiệm|trade.off|prove|design|analyze|analyse|debug|compare|so sánh)\b"
)
DOMAIN_HINTS = {
    "ky_thuat": r"api|sql|python|postgresql|thuật toán|phần mềm|docker|javascript|kubernetes|cpu|http|mã nguồn",
    "tai_chinh_ngan_hang": r"lãi kép|lãi suất|gdp|ngân hàng|tín dụng|ghi nợ|tài chính|tái cơ cấu nợ|giá vàng|bonds?",
    "phap_ly": r"hợp đồng|điều khoản|bồi thường|nda|pháp lý|legal|contract",
    "y_te": r"bmi|xét nghiệm|chẩn đoán|điều trị|liều dùng|bệnh nhân|medical|patient",
}


def standalone(req):
    if any(req.get(k) for k in ("tools", "tool_choice", "choices", "system", "response_format", "request")):
        return ""
    messages = req.get("messages")
    if not messages:
        text = req.get("question")
    elif len(messages) == 1 and messages[0].get("role") == "user" and not req.get("question"):
        text = messages[0].get("content")
    else:
        return ""
    return text.strip() if isinstance(text, str) and len(text) <= 128 else ""


def canonical(req):
    """Canonicalize only short definitions for the encoder, never the provider payload."""
    text = standalone(req)
    if not DEFINITION.fullmatch(text):
        return req
    text = text.rstrip("?.!").strip() + "?"
    if req.get("messages"):
        return {**req, "messages": [{**req["messages"][0], "content": text}]}
    return {**req, "question": text}


def profiles(heads, embeddings, requests, parsed):
    domains = heads["domain"].predict(embeddings)
    tasks = heads["use_case"].predict(embeddings)
    failure = heads["difficulty"].predict(embeddings)
    return [
        describe(req, item, str(domain), str(task), float(rate), heads["advantage"])
        for req, item, domain, task, rate in zip(requests, parsed, domains, tasks, failure, strict=True)
    ]


def describe(req, item, domain, task, rate, evidence):
    short = standalone(req)
    text = item["last_user"][:4096].lower()
    if short:
        for label, words in DOMAIN_HINTS.items():
            if re.search(r"\b(?:" + words + r")\b", text):
                domain = label
                break
    context = "multi_turn" if item["prior_text"] else "document" if len(item["full_question"]) > 1500 else "single"
    capability = "text"
    if item["tools"]:
        capability, task = "tools", "agent_tool"
    elif req.get("response_format"):
        capability = "structured"
    elif LIVE.search(text):
        capability = "external_data"
    elif task == "rag_qa" and context == "document":
        capability = "retrieval"
    hard = len(COMPLEX.findall(text))
    sensitive = bool(SENSITIVE.search(text))
    risk = "medium" if domain in ("y_te", "phap_ly", "tai_chinh_ngan_hang") else "low"
    if sensitive:
        risk = "high"
    if re.search(r"\b(cấp cứu|khẩn cấp|emergency|overdose)\b", text):
        risk = "critical"
    level = bisect((0.07, 0.18, 0.32, 0.50), rate)
    if hard or sensitive or risk == "critical":
        level = max(level, 3 if sensitive or hard > 1 else 2)
    if hard and re.search(r"\b(giả thuyết|bài toán mở|conjecture|hypothesis|open problem)\b", text):
        level = 4
    simple = bool(
        short
        and not hard
        and level < 4
        and risk in ("low", "medium")
        and capability == "text"
        and (DEFINITION.fullmatch(short) or SIMPLE.fullmatch(short))
    )
    if simple:
        level = 0
        if DEFINITION.fullmatch(short):
            task = "knowledge_qa"
        elif text.startswith(("dịch ", "translate ")):
            task = "translation"
    return {
        "domain": domain,
        "task": task,
        "complexity": LEVELS[level],
        "risk": risk,
        "context": context,
        "capability": capability,
        "simple": simple,
        "advantage": evidence.get((domain, task), {}),
    }


def select(profile, pool, probabilities, costs, tau, baseline):
    """Rank only inside the feasible lambda pool. Keep the original calibrated probabilities."""
    if "semantic_score" in profile and profile["confidence"] >= 0.55:
        if profile["complexity"] == "easy" and profile["risk"] in ("low", "medium") and not profile["simple"]:
            minimum = max(tau, probabilities[baseline] - 0.07)
            options = [m for m in pool if probabilities[m] >= minimum and costs[m] < costs[baseline]]
            if options:
                return min(options, key=costs.get), "semantic_easy"
        if profile["complexity"] in ("very_hard", "extreme"):
            # Retain a cost penalty and an absolute incremental budget, even for the top tier.
            limit = 0.006 if profile["complexity"] == "extreme" else 0.003
            options = [m for m in pool if costs[m] <= costs[baseline] + limit]
            best = max(options, key=lambda m: probabilities[m] - 12 * costs[m])
            if probabilities[best] >= probabilities[baseline] + 0.02:
                return best, "semantic_quality"
    if profile["simple"]:
        qualified = [m for m in pool if probabilities[m] >= tau]
        if qualified:
            cheap = min(qualified, key=costs.get)
            if costs[cheap] < costs[baseline]:
                return cheap, "simple_task"
    if profile["risk"] in ("high", "critical") or profile["complexity"] in ("very_hard", "extreme"):
        # Balanced mode only. An uncertain difficulty estimate must not discard the cost penalty.
        upgrades = [
            m
            for m in pool
            if probabilities[m] >= probabilities[baseline] + 0.05
            and costs[m] <= min(2 * costs[baseline], costs[baseline] + 0.002)
        ]
        if upgrades:
            return max(upgrades, key=lambda m: (probabilities[m], -costs[m])), "quality"
    elif profile["capability"] != "external_data":
        # Use matched training evidence only as a tie breaker between near-equivalent options.
        near = [
            m
            for m in pool
            if probabilities[m] >= max(tau, probabilities[baseline] - 0.015)
            and costs[m] <= costs[baseline]
            and m in profile["advantage"]
        ]
        if baseline in near:
            best = max(near, key=lambda m: (probabilities[m] + 0.25 * profile["advantage"][m], -costs[m]))
            if best != baseline:
                return best, "domain_task"
    return baseline, ""
