from types import SimpleNamespace

import numpy as np
import torch

from irt_router.embedding.encoder import SentenceEncoder


def test_length_aware_microbatch_limits_padding_and_preserves_order():
    encoder = SentenceEncoder.__new__(SentenceEncoder)
    encoder.hidden_size = 2
    encoder.pad_id = 0
    encoder.pooling = "mean"
    shapes = []

    def forward(input_ids, attention_mask):
        shapes.append(tuple(input_ids.shape))
        hidden = torch.stack((input_ids.float(), torch.ones_like(input_ids).float()), dim=-1)
        return SimpleNamespace(last_hidden_state=hidden)

    encoder.encoder = forward
    sequences = [[4] * 32, [1] * 4, [3] * 24, [2] * 5]
    batched = encoder.encode_sequences(sequences, limit_padding=True)
    assert shapes == [(2, 5), (2, 32)]
    individual = np.vstack([encoder.encode_sequences([sequence]) for sequence in sequences])
    np.testing.assert_allclose(batched, individual)
