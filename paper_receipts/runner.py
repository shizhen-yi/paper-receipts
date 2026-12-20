"""The only path to simulated output is a fresh committed begin_send."""
from .model import Blocked, Event, StaleVersion, UNFINISHED
from .fakes import Interrupted


class Crash(Exception):
    """Fault injection point. Discard the old executor before recovery."""


def _apply(store, item, kind, actor, value=""):
    return store.apply(item.attempt, Event(kind, actor, item.version, value))


class _AckConflict(StaleVersion):
    """A receipt returned after the local ledger had already advanced."""


class Relay:
    """Has no printer reference. One call attempts the oldest receipt once."""
    def __init__(self, store, mailbox):
        self.store = store
        self.mailbox = mailbox

    def sync(self):
        current = self.store.active()
        if not current or not current.pending:
            return "idle"
        state = current.pending[0]
        try:
            self.mailbox.receipt(current, state)
        except TimeoutError:
            return "retry_receipt"
        try:
            _apply(self.store, current, "ack", "relay", state)
        except StaleVersion as error:
            # Only this local compare-and-set can be retried by the next round.
            raise _AckConflict(*error.args) from error
        return "synced"

    @staticmethod
    def round(relays):
        """Give each independent ledger one turn, even after a lost reply."""
        results = []
        for relay in relays:
            try:
                results.append(relay.sync())
            except _AckConflict:
                # Re-read pending work on the next turn. Never replay the old ack.
                results.append("retry_receipt")
        return results


class Runner:
    def __init__(self, store, mailbox, printer, clock, owner="worker"):
        self.store, self.mailbox = store, mailbox
        self.printer, self.clock, self.owner = printer, clock, owner
        self.relay = Relay(store, mailbox)
        self.enabled = True
        self.stopped = False

    def _guard(self):
        if self.stopped:
            raise Blocked("executor_stopped")

    def _cut(self, selected, point):
        if selected == point:
            self.stopped = True
            raise Crash(point)

    def tick(self, *, crash=""):
        """One due item at most. A failed head download preserves FIFO."""
        self._guard()
        if not self.enabled:
            return "paused"
        if self.store.active():
            return "held"
        if not self.printer.online:
            return "offline"
        for message in self.mailbox.ready(self.clock.now):
            if self.store.latest(message):
                continue
            if self.clock.now < self.store.retry_time(message):
                return "backoff"
            try:
                self.mailbox.download(message)
            except TimeoutError:
                self.store.defer(message, self.clock.now + 30)
                return "download_failed"
            return self.deliver(message, message + "1", crash=crash).phase
        return "empty"

    def deliver(self, message, attempt, *, previous="", approved=False, crash=""):
        """Explicit delivery or replay. A reprint must name the previous attempt."""
        self._guard()
        if not self.enabled or not self.printer.online:
            raise Blocked("output_paused")
        if message not in self.mailbox.ready(self.clock.now):
            raise Blocked("not_due")
        if self.store.retry_time(message) > self.clock.now:
            raise Blocked("backoff")
        grant = self.store.reserve(message, attempt, self.owner,
                                   previous=previous, approved=approved)
        item = grant.after
        if "claim" not in grant.actions:
            return item
        self._cut(crash, "after_intent")
        try:
            claimed = self.mailbox.claim(item)
        except TimeoutError:
            return _apply(self.store, item, "lost_claim", self.owner).after
        if not claimed:
            return _apply(self.store, item, "refused", self.owner).after
        item = _apply(self.store, item, "acquired", self.owner).after
        self._cut(crash, "after_claim")
        permission = _apply(self.store, item, "begin_send", self.owner)
        if permission.actions != ("send",):
            raise Blocked("no_send_grant")
        self._cut(crash, "before_send")
        try:
            self.printer.send(attempt)
        except Interrupted:
            result = "output_unknown"
        else:
            result = "sent_unconfirmed"
        self._cut(crash, "after_send")
        return _apply(self.store, permission.after, "result", self.owner, result).after

    def recover(self):
        """Call with the old executor stopped. Never issues a fresh send."""
        self._guard()
        item = self.store.active()
        if item and item.phase in UNFINISHED:
            return _apply(self.store, item, "recover", "recovery").after
        return item

    def reconcile(self):
        self._guard()
        item = self.store.active()
        if not item or item.phase != "claim_unknown" or item.owner != self.owner:
            raise Blocked("no_ambiguous_claim")
        try:
            found = self.mailbox.lookup(item)
        except TimeoutError:
            return item
        # 'absent' means definitive denial from this synchronous fake only.
        return _apply(self.store, item, "found" if found else "absent", self.owner).after

    def inspect(self, attempt, decision, *, actor="recipient"):
        self._guard()
        current = self.store.get(attempt)
        if not current:
            raise Blocked("not_found")
        if decision == "later":
            return current
        kind = "close_refusal" if decision == "close" else "inspect"
        return _apply(self.store, current, kind, actor, decision).after

    def reprint(self, message, previous, attempt, *, approved):
        self._guard()
        if approved is not True:
            return "cancelled"
        if not previous or attempt == previous or self.store.get(attempt):
            raise Blocked("fresh_attempt_required")
        return self.deliver(message, attempt, previous=previous, approved=True).phase
