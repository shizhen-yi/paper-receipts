"""Pure state transitions. An action belongs only to the committing caller."""
from dataclasses import dataclass, replace
import re
from typing import Tuple

OUTPUT = ("sent_unconfirmed", "output_unknown")
PAPER = ("confirmed", "checked")
UNFINISHED = ("claiming", "claimed", "sending")
PHASES = UNFINISHED + OUTPUT + PAPER + ("claim_unknown", "refused", "closed")
_ID = re.compile("[A-Za-z][A-Za-z0-9_-]{0,31}")


class Blocked(Exception):
    """A rejected command. No permission to send has been issued."""


class StaleVersion(Blocked):
    """The snapshot changed before the local update committed."""


class StorageError(Exception):
    """Durability is uncertain. Stop processing and preserve the store."""


def check_id(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise Blocked("invalid_id")
    return value


@dataclass(frozen=True)
class Attempt:
    message: str
    attempt: str
    owner: str
    version: int = 1
    phase: str = "claiming"
    outcome: str = ""
    pending: Tuple[str, ...] = ()
    previous: str = ""
    port: str = "sim-1"

    @property
    def released(self):
        return (self.phase in PAPER or self.phase == "closed") and not self.pending

    @property
    def paper(self):
        return self.phase if self.phase in PAPER else ""

    def validate(self):
        for value in (self.message, self.attempt, self.owner):
            check_id(value)
        if self.previous != "":
            check_id(self.previous)
        if (self.phase not in PHASES or self.port != "sim-1"
                or type(self.version) is not int or self.version < 1
                or self.previous == self.attempt or type(self.pending) is not tuple):
            raise Blocked("invalid_snapshot")
        if self.phase in PAPER:
            if self.outcome not in OUTPUT:
                raise Blocked("invalid_outcome")
            sequence = (self.outcome, self.phase)
        elif self.phase in OUTPUT:
            if self.outcome != self.phase:
                raise Blocked("invalid_outcome")
            sequence = (self.phase,)
        else:
            if self.outcome != "":
                raise Blocked("invalid_outcome")
            sequence = ()
        if self.pending and self.pending != sequence[-len(self.pending):]:
            raise Blocked("invalid_pending")


@dataclass(frozen=True)
class Event:
    kind: str
    actor: str
    version: int
    value: str = ""


@dataclass(frozen=True)
class Step:
    after: Attempt
    actions: Tuple[str, ...] = ()


def transition(snapshot: Attempt, event: Event) -> Step:
    """Compare versions and distinguish transport events from a human decision."""
    s = snapshot
    s.validate()
    if type(event.version) is not int or s.version != event.version:
        raise StaleVersion("stale_version")
    kind, actor, value = event.kind, event.actor, event.value

    def change(phase, actions=(), **fields):
        after = replace(s, phase=phase, version=s.version + 1, **fields)
        after.validate()
        return Step(after, actions)

    def output(result):
        return change(result, outcome=result, pending=(result,))

    if kind == "inspect":
        if actor != "recipient" or value not in PAPER:
            raise Blocked("recipient_required")
        if s.phase == value:
            return Step(s)
        if s.phase not in OUTPUT:
            raise Blocked("not_inspectable")
        return change(value, pending=s.pending + (value,))
    if kind == "close_refusal" and actor == "recipient" and s.phase == "refused":
        return change("closed")
    if kind == "ack" and actor == "relay":
        if not s.pending or s.pending[0] != value:
            raise Blocked("out_of_order")
        return change(s.phase, pending=s.pending[1:])
    if kind == "recover" and actor == "recovery":
        if s.phase in ("claiming", "claimed"):
            return change("claim_unknown")
        if s.phase == "sending":
            return output("output_unknown")
        return Step(s)
    if actor != s.owner:
        raise Blocked("wrong_owner")
    if s.phase == "claiming":
        if kind == "acquired":
            return change("claimed")
        if kind == "lost_claim":
            return change("claim_unknown")
        if kind == "refused":
            return change("refused")
    if s.phase == "claim_unknown":
        if kind == "found":
            # Even a positive lookup never grants a new send.
            return output("output_unknown")
        if kind == "absent":
            return change("refused")
    if s.phase == "claimed" and kind == "begin_send":
        return change("sending", ("send",))
    if kind == "result" and value in OUTPUT:
        if s.phase == "sending":
            return output(value)
        if s.phase in PAPER or s.phase == value:
            return Step(s)
    raise Blocked("invalid_transition")
