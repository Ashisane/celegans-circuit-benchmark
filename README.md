# C. elegans Circuit Benchmark

This folder is an isolated, reproducible package for the MDG x KENTA circuit benchmark. It packages the adult stage-8 tap-withdrawal and locomotion experiment in a form that is easy to rerun, inspect, and port to non-c302 models.

## Benchmark hypothesis

This benchmark tests whether a model can simultaneously reproduce:
- directional selectivity: Metric 3, the backward/forward ratio, should exceed `1` under bilateral anterior touch
- bilateral asymmetry under unilateral stimulation: Metric 4 should increase when only `ALML` is stimulated

c302 shows a tradeoff: these signatures appear in different regimes rather than the same regime. The main scientific question is whether that tradeoff is structural or model-dependent.

## Model-agnostic interpretation

KENTA does not need to reproduce c302 membrane voltages directly. The benchmark should be interpreted in the following generic terms:

| c302 term | Model-agnostic term |
|---|---|
| voltage (mV) | activity level |
| peak voltage | peak response |
| voltage trace / time series | activation trace |
| depolarization above baseline | response gain above baseline |
| pA current injection amplitude | perturbation strength |

For cross-model comparison:
- Metric 1 should be read as peak response, even though c302 exports it in mV.
- Metric 2 is c302-specific because it rescales responses to `0 mV`, so it is secondary.
- Metrics 1, 3, and 4 are the primary cross-model targets.

## Formal metric contract

Formal metric definitions live in [compute_metrics.py](./src/celegans_circuit_benchmark/metrics/compute_metrics.py). That file is the canonical implementation used by the runner.

Metric definitions:
- Metric 1 `metric1_peak_response`: for each neuron `i`, `max_t x_i(t)`, where `x_i(t)` is the model's scalar activity trace.
- Metric 2 `metric2_mean_percent_depolarization`: c302-only secondary metric, `mean_i ((peak_i - baseline_i) / (0 - baseline_i)) * 100`.
- Metric 3 `metric3_directional_selectivity_ratio`: mean response gain across backward neurons divided by mean response gain across forward neurons.
- Metric 4 `metric4_bilateral_symmetry_index`: for each bilateral pair `(L, R)`, `abs(gain_L - gain_R) / max(gain_L, gain_R)`, then averaged across defined pairs.

## What is included

- `configs/benchmark_config.json`: auditable experiment definition
- `src/celegans_circuit_benchmark/`: standalone benchmark implementation
- `src/celegans_circuit_benchmark/metrics/compute_metrics.py`: formal metric definitions
- `run_benchmark.py`: simple entrypoint for reruns
- `reference_results/`: frozen validated outputs
- `artifacts/`: default location for fresh reruns

## Folder layout

```text
celegans-circuit-benchmark/
|-- README.md
|-- pyproject.toml
|-- run_benchmark.py
|-- configs/
|   `-- benchmark_config.json
|-- src/celegans_circuit_benchmark/
|   |-- __init__.py
|   |-- benchmark.py
|   |-- lesioned_stage8_reader.py
|   `-- metrics/
|       |-- __init__.py
|       `-- compute_metrics.py
|-- reference_results/
|   |-- benchmark_results.json
|   |-- benchmark_report.md
|   |-- metrics_summary.csv
|   |-- neuron_index.json
|   `-- traces/
`-- artifacts/
```

## Reproducibility

Environment assumptions:
- The repo-local `c302/` and `nature2021/` folders are present
- The Python environment can already run c302 and jNeuroML in this repo
- `numpy` and `pyNeuroML` are installed in that environment

Recommended from the repo root:

```powershell
cd C:\Users\UTKARSH\Desktop\mdg\celegans-circuit-benchmark
..\mdg_build\.venv\Scripts\python.exe run_benchmark.py
```

This writes a fresh run to:

```text
celegans-circuit-benchmark/artifacts/latest/
```

Generated outputs:
- `benchmark_results.json`
- `benchmark_report.md`
- `metrics_summary.csv`
- `neuron_index.json`
- `traces/*.npy`
- `raw_runs/<perturbation>/` with the underlying `.dat`, `.net.nml`, and `LEMS_*.xml` files

Implementation note:
- Because `c302` resolves `data_reader` modules under `c302.*`, the runner syncs one local helper module into `c302/c302/celegans_benchmark_stage8_reader.py` at runtime. All benchmark outputs stay inside this folder.

## Reference benchmark report

### Circuit setup

Requested stage-8 circuit neurons:
- `ALML, ALMR, PVML, PVMR, PVM, AVM, AVAL, AVAR, AVDL, AVDR, AVBL, AVBR, PVCL, PVCR`

Present in Witvliet D8:
- `ALML, ALMR, AVM, AVAL, AVAR, AVDL, AVDR, AVBL, AVBR, PVCL, PVCR`

Absent from Witvliet D8:
- `PVML, PVMR, PVM`

### Results table

| Metric | P1 baseline (2.0 pA) | P2 AVAL lesion (2.0 pA) | P3 unilateral touch (2.0 pA) | P1 low (0.5 pA) | P2 low (0.5 pA) | P3 low (0.5 pA) |
|---|---|---|---|---|---|---|
| Metric 1 summary: mean peak response | -10.2369 | -10.4006 | -35.6779 | -42.6479 | -42.4565 | -43.6825 |
| Metric 2: mean percent depolarization | 79.0538 | 78.7189 | 26.9947 | 12.7325 | 13.1238 | 10.6156 |
| Metric 3: directional selectivity ratio | 0.9862 | 0.9890 | 0.9023 | 1.2162 | 1.3190 | 1.0610 |
| Metric 4: mean bilateral symmetry index | 0.0219 | 0.0329 | 0.1274 | 0.0094 | 0.0141 | 0.0078 |

### Interpretation

- At `2.0 pA`, the reduced stage-8 c302 circuit does not show a clean directional-selectivity signature. `P1_baseline` stays below `1` on Metric 3.
- At `0.5 pA`, the same baseline perturbation becomes more plausible for cross-model comparison. `P1_low` gives a directional-selectivity ratio of `1.2162`.
- The AVAL lesion has very little effect at `2.0 pA`. At `0.5 pA`, it increases Metric 3 from `1.2162` to `1.3190`, but AVAR still does not show clear compensatory recruitment.
- Unilateral touch increases asymmetry strongly at `2.0 pA`, with `PVCL_PVCR` as the strongest asymmetric pair. At `0.5 pA`, the asymmetry signal weakens even though the directional ratio improves.

### Known limitations

- c302 uses adult HH-derived parameters adapted for graded synapses.
- Witvliet D8 is a population-average connectome with substantial inter-individual variability.
- Gap junctions are included, but the benchmark does not distinguish their uncertainty from chemical synapse uncertainty.
- c302 does not model neuropeptide modulation.
- The stimulus is artificial current injection, not mechanosensory transduction.
- Activation depth metric (Metric 2) should be interpreted with caution in graded-synapse models - the -50 mV threshold is reached by most neurons even at low stimulation amplitudes. The KENTA collaborator should compare raw peak responses (Metric 1) and bilateral symmetry (Metric 4) as the primary comparison targets.

### Scientific use

If KENTA matches this benchmark across baseline, lesion, and unilateral-touch perturbations, that supports the claim that these functional signatures are driven mainly by the adult stage-8 wiring pattern rather than by c302-specific membrane details. If KENTA and c302 diverge, the mismatch is still useful: it identifies which signatures depend on continuous-time conductance dynamics, graded-transmission parameterization, or other simulator-specific assumptions.

## Reference outputs bundled here

The `reference_results/` directory contains the validated outputs copied from the benchmark run used in the collaboration discussion:
- `benchmark_results.json`
- `benchmark_report.md`
- `metrics_summary.csv`
- `neuron_index.json`
- `traces/P1_baseline.npy`
- `traces/P2_AVAL_lesion.npy`
- `traces/P3_unilateral_touch.npy`
- `traces/P1_low.npy`
- `traces/P2_low.npy`
- `traces/P3_low.npy`
