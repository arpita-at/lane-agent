"""Choosing between quotes, and saying what the choice cost.

The recommendation is the cheapest landed cost among serviceable carriers. The part
that matters for a human reading it is the comparison against the cheapest *freight*,
because that is the carrier the operator would otherwise have picked.
"""
from __future__ import annotations

from dataclasses import dataclass

from .lanes import Performance, RateCard, Shipment
from .score import Quote, quote


@dataclass(frozen=True)
class Allocation:
    shipment: Shipment
    quotes: tuple[Quote, ...]          # serviceable only, cheapest landed first
    excluded: tuple[Quote, ...]        # unserviceable, kept so the operator sees why
    winner: Quote | None
    naive: Quote | None                # what picking on freight alone would have chosen

    @property
    def saving(self) -> float:
        """Landed cost avoided by not taking the cheapest-freight carrier.

        Negative is possible and is not a bug: sometimes the cheapest freight really
        is the best landed cost, and then the honest answer is that this engine added
        nothing on this shipment.
        """
        if not self.winner or not self.naive:
            return 0.0
        return round(self.naive.landed_cost - self.winner.landed_cost, 2)

    @property
    def disagrees(self) -> bool:
        return bool(self.winner and self.naive and self.winner.carrier != self.naive.carrier)


def allocate(
    shipment: Shipment,
    cards: list[RateCard],
    perf: dict[tuple[str, str], Performance],
    serviceability: dict[tuple[str, str], bool],
) -> Allocation:
    quotes: list[Quote] = []
    excluded: list[Quote] = []

    for card in cards:
        if card.zone != shipment.zone:
            continue
        # Absent from the serviceability file means not serviceable. Defaulting the
        # other way books shipments a carrier will hand back two days later.
        ok = serviceability.get((card.carrier, shipment.dest_pin), False)
        q = quote(shipment, card, perf.get((card.carrier, shipment.zone)), ok)
        (quotes if ok else excluded).append(q)

    quotes.sort(key=lambda q: (q.landed_cost, q.transit_p90 or 99))
    winner = quotes[0] if quotes else None
    naive = min(quotes, key=lambda q: (q.freight + q.cod_fee)) if quotes else None

    return Allocation(
        shipment=shipment,
        quotes=tuple(quotes),
        excluded=tuple(excluded),
        winner=winner,
        naive=naive,
    )


def explain(a: Allocation) -> str:
    """One sentence an operator can act on, or argue with."""
    if a.winner is None:
        return f"No serviceable carrier for {a.shipment.dest_pin}. Needs a manual booking."
    if not a.disagrees:
        return (
            f"{a.winner.carrier} on both freight and landed cost "
            f"({a.winner.landed_cost:.2f}). No disagreement to explain."
        )
    return (
        f"{a.winner.carrier} at {a.winner.landed_cost:.2f} landed beats "
        f"{a.naive.carrier} at {a.naive.landed_cost:.2f}, even though "
        f"{a.naive.carrier} quotes {a.naive.freight:.2f} freight against "
        f"{a.winner.freight:.2f}. The gap is risk: {a.naive.carrier} carries "
        f"{a.naive.risk_cost:.2f} of expected damage, NDR, RTO and SLA cost "
        f"against {a.winner.risk_cost:.2f}."
    )
