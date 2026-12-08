# Diagrams

Architecture and flow diagrams for the report and the slides. Each diagram is a TikZ source next to the exported PDF with the same name; the content follows the mermaid diagrams of the main `README.md`.

| Diagram | Shows |
| --- | --- |
| `architecture` | Frontend, the hexagonal backend (API, services, domain, ports, adapters) and Supabase |
| `enrollment_flow` | Enrollment, from the first recordings to the stored user profile |
| `verification_sequence` | Messages between the user and the system during a verification |
| `clip_checks` | The four checks run on every clip before score fusion |
| `decision_logic` | Adaptive step-up on the name score and the checks of the final decision |

`diagram_style.tex` holds the shared TikZ styles; the colours come from `../sesame.sty`.

## Rebuilding a PDF

From this folder, after changing a source:

```bash
latexmk -pdf architecture.tex
latexmk -c architecture.tex
```

The second command removes the build files and keeps the PDF. Commit the source and the PDF together.

## Using a diagram

The report and the slides include the PDF from here instead of copying it:

```latex
\includegraphics[width=\linewidth]{../assets/diagrams/architecture.pdf}
```
