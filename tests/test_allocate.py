"""Allocation: the hard serviceability filter, and landed cost beating the rate card."""
from pathlib import Path

import pytest

from app.allocate import allocate, explain
from app.lanes import (load_performance, load_rate_cards, load_serviceability,
                       load_shipments)
from app.pipeline import run

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture
def fixtures():
    return (
        load_shipments((SAMPLES / "shipments.csv").read_text()),
        load_rate_cards((SAMPLES / "rate_cards.csv").read_text()),
        load_performance((SAMPLES / "performance.csv").read_text()),
        load_serviceability((SAMPLES / "serviceability.csv").read_text()),
    )


@pytest.fixture
def report(fixtures):
    s, c, p, v = fixtures
    return run(s, c, p, v)


def test_unserviceable_carriers_are_excluded_not_penalised(fixtures):
    """A carrier that cannot reach the pincode must never appear in the ranking,
    however cheap it is. Penalising it instead of excluding it eventually books a
    shipment the carrier hands straight back."""
    shipments, cards, perf, sv = fixtures
    a = allocate(next(s for s in shipments if s.reference == "SHP-1005"), cards, perf, sv)
    assert {q.carrier for q in a.quotes} == {"bluedart", "delhivery"}
    assert {q.carrier for q in a.excluded} == {"xpressbees", "ekart"}


def test_a_pincode_nobody_serves_returns_no_winner(fixtures):
    shipments, cards, perf, sv = fixtures
    a = allocate(next(s for s in shipments if s.reference == "SHP-1007"), cards, perf, sv)
    assert a.winner is None
    assert "manual booking" in explain(a)


def test_a_carrier_absent_from_the_file_is_treated_as_unserviceable(fixtures):
    """Defaulting the other way is how an allocation engine books into a black hole."""
    shipments, cards, perf, _ = fixtures
    a = allocate(shipments[0], cards, perf, {})
    assert a.winner is None


def test_landed_cost_disagrees_with_the_rate_card_often_enough_to_matter(report):
    assert report["totals"]["disagreement_rate"] > 0.3


def test_the_recommendation_never_costs_more_than_cheapest_freight(report):
    assert report["totals"]["saving"] >= 0


def test_every_disagreement_carries_an_explanation(report):
    for s in report["shipments"]:
        if s["disagrees"]:
            assert "The gap is risk" in s["why"]


def test_cod_and_prepaid_of_the_same_parcel_are_priced_differently(report):
    by_ref = {s["reference"]: s for s in report["shipments"]}
    assert by_ref["SHP-1002"]["landed_cost"] > by_ref["SHP-1001"]["landed_cost"]


def test_low_confidence_picks_are_counted_and_not_hidden(report):
    """The engine still prefers thin-history carriers sometimes. Shrinkage reduces
    that pull but does not remove it, so the count is reported for a human."""
    assert report["totals"]["low_confidence_picks"] > 0


def test_risk_is_a_real_share_of_landed_cost(report):
    t = report["totals"]
    assert t["risk_component"] > 0
    assert t["risk_component"] < t["landed_cost_recommended"]


def test_options_are_ordered_cheapest_landed_first(report):
    for s in report["shipments"]:
        costs = [o["landed_cost"] for o in s["options"]]
        assert costs == sorted(costs)


def test_empty_batch_is_a_valid_empty_report(fixtures):
    _, cards, perf, sv = fixtures
    r = run([], cards, perf, sv)
    assert r["totals"]["priced"] == 0
    assert r["shipments"] == []
