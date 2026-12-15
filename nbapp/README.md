# Integrated Notebook for Organic Chemistry

A local web app for an experimental notebook. It reads and writes experiment records and regenerates the Word notebook from them.
Records, spectra and inventory stay in this folder. PubChem look-up is off by default.
For step-by-step instructions, open **Help** in the app or read the [user manual](MANUAL.md).

## Start

On 64-bit Windows, extract the portable ZIP and double-click **Start Notebook.bat**.
The app opens in the browser at http://127.0.0.1:8765/. Keep the black window open while you work. Close it to stop.
The portable ZIP includes Python and the chemistry tools. The same launcher in a source checkout installs the tools on first use and needs an internet connection for that step.

To start an independent notebook, run `& ".\Start Notebook.bat" --root "<project folder>"` with an empty folder
and choose **Start a notebook**. In an existing project, open **Menu** and choose **Start a notebook** under **Tools**.
The app creates a case folder with `experiments/` and sets `layout: per-experiment` in `_build/case.yaml`. Use **Plan an experiment**
to save a first record.

Choose **Open a demo notebook** on the first screen or under **Menu → Tools** for a teaching notebook with three experiments. Follow one yield correction from the agent's preview through the researcher's review. [Demo walk-through](DEMO.md)

## Pages

Select the notebook title in the top bar to switch notebooks. Open **Menu** to browse pages or press **Ctrl+K** to find a notebook, page or experiment. Use the arrow keys to select a result, **Enter** to open it, and **Esc** to close the search.

| Page | Use |
|---|---|
| Today | Planned experiments, blocking flags and recent changes. Enabling Schedule and supplies also shows due tasks, low supplies and waste reminders. |
| Experiments | Browse by number, reaction, synthetic sequence, creation time or modification time. Filter by type, planned status or text, preview schemes, arrange selected experiments and undo changes. In Sequence view, **Schemes** also draws a scheme for each sequence of two to twelve drawable steps, from the SMILES in its records. Where a stage has several experiments, one is chosen by number, not by the batch used: the lowest-numbered that leads to the next step, preferring one that makes its limiting reagent, otherwise the lowest-numbered of the stage. Experiments not drawn are named under the figure. The figure is shown on screen only: it is not printed and not in the Word notebook. |
| Experiment page | Scheme, materials, procedure, runs, NMR and attachments, sequence and parent links, and a blocking count linked to Edit. Open Review for the reference experiment, review response, checks and sources. |
| Edit | Form and "Record file" views of one draft; closing a flag moves it to `history` |
| Bench card | Planned charges, steps and actual values. Choose sections, charge columns, inventory locations, hazard prompts and a clip band for printing. Waste logging is available when Schedule and supplies is on. |
| Plan an experiment | Stoichiometry from a scale, inventory lookup, hazard prompts and a primary metric for screening. |
| Schedule and supplies | Off by default. Tracks tasks, supplies and waste bottles with entry logs, capacity reminders and CSV export. |
| Structures | Local exact, substructure, similarity and transformation searches, with CAS-matched cached inventory structures. |
| Screening results | Screening runs, primary metrics and their details, and CSV. Yield bars distinguish measurements, slide results and target or literature values. |
| NMR yields | Integrates product and standard regions in TopSpin's spectrum or a raw Bruker 1D FID processed with numpy. Each saved value identifies its source. |
| NMR review | Inspect 1D signals, draft characterization, review Bruker 2D cross-peaks and check an evidence record against a numbered notebook product. Requires the optional local NMR suite. |
| SI drafts | Reviewed characterization, unassigned peak lists and missing items. Working notes compare reviewed ¹H and ¹³C signal counts with distinct environments in the product as drawn and never block review. |
| Inventory | Search .xlsx exports by name, abbreviation, CAS or structure. Exact structure searches also use CAS identities known to the notebook. |
| Change log | Record saves from the browser and CLI, with their author and origin |

## Where your data goes

Nothing goes to us. We distribute code and reference tables and never receive notebook data: there is no server of ours, and records, spectra and the inventory stay in your folder. The app listens on this computer only (127.0.0.1). Its external reference services are PubChem and Crossref.

The app contacts PubChem in the following cases. With look-up switched on, a structure preview sends the InChIKey of each species this notebook does not already know, up to ten per preview. With look-up off, a row sends its InChIKey only when you press its look-up button. An exact structure search in Inventory sends the InChIKey of the drawn structure when the notebook has no match for it: when you press **Look up in PubChem** with look-up off, and without a press with look-up on. A search for a typed name or CAS number sends what you typed. With look-up on, the `draft` command can send a material’s InChIKey and its entered name or CAS number, for up to twenty rows. A row with `lookup: false` sends nothing. With look-up off, `draft` sends nothing. Drawings, structures and generated names stay on this PC.

Only the `cite` command contacts Crossref. When someone runs it, the only notebook information it sends is the DOI it was given. A cached citation is read locally unless the caller asks for a refresh.

## Safeguards

- **Reference experiment.** The automatic reference shows the best earlier result of the same primary metric in the same reaction or parent. Dates establish order, with experiment number deciding when a date is missing or tied. The comparison excludes targets, literature, nonnumeric results and percentages above 100, ranks upper bounds below numbers and keeps the basis with the result. A manual choice and its undo belong to the notebook arrangement.
- **Saving.** The browser and command line use the same record checks. If a record changed while you edited, the browser merges changes made to different fields and shows any conflicting edits for review. The CLI can check the hash from `show`.
- **Unsaved work.** Leaving a page with unsaved changes asks first. The draft is kept in this browser and offered when you return.
- **Rebuild.** Close the notebook in Word before rebuilding. Cases with their own `_build/build.py` use that script. The app offers to import pending Word fields, or keeps a copy in `Notebook backups/` if you force the rebuild. The built-in export produces a static Word notebook and index.
- **NMR yields.** Changing a region or amount after integrating blocks saving until you integrate again. Each calculation's settings are written once under the run table as `[m1]`, `[m2]`…, and each run's basis names its tag.
- **Results as written.** `<4%`, `~44%`, `0%`, `nd` and `nr` stay distinct on screen and in exports. A new numeric run result needs a basis. Target and literature values have outlined bars, slide values have hatched bars and other numeric results have solid bars. An upper bound adds an end mark. A range keeps its printed limits and the bar ends at the lower limit.
- **Screening metrics.** Format v1 screens require `metric_kind` and `metric`. Missing values on v0 screens give a warning. Changing the kind after a run has a result returns a warning and adds a note to the change log. Screening metrics appear in results, CSV and the built-in Word export.
- **Automatic checks.** A yield above 100% and a calculated solution charge missing its assay give warnings. With both formula and CAS columns in the export, hits with the same formula and different CAS numbers get an isomer prompt. The atom-balance note compares element counts and formal charge between the two sides as drawn. Each written species counts once, and drawn agents count with the reactants when they bring the element counts closer. With seven or more drawn agents, the check tries all agents together or none. It ignores isotope labels and skips schemes containing `*`, an R group or a `|...|` extension block. An omitted by-product is the usual reason for a difference. The note never blocks saving.
- **Attachments.** Each attachment stores a case-relative path, timestamp, author, size and SHA-256. The app checks for missing files or changes in size and verifies checksums up to 20 MB. Use `validate --deep` to verify larger attachments too.

## What the app ships

- `data/aliases.yaml` maps reagent and solvent abbreviations and alternate spellings to CAS numbers and bottle names.
- `data/AGENTS.template.md` holds the editable agent rules that the app installs in a project folder.
- `data/demo/` contains the teaching case settings, three records, scheme image, follow-ups and three full-record edits for EXP-001.

## What it writes

New notebooks use one folder per experiment. Existing notebooks with the classic layout keep their original paths.

| Case-relative path | Per-experiment | Classic |
|---|---|---|
| Record | `experiments/EXP-001/record.yaml` | `records/EXP-001.yaml` |
| Instrument acquisition | `experiments/EXP-001/NMR/<sample>/<acquisition>/` | `NMR/EXP-001-<sample>/<acquisition>/` |
| Uploaded scheme images and ChemDraw files | `experiments/EXP-001/scheme/` | `attachments/EXP-001/` |
| Other uploaded files | `experiments/EXP-001/attachments/` | `attachments/EXP-001/` |

The per-experiment layout also accepts instrument folder names starting with the experiment ID, such as `NMR/EXP-001-crude/10/` inside `experiments/EXP-001/`. The CLI links files already inside the experiment in place and copies other inputs into the experiment. In classic cases it links files already inside the case in place. Both layouts store attachment and scheme paths relative to the case.

- Each save writes a change log entry in `<case>/_logs/changes.jsonl`. Updates keep the previous record in `<case>/_logs/history/EXP-###/<time>.yaml`. The shared lock is `<case>/_logs/records.lock`.
- The first arrangement change writes `<case>/arrangement.yaml` for parents, sequences, detached experiments and chosen references. Changes and undos use the case lock, check the file hash and appear in the change log. Undo consumes a version from `<case>/_logs/history/arrangement/`.
- `<case>/followups.yaml` for tasks, supplies and waste bottles. Both follow-up save routes check the same file hash and preserve keys handled by the other route.
- `<case>/_logs/word_export.json` on custom builds for cases with Word import.
- `<case>/index.md` and the notebook `.docx` on rebuild. The built-in export gives the case a front page, one entry per experiment, embedded PNG or JPEG schemes, and a list of attachments.
- An enabled look-up writes `<root>/reference_cache/pubchem/<CID>.json` and a query-to-CID index in `index.sqlite3`. Each JSON file keeps the identity, original candidate texts, parsed values and units, sources, retrieval date and request URLs.
- The same SQLite index stores dated InChIKey results, including PubChem's title and systematic name on a hit and a dated miss on no match.
- `<root>/reference_cache/crossref/` holds one JSON file per requested DOI with the citation, source fields, retrieval date and request URL.

Keep acquisition number folders and their `pdata/1/` files together. Use `attach` on the command line to register a whole folder or **Attach file** on the experiment page for individual files up to 200 MB.

New records use format v1. Older records keep their version and identifiers on ordinary saves. [Record format](SCHEMA.md)

The `waste` list in `followups.yaml` holds bottles with `id`, `label`, `stream`, `location`, `opened`, optional `capacity_mL`, `state` and `entries`. The bottle state is `open`, `full` or `picked-up`. Each entry records `date`, `exp`, `contents`, `volume_mL` and `by`. Totals and reminders are calculated on read.

## Settings

- `nbapp/config.yaml` holds the default project's local settings. See `nbapp/config.example.yaml` for neutral defaults. A blank user uses the operating-system login for the change log. With a separate `--root`, put .xlsx exports in `<project folder>/inventory/`.
- `<case>/_build/case.yaml` holds the notebook title, researcher, project question, shared caveats and references.
- `schedule_and_supplies: "off"` is the default in the app settings. Set it to `"on"` and restart to enable the schedule, supplies and waste log.
- Optional `waste_streams` in `case.yaml` is a list of suggested stream labels. A researcher can also type a label. `waste_reminder_fraction` sets the nearly-full reminder, with `0.75` as the default. The reminder is based on logged volume for bottles with a capacity.
- `<case>/_build/nmr.yaml` supplies optional integration presets. When absent, enter regions on the NMR yields page.
- `nbapp/data/hazards.yaml` contains the rule list behind the hazard prompts.
- `nbapp/data/solvents.yaml` lists the reference boiling points and their sources. The validator warns when a solvent row is above its reference boiling point and the conditions and procedure omit the vessel or reflux.

## In-page structure editor

From `nbapp`, run `py -3 packaging/build_sketcher.py` to install Ketcher standalone 3.18.0. Keep the supplied Apache-2.0 licence and NOTICE beside the `ketcher` directory. The explicit builder checks the cached release or downloads the pinned zip. Use `--offline` for a cached installation and `--force` to replace one. The notebook serves the editor, worker and chemistry engine locally.

**Draw** and **ChemDraw paste** share a species preview. Conversion reads SMILES/InChI on this PC and checks names, labels and CAS numbers in the library, record materials and structured bottles. When enabled, a separate PubChem click sends one identifier using the existing cache. Draw searches can include stereoisomers, salts/mixtures, isotope labels and neutralisable charge states. All four options start off. Double-click a scheme or material to edit its source, review the species changes, confirm changed names, then save. Saving a changed material updates its matching species in an app-generated scheme and keeps the previous files. The record identifies materials that need a separate scheme correction. Help describes the match options and editor hand-over. [User manual](MANUAL.md)

## Structure files

The planner and editor share a ChemDraw paste and file-drop preview. The packaged RDKit parses CDXML, MOL, SDF, RXN and SMILES in a time-limited local process. The validated record save installs the source attachment and, when selected, the generated PNG scheme. The notebook keeps reusable labelled structures in `compounds.yaml`. Native editing opens a disposable CDXML working copy through the Windows file association. See **Bring structures in from ChemDraw** in Help.

## PubChem look-up

Set `reference_lookup: pubchem` in the default project's `nbapp/config.yaml` and restart, or pass `--lookup pubchem` for one launch or command. Independent project roots use neutral defaults. `--lookup off` disables a configured look-up for the run. In the planner or experiment editor choose **Look up** on one material. Structured materials use their InChIKey. For a material entered by hand, review its name or CAS number before pressing **Search PubChem**. Keep unpublished compounds private.

The client resolves the identity with PUG REST and reads boiling point, melting point and density from PUG View over HTTPS. It spaces requests by at least 0.2 seconds and sets a 10-second timeout. Repeat queries use the local project cache. **Refresh from PubChem** requests a new copy. The editor shows each source's wording and the notebook's formula-derived molecular weight beside PubChem's value. Choose each value to copy to your draft, then save the experiment normally. Accepting density keeps its literature basis and original text.

## Command line

Run `py -3 nbapp\run.py` followed by any command below. Put `--root "<project folder>"` before or after the command. Launch options include `--no-browser` and `--port <port>`.

| Command | Use |
|---|---|
| `init "<case>" [--title "..."] [--researcher "..."]` | Start a notebook in the project folder. |
| `demo` | Create the teaching notebook, install the agent rules, and build the index and Word notebook. |
| `rules` | Install any missing AGENTS.md and CLAUDE.md in the project folder. |
| `rules --print` | Print the agent rules with this folder's command line. |
| `cases` and `ids "<case>"` | List case names or experiment IDs, one per line. |
| `show "<case>" EXP-### [--json]` | Print the YAML record with a hash comment, or a JSON object with `record` and `hash`. |
| `new "<case>" --file <path> --by "<name>"` | Create a record from YAML or JSON. A reaction SMILES without a drawing generates an editable source and scheme. Prints the ID, hash and any new scheme image path. |
| `save "<case>" EXP-### --file <path> --by "<name>" [--expect <hash>] [--summary "..."] [--dry-run]` | A changed reaction SMILES or arrow regenerates an app scheme. A supplied scheme is kept. Preview the changes, validation notes and result basis with `--dry-run`. |
| `attach "<case>" EXP-### <path> --kind <kind> --by "<name>" [--sample S] [--run N] [--note "..."]` | Attach a file or instrument folder. See the record format for allowed kinds. |
| `validate ["<case>"] [--deep]` | Check records and attachments. |
| `build "<case>"` | Rebuild the notebook and index. |
| `lookup "<name or CAS>" [--json] [--refresh]` | Fetch or read one compound using the same opt-in and cache as the browser. |
| `draft "<case>" --file <intake> [--out <record>] [--scheme <png>] [--json]` | Calculate charges, check structures and preview a planned record and scheme outside the notebook. |
| `cite "<DOI>" [--case "<case>"] [--json] [--refresh]` | Fetch or read a cached Crossref citation and the names to check against the paper. Include a case to find its reference number. |

Exit codes are 0 for success or unchanged, 1 for validation, usage, disabled look-up, network or ambiguous-name errors, 2 for a stale hash, and 3 for a missing case, record, file, compound or Crossref DOI. Use the CLI to save agent edits.

## Packaged runtime

To build the portable download from the distribution Git checkout, run `py -3 -B nbapp/packaging/build_windows_zip.py`. The builder stages the app with neutral settings, installs the verified dependencies, extracts the finished ZIP and tests it. Use `--downloads <folder> --offline` to reuse a complete archive cache.

The Windows x64 builder runs on Python 3.9 or newer and checks the byte count and SHA-256 digest of each pinned archive before extraction.

| Archive | Source | Bytes | SHA-256 |
|---|---|---:|---|
| `python-3.14.10-embed-amd64.zip` | python.org, CPython 3.14.10 embeddable distribution | 12,619,664 | `90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159` |
| `numpy-2.5.4-cp314-cp314-win_amd64.whl` | files.pythonhosted.org, PyPI numpy 2.5.4 wheel | 12,703,552 | `2ca144f15135b6212a5c47b1e2aeca6e412f102f95a2d5d88d8aec77eb255de3` |
| `rdkit-2026.9.1-cp314-cp314-win_amd64.whl` | files.pythonhosted.org, PyPI RDKit wheel | 25,888,564 | `655cf6c4df7711254bb925b612af3d00f24f372e6461251f7db579fe9e1476ad` |
| `pillow-12.3.0-cp314-cp314-win_amd64.whl` | files.pythonhosted.org, PyPI Pillow wheel | 7,237,707 | `fdafc9cce40277e0f7a0feabce0ee50dd2fa1800f3b38015e51296b5e814048d` |
| `openclatura-0.4.4-py3-none-any.whl` | files.pythonhosted.org, PyPI openclatura wheel | 690,529 | `98cc62fa67a5099ec4c2e921f72795ecd16c2f1e79b4c0bc9cd8c60991e4f57b` |

Run these commands from the project folder on 64-bit Windows.

```powershell
py -3 -B nbapp/packaging/build_runtime.py
py -3 -B nbapp/packaging/build_runtime.py --check
nbapp\runtime\python.exe nbapp/run.py
```

Archives are reused from `nbapp/packaging/_downloads/`. Use `--offline` when all archives are cached or `--out <folder>` for another destination. For a runtime made with the previous pins, run `py -3 -B nbapp/packaging/build_runtime.py --force`. The builder stages the runtime, imports numpy, PIL, RDKit and openclatura, checks their versions and names ethanol before replacing the installed runtime. Set `SOURCE_DATE_EPOCH` to a fixed Unix timestamp to reproduce the manifest's build date across days.

Distribute the whole `nbapp/runtime/` directory. The builder retains each wheel's distribution metadata and licence texts. See the [third-party notices](THIRD_PARTY_NOTICES.md). `RUNTIME.json` records the pins, build date and installed file hashes. `--check` verifies the files offline. Help shows the running Python, numpy and RDKit versions. Feature code obtains optional modules and their availability messages from `runtime_info.numpy_support()` and `runtime_info.rdkit_support()`.

## Optional NMR review

Open an experiment or its SI draft and choose **NMR review**. The page uses a separate local installation of Agentic NMR for Organic Chemistry. The notebook looks for a sibling folder named `NMR to compound` containing `.venv/Scripts/python.exe` on Windows and the two script folders under `skill/`. On other systems the default interpreter is `.venv/bin/python`. Set `NB_NMR_SUITE` to a different trusted suite root or `NB_NMR_PYTHON` to a different compatible Python executable before starting the app. These are environment variables. Restart after changing them.

The local installation used for development has `agentic-nmr/scripts/peak_tables.py` for 1D and `nmr-structure/scripts/` for the product and 2D checks. A distribution containing only NMR Structure lacks the 1D module. Install the relevant suite dependencies in its own environment, including NumPy, SciPy, RDKit, Pillow and the reader dependencies. The portable notebook does not bundle the suite. Its existing SI drafts and NMR yields work independently.

The notebook launches an isolated local process for each analysis. It sends the full trace for a 1D review, a linked acquisition path for 2D processing, or the selected product SMILES and supplied evidence for an assignment check. The page never follows paths from the imported evidence file. At most two jobs run together. Timeout limits are 45 seconds for 1D and assignment checks, 75 seconds for 2D, and 20 seconds for a drawing. A timed-out check has no verdict.

Review reports are JSON snapshots. They can contain structures, signal coordinates, source metadata, signed map images and the supplied evidence record. Treat them as private research data. **Attach review to experiment** uses the existing version-checked attachment workflow. A report is a working document. Only a separate save in the experiment editor changes characterization.

The page finds numbered acquisitions inside the experiment’s linked Bruker sample folders. Use **NMR yields** for internal-standard measurements.

### Inspect 1D signals and draft characterization

1. Under **1D signals**, select an acquisition and either TopSpin or the raw FID. Choose **Review signals**. Check the proposed solvent reference against the trace. If the solvent signal is ambiguous, clear **Use solvent reference if detected** and run the review again.
2. Select a shift to zoom into that region. Inspect the individual peak positions, line widths, coupling fit and any impurity or overlap flags. A flag is a prompt to inspect a signal. It does not establish the identity of an impurity.
3. Tick **Use** for the signals to include. For ¹H, select a clean reference region and enter its known proton count to scale the signed areas. Leaving both fields empty omits proton counts. The estimates can be fractional. Check splitting, integration and rounding before reporting them. For ¹³C and ¹⁹F, each detected line is proposed separately.
4. Correct the draft, then choose **Copy to characterization editor**. The editor appends a line and the basis. Check the line, enter the reviewer and date, and save the experiment when ready. If you change the selection after editing the text, reconcile the changes before copying.

### Inspect 2D correlations

Under **2D correlations**, select the saved product and the matching acquisition. Choose **Process acquisition**. The atom numbers follow the product SMILES. Confirm the pulse program, axes and referencing warnings. Blue represents positive or magnitude signal. Red represents negative signal. The overview can contain signals below the candidate threshold.

Select a maximum from the map or peak list. Inspect its enlarged region and choose two sites on the numbered drawing or in the lists. The F2 site carries the proton. For HSQC, the F1 site is the directly attached carbon. For HMBC, select the candidate carbon and check the two- or three-bond path. For COSY, choose the two proton carriers and inspect diagonal and mirror signals. The distance check assumes a shortest coupling path. An unexpected distance can reflect an alternative endpoint, a longer transfer or an artifact.

Choose **Add interpretation** for each hypothesis worth keeping. You can add alternatives without moving the observed peak. This checks each pair individually. To test the observations together, use an NMR Structure evidence record.

### Check a structure against a record

Under **Check evidence record**, choose the product and load the sample’s NMR Structure `record.json` or a downloaded structure-check report. Choose **Check product**. The notebook reruns the assignment check against the saved SMILES. A conflict lists the relevant readings when available. A compatible result shows one example map and alternative sites.

Select a bond to filter the readings, or a site in the assignment table to highlight it. The evidence labels may differ from the notebook product numbers. Solid lines mark bonds on all fitting shortest routes for that reading in the displayed map. Dashed lines mark bonds on some routes. To compare a recorded position with a measured map, first process the matching acquisition under **2D correlations**, then expand **Compare with a processed acquisition** and select the matching sample. A nearby signal alone does not establish the assignment.

Download or attach each working review before leaving. In-page selections are temporary. Saving a JSON report keeps the evidence separate from the SI draft. Review a fresh copy if the product or acquisition changes.

## Limits

- NMR yields default to TopSpin's spectrum. Raw FID processing uses numpy and needs a recorded group delay. Unassigned SI peak lists use TopSpin's spectrum. Proton multiplet proposals can use either spectrum source and reach characterization through the editor. The app links to existing Mnova files.
- Optional review accepts ¹H, ¹³C or ¹⁹F 1D traces up to 1,048,576 points. The named impurity table applies to ¹H in CDCl₃. Direct 2D review supports Bruker HSQC, HMBC and COSY recognized by the suite. Unsupported pulse programs, including explicit DQF-COSY with the current Bruker reader, are rejected. The local 2D limits include 128 MiB for `ser`, 16 million transformed points and 150 displayed maxima. A single acquisition is processed independently, so verify both axes against known references.
- Structure checks accept NMR Structure JSON records up to approximately 5 MB and products up to 160 heavy atoms. The search stops at 1,000 carbon mappings or 10 seconds. It tests the supplied constraints on one constitution. It cannot prove identity, stereochemistry, purity or uniqueness.
- The schedule marks time and equipment clashes.
- Bench-card contents and order are stored per notebook in this browser. Automatic location hints show up to two bottles on the card and three on a planned record. Hidden hazard prompts are tracked by experiment and prompt ID. Blocking flags and the record's safety line always print. Procedure tick marks also stay in this browser.
- Computational entries are edited in the "Record file" view.
- Each project folder serves one researcher on one computer.

## Built on and related work

The notebook’s `cite` command retrieves journal references from Crossref. The [third-party notices](THIRD_PARTY_NOTICES.md) list the licences of the components distributed with the app.

Used by the app:

- **codex-organic-chem** supplies the reaction balance, the count of distinct NMR environments and the sequence scheme. LaoZhong-Mihari. Codex Organic Chemistry Assistant. https://github.com/LaoZhong-Mihari/codex-organic-chem, commit `f86ab89010149d4036605a1a30f19b61b22fc6d1`.
- **Ketcher** is the in-page structure editor. Karulin, B.; Kozhevnikov, M. J Cheminform 2011, 3, P3. DOI: 10.1186/1758-2946-3-s1-p3.
- **Indigo** is the chemistry engine inside Ketcher. Pavlov, D.; Rybalkin, M.; Karulin, B.; Kozhevnikov, M.; Savelyev, A.; Churinov, A. J Cheminform 2011, 3, P4. DOI: 10.1186/1758-2946-3-s1-p4.
- **RDKit** reads structure files and draws schemes. https://www.rdkit.org
- **NumPy** processes raw FIDs. Harris, C. R.; Millman, K. J.; van der Walt, S. J.; Gommers, R.; Virtanen, P.; Cournapeau, D.; Wieser, E.; Taylor, J.; Berg, S.; Smith, N. J.; Kern, R.; Picus, M.; Hoyer, S.; van Kerkwijk, M. H.; Brett, M.; Haldane, A.; del Río, J. F.; Wiebe, M.; Peterson, P.; Gérard-Marchant, P.; Sheppard, K.; Reddy, T.; Weckesser, W.; Abbasi, H.; Gohlke, C.; Oliphant, T. E. Nature 2020, 585, 357–362. DOI: 10.1038/s41586-020-2649-2.
- **openclatura** proposes systematic names from structures. https://pypi.org/project/openclatura/
- **PubChem** answers the optional look-up. Kim, S.; Chen, J.; Cheng, T.; Gindulyte, A.; He, J.; He, S.; Li, Q.; Shoemaker, B. A.; Thiessen, P. A.; Yu, B.; Zaslavsky, L.; Zhang, J.; Bolton, E. E. Nucleic Acids Research 2025, 53, D1516–D1525. DOI: 10.1093/nar/gkae1059.
- **Crossref** answers the `cite` command. Hendricks, G.; Tkaczyk, D.; Lin, J.; Feeney, P. Quantitative Science Studies 2020, 1, 414–427. DOI: 10.1162/qss_a_00022.

### Optional NMR methods

For work with **NMR review**, cite the notebook and the software or methods you used. Record the installed suite version with your processing settings. Each report includes the analysis module name and its SHA-256 digest.

- **Agentic NMR for Organic Chemistry**. Fan, Chengyi (2026). Separately installed software. The notebook calls the `agentic-nmr` peak analysis for 1D review and `nmr-structure` for Bruker 2D processing and product assignment checks. The latter uses RDKit to draw the selected product.
- **SciPy** supplies signal processing and peak detection. Virtanen, P. et al. Nat Methods 2020, 17, 261–272. [DOI 10.1038/s41592-019-0686-2](https://doi.org/10.1038/s41592-019-0686-2).
- **nmrglue** reads Bruker data for the external 2D processor. Helmus, J. J.; Jaroniec, C. P. J Biomol NMR 2013, 55, 355–367. DOI: 10.1007/s10858-013-9718-x.
- **FISTA** contributes to reconstruction when the processor reports nonuniform sampling and FISTA. Beck, A.; Teboulle, M. SIAM J. Imaging Sci. 2009, 2, 183–202. DOI: 10.1137/080716542.

### Related work

- **Chemotion ELN**, an electronic lab notebook for chemists. Tremouilhac, P.; Nguyen, A.; Huang, Y.-C.; Kotov, S.; Lütjohann, D. S.; Hübsch, F.; Jung, N.; Bräse, S. J Cheminform 2017, 9, 54. DOI: 10.1186/s13321-017-0240-0.
- **ChemSpectra**, a web-based spectra editor. Huang, Y.-C.; Tremouilhac, P.; Nguyen, A.; Jung, N.; Bräse, S. J Cheminform 2021, 13, 8. DOI: 10.1186/s13321-020-00481-0.
- **NMRium**, an online NMR spectrum viewer. Patiny, L.; Musallam, H.; Bolaños, A.; Zasso, M.; Wist, J.; Karayilan, M.; Ziegler, E.; Liermann, J. C.; Schlörer, N. E. Beilstein J. Org. Chem. 2024, 20, 25–31. DOI: 10.3762/bjoc.20.4.
- **OPSIN**, chemical name to structure. Lowe, D. M.; Corbett, P. T.; Murray-Rust, P.; Glen, R. C. J. Chem. Inf. Model. 2011, 51, 739–753. DOI: 10.1021/ci100384d.
- **Orthonym**, verified IUPAC names (preprint). Rajan, K.; Zielesny, A.; Steinbeck, C. Orthonym: verified IUPAC names for chemical structures in the wild. American Chemical Society (ACS). 2026. DOI: 10.26434/chemrxiv.15009769/v1.
- **The Open Reaction Database**, a schema and repository for reaction data. Kearnes, S. M.; Maser, M. R.; Wleklinski, M.; Kast, A.; Doyle, A. G.; Dreher, S. D.; Hawkins, J. M.; Jensen, K. F.; Coley, C. W. J. Am. Chem. Soc. 2021, 143, 18820–18826. DOI: 10.1021/jacs.1c09820.
