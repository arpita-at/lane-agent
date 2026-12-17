"""Run the allocation over a batch and report what the choices are worth."""
from __future__ import annotations

from collections import Counter

from .allocate import allocate, explain
from .lanes import Performance, RateCard, Shipment


def run(
    shipments: list[Shipment],
    cards: list[RateCard],
    perf: dict[tuple[str, str], Performance],
    serviceability: dict[tuple[str, str], bool],
) -> dict:
    allocations = [allocate(s, cards, perf, serviceability) for s in shipments]

    priced = [a for a in allocations if a.winner]
    unserviceable = [a for a in allocations if not a.winner]
    disagreements = [a for a in priced if a.disagrees]

    total_landed = round(sum(a.winner.landed_cost for a in priced), 2)
    total_naive = round(sum(a.naive.landed_cost for a in priced), 2)
    total_freight = round(sum(a.winner.freight + a.winner.cod_fee for a in priced), 2)

    low_conf = [a for a in priced if a.winner.confidence == "low"]

    return {
        "totals": {
            "shipments": len(shipments),
            "priced": len(priced),
            "unserviceable": len(unserviceable),
            # How often landed cost disagrees with the rate card. If this is near
            # zero the engine is not earning its keep and the operator should just
            # read the rate card.
            "disagreements": len(disagreements),
            "disagreement_rate": round(len(disagreements) / max(1, len(priced)), 3),
            "landed_cost_recommended": total_landed,
            "landed_cost_if_cheapest_freight": total_naive,
            "saving": round(total_naive - total_landed, 2),
            "freight_component": total_freight,
            "risk_component": round(total_landed - total_freight, 2),
            # Picks resting on a lane with very little history. These are the ones
            # worth a human glance, and the number most engines never surface.
            "low_confidence_picks": len(low_conf),
        },
        "carrier_mix": dict(Counter(a.winner.carrier for a in priced)),
        "shipments": [
            {
                "reference": a.shipment.reference,
                "zone": a.shipment.zone,
                "dest_pin": a.shipment.dest_pin,
                "payment_mode": a.shipment.payment_mode,
                "order_value": a.shipment.order_value,
                "recommended": a.winner.carrier if a.winner else None,
                "landed_cost": a.winner.landed_cost if a.winner else None,
                "freight": a.winner.freight if a.winner else None,
                "risk_cost": a.winner.risk_cost if a.winner else None,
                "confidence": a.winner.confidence if a.winner else None,
                "cheapest_freight_carrier": a.naive.carrier if a.naive else None,
                "disagrees": a.disagrees,
                "saving": a.saving,
                "why": explain(a),
                "options": [
                    {
                        "carrier": q.carrier,
                        "chargeable_kg": q.chargeable_kg,
                        "freight": q.freight,
                        "cod_fee": q.cod_fee,
                        "risk_cost": q.risk_cost,
                        "landed_cost": q.landed_cost,
                        "transit_p50": q.transit_p50,
                        "transit_p90": q.transit_p90,
                        "confidence": q.confidence,
                        "sample_shipments": q.sample_shipments,
                        "reasons": list(q.reasons),
                    }
                    for q in a.quotes
                ],
                "excluded": [
                    {"carrier": q.carrier, "reasons": list(q.reasons)} for q in a.excluded
                ],
            }
            for a in allocations
        ],
    }
