# Federated chilled-water forecaster

## Model details

- What it is: an hourly chilled-water load forecaster for a building with no meter history, trained with federated averaging across seven clients (a client is one BDG2 site and use group). Inputs are the site's weather and calendar and the building's use group and floor area, never past load, so it can forecast a building it has never metered. Variants: FedAvg, FedProx, clustered FedAvg (clusters from graph signatures of store metadata), and personalised fine-tuning, all with secure aggregation on by default; DP-FedAvg (client-level differential privacy) is offered and measured, not the default (`docs/decisions.md#adr-0021-federated-privacy-secure-aggregation-measured-dp`). Local and pooled MLP and LightGBM models are the references. The MLP is written by hand in NumPy (`docs/decisions.md#adr-0007-hand-written-federated-averaging-in-numpy`).
- Code: `src/barid/federated/` (`model.py`, `strategies.py`, `signature.py`, `experiment.py`, `gbm.py`; privacy in `secagg.py`, `accountant.py` and `privacy.py`).
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: real (BDG2 v1.0 chilled-water meters at United States sites, `CC BY 4.0`, `doi:10.5281/zenodo.3887306`). Nothing here is Doha data; the hot-climate sites stand in for Gulf conditions.
- Licence: code under the repository `LICENSE`.

## Intended use

Give a new building a starting forecast of its hourly cooling load from weather, calendar and two facts about it, without pooling anyone's raw readings; then fine-tune it locally when its own meter history exists.

**Not for:** a Gulf building (no Gulf data was used); a fault-free baseline for savings claims (the savings baseline is the TOWT model, not this one); any use that needs a differential-privacy guarantee (the default model has none, and the private settings measured cost too much accuracy with seven clients: see Privacy).

## Data

BDG2 chilled-water meters, 51<!--=reports/fl/results.json#clients.0.meters:d--> meters in the first client alone; seven clients in all (`reports/fl/results.json`). Train on 2016, test on 2017. Targets are normalised by each meter's 2016 mean, so a client's scale never leaves it. FedProx's proximal weight was chosen on the last two months of 2016, never on 2017: mu = 0.1<!--=reports/fl/results.json#fedprox_mu.chosen:.1f--> (`reports/fl/results.json`).

## Method

FedAvg and FedProx for 100<!--=reports/fl/results.json#config.fed.rounds:d--> rounds (`reports/fl/results.json`); clustered FedAvg trains one model per signature cluster; fine-tuning adapts a shared model on the client's own training year. Clients with no history use the model of their nearest cluster, found by vector search over signatures in a federation store (`fl_similar_clients`).

## Metrics

Mean client CV(RMSE) on the test year, lower is better; mean and sd over five seeds (`reports/fl/results.json`). A client's figure is the median over its meters.

| Method | CV(RMSE) % | Source |
|---|---:|---|
| Local LightGBM (best overall) | 38.3<!--=reports/fl/results.json#temporal.local_lgbm.cv_rmse.mean:.1f--> ± 0.2<!--=reports/fl/results.json#temporal.local_lgbm.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Local MLP | 43.6<!--=reports/fl/results.json#temporal.local_mlp.cv_rmse.mean:.1f--> ± 0.4<!--=reports/fl/results.json#temporal.local_mlp.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Pooled MLP (every raw reading leaves) | 49.8<!--=reports/fl/results.json#temporal.central_mlp.cv_rmse.mean:.1f--> ± 1.9<!--=reports/fl/results.json#temporal.central_mlp.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| FedAvg | 53.8<!--=reports/fl/results.json#temporal.fedavg.cv_rmse.mean:.1f--> ± 0.7<!--=reports/fl/results.json#temporal.fedavg.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Clustered FedAvg | 47.9<!--=reports/fl/results.json#temporal.clustered_fedavg.cv_rmse.mean:.1f--> ± 0.2<!--=reports/fl/results.json#temporal.clustered_fedavg.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Clustered FedAvg plus fine-tuning | 43.9<!--=reports/fl/results.json#temporal.clustered_ft.cv_rmse.mean:.1f--> ± 0.3<!--=reports/fl/results.json#temporal.clustered_ft.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Cold start (no history), global FedAvg | 60.0<!--=reports/fl/results.json#cold_start.fedavg.cv_rmse.mean:.1f--> ± 1.5<!--=reports/fl/results.json#cold_start.fedavg.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Cold start, nearest cluster by signature | 56.8<!--=reports/fl/results.json#cold_start.clustered_by_signature.cv_rmse.mean:.1f--> ± 1.8<!--=reports/fl/results.json#cold_start.clustered_by_signature.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Naive: same hour a week earlier (reads the building's past load) | 48.1<!--=reports/fl/results.json#temporal.naive_week.cv_rmse.mean:.1f--> | `reports/fl/results.json` |
| Naive: same hour the day before (reads the building's past load) | 34.8<!--=reports/fl/results.json#temporal.naive_day.cv_rmse.mean:.1f--> | `reports/fl/results.json` |

The baselines it has to beat are the local models, and it does not: each client's own model beats every shared one, and plain FedAvg is worse than the pooled MLP. Clustering and fine-tuning close most of the gap. The federated models are not better forecasts; their case is that no raw reading leaves a client.

Against naive forecasts (see Metrics): repeating each meter's reading from the same hour the day before beats every trained method, and the same hour a week earlier beats plain FedAvg, FedProx and the pooled MLP but loses to the local models, pooled LightGBM, clustered FedAvg and the fine-tuned models (`reports/fl/results.md`). A naive forecast needs the building's own readings up to the day before; the models never read past load, so that they can forecast a building with no meter, and a cold start has no naive forecast at all.

Communication: a FedAvg round moves 34,312<!--=reports/fl/results.json#communication.model_bytes:,d--> bytes of weights each way, 48,036,800<!--=reports/fl/results.json#communication.bytes_all_clients_total:,d--> bytes in total for all clients, against 23,966,168<!--=reports/fl/results.json#communication.raw_readings_bytes_total:,d--> bytes for the raw 2016 readings alone (`reports/fl/results.json`). Federation here costs more bytes than centralising; its benefit is not bandwidth.

## Slices

By client (a site and use group), median CV(RMSE) with the seed spread: for Panther, FedAvg 75.0<!--=reports/ml/slices.json#rows[model=federated forecaster - FedAvg&slice=panther].value:.1f--> % and local LightGBM 45.5<!--=reports/ml/slices.json#rows[model=federated forecaster - Local LightGBM&slice=panther].value:.1f--> %; for Bull other-use buildings, FedAvg 38.1<!--=reports/ml/slices.json#rows[model=federated forecaster - FedAvg&slice=bull_other].value:.1f--> % and local LightGBM 23.1<!--=reports/ml/slices.json#rows[model=federated forecaster - Local LightGBM&slice=bull_other].value:.1f--> % (`reports/ml/slices.json`). The report keeps annual scores per client, so there is no season or day-type cut.

## Failure cases

- Shared models are biased on clients unlike the rest: FedAvg's absolute NMBE is 18.3<!--=reports/fl/results.json#temporal.fedavg.abs_nmbe.mean:.1f--> % against 2.4<!--=reports/fl/results.json#temporal.local_lgbm.abs_nmbe.mean:.1f--> % for local LightGBM (`reports/fl/results.json`).
- Cold start from the nearest cluster helps on average (see Metrics) but not for every newcomer: it loses to global FedAvg on both Fox clients (`reports/fl/results.md`). The signature is a coarse guide to which buildings behave alike.
- Cold start is checked by leaving one site out, both of its clients where it has two, so a newcomer never trains alongside its own site; with five sites that is five folds, a small sample of newcomers.

## Privacy

What leaves a client: its model update, masked for secure aggregation so the server sees only the sum of a round's updates; its sample count; and, for the clustered variants, a graph signature built from store metadata only (building mix, floor-area quartiles, training-year cooling degree-days, meter count), with no reading in it (`reports/fl/results.md`). Secure aggregation is simulated in one process; `reports/fl/privacy.md` lists what a deployment adds. The default model carries no differential-privacy guarantee: the summed update and the published model can still reveal something about a client's data. DP-FedAvg bounds that, at the cost below.

<!-- privacy-figures:start -->
Privacy figures, all from `reports/fl/privacy.json`: mean client CV(RMSE) on 2017, mean over the privacy study's seeds; ε is cumulative over all rounds at `delta = 1e-5`, for one whole client. Secure aggregation is on by default and leaves the model as it was: FedAvg scores 53.76<!--=reports/fl/privacy.json#secure_aggregation.cv_rmse_with:.2f--> % with it and 53.76<!--=reports/fl/privacy.json#secure_aggregation.cv_rmse_without:.2f--> % without it on the same seed (`reports/fl/privacy.json`).

| Setting | ε | DP-FedAvg CV(RMSE) % | Points lost to FedAvg without DP | Cold start CV(RMSE) % | Source |
|---|---:|---:|---:|---:|---|
| FedAvg, secure aggregation, no DP (the default) | none | 54.1<!--=reports/fl/privacy.json#references.fedavg.cv_rmse.mean:.1f--> | none | 60.5<!--=reports/fl/privacy.json#references.cold_start_fedavg.cv_rmse.mean:.1f--> | `reports/fl/privacy.json` |
| Clipping, no noise | none | 52.3<!--=reports/fl/privacy.json#settings[label=clip-only].temporal.cv_rmse.mean:.1f--> | -1.8<!--=reports/fl/privacy.json#settings[label=clip-only].temporal_cost.mean:.1f--> | 59.2<!--=reports/fl/privacy.json#settings[label=clip-only].cold_start.cv_rmse.mean:.1f--> | `reports/fl/privacy.json` |
| Noise multiplier 1<!--=reports/fl/privacy.json#settings[label=z1].noise_multiplier:g--> | 91.8<!--=reports/fl/privacy.json#settings[label=z1].epsilon:.1f--> | 62.9<!--=reports/fl/privacy.json#settings[label=z1].temporal.cv_rmse.mean:.1f--> | 8.8<!--=reports/fl/privacy.json#settings[label=z1].temporal_cost.mean:.1f--> | 89.2<!--=reports/fl/privacy.json#settings[label=z1].cold_start.cv_rmse.mean:.1f--> | `reports/fl/privacy.json` |
| Calibrated to ε = 16<!--=reports/fl/privacy.json#settings[label=eps16].target_epsilon:g--> | 16<!--=reports/fl/privacy.json#settings[label=eps16].epsilon:g--> | 14,440<!--=reports/fl/privacy.json#settings[label=eps16].temporal.cv_rmse.mean:,.0f--> | 14,386<!--=reports/fl/privacy.json#settings[label=eps16].temporal_cost.mean:,.0f--> | 37,045<!--=reports/fl/privacy.json#settings[label=eps16].cold_start.cv_rmse.mean:,.0f--> | `reports/fl/privacy.json` |
| Calibrated to ε = 4<!--=reports/fl/privacy.json#settings[label=eps4].target_epsilon:g--> | 4<!--=reports/fl/privacy.json#settings[label=eps4].epsilon:g--> | 454,295<!--=reports/fl/privacy.json#settings[label=eps4].temporal.cv_rmse.mean:,.0f--> | 454,241<!--=reports/fl/privacy.json#settings[label=eps4].temporal_cost.mean:,.0f--> | 1,113,547<!--=reports/fl/privacy.json#settings[label=eps4].cold_start.cv_rmse.mean:,.0f--> | `reports/fl/privacy.json` |
| Calibrated to ε = 1<!--=reports/fl/privacy.json#settings[label=eps1].target_epsilon:g--> | 1<!--=reports/fl/privacy.json#settings[label=eps1].epsilon:g--> | 19,052,378<!--=reports/fl/privacy.json#settings[label=eps1].temporal.cv_rmse.mean:,.0f--> | 19,052,324<!--=reports/fl/privacy.json#settings[label=eps1].temporal_cost.mean:,.0f--> | 45,434,484<!--=reports/fl/privacy.json#settings[label=eps1].cold_start.cv_rmse.mean:,.0f--> | `reports/fl/privacy.json` |
| Constant forecast (each meter's 2016 mean, learns nothing) | none | 77.8<!--=reports/fl/privacy.json#references.constant.cv_rmse:.1f--> | none | 77.8<!--=reports/fl/privacy.json#references.constant.cv_rmse:.1f--> | `reports/fl/privacy.json` |

Differential privacy that protects anyone is not usable with seven clients: at every calibrated ε the model is far worse than a constant forecast, and the cost stays under two points only at ε = 697<!--=reports/fl/privacy.json#settings[label=z0.3].epsilon:,.0f--> or weaker, which promises almost nothing (`reports/fl/privacy.json`). Under secure aggregation the server never sees one client's update, loss or update norm; it does see their sum, each client's sample count and, for clustering, its signature, and the published model can still leak what ε would bound. `reports/fl/privacy.md` has every setting, the cold-start costs and what a deployment adds.
<!-- privacy-figures:end -->

## Leakage checks

`tests/test_leakage.py`: feature names carry no load; hour features never read a later hour; the validation months follow the training months; in every cold-start fold the held-out client is in no training call (a planted fold that includes it trips the guard), and `tests/federated/test_federated_experiment.py` checks that a held-out site's clients leave together; the client signature query reads store metadata, never a DayProfile or a stream, and its cooling degree-days come from training-year weather only. Known and not a leak of load: the typical-day profiles in a client store are built from 2017, the test year, and are used only by "days like this" search, never by training or by the signature.

## Reproduce

```
uv run barid federated run
uv run python -m barid.stats.report
uv run pytest tests/test_leakage.py tests/federated
```
