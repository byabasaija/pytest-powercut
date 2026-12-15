# powercut

**powercut crashes your code at every step in tests, and proves nothing is lost or done twice.**

> Early: not released yet. See [Status](#status).

A payout, a checkout or a signup does several steps: save a row, call a provider, save again. If the process dies between two of them, money can go out with no record, or a retry can do it twice. A database rollback can't help, because it only undoes your own database.

powercut is a pytest plugin. It runs your scenario once to find every step (each database write and each outgoing HTTP call), then crashes at each step in turn, runs your recovery, and checks the rules you give it.

```python
def test_disbursement_survives_crashes(powercut):
    powercut.run(
        scenario=lambda: client.post("/loans/1/disburse"),
        recover=lambda: call_command("settle_pending"),
        invariants=[payout_is_recorded, balance_reduced_once],
    )
```

## Status

Early and not released. Planned work for the first release is tracked in the [v0.1 milestone](https://github.com/byabasaija/pytest-powercut/milestone/1). Ideas and bug reports are welcome in [issues](https://github.com/byabasaija/pytest-powercut/issues); see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
