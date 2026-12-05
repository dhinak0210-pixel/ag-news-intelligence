"""Neural text classification architectures (TextCNN and TextBiGRU) for AG News."""

from __future__ import annotations

import io
from typing import Iterable

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence


class TextCNN(nn.Module):
    """Multi-kernel 1D convolutional text classifier (Kim 2014 style)."""

    def __init__(
        self,
        vocab_size: int,
        embed_dim: int = 64,
        num_filters: int = 64,
        kernel_sizes: Iterable[int] = (2, 3, 4),
        num_classes: int = 4,
        dropout: float = 0.3,
        padding_idx: int = 0,
    ) -> None:
        super().__init__()
        self.padding_idx = padding_idx
        self.kernel_sizes = tuple(int(k) for k in kernel_sizes)
        self.max_kernel_size = max(self.kernel_sizes)

        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=padding_idx)
        self.convs = nn.ModuleList(
            [
                nn.Conv1d(in_channels=embed_dim, out_channels=num_filters, kernel_size=k)
                for k in self.kernel_sizes
            ]
        )
        self.dropout = nn.Dropout(dropout)
        self.classifier = nn.Linear(num_filters * len(self.kernel_sizes), num_classes)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        """Compute class logits for token ID tensor of shape (batch_size, seq_len)."""
        if input_ids.size(1) < self.max_kernel_size:
            pad_len = self.max_kernel_size - input_ids.size(1)
            input_ids = F.pad(input_ids, (0, pad_len), value=self.padding_idx)

        # (B, L, E) -> (B, E, L) for Conv1d over sequence positions.
        embedded = self.embedding(input_ids).transpose(1, 2)
        pooled = [F.relu(conv(embedded)).max(dim=2).values for conv in self.convs]
        features = torch.cat(pooled, dim=1)
        return self.classifier(self.dropout(features))


class TextBiGRU(nn.Module):
    """Bidirectional GRU classifier with masked mean + masked max pooling."""

    def __init__(
        self,
        vocab_size: int,
        embed_dim: int = 64,
        hidden_size: int = 64,
        num_classes: int = 4,
        dropout: float = 0.3,
        padding_idx: int = 0,
    ) -> None:
        super().__init__()
        self.padding_idx = padding_idx
        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=padding_idx)
        self.gru = nn.GRU(
            input_size=embed_dim,
            hidden_size=hidden_size,
            batch_first=True,
            bidirectional=True,
        )
        self.dropout = nn.Dropout(dropout)
        self.classifier = nn.Linear(hidden_size * 2, num_classes)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        """Compute class logits for token ID tensor of shape (batch_size, seq_len)."""
        seq_len = input_ids.size(1)
        mask = input_ids != self.padding_idx
        lengths = mask.sum(dim=1)

        embedded = self.embedding(input_ids)
        safe_lengths = lengths.clamp(min=1).cpu()
        packed = pack_padded_sequence(
            embedded,
            safe_lengths,
            batch_first=True,
            enforce_sorted=False,
        )
        packed_out, _ = self.gru(packed)
        out, _ = pad_packed_sequence(
            packed_out,
            batch_first=True,
            total_length=seq_len,
        )

        mask_f = mask.unsqueeze(-1).to(out.dtype)
        denom = lengths.clamp(min=1).unsqueeze(-1).to(out.dtype)
        mean_pool = (out * mask_f).sum(dim=1) / denom

        masked_out = out.masked_fill(~mask.unsqueeze(-1), float("-inf"))
        max_pool = masked_out.max(dim=1).values
        has_tokens = (lengths > 0).unsqueeze(-1)
        max_pool = torch.where(has_tokens, max_pool, torch.zeros_like(max_pool))

        # Additive combination of masked mean and masked max pooling (128 dims).
        pooled = mean_pool + max_pool
        return self.classifier(self.dropout(pooled))


def count_trainable_parameters(model: nn.Module) -> int:
    """Return total count of trainable parameters in a PyTorch module."""
    return sum(p.numel() for p in model.parameters() if p.requires_grad)


def estimate_serialized_size_bytes(model: nn.Module) -> int:
    """Measure uncompressed torch.save(state_dict) footprint in memory."""
    buffer = io.BytesIO()
    torch.save(model.state_dict(), buffer)
    return buffer.getbuffer().nbytes
