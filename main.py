import os, json, sqlite3, sys
from pathlib import Path
import tkinter as tk
from tkinter import scrolledtext, messagebox, filedialog
from dotenv import load_dotenv
import threading


def app_dir() -> Path: 
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent

DB_PATH = app_dir() / "story.db"
APP_DIR = app_dir()

# ---------- DB Section ----------
def get_conn():
    """Open a SQLite connection with FK support."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def init_db():
    """Create tables if they don't exist."""
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS nodes (
            id        TEXT PRIMARY KEY,
            text      TEXT NOT NULL,
            next_hint TEXT,
            next      TEXT
        );
        CREATE TABLE IF NOT EXISTS options (
            node_id TEXT NOT NULL,
            idx     INTEGER NOT NULL,  -- 0-based index of the option
            label   TEXT NOT NULL,
            next    TEXT NOT NULL,
            PRIMARY KEY (node_id, idx),
            FOREIGN KEY (node_id) REFERENCES nodes(id) ON DELETE CASCADE
        );
        """)
    if not DB_PATH.exists():
        DB_PATH.touch()

# ---------- Nodes ----------
def upsert_node(node_id: str, text: str, next_hint: str | None, next_node: str | None, options: list[tuple[str, str]]):
    """
    Insert or replace a node and its options.
    options: list of (label, next) pairs; empty strings are ignored.
    """
    node_id = (node_id or "").strip()
    if not node_id:
        raise ValueError("Node ID is required.")
    text = (text or "").strip()
    if not text:
        raise ValueError("Node text is required.")

    next_hint = (next_hint or "").strip() or None
    next_node = (next_node or "").strip() or None

    clean_opts = [(lbl.strip(), nxt.strip())
                  for (lbl, nxt) in options
                  if lbl and lbl.strip() and nxt and nxt.strip()]

    with get_conn() as conn:
        conn.execute(
            "REPLACE INTO nodes(id, text, next_hint, next) VALUES (?, ?, ?, ?)",
            (node_id, text, next_hint, next_node)
        )
        conn.execute("DELETE FROM options WHERE node_id = ?", (node_id,))
        for idx, (lbl, nxt) in enumerate(clean_opts):
            conn.execute(
                "INSERT INTO options(node_id, idx, label, next) VALUES (?, ?, ?, ?)",
                (node_id, idx, lbl, nxt)
            )

def load_node(node_id: str) -> dict | None:
    """Return a dict with node data, or None if not found."""
    with get_conn() as conn:
        cur = conn.execute("SELECT id, text, next_hint, next FROM nodes WHERE id = ?", (node_id,))
        row = cur.fetchone()
        if not row:
            return None
        n_id, text, next_hint, nxt = row
        cur = conn.execute(
            "SELECT idx, label, next FROM options WHERE node_id = ? ORDER BY idx",
            (node_id,)
        )
        opts = [(r[1], r[2]) for r in cur.fetchall()]  
        return {"id": n_id, "text": text, "next_hint": next_hint or "", "next": nxt or "", "options": opts}

def list_node_ids() -> list[str]:
    with get_conn() as conn:
        cur = conn.execute("SELECT id FROM nodes ORDER BY id COLLATE NOCASE")
        return [r[0] for r in cur.fetchall()]

def delete_node(node_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))

def export_to_json(json_path: Path):
    """
    Export the DB to a story.json that your game understands:
    {
      "node_id": {
        "text": "...",
        "next_hint": "...",   # optional if non-empty
        "next": "...",        # optional if non-empty
        "options": [ {"label":"..","next":".."}, ... ]   # optional if any
      },
      ...
    }
    """
    out = {}
    with get_conn() as conn:
        cur = conn.execute("SELECT id, text, next_hint, next FROM nodes")
        for node_id, text, next_hint, nxt in cur.fetchall():
            out[node_id] = {"text": text}
            if (next_hint or "").strip():
                out[node_id]["next_hint"] = next_hint
            if (nxt or "").strip():
                out[node_id]["next"] = nxt
            cur2 = conn.execute(
                "SELECT label, next FROM options WHERE node_id = ? ORDER BY idx",
                (node_id,)
            )
            opts = [{"label": r[0], "next": r[1]} for r in cur2.fetchall()]
            if opts:
                out[node_id]["options"] = opts

    json_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------- UI ----------
def build_ui():
    init_db()

    root = tk.Tk()
    root.title("Story DB Editor")

    tk.Label(root, text="Node ID").grid(row=0, column=0, sticky="w", padx=10, pady=(10, 4))
    node_id_var = tk.StringVar()
    tk.Entry(root, textvariable=node_id_var, width=28).grid(row=0, column=1, sticky="w", padx=(0,10), pady=(10,4))

    def do_load():
        nid = node_id_var.get().strip()
        if not nid:
            messagebox.showwarning("Load", "Enter a Node ID first.")
            return
        rec = load_node(nid)
        if not rec:
            messagebox.showinfo("Load", f"No node found: {nid}")
            return
        text_box.delete("1.0", tk.END)
        text_box.insert(tk.END, rec["text"])
        next_hint_var.set(rec["next_hint"])
        next_var.set(rec["next"])

        for i in range(3):
            lbl = rec["options"][i][0] if i < len(rec["options"]) else ""
            nxt = rec["options"][i][1] if i < len(rec["options"]) else ""
            opt_label_vars[i].set(lbl)
            opt_next_vars[i].set(nxt)

    def do_list():
        win = tk.Toplevel(root)
        win.title("All Nodes")
        lb = tk.Listbox(win, width=40, height=12)
        lb.pack(fill="both", expand=True, padx=10, pady=10)
        for nid in list_node_ids():
            lb.insert(tk.END, nid)
        def on_pick(evt=None):
            sel = lb.curselection()
            if not sel: return
            node_id_var.set(lb.get(sel[0]))
            do_load()
            win.destroy()
        lb.bind("<Double-1>", on_pick)

    def do_clear():
        node_id_var.set("")
        text_box.delete("1.0", tk.END)
        next_hint_var.set("")
        next_var.set("")
        for i in range(3):
            opt_label_vars[i].set("")
            opt_next_vars[i].set("")

    tk.Button(root, text="Load", command=do_load).grid(row=0, column=2, padx=5, pady=(10,4))
    tk.Button(root, text="List…", command=do_list).grid(row=0, column=3, padx=5, pady=(10,4))
    tk.Button(root, text="Clear", command=do_clear).grid(row=0, column=4, padx=5, pady=(10,4))

    tk.Label(root, text="Text").grid(row=1, column=0, sticky="w", padx=10)
    text_box = scrolledtext.ScrolledText(root, wrap="word", width=70, height=12)
    text_box.grid(row=1, column=1, columnspan=4, sticky="nsew", padx=(0,10), pady=4)

    tk.Label(root, text="next_hint").grid(row=2, column=0, sticky="w", padx=10)
    next_hint_var = tk.StringVar()
    tk.Entry(root, textvariable=next_hint_var, width=50).grid(row=2, column=1, columnspan=4, sticky="we", padx=(0,10), pady=4)

    tk.Label(root, text="next (single)").grid(row=3, column=0, sticky="w", padx=10)
    next_var = tk.StringVar()
    tk.Entry(root, textvariable=next_var, width=30).grid(row=3, column=1, sticky="w", padx=(0,10), pady=4)

    opt_label_vars = [tk.StringVar() for _ in range(3)]
    opt_next_vars  = [tk.StringVar() for _ in range(3)]
    for i in range(3):
        tk.Label(root, text=f"Option {i+1} label").grid(row=4+i, column=0, sticky="w", padx=10)
        tk.Entry(root, textvariable=opt_label_vars[i], width=30).grid(row=4+i, column=1, sticky="w", padx=(0,10), pady=2)
        tk.Label(root, text="next").grid(row=4+i, column=2, sticky="e")
        tk.Entry(root, textvariable=opt_next_vars[i], width=18).grid(row=4+i, column=3, sticky="w", padx=5, pady=2)

    def do_save():
        nid = node_id_var.get().strip()
        text = text_box.get("1.0", tk.END).strip()
        nxt_hint = next_hint_var.get().strip()
        nxt = next_var.get().strip()
        options = [(opt_label_vars[i].get().strip(), opt_next_vars[i].get().strip()) for i in range(3)]
        try:
            upsert_node(nid, text, nxt_hint, nxt, options)
            messagebox.showinfo("Saved", f"Saved node '{nid}'.")
        except Exception as e:
            messagebox.showerror("Save failed", str(e))

    def do_delete():
        nid = node_id_var.get().strip()
        if not nid:
            messagebox.showwarning("Delete", "Enter a Node ID to delete.")
            return
        if not messagebox.askyesno("Confirm", f"Delete node '{nid}'? This also deletes its options."):
            return
        delete_node(nid)
        do_clear()
        messagebox.showinfo("Deleted", f"Node '{nid}' deleted.")

    def do_export():
        path = filedialog.asksaveasfilename(
            title="Export to story.json",
            defaultextension=".json",
            filetypes=[("JSON","*.json")],
            initialfile="story.json",
            initialdir=str(APP_DIR)
        )
        if not path:
            return
        try:
            export_to_json(Path(path))
            messagebox.showinfo("Export", f"Exported to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export failed", str(e))

    tk.Button(root, text="Save / Upsert", command=do_save).grid(row=7, column=1, sticky="w", padx=(0,10), pady=8)
    tk.Button(root, text="Delete", command=do_delete).grid(row=7, column=2, sticky="w", padx=5, pady=8)
    tk.Button(root, text="Export JSON…", command=do_export).grid(row=7, column=3, sticky="w", padx=5, pady=8)

    # Make text area expand
    root.grid_rowconfigure(1, weight=1)
    root.grid_columnconfigure(1, weight=1)

    root.minsize(840, 520)
    return root

if __name__ == "__main__":
    build_ui().mainloop()