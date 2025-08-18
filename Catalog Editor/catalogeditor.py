#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pinecone Catalog Editor (Tkinter)
- Edits grouped catalog JSON: [{"TitleID": "...", "Title": "...", "DLC":[...], "TU":[...]}]
- Also accepts a flat list and auto-groups.
- No external dependencies. Python 3 + Tkinter only.
"""
import json
import os
import sys
import time
import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
except Exception as e:
    print("Tkinter not available:", e)
    sys.exit(1)

HEX_RE = re.compile(r'^[0-9A-Fa-f]+$')

@dataclass
class CatalogEntry:
    TitleID: str
    Title: str = ""
    ContentTypeCode: str = ""
    ContentID: str = ""
    Name: str = ""
    Region: str = ""
    Archived: Optional[bool] = None
    Version: str = ""
    SHA1: str = ""
    Notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "TitleID": self.TitleID,
            "Title": self.Title,
            "ContentTypeCode": self.ContentTypeCode,
            "ContentID": self.ContentID,
            "Name": self.Name,
            "Region": self.Region,
            "Version": self.Version,
            "SHA1": self.SHA1,
            "Notes": self.Notes,
        }
        # Only include Archived if set
        if self.Archived is not None:
            d["Archived"] = bool(self.Archived)
        return d

@dataclass
class CatalogTitle:
    TitleID: str
    Title: str
    DLC: List[CatalogEntry] = field(default_factory=list)
    TU: List[CatalogEntry] = field(default_factory=list)
    Content: List[CatalogEntry] = field(default_factory=list)  # optional bucket

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "TitleID": self.TitleID,
            "Title": self.Title
        }
        if self.DLC:
            out["DLC"] = [e.to_dict() for e in self.DLC]
        if self.TU:
            out["TU"] = [e.to_dict() for e in self.TU]
        if self.Content:
            out["Content"] = [e.to_dict() for e in self.Content]
        return out

class CatalogModel:
    def __init__(self):
        self.titles: List[CatalogTitle] = []
        self.path: Optional[str] = None
        self.dirty: bool = False

    @staticmethod
    def _group_flat(flat: List[Dict[str, Any]]) -> List[CatalogTitle]:
        # Group flat entries by TitleID/Title; place by ContentTypeCode into DLC/TU/Content.
        by_tid: Dict[str, CatalogTitle] = {}
        for row in flat:
            tid = (row.get("TitleID") or "").upper()
            title = row.get("Title", "")
            ctc = row.get("ContentTypeCode", "")
            if not tid:
                # skip invalid
                continue
            if tid not in by_tid:
                by_tid[tid] = CatalogTitle(TitleID=tid, Title=title or "")
            # if current title name empty, set from row
            if not by_tid[tid].Title and title:
                by_tid[tid].Title = title
            entry = CatalogEntry(
                TitleID=tid,
                Title=by_tid[tid].Title,
                ContentTypeCode=ctc,
                ContentID=(row.get("ContentID") or "").upper(),
                Name=row.get("Name",""),
                Region=row.get("Region",""),
                Archived=row.get("Archived", None),
                Version=row.get("Version",""),
                SHA1=row.get("SHA1",""),
                Notes=row.get("Notes",""),
            )
            bucket = None
            if ctc == "00000002":
                bucket = "DLC"
            elif ctc == "000B0000":
                bucket = "TU"
            else:
                bucket = "Content"
            getattr(by_tid[tid], bucket).append(entry)
        # sort titles by Title then TitleID
        return sorted(by_tid.values(), key=lambda t: (t.Title.lower(), t.TitleID))

    def load(self, path: str):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Detect if grouped or flat
        grouped = True
        if isinstance(data, list) and data:
            sample = data[0]
            if not isinstance(sample, dict) or ("DLC" not in sample and "TU" not in sample and "Content" not in sample):
                grouped = False

        if grouped:
            titles: List[CatalogTitle] = []
            for item in data:
                tid = (item.get("TitleID") or "").upper()
                title = item.get("Title","")
                ct = CatalogTitle(TitleID=tid, Title=title)
                for key, bucket in (("DLC", ct.DLC), ("TU", ct.TU), ("Content", ct.Content)):
                    for row in item.get(key, []) or []:
                        bucket.append(CatalogEntry(
                            TitleID=(row.get("TitleID") or tid).upper(),
                            Title=row.get("Title", title),
                            ContentTypeCode=row.get("ContentTypeCode",""),
                            ContentID=(row.get("ContentID") or "").upper(),
                            Name=row.get("Name",""),
                            Region=row.get("Region",""),
                            Archived=row.get("Archived", None),
                            Version=row.get("Version",""),
                            SHA1=row.get("SHA1",""),
                            Notes=row.get("Notes",""),
                        ))
                titles.append(ct)
            self.titles = sorted(titles, key=lambda t: (t.Title.lower(), t.TitleID))
        else:
            # flat → group
            self.titles = self._group_flat(data)

        self.path = path
        self.dirty = False

    def save(self, path: Optional[str] = None):
        if path is None:
            path = self.path
        if not path:
            raise ValueError("No path to save")
        # backup
        if os.path.exists(path):
            ts = time.strftime("%Y%m%d-%H%M%S")
            bak = f"{path}.bak-{ts}"
            try:
                with open(path, "rb") as rf, open(bak, "wb") as wf:
                    wf.write(rf.read())
            except Exception as e:
                print("Backup failed:", e)
        # write pretty JSON
        data = [t.to_dict() for t in self.titles]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        self.path = path
        self.dirty = False

    def mark_dirty(self):
        self.dirty = True

class CatalogEditor(ttk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self.master = master
        self.model = CatalogModel()

        self._build_ui()
        self._bind_accels()
        self._update_title()

    def _build_ui(self):
        self.master.title("Pinecone Catalog Editor")
        self.master.geometry("1000x620")

        # Menus
        menubar = tk.Menu(self.master)
        filem = tk.Menu(menubar, tearoff=False)
        filem.add_command(label="Open…", accelerator="Ctrl+O", command=self.action_open)
        filem.add_command(label="Save", accelerator="Ctrl+S", command=self.action_save)
        filem.add_command(label="Save As…", accelerator="Ctrl+Shift+S", command=self.action_save_as)
        filem.add_separator()
        filem.add_command(label="Exit", command=self.action_exit)
        menubar.add_cascade(label="File", menu=filem)

        toolsm = tk.Menu(menubar, tearoff=False)
        toolsm.add_command(label="Validate ContentIDs", command=self.action_validate)
        toolsm.add_command(label="Export Flat CSV…", command=self.action_export_csv)
        menubar.add_cascade(label="Tools", menu=toolsm)

        helpm = tk.Menu(menubar, tearoff=False)
        helpm.add_command(label="About", command=self.action_about)
        menubar.add_cascade(label="Help", menu=helpm)

        self.master.config(menu=menubar)

        # Layout: left titles, right editor
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = ttk.Frame(self)
        left.grid(row=0, column=0, sticky="nsw", padx=8, pady=8)
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        # Search + titles list
        ttk.Label(left, text="Search Titles").grid(row=0, column=0, sticky="w")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.populate_titles())
        search_e = ttk.Entry(left, textvariable=self.search_var, width=30)
        search_e.grid(row=1, column=0, sticky="we", pady=(0,6))
        left.columnconfigure(0, weight=1)

        self.titles_list = tk.Listbox(left, height=28, exportselection=False)
        self.titles_list.grid(row=2, column=0, sticky="nswe")
        self.titles_list.bind("<<ListboxSelect>>", lambda e: self.on_title_select())

        # Right: notebook for DLC/TU
        self.nb = ttk.Notebook(right)
        self.tab_dlc = ttk.Frame(self.nb)
        self.tab_tu = ttk.Frame(self.nb)
        self.nb.add(self.tab_dlc, text="DLC (00000002)")
        self.nb.add(self.tab_tu, text="Title Updates (000B0000)")
        self.nb.grid(row=0, column=0, sticky="nwe")

        # DLC list + buttons
        self._build_bucket_ui(self.tab_dlc, bucket="DLC")
        self._build_bucket_ui(self.tab_tu, bucket="TU")

        # Details form
        form = ttk.LabelFrame(right, text="Entry Details")
        form.grid(row=1, column=0, sticky="nsew", pady=(8,0))
        for i in range(4):
            form.columnconfigure(i, weight=1)

        self.var_contentid = tk.StringVar()
        self.var_name = tk.StringVar()
        self.var_region = tk.StringVar()
        self.var_version = tk.StringVar()
        self.var_sha1 = tk.StringVar()
        self.var_notes = tk.StringVar()
        self.var_archived = tk.BooleanVar(value=False)
        self.var_ctc = tk.StringVar()

        row = 0
        ttk.Label(form, text="ContentID (hex):").grid(row=row, column=0, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_contentid).grid(row=row, column=1, sticky="we", padx=4, pady=4)
        ttk.Label(form, text="Name:").grid(row=row, column=2, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_name).grid(row=row, column=3, sticky="we", padx=4, pady=4)

        row += 1
        ttk.Label(form, text="Region:").grid(row=row, column=0, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_region).grid(row=row, column=1, sticky="we", padx=4, pady=4)
        ttk.Label(form, text="Version:").grid(row=row, column=2, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_version).grid(row=row, column=3, sticky="we", padx=4, pady=4)

        row += 1
        ttk.Label(form, text="SHA1:").grid(row=row, column=0, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_sha1).grid(row=row, column=1, sticky="we", padx=4, pady=4)
        ttk.Label(form, text="Notes:").grid(row=row, column=2, sticky="e", padx=4, pady=4)
        ttk.Entry(form, textvariable=self.var_notes).grid(row=row, column=3, sticky="we", padx=4, pady=4)

        row += 1
        ttk.Checkbutton(form, text="Archived", variable=self.var_archived).grid(row=row, column=0, sticky="w", padx=4, pady=4)
        ttk.Label(form, text="ContentTypeCode:").grid(row=row, column=2, sticky="e", padx=4, pady=4)
        ctc_cb = ttk.Combobox(form, textvariable=self.var_ctc, values=["00000002","000B0000",""], state="readonly")
        ctc_cb.grid(row=row, column=3, sticky="we", padx=4, pady=4)

        # Detail buttons
        btns = ttk.Frame(form)
        btns.grid(row=row+1, column=0, columnspan=4, sticky="we", pady=(6,6))
        ttk.Button(btns, text="Compute SHA1 from file…", command=self.action_compute_sha1).pack(side="left", padx=4)
        ttk.Button(btns, text="Apply Changes", command=self.action_apply_changes).pack(side="left", padx=4)

        self.pack(fill="both", expand=True)

        # initial state
        self.populate_titles()

    def _build_bucket_ui(self, parent, bucket="DLC"):
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text=f"{bucket} entries").grid(row=0, column=0, sticky="w", padx=4, pady=4)
        lst = tk.Listbox(parent, height=10, exportselection=False)
        lst.grid(row=1, column=0, sticky="nwe", padx=4)
        lst.bind("<<ListboxSelect>>", lambda e, b=bucket: self.on_bucket_select(b))
        btns = ttk.Frame(parent)
        btns.grid(row=2, column=0, sticky="we", padx=4, pady=4)
        ttk.Button(btns, text="New", command=lambda b=bucket: self.action_new_entry(b)).pack(side="left", padx=2)
        ttk.Button(btns, text="Delete", command=lambda b=bucket: self.action_delete_entry(b)).pack(side="left", padx=2)
        if bucket == "DLC":
            self.lst_dlc = lst
        else:
            self.lst_tu = lst

    def _bind_accels(self):
        self.master.bind("<Control-o>", lambda e: self.action_open())
        self.master.bind("<Control-s>", lambda e: self.action_save())
        self.master.bind("<Control-S>", lambda e: self.action_save_as())  # Shift+Ctrl+S
        self.master.protocol("WM_DELETE_WINDOW", self.action_exit)

    def _update_title(self):
        name = self.model.path or "Untitled"
        if self.model.dirty:
            name += " *"
        self.master.title(f"Pinecone Catalog Editor — {name}")

    def prompt_save_if_dirty(self) -> bool:
        if not self.model.dirty:
            return True
        ans = messagebox.askyesnocancel("Unsaved Changes", "Save changes before continuing?")
        if ans is None:
            return False
        if ans:
            return self.action_save()
        return True

    # ---------- Actions ----------

    def action_open(self):
        if not self.prompt_save_if_dirty():
            return
        path = filedialog.askopenfilename(
            title="Open catalog JSON",
            filetypes=[("JSON files","*.json"),("All files","*.*")],
            initialfile="catalog360.json"
        )
        if not path:
            return
        try:
            self.model.load(path)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load JSON:\n{e}")
            return
        self.populate_titles()
        self._update_title()

    def action_save(self, *args):
        if not self.model.path:
            return self.action_save_as()
        try:
            self.model.save(self.model.path)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save:\n{e}")
            return False
        self._update_title()
        return True

    def action_save_as(self, *args):
        path = filedialog.asksaveasfilename(
            title="Save catalog JSON As",
            defaultextension=".json",
            filetypes=[("JSON files","*.json"),("All files","*.*")],
            initialfile=os.path.basename(self.model.path) if self.model.path else "catalog.json"
        )
        if not path:
            return False
        try:
            self.model.save(path)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save:\n{e}")
            return False
        self._update_title()
        return True

    def action_export_csv(self):
        if not self.model.titles:
            messagebox.showinfo("Export CSV", "Nothing to export.")
            return
        path = filedialog.asksaveasfilename(
            title="Export flat CSV",
            defaultextension=".csv",
            filetypes=[("CSV files","*.csv"),("All files","*.*")],
            initialfile="catalog_flat.csv"
        )
        if not path:
            return
        try:
            import csv
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["TitleID","Title","Bucket","ContentTypeCode","ContentID","Name","Region","Archived","Version","SHA1","Notes"])
                for t in self.model.titles:
                    for bucket, arr in (("DLC", t.DLC), ("TU", t.TU), ("Content", t.Content)):
                        for e in arr:
                            w.writerow([t.TitleID, t.Title, bucket, e.ContentTypeCode, e.ContentID, e.Name, e.Region, "" if e.Archived is None else e.Archived, e.Version, e.SHA1, e.Notes])
            messagebox.showinfo("Export CSV", f"Exported to {path}")
        except Exception as e:
            messagebox.showerror("Export CSV", f"Failed to export:\n{e}")

    def action_validate(self):
        errors = []
        for t in self.model.titles:
            for bucket, arr in (("DLC", t.DLC), ("TU", t.TU), ("Content", t.Content)):
                for e in arr:
                    if e.ContentID and not HEX_RE.match(e.ContentID):
                        errors.append(f"{t.Title} ({t.TitleID}) {bucket} '{e.Name}': ContentID not hex")
                    if e.SHA1 and (len(e.SHA1) != 40 or not HEX_RE.match(e.SHA1)):
                        errors.append(f"{t.Title} ({t.TitleID}) {bucket} '{e.Name}': SHA1 must be 40-hex")
                    if bucket == "DLC" and e.ContentTypeCode != "00000002":
                        errors.append(f"{t.Title} ({t.TitleID}) DLC '{e.Name}': ContentTypeCode should be 00000002")
                    if bucket == "TU" and e.ContentTypeCode != "000B0000":
                        errors.append(f"{t.Title} ({t.TitleID}) TU '{e.Name}': ContentTypeCode should be 000B0000")
        if errors:
            messagebox.showwarning("Validation", "Issues found:\n\n" + "\n".join(errors[:50]) + ("\n… (more)" if len(errors) > 50 else ""))
        else:
            messagebox.showinfo("Validation", "Looks good!")

    def action_about(self):
        messagebox.showinfo("About", "Pinecone Catalog Editor\nSingle-file Tkinter app.\n\nEdit grouped or flat catalog JSON for Xbox 360 / OG Xbox.")

    def action_exit(self):
        if not self.prompt_save_if_dirty():
            return
        self.master.destroy()

    def action_new_entry(self, bucket: str):
        t = self.current_title()
        if not t:
            return
        if bucket == "DLC":
            e = CatalogEntry(TitleID=t.TitleID, Title=t.Title, ContentTypeCode="00000002", Name="New DLC")
            t.DLC.append(e)
            self.populate_bucket("DLC")
            self.lst_dlc.selection_clear(0, "end")
            self.lst_dlc.selection_set("end")
            self.lst_dlc.see("end")
            self.show_entry(e)
        else:
            e = CatalogEntry(TitleID=t.TitleID, Title=t.Title, ContentTypeCode="000B0000", Name="New Title Update", Version="")
            t.TU.append(e)
            self.populate_bucket("TU")
            self.lst_tu.selection_clear(0, "end")
            self.lst_tu.selection_set("end")
            self.lst_tu.see("end")
            self.show_entry(e)
        self.model.mark_dirty()
        self._update_title()

    def action_delete_entry(self, bucket: str):
        t = self.current_title()
        if not t:
            return
        lst = self.lst_dlc if bucket == "DLC" else self.lst_tu
        idx = lst.curselection()
        if not idx:
            return
        i = idx[0]
        arr = t.DLC if bucket == "DLC" else t.TU
        if i < 0 or i >= len(arr):
            return
        name = arr[i].Name or arr[i].ContentID or "(unnamed)"
        if not messagebox.askyesno("Delete", f"Delete {bucket} entry:\n{name}?"):
            return
        arr.pop(i)
        self.populate_bucket(bucket)
        self.clear_form()
        self.model.mark_dirty()
        self._update_title()

    def action_apply_changes(self):
        t = self.current_title()
        if not t:
            return
        e = self.current_entry()
        if not e:
            return
        # Apply fields
        e.ContentID = self.var_contentid.get().strip().upper()
        e.Name = self.var_name.get().strip()
        e.Region = self.var_region.get().strip()
        e.Version = self.var_version.get().strip()
        e.SHA1 = self.var_sha1.get().strip().lower()
        e.Notes = self.var_notes.get().strip()
        e.Archived = bool(self.var_archived.get())
        e.ContentTypeCode = self.var_ctc.get().strip()

        # Basic validation
        if e.ContentID and not HEX_RE.match(e.ContentID):
            messagebox.showerror("Invalid ContentID", "ContentID must be hex.")
            return
        if e.SHA1 and (len(e.SHA1) != 40 or not HEX_RE.match(e.SHA1)):
            messagebox.showerror("Invalid SHA1", "SHA1 must be a 40-character hex string.")
            return
        # Heuristic: set Archived true if SHA1 present and Archived not explicitly false
        if e.SHA1 and e.Archived is False:
            if messagebox.askyesno("Mark Archived?", "SHA1 is present. Mark this entry as Archived?"):
                e.Archived = True
                self.var_archived.set(True)

        # Refresh list item text
        self.populate_bucket("DLC")
        self.populate_bucket("TU")
        self.model.mark_dirty()
        self._update_title()

    def action_compute_sha1(self):
        path = filedialog.askopenfilename(title="Pick file to hash (SHA1)")
        if not path:
            return
        try:
            h = hashlib.sha1()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            digest = h.hexdigest()
            self.var_sha1.set(digest)
            messagebox.showinfo("SHA1", f"SHA1 = {digest}")
        except Exception as e:
            messagebox.showerror("SHA1 Error", f"Failed to hash file:\n{e}")

    # ---------- Populate UI ----------

    def populate_titles(self):
        self.titles_list.delete(0, "end")
        q = (self.search_var.get() or "").lower().strip()
        for t in self.model.titles:
            text = f"{t.Title} ({t.TitleID})" if t.Title else t.TitleID
            if not q or q in t.Title.lower() or q in t.TitleID.lower():
                self.titles_list.insert("end", text)
        if self.model.titles:
            self.titles_list.selection_set(0)
            self.on_title_select()

    def on_title_select(self):
        self.populate_bucket("DLC")
        self.populate_bucket("TU")
        self.clear_form()

    def populate_bucket(self, bucket: str):
        lst = self.lst_dlc if bucket == "DLC" else self.lst_tu
        lst.delete(0, "end")
        t = self.current_title()
        if not t:
            return
        arr = t.DLC if bucket == "DLC" else t.TU
        for e in arr:
            flags = []
            if e.Archived:
                flags.append("✓")
            label = e.Name or e.ContentID or "(unnamed)"
            if e.Region:
                label += f" [{e.Region}]"
            if e.Version:
                label += f" v{e.Version}"
            if flags:
                label = f"{' '.join(flags)} {label}"
            lst.insert("end", label)

        # bind selection to show details
        lst.bind("<<ListboxSelect>>", lambda e, b=bucket: self.on_bucket_select(b))

    def on_bucket_select(self, bucket: str):
        t = self.current_title()
        if not t:
            return
        lst = self.lst_dlc if bucket == "DLC" else self.lst_tu
        idxs = lst.curselection()
        if not idxs:
            return
        i = idxs[0]
        arr = t.DLC if bucket == "DLC" else t.TU
        if i < 0 or i >= len(arr):
            return
        self.show_entry(arr[i])

    def show_entry(self, e: CatalogEntry):
        self.var_contentid.set(e.ContentID)
        self.var_name.set(e.Name)
        self.var_region.set(e.Region)
        self.var_version.set(e.Version)
        self.var_sha1.set(e.SHA1)
        self.var_notes.set(e.Notes)
        self.var_archived.set(bool(e.Archived))
        # Ensure CTC is one of the allowed values; default based on active tab
        ctc = e.ContentTypeCode or ("00000002" if self.nb.index("current") == 0 else "000B0000")
        if ctc not in ("00000002","000B0000",""):
            # Leave custom code if user put something else
            pass
        self.var_ctc.set(ctc)

    def clear_form(self):
        for v in (self.var_contentid, self.var_name, self.var_region, self.var_version, self.var_sha1, self.var_notes):
            v.set("")
        self.var_archived.set(False)
        # default CTC to tab
        self.var_ctc.set("00000002" if self.nb.index("current") == 0 else "000B0000")

    # ---------- Helpers ----------
    def current_title(self) -> Optional[CatalogTitle]:
        idxs = self.titles_list.curselection()
        if not idxs:
            return None
        # Build filtered list matching what's shown
        q = (self.search_var.get() or "").lower().strip()
        visible = []
        for t in self.model.titles:
            text = f"{t.Title} ({t.TitleID})" if t.Title else t.TitleID
            if not q or q in t.Title.lower() or q in t.TitleID.lower():
                visible.append(t)
        i = idxs[0]
        if i < 0 or i >= len(visible):
            return None
        return visible[i]

    def current_entry(self) -> Optional[CatalogEntry]:
        t = self.current_title()
        if not t:
            return None
        bucket = "DLC" if self.nb.index("current") == 0 else "TU"
        lst = self.lst_dlc if bucket == "DLC" else self.lst_tu
        idxs = lst.curselection()
        if not idxs:
            return None
        arr = t.DLC if bucket == "DLC" else t.TU
        i = idxs[0]
        if i < 0 or i >= len(arr):
            return None
        return arr[i]

def main():
    root = tk.Tk()
    # Optional: try to load a default file if present
    app = CatalogEditor(root)
    default = None
    for cand in ("catalog360.json","catalogxbox.json"):
        if os.path.exists(cand):
            default = cand
            break
    if default:
        try:
            app.model.load(default)
            app.populate_titles()
            app._update_title()
        except Exception as e:
            messagebox.showerror("Startup", f"Failed to load {default}:\n{e}")
    app.mainloop()

if __name__ == "__main__":
    main()
