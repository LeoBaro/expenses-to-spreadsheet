# Functional Requirements

## FR-1. Retrieve Transactions

The system shall periodically retrieve new transactions from the Open Banking provider (Enable Banking).

Only settled debit transactions representing expenses shall be processed:

- the transaction shall be settled (booked);
- the transaction shall be a debit;
- the transaction amount shall be strictly positive. Zero-amount transactions are not
  expenses and shall be excluded.

Transactions already processed shall not be processed again.

---

## FR-2. Load Configuration

The application shall load its configuration from the Google Spreadsheet corresponding to the current year.

The spreadsheet identifier shall be configurable.

The application shall load into memory:

- Merchant rules from the **Support** sheet.
- Ignore patterns from the **Ignore patterns** sheet.

Primary Categories shall be read dynamically from the Support sheet. The application shall not hardcode category names.

Google Sheets is the single source of truth.

---

## FR-3. Merchant Matching

Merchant matching shall be performed against the transaction description.

Matching shall:

- ignore case;
- ignore leading and trailing spaces;
- succeed if any configured merchant substring is contained within the transaction description.

A merchant substring may be an **AND-combination** of words joined by `+`
(e.g. `apcoa+parcheggio`). Such a rule matches only when **every** part is contained in
the description (position-independent). A plain substring with no `+` is a single word,
as before.

If multiple rules match, the longest match shall take precedence. For an AND-combination
the match length is the **sum of its parts' lengths**, so a more specific combination
outranks either of its words alone.

---

## FR-4. Ignore Pattern Matching

Ignore patterns shall be evaluated before merchant categorization.

Matching shall:

- ignore case;
- ignore leading and trailing spaces;
- succeed if the transaction description contains any configured ignore pattern.

If a transaction matches an ignore pattern:

- it shall not be categorized;
- it shall not generate a Telegram notification;
- it shall not be written to the monthly expense sheet;
- it shall be marked as processed.

---

## FR-5. Automatic Categorization

If a merchant rule matches:

- assign the corresponding Primary Category;
- assign the corresponding Secondary Category;
- write the expense to the monthly expense sheet;
- mark the transaction as processed.

When a transaction is categorized automatically through a merchant rule, the application shall send a Telegram notification to the user.

The notification is informational only and does not require any user interaction.

The notification shall include:

- transaction amount;
- booking date;
- transaction description;
- assigned Primary Category;
- assigned Secondary Category.

---

## FR-6. Unknown Merchant Workflow

If no merchant rule matches:

1. Send a Telegram notification.
2. Display:
   - amount;
   - booking date;
   - transaction description.
3. Present two actions:
   - **Categorize**
   - **Ignore**
4. Present two month-navigation actions, **< Prev month** and **Next month >**, which
   change the month the expense is recorded in (see FR-12). The prompt shall show the
   selected month and, when it differs, the booking month. Navigation is limited to
   January–December of the current spreadsheet's year (one spreadsheet per year): there
   is no **< Prev month** in January and no **Next month >** in December. The selected
   month only matters for **Categorize**; **Ignore** writes no expense.

---

## FR-7. Categorization Workflow

If the user selects **Categorize**, the application shall:

1. Present the list of Primary Categories.
2. After the Primary Category is selected, present the corresponding Secondary Categories.
3. Generate candidate merchant substrings.
4. Ask the user which substring(s) should become the merchant rule. Creating a rule is
   **optional**: the user may **Skip** and categorize only this transaction without
   defining a reusable rule (steps 5–6 are then omitted).
5. Update the Support sheet.
6. Refresh the cache.
7. Categorize the current transaction.
8. Write the transaction to the monthly expense sheet.
9. Mark the transaction as processed.

---

## FR-8. Ignore Workflow

If the user selects **Ignore**, the application shall:

1. Generate candidate ignore patterns.
2. Present the candidate patterns.
3. Allow the user to choose one pattern. Choosing a pattern is **optional**: the user
   may **Skip** and ignore only this transaction without defining a reusable pattern
   (steps 4–5 are then omitted).
4. Append the selected pattern to the Ignore patterns sheet.
5. Refresh the cache.
6. Mark the current transaction as processed.

The transaction shall not be written to the monthly expense sheet.

---

## FR-9. Merchant Substring Suggestion

After the category has been selected, the application shall generate candidate merchant substrings.

The transaction description shall be split into words using spaces.

Candidate words shall be normalized by:

- converting to uppercase;
- trimming whitespace.

The application shall exclude:

- words already used by another merchant rule;
- configurable stop words.

Example:

```
PAGAMENTO CARTA STARBUCKS MILANO

↓

STARBUCKS
MILANO
```

The user shall select **one or more** candidates. Selecting a single word creates a
single-word rule; selecting several creates an **AND-combination** rule (all selected
words must be present for the rule to fire, stored joined by `+` — see FR-11).

---

## FR-10. Ignore Pattern Suggestion

Ignore pattern generation shall use the same algorithm as merchant substring generation.

The application shall exclude:

- words already present in the Ignore patterns sheet;
- configurable stop words.

The user shall select one candidate.

---

## FR-11. Merchant Rule Persistence

After the user selects a merchant substring (or an AND-combination):

- locate the row corresponding to the selected Primary and Secondary Category;
- append the substring to Column C.

Column C is a comma-separated **OR** list of entries; an entry may itself be an
**AND-combination** of words joined by `+`. If Column C already contains values:

```
coop, carrefour
```

it becomes (single word):

```
coop, carrefour, esselunga
```

or, for an AND-combination:

```
coop, carrefour, apcoa+parcheggio
```

meaning "coop" *or* "carrefour" *or* (both "apcoa" *and* "parcheggio"). Duplicate
substrings shall not be inserted.

---

## FR-12. Expense Persistence

After a transaction has been categorized (automatically or manually), the application shall append a new row to the monthly expense sheet.

The sheet name shall correspond to the transaction month.

The destination sheet shall be determined from the transaction booking date, unless the
user selected a different month in the unknown-merchant workflow (FR-6.4), in which case
the expense is written to that month's sheet. The Date column always holds the booking
date.

The following values shall be written:

| Expense Sheet Column | Value |
|----------------------|-------|
| Expense name | Original transaction description |
| Date | Booking date |
| Amount | Transaction amount |
| Primary | Assigned Primary Category |
| Secondary | Assigned Secondary Category |

---

## FR-13. Processed Transaction State

The application shall guarantee idempotent processing.

Each transaction shall be uniquely identified using the identifier provided by the Open Banking provider.

Processed transaction identifiers shall be stored in a local state file.

On startup, the application shall load the state file before processing transactions.

Whenever a transaction is successfully:

- ignored; or
- written to the monthly expense sheet,

its identifier shall immediately be persisted to the state file.

Transactions whose identifier already exists in the state file shall be ignored.

The state file is an implementation detail and is not part of the business data.

---

## FR-14. Cache Refresh

The application shall maintain an in-memory cache containing:

- Primary Categories;
- Secondary Categories;
- Merchant Rules;
- Ignore Patterns.

The cache shall be rebuilt:

- on application startup;
- immediately after every successful update to the Support sheet;
- immediately after every successful update to the Ignore patterns sheet.

---

## FR-15. Undo a Workflow Choice

Every question of the interactive workflow (FR-6 → FR-8) after the first one shall
offer a **Back** action that undoes the choice made on the previous question and
presents that question again:

| Current question | Back returns to |
|---------------|-----------------|
| Primary Category (FR-7.1) | Categorize / Ignore (FR-6) |
| Secondary Category (FR-7.2) | Primary Category |
| Merchant rule (FR-7.4) | Secondary Category |
| Ignore pattern (FR-8.3) | Categorize / Ignore (FR-6) |

The undone choice is forgotten (e.g. words selected for a merchant rule are cleared).
The selected month (FR-6.4) is kept.

The **final** choice — creating a rule/pattern or **Skip** (FR-7.4, FR-8.3) — cannot be
undone: it is the only step that writes to the spreadsheet. No earlier step writes
anything, so Back never has to roll back data.

The merchant-rule and ignore-pattern questions shall be shown even when there are no
candidates (offering only **Skip** and **Back**), so the previous choice can always be
undone.

---

## FR-16. Stale Prompt Cleanup on Startup

An unknown-merchant prompt (FR-6 → FR-8) can only be answered by the application run
that sent it: workflow state is not kept across restarts, so after a restart the
prompt's buttons no longer do anything, and the transaction is proposed again with a
new prompt (it was never marked as processed).

On startup, before retrieving transactions, the application shall remove from the
Telegram chat every prompt left unanswered by a previous run:

- the prompt message shall be **deleted**;
- if Telegram refuses the deletion (it does not let a bot delete a message older than
  48 hours), the message shall instead be edited in place: its buttons are removed and
  its text states that the prompt has expired;
- if the message cannot be changed at all (e.g. the user already deleted it), the
  application shall carry on. Cleanup shall never prevent the application from
  starting.

To make this possible the application shall remember, in a local runtime state file
(NFR-3), which prompt messages are awaiting an answer. A prompt stops being remembered
once the user completes its workflow (the transaction is categorized or ignored).

Only unanswered prompts are removed. Informational notifications (FR-5) and the
messages of completed workflows stay in the chat. The transactions behind the removed
prompts are not affected: they remain unprocessed and are proposed again (FR-6).

Prompts sent before this requirement was implemented are not remembered and cannot be
removed automatically.
