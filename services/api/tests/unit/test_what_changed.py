"""What the audit log says of new settings: only what is different, by the name of each field."""

from datetime import UTC, datetime

from gudmeal_api.domain.logistics import default_network
from gudmeal_api.domain.models import ParcelSize, Voucher
from gudmeal_api.domain.pricing import PricingConfig
from gudmeal_api.ledger.audit import what_changed


def test_only_what_is_different():
    cfg = PricingConfig()
    assert what_changed(cfg, cfg.model_copy(update={"version": 9})) == []
    parcel = cfg.parcel.model_copy(update={"min_kobo": cfg.parcel.min_kobo + 100})
    assert what_changed(cfg, cfg.model_copy(update={"parcel": parcel, "vat_bps": 0})) == [
        {"field": "vat_bps", "before": 750, "after": 0},
        {"field": "parcel.min_kobo", "before": cfg.parcel.min_kobo, "after": cfg.parcel.min_kobo + 100},
    ]


def test_one_of_a_list_is_known_by_its_id():
    net = default_network()
    hub, *others = net.hubs
    moved = hub.model_copy(update={"address": "1 New Road"})
    changed = what_changed(net, net.model_copy(update={"hubs": [*others, moved]}))
    assert changed == [{"field": f"hubs.{hub.id}.address", "before": hub.address, "after": "1 New Road"}]
    [gone] = what_changed(net, net.model_copy(update={"hubs": others}))
    assert (gone["field"], gone["before"]["name"], gone["after"]) == (f"hubs.{hub.id}", hub.name, None)
    sizes = {**net.max_kg_by_size, ParcelSize.SMALL: 3.0}
    assert what_changed(net, net.model_copy(update={"max_kg_by_size": sizes})) == [
        {"field": "max_kg_by_size.small", "before": 5.0, "after": 3.0}
    ]


def test_a_time_that_was_not_there():
    before = Voucher(code="RAIN", kind="fixed", value=100)
    ends = datetime(2027, 1, 1, tzinfo=UTC)
    assert what_changed(before, before.model_copy(update={"ends_at": ends})) == [
        {"field": "ends_at", "before": None, "after": "2027-01-01T00:00:00Z"}
    ]
