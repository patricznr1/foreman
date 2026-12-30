# ============================================================
#  FOREMAN — schemas/resources.py
#  Zweck: Pydantic-v2 In-(Create) und Out-(Read)-Schemas je CRUD-Ressource.
#  Architektur-Einordnung: API-Vertrag (Schicht 2). Spiegelt das Schema aus
#         GROUND_TRUTH §5; geschlossene Wertebereiche als Literal validiert.
#  Datenschutz: Personen-Felder (`author`/`acknowledged_by`/`performed_by`)
#         nehmen im Input eine user_id an und werden im Schreibpfad zu HMAC-Token;
#         der Output liefert ausschließlich das Token (nie Klartext).
# ============================================================
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Geschlossene Wertebereiche (GROUND_TRUTH §5, ohne „…"-Erweiterung).
DataPointKind = Literal["analog", "digital", "setpoint", "counter"]
# `simulation`: synthetische Datenpunkte des Simulations-Adapters (F3). Bewusst
# als eigener Wert geführt, damit Sim-Daten nie als reales Protokoll getarnt
# werden (GROUND_TRUTH §5). Kein DB-CHECK-Constraint vorhanden → keine Migration.
DataPointSource = Literal["opcua", "modbus", "mqtt", "s7", "simulation"]
AlarmSeverity = Literal["info", "warning", "alarm", "critical", "emergency"]

# Längengrenze des Schichtnotiz-Freitextes. Eine reale Notiz liegt weit darunter;
# die Grenze hält den Volltext-Index (`text_tsv`, GENERATED) und den Embedding-Pfad
# von unbegrenzten Eingaben frei — und damit die Archiv-Trefferliste davor, von
# einem einzelnen vollgestopften Datensatz belegt zu werden (§15). Liegt zugleich
# weit unter der harten `tsvector`-Grenze von 1 MB.
WORKER_NOTE_TEXT_MAX = 4000


class _ReadBase(BaseModel):
    """Basis aller Out-Schemas: liest direkt aus ORM-Objekten (from_attributes)."""

    model_config = ConfigDict(from_attributes=True)


# --- lines ---
class LineCreate(BaseModel):
    label: str = Field(min_length=1, max_length=255)
    location: str | None = Field(default=None, max_length=255)


class LineRead(_ReadBase):
    id: int
    label: str
    location: str | None
    created_at: datetime


# --- machines ---
class MachineCreate(BaseModel):
    label: str = Field(min_length=1, max_length=255)
    line_id: int | None = None
    external_id: str | None = Field(default=None, max_length=255)
    machine_class: str | None = Field(default=None, max_length=128)
    manufacturer: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=255)


class MachineRead(_ReadBase):
    id: int
    line_id: int | None
    external_id: str | None
    label: str
    machine_class: str | None
    manufacturer: str | None
    location: str | None
    created_at: datetime


# --- components ---
class ComponentCreate(BaseModel):
    machine_id: int
    label: str = Field(min_length=1, max_length=255)
    component_type: str | None = Field(default=None, max_length=64)


class ComponentRead(_ReadBase):
    id: int
    machine_id: int
    label: str
    component_type: str | None
    created_at: datetime


# --- data_points ---
class DataPointCreate(BaseModel):
    machine_id: int
    name: str = Field(min_length=1, max_length=255)
    kind: DataPointKind
    component_id: int | None = None
    measurement_type: str | None = Field(default=None, max_length=32)
    unit: str | None = Field(default=None, max_length=32)
    source: DataPointSource | None = None
    address: str | None = Field(default=None, max_length=255)
    normal_min: float | None = None
    normal_max: float | None = None


class DataPointRead(_ReadBase):
    id: int
    machine_id: int
    component_id: int | None
    name: str
    kind: str
    measurement_type: str | None
    unit: str | None
    source: str | None
    address: str | None
    normal_min: float | None
    normal_max: float | None
    created_at: datetime


# --- alarms ---
class AlarmCreate(BaseModel):
    machine_id: int
    severity: AlarmSeverity
    category: str = Field(min_length=1, max_length=32)
    component_id: int | None = None
    data_point_id: int | None = None
    code: str | None = Field(default=None, max_length=64)
    message: str | None = None
    raised_at: datetime | None = None
    cleared_at: datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def _quittierung_entsteht_nicht_beim_anlegen(cls, data: object) -> object:
        """Weist eine mitgeschickte Quittierung ab (422), statt sie zu übernehmen.

        Quittieren heißt „ein Mensch hat das behandelt" (§8). Das prüft die
        Quittier-Route: Rolle, Identität aus dem Token, Prüfeintrag in derselben
        Transaktion. Über das Anlegen ließe sich alles drei umgehen.

        Abgewiesen statt still verworfen, wie `author` bei der Schichtnotiz. Ein
        ausdrückliches `null` behauptet keine Quittierung und bleibt erlaubt.
        """
        if isinstance(data, dict) and any(
            data.get(feld) is not None for feld in ("acknowledged_at", "acknowledged_by")
        ):
            raise ValueError(
                "`acknowledged_at` und `acknowledged_by` entstehen erst beim Quittieren "
                "und dürfen beim Anlegen nicht mitgesendet werden"
            )
        return data


class AlarmRead(_ReadBase):
    id: int
    machine_id: int
    component_id: int | None
    data_point_id: int | None
    code: str | None
    message: str | None
    severity: str
    category: str
    raised_at: datetime
    cleared_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by: str | None  # HMAC-Token, nie Klartext
    created_at: datetime


# --- production_runs ---
class ProductionRunCreate(BaseModel):
    line_id: int
    product_code: str = Field(min_length=1, max_length=128)
    order_id: str | None = Field(default=None, max_length=128)
    batch: str | None = Field(default=None, max_length=128)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class ProductionRunRead(_ReadBase):
    id: int
    line_id: int
    product_code: str
    order_id: str | None
    batch: str | None
    started_at: datetime
    ended_at: datetime | None
    created_at: datetime


# --- maintenance_events ---
class MaintenanceEventCreate(BaseModel):
    machine_id: int
    type: str = Field(min_length=1, max_length=64)
    component_id: int | None = None
    performed_at: datetime | None = None
    description: str | None = None
    # Input: user_id der ausführenden Person → wird zu HMAC-Token tokenisiert.
    # Leer/weggelassen = der eingeloggte Nutzer (Regelfall). Ein ABWEICHENDER Wert
    # ist der Nachtrag für eine dritte Person und nur `shift_lead`/`technician`/
    # `manager` erlaubt — ein `worker` bekommt 403 (§8 Nachweisfeld, §19).
    performed_by: str | None = Field(default=None, max_length=128)


class MaintenanceEventRead(_ReadBase):
    id: int
    machine_id: int
    component_id: int | None
    type: str
    performed_at: datetime
    description: str | None
    performed_by: str | None  # HMAC-Token, nie Klartext
    created_at: datetime


# --- worker_notes ---
class WorkerNoteCreate(BaseModel):
    text: str = Field(min_length=1, max_length=WORKER_NOTE_TEXT_MAX)
    machine_id: int | None = None
    shift: str | None = Field(default=None, max_length=16)
    # Die Werker-Kategorie (routine | auffaellig | kritisch, ordinal nach
    # Dringlichkeit). Das Frontend erfasst sie mehrkanalig und sendet sie seit
    # jeher mit; bis hierher nahm das Schema sie nicht an, und unbekannte Felder
    # verfallen still — die Spalte blieb dadurch leer, obwohl in der Halle
    # klassifiziert wurde.
    #
    # FREIER STRING MIT LÄNGENGRENZE, kein Enum — dieselbe Bauform wie `shift`,
    # das denselben Fall löst (drei Werte, im Frontend definiert). Der Grund ist
    # derselbe: Die Kategorien gehören der Halle, nicht dem Schema. Eine vierte
    # käme sonst erst mit einem Backend-Rollout an, und genau diese Kopplung
    # sollte der Anschlusspunkt vermeiden. Die Grenze ist die Spaltenbreite.
    classification: str | None = Field(default=None, max_length=32)
    # Zeitpunkt der SCHICHT, nicht des Eintragens. Weggelassen = jetzt, der
    # Regelfall aus der Halle. Ein gesetzter Wert ist der Nachtrag: eine Notiz,
    # die auf Papier stand oder aus einem Altbestand kommt.
    #
    # WARUM ES DAS FELD BRAUCHT (27.08.2026): Der Adapter-Weg setzt die
    # historische Zeit seit jeher von Hand (`ingestion/service.py`, "created_at
    # sonst server-default now()"), die HTTP-Schicht konnte es nicht. Wer eine
    # Notiz für die gestrige Schicht einträgt, bekam den Eintragungszeitpunkt.
    # Das Archiv ordnet Notiz-Treffer nach `created_at` — die Reihenfolge eines
    # Vorgangs bricht damit STILL, ohne Fehler und ohne Meldung.
    #
    # Keine Migration: Die Spalte gibt es (`TimestampMixin`); ein am Objekt
    # gesetzter Wert schlägt den Server-Default.
    occurred_at: datetime | None = None

    @field_validator("occurred_at")
    @classmethod
    def _zeitzone_verlangt(cls, wert: datetime | None) -> datetime | None:
        """Eine naive Zeitangabe wird abgelehnt statt gedeutet.

        Die Anlage rechnet in Ortszeit mit Offset, und `shift` benennt eine
        Ortszeit-Schicht. Eine naive Frühschicht-Notiz als UTC gelesen liegt im
        Sommer zwei Stunden daneben — sie passt dann nicht mehr zu ihrem eigenen
        `shift`-Feld, und das fällt niemandem auf. Lieber eine abgewiesene
        Eingabe als eine stillschweigend verschobene.
        """
        if wert is not None and wert.tzinfo is None:
            raise ValueError("`occurred_at` braucht eine Zeitzone, z. B. 2026-02-09T07:15:00+01:00")
        return wert

    @model_validator(mode="before")
    @classmethod
    def _author_is_server_side(cls, data: object) -> object:
        """Weist ein client-seitiges `author` ab (422), statt es still zu verwerfen.

        Der Verfasser kommt aus dem Token (§19). Ein 201 mit ignoriertem Feld würde
        dem Client eine Wirkung vorspiegeln, die die Eingabe nicht hatte.

        Bewusst ein gezieltes Verbot statt `extra="forbid"`: die übrigen unbekannten
        Felder verhalten sich unverändert (Pydantic-Default `ignore`). Ein Frontend
        darf ein Feld senden, bevor das Backend es annimmt — so ist `classification`
        angeschlossen worden, ohne dass beide Seiten zugleich ausgerollt werden
        mussten (§21.16). `author` ist die Ausnahme, weil ein stilles Verwerfen dort
        die Zuschreibung falsch aussehen liesse, nicht bloss unvollständig.
        """
        if isinstance(data, dict) and "author" in data:
            raise ValueError(
                "`author` wird serverseitig aus dem Token gesetzt und darf nicht mitgesendet werden"
            )
        return data


class WorkerNoteRead(_ReadBase):
    id: int
    machine_id: int | None
    shift: str | None
    text: str  # bereits NER-maskiert (Personennamen → [PERSON])
    classification: str | None
    author: str | None  # HMAC-Token, nie Klartext
    created_at: datetime
    # `embedding` wird bewusst NICHT ausgegeben (großer Vektor, in F2 ungenutzt).
