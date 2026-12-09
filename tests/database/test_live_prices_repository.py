from datetime import datetime, timedelta, timezone

from quantforge.database.repositories.prices import LivePriceRepository

T0 = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)


def row(key="NSE_EQ|A", ltp=100.0, at=T0, **kw):
    base = dict(instrument_key=key, symbol="A", ltp=ltp, prev_close=99.0, traded_at=at, updated_at=at)
    base.update(kw)
    return base


def test_a_new_price_is_stored_and_a_newer_one_replaces_it(session):
    repo = LivePriceRepository(session)
    assert repo.upsert_many([row()]) == 1
    repo.upsert_many([row(ltp=105.5, at=T0 + timedelta(seconds=1))])
    stored = repo.get("NSE_EQ|A")
    assert stored.ltp == 105.5 and len(repo.all()) == 1


def test_an_older_tick_arriving_late_does_not_overwrite_a_newer_one(session):
    repo = LivePriceRepository(session)
    repo.upsert_many([row(ltp=110.0, at=T0 + timedelta(seconds=5))])
    repo.upsert_many([row(ltp=90.0, at=T0)])
    assert repo.get("NSE_EQ|A").ltp == 110.0


def test_several_instruments_in_one_write_and_an_empty_write(session):
    repo = LivePriceRepository(session)
    assert repo.upsert_many([]) == 0
    repo.upsert_many([row("NSE_EQ|B", symbol="B"), row("NSE_EQ|A")])
    assert [r.symbol for r in repo.all()] == ["A", "B"]
    assert repo.newest_update() == T0
