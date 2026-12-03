# Data Workbench guide

Data Workbench is a local data studio that runs in your browser for cleaning, matching, checking,
analyzing and reshaping any table.

It runs only on this computer. Data Studio listens on a private local address that other
computers cannot reach, and every request needs a key that only your browser tab has.

---

## Data Studio

### Start and stop

Use the **Data Workbench** shortcut (Desktop or Start menu). Data Studio opens in its own window,
using Microsoft Edge or Chrome without tabs or an address bar. Closing the window stops Data
Workbench after about a minute; if tables have unsaved changes, you are asked first. Starting it
while it's already running opens another window on the same session. To recreate the shortcuts,
run `py start.py --shortcut`.

### Home and sample data

With no table in view, Data Studio shows **Home**: big tiles for Clean up, Combine a folder, Connect,
Analyze, Predict, SQL, Reports and Workflows, plus your open and recent files, what's new, and which
engines are installed. Click the **Data Workbench** logo (top left) to come back to it anytime.

A tile that needs a table opens the Files panel; pick a file and it goes straight to that feature.

**Try sample data** loads made-up students (no real people): five term files combined into one table,
plus an Advisors table. It is messy on purpose (capitals, extra spaces, IDs without the L, phones in many
formats) and realistic enough to chart GPA by term, connect or join on Student ID, and predict who is not
retained (the newest term has no Retained value yet, so it's the one to score). The files live in
`%APPDATA%\JaredKing\DataWorkbench\Sample data`; **Show files** in the message opens that folder.

### Open data

- **Files** (left panel): browse folders and click a CSV or Excel file. **Set as start folder** makes
  that folder appear first next time. Recent files are listed at the top.
- **Drag and drop** files anywhere onto the window, or use **Upload a file**.
- **Paste from Excel**: copy cells in Excel (headings in the first row) and paste them to make a table.
- A workbook with several sheets asks which sheet to open, or opens them all as tabs.

Your original files are never changed. **Save copy** (Ctrl+S) writes `<name> (cleaned).xlsx` next to
the original, choosing a new name if that already exists. **Save as…** lets you choose the path,
download Excel or CSV, or save every open table into one workbook. A yellow dot on a tab means
changes that are not saved yet.

### The table

- Click a heading to select a column; Ctrl or Shift adds more. Drag a heading to move columns, drag
  its edge to resize, double-click to rename.
- The heading menu (▾) sorts, filters, renames, inserts or deletes columns, or copies them to a new table.
- Click row numbers to select rows (Shift for a range, Ctrl to add). Right-click for copy, insert
  and delete.
- Double-click a cell, press Enter, or just start typing to edit. Arrow keys and Tab move. Ctrl+C
  copies the selection, ready to paste into Excel.
- **Search this table** finds rows containing text in any column. Filters (from the heading menu)
  show as chips above the table; click a chip to change it, × to remove it.
- Row numbers match Excel: row 1 is the headings, data starts on row 2. Column letters run above.
- Red-edged cells were flagged by a check (hover to see why).
- **Freeze columns up to here** (heading menu) keeps columns visible while you scroll sideways.
- **Copy to another table…** (heading menu) copies columns into another open table or a new one.
- Values formatted with **Format cells** show in that format; the underlying data is unchanged.
- Filters include dates: by year, by month, before, after or between two dates.
- Right-click a tab and choose **Reload from file** when the original file has been updated (undoable).

### Clean up (one click)

**Clean up** (above the table, or **Review fixes** in Insights) looks at every column and proposes
the usual fixes: extra spaces, broken characters, name capitalization, ID format, lowercase
emails and phone format. It recognizes name, ID, email and phone columns from their headings and
values, and leaves other columns alone. Untick anything you want to keep; all changes show in yellow
first, and **Apply fixes** makes them as one change you can undo. Tick **Remember these choices**
to make them your default.

Name capitalization follows common rules: JANE O'NEIL → Jane O'Neil, mcdonald jr → McDonald Jr,
HENRY FORD III → Henry Ford III. Capitals that look intentional (DeShawn, LaToya, MacArthur) are
kept. Names it can't be sure about, such as MACARTHUR (MacArthur or Macarthur?), are flagged in
the Quality report instead of guessed. Saved workflows from 6.x keep the old capitalization.

### Clean everything (any kind of data)

**Clean everything** (the yellow button above the table) does the whole job in one click, for any table:
students, orders, customers, products, staff. It reads each column's values (not just the heading) to tell
what it holds, then:

- applies the standard fixes above (spaces, broken characters, names, IDs, emails, phones);
- writes every other column one consistent way, following the way most of that column is already written:
  dates, money, numbers, percentages, yes/no, ZIP codes, states, codes (ORD-1001) and category spellings;
- **moves values that are in the wrong column**, such as an email typed into Phone;
- **fills gaps from other open files**: open the second file (for example a customer list) next to the table,
  then press Clean everything on the table you want completed. Rows are matched on an ID, email or phone;
  only blank cells are filled, and columns that describe the person (such as Tier) are added. Cells where
  the two files disagree are left as they were and counted in the message;
- removes exact duplicate rows.

It is one change: **Undo** reverses all of it. History lists each part.

### Explain this table

**Explain this table** (left rail, or Ctrl+K) lists every column in plain words: what it holds, how full it
is, its most common values and its range. Under that are **numbers that look out of place**, such as a
$138,080 charge where most are $10,000 to $31,000, with the row number to check. Long-tailed amounts
(incomes, logins) are judged fairly, so only values that are odd even for them are listed. Codes and ID
numbers are never flagged. Insights › Export to Excel adds both lists to the workbook, with a chart of the
trends.

### Insights (right panel)

With nothing selected the panel summarizes the table and lists **suggested fixes** across all
columns, such as phones in mixed formats, IDs not in standard form, extra spaces, all-caps names,
numbers stored with commas or repeated rows. **Preview** opens the matching tool already set up.

Select one column to see how full it is, what kind of values it holds, the most common values
(click one to filter to it), the formats seen (letters become A/a and digits 9, so inconsistent
entries stand out), and a distribution for numbers.

### Use a tool

1. Pick a tool from **Tools** (left), from a suggestion, or press **Ctrl+K** and type what you want
   ("phone", "dedupe", "vlookup", "save"). Pin favourites with ☆.
2. Selected columns fill the tool's **Columns** box. Settings appear below; rarely needed ones are
   under **Show more options**. **?** shows a small before/after example.
3. **Rows**: All, only the rows your filter or search shows, or only selected rows.
4. **Live preview**: changed cells turn yellow in the table and the panel lists the changes, with the
   old value struck through. New columns appear in yellow at the right. Problems the tool found
   (for example an invalid phone) are counted. Nothing changes until you choose **Apply** (Ctrl+Enter).
5. Every change can be undone (Ctrl+Z) and redone (Ctrl+Y). **History** (bottom bar) lists them.

On very large tables (over 50,000 rows) the live preview estimates from a sample so it stays quick.
Apply always changes every row in scope.

### Steps and workflows

**Add to steps** collects several tools; the **Steps** panel lets you reorder, switch off, edit or
remove them, preview them together, and **Run all steps** as one undoable change.

**Save as workflow** keeps the steps for later. **Workflows** (left) runs a saved workflow on any
table: if this table names a column differently, you match it once in the run dialog; if a step
uses another table, you choose which open table to use. Workflows can be exported to a .json file
and imported on another computer. **Use this table's history** turns what you already did into
steps, so a cleanup done once by hand becomes repeatable.

Workflows saved in 6.x appear here and still run, including steps from tools that are no longer
listed (they were merged into others).

### Quality report

Checks (Check emails, Check required, and the review notes that cleaning tools add) are kept apart
from your data and are never saved into it. **Quality report** lists every flagged cell; click a
row to jump to it. If you change a column after checking it, its check is marked out of date
until you run the tool again; checks on other columns stay valid.

### Predict next term's number (GPA)

In **Predict**, choose **Next term's number**. Pick the number (GPA), the ID column (Student ID) and
the time column (Term); it needs one row per student per term, which **Combine a folder** produces.

1. **What to predict**: optionally set a line to watch, such as 2.0 for GPA probation.
2. **What else it learns from**: it always uses the number now, how it changed since the previous term
   and how many terms the student has; add columns such as Credits, Hold or Major.
3. **How good is it**: the typical miss (for example ±0.32 GPA points) measured on students it never
   learned from, and how much better that is than assuming nothing changes.
4. **Open the predictions**: a new table of everyone in the latest term with the predicted value, a
   likely range (8 in 10 real results land inside it), the chance of falling below your line (riskiest
   first) and what is pulling each one down. **Then: a briefing** opens Insights on that table to show
   which groups are projected lowest.

### Insights: a briefing, groups to watch, what to do

Switch to **Insights** (next to Table). It reads the table and writes a short briefing:

- **What it looks at** (top line): the outcome (for example *Readmitted within 30 days*, *Not
  retained*), averages to follow (Charges, GPA), the time column (Term, Month, or a date read month by
  month) and the groups to compare (Payer, Unit, Major). **Change what it looks at** if it guessed wrong.
- **The most important things**: written the way you'd say them, for example *"Heart failure
  (Dx Description): 24% readmitted within 30 days, vs 16% overall (1.5×)"*, with how it has moved
  lately, what else that group has in common, and how many more cases that is than if the group
  matched everyone. Buttons show those rows or rank them in Predict.
- **Groups to watch**: groups clearly worse than overall (not just by chance), or slipping ("New
  problem" means it was in line before and has slipped recently, measured against everyone over the
  same months). Click a row for a chart of the group against everyone.
- **Trends**: each number over time. Monthly data compares the last three months with three months
  a year before, so one odd month can't create a trend. A month that has only just started is left
  out. A best guess for next is shown only when its range is narrow enough to be useful.
- Amounts are shown as money ($22,198), months as *Oct 2025*, and the same quarter written two ways
  (2025-Q2, 2025 Q2) counts as one.

**Show these** filters the table to that group; clear the filter to go back. **Export to Excel**
saves the briefing, with what each column holds and any unusual numbers. Save a project and add the
next period's file: the briefing rebuilds itself.

### Analyze: charts, trends and a dashboard

Switch **Table / Analyze** at the top left of the table (or Ctrl+K, "Analyze").

- Build a chart by finishing the sentence: *Show* rate (%) of / average / median / total / number of
  rows / share of rows / number of different … *of* a column *by* a column, *split by* another column.
  It opens on the most useful chart it can find: the outcome rate over time (for example readmissions
  by month), otherwise the main number by period.
- **Rate (%) of** an outcome counts only rows whose answer is known, and leaves a period blank when
  most answers aren't in yet (loans still running), instead of showing a false 100%.
- Daily dates can be charted month by month (*Discharge Date (month)*).
- Terms sort in time order (Fall 2024, Spring 2025, 2025 Fall, Banner codes like 202510). Time runs
  as lines; everything else as bars. **Bars / Lines** overrides it.
- The chips above the chart say what changed from the last term to the one before it.
- **Numbers** under every chart shows the exact values and how many rows each one is based on.
  Cells that aren't numbers (W, I, blank) are left out and counted, never treated as 0.
- **Click a bar, a point or a row in Numbers** to filter the table to it. Every chart and the table
  follow the filter chips, so you can drill in (Graduate → Nursing) and clear a chip to step back.
- **Distribution** shows how a number column is spread: average, median, quarters, lowest, highest
  and spread, with one line per group. Groups are compared as a % of each group, so a small group
  isn't drowned out by a big one.
- **Pin to dashboard** keeps a chart under the builder. Pinned charts recalculate whenever the data or
  filters change and are saved in your project, so reopening a project brings your dashboard back.
- **Open as table** turns the numbers into a new table you can clean, save or export.
- **Download image** saves a PNG for an email or slide.
- **Forecast next 2** (on charts over time) continues the line with a dashed projection and a shaded
  range. Each period is based on the same period in earlier years (Fall from past Falls, December from
  past Decembers), so a regular seasonal dip isn't mistaken for a decline. The chart says how far off
  the method was when tested on your past terms. Forecasts stay on when you pin the chart.

### Predict: who is likely to have an outcome, and why

Switch to **Predict** (next to Table and Analyze). Everything runs on this computer. The screen walks
through four numbered steps: what to predict, what it learns from, how good it is, and how to use it.

1. **Pick the outcome**: "Predict which rows will have *Retained* = *No*". Any column with 2 to 6
   values works (Retained, Persisted, Graduated, Passed ...). Rows where it's blank, such as
   current students, aren't learned from but can be scored afterwards.
2. **Pick the columns to learn from.** Columns that would mislead are left out, and each one says why:
   - IDs and names: different for every student.
   - Terms: future terms won't match.
   - Mostly blank columns.
   - Personal characteristics such as gender or ethnicity: left out of the model but used for the fairness check.
   - Columns that give the answer away, such as a withdrawal date.

   You can tick any of them back in.
3. **Pick groups for the fairness check**, then **Build model**.

What you get, all measured on rows the model didn't learn from (5-fold cross-validation):

- **A verdict in plain words**, for example: "If you reach out to the top 20% it ranks highest, you
  reach 40% of everyone who left: 2.0× better than random." Ranking quality runs from 0.5
  (guessing) to 1 (perfect). Anything above 0.9 gets a warning to check for a giveaway column.
- **What drives it**: which columns matter most and in which direction (for example "Higher GPA
  lowers the chance; going from 2.2 to 3.8 multiplies the odds by 0.07").
- **Can you trust the percentages?**: predicted against what actually happened, in 10 groups.
- **Fairness across each group you picked**: how many really had the outcome, the average prediction,
  how many are marked High, how many of the real cases it catches, and false alarms. Large gaps are
  spelled out.
- **Before you use it**: the caveats. These are patterns, not causes. Use the predictions to decide
  who to reach out to first, never to deny anyone something.

**Use it**:

- **Add prediction columns** adds Predicted chance (%), Prediction level (High / Medium / Low) and
  Prediction reasons (what raises that row's chance most, for example "GPA 1.7 (typical 2.99)").
  You can score this table or any other open table with the same columns, such as next term's list.
  Undo removes the columns. A Refresh from source doesn't re-add them; score again after refreshing.
- **Open highest-chance list** opens a new table sorted from highest chance down, ready for outreach.
  Tick **High only** to keep just the High rows.

Your column choices are saved in your project. The model itself is rebuilt with one click and never
stored, so no student data ends up in project files.

### SQL: query and join open tables

Switch to **SQL** (next to Predict). Write a query, press **Run** or Ctrl+Enter, and the first 200
rows show below with the total count. Everything runs on this computer with DuckDB.

- `this` is the table you're on. Other open tables are listed on the right by a simple name
  (`advisors`, `fall_2024_roster`); click a table or column to insert it. Names with spaces go in
  double quotes: `"Student ID"`.
- **Examples…** fills in starters using your real columns; **Recent…** brings back earlier queries.
- Blank cells are NULL, so `COUNT(GPA)` counts filled GPAs and `WHERE Email IS NULL` finds blanks.
- **Numbers as numbers** (on by default) treats columns that hold only plain numbers as numbers, so
  `AVG(GPA)` and `GPA >= 3` just work. Columns named like IDs, phones, ZIPs or codes always stay
  text, keeping leading zeros. `num(Credits)` reads text such as `1,200`, `$40` or `85%` as a number.
- `ORDER BY term_sort(Term)` sorts terms in time order (Spring 2024 before Fall 2024; also `SP25`
  and Banner codes like `202510`), the same way Analyze does.
- **Open as table** runs the query on every row and opens the result as a new table: clean, chart,
  predict or save it like any other. **Refresh** re-runs the query against the current tables, and a
  saved project rebuilds it.
- SQL only reads: it can't change your tables, open files or reach the internet. One query at a
  time; a query that runs longer than 45 seconds is stopped. Queries read whole tables (filters on
  the Table view don't apply).

Useful patterns: `GROUP BY Term`, `LEFT JOIN advisors USING ("Student ID")`, `ANTI JOIN` (rows with
no match), `QUALIFY ROW_NUMBER() OVER (PARTITION BY "Student ID" ORDER BY Term DESC) = 1` (latest
row per student), `PIVOT this ON Term USING COUNT(*)`, `SUMMARIZE this`.

### Export a report

**Export report…** sits on every chart, on the dashboard and in Predict (or press Ctrl+K and type "report").
Tick what to include:

- the chart on screen
- the pinned dashboard
- the prediction results
- optionally the rows themselves

Then choose what to make:

- **Excel workbook**: a Summary sheet with the table, row count, filters and date, then one sheet per
  chart. Each chart sheet has its numbers (with forecast and forecast range) beside a real Excel chart
  you can click, restyle or paste into PowerPoint. The Prediction sheet has the verdict, drivers, the
  "can you trust it" check with its own chart, fairness tables and caveats.
- **PDF**: the same content laid out for reading and printing, made by Edge on this computer.

Both files save next to the source file by default. Neither one changes your data. If Edge isn't
available, **Print or save as PDF yourself…** opens the report so you can use Edge's own print dialog.

### Combine a folder and refresh

**Files › Combine a folder…** stacks every CSV and Excel file in a folder (optionally including
subfolders, a file-name pattern such as `*Fall*`, and a particular sheet) into one table. **Check
files** first shows each file's row count, anything that couldn't be read, and how columns line
up: "Student ID", "StudentID" and "student_id" become one column, and you can rename any of them.
A **Source file** column records where each row came from.

Any table that came from a file or folder has a **Refresh** button. Refresh reads the file or folder
again (picking up new or changed files) and re-runs every tool step you applied, as one change you
can undo. Changes you typed by hand into cells are not repeated, so use tools for anything you want
to keep.

### Connect two tables

**Connect** (above the table) checks how this table lines up with another open one before you bring
anything across. It suggests the matching columns by looking at which values the tables share,
even when the headings differ. You then see:

- the share of rows on each side that find a partner, and how many don't;
- whether it's one-to-one or whether keys repeat (one-to-many or many-to-many);
- matches that only work once IDs are standardized, with a button to fix them;
- near misses that would match if spaces or punctuation were ignored.

From there: **Bring columns over…** opens Lookup / return fields already set up, **Unmatched → new
table** lists the rows with no partner on either side, and **Remember this connection** keeps it in
your project.

### Projects

**⋯ › Save project…** saves a small `.dwproj` file listing where every open table comes from, the
tool steps applied to each, and your connections. It contains no data. Opening it (from the Files
panel or **⋯ › Open project…**) rebuilds everything from the current files, so a project is a
repeatable report: drop next term's files in the folder, open the project, save the result.

### Working with two tables

Open both. Tools that use another table (**Lookup / return fields**, **Fill from another table**,
**Find person & return**, **Append rows**, **Compare tables**, and **Count duplicates** across
files) let you choose the table and match columns. Table names are how saved workflows refer to
other tables; double-click a tab to rename it. Right-click a tab to open it in a new browser window,
for a second monitor.

### Settings and your own rules

**⋯ › Settings** sets the rules the tools use:

- **Student / record ID**: its name (shown on tools), prefix letters and number of digits. The
  defaults are `L` and 8 digits (L12345678), exactly as before.
- **Phone numbers**: number of digits, country code to strip, the display format such as
  `(AAA) BBB-CCCC` or `AAA.BBB.CCCC`, and the extension text.
- **Your country** (United States unless you change it): decides the only truly unclear values.
  In the US, `1,234` is one thousand two hundred thirty-four and `03/04/2025` is March 4. Pick Germany,
  France, Brazil and the like and `1,234` means one point two three four; pick the UK, Australia, India
  and the like and `03/04/2025` means 3 April. A column that already shows its habit (a `25/03` somewhere,
  or `1.234,50`) is read the way it's written whatever the country. The choice is kept between sessions.
- **Appearance**: match Windows, light or dark. **Start folder** for the Files panel.


### Your own tools (plugins)

**Settings › Open plugins folder** opens `%APPDATA%\JaredKing\DataWorkbench\plugins`. Each `.py`
file there becomes a tool under **My plugins** after **Reload plugins**. The folder starts with
`example_initials.py`, a complete working example to copy. A plugin describes its settings the
same way built-in tools do, so its form, preview, undo, steps and workflows all work
automatically. Plugins run as ordinary Python on your computer, so only add files you trust.

### Keyboard

| Keys | Action |
|---|---|
| Ctrl+K | Find any tool, workflow, table or action |
| Ctrl+Enter | Apply the open tool |
| Ctrl+Z / Ctrl+Y | Undo / redo |
| Ctrl+S | Save a copy |
| Ctrl+F | Search the table |
| Ctrl+O | Files panel |
| Ctrl+Shift+F | Focus on the table (hide the side panels) |
| Esc | Close a menu, dialog or tool |

### Stopping

Close the window, or choose **⋯ › Stop Data Workbench**. Open tables are not saved automatically,
so save what you need first.

### All tools

### Clean text

| Tool | What it does |
|---|---|
| Trim spaces | Remove leading, trailing and repeated spaces. |
| Repair broken characters | Fix text that was decoded with the wrong encoding (for example JosÃ© → José). |
| Capitalize names | Capitalize each part of a name (JANE SMITH → Jane Smith). |
| lowercase | Convert text to lowercase. |
| UPPERCASE | Convert text to uppercase. |
| Clean name punctuation | Remove stray word-ending apostrophes; internal apostrophes, accents and hyphens stay. |
| Find & replace | Replace literal text in the selected columns. |
| Change name order | Switch between "Last, First Middle" and "First Middle Last". |

### Extract & split

| Tool | What it does |
|---|---|
| Extract values | Pull emails, phones, LNumbers, URLs or custom captures out of free text into a new column. |
| Extract names | Extract a person's name after, before or between delimiters, only when your conditions are met. |
| Split column | Split one column into several new columns at a separator. |
| Combine / fill columns | Join columns, take the first/last non-blank value, or fill blanks in a target from other columns. |
| Fill down | Fill blank cells with the value above. |
| Fill up | Fill blank cells with the value below. |

### IDs & contacts

| Tool | What it does |
|---|---|
| Normalize LNumbers | Standardize standalone LNumbers to L00000000 form; invalid values are flagged. |
| Normalize phones | Format phone numbers as (AAA) BBB-CCCC with any extension. |
| Clean emails | Trim and lowercase email addresses. |
| Move misplaced values | Copy recognized emails, phones or LNumbers found in the wrong columns into the right ones. |

### Match & lookup

| Tool | What it does |
|---|---|
| Find person & return | Identify people across tables by LNumber, email, phone or name (order and case ignored) and return a value. Conflicts say No match. |
| Lookup / return fields | Match rows on exact keys and return one or more columns from another table (like XLOOKUP). |
| Fill from another table | Fill (or replace) columns in this table with values from matching rows in another table. |
| Append rows | Stack another table's rows under this one. Columns are matched by name. |
| Compare two columns | Compare column A with column B on the same row, or look for A anywhere in B. |
| Compare tables | Compare this (current) table with an earlier version: Added, Removed, Changed, Unchanged. |

### Duplicates & checks

| Tool | What it does |
|---|---|
| Count duplicates | Count how many other rows share the same key (optionally across other tables). |
| Remove duplicates | Keep one row per key. Rows with a blank key are always kept. |
| Check required | Flag blank cells in the quality report. |
| Check emails | Flag badly formed email addresses in the quality report. |
| Check pattern | Flag cells that do not fully match a regular expression. |
| Check allowed values | Flag cells that are not in your list of allowed values. |

### Numbers & dates

| Tool | What it does |
|---|---|
| Convert to numbers | Turn numeric text into numbers; invalid values are flagged. |
| Parse dates | Convert recognized dates to ISO values. Unparseable values stay visible by default. |
| Format cells | Change how dates, numbers and currency display; optionally remove times from the values. |
| Formula column | Calculate a new column with Excel-style formulas. Refer to columns as [Column name]. |

### Reshape & summarize

| Tool | What it does |
|---|---|
| Sort rows | Sort by the selected columns, in order. |
| Group & summarize | One row per group with a count, sum, average, minimum or maximum. |
| Pivot | Turn the values of one column into headings and summarize another. |
| Unpivot | Turn the selected columns into Field / Value rows. |

---
