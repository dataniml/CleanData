"""
Data Cleaner v2.0
Interactive desktop tool for inspecting and cleaning CSV datasets:
- Smart CSV loading (auto/manual delimiter, decimal, encoding fallback, optional header generation)
- Scrollable Treeview preview with row indices and scrollable monospace output console
- Column operations: rename, drop, describe, print, non-numeric inspection, dtype conversion
- Row & missing-value cleaning: edit/delete rows, duplicates, NaN inspection/fill/drop/mean
- Undo history, atomic CSV saving, and unsaved-changes tracking
"""

from __future__ import annotations

import csv
import os
import secrets
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

# Verify required third-party dependency with a GUI dialog (visible even in .pyw)
try:
    import pandas as pd
except ImportError:
    _err_root = tk.Tk()
    _err_root.withdraw()
    messagebox.showerror(
        "Missing Library",
        "Data Cleaner v2.0 requires the pandas library.\n\n"
        "Install it using:\n"
        "pip install pandas",
    )
    _err_root.destroy()
    raise SystemExit(1)


# =============================================================================
# Constants & configuration
# =============================================================================

APP_TITLE = "Data Cleaner v2.0"
FILE_TYPES = [("CSV files", "*.csv"), ("All files", "*.*")]

MAX_PREVIEW_ROWS = 100
MAX_CELL_CHARS = 48
MAX_UNDO_STEPS = 25
PRINT_ALL_WARN_ROWS = 500

DELIMITER_OPTIONS: dict[str, str | None] = {
    "Auto": None,
    "Comma (,)": ",",
    "Semicolon (;)": ";",
    "Tab (\\t)": "\t",
    "Pipe (|)": "|",
}

DECIMAL_OPTIONS = [".", ","]

DTYPE_OPTIONS = [
    "int (Int64)",
    "float (float64)",
    "string",
    "datetime",
    "boolean",
]

_TRUE_TOKENS = {"true", "1", "yes", "y", "t"}
_FALSE_TOKENS = {"false", "0", "no", "n", "f"}


# =============================================================================
# Data loading, saving & type-conversion helpers
# =============================================================================

def detect_csv_delimiter(filepath: Path, encoding: str) -> str:
    """Detect the CSV delimiter from a file sample, defaulting to comma."""
    try:
        with open(filepath, "r", encoding=encoding, newline="") as f:
            sample = f.read(8192)
        if not sample.strip():
            return ","
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except (csv.Error, OSError):
        return ","


def read_csv_smart(
    filepath: Path,
    delimiter: str | None = None,
    decimal: str = ".",
    generate_headers: bool = False,
) -> tuple[pd.DataFrame, str, str]:
    """
    Load a CSV file with UTF-8/Latin-1 fallback and optional auto-detected delimiter.
    If generate_headers is True, reads with header=None and assigns column names '1'..'N'.
    Returns (dataframe, used_encoding, used_delimiter).
    """
    encodings = ["utf-8-sig", "utf-8", "cp1252", "latin-1"]
    last_error: Exception | None = None

    for encoding in encodings:
        try:
            used_sep = (
                delimiter
                if delimiter is not None
                else detect_csv_delimiter(filepath, encoding)
            )
            df = pd.read_csv(
                filepath,
                sep=used_sep,
                decimal=decimal,
                encoding=encoding,
                header=None if generate_headers else "infer",
            )
            if generate_headers:
                df.columns = [str(i + 1) for i in range(len(df.columns))]
            else:
                df.columns = [str(c) for c in df.columns]
            df = df.reset_index(drop=True)
            return df, encoding, used_sep
        except UnicodeDecodeError as exc:
            last_error = exc
            continue

    raise ValueError(f"Could not decode file with supported encodings: {last_error}")


def atomic_write_csv(
    df: pd.DataFrame,
    target_path: Path,
    sep: str = ",",
    decimal: str = ".",
) -> None:
    """Write DataFrame to CSV atomically via a temporary sibling file."""
    tmp_path = target_path.with_name(
        f".{target_path.name}.{secrets.token_hex(6)}.tmp"
    )
    try:
        csv_text = df.to_csv(index=False, sep=sep, decimal=decimal)
        with open(tmp_path, "w", encoding="utf-8", newline="") as f:
            f.write(csv_text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def parse_scalar_for_series(
    series: pd.Series,
    raw_text: str,
    decimal: str = ".",
) -> tuple[Any, bool]:
    """
    Convert user text input into a scalar compatible with the column's dtype.
    Returns (parsed_value, compatible_with_dtype).
    """
    stripped = raw_text.strip()
    if stripped == "" or stripped.lower() in {"nan", "na", "null", "none"}:
        return pd.NA if isinstance(series.dtype, pd.api.extensions.ExtensionDtype) else float("nan"), True

    dtype = series.dtype

    if pd.api.types.is_bool_dtype(dtype):
        low = stripped.lower()
        if low in _TRUE_TOKENS:
            return True, True
        if low in _FALSE_TOKENS:
            return False, True
        return raw_text, False

    if pd.api.types.is_integer_dtype(dtype):
        norm = stripped.replace(decimal, ".") if decimal != "." else stripped
        try:
            fval = float(norm)
            if fval.is_integer():
                return int(fval), True
            return fval, False
        except ValueError:
            return raw_text, False

    if pd.api.types.is_float_dtype(dtype):
        norm = stripped.replace(decimal, ".") if decimal != "." else stripped
        try:
            return float(norm), True
        except ValueError:
            return raw_text, False

    if pd.api.types.is_datetime64_any_dtype(dtype):
        try:
            return pd.to_datetime(stripped), True
        except (ValueError, TypeError):
            return raw_text, False

    return raw_text, True


def convert_series_dtype(series: pd.Series, target_label: str) -> tuple[pd.Series, str]:
    """
    Convert a pandas Series to the requested logical dtype.
    Returns (converted_series, detail_message).
    """
    if target_label == "int (Int64)":
        numeric = pd.to_numeric(series, errors="raise")
        non_null = numeric.dropna()
        if not (non_null % 1 == 0).all():
            raise ValueError(
                "Column contains fractional values that cannot be converted cleanly to integers."
            )
        converted = numeric.astype("Int64")
        return converted, "Converted to nullable integer (Int64)."

    if target_label == "float (float64)":
        converted = pd.to_numeric(series, errors="raise").astype("float64")
        return converted, "Converted to float64."

    if target_label == "string":
        converted = series.astype("string")
        return converted, "Converted to string."

    if target_label == "datetime":
        before_na = int(series.isna().sum())
        converted = pd.to_datetime(series, errors="coerce")
        after_na = int(converted.isna().sum())
        coerced_count = after_na - before_na
        if coerced_count > 0:
            return (
                converted,
                f"Converted to datetime64 ({coerced_count} unparseable value(s) became NaT).",
            )
        return converted, "Converted to datetime64."

    if target_label == "boolean":
        if pd.api.types.is_bool_dtype(series):
            return series.astype("boolean"), "Converted to nullable boolean."

        mapped: list[Any] = []
        for val in series:
            if pd.isna(val):
                mapped.append(pd.NA)
            elif isinstance(val, bool):
                mapped.append(val)
            elif isinstance(val, (int, float)) and val in (0, 1):
                mapped.append(bool(val))
            else:
                token = str(val).strip().lower()
                if token in _TRUE_TOKENS:
                    mapped.append(True)
                elif token in _FALSE_TOKENS:
                    mapped.append(False)
                else:
                    raise ValueError(
                        f"Cannot interpret value {val!r} as boolean "
                        "(expected true/false, 1/0, or yes/no)."
                    )
        converted = pd.Series(mapped, index=series.index, dtype="boolean", name=series.name)
        return converted, "Converted to nullable boolean."

    raise ValueError(f"Unsupported target dtype: {target_label}")


def find_non_numeric_rows(df: pd.DataFrame, column_name: str) -> tuple[pd.DataFrame, int]:
    """
    Find rows where column_name has a non-null value that cannot be parsed as a number.
    Returns (non_numeric_rows_df, existing_nan_count).
    """
    col = df[column_name]
    existing_nans = int(col.isna().sum())
    non_null_mask = col.notna()
    coerced = pd.to_numeric(col, errors="coerce")
    bad_mask = non_null_mask & coerced.isna()
    return df.loc[bad_mask], existing_nans


# =============================================================================
# Main application
# =============================================================================

class DataCleanerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1160x740")
        self.root.minsize(960, 620)

        # In-memory transparent 1x1 icon (no %TEMP% file leak, cross-platform)
        self._icon_img = tk.PhotoImage(width=1, height=1)
        self.root.iconphoto(True, self._icon_img)

        # Dataset & session state
        self._filepath: Path | None = None
        self._raw_df: pd.DataFrame | None = None
        self._df: pd.DataFrame | None = None
        self._undo_stack: list[pd.DataFrame] = []
        self._modified = False
        self._used_encoding = "utf-8"
        self._used_delimiter = ","
        self._used_decimal = "."
        self._loaded_without_headers = False

        # Toolbar & form variables
        self._delimiter_var = tk.StringVar(value="Auto")
        self._decimal_var = tk.StringVar(value=".")
        self._selected_col_var = tk.StringVar(value="")
        self._row_idx_var = tk.StringVar(value="")
        self._new_val_var = tk.StringVar(value="")
        self._dtype_var = tk.StringVar(value=DTYPE_OPTIONS[0])
        self._nan_replace_var = tk.StringVar(value="0")
        self._status_var = tk.StringVar(value="No CSV file loaded.")

        self._build_menu()
        self._build_ui()
        self._bind_shortcuts()
        self._update_controls_state()

    # ------------------------------------------------------------------ UI --

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)

        self._file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="File", menu=self._file_menu)
        self._file_menu.add_command(
            label="Open CSV...", accelerator="Ctrl+O", command=lambda: self.load_file(False)
        )
        self._file_menu.add_command(
            label="Open CSV (Generate Headers)...",
            command=lambda: self.load_file(True),
        )
        self._file_menu.add_command(
            label="Reload Original CSV",
            accelerator="Ctrl+R",
            command=self.reload_file,
            state="disabled",
        )
        self._file_menu.add_separator()
        self._file_menu.add_command(
            label="Save", accelerator="Ctrl+S", command=self.save_file, state="disabled"
        )
        self._file_menu.add_command(
            label="Save As...",
            accelerator="Ctrl+Shift+S",
            command=self.save_as_file,
            state="disabled",
        )
        self._file_menu.add_separator()
        self._file_menu.add_command(
            label="Exit", accelerator="Ctrl+Q", command=self._on_closing
        )

        self._edit_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Edit", menu=self._edit_menu)
        self._edit_menu.add_command(
            label="Undo", accelerator="Ctrl+Z", command=self.undo, state="disabled"
        )
        self._edit_menu.add_command(
            label="Restore Original Data",
            command=self.restore_original,
            state="disabled",
        )

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill="both", expand=True)

        # Top toolbar
        toolbar = ttk.Frame(main)
        toolbar.pack(fill="x", pady=(0, 8))

        ttk.Button(
            toolbar, text="Open CSV...", command=lambda: self.load_file(False)
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            toolbar,
            text="Open (No Headers)...",
            command=lambda: self.load_file(True),
        ).pack(side="left", padx=(0, 6))
        self._save_btn = ttk.Button(
            toolbar, text="Save", command=self.save_file, state="disabled"
        )
        self._save_btn.pack(side="left", padx=(0, 6))
        self._undo_btn = ttk.Button(
            toolbar, text="Undo", command=self.undo, state="disabled"
        )
        self._undo_btn.pack(side="left", padx=(0, 12))

        ttk.Separator(toolbar, orient="vertical").pack(
            side="left", fill="y", padx=(0, 12)
        )

        ttk.Label(toolbar, text="Delimiter:").pack(side="left")
        ttk.Combobox(
            toolbar,
            textvariable=self._delimiter_var,
            values=list(DELIMITER_OPTIONS.keys()),
            state="readonly",
            width=12,
        ).pack(side="left", padx=(4, 10))

        ttk.Label(toolbar, text="Decimal:").pack(side="left")
        ttk.Combobox(
            toolbar,
            textvariable=self._decimal_var,
            values=DECIMAL_OPTIONS,
            state="readonly",
            width=4,
        ).pack(side="left", padx=(4, 10))

        self._reload_btn = ttk.Button(
            toolbar, text="Reload", command=self.reload_file, state="disabled"
        )
        self._reload_btn.pack(side="left")

        # Upper section: scrollable Treeview data preview
        preview_frame = ttk.LabelFrame(
            main, text=f"Data Preview (first {MAX_PREVIEW_ROWS} rows — click a row to select its index)", padding=6
        )
        preview_frame.pack(fill="both", expand=True, pady=(0, 10))

        tree_container = ttk.Frame(preview_frame)
        tree_container.pack(fill="both", expand=True)

        self._tree = ttk.Treeview(tree_container, show="headings", height=10)
        tree_scroll_y = ttk.Scrollbar(
            tree_container, orient="vertical", command=self._tree.yview
        )
        tree_scroll_x = ttk.Scrollbar(
            tree_container, orient="horizontal", command=self._tree.xview
        )
        self._tree.configure(
            yscrollcommand=tree_scroll_y.set, xscrollcommand=tree_scroll_x.set
        )
        self._tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        self._tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll_y.grid(row=0, column=1, sticky="ns")
        tree_scroll_x.grid(row=1, column=0, sticky="ew")
        tree_container.columnconfigure(0, weight=1)
        tree_container.rowconfigure(0, weight=1)

        # Lower section: left console + right controls
        lower = ttk.Frame(main)
        lower.pack(fill="both", expand=True)
        lower.columnconfigure(0, weight=3)
        lower.columnconfigure(1, weight=2)
        lower.rowconfigure(0, weight=1)

        # Left: scrollable output console
        console_frame = ttk.LabelFrame(lower, text="Output Console", padding=6)
        console_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        console_frame.columnconfigure(0, weight=1)
        console_frame.rowconfigure(0, weight=1)

        self._console = tk.Text(
            console_frame,
            wrap="none",
            font=("Consolas", 9),
            height=16,
            width=62,
        )
        con_scroll_y = ttk.Scrollbar(
            console_frame, orient="vertical", command=self._console.yview
        )
        con_scroll_x = ttk.Scrollbar(
            console_frame, orient="horizontal", command=self._console.xview
        )
        self._console.configure(
            yscrollcommand=con_scroll_y.set, xscrollcommand=con_scroll_x.set
        )

        self._console.grid(row=0, column=0, sticky="nsew")
        con_scroll_y.grid(row=0, column=1, sticky="ns")
        con_scroll_x.grid(row=1, column=0, sticky="ew")

        con_bar = ttk.Frame(console_frame)
        con_bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(con_bar, text="Clear Console", command=self.clear_console).pack(
            side="right"
        )

        # Right: organized cleaning & inspection panels
        controls = ttk.Frame(lower)
        controls.grid(row=0, column=1, sticky="nsew")
        controls.columnconfigure(0, weight=1)

        self._build_column_panel(controls)
        self._build_row_panel(controls)
        self._build_nan_panel(controls)
        self._build_dataset_panel(controls)

        # Status bar
        status_bar = ttk.Label(
            self.root,
            textvariable=self._status_var,
            relief="sunken",
            anchor="w",
            padding=(8, 3),
        )
        status_bar.pack(side="bottom", fill="x")

    def _build_column_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Selected Column Operations", padding=8)
        frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        frame.columnconfigure(0, weight=1)

        row0 = ttk.Frame(frame)
        row0.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(row0, text="Column:").pack(side="left", padx=(0, 6))
        self._col_combo = ttk.Combobox(
            row0, textvariable=self._selected_col_var, state="disabled", width=22
        )
        self._col_combo.pack(side="left", fill="x", expand=True)

        row1 = ttk.Frame(frame)
        row1.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self._rename_btn = ttk.Button(row1, text="Rename", command=self.rename_column)
        self._rename_btn.pack(side="left", padx=(0, 4))
        self._drop_col_btn = ttk.Button(row1, text="Remove", command=self.drop_column)
        self._drop_col_btn.pack(side="left", padx=(0, 4))
        self._print_col_btn = ttk.Button(row1, text="Print", command=self.print_column)
        self._print_col_btn.pack(side="left", padx=(0, 4))
        self._desc_col_btn = ttk.Button(row1, text="Describe", command=self.describe_column)
        self._desc_col_btn.pack(side="left", padx=(0, 4))
        self._nonnum_btn = ttk.Button(
            row1, text="Check Non-Numerics", command=self.check_nonnumerics
        )
        self._nonnum_btn.pack(side="left")

        row2 = ttk.Frame(frame)
        row2.grid(row=2, column=0, sticky="ew")
        ttk.Label(row2, text="Change dtype to:").pack(side="left", padx=(0, 6))
        self._dtype_combo = ttk.Combobox(
            row2,
            textvariable=self._dtype_var,
            values=DTYPE_OPTIONS,
            state="readonly",
            width=15,
        )
        self._dtype_combo.pack(side="left", padx=(0, 6))
        self._dtype_btn = ttk.Button(row2, text="Apply", command=self.change_dtype)
        self._dtype_btn.pack(side="left")

    def _build_row_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Row & Cell Editing", padding=8)
        frame.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        row0 = ttk.Frame(frame)
        row0.pack(fill="x")
        ttk.Label(row0, text="Row #:").pack(side="left", padx=(0, 4))
        ttk.Entry(row0, textvariable=self._row_idx_var, width=6).pack(
            side="left", padx=(0, 8)
        )
        ttk.Label(row0, text="New value:").pack(side="left", padx=(0, 4))
        ttk.Entry(row0, textvariable=self._new_val_var, width=16).pack(
            side="left", fill="x", expand=True, padx=(0, 8)
        )
        self._update_row_btn = ttk.Button(
            row0, text="Update Cell", command=self.update_row
        )
        self._update_row_btn.pack(side="left", padx=(0, 4))
        self._remove_row_btn = ttk.Button(
            row0, text="Delete Row", command=self.remove_row
        )
        self._remove_row_btn.pack(side="left")

    def _build_nan_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Missing Values (NaN)", padding=8)
        frame.grid(row=2, column=0, sticky="ew", pady=(0, 6))

        row0 = ttk.Frame(frame)
        row0.pack(fill="x", pady=(0, 6))
        self._nan_check_btn = ttk.Button(
            row0, text="Check NaNs", command=self.check_nan_values
        )
        self._nan_check_btn.pack(side="left", padx=(0, 6))
        self._nan_replace_btn = ttk.Button(
            row0, text="Replace NaN with:", command=self.replace_nans
        )
        self._nan_replace_btn.pack(side="left", padx=(0, 4))
        ttk.Entry(row0, textvariable=self._nan_replace_var, width=10).pack(
            side="left"
        )

        row1 = ttk.Frame(frame)
        row1.pack(fill="x")
        self._nan_drop_btn = ttk.Button(
            row1, text="Drop Rows with NaN (Col)", command=self.drop_nans
        )
        self._nan_drop_btn.pack(side="left", padx=(0, 6))
        self._nan_mean_btn = ttk.Button(
            row1, text="Fill NaN with Mean (Col)", command=self.nans_to_mean
        )
        self._nan_mean_btn.pack(side="left")

    def _build_dataset_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Dataset Inspection & Duplicates", padding=8)
        frame.grid(row=3, column=0, sticky="ew")

        row0 = ttk.Frame(frame)
        row0.pack(fill="x", pady=(0, 6))
        self._desc_all_btn = ttk.Button(
            row0, text="Describe Data", command=self.describe_data
        )
        self._desc_all_btn.pack(side="left", padx=(0, 6))
        self._print_all_btn = ttk.Button(
            row0, text="Print All Data", command=self.print_all_data
        )
        self._print_all_btn.pack(side="left", padx=(0, 6))
        self._dup_check_btn = ttk.Button(
            row0, text="Check Duplicates", command=self.check_duplicates
        )
        self._dup_check_btn.pack(side="left", padx=(0, 6))
        self._dup_drop_btn = ttk.Button(
            row0, text="Remove Duplicates", command=self.remove_duplicates
        )
        self._dup_drop_btn.pack(side="left")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-o>", lambda _e: self.load_file(False))
        self.root.bind("<Control-r>", lambda _e: self.reload_file())
        self.root.bind("<Control-s>", lambda _e: self.save_file())
        self.root.bind("<Control-S>", lambda _e: self.save_as_file())
        self.root.bind("<Control-z>", lambda _e: self.undo())
        self.root.bind("<Control-q>", lambda _e: self._on_closing())
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

    # ------------------------------------------------------- Console & UI --

    def _log(self, text: str) -> None:
        if not text.endswith("\n"):
            text += "\n"
        self._console.insert("end", text)
        self._console.see("end")

    def clear_console(self) -> None:
        self._console.delete("1.0", "end")

    def _on_tree_select(self, _event: tk.Event) -> None:
        selection = self._tree.selection()
        if not selection:
            return
        values = self._tree.item(selection[0], "values")
        if values:
            self._row_idx_var.set(str(values[0]))

    def _push_undo(self) -> None:
        if self._df is None:
            return
        self._undo_stack.append(self._df.copy())
        if len(self._undo_stack) > MAX_UNDO_STEPS:
            self._undo_stack.pop(0)

    def _mark_modified(self, flag: bool = True) -> None:
        self._modified = flag
        self._update_controls_state()
        self._update_status()

    def _update_controls_state(self) -> None:
        has_file = self._df is not None
        has_cols = self._df is not None and len(self._df.columns) > 0
        has_rows = self._df is not None and len(self._df) > 0
        can_undo = len(self._undo_stack) > 0

        file_state = "normal" if has_file else "disabled"
        col_state = "normal" if has_cols else "disabled"
        row_state = "normal" if (has_cols and has_rows) else "disabled"

        self._file_menu.entryconfig("Reload Original CSV", state=file_state)
        self._file_menu.entryconfig("Save", state=file_state)
        self._file_menu.entryconfig("Save As...", state=file_state)
        self._edit_menu.entryconfig("Undo", state="normal" if can_undo else "disabled")
        self._edit_menu.entryconfig("Restore Original Data", state=file_state)

        self._save_btn.config(state=file_state)
        self._reload_btn.config(state=file_state)
        self._undo_btn.config(state="normal" if can_undo else "disabled")

        self._col_combo.config(state="readonly" if has_cols else "disabled")
        for btn in (
            self._rename_btn,
            self._drop_col_btn,
            self._print_col_btn,
            self._desc_col_btn,
            self._nonnum_btn,
            self._dtype_btn,
            self._nan_replace_btn,
            self._nan_drop_btn,
            self._nan_mean_btn,
        ):
            btn.config(state=col_state)

        self._update_row_btn.config(state=row_state)
        self._remove_row_btn.config(state=row_state)

        for btn in (
            self._nan_check_btn,
            self._desc_all_btn,
            self._print_all_btn,
            self._dup_check_btn,
            self._dup_drop_btn,
        ):
            btn.config(state=file_state)

    def _refresh_column_selector(self, preferred: str | None = None) -> None:
        col_names = list(self._df.columns) if self._df is not None else []
        self._col_combo["values"] = col_names

        if not col_names:
            self._selected_col_var.set("")
            return

        if preferred is not None and preferred in col_names:
            self._selected_col_var.set(preferred)
        elif self._selected_col_var.get() not in col_names:
            self._selected_col_var.set(col_names[0])

    def _refresh_preview(self) -> None:
        self._tree.delete(*self._tree.get_children())
        if self._df is None or len(self._df.columns) == 0:
            self._tree["columns"] = ()
            return

        col_names = [str(c) for c in self._df.columns]
        col_ids = ["row_idx"] + [f"col_{i}" for i in range(len(col_names))]
        self._tree["columns"] = col_ids

        self._tree.heading("row_idx", text="#")
        self._tree.column("row_idx", width=55, minwidth=45, anchor="e", stretch=False)

        for col_id, name in zip(col_ids[1:], col_names):
            self._tree.heading(col_id, text=name)
            col_width = max(90, min(220, len(name) * 9 + 24))
            self._tree.column(col_id, width=col_width, minwidth=70, stretch=False)

        preview_df = self._df.head(MAX_PREVIEW_ROWS)
        for row_idx, row_tuple in enumerate(preview_df.itertuples(index=False, name=None)):
            formatted = [str(row_idx)]
            for val in row_tuple:
                if pd.isna(val):
                    text = "NaN"
                else:
                    text = str(val)
                    if len(text) > MAX_CELL_CHARS:
                        text = text[: MAX_CELL_CHARS - 1] + "…"
                formatted.append(text)
            self._tree.insert("", "end", values=formatted)

    def _update_status(self, extra: str | None = None) -> None:
        if self._df is None or self._filepath is None:
            self._status_var.set(extra or "No CSV file loaded.")
            self.root.title(APP_TITLE)
            return

        rows, cols = self._df.shape
        total_nans = int(self._df.isna().sum().sum())
        sep_display = "\\t" if self._used_delimiter == "\t" else self._used_delimiter
        star = "*" if self._modified else ""
        state_txt = "Modified" if self._modified else "Saved"

        summary = (
            f"{self._filepath.name}{star} | {rows} rows × {cols} cols | "
            f"NaNs: {total_nans} | sep='{sep_display}' dec='{self._used_decimal}' | "
            f"{self._used_encoding} | {state_txt}"
        )
        if extra:
            summary = f"{summary} | {extra}"
        self._status_var.set(summary)
        self.root.title(f"{self._filepath.name}{star} — {APP_TITLE}")

    def _confirm_discard_changes(self) -> bool:
        if not self._modified:
            return True
        return messagebox.askyesno(
            "Unsaved Changes",
            "You have unsaved changes. Discard them and continue?",
            parent=self.root,
        )

    def _get_selected_column(self) -> str | None:
        if self._df is None or len(self._df.columns) == 0:
            messagebox.showinfo(
                "No Data", "Please load a CSV file first.", parent=self.root
            )
            return None
        col_name = self._selected_col_var.get()
        if not col_name or col_name not in self._df.columns:
            messagebox.showwarning(
                "No Column Selected", "Please select a column.", parent=self.root
            )
            return None
        return col_name

    # -------------------------------------------------------- File actions --

    def load_file(self, generate_headers: bool = False) -> None:
        if not self._confirm_discard_changes():
            return

        chosen = filedialog.askopenfilename(
            title="Open CSV File (Generate Headers)" if generate_headers else "Open CSV File",
            filetypes=FILE_TYPES,
            parent=self.root,
        )
        if not chosen:
            return  # Preserve currently open file if user cancels

        self._load_path(Path(chosen), generate_headers=generate_headers)

    def reload_file(self) -> None:
        if self._filepath is None:
            return
        if not self._confirm_discard_changes():
            return
        if not self._filepath.exists():
            messagebox.showerror(
                "File Not Found",
                f"The file no longer exists:\n{self._filepath}",
                parent=self.root,
            )
            return
        self._load_path(
            self._filepath, generate_headers=self._loaded_without_headers
        )

    def _load_path(self, path: Path, generate_headers: bool) -> None:
        delimiter = DELIMITER_OPTIONS.get(self._delimiter_var.get())
        decimal = self._decimal_var.get()

        try:
            df, encoding, used_sep = read_csv_smart(
                path,
                delimiter=delimiter,
                decimal=decimal,
                generate_headers=generate_headers,
            )
        except Exception as exc:
            messagebox.showerror(
                "Load Error", f"Failed to load CSV file:\n{exc}", parent=self.root
            )
            return

        if len(df.columns) == 0:
            messagebox.showwarning(
                "Empty File",
                "The selected CSV file contains no columns.",
                parent=self.root,
            )
            return

        self._filepath = path
        self._raw_df = df.copy()
        self._df = df.copy()
        self._undo_stack.clear()
        self._used_encoding = encoding
        self._used_delimiter = used_sep
        self._used_decimal = decimal
        self._loaded_without_headers = generate_headers
        self._modified = False

        self.clear_console()
        self._refresh_column_selector()
        self._refresh_preview()
        self._update_controls_state()
        self._update_status("Loaded")
        self._log(
            f"Loaded '{path.name}' ({df.shape[0]} rows × {df.shape[1]} cols, "
            f"sep={used_sep!r}, dec={decimal!r}, encoding={encoding})."
        )

    def save_file(self) -> None:
        if self._df is None or self._filepath is None:
            messagebox.showinfo(
                "No Data", "Please load a CSV file first.", parent=self.root
            )
            return
        self._write_csv(self._filepath)

    def save_as_file(self) -> None:
        if self._df is None:
            messagebox.showinfo(
                "No Data", "Please load a CSV file first.", parent=self.root
            )
            return

        chosen = filedialog.asksaveasfilename(
            title="Save CSV As",
            defaultextension=".csv",
            filetypes=FILE_TYPES,
            initialfile=self._filepath.name if self._filepath else "cleaned.csv",
            parent=self.root,
        )
        if not chosen:
            return

        target = Path(chosen)
        if self._write_csv(target):
            self._filepath = target
            self._update_status("Saved")

    def _write_csv(self, target: Path) -> bool:
        assert self._df is not None
        try:
            atomic_write_csv(
                self._df,
                target,
                sep=self._used_delimiter,
                decimal=self._used_decimal,
            )
        except OSError as exc:
            messagebox.showerror(
                "Save Error", f"Failed to save file:\n{exc}", parent=self.root
            )
            return False

        self._modified = False
        self._update_controls_state()
        self._update_status("Saved")
        self._log(f"Saved to: {target}")
        return True

    # ---------------------------------------------------- Undo & restore --

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._df = self._undo_stack.pop()
        self._modified = True
        self._refresh_column_selector()
        self._refresh_preview()
        self._update_controls_state()
        self._update_status("Undone")
        self._log("Undid last change.")

    def restore_original(self) -> None:
        if self._raw_df is None:
            return
        if not messagebox.askyesno(
            "Restore Original Data",
            "Revert all changes back to the originally loaded dataset?",
            parent=self.root,
        ):
            return
        self._push_undo()
        self._df = self._raw_df.copy()
        self._modified = False
        self._refresh_column_selector()
        self._refresh_preview()
        self._update_controls_state()
        self._update_status("Restored")
        self._log("Restored original loaded dataset.")

    # --------------------------------------------------- Column operations --

    def rename_column(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        new_name = simpledialog.askstring(
            "Rename Column",
            f"Rename '{col_name}' to:",
            initialvalue=col_name,
            parent=self.root,
        )
        if new_name is None:
            return

        new_name = new_name.strip()
        if not new_name:
            messagebox.showwarning(
                "Invalid Name", "Column name cannot be empty.", parent=self.root
            )
            return
        if new_name == col_name:
            return
        if new_name in self._df.columns:
            messagebox.showerror(
                "Duplicate Name",
                f"A column named '{new_name}' already exists.",
                parent=self.root,
            )
            return

        self._push_undo()
        self._df = self._df.rename(columns={col_name: new_name})
        self._refresh_column_selector(preferred=new_name)
        self._refresh_preview()
        self._mark_modified(True)
        self._log(f"Renamed column '{col_name}' -> '{new_name}'.")

    def drop_column(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        self._push_undo()
        self._df = self._df.drop(columns=[col_name])
        self._refresh_column_selector()
        self._refresh_preview()
        self._mark_modified(True)
        self._log(f"Removed column '{col_name}'.")

    def print_column(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        if len(self._df) > PRINT_ALL_WARN_ROWS:
            if not messagebox.askyesno(
                "Large Output",
                f"Column '{col_name}' has {len(self._df)} rows. Print all values to console?",
                parent=self.root,
            ):
                return

        self._log(f"--- Column '{col_name}' ({self._df[col_name].dtype}) ---")
        self._log(self._df[col_name].to_string())

    def describe_column(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        series = self._df[col_name]
        missing = int(series.isna().sum())
        self._log(f"--- Describe '{col_name}' (dtype={series.dtype}, NaN={missing}) ---")
        self._log(series.describe().to_string())

    def check_nonnumerics(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        bad_rows, existing_nans = find_non_numeric_rows(self._df, col_name)
        if not bad_rows.empty:
            self._log(
                f"--- Non-numeric values in '{col_name}' "
                f"({len(bad_rows)} row(s); {existing_nans} existing NaN(s) excluded) ---"
            )
            self._log(bad_rows.to_string())
        else:
            msg = f"All non-null values in column '{col_name}' are numeric."
            if existing_nans > 0:
                msg += f"\n(Note: column also contains {existing_nans} missing/NaN value(s).)"
            messagebox.showinfo("Numeric Check", msg, parent=self.root)

    def change_dtype(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        target_label = self._dtype_var.get()
        try:
            converted, detail = convert_series_dtype(self._df[col_name], target_label)
        except Exception as exc:
            messagebox.showerror(
                "Conversion Error",
                f"Could not convert '{col_name}' to {target_label}:\n{exc}",
                parent=self.root,
            )
            return

        self._push_undo()
        self._df[col_name] = converted
        self._refresh_preview()
        self._mark_modified(True)
        self._log(f"Column '{col_name}': {detail}")

    # ---------------------------------------------------- Row & cell edits --

    def update_row(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        row_str = self._row_idx_var.get().strip()
        if not row_str:
            messagebox.showerror("Error", "Row number is empty.", parent=self.root)
            return

        try:
            row_idx = int(row_str)
        except ValueError:
            messagebox.showerror(
                "Error", "Invalid row number. Must be an integer.", parent=self.root
            )
            return

        if not (0 <= row_idx < len(self._df)):
            messagebox.showerror(
                "Error",
                f"Row number must be between 0 and {len(self._df) - 1}.",
                parent=self.root,
            )
            return

        raw_val = self._new_val_var.get()
        series = self._df[col_name]
        parsed_val, compatible = parse_scalar_for_series(
            series, raw_val, decimal=self._used_decimal
        )

        self._push_undo()
        try:
            if not compatible:
                # Special case: float value written into an integer column -> widen to float64
                if pd.api.types.is_integer_dtype(series.dtype) and isinstance(
                    parsed_val, float
                ):
                    self._df[col_name] = self._df[col_name].astype("float64")
                    self._df.at[row_idx, col_name] = parsed_val
                    self._log(
                        f"Widened '{col_name}' to float64 and updated row {row_idx} to {parsed_val}."
                    )
                else:
                    convert_ok = messagebox.askyesno(
                        "Type Mismatch",
                        f"Value {raw_val!r} does not match column '{col_name}' dtype ({series.dtype}).\n\n"
                        "Convert the column to text (string) and apply the change?",
                        parent=self.root,
                    )
                    if not convert_ok:
                        self._undo_stack.pop()
                        return
                    self._df[col_name] = self._df[col_name].astype("string")
                    self._df.at[row_idx, col_name] = raw_val
                    self._log(
                        f"Converted '{col_name}' to string and updated row {row_idx} to {raw_val!r}."
                    )
            else:
                # Handle assigning NaN into a non-nullable numpy integer column
                if pd.isna(parsed_val) and pd.api.types.is_integer_dtype(series.dtype):
                    self._df[col_name] = self._df[col_name].astype("Int64")
                    parsed_val = pd.NA
                self._df.at[row_idx, col_name] = parsed_val
                self._log(
                    f"Updated row {row_idx}, column '{col_name}' -> {parsed_val!r}."
                )
        except Exception as exc:
            self._df = self._undo_stack.pop()
            messagebox.showerror(
                "Update Error", f"Failed to update cell:\n{exc}", parent=self.root
            )
            return

        self._refresh_preview()
        self._mark_modified(True)

    def remove_row(self) -> None:
        if self._df is None or len(self._df) == 0:
            messagebox.showinfo(
                "No Data", "No rows available to delete.", parent=self.root
            )
            return

        row_str = self._row_idx_var.get().strip()
        if not row_str:
            messagebox.showerror("Error", "Row number is empty.", parent=self.root)
            return

        try:
            row_idx = int(row_str)
        except ValueError:
            messagebox.showerror(
                "Error", "Invalid row number. Must be an integer.", parent=self.root
            )
            return

        if not (0 <= row_idx < len(self._df)):
            messagebox.showerror(
                "Error",
                f"Row number must be between 0 and {len(self._df) - 1}.",
                parent=self.root,
            )
            return

        self._push_undo()
        self._df = self._df.drop(index=row_idx).reset_index(drop=True)
        self._refresh_preview()
        self._mark_modified(True)
        self._log(f"Deleted row {row_idx} (remaining rows: {len(self._df)}).")

    # ------------------------------------------------------- NaN operations --

    def check_nan_values(self) -> None:
        if self._df is None:
            return

        nan_counts = self._df.isna().sum()
        nan_cols = nan_counts[nan_counts > 0]
        if nan_cols.empty:
            messagebox.showinfo("Missing Values", "No NaN values found.", parent=self.root)
            return

        total_rows = max(1, len(self._df))
        self._log("--- Columns with NaN values ---")
        for col, count in nan_cols.items():
            pct = (int(count) / total_rows) * 100.0
            self._log(f"  - {col}: {int(count)} ({pct:.1f}%)")

    def replace_nans(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        nan_count = int(self._df[col_name].isna().sum())
        if nan_count == 0:
            messagebox.showinfo(
                "No NaN Values",
                f"Column '{col_name}' contains no NaN values.",
                parent=self.root,
            )
            return

        raw_val = self._nan_replace_var.get()
        if raw_val == "":
            raw_val = "0"

        series = self._df[col_name]
        parsed_val, compatible = parse_scalar_for_series(
            series, raw_val, decimal=self._used_decimal
        )

        self._push_undo()
        try:
            if not compatible:
                if pd.api.types.is_integer_dtype(series.dtype) and isinstance(
                    parsed_val, float
                ):
                    self._df[col_name] = series.astype("float64").fillna(parsed_val)
                else:
                    convert_ok = messagebox.askyesno(
                        "Type Mismatch",
                        f"Replacement {raw_val!r} does not match column '{col_name}' dtype ({series.dtype}).\n\n"
                        "Convert the column to text (string) and fill NaN values?",
                        parent=self.root,
                    )
                    if not convert_ok:
                        self._undo_stack.pop()
                        return
                    self._df[col_name] = series.astype("string").fillna(raw_val)
                    parsed_val = raw_val
            else:
                self._df[col_name] = series.fillna(parsed_val)
        except Exception as exc:
            self._df = self._undo_stack.pop()
            messagebox.showerror(
                "Replace Error", f"Failed to replace NaN values:\n{exc}", parent=self.root
            )
            return

        self._refresh_preview()
        self._mark_modified(True)
        self._log(
            f"Replaced {nan_count} NaN value(s) in '{col_name}' with {parsed_val!r}."
        )

    def drop_nans(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        original_rows = len(self._df)
        cleaned = self._df.dropna(subset=[col_name]).reset_index(drop=True)
        dropped_rows = original_rows - len(cleaned)

        if dropped_rows == 0:
            messagebox.showinfo(
                "No Rows Dropped",
                f"Column '{col_name}' has no NaN values.",
                parent=self.root,
            )
            return

        self._push_undo()
        self._df = cleaned
        self._refresh_preview()
        self._mark_modified(True)
        self._log(
            f"Dropped {dropped_rows} row(s) with NaN in '{col_name}' "
            f"(remaining rows: {len(self._df)})."
        )

    def nans_to_mean(self) -> None:
        col_name = self._get_selected_column()
        if col_name is None or self._df is None:
            return

        series = self._df[col_name]
        if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
            messagebox.showerror(
                "Non-Numeric Column",
                f"Column '{col_name}' is not numeric (dtype={series.dtype}).",
                parent=self.root,
            )
            return

        nan_count = int(series.isna().sum())
        if nan_count == 0:
            messagebox.showinfo(
                "No NaN Values",
                f"Column '{col_name}' contains no NaN values.",
                parent=self.root,
            )
            return

        mean_val = series.mean()
        if pd.isna(mean_val):
            messagebox.showerror(
                "Cannot Compute Mean",
                f"Column '{col_name}' has no valid numeric values to average.",
                parent=self.root,
            )
            return

        self._push_undo()
        mean_float = float(mean_val)
        if pd.api.types.is_integer_dtype(series.dtype) and not mean_float.is_integer():
            self._df[col_name] = series.astype("float64").fillna(mean_float)
            note = " (widened to float64)"
        else:
            fill_val = int(mean_float) if pd.api.types.is_integer_dtype(series.dtype) else mean_float
            self._df[col_name] = series.fillna(fill_val)
            note = ""

        self._refresh_preview()
        self._mark_modified(True)
        self._log(
            f"Replaced {nan_count} NaN value(s) in '{col_name}' with mean "
            f"({mean_float:.4g}){note}."
        )

    # ---------------------------------------------- Dataset & duplicates --

    def describe_data(self) -> None:
        if self._df is None:
            return

        self._log(f"--- Dataset Summary ({self._df.shape[0]} rows × {self._df.shape[1]} cols) ---")
        if len(self._df.columns) > 0:
            self._log(self._df.describe(include="all").to_string())
            self._log("\nData types:")
            self._log(self._df.dtypes.to_string())
        else:
            self._log("(No columns)")

    def print_all_data(self) -> None:
        if self._df is None:
            return

        if len(self._df) > PRINT_ALL_WARN_ROWS:
            if not messagebox.askyesno(
                "Large Dataset",
                f"The dataset has {len(self._df)} rows. Printing all rows to the console may be slow.\n\n"
                "Continue anyway?",
                parent=self.root,
            ):
                return

        self._log("--- Full Dataset ---")
        self._log(self._df.to_string())

    def check_duplicates(self) -> None:
        if self._df is None:
            return

        dup_mask = self._df.duplicated(keep=False)
        if not dup_mask.any():
            messagebox.showinfo("Duplicates", "No duplicate rows found.", parent=self.root)
            return

        duplicates = self._df.loc[dup_mask]
        extra_copies = int(self._df.duplicated(keep="first").sum())
        self._log(
            f"--- Duplicate rows ({len(duplicates)} matching rows, {extra_copies} removable copy/copies) ---"
        )
        self._log(duplicates.to_string())

    def remove_duplicates(self) -> None:
        if self._df is None:
            return

        dup_count = int(self._df.duplicated(keep="first").sum())
        if dup_count == 0:
            messagebox.showinfo("Duplicates", "No duplicate rows to remove.", parent=self.root)
            return

        self._push_undo()
        self._df = self._df.drop_duplicates(keep="first").reset_index(drop=True)
        self._refresh_preview()
        self._mark_modified(True)
        self._log(
            f"Removed {dup_count} duplicate row(s) (remaining rows: {len(self._df)})."
        )

    def _on_closing(self) -> None:
        if not self._confirm_discard_changes():
            return
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    DataCleanerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
