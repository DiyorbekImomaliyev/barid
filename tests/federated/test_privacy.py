"""Secure aggregation, client-level DP-FedAvg and the privacy accountant.

Reference values come from published sources, cited where used: the Renyi DP of the Gaussian
mechanism (Mironov, 2017), the RDP-to-DP conversion as implemented and tested in Google's
``dp_accounting`` library (Apache 2.0; its expected values are copied here, not its code), zCDP
(Bun and Steinke, 2016) and the exact Gaussian privacy profile (Balle and Wang, 2018; Dong,
Roth and Su, 2022), which is also checked against direct integration of the privacy loss.
"""

from __future__ import annotations

import itertools
import json
import math
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from scipy import integrate, stats

from barid.catalog import Catalog
from barid.federated.accountant import (
    RDP_ORDERS,
    calibrate_noise,
    epsilon_exact,
    epsilon_rdp,
    epsilon_zcdp,
    gaussian_delta,
    gaussian_rdp,
    rdp_to_epsilon,
)
from barid.federated.dataset import ClientData
from barid.federated.federation import ClientRecord, write_federation
from barid.federated.model import fingerprint, flatten, n_params
from barid.federated.privacy import PrivacyStudy, privacy_results, run_privacy_study
from barid.federated.secagg import DropoutError, Ring, SecureAggregator, mask, pair_masks
from barid.federated.signature import SIGNATURE_FEATURES, Standardiser
from barid.federated.strategies import (
    FedConfig,
    PrivacyConfig,
    RoundRecord,
    _client_payload,  # pyright: ignore[reportPrivateUsage]
    run_federated,
)
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO / "reports" / "fl" / "privacy.json"


# --- the accountant ----------------------------------------------------------------------------


def test_gaussian_rdp_is_mironovs_closed_form() -> None:
    # Mironov (2017), Proposition 7; the same order and sigma as dp_accounting's test_compute_rdp_gaussian
    alpha, sigma = 3.14159, 2.71828
    assert gaussian_rdp(sigma, 1, [alpha])[0] == pytest.approx(alpha / (2 * sigma**2), rel=1e-15)
    assert gaussian_rdp(sigma, 40, [alpha])[0] == pytest.approx(40 * alpha / (2 * sigma**2), rel=1e-15)
    assert math.isinf(gaussian_rdp(0.0, 1, [alpha])[0])


def test_rdp_conversion_matches_published_values() -> None:
    # dp_accounting, test_compute_epsilon_delta_pure_dp: constant RDP 1.1 on orders 2..32, delta 1e-5
    epsilon, order = rdp_to_epsilon(list(range(2, 33)), [1.1] * 31, 1e-5)
    assert epsilon == pytest.approx(1.32783806176, abs=1e-9)
    assert order == 32
    # dp_accounting, test_compute_epsilon_delta_gaussian: no sampling, noise multiplier 4.530877117
    # "chosen to obtain exactly (1, 1e-6)-DP" on orders 1.000 to 99.999
    orders = (np.arange(1000, 100000) * 0.001).tolist()
    epsilon, _ = rdp_to_epsilon(orders, gaussian_rdp(4.530877117, 1, orders).tolist(), 1e-6)
    assert epsilon == pytest.approx(1.0, abs=5e-8)


def test_zcdp_is_bun_and_steinke_by_hand() -> None:
    # rho = T / (2 sigma^2) = 50; epsilon = rho + 2 sqrt(rho ln(1/delta)) (Propositions 1.3 and 1.6)
    expected = 50 + 2 * math.sqrt(50 * math.log(1e5))
    assert epsilon_zcdp(1.0, 100, 1e-5) == pytest.approx(expected, rel=1e-12)
    assert expected == pytest.approx(97.9853, abs=1e-4)  # 50 + 2 * sqrt(575.646)


@pytest.mark.parametrize(("mu", "epsilon"), [(0.5, 0.2), (1.0, 1.0), (2.0, 3.0), (5.0, 10.0)])
def test_exact_profile_matches_direct_integration(mu: float, epsilon: float) -> None:
    # The privacy loss of a Gaussian mechanism is N(mu^2/2, mu^2); delta(eps) = E[(1 - e^(eps - L))+]
    def integrand(loss: float) -> float:
        return (1 - math.exp(epsilon - loss)) * float(stats.norm.pdf(loss, mu**2 / 2, mu))

    direct, _ = integrate.quad(integrand, epsilon, mu**2 / 2 + 40 * mu, epsabs=1e-14, epsrel=1e-10)
    assert gaussian_delta(mu, epsilon) == pytest.approx(direct, rel=1e-6, abs=1e-14)


def test_exact_epsilon_inverts_the_profile_and_is_the_tightest() -> None:
    for sigma, rounds in [(0.5, 1), (1.0, 100), (3.5, 100), (11.0, 100), (37.0, 100), (5.0, 7)]:
        exact = epsilon_exact(sigma, rounds, 1e-5)
        assert gaussian_delta(math.sqrt(rounds) / sigma, exact) == pytest.approx(1e-5, rel=1e-6)
        assert exact <= epsilon_rdp(sigma, rounds, 1e-5) <= epsilon_zcdp(sigma, rounds, 1e-5)
    # more noise, less epsilon; more rounds, more epsilon
    assert epsilon_exact(2.0, 100) < epsilon_exact(1.0, 100) < epsilon_exact(1.0, 200)
    assert math.isinf(epsilon_exact(0.0, 100))
    assert epsilon_exact(1.0, 0) == 0.0


def test_calibration_beats_the_classic_gaussian_bound() -> None:
    # Dwork and Roth (2014), Theorem A.1: sigma = sqrt(2 ln(1.25/delta)) / epsilon suffices for epsilon < 1
    classic = math.sqrt(2 * math.log(1.25 / 1e-5)) / 0.5
    exact = calibrate_noise(0.5, 1, 1e-5)
    assert exact < classic
    assert epsilon_exact(classic, 1, 1e-5) < 0.5
    for target in (1.0, 4.0, 16.0):
        assert epsilon_exact(calibrate_noise(target, 100), 100) == pytest.approx(target, rel=1e-9)
    assert RDP_ORDERS[0] > 1.0


# --- secure aggregation ------------------------------------------------------------------------


def test_masks_cancel_and_the_sum_is_exact() -> None:
    rng = np.random.default_rng(3)
    clients = [f"c{k}" for k in range(7)]
    vectors = {c: rng.normal(0, 3, 4290) for c in clients}
    plain = np.sum(list(vectors.values()), axis=0)
    aggregator = SecureAggregator(clients)
    one = aggregator.round(vectors, entropy=[1])
    other = aggregator.round(vectors, entropy=[2])
    fresh = aggregator.round(vectors)  # masks from the operating system
    assert np.array_equal(one, other) and np.array_equal(one, fresh)  # the masks leave no trace at all
    bound = len(clients) * 2.0 ** -(aggregator.ring.fraction_bits + 1)
    assert float(np.max(np.abs(one - plain))) <= bound + 1e-12
    masked = aggregator.masked_vectors(vectors, entropy=[1])
    for c in clients:  # no masked vector decodes to its client's vector
        assert float(np.max(np.abs(aggregator.ring.decode(masked[c]) - vectors[c]))) > 1e6


def _views(inputs: tuple[int, ...], ring: Ring) -> Counter[tuple[int, ...]]:
    """Every server view (all masked values) over every value of every pairwise mask, d = 1."""
    n = len(inputs)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    views: Counter[tuple[int, ...]] = Counter()
    for values in itertools.product(range(1 << ring.bits), repeat=len(pairs)):
        masks = {p: np.array([v], dtype=np.uint64) for p, v in zip(pairs, values, strict=True)}
        views[
            tuple(int(mask(np.array([x], dtype=np.uint64), k, masks, ring)[0]) for k, x in enumerate(inputs))
        ] += 1
    return views


def guard_view_depends_only_on_the_sum(a: Counter[tuple[int, ...]], b: Counter[tuple[int, ...]]) -> None:
    assert a == b, "the server's view tells apart two inputs with the same sum"


def test_the_server_view_depends_only_on_the_sum_exhaustively() -> None:
    """On a 16-element ring with three clients, every mask value enumerated (16^3 cases):

    * each client's masked value is exactly uniform, whatever its input;
    * the joint view of all three masked values has the same distribution for any two inputs with
      the same sum, so the view reveals the sum and nothing else (perfect secrecy given the sum).
    """
    ring = Ring(bits=4, fraction_bits=0)
    x, same_sum, other = (3, 9, 14), (0, 12, 14), (5, 5, 5)
    views = _views(x, ring)
    for k in range(3):
        marginal = Counter(v[k] for v in views.elements())
        assert set(marginal.values()) == {16**3 // 16} and len(marginal) == 16
    guard_view_depends_only_on_the_sum(views, _views(same_sum, ring))
    for v in views:  # and the sum is always there to read
        assert sum(v) % 16 == sum(x) % 16
    # a planted failure: the views of inputs with a different sum differ, and unmasked views leak
    with pytest.raises(AssertionError):
        guard_view_depends_only_on_the_sum(views, _views(other, ring))
    unmasked = Counter({x: 1})
    with pytest.raises(AssertionError):
        guard_view_depends_only_on_the_sum(unmasked, Counter({same_sum: 1}))


def test_a_masked_update_looks_uniform_on_the_real_ring() -> None:
    """The production ring and mask generator: the top byte of one client's masked update passes a
    chi-square test of uniformity, and a two-sample Kolmogorov-Smirnov test cannot tell a zero
    update's masked view from a large one's (both at p > 0.001; seeds fixed, so not flaky)."""
    aggregator = SecureAggregator(["a", "b", "c"])
    size = 1 << 16
    zero = {c: np.zeros(size) for c in aggregator.clients}
    large = {**zero, "a": np.linspace(-1e4, 1e4, size)}
    seen_zero = aggregator.masked_vectors(zero, entropy=[11])["a"]
    seen_large = aggregator.masked_vectors(large, entropy=[12])["a"]
    for seen in (seen_zero, seen_large):
        counts = np.bincount((seen >> np.uint64(56)).astype(np.int64), minlength=256)
        assert stats.chisquare(counts).pvalue > 1e-3
    first, second = (v.astype(np.float64) / 2.0**64 for v in (seen_zero, seen_large))
    assert stats.ks_2samp(first, second).pvalue > 1e-3  # pyright: ignore[reportAttributeAccessIssue]


def test_dropout_is_refused_loudly() -> None:
    aggregator = SecureAggregator(["a", "b", "c", "d"])
    vectors = {c: np.full(8, float(k + 1)) for k, c in enumerate(aggregator.clients)}
    masked = aggregator.masked_vectors(vectors, entropy=[5])
    survivors = {c: v for c, v in masked.items() if c != "d"}
    with pytest.raises(DropoutError, match="missing \\['d'\\]"):
        aggregator.aggregate(survivors)
    with pytest.raises(DropoutError, match="unexpected"):
        aggregator.aggregate({**masked, "e": masked["a"]})
    # why it must refuse: the survivors' sum still carries d's masks, so it decodes to noise
    ring = aggregator.ring
    partial = survivors["a"]
    for c in ("b", "c"):
        partial = ring.add(partial, survivors[c])
    assert float(np.min(np.abs(ring.decode(partial) - 6.0))) > 1e3
    with pytest.raises(ValueError, match="at least two"):
        SecureAggregator(["alone"])


def test_encoding_refuses_values_that_could_wrap() -> None:
    ring = Ring()
    assert ring.decode(ring.encode([-1.5, 0.0, 2.25])).tolist() == [-1.5, 0.0, 2.25]
    with pytest.raises(OverflowError):
        ring.encode([ring.limit(7)], n_terms=7)
    with pytest.raises(ValueError, match="NaN"):
        ring.encode([np.nan])
    assert len(pair_masks(4, 3, ring, entropy=[0])) == 6


# --- DP-FedAvg ---------------------------------------------------------------------------------


def test_clipping_bounds_each_clients_contribution() -> None:
    privacy = PrivacyConfig(clip=0.5)
    rng = np.random.default_rng(0)
    for scale in (1e-3, 0.4, 3.0, 1e6):
        update = rng.normal(0, scale, 300)
        sent = _client_payload(update, 1.0, weight=0.2, n_clients=5, privacy=privacy, noise_rng=rng)
        assert np.linalg.norm(sent) <= 0.5 + 1e-12
        if np.linalg.norm(update) <= 0.5:
            assert np.array_equal(sent, update)


def test_one_client_moves_the_noiseless_dp_model_by_at_most_2_clip_over_n(
    clients: list[ClientData], fed_config: FedConfig
) -> None:
    """Sensitivity: replacing one client's data (here its targets times 1000) moves round 1's model by
    at most 2C/n, which is what the noise is calibrated to (C/n under zero-out adjacency)."""
    config = replace(fed_config, rounds=1, privacy=PrivacyConfig(clip=0.05))
    base = flatten(run_federated(clients, config, 0, strategy="dp"))
    first = clients[0]
    loud = ClientData(
        first.id,
        first.meters,
        first.meter_x,
        first.scale,
        replace(first.train, y=first.train.y * 1000),
        first.test,
    )
    moved = flatten(run_federated([loud, *clients[1:]], config, 0, strategy="dp"))
    assert 0 < np.linalg.norm(moved - base) <= 2 * 0.05 / len(clients) + 1e-9
    unclipped = replace(config, privacy=PrivacyConfig())
    far = flatten(run_federated([loud, *clients[1:]], unclipped, 0, strategy="fedavg"))
    assert np.linalg.norm(far - flatten(run_federated(clients, unclipped, 0, strategy="fedavg"))) > 1.0


def test_the_noise_in_the_sum_has_sd_sigma_times_clip() -> None:
    privacy = PrivacyConfig(clip=2.0, noise_multiplier=1.5)
    n, size = 7, 200_000
    total = sum(
        _client_payload(
            np.zeros(size),
            0.0,
            weight=1 / n,
            n_clients=n,
            privacy=privacy,
            noise_rng=np.random.default_rng(k),
        )
        for k in range(n)
    )
    assert float(np.std(total)) == pytest.approx(1.5 * 2.0, rel=0.01)


def test_dp_fedavg_is_deterministic_and_records_its_privacy(
    clients: list[ClientData], fed_config: FedConfig
) -> None:
    config = replace(fed_config, privacy=PrivacyConfig(clip=0.1, noise_multiplier=2.0))
    records: list[RoundRecord] = []
    model = run_federated(clients, config, 4, strategy="dp", recorder=records.append)
    again = run_federated(clients, config, 4, strategy="dp")
    assert fingerprint(model) == fingerprint(again)
    assert fingerprint(model) != fingerprint(run_federated(clients, config, 5, strategy="dp"))
    for r in records:
        assert r.secure_aggregation and r.clip == 0.1 and r.noise_multiplier == 2.0 and r.delta == 1e-5
        assert r.epsilon == pytest.approx(epsilon_exact(2.0, r.round, 1e-5))
        assert r.train_loss is None  # not released under DP
        assert all(p.local_loss is None and p.update_norm is None for p in r.participants)
    assert [r.epsilon for r in records] == sorted(r.epsilon or 0 for r in records)
    with pytest.raises(ValueError, match="clip"):
        PrivacyConfig(noise_multiplier=1.0)


def test_a_client_whose_training_diverges_sends_nothing(
    clients: list[ClientData], fed_config: FedConfig
) -> None:
    config = replace(fed_config, privacy=PrivacyConfig(clip=1.0, noise_multiplier=1e7))
    records: list[RoundRecord] = []
    model = run_federated(clients, config, 0, strategy="dp", recorder=records.append)
    assert sum(r.n_diverged for r in records) > 0
    assert all(np.all(np.isfinite(p)) for p in model)


# --- the graph and the report ----------------------------------------------------------------------


def test_the_lineage_query_says_what_privacy_a_model_had(
    clients: list[ClientData], fed_config: FedConfig
) -> None:
    dp = replace(fed_config, privacy=PrivacyConfig(clip=0.1, noise_multiplier=3.0))
    records: list[RoundRecord] = []
    run_federated(clients, fed_config, 0, strategy="fedavg", recorder=records.append)
    run_federated(
        clients, dp, 0, strategy="dp_fedavg", recorder=lambda r: records.append(replace(r, variant="z3"))
    )
    raw = {c.id: np.random.default_rng(i).normal(size=len(SIGNATURE_FEATURES)) for i, c in enumerate(clients)}
    st = Standardiser.fit(list(raw.values()))
    members = [
        ClientRecord(c.id, "S", "hot", "test", len(c.meters), c.n_samples, raw[c.id], st(raw[c.id]), 0)
        for c in clients
    ]
    db = open_store(":memory:")
    write_federation(
        db,
        federation_id="f",
        standardiser=st,
        n_clusters=1,
        clients=members,
        rounds=records,
        n_params=n_params(run_federated(clients, replace(fed_config, rounds=0), 0, strategy="x")),
    )
    query = Catalog.load(REPO / "queries").get("fl_model_lineage").statement
    final = f"v{fed_config.rounds:03d}"
    private = db.execute(query, {"model": f"dp_fedavg/z3/{final}"}).fetchall()
    assert len(private) == fed_config.rounds
    top = private[0]
    assert top["secure_aggregation"] is True and top["noise_multiplier"] == 3.0 and top["clip"] == 0.1
    assert top["epsilon"] == pytest.approx(epsilon_exact(3.0, fed_config.rounds), abs=1e-4)
    assert top["delta"] == 1e-5 and top["train_loss"] is None
    plain = db.execute(query, {"model": f"fedavg/{final}"}).fetchall()[0]
    assert plain["secure_aggregation"] is True and plain["noise_multiplier"] == 0.0
    assert plain["epsilon"] is None and plain["clip"] is None and plain["train_loss"] is not None
    included = db.execute("MATCH (:FedRound)-[i:INCLUDED]->(:Client) RETURN i.update_norm AS n").fetchall()
    assert all(row["n"] is None for row in included)  # the server never saw a client's update norm
    db.close()


def test_the_epsilon_table_regenerates(clients: list[ClientData], fed_config: FedConfig) -> None:
    study = PrivacyStudy(target_epsilons=(4.0,), noise_multipliers=(1.0,), seeds=(0, 1), cold_start=False)
    fed = replace(fed_config, rounds=4)

    def table() -> str:
        outcome = run_privacy_study(clients, fed, study)
        scores = {
            m: {s: outcome.temporal["clip-only"][s] for s in study.seeds}
            for m in ("fedavg", "local_lgbm", "local_mlp", "fedavg_ft")
        }
        return json.dumps(privacy_results(outcome, [c.id for c in clients], scores, {}), allow_nan=False)

    first = table()
    assert first == table()
    settings = json.loads(first)["settings"]
    assert [s["label"] for s in settings] == ["clip-only", "z1", "eps4"]
    assert settings[0]["epsilon"] is None
    assert settings[2]["epsilon"] == pytest.approx(4.0, abs=1e-4)


@pytest.mark.skipif(not REPORT.exists(), reason="no committed privacy report")
def test_the_committed_epsilon_table_agrees_with_the_accountant() -> None:
    report = json.loads(REPORT.read_text())
    rounds, delta = report["rounds"], report["delta"]
    for setting in report["settings"]:
        z = setting["noise_multiplier"]
        expected = epsilon_exact(z, rounds, delta)
        if math.isinf(expected):
            assert setting["epsilon"] is None
            continue
        assert setting["epsilon"] == pytest.approx(expected, rel=1e-3)
        if setting["target_epsilon"] is not None:
            assert setting["epsilon"] == pytest.approx(setting["target_epsilon"], rel=1e-3)
        assert setting["epsilon"] <= setting["epsilon_rdp"] <= setting["epsilon_zcdp"]
