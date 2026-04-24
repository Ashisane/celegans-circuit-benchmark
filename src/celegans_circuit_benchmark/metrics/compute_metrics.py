from __future__ import annotations

from typing import Any, Sequence

import numpy as np


MODEL_AGNOSTIC_INTERPRETATION = {
    "activity_variable": "c302 exports membrane voltage in mV; other models should substitute any scalar neuron activity level.",
    "peak_voltage": "Interpret as peak response.",
    "voltage_trace": "Interpret as activation trace.",
    "depolarization_above_baseline": "Interpret as response gain above baseline.",
    "current_injection_amplitude": "Interpret as perturbation strength.",
}


METRIC_CONTRACT = {
    "metric1_peak_response": {
        "definition": "For each neuron i, Metric 1 is max_t x_i(t), where x_i(t) is the model's scalar activity trace.",
        "primary_cross_model_target": True,
    },
    "metric2_mean_percent_depolarization": {
        "definition": "For c302 only, Metric 2 is the mean over neurons of ((peak_i - baseline_i) / (0 - baseline_i)) * 100.",
        "primary_cross_model_target": False,
        "note": "This metric rescales to 0 mV and is therefore c302-specific. It should be treated as secondary when comparing to non-voltage models.",
    },
    "metric3_directional_selectivity_ratio": {
        "definition": "Metric 3 is mean response gain across backward command neurons divided by mean response gain across forward command neurons.",
        "primary_cross_model_target": True,
    },
    "metric4_bilateral_symmetry_index": {
        "definition": "For each bilateral pair (L, R), Metric 4 is abs(gain_L - gain_R) / max(gain_L, gain_R). The reported mean is the arithmetic mean across defined bilateral pairs.",
        "primary_cross_model_target": True,
    },
}


def compute_baseline_activity(
    activity_traces: np.ndarray, time_ms: np.ndarray, baseline_end_ms: float
) -> np.ndarray:
    baseline_mask = time_ms < baseline_end_ms
    if not baseline_mask.any():
        raise ValueError("No pre-stimulus baseline points were found.")
    return activity_traces[baseline_mask, :].mean(axis=0)


def extract_peak_response(activity_traces: np.ndarray) -> np.ndarray:
    return activity_traces.max(axis=0)


def compute_response_gain(peak_response: np.ndarray, baseline_activity: np.ndarray) -> np.ndarray:
    return peak_response - baseline_activity


def build_named_metric(
    neuron_order: Sequence[str], values: np.ndarray, *, decimals: int = 4
) -> dict[str, float]:
    return {
        name: round(float(value), decimals) for name, value in zip(neuron_order, values, strict=False)
    }


def compute_mean_percent_depolarization(
    neuron_order: Sequence[str],
    peak_response: np.ndarray,
    baseline_activity: np.ndarray,
) -> tuple[float, dict[str, float]]:
    percent_depolarization = np.divide(
        peak_response - baseline_activity,
        -baseline_activity,
        out=np.zeros_like(peak_response),
        where=np.abs(baseline_activity) > 1e-9,
    ) * 100.0
    return round(float(np.mean(percent_depolarization)), 6), build_named_metric(
        neuron_order, percent_depolarization, decimals=4
    )


def compute_directional_selectivity_ratio(
    response_gain_by_neuron: dict[str, float],
    backward_neurons: Sequence[str],
    forward_neurons: Sequence[str],
) -> dict[str, Any]:
    backward_values = [
        response_gain_by_neuron[name] for name in backward_neurons if name in response_gain_by_neuron
    ]
    forward_values = [
        response_gain_by_neuron[name] for name in forward_neurons if name in response_gain_by_neuron
    ]
    backward_mean = float(np.mean(backward_values)) if backward_values else float("nan")
    forward_mean = float(np.mean(forward_values)) if forward_values else float("nan")
    if np.isnan(backward_mean) or np.isnan(forward_mean) or forward_mean <= 0:
        ratio = None
    else:
        ratio = round(backward_mean / forward_mean, 6)
    return {
        "ratio": ratio,
        "backward_mean_response_gain": round(backward_mean, 6)
        if not np.isnan(backward_mean)
        else None,
        "forward_mean_response_gain": round(forward_mean, 6)
        if not np.isnan(forward_mean)
        else None,
    }


def compute_bilateral_symmetry_index(
    response_gain_by_neuron: dict[str, float], bilateral_pairs: Sequence[Sequence[str]]
) -> dict[str, float | None]:
    symmetry: dict[str, float | None] = {}
    values: list[float] = []
    for left_name, right_name in bilateral_pairs:
        key = f"{left_name}_{right_name}"
        if left_name in response_gain_by_neuron and right_name in response_gain_by_neuron:
            left_value = max(response_gain_by_neuron[left_name], 0.0)
            right_value = max(response_gain_by_neuron[right_name], 0.0)
            denom = max(left_value, right_value, 1e-9)
            value = round(abs(left_value - right_value) / denom, 6)
            symmetry[key] = value
            values.append(value)
        else:
            symmetry[key] = None
    symmetry["mean"] = round(float(np.mean(values)), 6) if values else None
    return symmetry


def summarize_mean_peak_response(peak_response_by_neuron: dict[str, float]) -> float:
    return round(float(np.mean(list(peak_response_by_neuron.values()))), 4)
