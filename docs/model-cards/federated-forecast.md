# Federated chilled-water forecaster

## Model details

- What it is: an hourly chilled-water load forecaster for a building with no meter history, trained with federated averaging across seven clients (a client is one BDG2 site and use group). Inputs are the site's weather and calendar and the building's use group and floor area, never past load, so it can forecast a building it has never metered. Variants: FedAvg, FedProx, clustered FedAvg (clusters from graph signatures of store metadata), and personalised fine-tuning. Local and pooled MLP and LightGBM models are the references. The MLP is written by hand in NumPy (`docs/adr/0007-hand-written-federated-averaging.md`).
- Code: `src/barid/federated/` (`model.py`, `strategies.py`, `signature.py`, `experiment.py`, `gbm.py`).
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: real (BDG2 v1.0 chilled-water meters at United States sites, `CC BY 4.0`, `doi:10.5281/zenodo.3887306`). Nothing here is Doha data; the hot-climate sites stand in for Gulf conditions.
- Licence: code under the repository `LICENSE`.

## Intended use

Give a new building a starting forecast of its hourly cooling load from weather, calendar and two facts about it, without pooling anyone's raw readings; then fine-tune it locally when its own meter history exists.

**Not for:** a Gulf building (no Gulf data was used); a fault-free baseline for savings claims (the savings baseline is the TOWT model, not this one); any use that needs privacy guarantees (see Privacy: none is claimed yet).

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
| Clustered FedAvg | 47.8<!--=reports/fl/results.json#temporal.clustered_fedavg.cv_rmse.mean:.1f--> ± 0.2<!--=reports/fl/results.json#temporal.clustered_fedavg.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Clustered FedAvg plus fine-tuning | 43.9<!--=reports/fl/results.json#temporal.clustered_ft.cv_rmse.mean:.1f--> ± 0.4<!--=reports/fl/results.json#temporal.clustered_ft.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Cold start (no history), global FedAvg | 58.1<!--=reports/fl/results.json#cold_start.fedavg.cv_rmse.mean:.1f--> ± 0.9<!--=reports/fl/results.json#cold_start.fedavg.cv_rmse.sd:.1f--> | `reports/fl/results.json` |
| Cold start, nearest cluster by signature | 60.0<!--=reports/fl/results.json#cold_start.clustered_by_signature.cv_rmse.mean:.1f--> ± 2.2<!--=reports/fl/results.json#cold_start.clustered_by_signature.cv_rmse.sd:.1f--> | `reports/fl/results.json` |

The baselines it has to beat are the local models, and it does not: each client's own model beats every shared one, and plain FedAvg is worse than the pooled MLP. Clustering and fine-tuning close most of the gap. The federated models are not better forecasts; their case is that no raw reading leaves a client.

Communication: a FedAvg round moves 34,312<!--=reports/fl/results.json#communication.model_bytes:,d--> bytes of weights each way, 48,036,800<!--=reports/fl/results.json#communication.bytes_all_clients_total:,d--> bytes in total for all clients, against 23,966,168<!--=reports/fl/results.json#communication.raw_readings_bytes_total:,d--> bytes for the raw 2016 readings alone (`reports/fl/results.json`). Federation here costs more bytes than centralising; its benefit is not bandwidth.

## Slices

By client (a site and use group), median CV(RMSE) with the seed spread: for Panther, FedAvg 75.0<!--=reports/ml/slices.json#rows[model=federated forecaster - FedAvg&slice=panther].value:.1f--> % and local LightGBM 45.5<!--=reports/ml/slices.json#rows[model=federated forecaster - Local LightGBM&slice=panther].value:.1f--> %; for Bull other-use buildings, FedAvg 38.1<!--=reports/ml/slices.json#rows[model=federated forecaster - FedAvg&slice=bull_other].value:.1f--> % and local LightGBM 23.1<!--=reports/ml/slices.json#rows[model=federated forecaster - Local LightGBM&slice=bull_other].value:.1f--> % (`reports/ml/slices.json`). The report keeps annual scores per client, so there is no season or day-type cut.

## Failure cases

- Shared models are biased on clients unlike the rest: FedAvg's absolute NMBE is 18.3<!--=reports/fl/results.json#temporal.fedavg.abs_nmbe.mean:.1f--> % against 2.4<!--=reports/fl/results.json#temporal.local_lgbm.abs_nmbe.mean:.1f--> % for local LightGBM (`reports/fl/results.json`).
- Cold start from the nearest cluster does not beat the global model on average (see Metrics); the signature is a coarse guide to which buildings behave alike.
- A client is a site and a use group, so the cold-start check leaves one client out, not one site: the other client of the same site stays in the federation.
- The cluster signature includes cooling degree-days averaged over both the training and test years of the site's weather. It is weather and store metadata, with no load, but the test-year weather is not strictly out of it.

## Privacy

What leaves a client: model weights, a sample count and the local loss; the clustered variants also send a graph signature built from store metadata only (building mix, floor-area quartiles, cooling degree-days, meter count), with no reading in it (`reports/fl/results.md`). Nothing about privacy is claimed beyond that: raw readings stay on the client, and no guarantee against inferring them from weights is made.

<!-- privacy-figures:start -->
Differential-privacy and secure-aggregation figures: none are committed yet. When they are, they go in this block only, as figures bound to the privacy report, and nothing else in this card changes.
<!-- privacy-figures:end -->

## Leakage checks

`tests/test_leakage.py`: feature names carry no load; hour features never read a later hour; the validation months follow the training months; in every cold-start fold the held-out client is in no training call (a planted fold that includes it trips the guard); the client signature query reads store metadata, never a DayProfile or a stream. Known and not a leak of load: the typical-day profiles in a client store are built from 2017, the test year, and are used only by "days like this" search, never by training or by the signature.

## Reproduce

```
uv run barid federated run
uv run python -m barid.stats.report
uv run pytest tests/test_leakage.py tests/federated
```
