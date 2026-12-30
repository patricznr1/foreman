# ============================================================
#  FOREMAN — api/routers/production_runs.py
#  Zweck: CRUD für Produktionskontext (/api/v1/production_runs), §4.
#  Architektur-Einordnung: HTTP-Schicht (Schicht 2). Produktionskontext liegt
#         auf Linien-Ebene (Welt A).
#  Linien-Scope (§20.4): jede Route führt `ResourceScopeDep` — der Produktions-
#         kontext folgt der Sichtbarkeit seiner LINIE, nicht einer Maschine.
# ============================================================
from __future__ import annotations

from collections.abc import Sequence

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from foreman.api.deps import ResourceScopeDep, SessionDep, SubstrateClientDep
from foreman.db.models import ProductionRun
from foreman.ingestion.semantic import produktionslauf_payload, record_semantic_event
from foreman.schemas.resources import ProductionRunCreate, ProductionRunRead

router = APIRouter(prefix="/production_runs", tags=["production_runs"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ProductionRunRead)
async def create_production_run(
    body: ProductionRunCreate,
    session: SessionDep,
    scope: ResourceScopeDep,
    substrate: SubstrateClientDep,
) -> ProductionRun:
    await scope.require_line(body.line_id)
    data = body.model_dump()
    # started_at hat einen Server-Default — bei None weglassen, damit der greift.
    if data.get("started_at") is None:
        data.pop("started_at", None)
    obj = ProductionRun(**data)
    session.add(obj)
    await session.flush()  # Schlüssel und Server-Default vor der Spiegelung (§12.4)
    # Spiegelung ins Gedächtnis wie auf dem Adapter-Weg — Begründung im
    # Wartungs-Schreibweg (`maintenance_events.py`).
    await record_semantic_event(
        session,
        machine_id=None,  # Produktionskontext liegt auf Linien-Ebene
        event_type="production_run",
        payload=produktionslauf_payload(obj),
        substrate=substrate,
    )
    await session.refresh(obj)
    return obj


@router.get("", response_model=list[ProductionRunRead])
async def list_production_runs(
    session: SessionDep,
    scope: ResourceScopeDep,
    line_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Sequence[ProductionRun]:
    """Produktionsläufe im Linien-Ausschnitt des Anfragenden."""
    stmt = await scope.limit_to_lines(
        select(ProductionRun).order_by(ProductionRun.id), ProductionRun.line_id, line_id=line_id
    )
    result = await session.scalars(stmt.limit(limit).offset(offset))
    return result.all()


@router.get("/{run_id}", response_model=ProductionRunRead)
async def get_production_run(
    run_id: int, session: SessionDep, scope: ResourceScopeDep
) -> ProductionRun:
    """Ein Produktionslauf — 404 auch für eine Linie außerhalb des Ausschnitts."""
    obj = await session.get(ProductionRun, run_id)
    if obj is None or not await scope.can_see_line(obj.line_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Produktionslauf nicht gefunden"
        )
    return obj
