# Seed: split

A command-line tool for splitting shared expenses in a group of friends.

- Add an expense: who paid, the amount, who it is split between, and an optional note.
  Split equally by default, or by shares (for example alice:2,bob:1).
- List the expenses.
- Show everyone's balance. Positive means the group owes them money.
- Suggest how to settle up: payments that bring every balance to zero, using as few payments as possible.
- Money is handled in cents. When an amount doesn't divide evenly, the leftover cents still have to be
  assigned to someone, so every expense adds up exactly.
