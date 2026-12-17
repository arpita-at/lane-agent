"""Rate-card arithmetic, volumetric weight, and the shrinkage that keeps a
four-shipment lane from looking like a perfect carrier."""
import pytest

from app.lanes import Performance, RateCard, Shipment
from app.score import BASELINE, PRIOR_SHIPMENTS, quote, shrink


def card(**kw) -> RateCard:
    base = dict(carrier="c1", zone="north", base_weight_kg=0.5, base_rate=60.0,
                increment_kg=0.5, increment_rate=35.0, volumetric_divisor=5000,
                cod_fee_pct=0.015, cod_fee_min=35.0, fuel_surcharge_pct=0.0)
    base.update(kw)
    return RateCard(**base)


def ship(**kw) -> Shipment:
    base = dict(reference="S1", origin_pin="560030", dest_pin="110001", zone="north",
                weight_kg=0.4, length_cm=10, breadth_cm=10, height_cm=10,
                order_value=1000.0, payment_mode="prepaid", promised_days=0)
    base.update(kw)
    return Shipment(**base)


def perf(**kw) -> Performance:
    base = dict(carrier="c1", zone="north", shipments=5000, delivered_p50_days=2.0,
                delivered_p90_days=3.0, damage_rate=0.01, ndr_rate=0.08, rto_rate=0.05)
    base.update(kw)
    return Performance(**base)


# --- rate card ---

def test_base_slab_covers_a_light_parcel():
    assert card().freight(0.4) == 60.0


def test_slabs_round_up_never_down():
    """2.1 kg on a 0.5 kg increment is four increments, not three and a bit."""
    assert card().freight(2.1) == pytest.approx(60.0 + 4 * 35.0)


def test_exact_slab_boundary_does_not_buy_an_extra_increment():
    assert card().freight(1.0) == pytest.approx(60.0 + 35.0)


def test_fuel_surcharge_applies_to_the_whole_freight():
    assert card(fuel_surcharge_pct=0.10).freight(0.5) == pytest.approx(66.0)


def test_cod_fee_takes_the_floor_on_small_orders():
    assert card().cod_fee(500) == 35.0


def test_cod_fee_takes_the_percentage_on_large_orders():
    assert card().cod_fee(10000) == 150.0


# --- volumetric ---

def test_a_light_bulky_box_is_charged_on_volume():
    s = ship(weight_kg=0.6, length_cm=45, breadth_cm=38, height_cm=30)
    assert s.chargeable_kg(5000) == pytest.approx(10.26)


def test_the_divisor_decides_who_is_cheapest_for_a_bulky_box():
    """Same box, two carriers. The per-kg rate is not what separates them."""
    s = ship(weight_kg=0.6, length_cm=45, breadth_cm=38, height_cm=30)
    assert s.chargeable_kg(4000) > s.chargeable_kg(6000)


def test_a_dense_parcel_is_charged_on_actual_weight():
    assert ship(weight_kg=3.0, length_cm=10, breadth_cm=10, height_cm=10).chargeable_kg(5000) == 3.0


# --- shrinkage, the important one ---

def test_no_history_falls_all_the_way_back_to_baseline():
    assert shrink(0.0, 0, BASELINE["damage_rate"]) == BASELINE["damage_rate"]


def test_four_shipments_with_zero_damage_is_not_a_zero_damage_carrier():
    got = shrink(0.0, 4, BASELINE["damage_rate"])
    assert got > BASELINE["damage_rate"] * 0.9


def test_a_large_sample_is_trusted_almost_entirely():
    got = shrink(0.030, 20_000, BASELINE["damage_rate"])
    assert got == pytest.approx(0.030, abs=0.0005)


def test_the_prior_carries_exactly_half_the_weight_at_prior_shipments():
    got = shrink(0.040, PRIOR_SHIPMENTS, 0.010)
    assert got == pytest.approx(0.025, abs=1e-6)


def test_shrinkage_pulls_a_bad_small_sample_up_as_well_as_a_good_one_down():
    assert shrink(0.50, 5, 0.012) < 0.10


# --- expected cost ---

def test_damage_is_priced_against_the_order_value_not_the_freight():
    q = quote(ship(order_value=10_000), card(), perf(damage_rate=0.01), True)
    assert q.expected_damage > q.freight


def test_cod_raises_rto_and_ndr_risk():
    prepaid = quote(ship(payment_mode="prepaid"), card(), perf(), True)
    cod = quote(ship(payment_mode="cod"), card(), perf(), True)
    assert cod.expected_rto > prepaid.expected_rto
    assert cod.expected_ndr > prepaid.expected_ndr


def test_no_promise_means_no_sla_penalty():
    assert quote(ship(promised_days=0), card(), perf(delivered_p90_days=14), True).expected_sla == 0.0


def test_a_promise_the_p90_cannot_meet_is_penalised():
    q = quote(ship(promised_days=2), card(), perf(delivered_p90_days=7), True)
    assert q.expected_sla > 0


def test_a_promise_the_p90_meets_comfortably_is_not_penalised():
    assert quote(ship(promised_days=7), card(), perf(delivered_p90_days=3), True).expected_sla == 0.0


def test_an_unserviceable_quote_says_so_in_its_reasons():
    q = quote(ship(), card(), perf(), False)
    assert not q.serviceable
    assert any("not serviceable" in r for r in q.reasons)


def test_confidence_follows_the_sample_size():
    assert quote(ship(), card(), perf(shipments=20), True).confidence == "low"
    assert quote(ship(), card(), perf(shipments=400), True).confidence == "medium"
    assert quote(ship(), card(), perf(shipments=5000), True).confidence == "high"
