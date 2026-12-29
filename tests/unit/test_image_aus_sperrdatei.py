"""Bindet den Bau des Backend-Abbilds an die Sperrdatei `uv.lock`.

Ein `uv pip install .` im Dockerfile sieht wie eine gewöhnliche Installation aus,
liest aber `uv.lock` nicht: Der Paketindex entscheidet am Tag des Baus, welche
Stände im Betrieb laufen. Die Prüfpipeline testet und
auditiert dagegen die Stände aus der Sperrdatei. Diese Prüfung liest die
ausführbaren Anweisungen des Dockerfiles, nicht seine Kommentare.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import pytest

_WURZEL = Path(__file__).resolve().parents[2]

# `pip install`, `uv pip sync`, `uv add`, `uv tool install`, auch mit Schaltern
# dazwischen: alles, was an der Sperrdatei vorbei Pakete ins Abbild legt. `[^;&|]`
# hält den Treffer im selben Teilbefehl.
_AN_DER_SPERRDATEI_VORBEI = re.compile(
    r"\bpip3?\b[^;&|]*?\s(install|sync)\b|\buv\b[^;&|]*?\s(add|tool\s+install)\b"
)

# Ein Bau, an dem nichts auszusetzen ist. Die Gegenfälle unten hängen nur ihren
# einen Verstoß an — sonst fielen sie schon wegen eines fehlenden `uv sync` auf.
_SAUBERER_BAU = "COPY pyproject.toml uv.lock ./\nRUN uv sync --locked --no-dev\n"


def _anweisungen(dockerfile: str) -> list[str]:
    """Die Anweisungen eines Dockerfiles: ohne Kommentare, Fortsetzungen verbunden."""
    ohne_kommentare = "\n".join(
        zeile for zeile in dockerfile.splitlines() if not zeile.lstrip().startswith("#")
    )
    verbunden = re.sub(r"\\[ \t]*\n", " ", ohne_kommentare)
    return [zeile.strip() for zeile in verbunden.splitlines() if zeile.strip()]


def _verstoesse(dockerfile: str) -> list[str]:
    """Nennt, woran der Bau die Sperrdatei verfehlt. Leer heisst: in Ordnung."""
    anweisungen = _anweisungen(dockerfile)
    befunde: list[str] = []

    syncs = [i for i, a in enumerate(anweisungen) if a.startswith("RUN") and "uv sync" in a]
    if not syncs:
        befunde.append("kein `uv sync`")
    for i in syncs:
        if "--locked" not in anweisungen[i].split():
            befunde.append("`uv sync` ohne --locked")
        if not any(a.startswith("COPY") and "uv.lock" in a.split() for a in anweisungen[:i]):
            befunde.append("uv.lock wird nicht vor `uv sync` kopiert")

    befunde.extend(
        f"Installation an der Sperrdatei vorbei: {a}"
        for a in anweisungen
        if a.startswith("RUN") and _AN_DER_SPERRDATEI_VORBEI.search(a)
    )
    return befunde


def _lies(name: str) -> str:
    pfad = _WURZEL / name
    assert pfad.exists(), (
        f"❌ {name} nicht gefunden — zieht es um, gehört diese Prüfung nachgeführt."
    )
    return pfad.read_text(encoding="utf-8")


def test_backend_abbild_installiert_aus_der_sperrdatei() -> None:
    assert _verstoesse(_lies("Dockerfile")) == []


def test_uv_installiert_in_die_python_installation_des_basisbilds() -> None:
    """Ohne das Ziel landeten die Pakete in einer .venv, die `uvicorn` nicht findet."""
    umgebung = [a for a in _anweisungen(_lies("Dockerfile")) if a.startswith("ENV")]

    assert any("UV_PROJECT_ENVIRONMENT=/usr/local" in a.split() for a in umgebung)


def test_dockerignore_haelt_die_sperrdatei_nicht_aus_dem_bau() -> None:
    muster = [
        zeile.strip()
        for zeile in _lies(".dockerignore").splitlines()
        if zeile.strip() and not zeile.lstrip().startswith(("#", "!"))
    ]

    assert [m for m in muster if fnmatch.fnmatch("uv.lock", m)] == []


def test_pip_des_basisbilds_bleibt_nicht_im_abbild() -> None:
    """`spacy download` braucht pip nur beim Bau, im Betrieb installiert niemand."""
    anweisungen = _anweisungen(_lies("Dockerfile"))
    letzter_bedarf = max(i for i, a in enumerate(anweisungen) if "spacy download" in a)

    assert any("pip uninstall" in a for a in anweisungen[letzter_bedarf:])


@pytest.mark.parametrize(
    "dockerfile",
    [
        pytest.param(
            "COPY pyproject.toml README.md ./\nRUN uv pip install --system --no-cache .\n",
            id="uv-pip-install",
        ),
        pytest.param(
            "COPY pyproject.toml uv.lock ./\nRUN uv sync --no-dev\n",
            id="sync-ohne-locked",
        ),
        pytest.param("RUN uv sync --locked\nCOPY uv.lock ./\n", id="sperrdatei-zu-spaet"),
        pytest.param(
            _SAUBERER_BAU + "RUN apt-get update \\\n    && pip install x\n",
            id="pip-in-fortsetzungszeile",
        ),
        pytest.param(_SAUBERER_BAU + "RUN pip --no-cache-dir install x\n", id="pip-mit-schalter"),
        pytest.param(_SAUBERER_BAU + "RUN uv pip --no-cache install x\n", id="uv-pip-mit-schalter"),
        pytest.param(_SAUBERER_BAU + "RUN uv tool install x\n", id="uv-tool-install"),
        pytest.param(_SAUBERER_BAU + "RUN uv --no-cache add x\n", id="uv-add"),
    ],
)
def test_die_pruefung_erkennt_den_weg_an_der_sperrdatei_vorbei(dockerfile: str) -> None:
    assert _verstoesse(dockerfile) != []


def test_ein_sauberer_bau_hat_keinen_befund() -> None:
    assert _verstoesse(_SAUBERER_BAU) == []


def test_ein_kommentar_zaehlt_nicht_als_anweisung() -> None:
    dockerfile = "# Frueher: RUN uv pip install --system .\n" + _SAUBERER_BAU

    assert _verstoesse(dockerfile) == []
