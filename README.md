# lane-agent

**Carrier selection scored on what a shipment actually costs, not on what the rate card
says.** Give it a lane, a box and an order value, and it ranks the serviceable carriers
by landed cost: freight plus the expected damage, failed deliveries, returns and broken
delivery promises that follow from picking that carrier on that lane.

Rules decide. Nothing here books a consignment.

Sample data is synthetic. There are no real rate cards or carrier performance figures in
this repo.

```
shipment + rate cards + serviceability + lane history
        │
        ├─► filter on serviceability   (hard)   unserviceable is excluded, never penalised
        ├─► chargeable weight          (rules)  max(actual, volumetric), divisor per carrier
        ├─► freight + COD fee          (rules)  slabs round up, fuel surcharge on top
        ├─► shrink the risk rates      (rules)  small samples pulled toward baseline
        ├─► expected damage/NDR/RTO/SLA(rules)  priced in rupees, not scored in points
        └─► rank by landed cost, explain the disagreement with the rate card
```

---

## The finding this exists to surface

**On the synthetic sample, risk is ₹363 of a ₹1,641 landed total, and the rate card shows
none of it.** On 4 of the 7 priced shipments, the cheapest freight is not the cheapest
shipment.

```
landed cost, recommended         1,641.38
landed cost, cheapest freight    1,789.79
avoided                            148.41   (8.3%)

freight component                1,278.70
risk component                     362.68   (22% of landed cost)
```

The worked example, `SHP-1002`, a ₹649 COD parcel to Delhi:

> `ekart` at ₹138.04 landed beats `xpressbees` at ₹180.97, even though `xpressbees`
> quotes ₹58.32 freight against ₹63.22. The gap is risk: `xpressbees` carries ₹92.65 of
> expected damage, NDR, RTO and SLA cost against ₹42.82.

The operator picking off the rate card saves ₹4.90 on freight and loses ₹42.93 on the
shipment.

---

## Landed cost

```
landed = freight + cod_fee
       + P(damage) × order_value
       + P(ndr)    × ndr_handling
       + P(rto)    × (return_freight + rto_handling)
       + P(late)   × sla_penalty
```

Four things in that expression are worth defending.

**Damage is priced against the order value, not the freight.** A 1% damage rate on a
₹10,000 order is ₹100 of expected cost, which dwarfs the entire freight bill. This is why
high-value shipments should route differently from cheap ones on the same lane, and why
a single "preferred carrier" per lane is always leaving money somewhere.

**COD is not prepaid with a fee bolted on.** COD orders fail delivery and come back far
more often. The engine multiplies RTO risk by 2.4 and NDR risk by 1.6 for COD, on top of
the COD fee itself. `SHP-1001` and `SHP-1002` are the same parcel to the same pincode and
land at different costs for exactly this reason. Applying one blended RTO rate to both is
why COD-heavy sellers under-price their worst lanes.

**The SLA term is zero unless a promise was made,** and it is driven by p90 transit, not
the median. A promise is broken by the tail. A carrier with a 2-day median and a 7-day p90
misses a 4-day promise often enough to matter, and the median hides that completely.

**Serviceability is a filter, never a penalty.** A carrier that cannot reach the pincode
is excluded from the ranking and reported separately, so the operator can see why a
carrier they expected is missing. A carrier absent from the serviceability file is treated
as *not* serviceable: defaulting the other way books shipments into a black hole and finds
out two days later.

---

## The statistical part: why a perfect carrier is usually just a new one

The raw lane history in the sample says `ekart` has **zero** damage across every zone.
Taken at face value that makes it the best carrier in the fleet.

It has 38 shipments on that lane.

Zero damage over 38 shipments is not evidence of a safe carrier. It is the absence of
evidence, and an allocation engine that reads it as a rate will systematically prefer
whichever carrier happens to have the least history on each lane, which is close to the
worst possible selection rule.

So every rate is shrunk toward a baseline in proportion to how little we know:

```python
w = n / (n + PRIOR_SHIPMENTS)      # PRIOR_SHIPMENTS = 200
rate = w * observed + (1 - w) * baseline
```

- 0 shipments → the baseline, entirely.
- 38 shipments → 16% observed, 84% baseline.
- 200 shipments → an even split.
- 12,000 shipments → 98% observed; the history stands on its own.

It pulls in both directions: a carrier with 5 shipments and a 50% damage rate is not a
50% damage carrier either, and shrinkage brings it back under 10%.

### What shrinkage does *not* fix, and the honest limitation

Shrinkage reduces the pull toward thin-history carriers. It does not remove it. On this
sample `ekart` still wins 3 of 7 shipments, because baseline risk is genuinely better
than `xpressbees`'s well-measured 2.6% damage rate. That recommendation is defensible
("we don't know this carrier, and baseline beats a known-bad one") but it is not the same
kind of claim as the `bluedart` and `delhivery` picks.

So the report counts them. `low_confidence_picks` is a reported metric, and the demo
flags each one. The proper fix is an explicit exploration budget: deliberately route a
small, capped share of traffic to thin-history carriers to buy the data, rather than
letting the scorer drift there by accident. That is not built here, and pretending the
shrinkage alone solves it would be the dishonest version of this README.

---

## Volumetric weight, and why the per-kg rate is a trap

Chargeable weight is `max(actual, L×B×H ÷ divisor)`, and **the divisor differs by
carrier**: 4000, 5000 and 6000 all appear in the sample.

`SHP-1004` is a 0.6 kg box measuring 45×38×30 cm. Its chargeable weight is 12.8 kg on a
4000 divisor and 8.6 kg on a 6000 divisor. The carrier with the highest per-kg rate can
easily be the cheapest shipment, and the carrier with the lowest headline rate can be the
most expensive. Comparing rate cards on the per-kg number alone gets this backwards every
time for light bulky goods.

Slabs also round up, never down. 2.1 kg against a 0.5 kg increment is charged as four
increments, not three and a fraction.

---

## The metric to watch

**Disagreement rate: how often does landed cost pick a different carrier from the rate
card?** On the sample it is **57%**.

If that number sits near zero, this engine is not earning its keep and the operator
should go back to reading the rate card. If it sits near 100%, the risk model is
probably overpowered relative to freight and wants re-checking against actual outcomes.

The other number worth watching is `low_confidence_picks`, for the reason above.

---

## Product case study and acceptance checks

[Product requirements, prioritisation and pilot plan](docs/product-brief.md) · [Postman API collection](docs/lane-agent.postman_collection.json)

The cost reduction is measured against the cheapest-freight baseline: INR 148.41 / INR 1,789.79 = 8.29%. The Postman collection contains five requests and nine assertions, verified locally through Newman.

## Run it

```bash
pip install -r requirements-dev.txt
pytest                                  # 38 tests
uvicorn app.main:app --reload           # then open http://127.0.0.1:8000
```

```bash
curl -s -F shipments=@samples/shipments.csv \
        -F rate_cards=@samples/rate_cards.csv \
        -F performance=@samples/performance.csv \
        -F serviceability=@samples/serviceability.csv \
        http://127.0.0.1:8000/api/allocate | jq .totals
```

`performance` and `serviceability` are optional, and leaving them out is not free.
Without performance every carrier is priced at baseline risk and the ranking collapses
back to freight. Without serviceability nothing is serviceable, which is the safe default
and returns no winners.

Set `LANE_API_TOKEN` before exposing it anywhere.

## Layout

| Path | What it holds |
|---|---|
| `app/lanes.py` | Data model and loading. Slab arithmetic and volumetric weight live here. |
| `app/score.py` | Landed cost, and the shrinkage. The most important function is `shrink`. |
| `app/allocate.py` | Serviceability filter, ranking, and the sentence explaining the disagreement. |
| `app/pipeline.py` | Batch run and the reported metrics. |
| `app/main.py` | FastAPI. Books nothing. |
| `tests/` | 38 tests. Every trap above is one of them. |

## Scope, and what is deliberately left out

**In scope:** pricing the carriers, ranking them on landed cost, explaining the
disagreement with the rate card, and saying how much confidence sits behind each pick.

**Out of scope, on purpose:**

- **Booking.** A booking call is not idempotent. Retry it and you have two consignments
  and two real costs. That belongs to the system that owns the shipment.
- **An exploration budget.** The known gap above. It needs a policy decision about how
  much traffic a seller is willing to spend on learning, which is not a scoring question.
- **Carrier capacity and pickup cut-offs.** A carrier can be serviceable, cheapest and
  still unable to collect today. Real allocation needs that feed; this does not have it.
- **Negotiated rates that change with volume.** The rate card here is static.

Apache-2.0.
