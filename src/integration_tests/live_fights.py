"""Plays the fights of #5753 on a running server, as players and a GM do.

A journey test proves these rules inside one test transaction. This script proves them on the
real server: every step is a line typed over telnet or a REST request from a signed-in
session, and every "row" line is read from the database by plain SQL on a connection of its
own. An expected value comes from the issue or the pull request, never from the server.

It needs a throwaway database, never a shared one (``tools/skills/real-testing/SKILL.md``,
Form B). With ``DATABASE_URL`` naming it, in this order:

1. start the server once, so that Evennia makes its first rows;
2. ``uv run arx manage shell -c "from integration_tests.live_fights_seed import seed; seed()"``;
3. restart the server;
4. ``uv run python src/integration_tests/live_fights.py`` (or with case names after it);
5. for the case ``no_flee_rules``: ``DELETE FROM arxii_fleeconfig``, restart, and name it.

The seed makes one room per case, with characters named after the case, so that no case
depends on another. It writes their ids to ``/tmp/live-fights-seed.json``.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time
from typing import Any

import psycopg
import requests

SEED_FILE = Path("/tmp/live-fights-seed.json")  # noqa: S108 - a throwaway run's ids
PASSWORD = "TestPass123!"  # noqa: S105 - a throwaway account's password
WEB = "http://localhost:4001"
TELNET_PORT = 4000
FEW_SECONDS = 15.0
MOST_ROUNDS = 30
TWENTY = 20
ROUTS = 6


def username_of(name: str) -> str:
    return name.lower().replace(" ", "_")


# --------------------------------------------------------------------------- the players


def plain(raw: bytes) -> str:
    """The words of a telnet stream, without its option bytes and colours."""
    raw = re.sub(rb"\xff\xfa.*?\xff\xf0|\xff[\xfb-\xfe].|\xff.", b"", raw, flags=re.DOTALL)
    text = re.sub(r"\x1b\[[0-9;]*m", "", raw.decode("utf-8", "ignore"))
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


class Telnet:
    """One MUD client, signed in and in the world as ``name``."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.socket = socket.create_connection(("localhost", TELNET_PORT), timeout=10)
        self._read(until="enclose it in quotes")
        self._send(f"connect {username_of(name)} {PASSWORD}")
        # The account's one character enters the world with it.
        if f"You become {name}" not in self._read(until=f"Now controlling {name}"):
            sys.exit(f"{name} did not enter the world")

    def _send(self, line: str) -> None:
        self.socket.sendall(f"{line}\r\n".encode())

    def _read(self, *, until: str = "", quiet: float = 0.5, longest: float = 20.0) -> str:
        """What the server sends: from its first word (and ``until``) to a quiet moment."""
        raw, started = b"", time.monotonic()
        self.socket.settimeout(quiet)
        while time.monotonic() - started < longest:
            try:
                got = self.socket.recv(65536)
            except TimeoutError:
                if plain(raw) and until in plain(raw):
                    break
                continue
            if not got:
                break
            raw += got
        return plain(raw)

    def type(self, line: str, *, show: bool = True) -> str:
        self._send(line)
        told = self._read()
        if show:
            say(f"  {self.name} types: {line}")
            for each in told.splitlines()[:8]:
                say(f"      | {each[:170]}")
        return told

    def hears(self) -> str:
        told = self._read()
        for each in told.splitlines()[:8]:
            say(f"      {self.name} hears | {each[:170]}")
        return told


class Web:
    """One browser session's REST calls, signed in through the site's own login route."""

    def __init__(self, name: str) -> None:
        self.name, self.http = name, requests.Session()
        self.http.get(f"{WEB}/api/auth/browser/v1/config", timeout=20)
        self.http.headers["X-CSRFToken"] = self.http.cookies.get("csrftoken", "")
        signed_in = self.http.post(
            f"{WEB}/api/auth/browser/v1/auth/login",
            json={"username": username_of(name), "password": PASSWORD},
            timeout=20,
        )
        if signed_in.status_code != OK:
            sys.exit(f"{name} cannot sign in: {signed_in.status_code} {signed_in.text[:300]}")
        self.http.headers["X-CSRFToken"] = self.http.cookies.get("csrftoken", "")
        self.http.headers["X-Character-ID"] = str(SEED[name]["character"])

    def post(self, path: str, body: dict | None = None, *, show: bool = True) -> Any:
        response = self.http.post(f"{WEB}/api/{path}", json=body or {}, timeout=60)
        if show:
            say(f"  {self.name} sends: POST /api/{path} {json.dumps(body or {})}")
            say(f"      | {response.status_code} {brief(response)}")
        return response

    def act(self, key: str, *, show: bool = True, **kwargs: Any) -> Any:
        return self.post(
            f"actions/characters/{SEED[self.name]['character']}/dispatch/",
            {"ref": {"backend": "registry", "registry_key": key}, "kwargs": kwargs},
            show=show,
        )


OK, CREATED = 200, 201
SEED: dict[str, Any] = {}


def brief(response: Any) -> str:
    """The part of an answer a player's page shows: its message, or the fight's state."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:160].replace("\n", " ")
    if "status" in body and "round_number" in body:
        return f"status={body['status']} round_number={body['round_number']}"
    detail = body.get("detail")
    if isinstance(detail, dict):
        detail = {key: detail.get(key) for key in ("success", "message")}
    return json.dumps(detail or {key: body[key] for key in list(body)[:5]})[:220]


# --------------------------------------------------------------------------- the record


def say(line: str) -> None:
    print(line, flush=True)


def sql(query: str, *values: Any) -> list[tuple]:
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        return connection.execute(query, values).fetchall()


FIGHT_ROW = """
SELECT e.status, e.round_number, e.pace_mode, e.outcome, e.round_started_at IS NOT NULL, w.db_key
FROM arxii_combatencounter e LEFT JOIN objects_objectdb w ON w.id = e.duel_winner_id
WHERE e.id = %s
"""
SEATS = """
SELECT o.db_key, p.status, v.life_state, a.maneuver, a.is_ready
FROM arxii_combatparticipant p
JOIN arxii_combatencounter e ON e.id = p.encounter_id
JOIN objects_objectdb o ON o.id = p.character_sheet_id
LEFT JOIN arxii_charactervitals v ON v.character_sheet_id = p.character_sheet_id
LEFT JOIN arxii_combatroundaction a ON a.participant_id = p.id AND a.round_number = e.round_number
WHERE e.id = %s ORDER BY p.id
"""


class Row:
    """The fight's row as the database holds it now."""

    def __init__(self, fight: int) -> None:
        row = sql(FIGHT_ROW, fight)[0]
        self.status, self.round, self.pace, self.outcome, self.started, self.winner = row

    def __str__(self) -> str:
        return (
            f"status={self.status} round={self.round} pace={self.pace}"
            f" outcome={self.outcome or '-'} started={'yes' if self.started else 'no'}"
            f" winner={self.winner or '-'}"
        )


def show_row(fight: int, when: str, *, seats: bool = False) -> Row:
    row = Row(fight)
    say(f"  row, {when}: {row}")
    if seats:
        for name, status, life, maneuver, ready in sql(SEATS, fight):
            chose = f"chose {maneuver or 'an action'}, ready={ready}" if ready is not None else "-"
            say(f"      seat {name}: {status}, {life}; this round: {chose}")
    return row


def newest_fight(room: str) -> int:
    return sql(
        "SELECT max(e.id) FROM arxii_combatencounter e JOIN arxii_scene s ON s.id = e.scene_id"
        " JOIN objects_objectdb r ON r.id = s.location_id WHERE r.db_key = %s",
        room,
    )[0][0]


def wait_for(fight: int, wanted: Callable[[Row], bool]) -> Row:
    until = time.monotonic() + FEW_SECONDS
    while time.monotonic() < until:
        row = Row(fight)
        if wanted(row):
            return row
        time.sleep(0.1)
    return Row(fight)


FAILURES: list[str] = []


def expect(what: str, holds: bool) -> None:
    say(f"  {'AS EXPECTED' if holds else 'NOT AS EXPECTED'}: {what}")
    if not holds:
        FAILURES.append(what)


def stays(fight: int, what: str, *, status: str, round_number: int, seconds: float = 3.0) -> None:
    """The row must not move for a few seconds: nothing opens or resolves by itself."""
    time.sleep(seconds)
    row = Row(fight)
    expect(f"{what} ({row})", (row.status, row.round) == (status, round_number))


# --------------------------------------------------------------------------- the cases


def start_duel(case: str) -> tuple[Telnet, Telnet, int]:
    wynn, tobias = Telnet(f"Wynn {case}"), Telnet(f"Tobias {case}")
    wynn.type(f"duel challenge Tobias {case}")
    tobias.type("duel accept")
    fight = newest_fight(f"Yard {case}")
    row = show_row(fight, "duel accepted")
    expect("round 1 is open, on Ready pace", (row.status, row.round) == ("declaring", 1))
    return wynn, tobias, fight


def start_gm_fight(case: str) -> tuple[Telnet, int]:
    """The GM puts the seeded fight on Ready pace and opens round one."""
    orla, fight = Telnet(f"Orla {case}"), SEED[f"fight {case}"]
    show_row(fight, "before the GM opens it")
    orla.type("encounter pace ready")
    orla.type("encounter begin")
    row = show_row(fight, "round open")
    expect("round 1 is open", (row.status, row.round) == ("declaring", 1))
    return orla, fight


def same_instant() -> None:
    """Item 6: two duelists choose at the same instant, twenty times."""
    _, _, fight = start_duel("Instant")
    sessions = [Web("Wynn Instant"), Web("Tobias Instant")]
    wrong = 0
    for number in range(1, TWENTY + 1):
        gate, spans = threading.Barrier(2), {}

        def choose(web: Web, gate: threading.Barrier = gate, spans: dict = spans) -> None:
            gate.wait()
            began = time.monotonic()
            answer = web.act("combat_interpose", show=False)
            spans[web.name] = (began, time.monotonic(), brief(answer))

        before = Row(fight)
        threads = [threading.Thread(target=choose, args=(web,)) for web in sessions]
        for each in threads:
            each.start()
        for each in threads:
            each.join()
        wait_for(fight, lambda row, number=number: row.round > number)
        time.sleep(0.5)  # a round that resolved twice would have moved on by now
        after = Row(fight)
        ready = sql(
            "SELECT count(*) FROM arxii_combatroundaction a JOIN arxii_combatparticipant p"
            " ON p.id = a.participant_id WHERE p.encounter_id = %s AND a.round_number = %s"
            " AND a.is_ready",
            fight,
            number,
        )[0][0]
        (one, two) = spans.values()
        together = (min(one[1], two[1]) - max(one[0], two[0])) * 1000
        right = (
            (before.status, before.round) == ("declaring", number)
            and (after.status, after.round) == ("declaring", number + 1)
            and ready == len(sessions)
            and all('"success": true' in span[2] for span in spans.values())
        )
        wrong += not right
        say(
            f"  {number:2}. before {before.status} {before.round:2} -> after {after.status}"
            f" {after.round:2}; choices saved {ready}; sent {abs(one[0] - two[0]) * 1000:.2f} ms"
            f" apart, both in progress for {together:.0f} ms; {'right' if right else 'WRONG'}"
        )
    expect(f"twenty rounds, each resolved once (wrong: {wrong})", wrong == 0)


def lethal_duel_fled() -> None:
    """Item 7: a lethal duel ends as Fled."""
    orla, wynn = Web("Orla Lethal"), Telnet("Wynn Lethal")
    orla.post(
        "combat/duel-challenges/propose_lethal_duel/",
        {
            "scene": SEED["scene Lethal"],
            "challenged_sheet_id": SEED["Wynn Lethal"]["character"],
            "opponent_name": "The Ogre",
            "tier": "elite",
            "threat_pool_id": SEED["pool"],
        },
    )
    wynn.type("duel accept")
    fight = newest_fight("Yard Lethal")
    kind = sql("SELECT encounter_type, risk_level FROM arxii_combatencounter WHERE id=%s", fight)
    say(f"  the fight is a {kind[0][0]}, risk {kind[0][1]}")
    show_row(fight, "accepted")
    row = flee_until_over(fight, [wynn], gm=Telnet("Orla Lethal"))
    show_row(fight, "after", seats=True)
    expect(
        "completed, outcome fled, no winner",
        (row.status, row.outcome, row.winner) == ("completed", "fled", None),
    )
    page = Web("Wynn Lethal").http.get(f"{WEB}/api/combat/{fight}/", timeout=20).json()
    say(f"  the page's read: status={page['status']} outcome={page['outcome']}")


def flee_until_over(fight: int, runners: list[Telnet], *, gm: Telnet | None = None) -> Row:
    """Each runner flees, round after round: the dice decide which round lets them go.

    A GM who runs the fight resolves each round and opens the next one.
    """
    row = Row(fight)
    while row.status != "completed" and row.round < MOST_ROUNDS:
        number = row.round
        for runner in runners:
            runner.type("combat flee")
        if gm is not None:
            gm.type("encounter resolve")
            row = Row(fight)
            if row.status == "between_rounds":
                gm.type("encounter begin")
        row = wait_for(fight, lambda now, number=number: now.outcome != "" or now.round > number)
    for runner in runners[:-1]:
        runner.hears()
    return row


def lethal_both_leave() -> None:
    """Item 7: in a lethal duel the player flees and the foe runs in the same round."""
    foes = "SELECT name, status FROM arxii_combatopponent WHERE encounter_id = %s"
    for number in range(1, ROUTS + 1):
        fight, wynn = SEED[f"fight Rout{number}"], Telnet(f"Wynn Rout{number}")
        show_row(fight, f"duel {number}, before")
        say(f"      foe {sql(foes, fight)}")
        wynn.type("combat flee")
        wait_for(fight, lambda now: now.round > 1 or now.status == "completed")
        row = show_row(fight, "after", seats=True)
        foe = sql(foes, fight)
        say(f"      foe {foe}")
        if (sql(SEATS, fight)[0][1], foe[0][1]) == ("fled", "fled"):
            expect(
                "both left: completed, outcome fled, no winner",
                (row.status, row.outcome, row.winner) == ("completed", "fled", None),
            )
            return
    expect("both left in one round", False)


def both_flee() -> None:
    """Item 7: both duelists get away in the same round. The dice must let both go at once,
    so a duel that only one leaves is followed by another."""
    wynn, tobias, fight = start_duel("Bothflee")
    for _ in range(MOST_ROUNDS):
        flee_until_over(fight, [wynn, tobias])
        row = show_row(fight, "after", seats=True)
        fled = [seat[1] for seat in sql(SEATS, fight)].count("fled")
        if fled == len((wynn, tobias)):
            expect(
                "completed, outcome fled, no winner",
                (row.status, row.outcome, row.winner) == ("completed", "fled", None),
            )
            return
        say("  only one got away, so the other won; they duel again")
        wynn.type("duel challenge Tobias Bothflee")
        tobias.type("duel accept")
        fight = newest_fight("Yard Bothflee")
    expect("both got away in one round", False)


def last_choice() -> None:
    """Item 8: each choice is the last one that the round waits for."""
    orla, fight = start_gm_fight("Lastchoice")
    wynn, tobias = Telnet("Wynn Lastchoice"), Telnet("Tobias Lastchoice")
    lines = (
        "combat cover Wynn Lastchoice",
        "combat interpose",
        "combat taunt Bruiser",
        "combat demoralize Bruiser",
        "combat succor Wynn Lastchoice",
        "combat use Tonic",
        "combat parley Brute",
        "combat flee",
    )
    for number, line in enumerate(lines, start=1):
        say(f"  --- round {number}: {line}")
        if number > 1:
            orla.type("encounter begin")
        wynn.type("combat interpose")
        row = show_row(fight, "one of two has chosen")
        expect("the round waits", (row.status, row.round) == ("declaring", number))
        tobias.type(line)
        row = wait_for(fight, lambda now: now.status != "declaring")
        show_row(fight, "the last choice is made", seats=True)
        expect(f"round {number} resolved", (row.status, row.round) == ("between_rounds", number))


def not_waited_for() -> None:
    """Item 9: nobody waits for the unconscious, the dead or the busy."""
    orla, fight = start_gm_fight("Unable")
    down = sql(
        "SELECT o.db_key, t.name FROM arxii_conditioninstance c JOIN arxii_conditiontemplate t"
        " ON t.id = c.condition_id JOIN objects_objectdb o ON o.id = c.target_id"
        " WHERE t.name = 'Unconscious'"
    )
    say(f"  condition rows: {down}")
    wynn, busy = Telnet("Wynn Unable"), Telnet("Busy Unable")
    wynn.type("combat interpose")
    show_row(fight, "Wynn has chosen, Busy has not", seats=True)
    stays(fight, "the round waits for Busy, who can act", status="declaring", round_number=1)
    busy.type("cast Slow Fire at Brute")
    busy.type("combat ready")
    row = wait_for(fight, lambda now: now.status != "declaring")
    show_row(fight, "Busy is ready", seats=True)
    expect("round 1 resolved without the two who are down", row.status == "between_rounds")
    held = sql(
        "SELECT declared_round, resolves_round FROM arxii_sustainedaction WHERE encounter_id = %s",
        fight,
    )
    say(f"  sustained rows (declared round, resolves round): {held}")
    orla.type("encounter begin")
    show_row(fight, "round 2 open")
    wynn.type("combat interpose")
    row = wait_for(fight, lambda now: now.status != "declaring")
    show_row(fight, "only Wynn chose", seats=True)
    expect(
        "round 2 resolved on Wynn's choice alone",
        (row.status, row.round) == ("between_rounds", 2),
    )


def refused_round() -> None:
    """Item 11: a real refused round. The technique has no check authored."""
    _, fight = start_gm_fight("Unready")
    wynn, tobias = Telnet("Wynn Unready"), Telnet("Tobias Unready")
    tobias.type("combat interpose")
    log = LogTail()
    wynn.type("cast Unready Spark at Brute")
    told = wynn.type("combat ready")
    row = show_row(fight, "after the refusal", seats=True)
    log.show()
    expect("the choice is reported as done", "You are ready." in told)
    expect("the round is open again", (row.status, row.round) == ("declaring", 1))
    expect("the refusal is in the server log", "ask_after_a_choice" in log.new())
    log = LogTail()
    tobias.type("say Again.")
    log.show()
    expect("the next action tried again", "ask_after_a_choice" in log.new())
    wynn.type("combat interpose")
    row = wait_for(fight, lambda now: now.status != "declaring")
    show_row(fight, "Wynn guards instead")
    expect("round 1 resolved", (row.status, row.round) == ("between_rounds", 1))


def no_flee_rules() -> None:
    """Item 11: a refusal of another kind. No flee rules are authored."""
    rules = sql("SELECT count(*) FROM arxii_fleeconfig")[0][0]
    say(f"  rows in arxii_fleeconfig: {rules}")
    _, fight = start_gm_fight("Norules")
    wynn, web = Telnet("Wynn Norules"), Web("Tobias Norules")
    wynn.type("combat interpose")
    log = LogTail()
    answer = web.act("combat_flee")
    row = show_row(fight, "after the refusal", seats=True)
    log.show()
    expect("the choice is reported as done", '"success": true' in brief(answer))
    expect("the round is open again", (row.status, row.round) == ("declaring", 1))
    expect("the refusal is in the server log", "ask_after_a_choice" in log.new())


class LogTail:
    """What the server writes to its log from now on."""

    path = Path(__file__).resolve().parents[1] / "server" / "logs" / "server.log"

    def __init__(self) -> None:
        self.start = self.path.stat().st_size

    def new(self) -> str:
        with self.path.open(encoding="utf-8", errors="ignore") as log:
            log.seek(self.start)
            return log.read()

    def show(self) -> None:
        lines = [line for line in self.new().splitlines() if line.strip()]
        kept = [
            line
            for line in lines
            if "on_commit" in line or re.search(r"\w+(Error|DoesNotExist)\b", line)
        ]
        for line in kept[:6]:
            say(f"      server.log | {line.strip()[:220]}")


def battle_front() -> None:
    """Item 12: a fight at a battle's front waits for the GM."""
    orla, gm = Telnet("Orla Front"), Web("Orla Front")
    orla.type("battle encounter open The Breach")
    fight = newest_fight("Yard Front")
    show_row(fight, "opened at the front")
    stays(fight, "it waits between rounds", status="between_rounds", round_number=0)
    gm.post(
        f"combat/{fight}/add_opponent/",
        {"name": "Breaker", "tier": "mook", "threat_pool_id": SEED["pool"]},
    )
    orla.type("encounter addpc Wynn Front")
    stays(fight, "it still waits once it is filled", status="between_rounds", round_number=0)
    orla.type("encounter begin")
    row = show_row(fight, "the GM opened it")
    expect("round 1 is open and has a start time", (row.status, row.round) == ("declaring", 1))


def standoff_first() -> None:
    """Item 12: a mission that asks for a standoff runs the standoff first."""
    web, wynn = Web("Wynn Standoff"), Telnet("Wynn Standoff")
    web.post(f"missions/journal/{SEED['run']}/resolve/", {"option_id": SEED["option"]})
    fight = newest_fight("Yard Standoff")
    show_row(fight, "the fight is chosen")
    groups = "SELECT state FROM arxii_standoffgroup WHERE encounter_id = %s"
    say(f"  standoff groups: {sql(groups, fight)}")
    stays(fight, "no round opens", status="between_rounds", round_number=0)
    wynn.type("standoff")
    wynn.type("standoff fight")
    row = show_row(fight, "Wynn breaks the standoff")
    say(f"  standoff groups: {sql(groups, fight)}")
    expect(
        "round 1 opens, on Ready pace",
        (row.status, row.round, row.pace) == ("declaring", 1, "ready"),
    )
    wynn.type("combat interpose")
    row = wait_for(fight, lambda now: now.round > 1)
    show_row(fight, "Wynn has chosen")
    expect("round 2 opens by itself", (row.status, row.round) == ("declaring", 2))


def manual_pace() -> None:
    """Item 12: a Manual pace that staff chose before round one stays Manual."""
    staff, web, wynn = Telnet("Staff Manual"), Web("Staff Manual"), Telnet("Wynn Manual")
    staff.type("encounter create manual")
    fight = newest_fight("Yard Manual")
    gms = "SELECT count(*) FROM arxii_sceneparticipation p JOIN arxii_combatencounter e"
    gms += " ON e.scene_id = p.scene_id WHERE e.id = %s AND p.is_gm"
    say(f"  GMs in the scene: {sql(gms, fight)[0][0]}")
    web.post(
        f"combat/{fight}/add_opponent/",
        {"name": "Drill Foe", "tier": "mook", "threat_pool_id": SEED["pool"]},
    )
    staff.type("encounter addpc Wynn Manual")
    staff.type("encounter begin")
    row = show_row(fight, "round 1 open")
    expect("the pace is Manual", row.pace == "manual")
    wynn.type("combat interpose")
    stays(fight, "everyone is ready, and it waits", status="declaring", round_number=1)
    staff.type("encounter resolve")
    stays(fight, "resolved, and no round opens", status="between_rounds", round_number=1)
    staff.type("encounter begin")
    row = show_row(fight, "round 2 open")
    expect("round 2, still Manual", (row.status, row.round, row.pace) == ("declaring", 2, "manual"))


def waits_then(case: str, last: Callable[[int], None], *, what: str) -> None:
    """The round waits, and ``last`` is what lets it go on."""
    show_row(SEED[f"fight {case}"], "waiting", seats=True)
    fight = SEED[f"fight {case}"]
    stays(fight, "the round waits", status="declaring", round_number=1)
    last(fight)
    row = wait_for(fight, lambda now: now.status != "declaring")
    show_row(fight, what, seats=True)
    expect("round 1 resolved", (row.status, row.round) == ("between_rounds", 1))


def gm_removes() -> None:
    """Item 13: the GM removes the fighter the round waited for."""
    start_gm_fight("Removal")
    Telnet("Wynn Removal").type("combat interpose")
    gm = Web("Orla Removal")

    def remove(fight: int) -> None:
        seat = sql(
            "SELECT id FROM arxii_combatparticipant"
            " WHERE encounter_id = %s AND character_sheet_id = %s",
            fight,
            SEED["Tobias Removal"]["character"],
        )[0][0]
        gm.post(f"combat/{fight}/remove_participant/", {"participant_id": seat})

    waits_then("Removal", remove, what="the GM removed Tobias")


def web_ritual() -> None:
    """Item 13: a ritual performed on the web is the last choice."""
    start_gm_fight("Ritual")
    Telnet("Wynn Ritual").type("combat interpose")
    tobias = Web("Tobias Ritual")
    sheet = SEED["Tobias Ritual"]["character"]
    waits_then(
        "Ritual",
        lambda _: tobias.post(
            f"magic/rituals/perform/?character_sheet={sheet}", {"ritual_id": SEED["ritual"]}
        ),
        what="Tobias performs a ritual that lasts two rounds",
    )
    kinds = "SELECT sustained_kind, declared_round, resolves_round FROM arxii_sustainedaction"
    say(f"  sustained rows: {sql(kinds + ' WHERE encounter_id = %s', SEED['fight Ritual'])}")


def crossing(case: str, answer: dict[str, Any]) -> None:
    start_gm_fight(case)
    Telnet(f"Wynn {case}").type("combat interpose")
    Telnet(f"Tobias {case}").type("combat interpose")
    wynn = Web(f"Wynn {case}")
    offers = "SELECT count(*) FROM arxii_pendingauderemajoraoffer WHERE id = %s"
    say(f"  undecided crossings: {sql(offers, SEED[f'offer {case}'])[0][0]}")
    waits_then(
        case,
        lambda _: wynn.post(
            "magic/audere-majora/respond/", {"offer_id": SEED[f"offer {case}"], **answer}
        ),
        what="Wynn has decided",
    )
    say(f"  undecided crossings: {sql(offers, SEED[f'offer {case}'])[0][0]}")


def crossing_declined() -> None:
    """Item 13: both have chosen, and a declined crossing lets the round go on."""
    crossing("Decline", {"accept": False})


def crossing_accepted() -> None:
    """Item 13: both have chosen, and an accepted crossing lets the round go on."""
    text = "I am the one who stands here."
    crossing("Accept", {"accept": True, "path_id": SEED["path Accept"], "declaration_text": text})


def clash_ready() -> None:
    """Item 13: a player who joins a clash of power can say Ready."""
    start_gm_fight("Clash")
    Telnet("Wynn Clash").type("combat interpose")
    tobias = Telnet("Tobias Clash")
    tobias.type("clash Brute with Great Push")
    waits_then("Clash", lambda _: tobias.type("combat ready"), what="Tobias says ready")


CASES: tuple[Callable[[], None], ...] = (
    same_instant,
    lethal_duel_fled,
    lethal_both_leave,
    both_flee,
    last_choice,
    not_waited_for,
    refused_round,
    battle_front,
    standoff_first,
    manual_pace,
    gm_removes,
    web_ritual,
    crossing_declined,
    crossing_accepted,
    clash_ready,
)


def main() -> int:
    SEED.update(json.loads(SEED_FILE.read_text()))
    say(f"database: {sql('SELECT current_database()')[0][0]}")
    chosen = {case.__name__: case for case in (*CASES, no_flee_rules)}
    for case in [chosen[name] for name in sys.argv[1:]] or CASES:
        say(f"\n=== {case.__name__}: {(case.__doc__ or '').split(chr(10))[0]}")
        case()
    say(f"\n{len(FAILURES)} not as expected {FAILURES or ''}")
    return bool(FAILURES)


if __name__ == "__main__":
    sys.exit(main())
