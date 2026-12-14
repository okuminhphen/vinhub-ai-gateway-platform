"""V6: task difficulty is a separate prediction from calibrated IRT success."""

import re
import unicodedata

from .context import LEVELS, canonical

VIETNAMESE = re.compile(r"[ăâêôơưđàáảãạèéẻẽẹìíỉĩịòóỏõọùúủũụỳýỷỹỵấ-ự]", re.IGNORECASE)
INTERROGATIVE = re.compile(
    r"\b(bao nhiêu|thế nào|thế nào là|ra sao|gì|làm sao|tại sao|vì sao|khi nào|ở đâu|"
    r"ai|nào|mấy|có phải|bằng cách nào)\b|\bkhông[?.]?$", re.IGNORECASE
)

MARKERS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"trích|ghi lại|chép|chỉ cần|chỉ bằng|chỉ lấy|lấy ra|riêng|đúng tên|mã của|đọc lại",
        r"là gì|khái niệm|định nghĩa|tên gọi|đơn vị|nêu tên|có nghĩa|ai là|nghĩa của",
        r"tính |bao nhiêu|tỷ lệ|phần trăm|đổi |bằng mấy|trung bình",
        r"ví dụ|giải thích|so sánh|phân biệt|minh họa|vì sao|tại sao",
        r"đề xuất|thiết kế|xây dựng|phân tích|mô hình|trường hợp|điều kiện|lập bảng|kiểm tra",
        r"chứng minh|dẫn xuất|suy ra|biện minh|bất biến|phản ví dụ|chứng chỉ|đối ví dụ",
        r"tối ưu|tối thiểu|cực tiểu|giới hạn|hội tụ|ổn định|tương đương|ràng buộc",
        r"cận dưới|cận trên|tiệm cận|nhận dạng|đối ngẫu|bất khả|đầy đủ|định lý|tổng quát|phân loại",
        r"\d+(?:[,.]\d+)?",
    )
]


def normalize(req):
    """Normalize terminal punctuation on a copy of standalone prose only."""
    req = canonical(req)
    messages = req.get("messages") or []
    if (
        len(messages) != 1
        or messages[0].get("role") != "user"
        or any(req.get(k) for k in ("system", "question", "tools", "choices", "response_format", "tool_choice"))
    ):
        return req
    text = messages[0].get("content")
    if not isinstance(text, str) or len(text) > 1000 or any(c in text for c in "\n\x60{}<>"):
        return req
    text = unicodedata.normalize("NFC", text.strip())
    if not VIETNAMESE.search(text):
        return req
    if re.search(r"[^\W\d_][.?]?$", text):
        # Preserve interrogative intent instead of turning questions into statements.
        last = re.split(r"[.!?]\s+", text)[-1]
        text = text.rstrip("?.") + ("?" if INTERROGATIVE.search(last) else ".")
    return {**req, "messages": [{**messages[0], "content": text}]}


def features(texts, embeddings, center, vectorizer):
    import numpy as np
    from scipy.sparse import hstack
    from sklearn.preprocessing import normalize as unit

    markers = np.array([[min(len(p.findall(text)), 3) for p in MARKERS] for text in texts])
    return hstack([unit(embeddings - center) * 2, vectorizer.transform(texts), markers * 0.7], format="csr")


def enrich(model, embeddings, parsed, contexts):
    texts = [item["last_user"][:4096] for item in parsed]
    matrix = features(texts, embeddings, model["center"], model["words"])
    for info, text, item, probs in zip(contexts, texts, parsed, model["clf"].predict_proba(matrix), strict=True):
        if (
            info["context"] != "single"
            or item["system_text"]
            or info["capability"] != "text"
            or item["choices"]
            or not VIETNAMESE.search(text)
            or len(text) > 1000
        ):
            continue
        score = sum((i + 1) * float(p) for i, p in enumerate(probs))
        level = int(probs.argmax())
        if info["simple"]:
            level = 0
        if info["risk"] in ("high", "critical"):
            level = max(level, 2)
        info.update(complexity=LEVELS[level], semantic_score=round(score, 3), confidence=float(max(probs)))
