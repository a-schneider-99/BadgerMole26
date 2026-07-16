# Jira CLI Script — Implementation Plan

## Overview

Create `jira_proj/jira.py` — an interactive command-line script that lets users
view, update, and create Jira Cloud issues without leaving the terminal.

**Key constraints**
- Three separate entry-point commands: `view`, `update`, `create`
- Auth credentials come from environment variables only (never CLI args)
- `requests` is the only new dependency; everything else is stdlib
- Targets Jira Cloud REST API v3 (`/rest/api/3/…`)
- Style matches the existing `scripts/` scripts: ANSI helpers, step-by-step menus, confirm prompts

**Environment variables required**
| Variable | Purpose |
|---|---|
| `JIRA_BASE_URL` | e.g. `https://yourcompany.atlassian.net` |
| `JIRA_EMAIL` | Atlassian account email |
| `JIRA_API_TOKEN` | Jira API token (generated at id.atlassian.com) |

---

## Sub-tasks

---

### Sub-task 1 — Project scaffolding & shared utilities

**Intent**
Set up the file, environment-variable validation, the shared ANSI/display helpers,
and the `JiraClient` wrapper so every command can reuse them.

**Expected Outcomes**
- `jira_proj/jira.py` exists and is executable
- Running it with no args (or `--help`) prints usage
- Running it with a missing env var prints a clear error and exits non-zero
- `JiraClient` can make authenticated GET/POST/PUT requests and raise a
  user-friendly error on HTTP failure
- ANSI helpers (`bold`, `green`, `red`, `cyan`, `yellow`, `muted`, `divider`, `prompt`, `confirm`) are defined

**Todo list**
1. Create `jira_proj/jira.py` with the shebang, module docstring, and imports
2. Define ANSI colour helpers (copy the pattern from `scripts/update_docs.py`)
3. Define `load_env()` — reads `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`;
   exits with a descriptive error if any are missing
4. Define `JiraClient` — holds base URL and auth; exposes `.get(path, params)`,
   `.post(path, body)`, `.put(path, body)`; raises `SystemExit` with a red error
   message on non-2xx responses
5. Define top-level `main()` that dispatches on `sys.argv[1]` to `cmd_view`,
   `cmd_update`, `cmd_create`, or prints usage
6. Add `if __name__ == "__main__": main()`
7. Create `jira_proj/requirements.txt` listing `requests`

**Relevant context**
- ANSI helpers: `scripts/update_docs.py` lines 41–61
- `prompt()` / `confirm()` pattern: `scripts/update_docs.py` lines 63–67, 271–273
- Jira Cloud auth: HTTP Basic Auth with email:api_token, base64-encoded
  (`Authorization: Basic <b64(email:token)>`)
- Jira Cloud REST API v3 base path: `{JIRA_BASE_URL}/rest/api/3`

**Status** `[ ] pending`

---

### Sub-task 2 — `view` command

**Intent**
Let users either look up a single issue by key or browse/filter a project or
user's issues, then render the result in a readable terminal format.

**Expected Outcomes**
- `python jira_proj/jira.py view` prompts whether to look up by key or browse
- **By key**: prompts for issue key → fetches and displays summary, status,
  priority, assignee, reporter, description, and up to 5 recent comments
- **Browse**: prompts for project key (optional) and/or assignee (optional),
  fetches matching open issues via JQL, shows a numbered list; user picks one
  to expand, or `0` to list all
- Invalid issue key or empty results print a clear "not found" message

**Todo list**
1. Define `cmd_view(client)` — ask "Look up by key" or "Browse / filter"
2. **By key path**: `prompt` for issue key → `GET /rest/api/3/issue/{key}` →
   call `render_issue(issue)` helper
3. **Browse path**: `prompt` for project key (blank = any) and assignee
   (blank = any) → build JQL string → `GET /rest/api/3/search` with `jql`,
   `fields`, `maxResults=25` → show numbered list → user picks → `render_issue`
4. Define `render_issue(issue)` — prints a formatted card:
   key + summary header, then a table of status / priority / assignee /
   reporter, then description (truncated at 40 lines), then recent comments
5. Handle "no results" and HTTP 404 gracefully with a red message + `sys.exit(0)`

**Relevant context**
- Jira Cloud: `GET /rest/api/3/issue/{issueIdOrKey}`
- Jira Cloud search: `GET /rest/api/3/search?jql=...&fields=summary,status,...`
- JQL for browse: `project = PROJ AND assignee = currentUser() ORDER BY updated DESC`
- Description field in API v3 is Atlassian Document Format (ADF) — extract
  plain text by recursively walking `content[].content[].text` nodes
- Comments: `fields.comment.comments[-5:]`

**Status** `[ ] pending`

---

### Sub-task 3 — `update` command

**Intent**
Let users update core fields of an existing issue and/or add a comment,
with a preview and confirmation before any write is sent.

**Expected Outcomes**
- `python jira_proj/jira.py update` prompts for an issue key, fetches the
  current values, then presents a menu of fields to edit
- User picks one or more fields to change; each change is confirmed before
  submission
- Supported edits: summary, description, assignee (by account ID or email
  search), priority, status transition (shows available transitions as a menu),
  and add comment
- After all edits are collected, show a summary and ask "Apply these changes?"
  before making any API calls
- On success, print the updated issue key and a green confirmation

**Todo list**
1. Define `cmd_update(client)` — prompt for issue key → fetch current issue →
   display current values via `render_issue`
2. Show an edit menu (numbered list): Summary / Description / Assignee /
   Priority / Status / Add comment / Done
3. **Summary**: prompt for new value → store in pending changes dict
4. **Description**: open a multi-line prompt (user types, enters blank line to
   finish) → store as ADF `paragraph` nodes → store in pending changes
5. **Assignee**: prompt for email or display name → `GET /rest/api/3/user/search`
   → pick from results → store `accountId` in pending changes
6. **Priority**: show numbered list of standard priorities → store in pending
   changes
7. **Status**: `GET /rest/api/3/issue/{key}/transitions` → show numbered list →
   store transition ID
8. **Add comment**: multi-line prompt → build ADF body → store separately
9. After "Done": show pending change summary → `confirm("Apply these changes?")`
   → `PUT /rest/api/3/issue/{key}` for field changes → `POST /rest/api/3/issue/{key}/transitions`
   if status change → `POST /rest/api/3/issue/{key}/comment` if comment added
10. Print green success or red failure for each API call

**Relevant context**
- Jira Cloud field update: `PUT /rest/api/3/issue/{key}` body:
  `{"fields": {"summary": "...", "priority": {"name": "High"}, ...}}`
- Transition: `POST /rest/api/3/issue/{key}/transitions` body:
  `{"transition": {"id": "21"}}`
- Comment: `POST /rest/api/3/issue/{key}/comment` body:
  `{"body": <ADF doc>}`
- ADF minimal paragraph: `{"version": 1, "type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "..."}]}]}`
- Description ADF construction mirrors the comment body format

**Status** `[ ] pending`

---

### Sub-task 4 — `create` command

**Intent**
Guide the user through creating a new issue, prompting for required fields
first and then offering optional fields, with a confirmation before submission.

**Expected Outcomes**
- `python jira_proj/jira.py create` prompts sequentially for project key,
  issue type (fetched from API and shown as a numbered menu), and summary
- Then offers optional prompts for description, assignee, and priority
  (blank = skip each one)
- Shows a pre-submission summary and asks "Create this issue?"
- On success, prints the new issue key (e.g. `PROJ-456`) in green with a link

**Todo list**
1. Define `cmd_create(client)` — prompt for project key
2. Fetch `GET /rest/api/3/issue/createmeta?projectKeys={key}&expand=projects.issuetypes`
   → show numbered issue-type menu → user picks
3. Prompt for summary (required; re-prompt if blank)
4. Optional prompts: description (multi-line, blank line to finish), assignee
   (email/name search → pick accountId), priority (numbered list)
5. Show pre-submission summary table → `confirm("Create this issue?")`
6. `POST /rest/api/3/issue` with assembled fields body
7. Print `green("✓ Created: {key}")` and the issue URL on success;
   red error on failure

**Relevant context**
- Create meta: `GET /rest/api/3/issue/createmeta`
- Create issue: `POST /rest/api/3/issue` body:
  `{"fields": {"project": {"key": "PROJ"}, "issuetype": {"id": "10001"}, "summary": "...", ...}}`
- Issue URL: `{JIRA_BASE_URL}/browse/{key}`

**Status** `[ ] pending`

---

### Sub-task 5 — README & requirements

**Intent**
Document how to install and use the script so anyone can pick it up without
reading the source.

**Expected Outcomes**
- `jira_proj/README.md` explains env var setup, installation (`pip install requests`),
  shell alias setup (`alias ticket="python /path/to/jira_proj/jira.py"` added to
  `~/.zshrc` or `~/.bashrc`), and shows example invocations using the `ticket` shortcut
- `jira_proj/requirements.txt` lists `requests` (with a minimum version pin)

**Todo list**
1. Write `jira_proj/README.md` covering: prerequisites, env var table, install
   step, shell alias setup, and one example run per command using the `ticket` shortcut
2. Verify `jira_proj/requirements.txt` is correct and includes a version pin
   (e.g. `requests>=2.31.0`)

**Relevant context**
- `scripts/README.md` is a good style reference for the documentation format

**Status** `[ ] pending`
