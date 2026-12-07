# Sesame Assets

Shared resources for the LaTeX report (`report/`) and Beamer presentation (`slides/`).

## Contents

- `sesame.sty` — shared LaTeX style: colour palette, font setup, `\sesameLogo`, unit and biometric metric macros (`\EER`, `\FAR`, `\FRR`, `\Tlow`, `\Thigh`, `\Tfinal`, and related shorthands), and `\sesameLoadResult` to `\input` generated experiment results with a safe fallback when a result file is not present yet.
- `references.bib` — shared BibTeX bibliography covering the papers, datasets, and tools cited across the project.
- `logo/` — vector and raster project logo (`sesame_logo.pdf`, `sesame_logo.png`).
- `diagrams/` — hand-crafted architecture and flow diagrams (editable sources and exported PDFs).
- `generated/` — outputs produced exclusively by `system/experiments/`:
  - `figures/` — PDF plots organized by experiment.
  - `results/` — `.tex` files with `\newcommand` macros and `tabular` bodies exported via `latex_export.py`.

## One-way data flow

```text
system/experiments/  --->  assets/generated/  --->  report/ and slides/
```

- **Write side:** `system/experiments/` is the only component that writes to `assets/generated/`. Never edit files under `assets/generated/` by hand.
- **Read side:** `report/` and `slides/` only read from `assets/` (for example `\usepackage{../assets/sesame}` and `\bibliography{../assets/references}`). Never copy figures, diagrams, or numbers out of `assets/` into `report/` or `slides/`, and never type experiment numbers by hand—always reference the generated macros.
