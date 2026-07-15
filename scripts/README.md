# Documentation Scripts

Two interactive command-line scripts for managing the `docs/` folder.  
No extra packages are required — both scripts use Python's standard library only.

---

## Requirements

- **Python 3.10 or later**  
  Check your version: `python3 --version`
- **Git** (only needed by `update_docs.py` when pushing changes)

---

## Scripts at a glance

| Script | What it does |
|---|---|
| [`update_docs.py`](#update_docspy) | Add a new entry to a product's documentation |
| [`search_docs.py`](#search_docspy) | Search for information across one or all products |

---

## `update_docs.py`

Walks you through adding new information to any product documentation file.  
After writing the change it offers to commit and push it to `main` via Git.

### Run it

```bash
python3 scripts/update_docs.py
```

### What the script asks you

The script asks three questions, one at a time.

---

**Step 1 — Product**

The script scans the `docs/` folder and shows every `.md` file as a numbered list.  
Type the number for the product you want to update and press Enter.

```
  1.  data-integration
```

> If you type a number that does not exist, the script will ask again.

---

**Step 2 — Section**

Pick the section of the document where your new information belongs.

```
  1.  Overview
  2.  Environment Setup
  3.  Command Line Arguments / CLI
  4.  Access Permissions & Roles
  5.  Troubleshooting
  6.  Glossary
  7.  Document Maintenance
```

---

**Step 3 — Information**

Type the information you want to add and press Enter.

The format depends on which section you chose:

| Section | How it is added | Example input |
|---|---|---|
| Command Line Arguments / CLI | New table row | `--verbose \| -V \| boolean \| false \| Enable verbose output` |
| Access Permissions & Roles | New table row | `**ReadOnly** \| Auditors \| Can view pipeline configs` |
| Glossary | New table row | `Token \| A short-lived credential used for authentication` |
| Document Maintenance | New table row | `**Security contact** \| security@example.com` |
| Environment Setup | New numbered step | `Run database migrations before starting the app` |
| Troubleshooting | New numbered entry | `App crashes on start — check that PORT is set in .env` |
| Overview | New bullet point | `Supports real-time streaming as of v2.1` |

> **Tip for table sections:** separate columns with a pipe character `|`.  
> If you don't include pipes, the script adds the text as a single two-column row with the current date.

---

**Preview & confirmation**

Before anything is written, the script shows exactly what will be added (highlighted in green) and asks:

```
  ? Write these changes to the file? [y/N]:
```

Type `y` to confirm or `n` to cancel with no changes made.

---

**Git commit & push**

If you confirmed the write, the script asks:

```
  ? Commit and push this change via git? [y/N]:
```

If you say `y`, it stages the file, commits it with an automatic message like:

```
docs(data-integration): update Troubleshooting section [2025-07-14]
```

Then asks one final time before pushing:

```
  ? Push to remote (main)? [y/N]:
```

Saying `n` at this step keeps your commit locally — you can push manually later with `git push`.

---

## `search_docs.py`

Searches one or all product documentation files for information matching your query.

### Run it

```bash
python3 scripts/search_docs.py
```

### What the script asks you

---

**Step 1 — Product**

```
  0.  All products
  1.  data-integration
```

Choose `0` to search across every documentation file at once, or pick a specific product by number.

---

**Step 2 — Section**

```
  0.  All sections
  1.  Overview
  2.  Environment Setup
  3.  Command Line Arguments / CLI
  4.  Access Permissions & Roles
  5.  Troubleshooting
  6.  Glossary
  7.  Document Maintenance
```

Choose `0` to search everywhere, or narrow to one section.  
Narrowing the section makes results more precise.

---

**Step 3 — Query**

Type what you are looking for in plain language and press Enter.

```
  ▶ What are you looking for?: how do I reset my API key
```

> **Tips for better results**
> - Use a few specific keywords rather than a full sentence
> - You do not need exact wording — the script tolerates typos
> - Examples: `--dry-run flag`, `service account`, `connection timeout`, `rotate credentials`

---

### How matching works

The script runs two passes automatically — you do not need to do anything differently.

| Pass | Method | Description |
|---|---|---|
| 1st | **Keyword** | Looks for blocks where every word in your query appears |
| 2nd | **Fuzzy** (fallback) | If nothing is found, tries approximate matching to catch typos and partial words (e.g. `authenication` → `authentication`) |

If the fuzzy pass is used, the results are marked with a warning so you know the match may be approximate.

---

### Reading the results

**Multiple matches** — a numbered summary is shown:

```
  3 matches found  ·  keyword match  ·  searched: data-integration

    1.  [data-integration]  Command Line Arguments & CLI Usage  ›  Global Flags
    2.  [data-integration]  Command Line Arguments & CLI Usage  ›  Example Commands
    3.  [data-integration]  Troubleshooting  ›  Common Issues

  ▶ Select a result to view (1–3), or 0 to view all:
```

Pick a number to expand that result, or enter `0` to print all of them.

**Single match** — displayed immediately with the section shown as a breadcrumb:

```
  data-integration  ›  Troubleshooting

    #### 3. Connection to Data Source Fails
    ...
```

**No match** — the script tells you clearly and suggests next steps:

```
  ✗ No matching information found.

  Suggestions:
    • Try broader keywords (e.g. 'auth' instead of 'authentication failure')
    • Search a different section or all sections
    • Add information with: python scripts/update_docs.py
```

---

## Adding a new product

Both scripts automatically detect any `.md` file placed in the `docs/` folder.  
To add documentation for a new product, create `docs/<product-name>.md` — no script changes are needed.

---

## Quick reference

```
# Add new information to a doc
python3 scripts/update_docs.py

# Search for information across docs
python3 scripts/search_docs.py
```
