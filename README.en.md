# Paper Receipts

[简体中文](README.md)

**Half of letter A came out. Should the printer start B?**

Choose **Check later** after an interruption. Watch the two send counters. Then lose a receipt and retry it. Which number changes when the printer is offline?

**[Open the simulator and choose “K1 · Print cut short” →](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)**

[![After Check later, A has one send attempt with an unknown result. B has zero attempts. Neither page has been confirmed.](docs/ledger-en.png)](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)

The two shortcuts replay cases with simulated device K1 already selected. You can also start from the device choice below them. No actual mail or printer is involved.

## Two desks, one late reply

**[Try the two-desk replay](https://shizhen-yi.github.io/shizhen-yi/receipts/race.html)** · [Offline page](race.html) · [Python experiment](checks/receipt_race.py)

I found a case where checking a sheet at one desk held up a different printer’s receipt. In **Round 1**, switch from **Previous** to **Fixed**. Watch X go from zero receipt calls to one. B stays at zero sends because it shares A’s printer.

A’s mailbox has accepted the send report. Before its reply arrives, the recipient records a paper check. The reply now refers to an older local record. The previous loop stopped there. The fix preserves both pending events and gives X its turn. Reopen the ledger, sync the paper check and then send B. A still has just one send.

```sh
python3 -B -m checks.receipt_race
python3 -B -m checks.receipt_race --json
```

The first command replays both policies against temporary SQLite files and verifies the web trace. The JSON includes both paper decisions. The browser can save the steps you’ve reached. Only the local connections reopen. The simulated mailbox remains in memory.

## Try an interruption

1. Choose **Authorize K1 and receive new letters**. The other simulated device has the same name but a different ID.
2. Select **Simulate a printing interruption**, then **Check later**. A shows one send attempt and B stays at zero. Waiting cannot prove what happened to the paper.
3. Select **Start over**, authorize K1 again and open **More paths**. Choose **Simulate a lost receipt**. Watch the receipt counter change while the send count stays the same.

The browser replays precomputed paths. No live printer, service or account is involved. A counter records calls to the simulated device. The recipient still needs to check the paper.

## Three receipt calls or four? One send either way

Choose **K1 · Lost receipt**. Select **Backfill receipt offline**, confirm the paper, then **Sync the result**. Stop before processing B. The browser loses one reply and takes three calls to sync A’s paper check. The `lost-receipt` command loses two replies and takes four.

Run this from the extracted project with Python 3.9+ and SQLite. It checks the embedded browser data against the model and compares both paths offline.

```sh
python3 -B -m checks.compare_receipts --lang en
```

The paper check itself is local. Continuing with B in the browser brings the mailbox counter to four, then five. A still has one send.

## Run the Python model

Use Python 3.9+ with SQLite. From the repository root, try an interrupted print. Press **Enter** when asked to inspect the paper. The simulator stops with one attempt for A and zero for B.

```sh
python3 -B -m paper_receipts.demo unknown-output --interactive --lang en
```

Now try a lost receipt. The final summary should show **one send call and four receipt calls**. The last receipt records the paper check. To inspect the steps, run the second command. Only the `next` instructions are translated in JSON. Event IDs, phases and counters stay the same.

```sh
python3 -B -m paper_receipts.demo lost-receipt --lang en
python3 -B -m paper_receipts.demo lost-receipt --json --lang en
```

The CLI defaults to Chinese. All seven scenarios support `--lang en`. For interactive choices, use `normal`, `two-letters`, `unknown-output` or `lost-receipt`. The simulator uses fictional data held in memory.

### Verify the model

```sh
python3 -B -m unittest discover -s tests -v
python3 -B -m checks.cold_restart
python3 -B -m checks.build_demo
```

Inspect the [state transitions](paper_receipts/model.py), [transaction store](paper_receipts/store.py) and [synthetic devices](paper_receipts/fakes.py). The cold restart check runs isolated processes against temporary storage. The browser demo uses the same recorded state snapshots as the Chinese version.

This is a public prototype for studying failure cases. The repository has no open-source license. See [NOTICE](NOTICE.md) for scope and reuse information.
