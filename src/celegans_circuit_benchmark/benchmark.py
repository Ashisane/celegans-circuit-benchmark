from __future__ import annotations

import argparse
import csv
import importlib
import json
import re
import shutil
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from celegans_circuit_benchmark.metrics import (
    METRIC_CONTRACT,
    MODEL_AGNOSTIC_INTERPRETATION,
    build_named_metric,
    compute_baseline_activity,
    compute_bilateral_symmetry_index,
    compute_directional_selectivity_ratio,
    compute_mean_percent_depolarization,
    compute_response_gain,
    extract_peak_response,
    summarize_mean_peak_response,
)


BENCHMARK_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BENCHMARK_ROOT.parent
C302_ROOT = REPO_ROOT / "c302"
C302_PACKAGE = C302_ROOT / "c302"
CONFIG_PATH = BENCHMARK_ROOT / "configs" / "benchmark_config.json"
DEFAULT_OUTPUT_DIR = BENCHMARK_ROOT / "artifacts" / "latest"
READER_MODULE_NAME = "celegans_benchmark_stage8_reader"


def ensure_import_paths() -> None:
    for path in (BENCHMARK_ROOT / "src", C302_ROOT):
        path_str = str(path)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)


def ensure_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def pushd(path: Path):
    original = Path.cwd()
    try:
        ensure_directory(path)
        os = __import__("os")
        os.chdir(path)
        yield
    finally:
        os.chdir(original)


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def sync_reader_into_c302() -> Path:
    source = BENCHMARK_ROOT / "src" / "celegans_circuit_benchmark" / "lesioned_stage8_reader.py"
    dest = C302_PACKAGE / f"{READER_MODULE_NAME}.py"
    if not dest.exists() or source.read_text(encoding="utf-8") != dest.read_text(encoding="utf-8"):
        shutil.copy2(source, dest)
    return dest


def import_runtime_reader(stage: int, excluded: list[str]):
    ensure_import_paths()
    sync_reader_into_c302()
    importlib.invalidate_caches()
    module_name = f"c302.{READER_MODULE_NAME}"
    if module_name in sys.modules:
        module = importlib.reload(sys.modules[module_name])
    else:
        module = importlib.import_module(module_name)
    module.set_stage(stage)
    module.set_excluded_neurons(excluded)
    return module


def load_stage_circuit(stage: int, requested_circuit: list[str]) -> tuple[list[str], list[str]]:
    ensure_import_paths()
    from c302.witvliet_reader import WitvlietDataReader

    cells, _ = WitvlietDataReader(stage=stage).read_data(include_nonconnected_cells=False)
    available = set(cells)
    present = [name for name in requested_circuit if name in available]
    absent = [name for name in requested_circuit if name not in available]
    return present, absent


def configure_params(amplitude_pa: float, delay_ms: float, duration_ms: float):
    import c302
    from c302 import parameters_C0

    params = parameters_C0.ParameterisedModel()
    params.set_bioparameter(
        "unphysiological_offset_current", f"{amplitude_pa} pA", "celegans_circuit_benchmark", "0"
    )
    params.set_bioparameter(
        "unphysiological_offset_current_del", f"{delay_ms} ms", "celegans_circuit_benchmark", "0"
    )
    params.set_bioparameter(
        "unphysiological_offset_current_dur", f"{duration_ms} ms", "celegans_circuit_benchmark", "0"
    )
    return c302, params


def run_lems(lems_path: Path, target_directory: Path) -> bool:
    from pyneuroml import pynml

    with pushd(target_directory):
        return bool(
            pynml.run_lems_with_jneuroml(
                lems_path.name,
                nogui=True,
                load_saved_data=False,
                plot=False,
                max_memory="4G",
                verbose=False,
            )
        )


def parse_output_columns(lems_path: Path, dat_name: str) -> list[str]:
    if not lems_path.exists():
        return []
    text = lems_path.read_text(encoding="utf-8")
    pattern = rf'<OutputFile[^>]*fileName="{re.escape(dat_name)}"[^>]*>(.*?)</OutputFile>'
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return []
    columns = re.findall(r'<OutputColumn\s+id="([^"]+)"', match.group(1))
    return [column.replace("_v", "").replace("Pop_", "") for column in columns]


def run_perturbation(
    label: str,
    perturbation: dict[str, Any],
    runtime_config: dict[str, Any],
    present_circuit: list[str],
    raw_runs_dir: Path,
) -> dict[str, Any]:
    import c302

    stage = int(runtime_config["stage"])
    sim_cfg = runtime_config["simulation"]
    stimulated = list(perturbation["stimulated"])
    lesioned = list(perturbation["lesioned"])
    amplitude_pa = float(perturbation["amplitude_pA"])
    net_id = str(perturbation["net_id"])
    circuit_neurons = [name for name in present_circuit if name not in set(lesioned)]

    if not set(stimulated).issubset(set(circuit_neurons)):
        missing = sorted(set(stimulated) - set(circuit_neurons))
        raise ValueError(f"Stimulated neurons missing from circuit for {label}: {missing}")

    import_runtime_reader(stage=stage, excluded=lesioned)
    c302_module, params = configure_params(
        amplitude_pa=amplitude_pa,
        delay_ms=float(sim_cfg["delay_ms"]),
        duration_ms=float(sim_cfg["stimulation_duration_ms"]),
    )

    run_dir = ensure_directory(raw_runs_dir / label)
    c302_module.generate(
        net_id,
        params,
        data_reader=READER_MODULE_NAME,
        cells=circuit_neurons,
        cells_to_stimulate=stimulated,
        cells_to_plot=circuit_neurons,
        duration=float(sim_cfg["simulation_duration_ms"]),
        dt=float(sim_cfg["dt_ms"]),
        target_directory=str(run_dir),
        verbose=False,
    )

    lems_path = run_dir / f"LEMS_{net_id}.xml"
    dat_path = run_dir / f"{net_id}.dat"
    ok = run_lems(lems_path, run_dir)
    if not ok or not dat_path.exists():
        raise RuntimeError(f"Simulation failed for {label}")

    raw = np.loadtxt(dat_path)
    time_ms = raw[:, 0] * 1000.0
    activity_traces = raw[:, 1:] * 1000.0
    neuron_order = parse_output_columns(lems_path, dat_path.name) or list(circuit_neurons)
    if len(neuron_order) != activity_traces.shape[1]:
        raise RuntimeError(
            f"Column mismatch for {label}: {len(neuron_order)} names vs {activity_traces.shape[1]} traces"
        )

    baseline_activity = compute_baseline_activity(
        activity_traces, time_ms, float(sim_cfg["delay_ms"])
    )
    peak_response = extract_peak_response(activity_traces)
    response_gain = compute_response_gain(peak_response, baseline_activity)

    peak_response_by_neuron = build_named_metric(neuron_order, peak_response, decimals=4)
    response_gain_by_neuron = {
        name: float(value) for name, value in zip(neuron_order, response_gain, strict=False)
    }
    metric2_mean, metric2_per_neuron = compute_mean_percent_depolarization(
        neuron_order, peak_response, baseline_activity
    )
    directional = compute_directional_selectivity_ratio(
        response_gain_by_neuron,
        runtime_config["backward_neurons"],
        runtime_config["forward_neurons"],
    )
    symmetry = compute_bilateral_symmetry_index(
        response_gain_by_neuron, runtime_config["bilateral_pairs"]
    )

    return {
        "amplitude_pA": amplitude_pa,
        "stimulated": stimulated,
        "lesioned": lesioned,
        "circuit_neurons_used": neuron_order,
        "metric1_peak_response": peak_response_by_neuron,
        "metric1_peak_voltage": peak_response_by_neuron,
        "metric2_mean_percent_depolarization": metric2_mean,
        "metric2_per_neuron_percent_depolarization": metric2_per_neuron,
        "metric3_directional_selectivity_ratio": directional["ratio"],
        "metric3_backward_forward_ratio": directional["ratio"],
        "metric3_backward_mean_response_gain": directional["backward_mean_response_gain"],
        "metric3_forward_mean_response_gain": directional["forward_mean_response_gain"],
        "metric3_backward_mean_delta_mV": directional["backward_mean_response_gain"],
        "metric3_forward_mean_delta_mV": directional["forward_mean_response_gain"],
        "metric4_bilateral_symmetry_index": symmetry,
        "metric4_bilateral_symmetry": symmetry,
        "raw_traces_available": True,
        "time_ms": time_ms,
        "activity_traces": activity_traces,
        "raw_dat_path": str(dat_path),
    }


def build_report(metadata: dict[str, Any], perturbations: dict[str, dict[str, Any]]) -> str:
    p1 = perturbations["P1_baseline"]
    p2 = perturbations["P2_AVAL_lesion"]
    p3 = perturbations["P3_unilateral_touch"]
    p1_low = perturbations["P1_low"]
    p2_low = perturbations["P2_low"]
    p3_low = perturbations["P3_low"]

    def fmt(value: Any) -> str:
        if value is None:
            return "NA"
        if isinstance(value, float):
            return f"{value:.4f}"
        return str(value)

    p1_ratio = p1["metric3_directional_selectivity_ratio"]
    p2_ratio = p2["metric3_directional_selectivity_ratio"]
    p1_low_ratio = p1_low["metric3_directional_selectivity_ratio"]
    p2_low_ratio = p2_low["metric3_directional_selectivity_ratio"]
    p1_sym = p1["metric4_bilateral_symmetry_index"].get("mean")
    p3_sym = p3["metric4_bilateral_symmetry_index"].get("mean")
    p1_low_sym = p1_low["metric4_bilateral_symmetry_index"].get("mean")
    p3_low_sym = p3_low["metric4_bilateral_symmetry_index"].get("mean")
    lesion_delta = None if p1_ratio is None or p2_ratio is None else p2_ratio - p1_ratio
    low_asymmetry_delta = (
        None if p1_low_sym is None or p3_low_sym is None else p3_low_sym - p1_low_sym
    )
    asymmetry_delta = None if p1_sym is None or p3_sym is None else p3_sym - p1_sym
    avar_baseline = p1["metric1_peak_response"].get("AVAR")
    avar_lesion = p2["metric1_peak_response"].get("AVAR")
    avar_change = (
        None if avar_baseline is None or avar_lesion is None else avar_lesion - avar_baseline
    )

    strongest_p3_pair = max(
        (
            (name, value)
            for name, value in p3["metric4_bilateral_symmetry_index"].items()
            if name != "mean" and value is not None
        ),
        key=lambda item: item[1],
    )
    strongest_p3_low_pair = max(
        (
            (name, value)
            for name, value in p3_low["metric4_bilateral_symmetry_index"].items()
            if name != "mean" and value is not None
        ),
        key=lambda item: item[1],
    )

    lines = [
        "# Benchmark Report",
        "",
        "## 1. Benchmark hypothesis",
        "",
        "This benchmark tests whether a model can simultaneously reproduce directional selectivity and bilateral asymmetry in the same circuit protocol.",
        "- Directional selectivity means Metric 3, the backward/forward ratio, should exceed 1 under bilateral anterior touch.",
        "- Bilateral asymmetry means Metric 4 should increase under unilateral sensory stimulation.",
        "In c302, these signatures appear in different regimes rather than the same regime. The benchmark therefore tests whether that tradeoff is structural or model-dependent.",
        "",
        "## 2. Circuit setup",
        "",
        f"Stage 8 circuit neurons requested: {', '.join(metadata['requested_circuit_neurons'])}",
        f"Stage 8 circuit neurons present: {', '.join(metadata['circuit_neurons'])}",
        f"Stage 8 requested neurons absent: {', '.join(metadata['absent_requested_neurons']) if metadata['absent_requested_neurons'] else 'none'}",
        "The benchmark uses only the present stage-8 circuit neurons so the protocol remains small and directly reproducible.",
        "",
        "## 3. Results table",
        "",
        "| Metric | P1 baseline (2.0 pA) | P2 AVAL lesion (2.0 pA) | P3 unilateral touch (2.0 pA) | P1 low (0.5 pA) | P2 low (0.5 pA) | P3 low (0.5 pA) |",
        "|---|---|---|---|---|---|---|",
        f"| Metric 1 summary: mean peak response | {fmt(summarize_mean_peak_response(p1['metric1_peak_response']))} | {fmt(summarize_mean_peak_response(p2['metric1_peak_response']))} | {fmt(summarize_mean_peak_response(p3['metric1_peak_response']))} | {fmt(summarize_mean_peak_response(p1_low['metric1_peak_response']))} | {fmt(summarize_mean_peak_response(p2_low['metric1_peak_response']))} | {fmt(summarize_mean_peak_response(p3_low['metric1_peak_response']))} |",
        f"| Metric 2: mean percent depolarization | {fmt(p1['metric2_mean_percent_depolarization'])} | {fmt(p2['metric2_mean_percent_depolarization'])} | {fmt(p3['metric2_mean_percent_depolarization'])} | {fmt(p1_low['metric2_mean_percent_depolarization'])} | {fmt(p2_low['metric2_mean_percent_depolarization'])} | {fmt(p3_low['metric2_mean_percent_depolarization'])} |",
        f"| Metric 3: directional selectivity ratio | {fmt(p1_ratio)} | {fmt(p2_ratio)} | {fmt(p3['metric3_directional_selectivity_ratio'])} | {fmt(p1_low_ratio)} | {fmt(p2_low_ratio)} | {fmt(p3_low['metric3_directional_selectivity_ratio'])} |",
        f"| Metric 4: mean bilateral symmetry index | {fmt(p1_sym)} | {fmt(p2['metric4_bilateral_symmetry_index'].get('mean'))} | {fmt(p3_sym)} | {fmt(p1_low_sym)} | {fmt(p2_low['metric4_bilateral_symmetry_index'].get('mean'))} | {fmt(p3_low_sym)} |",
        "",
        "## 4. Interpretation",
        "",
    ]
    if p1_ratio is not None and p1_ratio > 1.0:
        lines.append(
            f"At 2.0 pA, the baseline perturbation passes the directional-selectivity check with Metric 3 = {p1_ratio:.4f} > 1."
        )
    else:
        lines.append(
            f"At 2.0 pA, the baseline perturbation does not pass the directional-selectivity check cleanly: Metric 3 = {fmt(p1_ratio)}."
        )
    if p1_low_ratio is not None and p1_low_ratio > 1.0:
        lines.append(
            f"At 0.5 pA, P1_low does pass the same check with Metric 3 = {p1_low_ratio:.4f} > 1, making the lower-amplitude regime more plausible for cross-model comparison."
        )
    else:
        lines.append(
            f"At 0.5 pA, P1_low still does not show backward dominance cleanly: Metric 3 = {fmt(p1_low_ratio)}."
        )
    lines.extend(
        [
            f"The AVAL lesion changes Metric 3 by {fmt(lesion_delta)} relative to baseline, and AVAR peak response changes by {fmt(avar_change)} in the c302 native units.",
            f"At 0.5 pA, Metric 3 changes from {fmt(p1_low_ratio)} in P1_low to {fmt(p2_low_ratio)} in P2_low.",
            f"Metric 4 changes by {fmt(asymmetry_delta)} from P1 to P3 and by {fmt(low_asymmetry_delta)} from P1_low to P3_low.",
            f"The strongest asymmetric bilateral pair is {strongest_p3_pair[0]} = {strongest_p3_pair[1]:.4f} at 2.0 pA and {strongest_p3_low_pair[0]} = {strongest_p3_low_pair[1]:.4f} at 0.5 pA.",
            "",
            "## 5. Known limitations",
            "",
            "- c302 uses adult HH-derived parameters adapted for graded synapses.",
            "- Witvliet D8 is a population-average connectome with substantial inter-individual variability.",
            "- Gap junctions are included, but the benchmark does not distinguish their uncertainty from chemical synapse uncertainty.",
            "- c302 does not model neuropeptide modulation.",
            "- The stimulus is artificial current injection, not mechanosensory transduction.",
            "- Activation depth metric (Metric 2) should be interpreted with caution in graded-synapse models - the -50 mV threshold is reached by most neurons even at low stimulation amplitudes. The KENTA collaborator should compare raw peak responses (Metric 1) and bilateral symmetry (Metric 4) as the primary comparison targets.",
        ]
    )
    return "\n".join(lines) + "\n"


def write_metrics_summary(path: Path, perturbations: dict[str, dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "label",
                "amplitude_pA",
                "mean_peak_response_native_units",
                "metric2_mean_percent_depolarization",
                "metric3_directional_selectivity_ratio",
                "metric4_mean_bilateral_symmetry_index",
            ]
        )
        for label, payload in perturbations.items():
            writer.writerow(
                [
                    label,
                    payload["amplitude_pA"],
                    summarize_mean_peak_response(payload["metric1_peak_response"]),
                    payload["metric2_mean_percent_depolarization"],
                    payload["metric3_directional_selectivity_ratio"],
                    payload["metric4_bilateral_symmetry_index"].get("mean"),
                ]
            )


def build_metadata(
    config: dict[str, Any],
    present_circuit: list[str],
    absent_circuit: list[str],
    output_dir: Path,
) -> dict[str, Any]:
    ensure_import_paths()
    import c302

    return {
        "benchmark_name": config["benchmark_name"],
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark_root": str(BENCHMARK_ROOT),
        "output_dir": str(output_dir),
        "c302_version": getattr(c302, "__version__", "unknown"),
        "parameters": config["parameters"],
        "connectivity_stage": f"Witvliet_D{config['stage']}",
        "stimulation_amplitudes_pA": sorted(
            {float(payload["amplitude_pA"]) for payload in config["perturbations"].values()}
        ),
        "stimulation_duration_ms": float(config["simulation"]["stimulation_duration_ms"]),
        "stimulation_delay_ms": float(config["simulation"]["delay_ms"]),
        "simulation_duration_ms": float(config["simulation"]["simulation_duration_ms"]),
        "dt_ms": float(config["simulation"]["dt_ms"]),
        "requested_circuit_neurons": list(config["requested_circuit_neurons"]),
        "circuit_neurons": present_circuit,
        "absent_requested_neurons": absent_circuit,
        "benchmark_hypothesis": {
            "directional_selectivity_target": "Metric 3 > 1 under bilateral anterior touch.",
            "bilateral_asymmetry_target": "Metric 4 should increase under unilateral sensory stimulation.",
            "tradeoff_question": "Can a model reproduce both signatures simultaneously, or do they emerge in different regimes as in c302?",
        },
        "model_agnostic_interpretation": MODEL_AGNOSTIC_INTERPRETATION,
        "metric_contract": METRIC_CONTRACT,
        "primary_cross_model_targets": [
            "metric1_peak_response",
            "metric3_directional_selectivity_ratio",
            "metric4_bilateral_symmetry_index",
        ],
        "secondary_c302_specific_target": "metric2_mean_percent_depolarization",
        "repo_dependencies": {
            "c302_root": str(C302_ROOT),
            "nature2021_root": str(REPO_ROOT / "nature2021"),
        },
    }


def run_benchmark(output_dir: Path) -> dict[str, Path]:
    ensure_import_paths()
    config = load_config()
    output_dir = ensure_directory(output_dir)
    traces_dir = ensure_directory(output_dir / "traces")
    raw_runs_dir = ensure_directory(output_dir / "raw_runs")

    present_circuit, absent_circuit = load_stage_circuit(
        int(config["stage"]), list(config["requested_circuit_neurons"])
    )

    perturbation_results: dict[str, dict[str, Any]] = {}
    neuron_index: dict[str, dict[str, str]] = {}

    print("=" * 72)
    print(config["benchmark_name"])
    print("=" * 72)
    print(f"Stage {config['stage']} present circuit neurons: {present_circuit}")
    if absent_circuit:
        print(f"Stage {config['stage']} absent requested neurons: {absent_circuit}")

    for label, perturbation in config["perturbations"].items():
        print("-" * 72)
        print(f"Running {label}")
        result = run_perturbation(
            label=label,
            perturbation=perturbation,
            runtime_config=config,
            present_circuit=present_circuit,
            raw_runs_dir=raw_runs_dir,
        )
        np.save(traces_dir / f"{label}.npy", result["activity_traces"])
        neuron_index[label] = {
            str(index): name for index, name in enumerate(result["circuit_neurons_used"])
        }
        perturbation_results[label] = {
            "amplitude_pA": result["amplitude_pA"],
            "stimulated": result["stimulated"],
            "lesioned": result["lesioned"],
            "circuit_neurons_used": result["circuit_neurons_used"],
            "metric1_peak_response": result["metric1_peak_response"],
            "metric1_peak_voltage": result["metric1_peak_voltage"],
            "metric2_mean_percent_depolarization": result["metric2_mean_percent_depolarization"],
            "metric2_per_neuron_percent_depolarization": result["metric2_per_neuron_percent_depolarization"],
            "metric3_directional_selectivity_ratio": result["metric3_directional_selectivity_ratio"],
            "metric3_backward_forward_ratio": result["metric3_backward_forward_ratio"],
            "metric3_backward_mean_response_gain": result["metric3_backward_mean_response_gain"],
            "metric3_forward_mean_response_gain": result["metric3_forward_mean_response_gain"],
            "metric3_backward_mean_delta_mV": result["metric3_backward_mean_delta_mV"],
            "metric3_forward_mean_delta_mV": result["metric3_forward_mean_delta_mV"],
            "metric4_bilateral_symmetry_index": result["metric4_bilateral_symmetry_index"],
            "metric4_bilateral_symmetry": result["metric4_bilateral_symmetry"],
            "raw_traces_available": True,
        }
        print(
            f"  mean percent depolarization = {perturbation_results[label]['metric2_mean_percent_depolarization']} | "
            f"directional ratio = {perturbation_results[label]['metric3_directional_selectivity_ratio']} | "
            f"mean symmetry = {perturbation_results[label]['metric4_bilateral_symmetry_index'].get('mean')}"
        )

    metadata = build_metadata(config, present_circuit, absent_circuit, output_dir)
    payload = {"metadata": metadata, "perturbations": perturbation_results}

    benchmark_json = output_dir / "benchmark_results.json"
    neuron_index_json = output_dir / "neuron_index.json"
    report_md = output_dir / "benchmark_report.md"
    metrics_csv = output_dir / "metrics_summary.csv"

    benchmark_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    neuron_index_json.write_text(json.dumps(neuron_index, indent=2), encoding="utf-8")
    report_md.write_text(build_report(metadata, perturbation_results), encoding="utf-8-sig")
    write_metrics_summary(metrics_csv, perturbation_results)

    print("=" * 72)
    print(f"Saved {benchmark_json}")
    print(f"Saved {neuron_index_json}")
    print(f"Saved {metrics_csv}")
    print(f"Saved {report_md}")
    print(f"Saved traces to {traces_dir}")
    print("=== BENCHMARK COMPLETE ===")

    return {
        "benchmark_json": benchmark_json,
        "neuron_index_json": neuron_index_json,
        "report_md": report_md,
        "metrics_csv": metrics_csv,
        "traces_dir": traces_dir,
        "raw_runs_dir": raw_runs_dir,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the MDG stage-8 circuit benchmark for the KENTA collaboration."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory where benchmark outputs should be written.",
    )
    args = parser.parse_args(argv)
    run_benchmark(args.output_dir.resolve())
    return 0
