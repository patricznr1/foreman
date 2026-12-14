# ============================================================
#  FOREMAN — tests/integration/test_reads_latest_values_windows.py
#  Zweck: Die gestufte Suche des jüngsten Werts je Datenpunkt. Das erste Fenster
#         trägt den Normalfall; ein Datenpunkt, dessen letzter Wert älter ist als
#         alle Fenster, muss trotzdem seinen ehrlichen Stand behalten (kein Verlust
#         durch die Zeitgrenze), und ein frischer Datenpunkt darf den alten nicht
#         verdecken. Dazu der Stream-Stempel bei nur sehr alter Historie.
# ============================================================
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from foreman.db.models import DataPoint, Machine, Reading
from foreman.ingestion.service import copy_readings
from foreman.reads.queries import LATEST_VALUE_WINDOWS, latest_values_for_data_points
from foreman.reads.stream import build_stream_status

pytestmark = pytest.mark.integration

_NOW = datetime.now(UTC).replace(second=0, microsecond=0)
# Älter als das weiteste Fenster — nur die unbegrenzte letzte Stufe findet ihn.
_BEYOND_ALL_WINDOWS = max(LATEST_VALUE_WINDOWS) + timedelta(days=2)
# Zwischen dem ersten und dem weitesten Fenster — die mittlere Stufe findet ihn.
_BETWEEN_WINDOWS = min(LATEST_VALUE_WINDOWS) + timedelta(days=1)


async def _analog_point(
    session: AsyncSession, *, name: str, source: str | None = None
) -> DataPoint:
    machine = Machine(label=f"M-{name}")
    session.add(machine)
    await session.flush()
    data_point = DataPoint(machine_id=machine.id, name=name, kind="analog", unit="A", source=source)
    session.add(data_point)
    await session.flush()
    return data_point


async def test_stale_data_point_keeps_value_beyond_all_windows(db_session: AsyncSession) -> None:
    dp = await _analog_point(db_session, name="stale")
    stale_at = _NOW - _BEYOND_ALL_WINDOWS
    await copy_readings(db_session, [(stale_at, dp.id, 7.5, None)])
    await db_session.commit()

    latest = await latest_values_for_data_points(db_session, [dp.id], now=_NOW)

    assert latest[dp.id].value == 7.5
    assert latest[dp.id].at == stale_at


async def test_mixed_fresh_middle_and_stale_points_all_resolved(db_session: AsyncSession) -> None:
    # Jede Stufe sucht nur die noch fehlenden Datenpunkte — der frische darf den
    # mittleren und den alten nicht verdecken, und keiner bekommt einen fremden Wert.
    fresh = await _analog_point(db_session, name="fresh")
    middle = await _analog_point(db_session, name="middle")
    stale = await _analog_point(db_session, name="stale2")
    middle_at = _NOW - _BETWEEN_WINDOWS
    stale_at = _NOW - _BEYOND_ALL_WINDOWS
    await copy_readings(db_session, [(_NOW, fresh.id, 1.0, None)])
    await copy_readings(db_session, [(middle_at, middle.id, 2.0, None)])
    await copy_readings(db_session, [(stale_at, stale.id, 3.0, None)])
    await db_session.commit()

    latest = await latest_values_for_data_points(
        db_session, [fresh.id, middle.id, stale.id], now=_NOW
    )

    assert (latest[fresh.id].value, latest[fresh.id].at) == (1.0, _NOW)
    assert (latest[middle.id].value, latest[middle.id].at) == (2.0, middle_at)
    assert (latest[stale.id].value, latest[stale.id].at) == (3.0, stale_at)


async def test_window_prefers_newest_bucket_over_older_history(db_session: AsyncSession) -> None:
    # Alte Historie UND ein frischer Wert: das erste Fenster liefert den frischen,
    # die alte Historie darf ihn nicht ersetzen.
    dp = await _analog_point(db_session, name="history")
    await copy_readings(db_session, [(_NOW - _BEYOND_ALL_WINDOWS, dp.id, 99.0, None)])
    await copy_readings(db_session, [(_NOW, dp.id, 4.2, None)])
    await db_session.commit()

    latest = await latest_values_for_data_points(db_session, [dp.id], now=_NOW)

    assert (latest[dp.id].value, latest[dp.id].at) == (4.2, _NOW)


async def test_data_point_without_readings_stays_absent_after_all_stages(
    db_session: AsyncSession,
) -> None:
    silent = await _analog_point(db_session, name="silent2")
    loud = await _analog_point(db_session, name="loud")
    await copy_readings(db_session, [(_NOW, loud.id, 5.0, None)])
    await db_session.commit()

    latest = await latest_values_for_data_points(db_session, [silent.id, loud.id], now=_NOW)

    assert silent.id not in latest
    assert latest[loud.id].value == 5.0


async def test_stream_stamp_found_when_only_very_old_history(db_session: AsyncSession) -> None:
    # Gestoppter Eingang mit Historie weit zurück: der Stand bleibt sichtbar.
    dp = await _analog_point(db_session, name="sim-old", source="simulation")
    old_at = _NOW - timedelta(days=60)
    db_session.add(Reading(data_point_id=dp.id, time=old_at, value=1.0))
    db_session.add(Reading(data_point_id=dp.id, time=old_at - timedelta(days=1), value=1.0))
    await db_session.commit()

    status = await build_stream_status(db_session, now=_NOW)

    assert status.active is False
    assert status.last_reading_at == old_at


def _capture_cagg_queries(session: AsyncSession) -> list[tuple[str, str]]:
    """Schneidet jede Abfrage auf readings_1m mit (SQL + Parameter) über den Engine-Hook."""
    captured: list[tuple[str, str]] = []

    def _listener(
        _conn: object, _cursor: object, statement: str, parameters: object, *_: object
    ) -> None:
        if "readings_1m" in statement:
            captured.append((statement, repr(parameters)))

    assert session.bind is not None
    event.listen(session.bind.sync_engine, "before_cursor_execute", _listener)
    return captured


async def test_ticking_input_issues_one_bounded_query(db_session: AsyncSession) -> None:
    # Der Zweck der Stufen: bei frischem Eingang GENAU eine Abfrage, und die mit
    # Untergrenze — nie die unbegrenzte Vollsuche über die ganze Sicht.
    dp = await _analog_point(db_session, name="ticking")
    await copy_readings(db_session, [(_NOW, dp.id, 1.0, None)])
    await db_session.commit()
    captured = _capture_cagg_queries(db_session)

    await latest_values_for_data_points(db_session, [dp.id], now=_NOW)

    assert len(captured) == 1
    assert "bucket >=" in captured[0][0]


async def test_later_stages_query_only_missing_points(db_session: AsyncSession) -> None:
    # Stufe 2 und 3 fragen nur nach den Datenpunkten, die bis dahin fehlen.
    fresh = await _analog_point(db_session, name="fresh-stage")
    stale = await _analog_point(db_session, name="stale-stage")
    await copy_readings(db_session, [(_NOW, fresh.id, 1.0, None)])
    await copy_readings(db_session, [(_NOW - _BEYOND_ALL_WINDOWS, stale.id, 2.0, None)])
    await db_session.commit()
    captured = _capture_cagg_queries(db_session)

    await latest_values_for_data_points(db_session, [fresh.id, stale.id], now=_NOW)

    assert len(captured) == len(LATEST_VALUE_WINDOWS) + 1
    assert "bucket >=" not in captured[-1][0]
    for _statement, parameters in captured[1:]:
        assert f"[{stale.id}]" in parameters
