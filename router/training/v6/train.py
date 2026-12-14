"""Fit a semantic difficulty head in a container without benchmark mounts."""

import json
import pickle
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold

from irt_router.embedding.encoder import SentenceEncoder
from irt_router.policy.semantic import features, normalize

PREFIXES = (
    "",
    "Bạn có thể giúp tôi việc này không? ",
    "Yêu cầu của tôi là như sau. ",
    "Mình muốn hiểu rõ hơn, giúp mình nhé. ",
    "Bài tập hôm nay của nhóm như sau. ",
    "Đây là một nội dung trong buổi thảo luận của câu lạc bộ. Hãy trả lời bằng tiếng Việt. ",
    "Mình đang chuẩn bị tài liệu cho buổi học vào cuối tuần. Câu hỏi của một bạn trong lớp được ghi lại dưới đây. ",
    "Bọn mình đang thử một cách ghi phiếu mới cho các yêu cầu gửi đến buổi tư vấn. Phiếu này được chuyển từ nhóm phía nam vào chiều qua. Nội dung cần trả lời như sau. ",
)


def data():
    level = None
    for idx, line in enumerate(Path(__file__).with_name("intents.txt").read_text().splitlines()):
        if line.isdigit():
            level = int(line)
        elif line.strip():
            for prefix in PREFIXES:
                msg = {"role": "user", "content": prefix + line}
                yield normalize({"messages": [msg]})["messages"][0]["content"], level, idx


def fit(x, texts, y, indices):
    words = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True).fit(texts[indices])
    center = x[indices].mean(axis=0)
    matrix = features(texts[indices], x[indices], center, words)
    clf = LogisticRegression(C=2.0, max_iter=500).fit(matrix, y[indices])
    assert list(clf.classes_) == [1, 2, 3, 4, 5]
    return {"words": words, "center": center, "clf": clf}


def main():
    source, dest = Path("/v5/predictor"), Path("/v6/predictor")
    cfg = json.loads((source / "config.json").read_text())
    emb = cfg["embedding"]
    encoder = SentenceEncoder(
        emb["hf_model"], revision=emb["revision"], max_length=emb["max_length"], prefix=emb["prefix"]
    )
    texts, y, groups = map(np.array, zip(*data(), strict=True))
    assert len(set(texts)) == len(texts) and len(set(Counter(y).values())) == 1
    x = encoder.encode_sequences([encoder.sequence_b1(emb["prefix"] + s) for s in texts])
    pred = np.zeros_like(y)
    for tr, va in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=135).split(x, y, groups):
        model = fit(x, texts, y, tr)
        pred[va] = model["clf"].predict(features(texts[va], x[va], model["center"], model["words"]))
    print(f"Grouped CV {sum(pred == y)}/{len(y)} on {len(set(groups))} seeds")
    model = fit(x, texts, y, np.arange(len(y)))
    shutil.copytree(source, dest)
    with (dest / "semantic.pkl").open("wb") as f:
        pickle.dump(model, f)
    cfg.update(
        version="v6-trial",
        exp_name="v6_semantic",
        semantic_examples=len(texts),
        description="V5 IRT plus Vietnamese five-level difficulty classifier",
    )
    registry = json.loads(Path("/v5/models.json").read_text())
    registry.update(predictor_version=cfg["version"], predictor_exp=cfg["exp_name"])
    for path, obj in [(dest / "config.json", cfg), (dest.parent / "models.json", registry)]:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
