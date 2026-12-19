# Data Cleaner v2.0

Data Cleaner is a desktop GUI tool built with Python, Tkinter, and `pandas` for inspecting and cleaning CSV datasets. Version 2.0 replaces the v1.1 prototype with a class-based design (`DataCleanerApp`), a scrollable `ttk.Treeview` data preview, smart CSV import options, dtype-aware editing, undo history, and atomic file saving.

## Features

### Smart CSV Loading & Data Preview
* **Two loading modes:**
  * **`Open CSV...`** (`Ctrl+O`) uses the first row as column headers (`header="infer"`).
  * **`Open (No Headers)...` / `Open CSV (Generate Headers)...`** reads files with `header=None` and assigns column names `1` through `N`.
* **Delimiter & decimal options:** Choose `Auto` delimiter detection (sniffs the first 8,192 characters for `,`, `;`, `\t`, or `|`, defaulting to `,`) or explicitly select `Comma (,)`, `Semicolon (;)`, `Tab (\t)`, or `Pipe (|)`. Supports `.` and `,` decimal separators.
* **Encoding fallback:** Attempts to decode files sequentially using `utf-8-sig`, `utf-8`, `cp1252`, and `latin-1`.
* **Scrollable table preview:** Displays the first 100 rows in a `ttk.Treeview` with vertical and horizontal scrollbars and a 0-based `#` row-index column. Clicking a row populates its index in the **`Row #:`** field. Missing values display as `NaN`, and cell values longer than 48 characters are truncated with `…` in the preview only.
* **Status bar summary:** Displays filename (`*` when modified), row and column counts, total `NaN` count, delimiter, decimal separator, encoding, and `Modified`/`Saved` state.
* **Safe saving & history:**
  * **`Save`** (`Ctrl+S`) and **`Save As...`** (`Ctrl+Shift+S`) write CSV files atomically via a temporary sibling file (`os.fsync` + `os.replace`) in UTF-8 using the delimiter and decimal separator active when the file was loaded.
  * **`Undo`** (`Ctrl+Z`) stores up to 25 previous dataset states.
  * **`Edit` -> `Restore Original Data`** reverts to the initially loaded dataset (keeping the previous state on the undo stack).
  * **`Reload`** (`Ctrl+R`) re-reads the file from disk with the currently selected delimiter/decimal settings and preserves headerless mode.
  * Prompts before discarding unsaved changes on load, reload, or exit. Canceling a file open dialog preserves the currently open file.

### Output Console
* Scrollable monospace console (`Consolas`, size 9, horizontal and vertical scrollbars, `wrap="none"`) that automatically scrolls to the latest entry, with a **`Clear Console`** button.

### Selected Column Operations
* **`Rename`:** Opens a pre-filled dialog without hiding the main window, trims whitespace, rejects empty or duplicate names, and keeps the renamed column selected.
* **`Remove`:** Drops the selected column (handles dropping the last remaining column cleanly).
* **`Print`:** Prints the selected column and its dtype to the console (asks for confirmation if the dataset exceeds 500 rows).
* **`Describe`:** Prints the column's dtype, missing (`NaN`) count, and summary statistics (`describe()`).
* **`Check Non-Numerics`:** Lists rows containing non-null values that cannot be parsed as numbers, keeping existing `NaN` values separate and reporting their count.
* **`Change dtype to:`** (`Apply`):
  * **`int (Int64)`:** Parses via `pd.to_numeric(..., errors="raise")`, rejects fractional values, and converts to nullable `Int64`.
  * **`float (float64)`:** Parses via `pd.to_numeric(..., errors="raise")` and converts to `float64`.
  * **`string`:** Converts to the pandas `string` dtype.
  * **`datetime`:** Converts via `pd.to_datetime(..., errors="coerce")` and reports how many unparseable values became `NaT`.
  * **`boolean`:** Converts to nullable `boolean` from `true`/`false`, `yes`/`no`, `y`/`n`, `t`/`f`, or `1`/`0` (leaving missing values as `pd.NA`), raising an error on unrecognized values.

### Row & Cell Editing
* **`Update Cell`:** Edits the cell at the specified 0-based **`Row #:`** in the selected column. Input is parsed according to the column's dtype and active decimal separator (`""`, `nan`, `na`, `null`, and `none` are treated as missing values).
  * Assigning a missing value to a non-nullable integer column widens it to nullable `Int64`.
  * Assigning a fractional float to an integer column widens it to `float64`.
  * For other type mismatches, prompts whether to convert the column to `string` before applying the edit.
* **`Delete Row`:** Removes the row at the specified 0-based index and resets the DataFrame index (`reset_index(drop=True)`).

### Missing Values (`NaN`)
* **`Check NaNs`:** Prints each column containing `NaN` values along with counts and percentages.
* **`Replace NaN with:`** Replaces missing values in the selected column (default input `0`; empty input falls back to `"0"`) using the same dtype-aware parsing and mismatch prompts as **`Update Cell`**.
* **`Drop Rows with NaN (Col)`:** Drops rows where the selected column is `NaN` and resets the index. Leaves the modified flag unchanged if zero rows are dropped.
* **`Fill NaN with Mean (Col)`:** Supports all numeric non-boolean dtypes and widens integer columns to `float64` when the mean is not an integer.

### Dataset Inspection & Duplicates
* **`Describe Data`:** Prints dataset dimensions, `df.describe(include="all")`, and `df.dtypes.to_string()`.
* **`Print All Data`:** Prints the full DataFrame to the console (asks for confirmation if rows exceed 500).
* **`Check Duplicates`:** Displays all rows participating in full-row duplicates (`keep=False`) and reports how many extra copies can be removed.
* **`Remove Duplicates`:** Drops duplicate rows (`keep="first"`), resets the index, and logs the count removed.

## How to Use

1. Run `DataCleaner_v2.py`.
2. If needed, set **`Delimiter`** (default: `Auto`) and **`Decimal`** (default: `.`) in the top toolbar before loading a file.
3. Click **`Open CSV...`** (`Ctrl+O`) or **`Open (No Headers)...`**.
4. Inspect rows in the preview table (click any row to fill its index into **`Row #:`**) and run **`Describe Data`**, **`Check NaNs`**, or **`Check Duplicates`** to assess data quality.
5. Select a target column from the **`Column:`** dropdown to run column, cell, dtype, or `NaN` operations. Use **`Undo`** (`Ctrl+Z`) or **`Edit` -> `Restore Original Data`** if you need to step back.
6. Save changes with **`Save`** (`Ctrl+S`) or **`Save As...`** (`Ctrl+Shift+S`).

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl+O` | Open CSV file |
| `Ctrl+R` | Reload original CSV file |
| `Ctrl+S` | Save CSV file |
| `Ctrl+Shift+S` | Save CSV as a new file |
| `Ctrl+Z` | Undo last change (up to 25 steps) |
| `Ctrl+Q` | Exit (prompts if unsaved changes exist) |

## Changes from v1.1

* Refactored global variables into `DataCleanerApp` and disabled file, column, and row controls until a CSV is loaded (fixes `NameError` crashes prior to loading).
* Replaced stacked `Canvas`/`Label` preview grids and duplicated loading functions with a single scrollable `ttk.Treeview` preview featuring clickable row selection and a `#` index column.
* Fixed `remove_row()` crashing with `IndexError` on rows ≥ 10 and desynchronizing preview labels from the DataFrame.
* Added `reset_index(drop=True)` after `drop_nans()` and `remove_duplicates()` so row numbers stay aligned across operations.
* Fixed file-open cancellation overwriting the active `filepath` and replaced `asksaveasfile()` + concurrent handle writing with `asksaveasfilename()` and atomic writes (and replaced the bare `except:` on save with explicit error dialogs).
* Fixed `drop_column()` crashing on the last remaining column (`TclError`), and updated `rename_column()` to keep the main window visible, retain selection, and block empty or duplicate names.
* Added dtype-aware parsing for **`Update Cell`** and **`Replace NaN with:`**, upgraded **`Change dtype`** (`Int64`, `string`, `NaT` count reporting, and strict `boolean` parsing), broadened **`Fill NaN with Mean`** to all numeric non-boolean dtypes, excluded existing `NaN`s from **`Check Non-Numerics`**, and replaced the `[:-13]` string slice in **`Describe Data`** with `dtypes.to_string()`.
* Fixed `drop_nans()` marking the dataset modified when zero rows were dropped, added missing newlines to save log messages, and removed the leftover `"PassContainer v. 1.1"` startup print.
* Added a scrollable monospace console, 25-step undo stack, **`Restore Original Data`**, **`Reload`**, smart delimiter/decimal/encoding options, unsaved-change prompts on load/reload/exit, keyboard shortcuts, and a GUI startup check for `pandas`.
* Replaced the leaked `tempfile.mkstemp()` icon and Windows-only `iconbitmap()` call with an in-memory transparent `PhotoImage`.

## Notes & Limitations

* **Preview vs. data:** Only the first 100 rows appear in the preview table, and cell text longer than 48 characters is truncated for display only. All operations and saves act on the full dataset in memory.
* **Save encoding & separators:** Files are written in UTF-8 using the delimiter and decimal separator detected or chosen when loading. Changing the toolbar dropdowns only takes effect when opening or reloading a file.
* **Large console output:** Printing columns or datasets with more than 500 rows triggers a confirmation prompt, as rendering large text blocks in `tk.Text` can be slow.
* **Duplicate scope:** Duplicate detection checks full rows across all columns (`df.duplicated()`).
* **Console font:** The output console uses `Consolas` (size 9); systems without it fall back to a default Tkinter font.

## Requirements & Installation

* **Python 3.10+** (includes `tkinter` on standard Windows installs)
* **`pandas`**

Standard library modules used: `csv`, `os`, `pathlib`, `secrets`, `tkinter`, and `typing`.

Install the required package:

```bash
pip install pandas
```

Run the application:

```bash
python DataCleaner_v2.py
```

*(On Windows, you can rename the file extension to `.pyw` if you prefer launching it without a console window.)*
'
**© Data Animal 2025**
