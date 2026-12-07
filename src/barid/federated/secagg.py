"""Secure aggregation, simulated in one process: the server learns the sum and nothing else.

Pairwise additive masking, the core of Bonawitz et al. (2017). Each client encodes its vector
as fixed-point integers modulo ``2^bits``. Every pair of clients ``i < j`` shares a mask
``m_ij`` drawn uniformly from the ring; client ``i`` adds it and client ``j`` subtracts it.
Each masked vector on its own is uniform on the ring whatever the client's vector (a one-time
pad), and the masks cancel exactly in the sum, so the server decodes the sum of the clients'
vectors and learns nothing else about any one of them. ``tests/federated/test_privacy.py``
checks both, exhaustively on a small ring.

What is simulated, and what a deployment adds:

* **Key agreement.** Here each pair's mask seed is 128 bits from the operating system's
  random source (or a test seed), handed to the two clients directly. A deployment derives it
  by Diffie-Hellman between the two clients, with public keys relayed and signed through the
  server, so the server never holds a seed.
* **The mask generator.** Masks are expanded from the seed with NumPy's PCG64, which is fast
  and uniform but not cryptographic. A deployment uses a cryptographic generator (AES in
  counter mode, or ChaCha20) keyed by the agreed secret.
* **Dropout.** Every enrolled client must report: one missing masked vector leaves its masks
  in the sum and the result is noise, so :meth:`SecureAggregator.aggregate` refuses the round
  (:class:`DropoutError`). Bonawitz et al. recover by having each client Shamir-share its
  mask secrets, so any ``t`` survivors can rebuild a dropped client's masks; that, and the
  second (self) mask that keeps a late client safe, are not simulated.
* **Threat model.** One honest-but-curious server and no client colluding with it. A
  deployment also needs authenticated channels and defences against a server that lies about
  who dropped out.

The ring has 64 bits with 32 fractional bits: a client's value is rounded to a multiple of
``2^-32``, and the sum cannot wrap while every value stays below ``2^31 / n`` in magnitude
(checked on encoding). The decoded sum therefore differs from the floating-point sum by at
most ``n * 2^-33`` per coordinate, and does not depend on the masks at all: a federation's
models are bit-for-bit the same whatever masks were drawn.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = ["DropoutError", "Ring", "SecureAggregator", "mask", "pair_masks"]

F64 = npt.NDArray[np.float64]
U64 = npt.NDArray[np.uint64]


class DropoutError(RuntimeError):
    """A round in which an enrolled client sent no masked vector: its masks cannot cancel."""


@dataclass(frozen=True, slots=True)
class Ring:
    """Fixed-point numbers modulo ``2^bits``, stored in ``uint64`` (whose arithmetic wraps)."""

    bits: int = 64
    fraction_bits: int = 32

    def __post_init__(self) -> None:
        if not 2 <= self.bits <= 64 or not 0 <= self.fraction_bits < self.bits - 1:
            msg = f"need 2 <= bits <= 64 and 0 <= fraction_bits < bits - 1: {self.bits}, {self.fraction_bits}"
            raise ValueError(msg)

    @property
    def size_mask(self) -> np.uint64:
        return np.uint64((1 << self.bits) - 1)

    def limit(self, n_terms: int) -> float:
        """Largest magnitude each of ``n_terms`` values may have so their sum cannot wrap."""
        return 2.0 ** (self.bits - 1 - self.fraction_bits) / max(n_terms, 1)

    def encode(self, values: npt.ArrayLike, n_terms: int = 1) -> U64:
        x = np.asarray(values, dtype=np.float64)
        if not np.all(np.isfinite(x)):
            msg = "cannot encode NaN or infinity"
            raise ValueError(msg)
        if x.size and float(np.max(np.abs(x))) >= self.limit(n_terms):
            msg = f"a value reaches {float(np.max(np.abs(x))):.3g}; the {n_terms}-term sum could wrap"
            raise OverflowError(msg)
        scaled = np.rint(x * 2.0**self.fraction_bits).astype(np.int64)
        return scaled.view(np.uint64) & self.size_mask

    def decode(self, encoded: U64) -> F64:
        v = np.asarray(encoded, dtype=np.uint64) & self.size_mask
        if self.bits == 64:
            signed = v.view(np.int64)
        else:
            half = np.uint64(1 << (self.bits - 1))
            signed = v.astype(np.int64) - np.where(v >= half, np.int64(1 << self.bits), np.int64(0))
        return signed.astype(np.float64) / 2.0**self.fraction_bits

    def add(self, a: U64, b: U64) -> U64:
        return (a + b) & self.size_mask

    def sub(self, a: U64, b: U64) -> U64:
        return (a - b) & self.size_mask

    def uniform(self, rng: np.random.Generator, size: int) -> U64:
        return (
            rng.integers(0, np.iinfo(np.uint64).max, size=size, dtype=np.uint64, endpoint=True)
            & self.size_mask
        )


def pair_masks(
    n_clients: int, size: int, ring: Ring, *, entropy: Sequence[int] | None = None
) -> dict[tuple[int, int], U64]:
    """One uniform mask per pair ``(i, j)``, ``i < j``, from a fresh 128-bit seed per pair.

    ``entropy`` makes the seeds reproducible (tests); by default they come from the operating
    system, which costs nothing in reproducibility because the masks cancel exactly.
    """
    masks: dict[tuple[int, int], U64] = {}
    for i in range(n_clients):
        for j in range(i + 1, n_clients):
            seed = secrets.randbits(128) if entropy is None else [*entropy, i, j]
            masks[i, j] = ring.uniform(np.random.default_rng(seed), size)
    return masks


def mask(encoded: U64, client: int, masks: Mapping[tuple[int, int], U64], ring: Ring) -> U64:
    """Client ``client``'s masked vector: plus the masks it shares upward, minus those downward."""
    out = np.asarray(encoded, dtype=np.uint64).copy()
    for (i, j), m in masks.items():
        if i == client:
            out = ring.add(out, m)
        elif j == client:
            out = ring.sub(out, m)
    return out


class SecureAggregator:
    """The server's side: it receives masked vectors and returns their decoded sum.

    It never sees a mask, a seed or an unmasked vector; :meth:`round` runs the clients' side
    (encode, mask) and the server's side (sum, decode) in one call for the simulation.
    """

    def __init__(self, clients: Sequence[str], ring: Ring | None = None) -> None:
        if len(clients) < 2 or len(set(clients)) != len(clients):
            msg = "secure aggregation needs at least two distinct clients: one alone has no one to hide among"
            raise ValueError(msg)
        self.clients = tuple(clients)
        self.ring = ring or Ring()

    def aggregate(self, masked: Mapping[str, U64]) -> F64:
        """Sum and decode the masked vectors of every enrolled client (the server's whole view)."""
        missing = [c for c in self.clients if c not in masked]
        unknown = [c for c in masked if c not in self.clients]
        if missing or unknown:
            msg = (
                f"secure aggregation refused: missing {missing}, unexpected {unknown}. Without every "
                "enrolled client's masked vector the pairwise masks do not cancel, and this simulation "
                "has no dropout recovery (Bonawitz et al. 2017 rebuild a dropped client's masks from "
                "Shamir shares held by the survivors)."
            )
            raise DropoutError(msg)
        vectors = [masked[c] for c in self.clients]
        total = vectors[0].copy()
        for v in vectors[1:]:
            total = self.ring.add(total, v)
        return self.ring.decode(total)

    def masked_vectors(
        self, vectors: Mapping[str, F64], *, entropy: Sequence[int] | None = None
    ) -> dict[str, U64]:
        """The clients' side: encode each vector and add its pairwise masks."""
        size = int(np.asarray(vectors[self.clients[0]]).size)
        masks = pair_masks(len(self.clients), size, self.ring, entropy=entropy)
        n = len(self.clients)
        return {
            c: mask(self.ring.encode(vectors[c], n_terms=n), k, masks, self.ring)
            for k, c in enumerate(self.clients)
            if c in vectors
        }

    def round(self, vectors: Mapping[str, F64], *, entropy: Sequence[int] | None = None) -> F64:
        """One simulated round: every client masks its vector, the server sums and decodes."""
        return self.aggregate(self.masked_vectors(vectors, entropy=entropy))
