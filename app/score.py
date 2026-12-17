"""Scoring a carrier on landed cost, not freight.

Freight is the number on the rate card. Landed cost is what the shipment actually
costs once the things that go wrong are priced in:

    landed = freight + cod fee
           + P(damage) x order value
           + P(ndr)    x re-attempt cost
           + P(rto)    x (return freight + handling)
           + P(late)   x sla penalty

Every probability in that expression is estimated from a finite sample, and most
lanes have a small one. That is the part this module takes seriously.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .lanes import Performance, RateCard, Shipment

# What a failed delivery attempt costs us in handling and re-dispatch, before any
# freight. A flat figure is enough; the ranking is not sensitive to it.
NDR_HANDLING_COST = 35.0

# An RTO costs the return leg plus putaway. Return freight is charged at roughly the
# forward rate by most carriers, so it is priced from the forward freight.
RTO_HANDLING_COST = 45.0
RTO_RETURN_FREIGHT_SHARE = 1.0

# What a broken delivery promise costs. Not a refund: the support contact, the
# review risk and the repeat-purchase damage. Deliberately conservative.
SLA_BREACH_PENALTY = 120.0

# Prior strength for shrinkage, in shipments. A lane with this many shipments is
# weighted half on its own history and half on the carrier-agnostic baseline.
PRIOR_SHIPMENTS = 200

# The fallback when a lane has no history at all. These are ordinary Indian
# e-commerce baselines, and they are priors, not measurements.
BASELINE = {"damage_rate": 0.012, "ndr_rate": 0.085, "rto_rate": 0.060}

# COD orders fail and come back far more often than prepaid ones. Applying one blended
# RTO rate to both is why COD-heavy sellers consistently under-price their worst lanes.
COD_RTO_MULTIPLIER = 2.4
COD_NDR_MULTIPLIER = 1.6


def shrink(observed: float, n: int, prior: float, prior_n: int = PRIOR_SHIPMENTS) -> float:
    """Pull a small-sample rate toward the baseline, in proportion to how little we know.

    A carrier with 4 shipments and zero damage has not earned a 0% damage rate; it has
    earned "we have no idea, assume close to baseline". With 4,000 shipments the
    observed rate stands almost on its own. This is the single most important line in
    the file, because without it the engine systematically prefers whichever carrier
    happens to have the least history on a lane.
    """
    if n <= 0:
        return prior
    w = n / (n + prior_n)
    return round(w * observed + (1 - w) * prior, 6)


@dataclass(frozen=True)
class Quote:
    carrier: str
    serviceable: bool
    chargeable_kg: float
    freight: float
    cod_fee: float
    expected_damage: float
    expected_ndr: float
    expected_rto: float
    expected_sla: float
    landed_cost: float
    transit_p50: float
    transit_p90: float
    confidence: str            # high | medium | low, from the sample size behind it
    sample_shipments: int
    reasons: tuple[str, ...] = field(default=())

    @property
    def risk_cost(self) -> float:
        return round(self.expected_damage + self.expected_ndr + self.expected_rto + self.expected_sla, 2)


def _confidence(n: int) -> str:
    if n >= 1000:
        return "high"
    if n >= 150:
        return "medium"
    return "low"


def quote(
    shipment: Shipment,
    card: RateCard,
    perf: Performance | None,
    serviceable: bool,
) -> Quote:
    """Price one carrier for one shipment. Unserviceable carriers are quoted and
    flagged, never scored: the caller drops them, so the report can still show the
    operator why a carrier they expected to see is absent."""

    cw = shipment.chargeable_kg(card.volumetric_divisor)
    freight = card.freight(cw)
    cod = card.cod_fee(shipment.order_value) if shipment.is_cod else 0.0

    n = perf.shipments if perf else 0
    damage = shrink(perf.damage_rate if perf else 0.0, n, BASELINE["damage_rate"])
    ndr = shrink(perf.ndr_rate if perf else 0.0, n, BASELINE["ndr_rate"])
    rto = shrink(perf.rto_rate if perf else 0.0, n, BASELINE["rto_rate"])

    if shipment.is_cod:
        ndr = min(1.0, ndr * COD_NDR_MULTIPLIER)
        rto = min(1.0, rto * COD_RTO_MULTIPLIER)

    exp_damage = round(damage * shipment.order_value, 2)
    exp_ndr = round(ndr * NDR_HANDLING_COST, 2)
    exp_rto = round(rto * (freight * RTO_RETURN_FREIGHT_SHARE + RTO_HANDLING_COST), 2)

    # The SLA term is zero unless a promise was actually made. p90 is the right
    # statistic here: a promise is broken by the tail, not by the median.
    exp_sla = 0.0
    if shipment.promised_days > 0 and perf is not None and perf.delivered_p90_days > 0:
        if perf.delivered_p90_days > shipment.promised_days:
            # Share of the tail past the promise, capped. Crude on purpose: a finer
            # model here would imply a precision the delivery data does not have.
            overshoot = perf.delivered_p90_days - shipment.promised_days
            p_late = min(0.10 + 0.10 * overshoot, 0.60)
            exp_sla = round(p_late * SLA_BREACH_PENALTY, 2)

    landed = round(freight + cod + exp_damage + exp_ndr + exp_rto + exp_sla, 2)

    reasons: list[str] = []
    if not serviceable:
        reasons.append(f"not serviceable at {shipment.dest_pin}")
    if cw > shipment.weight_kg + 0.001:
        reasons.append(
            f"charged on volumetric {cw} kg (divisor {card.volumetric_divisor}), "
            f"not actual {shipment.weight_kg} kg"
        )
    if n == 0:
        reasons.append("no history on this lane; priced at baseline risk")
    elif n < 150:
        reasons.append(f"only {n} shipments on this lane; risk pulled toward baseline")
    if shipment.is_cod:
        reasons.append(f"COD: RTO risk x{COD_RTO_MULTIPLIER}, NDR risk x{COD_NDR_MULTIPLIER}")
    if exp_sla > 0:
        reasons.append(
            f"p90 transit {perf.delivered_p90_days}d against a {shipment.promised_days}d promise"
        )

    return Quote(
        carrier=card.carrier,
        serviceable=serviceable,
        chargeable_kg=cw,
        freight=freight,
        cod_fee=cod,
        expected_damage=exp_damage,
        expected_ndr=exp_ndr,
        expected_rto=exp_rto,
        expected_sla=exp_sla,
        landed_cost=landed,
        transit_p50=perf.delivered_p50_days if perf else 0.0,
        transit_p90=perf.delivered_p90_days if perf else 0.0,
        confidence=_confidence(n),
        sample_shipments=n,
        reasons=tuple(reasons),
    )
