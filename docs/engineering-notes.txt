OUTLANDS // BEYOND THE WALL

# Workflow Lab engineering notes

This learning project follows a fictional record through UI state, HTTP validation, domain rules, transactional storage and reopening. Its useful engineering story is how each boundary preserves meaning when an operation fails or another edit wins.

## A saved draft must mean a completed save

A response can fail before a write, after a successful write, or during the later calculation. The UI therefore keeps saved state separate from calculated output. Editing clears an older calculation; a rejected save retains the worksheet; an optimistic conflict requires explicit reload. The connected browser exercise verifies the visible behavior against the actual API and temporary database.

A useful extension is to design a retry policy. Which operations are idempotent? What would the client need to distinguish a lost response from a rejected write? Explain the decision before adding automatic retries.

## Versions and snapshots solve different problems

An expected version rejects a stale update. A transaction snapshot prevents a composite read from combining a header from one committed version with line items from another. Both matter when a user calculates, copies or reopens a draft.

The database check interleaves a second connection with a read and verifies the resulting composite remains consistent. The memory adapter takes filtered snapshots under the same lock as writers. Neither result is a claim about arbitrary load or a distributed multi-node deployment.

## Audit success belongs to the data transaction

A success event must not survive an operation that rolled back. The test injects a failure after inserting that event and checks both the domain row and success-event population. Authorization and denial records have their own audit path.

UPDATE/DELETE/TRUNCATE guards add a bounded protection against ordinary statements. The test uses the disposable database owner; a privileged actor capable of changing triggers is outside this mechanism. A production audit design would need a separately defined role, storage and retention threat model.

## Arithmetic must not inherit a caller's settings

Decimal strings make the input scale explicit. A fixed context must cover parsing and validation as well as the final formula; otherwise a caller's precision or traps can change whether a valid bounded value is accepted. The candidate adds a regression that changes those settings, calls the real validation/calculation and verifies the caller context is restored.

Target margin and markup are distinct formulas. The fictional 100.00 material / 10% overhead / 25% target-margin example displays 146.67 before tax. Policies remain unconfirmed and tax undetermined; calculation is not permission to issue a quotation.

## Test infrastructure is part of the evidence

Three preparation failures improved the harness. Unix socket paths have byte limits, so deep temporary directories need an early clear failure. A pointer must wait for smooth scrolling and verify its hit target. Reopening through a second API process needs listener reuse that still rejects an active unrelated service.

These were corrected and the complete connected rerun passed. Keep the failure receipts as engineering history rather than rewriting the first attempt as success.

## What readers can reproduce next

Run the backend and UI suites, then the optional disposable database/browser checks. Inspect the three editable diagrams. Add a fictional test case, show the failure first, make a focused change and record what the result establishes.

Production identity, account revocation, public deployment, clean-install advisory review, other platforms and physical-device acceptance remain separate work. Do not import real records to make the demo look more complete.
