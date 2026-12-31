"""Smallest number of distinct invoices that can account for a payment."""


def calculate(batch):
    target = batch["payment"]
    invoices = batch["invoices"]
    missing = len(invoices) + 1
    counts = [0] + [missing] * target
    for value in invoices:
        # Walk backwards so each invoice can contribute at most once.
        for remaining in range(target, value - 1, -1):
            counts[remaining] = min(counts[remaining], 1 + counts[remaining - value])
    return {"minimumInvoices": counts[target] if counts[target] != missing else None}
