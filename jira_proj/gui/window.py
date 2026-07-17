"""gui/window.py — Tkinter desktop GUI for Task Track (ticket window).

Provides the same operations as the terminal commands but through a
clean IBM-blue graphical interface.  All business logic is handled by
the same modules used by the CLI — no shelling out.

Launch:  ticket window   (or python3 jira_proj/jira.py window)
"""

from __future__ import annotations

import io
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, simpledialog, ttk
from typing import Callable

# ── Task Track colour palette ─────────────────────────────────────────────────
# All foreground/background pairs meet WCAG AA (4.5:1) minimum contrast.

IBM_BLUE       = "#0f62fe"   # IBM Blue 60  — primary action colour
IBM_BLUE_DARK  = "#0043ce"   # IBM Blue 70  — hover / active
IBM_BLUE_PALE  = "#d0e2ff"   # IBM Blue 20  — tinted surface (darker than 10)
IBM_GRAY_90    = "#161616"   # near-black   — primary text on white (15.3:1)
IBM_GRAY_60    = "#393939"   # dark gray    — secondary text on white (10.7:1)
IBM_GRAY_20    = "#c6c6c6"   # mid-gray     — borders
IBM_GRAY_10    = "#f4f4f4"   # near-white   — subtle surfaces
IBM_WHITE      = "#ffffff"
IBM_GREEN      = "#198038"   # Green 60     — success text on white (5.1:1)
IBM_RED        = "#da1e28"   # Red 60       — error text on white (4.6:1)
IBM_ORANGE     = "#b45309"   # Warm orange  — warning text on white (5.0:1)
SIDEBAR_BG     = "#001d6c"   # IBM Blue 90  — sidebar background
SIDEBAR_TEXT   = "#ffffff"   # white text on sidebar (high contrast)
SIDEBAR_MUTED  = "#a6c8ff"   # Blue 30      — sidebar secondary text
TOPBAR_BG      = "#0043ce"   # IBM Blue 70  — slightly darker than 60
STATUS_BG      = "#393939"   # dark bar     — ensures good contrast on status labels
STATUS_FG      = "#ffffff"   # white on dark status bar


# ── Path bootstrap (same as jira.py) ─────────────────────────────────────────

# gui/ is inside jira_proj/, so we need to go up three levels to reach the repo root
_pkg_root = str(Path(__file__).resolve().parent.parent.parent)
if _pkg_root not in sys.path:
    sys.path.insert(0, _pkg_root)

from jira_proj.core.adf import adf_to_text, text_to_adf   # noqa: E402
from jira_proj.core.auth import load_env                    # noqa: E402
from jira_proj.core.dates import parse_due_date             # noqa: E402
from jira_proj.core.jira_client import JiraClient           # noqa: E402


# ── Fonts ─────────────────────────────────────────────────────────────────────

FONT_BODY   = ("IBM Plex Sans", 12)
FONT_SMALL  = ("IBM Plex Sans", 10)
FONT_MONO   = ("IBM Plex Mono", 11)
FONT_TITLE  = ("IBM Plex Sans", 18, "bold")
FONT_LABEL  = ("IBM Plex Sans", 11, "bold")
FONT_BTN    = ("IBM Plex Sans", 11, "bold")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _field(f: dict, *keys: str, default: str = "—") -> str:
    """Safely drill into nested dicts."""
    cur: dict | str | None = f
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
    return (cur or default) if cur is not None else default


def _fmt_issue(issue: dict) -> str:
    """Return a multi-line plain-text card for a Jira issue."""
    f       = issue.get("fields", {})
    key     = issue.get("key", "?")
    lines   = [
        f"{'KEY':<14} {key}",
        f"{'SUMMARY':<14} {_field(f, 'summary')}",
        f"{'STATUS':<14} {_field(f, 'status', 'name')}",
        f"{'PRIORITY':<14} {_field(f, 'priority', 'name')}",
        f"{'ASSIGNEE':<14} {_field(f, 'assignee', 'displayName', default='Unassigned')}",
        f"{'REPORTER':<14} {_field(f, 'reporter', 'displayName')}",
    ]
    desc = adf_to_text(f.get("description")).strip()
    if desc:
        lines.append("")
        lines.append("DESCRIPTION")
        for ln in desc.splitlines()[:40]:
            lines.append(f"  {ln}")
    comments = (f.get("comment") or {}).get("comments", [])
    if comments:
        lines.append("")
        lines.append(f"COMMENTS  (showing {min(5, len(comments))} of {len(comments)})")
        for c in comments[-5:]:
            author = _field(c, "author", "displayName", default="?")
            date   = c.get("created", "")[:10]
            body   = adf_to_text(c.get("body")).strip()
            lines.append(f"\n  {author}  {date}")
            for ln in body.splitlines()[:10]:
                lines.append(f"    {ln}")
    return "\n".join(lines)


# ── Reusable widget helpers ───────────────────────────────────────────────────

def _label(parent, text: str, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=FONT_LABEL,
                    bg=IBM_WHITE, fg=IBM_GRAY_90, **kw)


def _entry(parent, width: int = 40) -> tk.Entry:
    e = tk.Entry(parent, font=FONT_BODY, width=width,
                 bd=1, relief="solid", highlightthickness=1,
                 highlightcolor=IBM_BLUE, highlightbackground=IBM_GRAY_20)
    return e


def _text_area(parent, height: int = 6, width: int = 54) -> scrolledtext.ScrolledText:
    t = scrolledtext.ScrolledText(parent, font=FONT_MONO, height=height, width=width,
                                  bd=1, relief="solid",
                                  highlightthickness=1,
                                  highlightcolor=IBM_BLUE,
                                  highlightbackground=IBM_GRAY_20)
    return t


def _btn(parent, text: str, cmd: Callable, primary: bool = True, **kw) -> tk.Label:
    """Button implemented as a Label so macOS honours bg/fg without system overrides."""
    bg = IBM_BLUE if primary else IBM_GRAY_60
    fg = IBM_WHITE if primary else SIDEBAR_BG
    hover_bg = IBM_BLUE_DARK if primary else IBM_GRAY_90
    hover_fg = IBM_WHITE
    b = tk.Label(parent, text=text, font=FONT_BTN, bg=bg, fg=fg,
                 padx=16, pady=8, cursor="hand2", relief="flat", **kw)
    b.bind("<Enter>",   lambda e: b.config(bg=hover_bg, fg=hover_fg))
    b.bind("<Leave>",   lambda e: b.config(bg=bg, fg=fg))
    b.bind("<Button-1>", lambda e: cmd())
    return b


def _status_bar(parent) -> tk.Label:
    # Dark background ensures white text is always readable (>14:1 contrast)
    lbl = tk.Label(parent, text="Ready", anchor="w", font=FONT_SMALL,
                   bg=STATUS_BG, fg=STATUS_FG, padx=8, pady=5)
    return lbl


def _output_box(parent, height: int = 20) -> scrolledtext.ScrolledText:
    # White bg / near-black text: 15.3:1 contrast
    t = scrolledtext.ScrolledText(parent, font=FONT_MONO, height=height,
                                  bg=IBM_WHITE, fg=IBM_GRAY_90,
                                  bd=1, relief="solid",
                                  insertbackground=IBM_GRAY_90,
                                  state="disabled", wrap="word")
    return t


def _write(box: scrolledtext.ScrolledText, text: str, tag: str | None = None) -> None:
    box.config(state="normal")
    if tag:
        box.insert("end", text, tag)
    else:
        box.insert("end", text)
    box.see("end")
    box.config(state="disabled")


def _clear(box: scrolledtext.ScrolledText) -> None:
    box.config(state="normal")
    box.delete("1.0", "end")
    box.config(state="disabled")


def _section(parent, title: str) -> tk.LabelFrame:
    # Blue label on white bg: 4.5:1 contrast
    return tk.LabelFrame(parent, text=title, font=FONT_LABEL,
                         bg=IBM_WHITE, fg=IBM_BLUE,
                         bd=2, relief="groove", padx=12, pady=8)


def _row(parent, col: int = 0, row: int = None, pady: int = 4) -> tk.Frame:
    f = tk.Frame(parent, bg=IBM_WHITE)
    if row is not None:
        f.grid(row=row, column=col, sticky="ew", pady=pady)
    return f


# ── Background task runner ────────────────────────────────────────────────────

class _Worker(threading.Thread):
    """Run a callable in a background thread and drain results via a queue."""

    def __init__(self, fn: Callable, result_q: queue.Queue):
        super().__init__(daemon=True)
        self._fn       = fn
        self._result_q = result_q

    def run(self):
        try:
            result = self._fn()
            self._result_q.put(("ok", result))
        except SystemExit as e:
            self._result_q.put(("exit", str(e)))
        except Exception as e:  # noqa: BLE001
            self._result_q.put(("err", str(e)))


# ══════════════════════════════════════════════════════════════════════════════
# Panel base class
# ══════════════════════════════════════════════════════════════════════════════

class _Panel(tk.Frame):
    """Base class for every command panel."""

    def __init__(self, master, app: "JiraApp"):
        super().__init__(master, bg=IBM_WHITE)
        self.app    = app
        self._queue: queue.Queue = queue.Queue()
        self._build()

    def _build(self):
        """Override to populate widgets."""

    @property
    def client(self) -> JiraClient:
        return self.app.client

    @property
    def base_url(self) -> str:
        return self.app.base_url

    # ── background task plumbing ──────────────────────────────────────────────

    def _run_bg(self, fn: Callable, on_done: Callable, status_label: tk.Label | None = None):
        """Run *fn* in a thread; call *on_done(result_or_error)* on the UI thread."""
        if status_label:
            status_label.config(text="Working…", fg=IBM_BLUE)
        self.app.set_status("Working…")

        q: queue.Queue = queue.Queue()

        def _poll():
            try:
                kind, val = q.get_nowait()
                self.app.set_status("Ready")
                if status_label:
                    status_label.config(text="", fg=IBM_GRAY_60)
                on_done(kind, val)
            except queue.Empty:
                self.after(100, _poll)

        _Worker(fn, q).start()
        self.after(100, _poll)


# ══════════════════════════════════════════════════════════════════════════════
# View panel
# ══════════════════════════════════════════════════════════════════════════════

class ViewPanel(_Panel):
    def _build(self):
        tk.Label(self, text="View Issue", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self, text="Look up a single issue or browse a project.",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(anchor="w", padx=20)

        # ── Look up by key ────────────────────────────────────────────────────
        sec1 = _section(self, "Look up by key")
        sec1.pack(fill="x", padx=20, pady=(12, 0))
        r1 = tk.Frame(sec1, bg=IBM_WHITE)
        r1.pack(fill="x")
        _label(r1, "Issue key:").pack(side="left")
        self._key_entry = _entry(r1, 18)
        self._key_entry.pack(side="left", padx=(8, 12))
        _btn(r1, "Fetch", self._fetch_by_key).pack(side="left")

        # ── Browse ────────────────────────────────────────────────────────────
        sec2 = _section(self, "Browse / filter")
        sec2.pack(fill="x", padx=20, pady=(10, 0))
        g = tk.Frame(sec2, bg=IBM_WHITE)
        g.pack(fill="x")
        _label(g, "Project key:").grid(row=0, column=0, sticky="w", pady=3)
        self._proj_entry = _entry(g, 12)
        self._proj_entry.grid(row=0, column=1, sticky="w", padx=(8, 0), pady=3)
        _label(g, "Assignee:").grid(row=1, column=0, sticky="w", pady=3)
        self._asgn_entry = _entry(g, 24)
        self._asgn_entry.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=3)
        tk.Label(g, text="(email, name, or 'me')", font=FONT_SMALL,
                 bg=IBM_WHITE, fg=IBM_GRAY_60).grid(row=1, column=2, sticky="w", padx=4)
        _btn(g, "Browse", self._browse).grid(row=2, column=0, columnspan=2,
                                              sticky="w", pady=(8, 0))

        # ── Issue picker ──────────────────────────────────────────────────────
        self._pick_frame = tk.Frame(self, bg=IBM_WHITE)
        self._pick_var   = tk.StringVar()
        self._pick_list  = tk.Listbox(self._pick_frame, font=FONT_BODY, height=8,
                                      selectmode="single",
                                      activestyle="none",
                                      selectbackground=IBM_BLUE,
                                      selectforeground=IBM_WHITE,
                                      bd=1, relief="solid")
        self._pick_scroll = ttk.Scrollbar(self._pick_frame, command=self._pick_list.yview)
        self._pick_list.config(yscrollcommand=self._pick_scroll.set)
        self._pick_list.bind("<<ListboxSelect>>", self._on_pick_select)
        self._pick_list.pack(side="left", fill="both", expand=True)
        self._pick_scroll.pack(side="left", fill="y")
        self._pick_issues: list[dict] = []

        # ── Output ────────────────────────────────────────────────────────────
        tk.Label(self, text="Issue details", font=FONT_LABEL,
                 bg=IBM_WHITE, fg=IBM_GRAY_60).pack(anchor="w", padx=20, pady=(12, 0))
        self._out = _output_box(self, height=18)
        self._out.pack(fill="both", expand=True, padx=20, pady=(4, 12))
        self._out.tag_config("key",    foreground=IBM_BLUE, font=(*FONT_MONO[:2], "bold"))
        self._out.tag_config("head",   foreground=IBM_GRAY_60, font=FONT_SMALL)

        self._status = tk.Label(self, text="", font=FONT_SMALL,
                                bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._status.pack(anchor="w", padx=20, pady=(0, 8))

    def _fetch_by_key(self):
        key = self._key_entry.get().strip().upper()
        if not key:
            messagebox.showwarning("Missing key", "Please enter an issue key.", parent=self)
            return
        _clear(self._out)

        def _do():
            return self.client.get(
                f"/issue/{key}",
                params={"fields": "summary,status,priority,assignee,reporter,description,comment"}
            )

        def _done(kind, val):
            if kind == "ok":
                _write(self._out, _fmt_issue(val))
            else:
                messagebox.showerror("Error", val, parent=self)

        self._run_bg(_do, _done, self._status)

    def _browse(self):
        project  = self._proj_entry.get().strip().upper()
        assignee = self._asgn_entry.get().strip()

        jql_parts: list[str] = []
        if project:
            jql_parts.append(f"project = {project}")
        if assignee:
            if assignee.lower() == "me":
                jql_parts.append("assignee = currentUser()")
            else:
                jql_parts.append(
                    f'assignee in membersOf("{assignee}") OR assignee = "{assignee}"'
                )
        jql_parts.append("ORDER BY updated DESC")
        jql = (
            " AND ".join(jql_parts[:-1]) + " " + jql_parts[-1]
            if len(jql_parts) > 1 else jql_parts[0]
        )

        def _do():
            return self.client.post("/search/jql", {
                "jql":        jql,
                "fields":     ["summary", "status", "priority", "assignee", "reporter",
                               "description", "comment"],
                "maxResults": 25,
            })

        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            issues = val.get("issues", [])
            total  = val.get("total", 0)
            if not issues:
                messagebox.showinfo("No results", "No issues matched your filters.", parent=self)
                return
            self._pick_issues = issues
            self._pick_list.delete(0, "end")
            for iss in issues:
                f      = iss.get("fields", {})
                status = _field(f, "status", "name")
                summ   = _field(f, "summary")[:60]
                self._pick_list.insert("end", f"{iss['key']}  [{status}]  {summ}")
            # show picker
            self._pick_frame.pack(fill="x", padx=20, pady=(10, 0))
            if total > len(issues):
                self._status.config(
                    text=f"{total - len(issues)} more results — narrow your filters.",
                    fg=IBM_ORANGE
                )

        self._run_bg(_do, _done, self._status)

    def _on_pick_select(self, _event=None):
        sel = self._pick_list.curselection()
        if not sel:
            return
        issue = self._pick_issues[sel[0]]
        _clear(self._out)

        def _do():
            return self.client.get(
                f"/issue/{issue['key']}",
                params={"fields": "summary,status,priority,assignee,reporter,description,comment"}
            )

        def _done(kind, val):
            if kind == "ok":
                _write(self._out, _fmt_issue(val))
            else:
                messagebox.showerror("Error", val, parent=self)

        self._run_bg(_do, _done, self._status)


# ══════════════════════════════════════════════════════════════════════════════
# Create panel
# ══════════════════════════════════════════════════════════════════════════════

class CreatePanel(_Panel):
    def _build(self):
        tk.Label(self, text="Create Issue", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self, text="Fill in the fields below and click Create.",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(anchor="w", padx=20)

        form = tk.Frame(self, bg=IBM_WHITE)
        form.pack(fill="x", padx=20, pady=12)
        form.columnconfigure(1, weight=1)

        def _row(label: str, row: int):
            tk.Label(form, text=label, font=FONT_LABEL,
                     bg=IBM_WHITE, fg=IBM_GRAY_90, anchor="e", width=14).grid(
                row=row, column=0, sticky="e", pady=4, padx=(0, 8))

        _row("Project key *", 0);  self._proj   = _entry(form, 14);  self._proj.grid(row=0, column=1, sticky="w", pady=4)
        _row("Issue type *",  1);  self._type_var = tk.StringVar()
        self._type_cb = ttk.Combobox(form, textvariable=self._type_var, state="readonly",
                                     font=FONT_BODY, width=24)
        self._type_cb.grid(row=1, column=1, sticky="w", pady=4)
        _btn(form, "Load types", self._load_types, primary=False).grid(
            row=0, column=2, padx=(8, 0), pady=4)

        _row("Summary *",     2);  self._summ   = _entry(form, 48);  self._summ.grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)
        _row("Description",   3)
        self._desc = _text_area(form, height=5, width=50)
        self._desc.grid(row=3, column=1, columnspan=2, sticky="ew", pady=4)

        _row("Assignee",      4)
        r4 = tk.Frame(form, bg=IBM_WHITE); r4.grid(row=4, column=1, sticky="w", pady=4)
        self._asgn_q = _entry(r4, 24); self._asgn_q.pack(side="left")
        _btn(r4, "Search", self._search_assignee, primary=False).pack(side="left", padx=(6, 0))
        self._asgn_lbl = tk.Label(r4, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GREEN)
        self._asgn_lbl.pack(side="left", padx=6)
        self._asgn_id: str | None = None

        _row("Priority",      5)
        self._prio_var = tk.StringVar()
        self._prio_cb  = ttk.Combobox(form, textvariable=self._prio_var, state="readonly",
                                      font=FONT_BODY, width=18)
        self._prio_cb.grid(row=5, column=1, sticky="w", pady=4)

        _row("Due date",      6)
        r6 = tk.Frame(form, bg=IBM_WHITE); r6.grid(row=6, column=1, sticky="w", pady=4)
        self._due = _entry(r6, 18); self._due.pack(side="left")
        tk.Label(r6, text="e.g. tomorrow, next Friday, 2025-12-01",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(side="left", padx=6)

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(anchor="w", padx=20, pady=(4, 12))
        _btn(btn_row, "Create Issue", self._create).pack(side="left")
        self._status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._status.pack(side="left", padx=12)

        self._out = _output_box(self, height=6)
        self._out.pack(fill="x", padx=20, pady=(0, 12))

        self._issue_types: list[dict] = []
        self._priorities:  list[dict] = []
        self._load_priorities()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _load_types(self):
        pk = self._proj.get().strip().upper()
        if not pk:
            messagebox.showwarning("Missing", "Enter a project key first.", parent=self)
            return
        def _do():
            return self.client.get(f"/issue/createmeta/{pk}/issuetypes")
        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            self._issue_types = val.get("issueTypes", [])
            self._type_cb["values"] = [t["name"] for t in self._issue_types]
            if self._issue_types:
                self._type_cb.current(0)
        self._run_bg(_do, _done, self._status)

    def _load_priorities(self):
        def _do():
            return self.client.get("/priority")
        def _done(kind, val):
            if kind == "ok":
                self._priorities = val if isinstance(val, list) else []
                self._prio_cb["values"] = ["(none)"] + [p["name"] for p in self._priorities]
                self._prio_cb.current(0)
        self._run_bg(_do, _done)

    def _search_assignee(self):
        q = self._asgn_q.get().strip()
        if q.lower() == "me":
            def _do():
                return self.client.get("/myself")
            def _done(kind, val):
                if kind == "ok":
                    self._asgn_id = val["accountId"]
                    self._asgn_lbl.config(text=f"✓ {val.get('displayName', 'me')}", fg=IBM_GREEN)
            self._run_bg(_do, _done)
            return
        if not q:
            return
        def _do():
            return self.client.get("/user/search", params={"query": q, "maxResults": 10})
        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            users = val if isinstance(val, list) else []
            if not users:
                messagebox.showinfo("Not found", "No users matched that query.", parent=self)
                return
            _UserPickerDialog(self, users, self._on_assignee_picked)
        self._run_bg(_do, _done)

    def _on_assignee_picked(self, user: dict):
        self._asgn_id = user["accountId"]
        self._asgn_lbl.config(text=f"✓ {user.get('displayName', '')}", fg=IBM_GREEN)

    def _create(self):
        pk   = self._proj.get().strip().upper()
        summ = self._summ.get().strip()
        if not pk or not summ:
            messagebox.showwarning("Missing fields", "Project key and Summary are required.", parent=self)
            return
        if not self._issue_types:
            messagebox.showwarning("No issue types", "Click 'Load types' first.", parent=self)
            return
        sel_name = self._type_var.get()
        sel_type = next((t for t in self._issue_types if t["name"] == sel_name), None)
        if not sel_type:
            messagebox.showwarning("No type selected", "Select an issue type.", parent=self)
            return

        fields: dict = {
            "project":   {"key": pk},
            "issuetype": {"id": sel_type["id"]},
            "summary":   summ,
        }
        raw_desc = self._desc.get("1.0", "end").strip()
        if raw_desc:
            fields["description"] = text_to_adf(raw_desc)
        if self._asgn_id:
            fields["assignee"] = {"accountId": self._asgn_id}
        prio_name = self._prio_var.get()
        if prio_name and prio_name != "(none)":
            fields["priority"] = {"name": prio_name}
        raw_due = self._due.get().strip()
        if raw_due:
            parsed = parse_due_date(raw_due)
            if not parsed:
                messagebox.showwarning("Bad date", f"Could not parse date: {raw_due!r}", parent=self)
                return
            fields["duedate"] = parsed

        def _do():
            return self.client.post("/issue", {"fields": fields})
        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            new_key = val.get("key", "?")
            url = f"{self.base_url}/browse/{new_key}"
            _clear(self._out)
            _write(self._out, f"✓ Created:  {new_key}\n{url}\n")
            self._status.config(text=f"✓ Created {new_key}", fg=IBM_GREEN)
        self._run_bg(_do, _done, self._status)


# ══════════════════════════════════════════════════════════════════════════════
# Update panel
# ══════════════════════════════════════════════════════════════════════════════

class UpdatePanel(_Panel):
    def _build(self):
        tk.Label(self, text="Update Issue", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)

        # issue selector row
        sel = tk.Frame(self, bg=IBM_WHITE)
        sel.pack(fill="x", padx=20, pady=8)
        _label(sel, "Issue key:").pack(side="left")
        self._key_e = _entry(sel, 16)
        self._key_e.pack(side="left", padx=(8, 8))
        _btn(sel, "Load", self._load_issue).pack(side="left")
        self._load_status = tk.Label(sel, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._load_status.pack(side="left", padx=8)

        # current issue display
        self._issue_info = tk.Label(self, text="", font=FONT_SMALL,
                                    bg=IBM_BLUE_PALE, fg=IBM_GRAY_90,
                                    anchor="w", justify="left", padx=12, pady=8)

        # edit fields
        form = tk.Frame(self, bg=IBM_WHITE)
        form.pack(fill="x", padx=20, pady=4)
        form.columnconfigure(1, weight=1)

        def _lbl(txt, row):
            tk.Label(form, text=txt, font=FONT_LABEL, bg=IBM_WHITE, fg=IBM_GRAY_90,
                     anchor="e", width=16).grid(row=row, column=0, sticky="e", pady=4, padx=(0, 8))

        _lbl("New summary",  0); self._summ_e = _entry(form, 50); self._summ_e.grid(row=0, column=1, columnspan=2, sticky="ew", pady=4)
        _lbl("New description", 1)
        self._desc_e = _text_area(form, height=4, width=52)
        self._desc_e.grid(row=1, column=1, columnspan=2, sticky="ew", pady=4)

        _lbl("Assignee", 2)
        r2 = tk.Frame(form, bg=IBM_WHITE); r2.grid(row=2, column=1, sticky="w", pady=4)
        self._asgn_q2 = _entry(r2, 22); self._asgn_q2.pack(side="left")
        _btn(r2, "Search", self._search_assignee2, primary=False).pack(side="left", padx=4)
        self._asgn_lbl2 = tk.Label(r2, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GREEN)
        self._asgn_lbl2.pack(side="left", padx=4)
        self._asgn_id2: str | None = None

        _lbl("Priority", 3)
        self._prio_var2 = tk.StringVar()
        self._prio_cb2  = ttk.Combobox(form, textvariable=self._prio_var2, state="readonly",
                                       font=FONT_BODY, width=20)
        self._prio_cb2.grid(row=3, column=1, sticky="w", pady=4)

        _lbl("Due date", 4)
        r4 = tk.Frame(form, bg=IBM_WHITE); r4.grid(row=4, column=1, sticky="w", pady=4)
        self._due_e = _entry(r4, 18); self._due_e.pack(side="left")
        tk.Label(r4, text="e.g. tomorrow, next Friday, 2025-12-01",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(side="left", padx=6)

        _lbl("Status", 5)
        self._trans_var = tk.StringVar()
        self._trans_cb  = ttk.Combobox(form, textvariable=self._trans_var, state="readonly",
                                       font=FONT_BODY, width=24)
        self._trans_cb.grid(row=5, column=1, sticky="w", pady=4)

        _lbl("Add comment", 6)
        self._comment_e = _text_area(form, height=3, width=52)
        self._comment_e.grid(row=6, column=1, columnspan=2, sticky="ew", pady=4)

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(anchor="w", padx=20, pady=(4, 12))
        _btn(btn_row, "Apply Changes", self._apply).pack(side="left")
        self._apply_status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._apply_status.pack(side="left", padx=12)

        self._issue_key: str = ""
        self._transitions: list[dict] = []
        self._load_priorities()

    def _load_priorities(self):
        def _do():   return self.client.get("/priority")
        def _done(kind, val):
            if kind == "ok":
                prios = val if isinstance(val, list) else []
                self._prio_cb2["values"] = ["(unchanged)"] + [p["name"] for p in prios]
                self._prio_cb2.current(0)
        self._run_bg(_do, _done)

    def _load_issue(self):
        key = self._key_e.get().strip().upper()
        if not key:
            return
        self._issue_key = key

        def _do():
            issue = self.client.get(
                f"/issue/{key}",
                params={"fields": "summary,status,priority,assignee,reporter,description,comment"}
            )
            trans = self.client.get(f"/issue/{key}/transitions")
            return issue, trans

        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            issue, trans_data = val
            f     = issue.get("fields", {})
            info  = (
                f"  {key}  ·  {_field(f, 'summary')}  ·  "
                f"Status: {_field(f, 'status', 'name')}  ·  "
                f"Assignee: {_field(f, 'assignee', 'displayName', default='Unassigned')}"
            )
            self._issue_info.config(text=info)
            self._issue_info.pack(fill="x", padx=20, pady=(0, 8))
            self._transitions = trans_data.get("transitions", [])
            self._trans_cb["values"] = ["(no change)"] + [t["name"] for t in self._transitions]
            self._trans_cb.current(0)
            self._load_status.config(text="✓ Loaded", fg=IBM_GREEN)

        self._run_bg(_do, _done, self._load_status)

    def _search_assignee2(self):
        q = self._asgn_q2.get().strip()
        if q.lower() == "me":
            def _do():  return self.client.get("/myself")
            def _done(kind, val):
                if kind == "ok":
                    self._asgn_id2 = val["accountId"]
                    self._asgn_lbl2.config(text=f"✓ {val.get('displayName', 'me')}", fg=IBM_GREEN)
            self._run_bg(_do, _done)
            return
        if not q: return
        def _do():  return self.client.get("/user/search", params={"query": q, "maxResults": 10})
        def _done(kind, val):
            if kind != "ok":
                messagebox.showerror("Error", val, parent=self)
                return
            users = val if isinstance(val, list) else []
            if not users:
                messagebox.showinfo("Not found", "No users matched.", parent=self)
                return
            _UserPickerDialog(self, users,
                              lambda u: (setattr(self, "_asgn_id2", u["accountId"]) or
                                         self._asgn_lbl2.config(text=f"✓ {u.get('displayName', '')}", fg=IBM_GREEN)))
        self._run_bg(_do, _done)

    def _apply(self):
        if not self._issue_key:
            messagebox.showwarning("No issue", "Load an issue first.", parent=self)
            return

        key       = self._issue_key
        f_changes: dict = {}
        new_summ  = self._summ_e.get().strip()
        if new_summ:
            f_changes["summary"] = new_summ
        new_desc = self._desc_e.get("1.0", "end").strip()
        if new_desc:
            f_changes["description"] = text_to_adf(new_desc)
        if self._asgn_id2:
            f_changes["assignee"] = {"accountId": self._asgn_id2}
        prio_name = self._prio_var2.get()
        if prio_name and prio_name != "(unchanged)":
            f_changes["priority"] = {"name": prio_name}
        raw_due = self._due_e.get().strip()
        if raw_due:
            parsed = parse_due_date(raw_due)
            if not parsed:
                messagebox.showwarning("Bad date", f"Could not parse: {raw_due!r}", parent=self)
                return
            f_changes["duedate"] = parsed

        trans_name   = self._trans_var.get()
        pending_trans = next((t for t in self._transitions if t["name"] == trans_name), None)

        comment_text = self._comment_e.get("1.0", "end").strip()

        if not f_changes and not pending_trans and not comment_text:
            messagebox.showinfo("Nothing to do", "No changes were staged.", parent=self)
            return

        def _do():
            if f_changes:
                self.client.put(f"/issue/{key}", {"fields": f_changes})
            if pending_trans:
                self.client.post(f"/issue/{key}/transitions",
                                 {"transition": {"id": pending_trans["id"]}})
            if comment_text:
                self.client.post(f"/issue/{key}/comment",
                                 {"body": text_to_adf(comment_text)})
            return "done"

        def _done(kind, val):
            if kind == "ok":
                self._apply_status.config(text=f"✓ {key} updated", fg=IBM_GREEN)
            else:
                messagebox.showerror("Error", val, parent=self)

        self._run_bg(_do, _done, self._apply_status)


# ══════════════════════════════════════════════════════════════════════════════
# Sync panel
# ══════════════════════════════════════════════════════════════════════════════

class SyncPanel(_Panel):
    def _build(self):
        tk.Label(self, text="Sync  ·  Jira ↔ GHE", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self, text="Copies new comments between a linked Jira issue and its GHE counterpart.",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(anchor="w", padx=20)

        sel = tk.Frame(self, bg=IBM_WHITE)
        sel.pack(fill="x", padx=20, pady=12)
        _label(sel, "Jira issue key:").pack(side="left")
        self._key_e = _entry(sel, 16)
        self._key_e.pack(side="left", padx=(8, 8))
        tk.Label(sel, text="(must have [#NNN] suffix linking it to GHE)",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(side="left")

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(anchor="w", padx=20, pady=(0, 12))
        _btn(btn_row, "Run Sync", self._run_sync).pack(side="left")
        self._status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._status.pack(side="left", padx=12)

        tk.Label(self, text="Output", font=FONT_LABEL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(
            anchor="w", padx=20)
        self._out = _output_box(self, height=22)
        self._out.pack(fill="both", expand=True, padx=20, pady=(4, 12))

    def _run_sync(self):
        key = self._key_e.get().strip().upper()
        if not key:
            messagebox.showwarning("Missing key", "Enter a Jira issue key.", parent=self)
            return

        # Capture CLI output by redirecting stdout
        buf = io.StringIO()

        def _do():
            import sys as _sys
            from jira_proj.commands.sync import cmd_sync
            old_stdout = _sys.stdout
            old_stdin  = _sys.stdin
            _sys.stdout = buf
            # Patch input() so confirm() returns True automatically
            _sys.stdin  = _AutoInput("y")
            try:
                # Pre-set the issue key so the CLI doesn't prompt
                import unittest.mock as _mock
                with _mock.patch("jira_proj.commands.helpers.prompt_issue_key", return_value=key), \
                     _mock.patch("jira_proj.commands.helpers.browse_issues",   return_value=key), \
                     _mock.patch("jira_proj.commands.sync.prompt_issue_key",   return_value=key), \
                     _mock.patch("jira_proj.commands.sync.browse_issues",      return_value=key), \
                     _mock.patch("builtins.input", side_effect=_input_side_effect(key)):
                    cmd_sync(self.client, self.base_url)
            finally:
                _sys.stdout = old_stdout
                _sys.stdin  = old_stdin
            return buf.getvalue()

        def _done(kind, val):
            _clear(self._out)
            if kind == "ok":
                _write(self._out, _strip_ansi(val))
                self._status.config(text="✓ Done", fg=IBM_GREEN)
            else:
                _write(self._out, f"Error: {val}\n")
                self._status.config(text="Error", fg=IBM_RED)

        self._run_bg(_do, _done, self._status)


# ══════════════════════════════════════════════════════════════════════════════
# Summary panel
# ══════════════════════════════════════════════════════════════════════════════

class SummaryPanel(_Panel):
    def _build(self):
        tk.Label(self, text="AI Summary", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self, text="Requires WATSONX_API_KEY and WATSONX_PROJECT_ID to be set.",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(anchor="w", padx=20)

        sel = tk.Frame(self, bg=IBM_WHITE)
        sel.pack(fill="x", padx=20, pady=12)
        _label(sel, "Jira issue key:").pack(side="left")
        self._key_e = _entry(sel, 16)
        self._key_e.pack(side="left", padx=(8, 8))

        src_frame = tk.Frame(self, bg=IBM_WHITE)
        src_frame.pack(anchor="w", padx=20, pady=(0, 8))
        self._src = tk.StringVar(value="jira")
        for val, lbl in [("jira", "Jira only"), ("pair", "Linked pair (Jira + GHE)")]:
            tk.Radiobutton(src_frame, text=lbl, variable=self._src, value=val,
                           font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_90,
                           activebackground=IBM_WHITE, selectcolor=IBM_WHITE).pack(side="left", padx=(0, 12))

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(anchor="w", padx=20, pady=(0, 12))
        _btn(btn_row, "Generate Summary", self._run).pack(side="left")
        self._status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._status.pack(side="left", padx=12)

        tk.Label(self, text="Summary", font=FONT_LABEL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(
            anchor="w", padx=20)
        self._out = _output_box(self, height=24)
        self._out.pack(fill="both", expand=True, padx=20, pady=(4, 12))

    def _run(self):
        key = self._key_e.get().strip().upper()
        if not key:
            messagebox.showwarning("Missing key", "Enter a Jira issue key.", parent=self)
            return

        buf = io.StringIO()

        def _do():
            import sys as _sys
            from jira_proj.commands.summary import cmd_summary
            old_stdout = _sys.stdout
            _sys.stdout = buf
            try:
                with _mock_input_for_summary(key, self._src.get()):
                    cmd_summary(self.client, self.base_url)
            finally:
                _sys.stdout = old_stdout
            return buf.getvalue()

        def _done(kind, val):
            _clear(self._out)
            if kind == "ok":
                _write(self._out, _strip_ansi(val))
                self._status.config(text="✓ Done", fg=IBM_GREEN)
            else:
                _write(self._out, f"Error: {val}\n")
                self._status.config(text="Error", fg=IBM_RED)

        self._run_bg(_do, _done, self._status)


# ══════════════════════════════════════════════════════════════════════════════
# Convert panel
# ══════════════════════════════════════════════════════════════════════════════

class ConvertPanel(_Panel):
    def _build(self):
        tk.Label(self, text="Convert  ·  GHE ↔ Jira", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self, text="Import a GHE issue into Jira, or export a Jira issue to GHE. "
                            "Both sides will be cross-linked.",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60, wraplength=560, justify="left"
                 ).pack(anchor="w", padx=20)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=20, pady=12)

        self._import_tab = tk.Frame(nb, bg=IBM_WHITE, padx=12, pady=12)
        self._export_tab = tk.Frame(nb, bg=IBM_WHITE, padx=12, pady=12)
        nb.add(self._import_tab, text="  Import GHE → Jira  ")
        nb.add(self._export_tab, text="  Export Jira → GHE  ")

        self._build_import(self._import_tab)
        self._build_export(self._export_tab)

    # ── Import tab ────────────────────────────────────────────────────────────

    def _build_import(self, p):
        _label(p, "GHE issue number:").grid(row=0, column=0, sticky="e", pady=4, padx=(0, 8))
        self._ghe_num = _entry(p, 12); self._ghe_num.grid(row=0, column=1, sticky="w", pady=4)

        _label(p, "Jira project key:").grid(row=1, column=0, sticky="e", pady=4, padx=(0, 8))
        self._imp_proj = _entry(p, 14); self._imp_proj.grid(row=1, column=1, sticky="w", pady=4)
        _btn(p, "Load issue types", self._imp_load_types, primary=False).grid(
            row=1, column=2, sticky="w", padx=4, pady=4)

        _label(p, "Issue type:").grid(row=2, column=0, sticky="e", pady=4, padx=(0, 8))
        self._imp_type_var = tk.StringVar()
        self._imp_type_cb  = ttk.Combobox(p, textvariable=self._imp_type_var, state="readonly",
                                          font=FONT_BODY, width=22)
        self._imp_type_cb.grid(row=2, column=1, sticky="w", pady=4)
        self._imp_types: list[dict] = []

        btn_row = tk.Frame(p, bg=IBM_WHITE)
        btn_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(12, 0))
        _btn(btn_row, "Import", self._do_import).pack(side="left")
        self._imp_status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._imp_status.pack(side="left", padx=12)

        self._imp_out = _output_box(p, height=10)
        self._imp_out.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    def _imp_load_types(self):
        pk = self._imp_proj.get().strip().upper()
        if not pk: return
        def _do():   return self.client.get(f"/issue/createmeta/{pk}/issuetypes")
        def _done(kind, val):
            if kind != "ok": messagebox.showerror("Error", val, parent=self); return
            self._imp_types = val.get("issueTypes", [])
            self._imp_type_cb["values"] = [t["name"] for t in self._imp_types]
            if self._imp_types: self._imp_type_cb.current(0)
        self._run_bg(_do, _done, self._imp_status)

    def _do_import(self):
        num_str  = self._ghe_num.get().strip()
        pk       = self._imp_proj.get().strip().upper()
        type_name = self._imp_type_var.get()
        if not num_str.isdigit() or not pk or not type_name:
            messagebox.showwarning("Missing fields",
                                   "GHE number, project key and issue type are all required.",
                                   parent=self)
            return
        gh_num   = int(num_str)
        sel_type = next((t for t in self._imp_types if t["name"] == type_name), None)
        if not sel_type: return

        from jira_proj.integrations.ghe import ghe_fetch_issue, ghe_update_issue_title

        def _do():
            gh = ghe_fetch_issue(gh_num)
            gh_title  = gh.get("title", "")
            gh_body   = gh.get("body") or ""
            gh_url    = gh.get("html_url", f"https://github.ibm.com/DataStage/tracker/issues/{gh_num}")
            backlink  = f"\n\n---\n_Imported from GitHub: {gh_url}_"
            desc_text = (gh_body + backlink) if gh_body else f"_Imported from GitHub: {gh_url}_"
            fields = {
                "project":     {"key": pk},
                "issuetype":   {"id": sel_type["id"]},
                "summary":     gh_title,
                "description": text_to_adf(desc_text),
            }
            result  = self.client.post("/issue", {"fields": fields})
            new_key = result.get("key", "?")
            new_jira_sum = f"{gh_title} [#{gh_num}]" if f"[#{gh_num}]" not in gh_title else gh_title
            new_gh_title = f"{gh_title} [{new_key}]" if f"[{new_key}]" not in gh_title else gh_title
            self.client.put(f"/issue/{new_key}", {"fields": {"summary": new_jira_sum}})
            try:
                ghe_update_issue_title(gh_num, new_gh_title)
            except Exception:
                pass
            return new_key

        def _done(kind, val):
            _clear(self._imp_out)
            if kind == "ok":
                _write(self._imp_out, f"✓ Created: {val}\n{self.base_url}/browse/{val}\n")
                self._imp_status.config(text=f"✓ {val}", fg=IBM_GREEN)
            else:
                _write(self._imp_out, f"Error: {val}\n")
                self._imp_status.config(text="Error", fg=IBM_RED)

        self._run_bg(_do, _done, self._imp_status)

    # ── Export tab ────────────────────────────────────────────────────────────

    def _build_export(self, p):
        _label(p, "Jira issue key:").grid(row=0, column=0, sticky="e", pady=4, padx=(0, 8))
        self._exp_key = _entry(p, 16); self._exp_key.grid(row=0, column=1, sticky="w", pady=4)

        btn_row = tk.Frame(p, bg=IBM_WHITE)
        btn_row.grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 0))
        _btn(btn_row, "Export to GHE", self._do_export).pack(side="left")
        self._exp_status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._exp_status.pack(side="left", padx=12)

        self._exp_out = _output_box(p, height=10)
        self._exp_out.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def _do_export(self):
        key = self._exp_key.get().strip().upper()
        if not key:
            messagebox.showwarning("Missing key", "Enter a Jira issue key.", parent=self)
            return

        from jira_proj.integrations.ghe import ghe_create_issue, ghe_update_issue_title, _GHE_BASE, _GHE_OWNER, _GHE_REPO

        def _do():
            issue      = self.client.get(f"/issue/{key}", params={"fields": "summary,description"})
            jira_sum   = issue.get("fields", {}).get("summary", "")
            jira_desc  = adf_to_text(issue.get("fields", {}).get("description")).strip()
            backlink   = f"\n\n---\n_Exported from Jira: {self.base_url}/browse/{key}_"
            gh_body    = (jira_desc + backlink) if jira_desc else f"_Exported from Jira: {self.base_url}/browse/{key}_"
            gh_issue   = ghe_create_issue(jira_sum, gh_body)
            gh_number  = gh_issue.get("number", 0)
            gh_url     = gh_issue.get("html_url",
                         f"{_GHE_BASE}/api/v3/repos/{_GHE_OWNER}/{_GHE_REPO}/issues/{gh_number}")
            new_jira_sum = f"{jira_sum} [#{gh_number}]" if f"[#{gh_number}]" not in jira_sum else jira_sum
            new_gh_title = f"{jira_sum} [{key}]"        if f"[{key}]"        not in jira_sum else jira_sum
            self.client.put(f"/issue/{key}", {"fields": {"summary": new_jira_sum}})
            try:
                ghe_update_issue_title(gh_number, new_gh_title)
            except Exception:
                pass
            return gh_number, gh_url

        def _done(kind, val):
            _clear(self._exp_out)
            if kind == "ok":
                num, url = val
                _write(self._exp_out, f"✓ Created GHE #{num}\n{url}\n")
                self._exp_status.config(text=f"✓ GHE #{num}", fg=IBM_GREEN)
            else:
                _write(self._exp_out, f"Error: {val}\n")
                self._exp_status.config(text="Error", fg=IBM_RED)

        self._run_bg(_do, _done, self._exp_status)


# ══════════════════════════════════════════════════════════════════════════════
# Bulk Create panel
# ══════════════════════════════════════════════════════════════════════════════

class BulkCreatePanel(_Panel):
    def _build(self):
        tk.Label(self, text="Bulk Create", font=FONT_TITLE,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(anchor="w", pady=(16, 4), padx=20)
        tk.Label(self,
                 text="Upload a CSV file to create multiple issues at once.\n"
                      "Required columns: project_key, issue_type, summary\n"
                      "Optional columns: description, assignee, priority, due_date",
                 font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60, justify="left"
                 ).pack(anchor="w", padx=20)

        row = tk.Frame(self, bg=IBM_WHITE)
        row.pack(fill="x", padx=20, pady=12)
        _label(row, "CSV file:").pack(side="left")
        self._path_e = _entry(row, 36)
        self._path_e.pack(side="left", padx=(8, 8))
        _btn(row, "Browse…", self._pick_file, primary=False).pack(side="left")

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(anchor="w", padx=20, pady=(0, 12))
        _btn(btn_row, "Create All", self._run).pack(side="left")
        self._status = tk.Label(btn_row, text="", font=FONT_SMALL, bg=IBM_WHITE, fg=IBM_GRAY_60)
        self._status.pack(side="left", padx=12)

        tk.Label(self, text="Output", font=FONT_LABEL, bg=IBM_WHITE, fg=IBM_GRAY_60).pack(
            anchor="w", padx=20)
        self._out = _output_box(self, height=22)
        self._out.pack(fill="both", expand=True, padx=20, pady=(4, 12))

    def _pick_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if path:
            self._path_e.delete(0, "end")
            self._path_e.insert(0, path)

    def _run(self):
        path = self._path_e.get().strip()
        if not path:
            messagebox.showwarning("Missing path", "Select a CSV file.", parent=self)
            return

        from jira_proj.commands.create import _collect_issues_csv

        def _do():
            issues, errors = _collect_issues_csv(self.client, path)
            if not issues:
                return {"created": [], "errors": errors}
            created = []
            _META = {"_type_name", "_assignee_display"}
            for entry in issues:
                fields = {k: v for k, v in entry.items() if k not in _META}
                result = self.client.post("/issue", {"fields": fields})
                created.append(result.get("key", "?"))
            return {"created": created, "errors": errors}

        def _done(kind, val):
            _clear(self._out)
            if kind != "ok":
                _write(self._out, f"Error: {val}\n")
                self._status.config(text="Error", fg=IBM_RED)
                return
            for key in val["created"]:
                _write(self._out, f"✓  {key}  {self.base_url}/browse/{key}\n")
            for err in val["errors"]:
                _write(self._out, f"⚠  {err}\n")
            self._status.config(
                text=f"✓ {len(val['created'])} created, {len(val['errors'])} warning(s)",
                fg=IBM_GREEN if not val["errors"] else IBM_ORANGE,
            )

        self._run_bg(_do, _done, self._status)


# ══════════════════════════════════════════════════════════════════════════════
# User picker dialog
# ══════════════════════════════════════════════════════════════════════════════

class _UserPickerDialog(tk.Toplevel):
    def __init__(self, parent, users: list[dict], on_pick: Callable):
        super().__init__(parent)
        self.title("Select user")
        self.configure(bg=IBM_WHITE)
        self.resizable(False, False)
        self._on_pick = on_pick

        tk.Label(self, text="Select a user:", font=FONT_LABEL,
                 bg=IBM_WHITE, fg=IBM_GRAY_90).pack(padx=16, pady=(12, 4), anchor="w")

        lb_frame = tk.Frame(self, bg=IBM_WHITE)
        lb_frame.pack(padx=16, fill="x")
        self._lb = tk.Listbox(lb_frame, font=FONT_BODY, height=min(len(users), 8),
                              selectmode="single", activestyle="none",
                              selectbackground=IBM_BLUE, selectforeground=IBM_WHITE,
                              bd=1, relief="solid")
        self._users = users
        for u in users:
            self._lb.insert("end", f"{u.get('displayName', '?')}   {u.get('emailAddress', '')}")
        self._lb.pack(side="left", fill="x", expand=True)

        btn_row = tk.Frame(self, bg=IBM_WHITE)
        btn_row.pack(padx=16, pady=12, anchor="e")
        _btn(btn_row, "Select", self._select).pack(side="left", padx=(0, 6))
        _btn(btn_row, "Cancel", self.destroy, primary=False).pack(side="left")
        self.grab_set()

    def _select(self):
        sel = self._lb.curselection()
        if not sel:
            return
        self._on_pick(self._users[sel[0]])
        self.destroy()


# ══════════════════════════════════════════════════════════════════════════════
# ANSI-strip helper
# ══════════════════════════════════════════════════════════════════════════════

import re as _re_ansi

_ANSI_RE = _re_ansi.compile(r'\x1b\[[0-9;]*m')

def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


# ══════════════════════════════════════════════════════════════════════════════
# Input-mocking helpers for panels that delegate to CLI command functions
# ══════════════════════════════════════════════════════════════════════════════

class _AutoInput:
    """Fake stdin that always returns a given value."""
    def __init__(self, value: str = "y"):
        self._value = value
    def readline(self):
        return self._value + "\n"
    def read(self, n=-1):
        return self._value


def _input_side_effect(issue_key: str):
    """Returns a side_effect callable for unittest.mock that feeds pre-baked answers."""
    _answers = iter([
        "1",        # "enter key directly"
        issue_key,  # the issue key itself
        "y",        # confirm
    ])
    def _fn(prompt_str=""):
        try:
            return next(_answers)
        except StopIteration:
            return "y"
    return _fn


def _mock_input_for_summary(issue_key: str, mode: str):
    """Context manager that patches input() for cmd_summary."""
    import unittest.mock as _mock

    mode_num = "1" if mode == "jira" else "3"
    _answers = iter([
        mode_num,   # source mode
        "1",        # enter key directly
        issue_key,  # key
    ])
    def _fn(prompt_str=""):
        try:
            return next(_answers)
        except StopIteration:
            return "y"
    return _mock.patch("builtins.input", side_effect=_fn)


# ══════════════════════════════════════════════════════════════════════════════
# Main application window
# ══════════════════════════════════════════════════════════════════════════════

class JiraApp(tk.Tk):
    """Main application window."""

    # Sidebar nav items: (label, panel_class)
    _NAV = [
        ("View",         ViewPanel),
        ("Create",       CreatePanel),
        ("Update",       UpdatePanel),
        ("Bulk Create",  BulkCreatePanel),
        ("Sync",         SyncPanel),
        ("Convert",      ConvertPanel),
        ("AI Summary",   SummaryPanel),
    ]

    def __init__(self, base_url: str, client: JiraClient):
        super().__init__()
        self.base_url = base_url
        self.client   = client

        self.title("Task Track")
        self.configure(bg=IBM_WHITE)
        self.geometry("940x720")
        self.minsize(800, 580)

        self._build_layout()
        self._panels: dict[str, _Panel] = {}
        self._active: str = ""

        # Show first panel
        self._show(self._NAV[0][0])

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_layout(self):
        # ── Topbar ────────────────────────────────────────────────────────────
        topbar = tk.Frame(self, bg=TOPBAR_BG, height=48)
        topbar.pack(fill="x", side="top")
        topbar.pack_propagate(False)
        tk.Label(topbar, text="  ◈  Task Track", font=("IBM Plex Sans", 14, "bold"),
                 bg=TOPBAR_BG, fg=IBM_WHITE).pack(side="left", padx=8, pady=8)

        self._env_label = tk.Label(
            topbar,
            text=f"  {self.base_url}",
            font=FONT_SMALL, bg=TOPBAR_BG, fg=SIDEBAR_MUTED,
        )
        self._env_label.pack(side="left", padx=8)

        # ── Body (sidebar + content) ──────────────────────────────────────────
        body = tk.Frame(self, bg=IBM_WHITE)
        body.pack(fill="both", expand=True)

        # Sidebar
        self._sidebar = tk.Frame(body, bg=SIDEBAR_BG, width=168)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        tk.Label(self._sidebar, text="COMMANDS", font=("IBM Plex Sans", 9, "bold"),
                 bg=SIDEBAR_BG, fg=SIDEBAR_MUTED, padx=16).pack(anchor="w", pady=(20, 6))

        self._nav_btns: dict[str, tk.Label] = {}
        for label, _ in self._NAV:
            b = tk.Label(
                self._sidebar, text=label, font=("IBM Plex Sans", 11),
                bg=SIDEBAR_BG, fg=SIDEBAR_TEXT,
                padx=16, pady=9, anchor="w", cursor="hand2",
            )
            b.bind("<Enter>",    lambda e, l=label: self._nav_btns[l].config(
                bg=IBM_BLUE_DARK if l != self._active else IBM_BLUE))
            b.bind("<Leave>",    lambda e, l=label: self._nav_btns[l].config(
                bg=IBM_BLUE if l == self._active else SIDEBAR_BG))
            b.bind("<Button-1>", lambda e, l=label: self._show(l))
            b.pack(fill="x")
            self._nav_btns[label] = b

        # Content area
        self._content = tk.Frame(body, bg=IBM_WHITE)
        self._content.pack(side="left", fill="both", expand=True)

        # ── Status bar ────────────────────────────────────────────────────────
        self._statusbar = _status_bar(self)
        self._statusbar.pack(fill="x", side="bottom")

    # ── Panel switching ───────────────────────────────────────────────────────

    def _show(self, label: str):
        if self._active == label:
            return

        # Highlight active nav button
        for lbl, btn in self._nav_btns.items():
            btn.config(
                bg=IBM_BLUE    if lbl == label else SIDEBAR_BG,
                fg=IBM_WHITE   if lbl == label else SIDEBAR_TEXT,
            )

        # Lazy-create panels
        if label not in self._panels:
            panel_cls = next(cls for lbl, cls in self._NAV if lbl == label)
            self._panels[label] = panel_cls(self._content, self)

        # Hide current, show new
        if self._active and self._active in self._panels:
            self._panels[self._active].pack_forget()

        self._panels[label].pack(fill="both", expand=True)
        self._active = label

    # ── Status helpers ────────────────────────────────────────────────────────

    def set_status(self, msg: str):
        self._statusbar.config(text=f"  {msg}")


# ══════════════════════════════════════════════════════════════════════════════
# Entry point
# ══════════════════════════════════════════════════════════════════════════════

def run_window():
    """Launch the desktop GUI.  Reads env vars the same way as the CLI."""
    base_url, email, token = load_env()
    client = JiraClient(base_url, email, token)
    app    = JiraApp(base_url, client)
    app.mainloop()


if __name__ == "__main__":
    run_window()
