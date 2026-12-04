# Changelog

## 7.34

- **Demo guided path**: a slim "Try it" bar walks visitors through Clean everything, Insights, Predict and SQL, ticking each off.
- **More room for results**: Insights, Analyze, Predict and SQL use the side panel's width unless a tool is open.
- Predict's grade is a compact label, chart buttons sit on their own row, and the light theme's background is calmer.

- **Public web demo**: `python -m workbench.demo` serves the full app in a browser on the built-in made-up sample data only. Each visitor gets a private, in-memory workspace; uploads, opening or saving files on the server, plugins and settings files are switched off, and reports download instead. `render.yaml` deploys it to Render's free plan.
- **Downloads**: Download Excel and Download CSV now save through a plain link in every edition.
- Excel day numbers convert without a deprecation warning on newer NumPy.

## 7.33

**Public edition**
- This repository is the general-purpose edition of Data Workbench. It ships with made-up sample data for eight industries, and no real records.
- **Fill "No match" cells, not only blanks**: lookup and extract tools can fill gaps from a second workbook without overwriting earlier matches.
- **Drag columns across the whole table**: the table scrolls as you drag. Alt+← and Alt+→ move the selected columns from the keyboard.
- **Insights briefing**: shows what changed, which groups stand out and what to look at first, and ignores seasonal swings and changes too small to be more than chance.
- **Predict**: explainable risk scores with cross-validation, calibration, leakage checks and fairness checks across groups.
