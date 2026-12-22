"""Bots prove their work (ADR 0041 §2): what a run did is confirmed, its sources are checked, and an AI
from another company looks at the result before the person reads "done".

- `sources`: are the reply's links, quotes and numbers in what the run read? Pure, no model.
- `worth`: which runs are worth a check.
- `choose`: which model checks, as a small interface.
- `checker`: the checker's question and its structured answer.
- `receipt`: what people see of all that.
"""
