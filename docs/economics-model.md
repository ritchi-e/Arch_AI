# Economics model

`engine/economics/calculator.py` is independent of the simulator. Inputs: an architecture, an
optional simulation result (utilisation, tokens, requests, replica-seconds), `EconomicsAssumptions`
and a catalogue that can carry per-project overrides.

- Cloud: instance price × count × regional multiplier × (1 − reserved discount). GPU rental: count × $/GPU-h.
- Self-hosted: capex amortised over `amortization_months` (GPU plus a server overhead fraction), plus maintenance as a share of capex per year.
- Usage: hosted model tokens × $/M, CDN egress, serverless GB-s and invocations, inter-region transfer.
- Energy: IT power = Σ TDP × (idle + (1 − idle) × utilisation), plus host overhead. Facility energy = IT energy × PUE.
  PUE comes from the assumptions, then the region node, then the PUE implied by modelled cooling/UPS/PDU, then the catalogue.
  Electricity cost = facility kWh × tariff. It is charged only when the operator pays for power; in cloud rental it is part of the price.
- Unit economics: cost per request, per 1M successful requests, per 1M generated tokens, per 1M
  processed tokens, and per completed workflow. The failed-workflow share is reported too, because failed workflows still pay for their tokens.

Catalogues are versioned files in `data/`, seeded into the `hardware_catalog`, `cloud_pricing` and `energy_pricing` tables.
Each run records the catalogue versions it used.
