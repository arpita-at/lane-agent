from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

RATES = (
    "carrier,zone,base_weight_kg,base_rate,increment_kg,increment_rate,volumetric_divisor,"
    "cod_fee_pct,cod_fee_min,fuel_surcharge_pct\n"
    "delhivery,metro,0.5,44,0.5,27,5000,0.015,35,0.10\n"
)
SHIPS = (
    "reference,origin_pin,dest_pin,zone,weight_kg,length_cm,breadth_cm,height_cm,"
    "order_value,payment_mode,promised_days\n"
    "S1,560030,560030,metro,0.4,10,10,10,999,prepaid,0\n"
)
SERV = "carrier,pincode,serviceable\ndelhivery,560030,yes\n"


def test_health():
    assert client.get("/health").json() == {"ok": True}


def test_index_renders():
    assert "lane-agent" in client.get("/").text


def test_sample_prices_the_batch():
    d = client.get("/api/sample").json()
    assert d["totals"]["shipments"] == 8
    assert d["totals"]["unserviceable"] == 1


def test_allocate_requires_both_mandatory_files():
    assert client.post("/api/allocate", files={}).status_code == 422


def test_allocate_without_serviceability_returns_no_winner():
    """The safe default. Nothing is serviceable until the file says it is."""
    r = client.post("/api/allocate", files={
        "shipments": ("s.csv", SHIPS, "text/csv"),
        "rate_cards": ("r.csv", RATES, "text/csv"),
    })
    assert r.status_code == 200
    assert r.json()["totals"]["priced"] == 0


def test_allocate_with_serviceability_prices_the_shipment():
    r = client.post("/api/allocate", files={
        "shipments": ("s.csv", SHIPS, "text/csv"),
        "rate_cards": ("r.csv", RATES, "text/csv"),
        "serviceability": ("v.csv", SERV, "text/csv"),
    })
    d = r.json()
    assert d["totals"]["priced"] == 1
    assert d["shipments"][0]["recommended"] == "delhivery"
    # No performance file, so the risk is the baseline prior and the reason says so.
    assert any("baseline risk" in x for x in d["shipments"][0]["options"][0]["reasons"])


def test_too_many_shipments_is_refused():
    """Byte caps do not bound this endpoint; the row product does."""
    from app.main import MAX_SHIPMENTS
    head = SHIPS.split("\n")[0] + "\n"
    rows = "".join(
        f"S{i},560030,560030,metro,0.4,10,10,10,999,prepaid,0\n"
        for i in range(MAX_SHIPMENTS + 1)
    )
    r = client.post("/api/allocate", files={
        "shipments": ("s.csv", head + rows, "text/csv"),
        "rate_cards": ("r.csv", RATES, "text/csv"),
    })
    assert r.status_code == 413
