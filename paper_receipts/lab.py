"""Synthetic, single-process authorization and retention lab. No external I/O."""
from dataclasses import dataclass

from .fakes import Clock, CounterPrinter, Mailbox
from .model import Blocked
from .runner import Crash, Runner

DAY = 86400


@dataclass
class Ticket:
    """One synthetic binding. Its identifier represents a single simulated client."""
    issued: int
    generation: int
    client: str = ""
    redeemed: int = 0
    revoked: bool = False

    def exchange(self, now, generation, client):
        if self.revoked or generation != self.generation or not client or now < self.issued:
            raise Blocked("retired")
        if self.client:
            if client != self.client or now > self.redeemed + DAY:
                raise Blocked("unavailable")
            return "recovered"
        if now >= self.issued + 600:
            raise Blocked("expired")
        self.client, self.redeemed = client, now
        return "bound"


@dataclass
class Envelope:
    generation: int
    created: int
    opened: bool = False
    saved: bool = False
    cancelled: bool = False
    retained: bool = True  # a flag only, no message content


class Inbox(Mailbox):
    # Identical display names are intentional. No signal-strength fallback.
    targets = {"K1": "白桦", "K2": "白桦"}

    def __init__(self, clock):
        super().__init__()
        self.clock = clock
        self.envelopes = {}
        self.generation = 1
        self.ticket = Ticket(clock.now, self.generation)
        self.target = self.connected = ""
        self.since = None

    def enabled(self):
        return (self.since is not None and self.ticket.client == "demo"
                and self.generation == self.ticket.generation and not self.ticket.revoked
                and self.target in self.targets and self.target == self.connected)

    def enable(self, target, *, consent):
        if (consent is not True or target not in self.targets or self.connected != target
                or self.ticket.client != "demo" or self.ticket.revoked
                or self.ticket.generation != self.generation):
            raise Blocked("consent_or_target")
        if self.since is not None and self.target != target:
            raise Blocked("pause_first")
        if self.since is None:
            self.since = self.clock.now
        self.target = target

    def pause(self):
        self.since = None

    def revoke(self):
        self.pause()
        self.ticket.revoked = True

    def create(self, message, delay=0):
        old = self.post(message, pair="p" + str(self.generation), due=self.clock.now + delay)
        self.envelopes.setdefault(old, Envelope(self.generation, self.clock.now))
        return old

    def cancel(self, message):
        if any(key[0] == message for key in self.claims.values()):
            raise Blocked("already_claimed")
        env = self.envelopes[message]
        env.cancelled, env.retained = True, False

    def expired(self, message):
        env = self.envelopes[message]
        return not env.saved and self.messages[message] + 90 * DAY < self.clock.now

    def cleanup(self):
        for name, env in self.envelopes.items():
            if self.expired(name):
                env.retained = False

    def ready(self, now):
        if not self.enabled():
            return []
        def allowed(name):
            env = self.envelopes[name]
            return (env.generation == self.generation and env.retained and not env.cancelled
                    and not self.expired(name) and env.created > self.since
                    and self.messages[name] > self.since)
        return [name for name in super().ready(now) if allowed(name)]

    def claim(self, item):
        if item.message not in self.ready(self.clock.now):
            return False
        return super().claim(item)


class Lab:
    """The caller owns the SQLite store. All extra policy state lives in this run."""
    def __init__(self, store):
        self.store = store
        self.clock = Clock()
        self.box = Inbox(self.clock)
        self.printer = CounterPrinter()
        self.runner = Runner(store, self.box, self.printer, self.clock)
        self.box.create("Old")
        self.box.ticket.exchange(self.clock.now, self.box.generation, "demo")
        self.box.connected = "K1"

    def start(self):
        if self.store.active():
            raise Blocked("check_previous")
        self.box.enable("K1", consent=True)
        self.clock.advance(1)
        self.box.create("A")
        self.clock.advance(1)
        self.box.create("B")

    def crash(self):
        try:
            self.runner.tick(crash="after_send")
        except Crash:
            self.runner = Runner(self.store, self.box, self.printer, self.clock)
            return self.runner.recover().phase
        raise Blocked("crash_point_not_reached")

    def snapshot(self):
        active = self.store.active()
        rows = []
        for name in ("Old", "A", "B"):
            env = self.box.envelopes.get(name)
            item = self.store.latest(name)
            remote = self.box.projections.get(name, ("", ""))[1]
            if item:
                phase = item.phase
            elif not env:
                phase = "absent"
            elif env.cancelled:
                phase = "cancelled"
            elif not env.retained:
                phase = "expired"
            elif self.store.retry_time(name) > self.clock.now:
                phase = "backoff"
            elif self.box.since is None:
                phase = "paused"
            elif name not in self.box.ready(self.clock.now):
                phase = "excluded"
            else:
                phase = "held" if active else "ready"
            rows.append(dict(name=name, phase=phase, opened=bool(env and env.opened),
                             retained=bool(env and env.retained), confirmed=remote == "confirmed",
                             sends=self.printer.calls[name + "1"], downloads=self.box.downloads[name]))
        return dict(rows=rows, elapsed=self.clock.now - 1000, enabled=self.box.enabled(),
                    connected=self.box.connected, target=self.box.target, online=self.printer.online,
                    revoked=self.box.ticket.revoked, pending=len(active.pending) if active else 0,
                    lock=active.message if active else "", receipts=len(self.box.receipt_calls))
