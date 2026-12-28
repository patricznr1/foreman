#!/usr/bin/env python3
# ============================================================
#  FOREMAN — .claude/hooks/pre-push-walkthrough.py
#  Zweck: Trägt die Spielregel aus docs/WALKTHROUGH.md ("jeder bauende Commit
#         ergänzt das Dokument"), die als Text zwanzigmal gerissen ist: Zwischen
#         dem 28.08. und dem 07.09.2026 gingen 20 Commits an src/foreman und
#         frontend nach main, keiner zog den WALKTHROUGH nach. Der Hook prüft am
#         Übergang nach draussen (git push), ob das, was geht, Anwendungscode
#         mitbringt, ohne den WALKTHROUGH zu berühren — und sperrt dann, mit Ausweg.
#  Warum am Push und nicht am Commit: Ein Zweig darf in Etappen wachsen; was
#         zählt, ist der Stand, der das Haus verlässt. Dieselbe Stelle, an der
#         auch die Registerzahlen geprüft werden (GROUND_TRUTH §23.1).
#  Was zählt: nur Committetes, und zwar auf dem Ref, den der Push trägt — die
#         Refspec (`origin feature/x`, `HEAD~1:refs/heads/y`, `--repo=origin x`,
#         `--all`), sonst HEAD. Löschungen (`--delete`, `:ref`) und `--tags`
#         tragen keinen Zweig. Eine offene Änderung am WALKTHROUGH ist kein
#         Nachtrag (die Meldung sagt das), offener Anwendungscode kein Grund zu
#         sperren. Das Repo ist das, in dem der Push läuft: ein `cd` im selben
#         Befehl wird mitgeführt, git-Optionen (`-C`, `--git-dir`, `--work-tree`)
#         gehen unverändert an jeden git-Aufruf — nicht nur `cwd`. Ein `git add` und
#         `git commit` im selben Befehl vor dem Push zählt mit: Der Hook läuft vor
#         dem Befehl, HEAD kennt diesen Commit noch nicht. Einen Ref, den es (noch)
#         nicht gibt (`$B`, `$(git branch …)`, ein eben angelegter Zweig), liest er
#         als HEAD.
#  Wie ein Push erkannt wird: je Teilbefehl, an seiner Form. Getrennt wird an
#         && || ; | & ( ) ` und Zeilenumbruch ausserhalb von Anführungszeichen;
#         Backslash ist Escape und Zeilenfortsetzung; Kommentare hinter # und
#         Heredoc-Rümpfe (<<EOF … EOF) sind keine Befehle, Umleitungen keine
#         Argumente. Vor dem Programm dürfen Variablenzuweisungen
#         (GIT_TERMINAL_PROMPT=0) und Schlüsselwörter (if, !, do) stehen;
#         Vorschalter (timeout, sudo, env, command, winpty …) und Schalen
#         (sh -c "…", cmd /c …) werden aufgelöst. Erkannt wird `git` (auch als
#         Pfad oder git.exe), davor beliebige git-Optionen, dann `push`. Ein
#         Trockenlauf stellt nur seinen Teilbefehl frei, und wie bei git gewinnt
#         die letzte Option (`--no-dry-run`); -h/--help pushen nichts. Dieselbe
#         Bauart wie die Zerlegung in AEOS, hier ohne Abhängigkeit, damit der
#         Hook ohne .venv läuft.
#  Grenzen, bewusst: ein git-Alias (`-c alias.p=push p`), ein Push aus Python
#         (subprocess) oder mit `push` aus stdin (`echo push | xargs git`) wird
#         nicht gesehen; nach `git switch` im selben Befehl gilt noch der alte
#         HEAD; Dateien, die derselbe Befehl erst schreibt, kennt der Hook nicht; ein
#         WALKTHROUGH-Commit zählt an der Berührung, nicht am Inhalt; ist keine
#         Basis zu main bestimmbar (fremdes Remote, Orphan), lässt der Hook durch.
#         Belegt von drei Skeptikern, Greptile und der AEOS-Messlatte, 07.09.2026.
#  Ausweg: `# Walkthrough-Ausnahme: <grund>` im Push-Befehl — sichtbar im
#         Transkript, damit die Ausnahme eine Entscheidung ist und kein Vergessen.
#  Architektur-Einordnung: Projekt-Hook (Claude Code PreToolUse, Bash). Kein
#         Anwendungscode; nur Standardbibliothek. Tests:
#         tests/unit/test_pre_push_walkthrough.py.
# ============================================================
"""Sperrt `git push`, wenn Anwendungscode ohne WALKTHROUGH-Nachtrag das Haus verlässt.

Aufruf durch Claude Code (stdin: JSON mit tool_name/tool_input). Rückgabe:
Exit 0 = durchlassen, Exit 2 = sperren (stderr geht an das Modell).
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

WALKTHROUGH = "docs/WALKTHROUGH.md"
# Anwendungscode, der eine Erklärung im WALKTHROUGH verdient. Tests und reine
# Konfiguration nicht — sie erklären nichts, was ein Nicht-Coder lesen müsste.
BAUENDE_PFADE = ("src/foreman/", "frontend/app/", "frontend/components/", "frontend/lib/")
NICHT_BAUEND = re.compile(
    r"(^|/)(tests?/|__tests__/|testing/|conftest\.py$|.*\.test\.[jt]sx?$|.*\.spec\.[jt]sx?$)"
)
AUSNAHME = re.compile(r"#\s*Walkthrough-Ausnahme:\s*\S")
# git-Optionen, die VOR dem Unterbefehl stehen und einen eigenen Wert tragen.
GIT_OPTION_MIT_WERT = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--exec-path", "--namespace", "--config-env"}
)
# Push-Optionen mit eigenem Wert — damit der Wert nicht als Refspec gilt.
PUSH_OPTION_MIT_WERT = frozenset(
    {"-o", "--push-option", "--repo", "--receive-pack", "--exec", "--recurse-submodules"}
)
# Commit-Optionen mit eigenem Wert — damit der Wert nicht als Pfad gilt.
COMMIT_OPTION_MIT_WERT = frozenset(
    {
        *("-m", "--message", "-F", "--file", "-C", "--reuse-message", "-c", "--reedit-message"),
        *("-t", "--template", "--author", "--date", "--fixup", "--squash", "--trailer"),
        *("--cleanup", "--pathspec-from-file"),
    }
)
# Schalen: der Befehl steckt gequotet in einem Wort (sh -c "…", cmd /c "…").
SCHALEN = frozenset({"sh", "bash", "zsh", "dash", "pwsh", "powershell", "cmd"})
# Vorschalter: der Befehl folgt ungequotet (timeout 30 git push …).
VORSCHALTER = frozenset(
    {"timeout", "env", "nice", "nohup", "sudo", "xargs", "command", "exec", "time", "winpty"}
)
# Was die Shell vor dem Programm duldet und was hier keinen Befehl beginnt.
SCHLUESSELWOERTER = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"})
VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
VARIABLE_IM_WORT = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
HEREDOC = re.compile(r"<<(-?)[ \t]*((?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s;&|<>()'\"\\])+)")
UMLEITUNG_ALLEIN = re.compile(r"^\d*(>>?|<<?|>&|<&|&>)\d*$")  # `>`, `2>`, `>>` — das Ziel folgt
UMLEITUNG_MIT_ZIEL = re.compile(r"^\d*[<>]{1,2}\S")  # `>datei`, `2>/dev/null`, `<<EOF`
TRENNER = frozenset("\n;|&()`")
AUF, ZU = "(", ")"  # Marken in der Teilbefehlsliste: hier beginnt und endet eine Subshell


class Schritt(NamedTuple):
    """Ein `git add` oder `git commit`, das im selben Befehl vor dem Push steht."""

    name: str
    optionen: tuple[str, ...]
    argumente: tuple[str, ...]
    verzeichnis: str | None


class Push(NamedTuple):
    """Ein `git push`-Teilbefehl: git-Optionen, Push-Argumente und das Verzeichnis aus `cd`."""

    optionen: tuple[str, ...]
    argumente: tuple[str, ...]
    verzeichnis: str | None
    vorher: tuple[Schritt, ...] = ()


# --- Zerlegung: was ein echter Push ist ---------------------------------------


def _heredoc_ende(text: str, i: int, offen: list[tuple[str, bool]]) -> tuple[int, list[str]]:
    """Ab der Zeile hinter dem Umbruch `i`: wo die Rümpfe enden und was in ihnen steht.

    Fehlt eine Endmarke, war es kein Heredoc (`$((1<<4))`) — dann bleibt der Text Befehl.
    """
    ruempfe: list[str] = []
    ort = i + 1
    for marke, eingerueckt in offen:
        zeilen: list[str] = []
        lauf = ort
        while True:
            if lauf >= len(text):
                return i, []
            ende = text.find("\n", lauf)
            ende = len(text) if ende < 0 else ende
            zeile = text[lauf:ende].rstrip("\r")
            lauf = ende + 1
            if (zeile.lstrip("\t") if eingerueckt else zeile) == marke:
                break
            zeilen.append(zeile)
        ruempfe.append("\n".join(zeilen))
        ort = lauf
    return ort - 1, ruempfe


def _substitution_ende(text: str, i: int) -> int:
    """Die schliessende Klammer zu `$(` an Stelle `i` (das `$`); ohne sie das Textende."""
    tiefe = 0
    quote = ""
    k = i + 1
    while k < len(text):
        z = text[k]
        if z == "\\" and quote != "'":
            k += 1
        elif quote:
            quote = "" if z == quote else quote
        elif z in "'\"":
            quote = z
        elif z == "(":
            tiefe += 1
        elif z == ")":
            tiefe -= 1
            if tiefe == 0:
                return k
        k += 1
    return len(text)


class _Zerleger:
    """Liest einen Befehl Zeichen für Zeichen und sammelt seine Teilbefehle."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0
        self.teile: list[str] = []
        self.wort: list[str] = []
        self.heredocs: list[tuple[str, bool]] = []
        self.schale_liest = False

    def zerlege(self) -> list[str]:
        while self.i < len(self.text):
            self._schritt(self.text[self.i])
        self._teil_ende()
        return self.teile

    def _teil_ende(self) -> None:
        teil = "".join(self.wort).strip()
        self.wort = []
        if teil:
            self.teile.append(teil)

    def _schritt(self, zeichen: str) -> None:
        if zeichen == "\\":
            self._escape()
        elif zeichen == "'":
            ende = self.text.find("'", self.i + 1)
            ende = len(self.text) if ende < 0 else ende
            self.wort.append(self.text[self.i : ende + 1])
            self.i = ende + 1
        elif zeichen == '"':
            self._doppelt()
        elif zeichen == "#" and (not self.wort or self.wort[-1][-1].isspace()):
            ende = self.text.find("\n", self.i)
            self.i = len(self.text) if ende < 0 else ende
        elif self.text.startswith("<<", self.i):
            self._heredoc()
        elif zeichen in TRENNER:
            self._trenner(zeichen)
        else:
            self.wort.append(zeichen)
            self.i += 1

    def _escape(self) -> None:
        paar = self.text[self.i : self.i + 2]
        if paar != "\\\n":  # vor dem Umbruch ist es Fortsetzung: beide Zeichen fallen weg
            self.wort.append(paar)
        self.i += 2

    def _doppelt(self) -> None:
        """`"…"`: Text — ausser `$( … )` und Backticks darin, die laufen."""
        self.wort.append('"')
        self.i += 1
        while self.i < len(self.text) and self.text[self.i] != '"':
            zeichen = self.text[self.i]
            if zeichen == "\\":
                self._escape()
                continue
            ende = self.i
            if self.text.startswith("$(", self.i):
                ende = _substitution_ende(self.text, self.i)
                self._innen(self.text[self.i + 2 : ende])
            elif zeichen == "`":
                ende = self.text.find("`", self.i + 1)
                ende = len(self.text) if ende < 0 else ende
                self._innen(self.text[self.i + 1 : ende])
            # Im Wort bleibt von der Substitution nur `$`: ihr Ergebnis kennt der Hook nicht.
            self.wort.append("$" if ende > self.i else zeichen)
            self.i = ende + 1
        self.wort.append('"')
        self.i += 1

    def _innen(self, text: str) -> None:
        self.teile += [AUF, *_teilbefehle(text), ZU]

    def _heredoc(self) -> None:
        treffer = HEREDOC.match(self.text, self.i)
        if self.text.startswith("<<<", self.i) or treffer is None:
            laenge = 3 if self.text.startswith("<<<", self.i) else 2
            self.wort.append(self.text[self.i : self.i + laenge])
            self.i += laenge
            return
        marke = re.sub(r"['\"\\]", "", treffer.group(2))
        self.heredocs.append((marke, treffer.group(1) == "-"))
        kopf = _ohne_vorspann(_woerter("".join(self.wort)))
        self.schale_liest = bool(kopf) and _programmname(kopf[0]) in SCHALEN
        self.wort.append(treffer.group(0))
        self.i = treffer.end()

    def _trenner(self, zeichen: str) -> None:
        self._teil_ende()
        if zeichen in (AUF, ZU):
            self.teile.append(zeichen)
        if zeichen == "\n" and self.heredocs:
            self.i, ruempfe = _heredoc_ende(self.text, self.i, self.heredocs)
            if self.schale_liest:  # `bash <<EOF`: der Rumpf ist das Programm
                for rumpf in ruempfe:
                    self._innen(rumpf)
            self.heredocs = []
            self.schale_liest = False
        self.i += 1


def _teilbefehle(befehl: str) -> list[str]:
    """Trennt an && || ; | & ( ) ` und Zeilenumbruch — ausserhalb von Anführungszeichen.

    Backslash ist Escape (ausserhalb einfacher Anführungszeichen) und vor dem
    Zeilenumbruch Fortsetzung; ein # nach Leerraum beginnt einen Kommentar bis zum
    Zeilenende; Heredoc-Rümpfe sind Daten. Klammern stehen als AUF und ZU in der
    Liste: ein `cd` in der Subshell gilt nur bis zu ihrem Ende.
    """
    return _Zerleger(befehl).zerlege()


def _woerter(teil: str) -> list[str]:
    try:
        return shlex.split(teil, posix=True)
    except ValueError:  # unpaariges Anführungszeichen — grob zerlegen statt aufgeben
        return teil.split()


def _ohne_umleitungen(woerter: list[str]) -> list[str]:
    """`> datei`, `2>/dev/null`, `<<EOF` sind keine Argumente — und ihr Ziel auch nicht."""
    aus: list[str] = []
    i = 0
    while i < len(woerter):
        if UMLEITUNG_ALLEIN.match(woerter[i]):
            i += 2
        elif UMLEITUNG_MIT_ZIEL.match(woerter[i]):
            i += 1
        else:
            aus.append(woerter[i])
            i += 1
    return aus


def _programmname(wort: str) -> str:
    name = wort.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _ist_git(wort: str) -> bool:
    return _programmname(wort) == "git"


def _ohne_vorspann(woerter: list[str]) -> list[str]:
    """Schlüsselwörter und Variablenzuweisungen vor dem Programm abstreifen."""
    i = 0
    while i < len(woerter) and (woerter[i] in SCHLUESSELWOERTER or VARIABLE.match(woerter[i])):
        i += 1
    return woerter[i:]


def _git_aufruf(woerter: list[str]) -> Schritt | None:
    """Unterbefehl, git-Optionen und Argumente, wenn die Wörter ein git-Aufruf sind.

    Die git-Optionen bleiben wörtlich erhalten und gehen später an jeden
    git-Aufruf — git löst `-C`, `--git-dir` und `--work-tree` selbst auf.
    """
    if not woerter or not _ist_git(woerter[0]):
        return None
    i = 1
    while i < len(woerter) and woerter[i].startswith("-"):
        i += 2 if woerter[i] in GIT_OPTION_MIT_WERT else 1
    if i >= len(woerter):
        return None
    return Schritt(woerter[i], tuple(woerter[1:i]), tuple(woerter[i + 1 :]), None)


def _push(woerter: list[str]) -> Push | None:
    aufruf = _git_aufruf(woerter)
    if aufruf is None or aufruf.name != "push":
        return None
    return Push(aufruf.optionen, aufruf.argumente, None)


def _pushes_aus_woertern(woerter: list[str]) -> list[Push]:
    woerter = _ohne_vorspann(woerter)
    if not woerter:
        return []
    push = _push(woerter)
    if push is not None:
        return [push]
    kopf = _programmname(woerter[0])
    if kopf not in SCHALEN and kopf not in VORSCHALTER:
        return []
    gefunden: list[Push] = []
    if kopf in SCHALEN:
        # `sh -c "git push …"`: der Befehl steckt gequotet in einem Wort.
        for wort in woerter[1:]:
            if any(z.isspace() for z in wort):
                gefunden.extend(_pushes(wort))
    # `timeout 30 git push …`, `sudo bash -c "…"`: der Befehl folgt ungequotet —
    # ab dem ersten Wort, das git oder wieder ein Vorschalter ist.
    rest = woerter[1:]
    for k, wort in enumerate(rest):
        name = _programmname(wort)
        if name == "git" or name in SCHALEN or name in VORSCHALTER:
            if name == "git" and k + 1 < len(rest) and _ist_git(rest[k + 1]):
                continue  # `sudo -u git git push`: das erste git ist der Benutzer
            gefunden.extend(_pushes_aus_woertern(rest[k:]))
            break
    return gefunden


def _cd_ziel(woerter: list[str]) -> tuple[bool, str | None]:
    """(ist ein cd/pushd, Ziel). Ziel None: unbekannt (`cd`, `cd -`) oder unverändert (`$PWD`)."""
    if not woerter or woerter[0] not in ("cd", "pushd"):
        return False, None
    ziele = [w for w in woerter[1:] if not w.startswith("-") or w == "-"]
    if not ziele or ziele[0] in ("-", ".", "$PWD", "${PWD}"):
        return True, None
    ziel = ziele[0]
    if ziel in ("~", "$HOME", "${HOME}"):
        return True, str(Path.home())
    if ziel.startswith("~/"):
        return True, str(Path.home() / ziel[2:])
    return True, ziel


def _verbinde(basis: str | None, neu: str | None) -> str | None:
    if neu is None:
        return basis
    # `/abs` ist in Git Bash absolut, auch wenn Windows keinen Laufwerksbuchstaben sieht.
    if basis is None or Path(neu).is_absolute() or neu.startswith(("/", "\\")):
        return neu
    return str(Path(basis) / neu)


def _setze_ein(woerter: list[str], variablen: dict[str, str]) -> list[str]:
    """`$B` durch den Wert ersetzen, den derselbe Befehl ihm gegeben hat (`B=x; … $B`)."""
    return [
        VARIABLE_IM_WORT.sub(lambda t: variablen.get(t.group(1) or t.group(2), t.group(0)), wort)
        for wort in woerter
    ]


def _pushes(befehl: str) -> list[Push]:
    """Alle `git push`-Teilbefehle — Vorschalter und Schalen aufgelöst, `cd` mitgeführt."""
    gefunden: list[Push] = []
    verzeichnis: str | None = None
    aussen: list[str | None] = []
    vorher: list[Schritt] = []
    variablen: dict[str, str] = {}
    for teil in _teilbefehle(befehl):
        if teil == AUF:
            aussen.append(verzeichnis)
            continue
        if teil == ZU:
            verzeichnis = aussen.pop() if aussen else verzeichnis
            continue
        roh = _setze_ein(_woerter(teil), variablen)
        if roh and all(VARIABLE.match(w) for w in roh):
            variablen.update(w.split("=", 1) for w in roh)
            continue
        woerter = _ohne_umleitungen(_ohne_vorspann(roh))
        ist_cd, ziel = _cd_ziel(woerter)
        if ist_cd:
            if ziel is not None or not woerter[1:]:
                verzeichnis = _verbinde(verzeichnis, ziel) if ziel else None
            continue
        aufruf = _git_aufruf(woerter)
        if aufruf is not None and aufruf.name in ("add", "commit"):
            vorher.append(aufruf._replace(verzeichnis=verzeichnis))
        for push in _pushes_aus_woertern(woerter):
            gefunden.append(
                push._replace(
                    verzeichnis=_verbinde(verzeichnis, push.verzeichnis),
                    vorher=(*vorher, *push.vorher),
                )
            )
    return gefunden


def _pusht_nichts(argumente: tuple[str, ...]) -> bool:
    """Trockenlauf oder Hilfe — wie bei git gewinnt die letzte Option."""
    trocken = False
    for a in argumente:
        if a == "--":
            break
        if a == "--dry-run":
            trocken = True
        elif a == "--no-dry-run":
            trocken = False
        elif a in ("--help", "-h"):
            return True
        elif a.startswith("-") and not a.startswith("--") and "n" in a[1:].split("o")[0]:
            # Kurzflag, auch im Bündel (-nv): n steht bei push nur für --dry-run. Hinter
            # -o beginnt der Wert (`-omerge_request.target=main`).
            trocken = True
    return trocken


def echte_pushes(befehl: str) -> list[Push]:
    return [p for p in _pushes(befehl) if not _pusht_nichts(p.argumente)]


def enthaelt_echten_push(befehl: str) -> bool:
    """Mindestens ein Teilbefehl ist ein `git push`, der etwas überträgt."""
    return bool(echte_pushes(befehl))


def _positionen_und_flags(argumente: tuple[str, ...]) -> tuple[list[str], set[str]]:
    """Trennt Push-Argumente in Positionen (Remote, Refspecs) und Flags (Name ohne Wert)."""
    positionen: list[str] = []
    flags: set[str] = set()
    i = 0
    while i < len(argumente):
        a = argumente[i]
        if a == "--":
            positionen.extend(argumente[i + 1 :])
            break
        if a in PUSH_OPTION_MIT_WERT:
            flags.add(a)
            i += 1
        elif a.startswith("-"):
            flags.add(a.split("=", 1)[0])
        else:
            positionen.append(a)
        i += 1
    return positionen, flags


def _quellen(argumente: tuple[str, ...]) -> list[str]:
    """Die lokalen Refs, die dieser Push trägt.

    Ohne Refspec ist es HEAD; `--all`/`--mirror`/`--branches` und ein Muster wie
    `refs/heads/*` oder `:` heissen jeder lokale Zweig (`*`); Löschungen und reine
    Tag-Pushes tragen keinen Zweig. Mit `--repo` ist jede Position eine Refspec.
    """
    positionen, flags = _positionen_und_flags(argumente)
    if flags & {"--delete", "-d"}:
        return []
    if flags & {"--all", "--mirror", "--branches"}:
        return ["*"]
    refspecs = positionen if "--repo" in flags else positionen[1:]
    if not refspecs:
        return [] if "--tags" in flags else ["HEAD"]
    quellen = [
        "*" if refspec in (":", "+:") else refspec.lstrip("+").split(":", 1)[0]
        for refspec in refspecs
    ]
    return ["*" if "*" in q else q for q in quellen if q]


# --- Was den Rechner verlässt ------------------------------------------------


def _pfade(ausgabe: str) -> set[str]:
    """NUL-getrennte Ausgabe von `git … -z`: Leerzeichen und Umlaute bleiben ganz."""
    return {d.replace("\\", "/") for d in ausgabe.split("\0") if d}


class Repo(NamedTuple):
    """Wo und mit welchen git-Optionen die Prüfung läuft — so, wie der Push selbst liefe."""

    ort: Path
    optionen: tuple[str, ...]

    def _lauf(self, *args: str) -> subprocess.CompletedProcess[str] | None:
        try:
            return subprocess.run(
                ["git", *self.optionen, *args],
                cwd=self.ort,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError:  # Verzeichnis gibt es nicht, git fehlt — dann gibt es nichts zu prüfen
            return None

    def git(self, *args: str) -> str:
        ergebnis = self._lauf(*args)
        return ergebnis.stdout if ergebnis is not None and ergebnis.returncode == 0 else ""

    def ok(self, *args: str) -> bool:
        ergebnis = self._lauf(*args)
        return ergebnis is not None and ergebnis.returncode == 0

    def basis(self, ref: str) -> str:
        return (
            self.git("merge-base", ref, "origin/main").strip()
            or self.git("merge-base", ref, "main").strip()
        )

    def committete_dateien(self, ref: str) -> set[str]:
        """Was `ref` gegenüber main mitbringt — nur Committetes, denn nur das pusht.

        `--no-renames`: eine Verschiebung aus src/foreman heraus zeigt beide
        Seiten, sonst verschwände der Weggang hinter dem Zielpfad.
        """
        basis = self.basis(ref)
        if not basis:
            return set()
        return _pfade(self.git("diff", "--name-only", "-z", "--no-renames", f"{basis}..{ref}"))

    def gemeinter_ref(self, ref: str) -> str:
        """`ref`, oder HEAD, wo es ihn (noch) nicht gibt: `$B`, `$(…)`, ein Zweig, den
        derselbe Befehl erst anlegt. HEAD ist dann die beste Annahme — besser als keine."""
        return ref if self.git("rev-parse", "--verify", "-q", ref) else "HEAD"

    def ist_aktueller_zweig(self, ref: str) -> bool:
        """Wandert `ref` mit einem Commit mit, der jetzt in dieser Arbeitskopie entsteht?"""
        if ref in ("HEAD", "@"):
            return True
        voll = self.git("rev-parse", "--symbolic-full-name", ref).strip()
        return bool(voll) and voll == self.git("symbolic-ref", "-q", "HEAD").strip()

    def wurzel(self) -> str:
        return self.git("rev-parse", "--show-toplevel").strip()

    def geaendert(self, pfade: tuple[str, ...] = ()) -> set[str]:
        """Verfolgte Dateien, die von HEAD abweichen — alle oder nur unter `pfade`."""
        return _pfade(self.git("diff", "--name-only", "-z", "--no-renames", "HEAD", "--", *pfade))

    def unverfolgt(self, pfade: tuple[str, ...] = ()) -> set[str]:
        ausgabe = self.git(
            *("ls-files", "-z", "--others", "--exclude-standard", "--full-name", "--"),
            *(pfade or (":/",)),
        )
        return _pfade(ausgabe)

    def offene_dateien(self) -> set[str]:
        """Vorgemerkt oder geändert, aber nicht committet — für den Hinweis, nicht fürs Gate."""
        return _pfade(self.git("diff", "--name-only", "-z", "HEAD"))

    def zweige(self) -> list[str]:
        return self.git("for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def ist_ausgecheckt(self, ref: str) -> bool:
        """Zeigt `ref` auf den Stand der Arbeitskopie? Nur dann ist ein offener Nachtrag ein Hinweis."""
        kopf = self.git("rev-parse", "--verify", "HEAD").strip()
        return bool(kopf) and self.git("rev-parse", "--verify", ref).strip() == kopf

    def name(self, ref: str) -> str:
        return self.git("rev-parse", "--abbrev-ref", ref).strip() or ref


def _bauend(dateien: set[str]) -> list[str]:
    return sorted(d for d in dateien if d.startswith(BAUENDE_PFADE) and not NICHT_BAUEND.search(d))


def _ort(cwd: Path, verzeichnis: str | None, optionen: tuple[str, ...]) -> Repo:
    ort = cwd
    if verzeichnis:
        kandidat = cwd / verzeichnis
        if kandidat.is_dir():
            ort = kandidat
    return Repo(ort, optionen)


def _repo(cwd: Path, push: Push) -> Repo | None:
    """Das Repo, in dem dieser Push läuft — oder None, wenn es nicht FOREMAN ist."""
    repo = _ort(cwd, push.verzeichnis, push.optionen)
    # FOREMAN erkennt man am WALKTHROUGH im Repo selbst — nicht an einer Datei im
    # Arbeitsverzeichnis, das bei --work-tree woanders liegen kann.
    if not repo.ok("cat-file", "-e", f"HEAD:{WALKTHROUGH}"):
        return None
    return repo


def _pfade_oder_alle(positionen: list[str]) -> tuple[str, ...]:
    """Die Pfade, wie git sie bekäme; steckt eine Variable darin, zählt alles."""
    return () if any("$" in p for p in positionen) else tuple(positionen)


def _commit_argumente(argumente: tuple[str, ...]) -> tuple[bool, list[str]]:
    """(nimmt alle verfolgten Änderungen mit, Pfade) eines `git commit`."""
    alles = False
    pfade: list[str] = []
    i = 0
    while i < len(argumente):
        a = argumente[i]
        if a == "--":
            pfade.extend(argumente[i + 1 :])
            break
        if a in COMMIT_OPTION_MIT_WERT:
            i += 1
        elif a == "--all":
            alles = True
        elif a.startswith("-") and not a.startswith("--"):
            # Ein Bündel wie -am: bis zur ersten Option mit Wert, die den Rest nimmt.
            flags = re.split(r"[mFCct]", a[1:], maxsplit=1)
            alles = alles or "a" in flags[0]
            i += 1 if len(flags) == 2 and not flags[1] else 0
        elif not a.startswith("-"):
            pfade.append(a)
        i += 1
    return alles, pfade


def _entsteht_noch(repo: Repo, cwd: Path, schritte: tuple[Schritt, ...]) -> set[str]:
    """Was `git add` und `git commit` im selben Befehl vor dem Push noch committen.

    Der Hook läuft vor dem Befehl: HEAD kennt diesen Commit noch nicht.
    """
    vorgemerkt = _pfade(repo.git("diff", "--cached", "--name-only", "-z", "--no-renames"))
    committet: set[str] = set()
    for schritt in schritte:
        dort = _ort(cwd, schritt.verzeichnis, schritt.optionen)
        if dort.wurzel() != repo.wurzel() or "--dry-run" in schritt.argumente:
            continue
        if schritt.name == "add":
            positionen = [a for a in schritt.argumente if not a.startswith("-")]
            pfade = _pfade_oder_alle(positionen)
            vorgemerkt |= dort.geaendert(pfade)
            if not {"-u", "--update"} & set(schritt.argumente):
                vorgemerkt |= dort.unverfolgt(pfade)
            continue
        alles, positionen = _commit_argumente(schritt.argumente)
        committet |= vorgemerkt
        if alles or positionen:
            committet |= dort.geaendert(_pfade_oder_alle(positionen))
        vorgemerkt = set()
    return committet


def _lies_eingabe() -> dict[str, object]:
    """Die Nutzlast als UTF-8-Bytes — unter Windows läse `sys.stdin` sie als cp1252 und
    bräche an „ oder “ mit Exit 1 ab, und Claude Code liesse den Push durch."""
    puffer = getattr(sys.stdin, "buffer", None)
    text = puffer.read().decode("utf-8", errors="replace") if puffer else sys.stdin.read()
    eingabe = json.loads(text)
    return eingabe if isinstance(eingabe, dict) else {}


def main() -> int:
    try:
        eingabe = _lies_eingabe()
    except (json.JSONDecodeError, OSError):
        return 0
    if eingabe.get("tool_name") != "Bash":
        return 0
    befehl = str(eingabe.get("tool_input", {}).get("command", ""))
    pushes = echte_pushes(befehl)
    if not pushes or AUSNAHME.search(befehl):
        return 0

    cwd = Path(eingabe.get("cwd") or Path.cwd())
    for push in pushes:
        repo = _repo(cwd, push)
        if repo is None:
            continue
        quellen = _quellen(push.argumente)
        if "*" in quellen:
            quellen = repo.zweige()
        entsteht = _entsteht_noch(repo, cwd, push.vorher) if push.vorher else set()
        for quelle in map(repo.gemeinter_ref, quellen):
            committet = repo.committete_dateien(quelle)
            if entsteht and repo.ist_aktueller_zweig(quelle):
                committet |= entsteht
            bauend = _bauend(committet)
            if not bauend or WALKTHROUGH in committet:
                continue
            return _sperre(repo, quelle, bauend)
    return 0


def _sperre(repo: Repo, quelle: str, bauend: list[str]) -> int:
    hinweis = (
        f"  {WALKTHROUGH} ist geändert, aber nicht committet — der Push trägt den Stand "
        "von HEAD, nicht den der Arbeitskopie.\n"
        if repo.ist_ausgecheckt(quelle) and WALKTHROUGH in repo.offene_dateien()
        else ""
    )
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass  # umgeleiteter Strom (Kontrollpunkt, Tests) — die Meldung zählt, nicht die Kodierung
    print(
        f"WALKTHROUGH-Pflicht: Der Zweig {repo.name(quelle)} bringt Anwendungscode mit, "
        "docs/WALKTHROUGH.md bleibt unberührt. Die Spielregel im Dokumentkopf verlangt den "
        "Nachtrag im selben Arbeitsgang.\n"
        f"  Betroffen ({len(bauend)}): "
        + ", ".join(bauend[:8])
        + (" …" if len(bauend) > 8 else "")
        + "\n"
        + hinweis
        + "RICHTIG: den passenden Abschnitt im WALKTHROUGH ergänzen (Was tut es? / Warum "
        "existiert es?), committen, dann erneut pushen.\n"
        "AUSWEG, wenn die Änderung nichts erklärt (Umbenennung, Wording, Fehlerbehebung "
        "ohne neues Verhalten): `# Walkthrough-Ausnahme: <grund>` in den Push-Befehl.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
