"""Deterministic synthetic inputs. No SDK, transport, real identity or payload."""
from collections import Counter
from dataclasses import dataclass

from .model import Blocked, OUTPUT, PAPER, check_id


@dataclass
class Clock:
    now: int = 1000

    def advance(self, seconds):
        if type(seconds) is not int or seconds < 0:
            raise ValueError("invalid_clock_step")
        self.now += seconds


class Interrupted(Exception):
    """The send call was entered. Its physical outcome is unknowable."""


class CounterPrinter:
    def __init__(self):
        self.calls = Counter()
        self.online = True
        self.next_fault = ""

    def send(self, attempt):
        self.calls[attempt] += 1
        fault, self.next_fault = self.next_fault, ""
        if not self.online or fault:
            raise Interrupted(fault or "offline")


class Mailbox:
    def __init__(self):
        self.clients = {}
        self.messages = {}
        self.downloads = Counter()
        self.fail_downloads = Counter()
        self.claims = {}
        self.claim_calls = Counter()
        self.claim_fault = ""
        self.lookup_failures = 0
        self.lookups = Counter()
        self.lose_receipts = 0
        self.receipt_calls = []
        self.accepted = {}
        self.projections = {}

    def post(self, message, *, client=None, pair="pair", due=1000):
        identity = (check_id(pair), check_id(message if client is None else client))
        if identity in self.clients:
            return self.clients[identity]
        if check_id(message) in self.messages or len(message) > 31 or type(due) is not int:
            raise Blocked("invalid_message")
        self.clients[identity] = message
        self.messages[message] = due
        return message

    def ready(self, now):
        return sorted((m for m, due in self.messages.items() if due <= now),
                      key=lambda m: (self.messages[m], m))

    def download(self, message):
        self.downloads[message] += 1
        if self.fail_downloads[message]:
            self.fail_downloads[message] -= 1
            raise TimeoutError()

    def claim(self, item):
        key = item.attempt
        self.claim_calls[key] += 1
        fault, self.claim_fault = self.claim_fault, ""
        if fault == "before":
            raise TimeoutError()
        if fault == "refused":
            return False
        identity = (item.message, item.owner, item.port)
        if self.claims.setdefault(key, identity) != identity:
            return False
        if fault == "after":
            raise TimeoutError()
        return True

    def lookup(self, item):
        self.lookups[item.attempt] += 1
        if self.lookup_failures:
            self.lookup_failures -= 1
            raise TimeoutError()
        return self.claims.get(item.attempt) == (item.message, item.owner, item.port)

    def receipt(self, item, state):
        key = item.attempt
        self.receipt_calls.append((key, state))
        if self.claims.get(key) != (item.message, item.owner, item.port):
            raise Blocked("unknown_claim")
        stream = self.accepted.setdefault(key, [])
        if state not in stream:
            if state in OUTPUT and not stream:
                stream.append(state)
            elif state in PAPER and stream == [item.outcome] and item.paper == state:
                stream.append(state)
            elif state in OUTPUT and stream and stream[-1] in PAPER:
                return  # late transport report cannot undo the user's decision
            else:
                raise Blocked("bad_receipt")
            self.projections[item.message] = (key, state)
        if self.lose_receipts:
            self.lose_receipts -= 1
            raise TimeoutError()  # the server accepted, the reply was lost
