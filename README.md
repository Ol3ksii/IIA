# Text mining the Diário da República (IIA, Option 5)

Automatic triage of the legislation published in the Diário da República, 1st series (2023–2024, 3,291 acts):
act-type and issuing-entity classification, topic modelling, and extraction of dates, amounts and cited diplomas.

## Reproduce

```bash
bash reproduce.sh
```

This one command:
1. creates `.venv` with the pinned versions in `requirements.lock` (Python 3.14)
2. downloads the corpus if it is not there yet (about 50 min)
3. builds the dataset
4. runs `pipeline.ipynb`, which writes the main results table to `results/main_table.csv`

Seeds are fixed (42). On CPU, the notebook takes about 12 min the first time and about 3 min with the caches in
`data/cache/`.

## Layout

| Path | What |
|---|---|
| `scripts/download_corpus.py` | downloads the acts from diariodarepublica.pt → `data/raw/dre_serie1/acts.jsonl` |
| `scripts/prepare_data.py` | HTML clean-up, removal of the heading lines that leak the label, labels, 2023/2024 split → `data/processed/corpus.parquet` |
| `pipeline.ipynb` | the whole analysis (sections 1–11) |
| `data/annotation/` | the 100 hand-annotated test acts used to evaluate information extraction (`ie_sample.csv`) and the texts the annotators read (`texts/`) |
| `results/` | tables (CSV) and figures written by the notebook; `errors_*.csv` are for the failure analysis |
| `paper/main.pdf` | the paper (LNCS format) |

## Live demo: triage a new act

After running the notebook (or inside it, at the end of section 10):

```python
triage_url("https://diariodarepublica.pt/dr/detalhe/portaria/111-2025-910888299")   # a DRE link (needs internet)
triage_pdf("acto.pdf")                     # the act's PDF, local file or files.diariodarepublica.pt link
triage_text(texto_copiado)                 # copied text; a "Sumário:" line is used if present
```

Each prints the predicted act type and issuing entity (top 3), the topic and the extracted dates, amounts and cited
diplomas. When the official type and issuer are known (DRE metadata or the PDF heading), they are shown next to the
prediction with ✔/✘. The model never sees them: heading, issuer and "Sumário:" lines are removed first, as in training.

The raw data (`data/raw/`), the processed data and the caches are not part of the submission: they are rebuilt by
the scripts.
