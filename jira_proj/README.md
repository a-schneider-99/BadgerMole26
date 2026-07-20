# Jira CLI (`ticket`)

An interactive command-line script for viewing, updating, and creating Jira Cloud
issues — no browser required.

---

## Prerequisites

- **Python 3.10 or later** — `python3 --version`
- **pip** — to install `requests`
- A **Jira Cloud** account with an API token
  (generate one at [id.atlassian.com](https://id.atlassian.com) → Security → API tokens)

---

## Installation

**1. Install the dependency**

```bash
pip install -r jira_proj/requirements.txt
```

**2. Run the setup script**

```bash
python3 jira_proj/setup.py
```

The setup script will walk you through five steps:

1. Confirm which shell profile to write to (`~/.zshrc` or `~/.bashrc`, auto-detected)
2. Enter your `JIRA_BASE_URL` (e.g. `https://yourcompany.atlassian.net`)
3. Enter your `JIRA_EMAIL`
4. Enter your `JIRA_API_TOKEN`
5. Confirm the path to `jira.py` for the `ticket` alias

It will then write (or update) a managed block in your shell profile and print
the `source` command to activate the changes immediately.

Re-running `setup.py` at any time will let you update any value — existing
entries are pre-filled as defaults so you can press Enter to keep them.

| Variable | Required | Description |
|---|---|---|
| `JIRA_BASE_URL` | ✓ | Your Atlassian Cloud base URL, no trailing slash |
| `JIRA_EMAIL` | ✓ | The email address for your Atlassian account |
| `JIRA_API_TOKEN` | ✓ | API token generated at id.atlassian.com |

---

## Commands

### `ticket view`

Look up a single issue by key, or browse and filter a project or user's issues.

```
ticket view
```

**What it asks:**

1. Look up by key **or** browse/filter
2. If browse: optional project key and assignee filter (leave blank to skip either)
3. Pick an issue from the numbered list to expand, or `0` to view all results

**Example — look up by key:**

```
  ▶ Issue key (e.g. PROJ-123): PROJ-42

  ────────────────────────────────────────────────────
  PROJ-42  Fix login timeout on mobile
  ────────────────────────────────────────────────────
  Status       In Progress
  Priority     High
  Assignee     Jane Smith
  Reporter     Bob Jones

  Description
    Users report being logged out after 30 seconds on iOS...
```

---

### `ticket update`

Edit fields of an existing issue and/or add a comment. All changes are staged
and shown for confirmation before anything is sent to Jira.

```
ticket update
```

**Step 1 — Select the issue:**

- Enter an issue key directly, or
- Browse / filter by project key and/or assignee

**Step 2 — Choose what to change** (repeat until done):

| # | Field | What it does |
|---|---|---|
| 1 | Summary | Replace the issue title |
| 2 | Description | Replace the full description |
| 3 | Assignee | Search by name or email and pick from results |
| 4 | Priority | Choose from priorities fetched live from your Jira instance |
| 5 | Due date | Set or replace the due date (see [Date formats](#date-formats)) |
| 6 | Status | Transition to any available status (fetched live from Jira) |
| 7 | Add comment | Append a new comment |
| 8 | Done | Stage is complete — show summary and confirm |

**Example:**

```
  What would you like to change?
    1.  Summary
    2.  Description
    3.  Assignee
    4.  Priority
    5.  Due date
    6.  Status (transition)          ✓ pending
    7.  Add comment                  ✓ pending
    8.  Done — apply changes

  Pending changes
  ────────────────────────────────────────────────────
  Status:        → Done
  Comment:       Verified fix in staging…

  ? Apply these changes to PROJ-42? [y/N]: y

  ✓ Status transitioned to 'Done'.
  ✓ Comment added.
  ✓ Done! PROJ-42 updated successfully.
```

---

### `ticket create`

Create a new Jira issue. Required fields are prompted first, then optional fields
are offered one at a time (press Enter to skip any).

```
ticket create
```

**Fields:**

| Field | Required | Notes |
|---|---|---|
| Project key | ✓ | e.g. `PROJ` |
| Issue type | ✓ | Fetched live from Jira; shown as a numbered menu |
| Summary | ✓ | Issue title |
| Description | — | Multi-line; blank line to finish |
| Assignee | — | Search by email or display name, or type `me` to self-assign |
| Priority | — | Fetched live from Jira; shown as a numbered menu |
| Due date | — | See [Date formats](#date-formats) |

**Example:**

```
  ▶ Project key (e.g. PROJ): PROJ
  ▶ Select issue type (1–3): 3
  ✓ Issue type: Task

  ▶ Summary (required): Update error handling in auth service

  Issue to be created
  ────────────────────────────────────────────────────
  Project      PROJ
  Type         Task
  Summary      Update error handling in auth service
  Assignee     Jane Smith
  Priority     High
  Due date     2025-12-01

  ? Create this issue? [y/N]: y

  ✓ Created: PROJ-99
  https://yourcompany.atlassian.net/browse/PROJ-99
```

---

### `ticket bulk-update`

Update multiple issues in one session. Each issue gets its own edit menu so you
can stage different changes per issue. All changes are confirmed as a single
batch before any writes are sent.

```
ticket bulk-update
```

**Step 1 — Select issues:**

- Enter a comma-separated list of keys (e.g. `PROJ-1, PROJ-2, PROJ-3`), or
- Browse / filter by project and/or assignee, then pick from the results
  (enter comma-separated numbers, or `0` for all)

**Step 2 — Edit each issue in turn:**

The full edit menu (same fields as `ticket update`) is shown for each issue.
Pick "Next issue" when done with that issue's changes.

**Step 3 — Confirm and apply:**

A summary of all staged changes is shown across all issues before a single
confirmation prompt applies everything.

**Editable fields per issue:** Summary, Description, Assignee, Priority, Due date, Status, Comment

---

### `ticket bulk-create`

Create multiple issues at once, either by entering them interactively one at a
time or by importing from a CSV file.

```
ticket bulk-create
```

**Mode 1 — Interactive:**

Enter each issue in turn using the same field prompts as `ticket create`. Type
`done` (or press Enter) at the project key prompt to finish adding issues. A
preview table of all staged issues is shown before submission.

**Mode 2 — CSV import:**

Provide a path to a `.csv` file. The script reads each row, resolves assignees
by email search, and parses due dates automatically.

**CSV column reference:**

| Column | Required | Notes |
|---|---|---|
| `project_key` | ✓ | e.g. `PROJ` |
| `issue_type` | ✓ | Must match an issue type name in that project |
| `summary` | ✓ | Issue title |
| `description` | — | Plain text |
| `assignee` | — | Email or display name; resolved via user search |
| `priority` | — | Must match a priority name in your Jira instance |
| `due_date` | — | Any format listed under [Date formats](#date-formats) |

Unrecognised column names are warned and ignored. Rows with missing required
fields or unresolvable issue types are skipped with an error message; valid rows
are still created.

**Example CSV:**

```csv
project_key,issue_type,summary,assignee,priority,due_date
PROJ,Task,Update onboarding docs,jane@example.com,High,next Friday
PROJ,Bug,Fix null pointer on login,,Medium,2025-12-01
PROJ,Story,Add dark mode support,me,Low,
```

---

## Date formats

The due date field accepts flexible input across all commands.

| Input | Resolves to |
|---|---|
| `today` | Today's date |
| `tomorrow` | Tomorrow's date |
| `this friday` | The Friday of the current week (or today if today is Friday) |
| `next friday` | The next Friday that is at least 1 day away (never today) |
| `2025-12-01` | 1 December 2025 |
| `01/12/2025` | 1 December 2025 (DD/MM/YYYY) |
| `12/01/2025` | 1 December 2025 (MM/DD/YYYY) |
| `Dec 1` or `1 Dec` | 1 December (current year, or next year if already past) |
| `December 1` or `1 December` | Same as above, full month name |

All weekday names are case-insensitive. If a date cannot be parsed, the script
prints an error and re-prompts.

---

### `ticket git-convert`

Import an issue from `https://github.ibm.com/DataStage/tracker` directly into
Jira. The issue's title and body are fetched automatically and pre-filled as the
Jira summary and description. A backlink to the original GHE issue is appended
to the description.

```
ticket git-convert
```

**What it asks:**

1. How to select the GHE issue — by **issue number** or by **assignee search**
2. Jira project key
3. Issue type (fetched live from Jira)
4. Summary — press Enter to accept the GHE title, or type a replacement
5. Description — press Enter to use the GHE body, or type `edit` to replace it
6. Assignee, Priority, Due date (all optional, press Enter to skip)

The command then shows a pre-submission preview and asks for confirmation.

**Example — by issue number:**

```
  Select mode (1 or 2):
    1.  Enter an issue number
    2.  Search by assignee
  ▶ Select mode (1 or 2): 1
  ▶ Issue number: 42

  Title:  Fix null pointer in login handler
  Labels: bug, P1
  URL:    https://github.ibm.com/DataStage/tracker/issues/42

  ▶ Project key (e.g. PROJ): PROJ

  ────────────────────────────────────────────────────
  Issue to be created
  ────────────────────────────────────────────────────
  Source       https://github.ibm.com/DataStage/tracker/issues/42
  Project      PROJ
  Type         Bug
  Summary      Fix null pointer in login handler

  ? Create this issue? [y/N]: y

  ✓ Created: PROJ-101
  https://yourcompany.atlassian.net/browse/PROJ-101
```

**Example — by assignee:**

```
  ▶ Select mode (1 or 2): 2
  ▶ GitHub username (login) to search by assignee: jsmith

    1.  #38  Add retry logic to pipeline connector  [enhancement]
    2.  #42  Fix null pointer in login handler  [bug, P1]
    3.  #51  Update docs for new config format

  ▶ Select issue (1–3): 2
```

**Authentication:**

`github.ibm.com` requires a personal access token. Set `GITHUB_TOKEN` before
running the command:

```bash
export GITHUB_TOKEN=ghp_yourtoken
```

---

### `ticket bulk-convert`

Import multiple issues from `https://github.ibm.com/DataStage/tracker` into
Jira in one session. Jira settings (project, issue type, assignee, priority, due
date) are chosen once and applied uniformly to every issue. A preview table is
shown before any issues are created.

```
ticket bulk-convert
```

**What it asks:**

1. How to select the GHE issues:
   - **By number** — enter a comma-separated list (e.g. `42, 43, 44`); each is fetched individually
   - **By assignee** — search by GitHub username, then pick from a numbered list (`0` = all)
2. Jira project key and issue type (fetched live, chosen once for all)
3. Assignee, Priority, Due date (all optional, applied to every issue)
4. A preview table listing all issues to be created
5. A single confirmation prompt before anything is written

Each issue is created independently; a failure on one does not stop the rest.
The final summary shows which issues were created and which (if any) failed.

**Example:**

```
  ▶ Select mode (1 or 2): 2
  ▶ GitHub username (login): jsmith

    1.  #38  Add retry logic to pipeline connector  [enhancement]
    2.  #42  Fix null pointer in login handler  [bug, P1]
    3.  #51  Update docs for new config format

  ▶ Select issues — comma-separated, or 0 for all: 0

  ✓ 3 issue(s) selected.

  ▶ Project key: PROJ
  ▶ Select issue type: 1  (Bug)

  #GHE    Summary                                               Type        Priority
  ──────────────────────────────────────────────────────────────────────────────────
  38      Add retry logic to pipeline connector                 Bug         —
  42      Fix null pointer in login handler                     Bug         —
  51      Update docs for new config format                     Bug         —

  Project: PROJ   Type: Bug

  ? Create 3 Jira issue(s)? [y/N]: y

  ✓ #38 → PROJ-102  https://yourcompany.atlassian.net/browse/PROJ-102
  ✓ #42 → PROJ-103  https://yourcompany.atlassian.net/browse/PROJ-103
  ✓ #51 → PROJ-104  https://yourcompany.atlassian.net/browse/PROJ-104

  ✓ 3 issue(s) created.
```

---

## Quick reference

```bash
ticket view                # look up or browse issues
ticket update              # edit fields / add a comment
ticket create              # create a new issue
ticket bulk-update         # update multiple issues with per-issue changes
ticket bulk-create         # create multiple issues interactively or from CSV
ticket git-convert         # import a GHE tracker issue as a new Jira issue
ticket bulk-convert        # import multiple GHE tracker issues as Jira issues
ticket --help              # show usage
```

---

## Running the tests

Tests require a virtual environment so that the dev dependencies (pytest) are
kept separate from the global Python used by the `ticket` alias.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r jira_proj/requirements.txt -r jira_proj/dev-requirements.txt
pytest jira_proj/tests/
```

To regenerate `dev-requirements.txt` after editing `dev-requirements.in`:

```bash
pip-compile jira_proj/dev-requirements.in -o jira_proj/dev-requirements.txt
```
