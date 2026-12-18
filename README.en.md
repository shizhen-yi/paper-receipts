# Paper Receipts

[简体中文](README.md)

**Half of letter A came out. Should the printer start B?**

Choose **Check later** after an interruption. Watch the two send counters. Then lose a receipt and retry it. Which number changes when the printer is offline?

**[Open the simulator and choose “K1 · Print cut short” →](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)**

[![After Check later, A has one send attempt with an unknown result. B has zero attempts. Neither page has been confirmed.](docs/ledger-en.png)](https://shizhen-yi.github.io/shizhen-yi/receipts/en.html)

The two shortcuts replay cases with simulated device K1 already selected. You can also start from the device choice below them. No actual mail or printer is involved.

## Try an interruption

1. Choose **Authorize K1 and receive new letters**. The other simulated device has the same name but a different ID.
2. Select **Simulate a printing interruption**, then **Check later**. A shows one send attempt and B stays at zero. Waiting cannot prove what happened to the paper.
3. Select **Start over**, authorize K1 again and open **More paths**. Choose **Simulate a lost receipt**. Watch the receipt counter change while the send count stays the same.

The browser replays precomputed paths. No live printer, service or account is involved. A counter records calls to the simulated device. The recipient still needs to check the paper.

## Run the Python model

Use Python 3.9+ with SQLite. The original CLI and repository examples use Chinese. Run these from the project root.

```sh
python3 -B -m paper_receipts.demo two-letters --interactive
python3 -B -m paper_receipts.demo lost-receipt
python3 -B -m unittest discover -s tests -v
python3 -B -m checks.cold_restart
python3 -B -m checks.build_demo
```

Inspect the [state transitions](paper_receipts/model.py), [transaction store](paper_receipts/store.py) and [synthetic devices](paper_receipts/fakes.py). The cold restart check runs isolated processes against temporary storage. The browser demo uses the same recorded state snapshots as the Chinese version.

This is a public prototype for studying failure cases. The repository has no open-source license. See [NOTICE](NOTICE.md) for scope and reuse information.
