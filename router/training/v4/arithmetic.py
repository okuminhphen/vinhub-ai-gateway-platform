"""Training data for the V4 trial. Task labels describe request type only, never provider success."""

from __future__ import annotations

import random
from itertools import product

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from irt_router.policy.arithmetic import POSITIVE, normalize

NEGATIVE = (
    "chứng minh {} bằng quy nạp",
    "giải thích {}",
    "{} = 4?",
    "viết code tính {}",
    "{} trong hệ nhị phân",
    "{} mod 7",
    "{} mg",
    "{} và 1+2",
    "why is {} true?",
    "{} bằng mấy, giải thích",
    "dịch câu {} sang tiếng Anh",
    "tính {} rồi bình phương",
)


def training_pairs():
    # Reserve all single-digit pairs for evaluation, including 2 + 2.
    rng = random.Random(135)
    for a, b, op in rng.sample(list(product(range(10, 100), range(10, 100), "+-*")), 1500):
        expr = f"{a} {op} {b}"
        yield rng.choice(POSITIVE).format(expr), 1
        yield rng.choice(NEGATIVE).format(expr), 0


def train():
    texts, targets = zip(*training_pairs())
    model = make_pipeline(
        TfidfVectorizer(analyzer="char", ngram_range=(1, 4), lowercase=False),
        LogisticRegression(C=5, max_iter=300),
    )
    return model.fit([normalize(t) for t in texts], targets)
