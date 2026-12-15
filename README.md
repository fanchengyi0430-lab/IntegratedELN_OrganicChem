# Integrated Notebook for Organic Chemistry

The first project of **Agentic Research**

**Version 1.5** adds [NMR review](#nmr-review-in-v15) for researchers with a separate installation of Agentic NMR. [Download the Windows notebook](https://github.com/fanchengyi0430-lab/IntegratedELN_OrganicChem/releases/download/v1.5/Organic-Chemistry-Notebook-Windows-x64.zip) · [User manual](nbapp/MANUAL.md) · [Cite this release](#how-to-cite)

![An experiment page of the demo notebook. An agent rechecked the yield and raised two flags. The side panel shows the researcher's answer and the flag the agent closed after review.](docs/demo-experiment.png)

## Vision

Agentic Research aims to speed up fundamental science by letting software and AI agents carry the workflow around research. Much of a scientist's day goes to work that is necessary but routine. We believe agents can now do that work, and can also contribute where creativity and scientific judgment matter.

This raises the researcher's role. The researcher becomes both client and manager. As the client, the researcher brings the new scientific ideas and sets the overall goal. As the manager, the researcher delegates tasks to AI agents and reviews their scientific output.

Other groups are developing physical AI for the laboratory, such as robots and automated instruments. We are not working on that ourselves at present. We expect agentic workflows like ours to merge with it in the near future, and the two together to greatly speed up fundamental discovery.

## The first step: organic chemistry

We start with organic chemistry because our team combines expertise in organic chemistry with experience in software and web development. The larger aim covers fundamental science more broadly.

The Integrated Notebook for Organic Chemistry demonstrates that software and AI agents can now handle tasks that organic chemists perform every day and that take up their time and attention: planning experiments, finding chemicals, drawing structures and analyzing experimental data. Some of these tasks are mechanical, and handing them over frees the researcher's time and attention. Others benefit from an agent's input to the researcher's own creativity and judgment.

## What the notebook does

The notebook is a web app that runs on your own computer. Each experiment is one record. The app builds the bench card, the supporting-information draft, the index and the Word notebook from the records, so a fact is entered once.

| Task | What the notebook provides |
|---|---|
| Plan an experiment | Stoichiometry from the scale you choose, hazard prompts and a printable bench card that can show locations for bottles matched in your inventory |
| Find chemicals | Search of your inventory spreadsheets by name, abbreviation (DBU, DCM), CAS number or drawn structure, with a prompt when text-search results have the same recorded formula and different CAS numbers. An optional PubChem look-up supplies boiling point, melting point and density. |
| Keep experiments in order | Repeats of one reaction grouped under a parent, synthesis steps linked by matching product and reactant structures, and optional scheme previews on parent headings or individual experiments. Arranged by sequence, each synthetic sequence also shows one scheme of its main line, drawn from the recorded structures. Open Review to see the best comparable earlier result when one is available. |
| Draw and search structures | Draw a structure in the page, or paste or drop one from ChemDraw, to make the scheme. Search your structures by exact match, substructure, similarity or transformation. |
| Check a reaction as drawn | A note when the atoms or the charge of a reaction do not balance, most often an omitted by-product. It appears when a record is validated or drafted and never blocks a save. |
| Analyze data | NMR yields integrated against a standard, from a processed TopSpin spectrum or a raw Bruker 1D FID. Screening tables with yield bars and CSV export. |
| Review NMR evidence | With the optional NMR suite, inspect 1D multiplets and possible impurities, assign 2D cross-peaks to a numbered product and test competing interpretations. |
| Write up | Supporting-information drafts from reviewed characterization, with the ¹H and ¹³C signals you report counted against the distinct environments of the product as drawn, and a Word notebook rebuilt from the records |
| Run the lab day | A Today page with what is planned next. In the default project, a setting enables the schedule with clash warnings, supply counts and a waste log. |

![The demo's experiments arranged by reaction: three experiments under one parent, with the best measured result of the three.](docs/demo-experiments.png)

The [user manual](nbapp/MANUAL.md) explains each page step by step.

## NMR review in v1.5

Open **NMR review** from an experiment or its SI draft. The page connects the structures saved in the notebook to the spectra in that experiment’s linked Bruker folders.

- **1D signals** shows ¹H, ¹³C and ¹⁹F lines. Select a region to inspect the trace and any warnings. For ¹H, check the proposed splitting and coupling constants, choose a reference with a known proton count, and select the signals to include. Copy the draft into the characterization editor for review.
- **2D correlations** displays HSQC, HMBC and COSY maps. Select a peak and two sites on the product to check the coupling distance. Keep multiple interpretations when the endpoint is uncertain.
- **Check evidence record** tests a prepared NMR Structure `record.json` against the saved product. Select a bond to see which readings support it, inspect alternative assignments and compare a recorded coordinate with a processed spectrum. A compatible map leaves open the possibility that another structure also fits.

Download a working review as JSON or attach it to the experiment. The review leaves instrument files and NMR yields unchanged. Characterization enters the record when you save it in the editor.

**Availability.** The Windows ZIP includes the notebook interface. The analysis engines require a separate, compatible installation of *Agentic NMR for Organic Chemistry*. The 1D and structure workflows use different modules. See the [setup guide and limits](nbapp/README.md#optional-nmr-review). Standard yield integration and SI drafting remain available with the notebook alone. We tested the new integration with synthetic spectra. Check assignments against your experimental data before reporting them.

## Work with an AI agent

You bring your own agent. Any agent that can run commands in your notebook folder will work; we use Claude Code and Codex. The project does not include or host an AI model.

When you start a notebook, the app writes a rules file for agents, `AGENTS.md`, in the project folder that contains your notebooks, if the file is missing. It tells the agent what to read, how to save and how to mark what it could not resolve. Edit it to suit your group.

The agent reads and saves records through a command line that applies the same checks as the app, so its work is held to the same rules as yours.

Run these commands from the repository folder. Set `$notebookRoot` to the data folder you use when starting the app. To preview a save, copy the record from `show` into `edit.yaml`, make your edits and replace `<hash>` with the hash from `show`.

```powershell
$notebookRoot = 'C:\path\to\your\notebook-workspace'
.\nbapp\runtime\python.exe nbapp\run.py --root $notebookRoot show 'My Case' EXP-001
.\nbapp\runtime\python.exe nbapp\run.py --root $notebookRoot save 'My Case' EXP-001 --file edit.yaml --by 'Agent' --expect '<hash>' --dry-run
.\nbapp\runtime\python.exe nbapp\run.py --root $notebookRoot validate 'My Case'
```

These safeguards let you delegate a task and then review the result:

- **A dry run shows what would change.** It prints the old and new value of each changed field, and each new result with its basis, before anything is saved.
- **Each save is logged** with its author and origin (browser or command line), and the previous version of the record is kept.
- **A stale save is refused.** With `--expect`, a save fails if the record changed after the agent read it.
- **Each result states its basis.** A new numeric result must say whether it is measured, recalculated, from slides, from the literature or a target. Target and literature values are drawn differently from measurements.
- **A refused save states its reason**, so the agent fixes the record and does not work around the check.

To watch the whole loop once, open the demo notebook and follow the [walk-through](nbapp/DEMO.md). An agent rechecks a yield, the save is refused until the result has a basis, and the researcher settles one of the two questions the agent raised.

You can also describe a new experiment in the agent's chat. The agent calculates the charges, draws the scheme from the structures and fetches the reference by its DOI, then shows you the draft. Nothing is saved until you approve it. The manual section [Enter an experiment through an agent's chat](nbapp/MANUAL.md#enter-an-experiment-through-an-agents-chat) shows how.

The manual section [Work with an AI agent through the command line](nbapp/MANUAL.md#work-with-an-ai-agent-through-the-command-line) has the full workflow. The [record format](nbapp/SCHEMA.md) lists every field and who may write it.

## Get started

1. On 64-bit Windows, download [`Organic-Chemistry-Notebook-Windows-x64.zip`](https://github.com/fanchengyi0430-lab/IntegratedELN_OrganicChem/releases/latest/download/Organic-Chemistry-Notebook-Windows-x64.zip) and extract it using **Extract All**.
2. Open the extracted folder and double-click **Start Notebook.bat**. The ZIP includes Python, RDKit, NumPy and the Ketcher drawing editor. It works offline.
3. Under **Upload inventory workbook**, select your lab’s Excel workbook (`.xlsx`). You can also upload it later from **Inventory**.
4. Choose **Start a notebook** for your own work, or **Open a demo notebook** to try the sample experiments and teaching inventory.

Keep the launcher window open while you work. Close it to stop the app. To keep notebook data in a separate folder, run the launcher with that folder as its root.

```powershell
& ".\Start Notebook.bat" --root "C:\path\to\your\notebook-workspace"
```

If you downloaded the source ZIP or cloned the repository, double-click the same launcher. Its first run needs internet access to install the pinned chemistry tools inside the app folder. Later launches use the local installation.

The [app reference](nbapp/README.md) covers settings, the full command list, the runtime and the editor.

### Storage

| What to reserve space for | Recommended free space | Basis |
| --- | ---: | --- |
| Windows app, once per installation | **500 MB** | The portable ZIP is about 94 MB and the extracted app is about 267 MB. This allows room to keep both. |
| Each large notebook | **5 GB** | Allow room for experiment records, spectra, attachments and local backups. Actual usage depends on the number and size of the files you keep. |

Allow about **5.5 GB for the app and one large notebook**. Reserve additional space for separate backup copies or unusually large instrument datasets.

## Where your data goes

- **Nothing is sent to us.** We distribute code and reference tables and run no server. The app listens on your computer only (127.0.0.1), and your records, spectra and inventory stay in your folder.
- **PubChem and Crossref are the only outside services the app contacts.** Crossref is contacted only when someone runs the `cite` command, and it receives only the DOI given to that command. Automatic PubChem look-up is off by default. With look-up off, you can choose **Look up in PubChem** for one structure in a preview or an exact Inventory search. This sends its structure key (InChIKey). With look-up on, a preview can check up to ten unknown keys, and an exact Inventory search can check an unmatched key automatically. **Search PubChem** sends the compound name or CAS number you reviewed. With look-up on, an agent's `draft` command can check up to twenty materials, sending each one's key and the name or CAS number entered for it. Drawings and generated names stay on your computer.
- **You choose your AI agent.** If you use a hosted agent, its provider may receive the files and command output you share under the terms of your account. Decide what you let it read, especially unpublished results.

## Status and limits

This is an early release, built for our own bench work and tested on Windows.

- Each project folder serves one researcher on one computer. The app does not sync between computers or replace your lab's ELN.
- You review the science. Check the phase, baseline, integration regions and assignments of every NMR yield you use.
- Hazard prompts and waste reminders are prompts for review. They are not safety limits or compatibility checks, so follow your lab's procedures.

## How it was built

We built the notebook with AI coding agents, Claude Code and Codex, in the way the vision describes: we set the goals and reviewed the work.

The notebook builds on open-source work. The atom balance, the count of NMR environments and the sequence scheme come from [codex-organic-chem](https://github.com/LaoZhong-Mihari/codex-organic-chem) (MIT), copied unchanged at a pinned commit. Structures are handled by RDKit and drawn in Ketcher. The app reference lists [what the notebook is built on and related work](nbapp/README.md#built-on-and-related-work), with citations.

## Team

Chengyi Fan (Lambert Group), Lichen Huang (Lambert Group) and Kerui Jian (Milner Group)

For questions and problems, open an issue on the project's GitHub page.

## How to cite

Fan, C., Huang, L., & Jian, K. (2026). *Integrated Notebook for Organic Chemistry* (version 1.5) [Software]. [GitHub release v1.5](https://github.com/fanchengyi0430-lab/IntegratedELN_OrganicChem/releases/tag/v1.5).

The [citation file](CITATION.cff) provides machine-readable metadata. If you used **NMR review**, also identify the installed Agentic NMR version and cite the [methods used in your analysis](nbapp/README.md#optional-nmr-methods).

## License

The project is released under the [MIT License](LICENSE). The bundled PyYAML source carries its [upstream license](nbapp/vendor/yaml/LICENSE), and the bundled codex-organic-chem modules carry [theirs](nbapp/vendor/codex_organic_chem/LICENSE). The components of the packaged runtime and the structure editor keep their own licenses, listed in the [third-party notices](nbapp/THIRD_PARTY_NOTICES.md).
