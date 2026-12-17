"""Data model and loading for carrier selection.

Four inputs, and the whole design rests on keeping them separate:

  rate card      what a carrier charges, by zone and weight slab
  serviceability which carriers can actually reach the destination pincode
  performance    what has historically happened on that lane, per carrier
  shipment       the box we are about to send

Serviceability is a hard filter and never a penalty. Performance is a prior and
never a fact. Confusing either of those produces an allocation engine that looks
sophisticated and picks badly.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass


def _num(v) -> float:
    s = str(v if v is not None else "").replace(",", "").strip()
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _int(v) -> int:
    return int(round(_num(v)))


def _str(v) -> str:
    return str(v if v is not None else "").strip()


def _bool(v) -> bool:
    return _str(v).lower() in ("1", "true", "yes", "y")


# Volumetric divisors differ by carrier, and that single number decides which carrier
# is cheapest for a light bulky box far more often than the per-kg rate does.
DEFAULT_DIVISOR = 5000


@dataclass(frozen=True)
class RateCard:
    carrier: str
    zone: str
    base_weight_kg: float     # what the base rate covers
    base_rate: float
    increment_kg: float       # slab size above the base
    increment_rate: float
    volumetric_divisor: int
    cod_fee_pct: float        # share of order value, 0-1
    cod_fee_min: float
    fuel_surcharge_pct: float  # applied to freight, 0-1

    def freight(self, chargeable_kg: float) -> float:
        """Base slab, then whole increments. Carriers round the slab up, never down,
        so 2.1 kg on a 0.5 kg increment is charged as the full third increment."""
        if chargeable_kg <= self.base_weight_kg:
            billable = self.base_rate
        else:
            extra = chargeable_kg - self.base_weight_kg
            steps = int(extra / self.increment_kg)
            if extra - (steps * self.increment_kg) > 1e-9:
                steps += 1
            billable = self.base_rate + steps * self.increment_rate
        return round(billable * (1 + self.fuel_surcharge_pct), 2)

    def cod_fee(self, order_value: float) -> float:
        if self.cod_fee_pct <= 0 and self.cod_fee_min <= 0:
            return 0.0
        return round(max(self.cod_fee_min, order_value * self.cod_fee_pct), 2)


@dataclass(frozen=True)
class Performance:
    """What has happened on this carrier and lane before.

    `shipments` is carried deliberately. A damage rate of 0% over 4 shipments is not
    evidence of a safe carrier, and scoring it as though it were is the most common
    way an allocation engine talks itself into a bad pick.
    """

    carrier: str
    zone: str
    shipments: int
    delivered_p50_days: float
    delivered_p90_days: float
    damage_rate: float        # 0-1
    ndr_rate: float           # 0-1, deliveries that failed and needed re-attempt
    rto_rate: float           # 0-1, shipments that came all the way back


@dataclass(frozen=True)
class Shipment:
    reference: str
    origin_pin: str
    dest_pin: str
    zone: str
    weight_kg: float
    length_cm: float
    breadth_cm: float
    height_cm: float
    order_value: float        # declared value, what a lost or damaged unit costs us
    payment_mode: str         # prepaid | cod
    promised_days: int        # 0 means no promise was made to the customer

    @property
    def is_cod(self) -> bool:
        return self.payment_mode.lower() == "cod"

    def chargeable_kg(self, divisor: int) -> float:
        vol = (self.length_cm * self.breadth_cm * self.height_cm) / divisor if divisor else 0.0
        return round(max(self.weight_kg, vol), 3)


def load_rate_cards(text: str) -> list[RateCard]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if not _str(r.get("carrier")):
            continue
        out.append(RateCard(
            carrier=_str(r.get("carrier")).lower(),
            zone=_str(r.get("zone")).lower(),
            base_weight_kg=_num(r.get("base_weight_kg")) or 0.5,
            base_rate=_num(r.get("base_rate")),
            increment_kg=_num(r.get("increment_kg")) or 0.5,
            increment_rate=_num(r.get("increment_rate")),
            volumetric_divisor=_int(r.get("volumetric_divisor")) or DEFAULT_DIVISOR,
            cod_fee_pct=_num(r.get("cod_fee_pct")),
            cod_fee_min=_num(r.get("cod_fee_min")),
            fuel_surcharge_pct=_num(r.get("fuel_surcharge_pct")),
        ))
    return out


def load_serviceability(text: str) -> dict[tuple[str, str], bool]:
    """(carrier, pincode) -> serviceable."""
    out: dict[tuple[str, str], bool] = {}
    for r in csv.DictReader(io.StringIO(text)):
        c, p = _str(r.get("carrier")).lower(), _str(r.get("pincode"))
        if c and p:
            out[(c, p)] = _bool(r.get("serviceable"))
    return out


def load_performance(text: str) -> dict[tuple[str, str], Performance]:
    out: dict[tuple[str, str], Performance] = {}
    for r in csv.DictReader(io.StringIO(text)):
        c, z = _str(r.get("carrier")).lower(), _str(r.get("zone")).lower()
        if not c or not z:
            continue
        out[(c, z)] = Performance(
            carrier=c, zone=z,
            shipments=_int(r.get("shipments")),
            delivered_p50_days=_num(r.get("delivered_p50_days")),
            delivered_p90_days=_num(r.get("delivered_p90_days")),
            damage_rate=_num(r.get("damage_rate")),
            ndr_rate=_num(r.get("ndr_rate")),
            rto_rate=_num(r.get("rto_rate")),
        )
    return out


def load_shipments(text: str) -> list[Shipment]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if not _str(r.get("reference")):
            continue
        out.append(Shipment(
            reference=_str(r.get("reference")),
            origin_pin=_str(r.get("origin_pin")),
            dest_pin=_str(r.get("dest_pin")),
            zone=_str(r.get("zone")).lower(),
            weight_kg=_num(r.get("weight_kg")),
            length_cm=_num(r.get("length_cm")),
            breadth_cm=_num(r.get("breadth_cm")),
            height_cm=_num(r.get("height_cm")),
            order_value=_num(r.get("order_value")),
            payment_mode=_str(r.get("payment_mode")).lower() or "prepaid",
            promised_days=_int(r.get("promised_days")),
        ))
    return out
