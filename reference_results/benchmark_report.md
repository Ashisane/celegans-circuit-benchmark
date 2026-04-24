# Benchmark Report

## 1. Benchmark hypothesis

This benchmark tests whether a model can simultaneously reproduce directional selectivity and bilateral asymmetry in the same circuit protocol.
- Directional selectivity means Metric 3, the backward/forward ratio, should exceed 1 under bilateral anterior touch.
- Bilateral asymmetry means Metric 4 should increase under unilateral sensory stimulation.
In c302, these signatures appear in different regimes rather than the same regime. The benchmark therefore tests whether that tradeoff is structural or model-dependent.

## 2. Circuit setup

Stage 8 circuit neurons requested: ALML, ALMR, PVML, PVMR, PVM, AVM, AVAL, AVAR, AVDL, AVDR, AVBL, AVBR, PVCL, PVCR
Stage 8 circuit neurons present: ALML, ALMR, AVM, AVAL, AVAR, AVDL, AVDR, AVBL, AVBR, PVCL, PVCR
Stage 8 requested neurons absent: PVML, PVMR, PVM
The benchmark uses only the present stage-8 circuit neurons so the protocol remains small and directly reproducible.

## 3. Results table

| Metric | P1 baseline (2.0 pA) | P2 AVAL lesion (2.0 pA) | P3 unilateral touch (2.0 pA) | P1 low (0.5 pA) | P2 low (0.5 pA) | P3 low (0.5 pA) |
|---|---|---|---|---|---|---|
| Metric 1 summary: mean peak response | -10.2369 | -10.4006 | -35.6779 | -42.6479 | -42.4565 | -43.6825 |
| Metric 2: mean percent depolarization | 79.0538 | 78.7189 | 26.9947 | 12.7325 | 13.1238 | 10.6156 |
| Metric 3: directional selectivity ratio | 0.9862 | 0.9890 | 0.9023 | 1.2162 | 1.3190 | 1.0610 |
| Metric 4: mean bilateral symmetry index | 0.0219 | 0.0329 | 0.1274 | 0.0094 | 0.0141 | 0.0078 |

## 4. Interpretation

At 2.0 pA, the baseline perturbation does not pass the directional-selectivity check cleanly: Metric 3 = 0.9862.
At 0.5 pA, P1_low does pass the same check with Metric 3 = 1.2162 > 1, making the lower-amplitude regime more plausible for cross-model comparison.
The AVAL lesion changes Metric 3 by 0.0028 relative to baseline, and AVAR peak response changes by 0.0000 in the c302 native units.
At 0.5 pA, Metric 3 changes from 1.2162 in P1_low to 1.3190 in P2_low.
Metric 4 changes by 0.1055 from P1 to P3 and by -0.0016 from P1_low to P3_low.
The strongest asymmetric bilateral pair is PVCL_PVCR = 0.3823 at 2.0 pA and PVCL_PVCR = 0.0233 at 0.5 pA.

## 5. Known limitations

- c302 uses adult HH-derived parameters adapted for graded synapses.
- Witvliet D8 is a population-average connectome with substantial inter-individual variability.
- Gap junctions are included, but the benchmark does not distinguish their uncertainty from chemical synapse uncertainty.
- c302 does not model neuropeptide modulation.
- The stimulus is artificial current injection, not mechanosensory transduction.
- Activation depth metric (Metric 2) should be interpreted with caution in graded-synapse models - the -50 mV threshold is reached by most neurons even at low stimulation amplitudes. The KENTA collaborator should compare raw peak responses (Metric 1) and bilateral symmetry (Metric 4) as the primary comparison targets.
