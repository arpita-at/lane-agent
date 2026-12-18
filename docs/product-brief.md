# Lane Agent | Product requirements and API acceptance case study

**Status:** independent product prototype; synthetic shipment, carrier and performance records. This brief documents the prototype and proposes a production discovery and rollout plan.

## Problem and user workflow

A logistics operator allocating an order across carriers needs to make a reliable delivery decision quickly. Lowest freight alone can obscure the cost of failed deliveries, return freight, damage and missed promises.

- **Primary user:** logistics operations analyst allocating a shipment to a serviceable carrier.
- **Secondary user:** finance or operations manager investigating total delivery cost and exception rates.
- **Integration user:** engineer sending shipment, carrier, serviceability and performance data to the allocation API.

Workflow: validate the shipment and available services → calculate chargeable weight and freight → estimate risk-adjusted landed cost → rank eligible carriers → display the winning recommendation, confidence and reasoning → operator or downstream policy reviews before booking.

Discovery hypotheses to validate with operators: which delivery promises matter by lane and product, whether return and damage costs are available, how often carrier selection is overridden, and what data gaps cause an operator to distrust a recommendation.

## Product goals, metrics and priorities

| Priority | Product requirement | Acceptance criteria |
|---|---|---|
| P0 | Exclude unserviceable carriers before ranking. | No eligible carriers if serviceability evidence is absent. |
| P0 | Compare carriers on expected total landed cost. | Include freight, COD, expected NDR, RTO, damage and SLA cost; return a ranked recommendation and a freight-only baseline. |
| P0 | Demonstrate clear input validation and safe recommendations. | Absent required CSVs return HTTP 422; no serviceability yields an empty recommendation; excessive row or quote counts are rejected. |
| P1 | Surface uncertainty and explain trade-offs. | Show low-confidence decisions, reasons and carrier disagreement rate; smooth small performance samples toward a baseline. |
| P1 | Enable analyst and integration-user evaluation. | Render a dashboard and support a documented REST endpoint plus an importable Postman collection. |
| P2 | Validate operational value in a future pilot. | Compare actual landed cost, NDR/RTO, delivery SLA attainment, manual override and allocation completion rates in matched or randomized cohorts. |

Primary success metric: percentage reduction in expected landed cost relative to the freight-only baseline, calculated as (baseline cost − recommended cost) / baseline cost. Secondary metrics include priced shipment count, serviceability failures, carrier disagreement rate and low-confidence decisions. Delivery SLA attainment and exception rates are production guardrails. Pilot success thresholds should be agreed with stakeholders after measuring actual baseline rates.

## Prototype evaluation

The supplied sample has eight shipments, seven eligible shipments and one unserviceable shipment. The recommended allocations total INR 1,641.38 against INR 1,789.79 for cheapest freight, a modelled reduction of INR 148.41 or 8.29%. Four of seven priced shipments choose another carrier and three selections are flagged low confidence.

These are simulation results. A small synthetic sample cannot establish realised savings or production delivery impact.

## Demo and API walkthrough

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000
```

Open the dashboard at `http://127.0.0.1:8000/` and API documentation at `http://127.0.0.1:8000/docs`. Import [the Postman collection](lane-agent.postman_collection.json), set the base URL and select the sample CSV files from `samples/` for upload requests. Alternatively, with Newman installed, run from the repository root:

```bash
newman run docs/lane-agent.postman_collection.json --working-dir .
```

| Demo scenario | Expected outcome | Verified result |
|---|---|---|
| Health check | HTTP 200, healthy service | Pass |
| Sample allocation | Seven priced, one unserviceable; correct comparison metrics | Pass |
| Missing input | HTTP 422 | Pass |
| Missing serviceability | No eligible carrier recommendations | Pass |
| Upload sample CSV files | Same comparison metrics as sample endpoint | Pass |

The prototype was verified on 18 December 2026 with 39 Python tests passing and five Postman/Newman requests containing nine passing assertions. This is automated API acceptance testing. Customer acceptance, stakeholder interviews and production integration are future validation activities.

## Proposed next steps

Interview logistics operators using the discovery hypotheses, confirm data availability and derive representative baseline metrics. Run an offline replay on consented historical shipments before a shadow-mode pilot. Define escalation for low-confidence or unserviceable shipments and review overrides weekly. Prioritise any integration or booking capability only after evidence supports the allocation policy and an authorised decision owner is identified.
