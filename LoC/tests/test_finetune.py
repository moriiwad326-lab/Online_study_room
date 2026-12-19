"""ConvNeXt のファインチューニング（finetune.py）の部品を検証する。

ConvNeXt は小さい設定で組み立てるので、事前学習済みの重みのダウンロードは要らない。
"""

from pathlib import Path
import csv
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")

from models.ConvNeXT.image_feature_extractor import ConvNextBackbone, normalize_pixels
from models.core import LoCModel
from training.dataset import LoCSequenceDataset
from training.finetune import ChunkDataset, LoCFinetuneModel, ViTBackbone, with_image_features
from training.metrics import predict
from models.presence import PresenceClassifier, PresenceGate

HAND_DIM = 162
TINY_DIM = 32


def tiny_convnext():
    config = transformers.ConvNextConfig(hidden_sizes=[8, 16, 24, TINY_DIM], depths=[1, 1, 1, 1])
    return transformers.ConvNextModel(config)


def write_video(root: Path, name: str, n: int, invalid=()):
    video_dir = root / name
    video_dir.mkdir(parents=True)
    rng = np.random.default_rng(len(name))
    frames = np.arange(n) * 5
    np.savez(video_dir / "features.npz", frames=frames,
             image=rng.normal(size=(n, TINY_DIM)).astype(np.float32),
             hand=rng.normal(size=(n, HAND_DIM)).astype(np.float32))
    with open(video_dir / "labels.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["frame", "LoC"])
        for i, frame in enumerate(frames):
            writer.writerow([frame, -1 if i in invalid else 10 + i])
    return video_dir


def test_backbone_trains_only_the_last_stages():
    backbone = ConvNextBackbone(tiny_convnext(), train_stages=2)
    model = backbone.model

    assert not any(p.requires_grad for p in model.embeddings.parameters())
    for stage in model.encoder.stages[:2]:
        assert not any(p.requires_grad for p in stage.parameters())
    for stage in model.encoder.stages[2:]:
        assert all(p.requires_grad for p in stage.parameters())
    assert all(p.requires_grad for p in model.layernorm.parameters())

    backbone.train()
    assert not model.encoder.stages[0].training  # 凍結部分は drop path を効かせない
    assert model.encoder.stages[3].training


def test_backbone_matches_convnext_pooler_output():
    convnext = tiny_convnext().eval()
    backbone = ConvNextBackbone(convnext, train_stages=2).eval()
    pixels = torch.randint(0, 256, (2, 3, 64, 64), dtype=torch.uint8)
    normalized = normalize_pixels(pixels)

    with torch.no_grad():
        expected = convnext(pixel_values=normalized).pooler_output
        actual = backbone(normalized)

    assert torch.allclose(actual, expected, atol=1e-5)


def tiny_vit():
    config = transformers.ViTConfig(hidden_size=TINY_DIM, num_hidden_layers=4, num_attention_heads=2,
                                    intermediate_size=64, image_size=64, patch_size=16)
    return transformers.ViTModel(config, add_pooling_layer=False)


def test_vit_backbone_trains_only_the_last_blocks():
    backbone = ViTBackbone(tiny_vit(), train_blocks=2)
    model = backbone.model

    assert not any(p.requires_grad for p in model.embeddings.parameters())
    for layer in backbone.layers[:2]:
        assert not any(p.requires_grad for p in layer.parameters())
    for layer in backbone.layers[2:]:
        assert all(p.requires_grad for p in layer.parameters())
    assert all(p.requires_grad for p in model.layernorm.parameters())
    assert backbone.out_dim == TINY_DIM

    backbone.train()
    assert not backbone.layers[0].training
    assert backbone.layers[3].training


def test_vit_backbone_matches_vit_cls_output():
    vit = tiny_vit().eval()
    backbone = ViTBackbone(vit, train_blocks=2).eval()
    normalized = normalize_pixels(torch.randint(0, 256, (2, 3, 64, 64), dtype=torch.uint8))

    with torch.no_grad():
        expected = vit(pixel_values=normalized).last_hidden_state[:, 0]
        actual = backbone(normalized)

    assert actual.shape == (2, TINY_DIM)
    assert torch.allclose(actual, expected, atol=1e-5)


def test_chunk_forward_equals_running_each_window():
    torch.manual_seed(0)
    seq_len, length = 3, 6
    model = LoCFinetuneModel(ConvNextBackbone(tiny_convnext(), train_stages=1),
                             LoCModel(img_dim=TINY_DIM), seq_len).eval()
    pixels = torch.randint(0, 256, (2, length, 3, 32, 32), dtype=torch.uint8)
    hand = torch.randn(2, length, HAND_DIM)

    with torch.no_grad():
        out = model(pixels, hand)
        features = model.embed(pixels.flatten(0, 1)).view(2, length, -1)
        expected = torch.stack([
            model.head(features[:, end - seq_len + 1:end + 1], hand[:, end - seq_len + 1:end + 1])[:, 0]
            for end in range(seq_len - 1, length)
        ], dim=1)

    assert out.shape == (2, length - seq_len + 1)
    assert torch.allclose(out, expected, atol=1e-5)


def test_chunks_cover_every_labeled_window(tmp_path):
    write_video(tmp_path, "a", 20, invalid={9})
    write_video(tmp_path, "b", 7)
    base = LoCSequenceDataset(tmp_path, seq_len=4, subset="all")
    pixels = [np.full((len(h), 3, 8, 8), i, np.uint8) for i, h in enumerate(base._hand)]
    chunks = ChunkDataset(base, pixels, windows_per_chunk=3)

    for epoch in range(3):
        chunks.set_epoch(epoch)
        covered = set()
        for index in range(len(chunks)):
            px, hand, target, mask = chunks[index]
            video, first_end = chunks.chunks[index]
            assert px.shape == (chunks.length, 3, 8, 8)
            assert int(px[0, 0, 0, 0]) == video
            assert hand.shape == (chunks.length, HAND_DIM)
            for offset in range(3):
                end = first_end + offset
                expected = chunks.labels[video].get(end)
                assert bool(mask[offset]) == (expected is not None)
                if expected is not None:
                    assert float(target[offset]) == pytest.approx(expected)
                    covered.add((video, end))
        assert covered == {(v, p) for v, p, _ in base.samples}


def test_swapping_image_features_keeps_windows(tmp_path):
    write_video(tmp_path, "a", 10)
    base = LoCSequenceDataset(tmp_path, seq_len=3, subset="all")
    zeros = [np.zeros_like(image) for image in base._image]

    swapped = with_image_features(base, zeros)
    result = predict(LoCModel(img_dim=TINY_DIM), swapped, torch.device("cpu"))

    assert swapped.samples == base.samples
    assert not np.array_equal(base._image[0], swapped._image[0])  # 元のデータセットは変えない
    assert len(result["pred"]) == len(base)


def test_presence_gate_accepts_a_bundled_state():
    classifier = PresenceClassifier()
    gate = PresenceGate({"model_state_dict": classifier.state_dict(), "threshold": 0.7},
                        window=2, device=torch.device("cpu"))

    assert gate.threshold == 0.7
    assert gate.push(np.zeros(768, np.float32)) is False
