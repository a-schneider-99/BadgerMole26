# Jira CLI — Bulk Commands & Due Date Plan

## Overview

Extend `jira_proj/jira.py` with two new commands and a `due_date` optional field
across all create/update flows.

**New commands**
- `ticket bulk-create` — create multiple issues at once, via interactive entry or CSV import
- `ticket bulk-update` — apply per-issue changes to a set of issues, selected by key list or browse/filter

**New optional field (all create + update commands)**
- `due_date` — free-text date input parsed into YYYY-MM-DD using stdlib `datetime` only

**Recurrence — excluded.** The recurrence feature is managed by a Jira automation
and cannot be triggered via the REST API. No changes needed.

---

## Design decisions

| Topic | Decision |
|---|---|
| Date parsing | Stdlib only (`datetime.strptime` with multiple format attempts + relative keywords `today`, `tomorrow`, weekday names). No third-party library. |
| Date formats accepted | `YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, `Mon DD`, `Month DD`, `tomorrow`, `today`, `next <weekday>` |
| CSV columns | Flexible — recognised field names used, unrecognised columns warned and skipped. Required: `project_key`, `issue_type`, `summary`. Optional: `description`, `assignee`, `priority`, `due_date`. |
| Bulk-update change scope | Per-issue — the edit menu is shown for each issue in the selected set; changes are staged and confirmed independently before applying |
| Bulk-update issue selection | Choice of comma-separated key list OR browse/filter (reuses `_browse_issues`) |
| Bulk-create interactive | Same field flow as `cmd_create`, repeated in a loop; user chooses "Add another" or "Done" after each issue |
| Bulk-create CSV assignee | Matched by email via `GET /user/search`; if no match found the row is flagged and the user decides whether to skip or abort |
| Confirmation before writes | Both bulk commands show a full summary table and require `y` before any API calls |

---

## Sub-tasks

---

### Sub-task 1 — Shared date parsing utility

**Intent**
Add a `parse_due_date(raw: str) -> str | None` helper that converts flexible
user input into a `YYYY-MM-DD` string, or returns `None` with a red error if
the input can't be understood. No new dependencies — stdlib `datetime` only.

**Expected Outcomes**
- `parse_due_date("tomorrow")` → next day's date as `YYYY-MM-DD`
- `parse_due_date("next friday")` → the coming Friday's date
- `parse_due_date("Dec 1")` / `parse_due_date("1 Dec")` → current-year date (rolls to next year if already past)
- `parse_due_date("2025-12-01")`, `parse_due_date("12/01/2025")`, `parse_due_date("01/12/2025")` → parsed correctly
- Invalid input prints a red hint listing accepted formats and returns `None`

**Todo list**
1. Add `parse_due_date(raw: str) -> str | None` above the `# ── view command` section
2. Handle relative keywords: `today`, `tomorrow`, `next <weekday>`
3. Try `strptime` against the ordered format list; return the first match as `YYYY-MM-DD`
4. On failure print `red("  ✗ Could not parse date …")` with accepted format examples and return `None`

**Relevant context**
- Place after ANSI/ADF helpers, before any command functions
- Use `datetime.date.today()` as the reference point
- Weekday rolling: if "next monday" and today is monday, return the following monday
- Stdlib only — no `dateutil` or similar

**Status** `[ ] pending`

---

### Sub-task 2 — Add `due_date` to `cmd_create` and `cmd_update`

**Intent**
Surface the due date optional field in the single-issue create and update
commands so existing users gain the capability immediately.

**Expected Outcomes**
- `cmd_create`: new optional prompt "Due date" after the priority prompt; blank = skip
- `cmd_update` edit menu: new "Due date" entry between Priority and Status; selecting it prompts for a date using `parse_due_date`; staged as `{"duedate": "YYYY-MM-DD"}` in `field_changes` with label `"Due date"` in `change_labels`
- Pre-submission summary in both commands shows `Due date: YYYY-MM-DD` when set

**Todo list**
1. In `cmd_create`: add due date prompt after priority; call `parse_due_date`; re-prompt on invalid; add `fields["duedate"]` and summary row when set
2. In `cmd_update` `EDIT_MENU`: insert `"Due date"` entry at position 4 (before Status)
3. In `cmd_update` edit loop: handle new `choice_idx == 4` branch — prompt, parse, store in `field_changes["duedate"]` and `change_labels["due date"]`
4. Shift existing `choice_idx` values for Status (now 5), Add comment (now 6), Done (now 7) accordingly
5. Add `"duedate": "Due date"` to `FIELD_LABELS` in the pending changes preview

**Relevant context**
- Jira Cloud field name for due date: `duedate` (no underscore)
- `field_changes["duedate"] = "2025-12-01"` — plain string, not a dict
- `change_labels["duedate"] = "2025-12-01"` — same string

**Status** `[ ] pending`

---

### Sub-task 3 — `bulk-create` command

**Intent**
Let users create several issues in one session, either by entering them
interactively one-by-one or by importing a CSV file.

**Expected Outcomes**
- `ticket bulk-create` opens a mode menu: interactive or CSV
- **Interactive mode**: runs the same create field-collection flow in a loop;
  after each issue the user chooses "Add another" or "Done"; a summary table
  of all staged issues is shown before submission
- **CSV mode**: user provides a file path; script reads it, warns about
  unrecognised columns, resolves assignee emails via API, shows a preview
  table of all rows, flags any validation errors per row; user confirms before
  any issues are created
- Each issue is created with `POST /rest/api/3/issue`; results printed as each
  succeeds or fails (no all-or-nothing rollback)
- On completion a summary shows how many succeeded and any failures with their
  row/key

**Todo list**
1. Define `cmd_bulk_create(client, base_url)` — print header, prompt for mode (1 interactive / 2 CSV)
2. Define `_collect_issues_interactive(client) -> list[dict]` — loop calling a stripped-down version of `cmd_create`'s field-collection logic (including the due date prompt added in sub-task 2, no confirmation per issue); each collected issue appended to a list; loop ends when user picks "Done"
3. Define `_collect_issues_csv(client, path: str) -> tuple[list[dict], list[str]]` — read CSV with `csv.DictReader`; for each row resolve supported fields including `due_date` (parsed via `parse_due_date`); warn about unrecognised columns; try to resolve assignee email via `/user/search`; return `(valid_rows, error_messages)`
4. Define `_print_issues_table(issues: list[dict])` — print a compact table of all staged issues (key columns: project, type, summary, assignee, priority, due date)
5. After collection: show table + any errors → `confirm("Create all X issues?")` → loop `POST /issue` for each → print per-row result → print final summary

**Relevant context**
- CSV: `import csv` (stdlib)
- Recognised CSV columns: `project_key`, `issue_type`, `summary`, `description`, `assignee`, `priority`, `due_date` — `due_date` parsed through `parse_due_date` with row-level error on invalid value
- Assignee resolution: `GET /user/search?query=<email>&maxResults=1`; if no match, add to errors and let user decide
- Reuse `text_to_adf`, `parse_due_date`, `fetch_priorities` from existing code
- Issue type resolution per CSV row: cache `GET /issue/createmeta/{project}/issuetypes` per project key to avoid redundant calls

**Status** `[ ] pending`

---

### Sub-task 4 — `bulk-update` command

**Intent**
Let users update several issues in one session, with independent per-issue
change sets, confirmed as a batch before any writes are sent.

**Expected Outcomes**
- `ticket bulk-update` prompts for issue selection: comma-separated keys or browse/filter
- For each selected issue: fetches and renders the issue, shows the edit menu
  (same as `cmd_update` but without the "apply" step); user stages changes then
  picks "Next issue" or "Skip"
- After all issues are reviewed: shows a summary table of all staged changes per issue → `confirm("Apply all changes?")` → applies each issue's changes in sequence
- Per-issue apply uses the same PUT/transition/comment calls as `cmd_update`
- Prints per-issue success/failure; final count shown at end

**Todo list**
1. Define `cmd_bulk_update(client)` — print header, prompt selection mode (1 key list / 2 browse)
2. Key list path: prompt for comma-separated keys, strip whitespace, uppercase each
3. Browse path: call `_browse_issues(client, action_label="select for bulk update")` — note: browse currently returns a single key; extend it to support returning multiple keys by changing the final selection prompt to "Enter numbers separated by commas, or 0 for all"
4. For each selected key: fetch issue, render it, run edit menu loop (extract shared `_collect_changes(client, key, issue) -> tuple[dict, dict, dict|None, str|None]` returning `(field_changes, change_labels, pending_transition, pending_comment)`); due date menu item (added in sub-task 2) is included automatically via the shared helper
5. After all issues reviewed: print per-issue pending changes summary → confirm → apply each in sequence
6. Print per-issue result and final summary line

**Relevant context**
- `_browse_issues` currently returns `str | None`; needs to return `list[str] | None` for bulk use — update its return type and selection prompt, and update the two existing callers (`_view_browse`, `cmd_update`) to handle the new single-item list or keep a separate `_browse_single` wrapper
- Shared `_collect_changes` helper should be extracted from `cmd_update`'s edit loop to avoid duplication
- The edit menu for bulk-update replaces "Done — apply changes" with "Next issue / done with this one"

**Status** `[ ] pending`

---

### Sub-task 5 — Wire new commands into `main()` and update README

**Intent**
Make `bulk-create` and `bulk-update` reachable via `ticket bulk-create` /
`ticket bulk-update` and document them.

**Expected Outcomes**
- `main()` handles `"bulk-create"` and `"bulk-update"` as valid `sys.argv[1]` values
- `ticket --help` lists all five commands with one-line descriptions
- `jira_proj/README.md` has sections for both new commands covering: usage, mode selection, CSV column reference, and example output

**Todo list**
1. Add `"bulk-create"` and `"bulk-update"` to the command dispatch in `main()`
2. Update `USAGE` string to include both new commands
3. Add `bulk-create` and `bulk-update` sections to `jira_proj/README.md`
4. Add CSV column reference table to the `bulk-create` section

**Relevant context**
- `main()` currently checks `command not in ("view", "update", "create")`
- `USAGE` is a module-level f-string constant

**Status** `[ ] pending`
