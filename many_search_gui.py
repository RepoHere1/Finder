import os
import re
import json
import csv
import threading
from datetime import datetime
import tkinter as tk
from tkinter import scrolledtext, messagebox, filedialog

# ----------------- Patterns and config -----------------

BASE58_ALPHABET = r"[1-9A-HJ-NP-Za-km-z]"
BASE58_PATTERNS = {
    "BTC_WIF_UNCOMPRESSED": rf"\b5{BASE58_ALPHABET}{{50}}\b",
    "BTC_WIF_COMPRESSED": rf"\b[KL]{BASE58_ALPHABET}{{51}}\b",
    "BTC_EXTENDED_PRIV": rf"\bxprv{BASE58_ALPHABET}{{107}}\b",
    "SOLANA_RAW_B58": rf"\b{BASE58_ALPHABET}{{87,88}}\b",
    "GENERIC_B58_SHORT": rf"\b{BASE58_ALPHABET}{{43,45}}\b",
}

BIP39_MARKERS = {
    "abandon", "ability", "able", "about", "above", "absent", "absorb", "abstract",
    "abuse", "access", "word", "world", "worry", "worth", "wrap", "wreck",
    "wrestle", "wrist", "write", "wrong", "yard", "year", "yellow", "youth", "zebra"
}

IGNORE_DIRS = {
    "Windows", "Program Files", "Program Files (x86)", "$Recycle.Bin",
    "AppData\\Local\\Microsoft", "System Volume Information"
}
TARGET_EXTENSIONS = (".txt", ".json", ".key", ".cfg", ".ini", ".log", ".bak", ".csv", ".yaml", ".yml")

STATE_FILE = "many_search_state.json"

# ----------------- Persistence helpers -----------------

def load_state():
    if not os.path.exists(STATE_FILE):
        return {"notes": [], "findings": []}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"notes": [], "findings": []}

def save_state(state):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass

# ----------------- Core scanning logic -----------------

def check_bip39_phrase(text):
    clean_text = text.lower().strip()
    words = re.findall(r"\b[a-z]{3,8}\b", clean_text)
    if 12 <= len(words) <= 24:
        if words[0] in BIP39_MARKERS or words[-1] in BIP39_MARKERS:
            return " ".join(words)
    return None

def scan_file(file_path, gui_log, state_lock, state):
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for line_num, line in enumerate(f, 1):
                # Search Base58 keys
                for key_type, pattern in BASE58_PATTERNS.items():
                    for match in re.findall(pattern, line):
                        msg = f"[{key_type} FOUND] {file_path} (Line {line_num})\nData: {match}\n" + "-"*40
                        gui_log(msg)
                        with state_lock:
                            state["findings"].append({
                                "timestamp": datetime.utcnow().isoformat(),
                                "type": key_type,
                                "file": file_path,
                                "line": line_num,
                                "data": match,
                            })
                            save_state(state)

                # Search BIP39 phrases
                phrase_found = check_bip39_phrase(line)
                if phrase_found:
                    msg = f"[BIP39 PHRASE POTENTIAL] {file_path} (Line {line_num})\nData: {phrase_found}\n" + "-"*40
                    gui_log(msg)
                    with state_lock:
                        state["findings"].append({
                            "timestamp": datetime.utcnow().isoformat(),
                            "type": "BIP39",
                            "file": file_path,
                            "line": line_num,
                            "data": phrase_found,
                        })
                        save_state(state)
    except Exception:
        pass

def start_windows_scan(root_drive, gui_log, state_lock, state, stop_flag):
    gui_log(f"Scanning {root_drive}... this will take time.")
    for root, dirs, files in os.walk(root_drive):
        if stop_flag["stop"]:
            gui_log("Scan stopped by user.")
            return
        # prune dirs
        dirs[:] = [
            d for d in dirs
            if not any(ignored in os.path.join(root, d) for ignored in IGNORE_DIRS)
        ]
        for file in files:
            if file.lower().endswith(TARGET_EXTENSIONS):
                scan_file(os.path.join(root, file), gui_log, state_lock, state)
    gui_log("Scan complete.")

# ----------------- GUI -----------------

class ManySearchApp:
    def __init__(self, root):
        self.root = root
        self.root.title("MANY_SEARCH - Key/Seed Scanner")
        self.root.geometry("1000x650")

        self.state_lock = threading.Lock()
        self.state = load_state()

        # top frame: controls
        top = tk.Frame(root)
        top.pack(fill=tk.X, padx=5, pady=5)

        tk.Label(top, text="Root path:").pack(side=tk.LEFT)
        self.root_entry = tk.Entry(top, width=60)
        self.root_entry.pack(side=tk.LEFT, padx=5)
        self.root_entry.insert(0, "C:\\")

        browse_btn = tk.Button(top, text="Browse...", command=self.browse_root)
        browse_btn.pack(side=tk.LEFT, padx=5)

        self.start_btn = tk.Button(top, text="Start Scan", command=self.start_scan_thread)
        self.start_btn.pack(side=tk.LEFT, padx=5)

        self.stop_flag = {"stop": False}
        stop_btn = tk.Button(top, text="Stop", command=self.stop_scan)
        stop_btn.pack(side=tk.LEFT, padx=5)

        export_btn = tk.Button(top, text="Export CSV", command=self.export_csv)
        export_btn.pack(side=tk.LEFT, padx=5)

        # middle: log output
        self.log = scrolledtext.ScrolledText(root, wrap=tk.WORD, height=20)
        self.log.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # bottom: notes
        bottom = tk.Frame(root)
        bottom.pack(fill=tk.X, padx=5, pady=5)

        tk.Label(bottom, text="Notes (saved across restarts):").pack(anchor=tk.W)

        self.note_entry = tk.Entry(bottom, width=80)
        self.note_entry.pack(side=tk.LEFT, padx=5)

        add_note_btn = tk.Button(bottom, text="Add note", command=self.add_note)
        add_note_btn.pack(side=tk.LEFT, padx=5)

        # previous notes
        self.notes_list = tk.Listbox(root, height=6)
        self.notes_list.pack(fill=tk.X, padx=5, pady=(0,5))

        self.load_notes_into_listbox()

        # initial log from previous findings
        self.log.insert(tk.END, "Loaded previous findings:\n")
        for f in self.state.get("findings", []):
            self.log.insert(
                tk.END,
                f"{f['timestamp']} {f['type']} {f['file']} (Line {f['line']})\n"
            )
        self.log.insert(tk.END, "-"*60 + "\n")
        self.log.see(tk.END)

    def gui_log(self, text):
        self.log.insert(tk.END, text + "\n")
        self.log.see(tk.END)
        self.root.update_idletasks()

    def browse_root(self):
        path = filedialog.askdirectory(initialdir="C:\\")
        if path:
            self.root_entry.delete(0, tk.END)
            self.root_entry.insert(0, path)

    def start_scan_thread(self):
        root_path = self.root_entry.get().strip()
        if not root_path or not os.path.exists(root_path):
            messagebox.showerror("Error", f"Path does not exist: {root_path}")
            return

        self.stop_flag["stop"] = False
        self.start_btn.config(state=tk.DISABLED)
        t = threading.Thread(
            target=start_windows_scan,
            args=(root_path, self.gui_log, self.state_lock, self.state, self.stop_flag),
            daemon=True,
        )
        t.start()

    def stop_scan(self):
        self.stop_flag["stop"] = True
        self.gui_log("Stop requested...")
        self.start_btn.config(state=tk.NORMAL)

    def add_note(self):
        txt = self.note_entry.get().strip()
        if not txt:
            return
        note = {
            "timestamp": datetime.utcnow().isoformat(),
            "text": txt,
        }
        with self.state_lock:
            self.state.setdefault("notes", []).append(note)
            save_state(self.state)
        self.notes_list.insert(tk.END, f"{note['timestamp']} - {note['text']}")
        self.note_entry.delete(0, tk.END)

    def load_notes_into_listbox(self):
        for n in self.state.get("notes", []):
            self.notes_list.insert(tk.END, f"{n['timestamp']} - {n['text']}")

    def export_csv(self):
        with self.state_lock:
            findings = list(self.state.get("findings", []))

        if not findings:
            messagebox.showinfo("Export CSV", "No findings to export.")
            return

        # Ask where to save
        default_name = f"many_search_findings_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
        path = filedialog.asksaveasfilename(
            title="Save findings as CSV",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if not path:
            return

        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["timestamp", "type", "file", "line", "data"])
                for row in findings:
                    writer.writerow([
                        row.get("timestamp", ""),
                        row.get("type", ""),
                        row.get("file", ""),
                        row.get("line", ""),
                        row.get("data", ""),
                    ])
            messagebox.showinfo("Export CSV", f"Exported {len(findings)} findings to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export CSV", f"Failed to export CSV:\n{e}")

def main():
    root = tk.Tk()
    app = ManySearchApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
