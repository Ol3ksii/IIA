#!/usr/bin/env python3
"""Build the labelled, split dataset from the raw Diário da República download.

Input : data/raw/dre_serie1/acts.jsonl          (scripts/download_corpus.py)
Output: data/processed/corpus.parquet           one row per act, labels + split
        data/annotation/ie_sample.csv           100 test acts to annotate by hand (IE evaluation)

Decisions:
  * Split by time: 2023 -> "dev" (training + cross-validation), 2024 -> "test" (used once, at the end).
  * Label A (act type): the 11 most frequent types (Lei Orgânica merged into Lei, regional
    assembly resolutions of Açores and Madeira merged) + "Outro".
  * Label B (issuing entity): the issuing body mapped to 7 institutional groups.
  * HTML clean-up: 888 acts embed annex tables and formatting as HTML (with style attributes such as
    "border-color: Black; background-color: transparent"); tags are removed, cell contents kept.
  * Leakage control: the heading line ("Portaria n.º 12/2023"), the date line ("de 2 de janeiro")
    and the "Sumário:" line are removed from the model input text; they literally contain the label.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw/dre_serie1/acts.jsonl"
OUT = ROOT / "data/processed/corpus.parquet"
ANN = ROOT / "data/annotation/ie_sample.csv"
SEED = 42
N_ANNOTATE = 100

TIPO_MAP = {
    "Portaria": "Portaria",
    "Resolução do Conselho de Ministros": "Resolução do Conselho de Ministros",
    "Decreto-Lei": "Decreto-Lei",
    "Decreto do Presidente da República": "Decreto do Presidente da República",
    "Resolução da Assembleia da República": "Resolução da Assembleia da República",
    "Lei": "Lei",
    "Lei Orgânica": "Lei",
    "Decreto Legislativo Regional": "Decreto Legislativo Regional",
    "Decreto Regulamentar Regional": "Decreto Regulamentar Regional",
    "Declaração de Retificação": "Declaração de Retificação",
    "Aviso": "Aviso",
    "Resolução da Assembleia Legislativa da Região Autónoma dos Açores": "Resolução de Assembleia Legislativa Regional",
    "Resolução da Assembleia Legislativa da Região Autónoma da Madeira": "Resolução de Assembleia Legislativa Regional",
}


def emissor_group(e: str) -> str:
    if e in ("Presidência do Conselho de Ministros", "Presidência do Conselho de Ministros - Secretaria-Geral"):
        return "Conselho de Ministros"
    if e == "Assembleia da República":
        return "Assembleia da República"
    if e == "Presidência da República":
        return "Presidência da República"
    if e.startswith("Região Autónoma") or e.startswith("Gabinete do Representante da República"):
        return "Regiões Autónomas"
    if e.startswith("Supremo Tribunal") or e == "Tribunal Constitucional":
        return "Tribunais"
    if e in ("Comissão Nacional de Eleições", "Conselho de Estado"):
        return "Outro"
    return "Ministérios"  # one or more government departments (joint acts included)


HTML_TAGS = "table|thead|tbody|tfoot|tr|td|th|p|div|span|br|sup|sub|strong|b|i|em|u|img|a|ul|ol|li|h[1-6]|colgroup|col|caption"
BLOCK_END_RE = re.compile(r"(?i)</(?:tr|p|div|li|h[1-6]|table|caption)\s*>|<br\s*/?>")
CELL_END_RE = re.compile(r"(?i)</t[dh]\s*>")
TAG_RE = re.compile(rf"(?i)</?(?:{HTML_TAGS})(?:\s[^<>]*)?/?>")


def strip_html(text: str) -> str:
    """Turn embedded HTML (annex tables, formatting) into plain text; cell contents are kept."""
    if "<" not in text:
        return text
    text = BLOCK_END_RE.sub("\n", text)
    text = CELL_END_RE.sub(" | ", text)
    text = TAG_RE.sub("", text)
    text = html.unescape(text).replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text)


HEAD_RE = re.compile(r"^\s*(?:[^\n]*\bn\.º\s*[\w./-]+\s*\n)?"   # heading: "<Tipo> n.º 1-A/2023/M"
                     r"(?:\s*de \d{1,2} de \w+\s*\n)?"          # date line: "de 4 de janeiro"
                     r"(?:\s*Sumário:[^\n]*\n)?")               # summary line


def strip_header(texto: str, sumario: str) -> str:
    body = HEAD_RE.sub("", texto, count=1)
    # many acts repeat the summary (as a title line) right after the header
    s = sumario.strip().rstrip(".")
    lines = body.lstrip().split("\n", 1)
    if s and lines[0].strip().rstrip(".") == s:
        body = lines[1] if len(lines) > 1 else ""
    return body.strip()


def main() -> None:
    df = pd.read_json(RAW, lines=True, dtype=False)
    df = df.rename(columns={"Id": "id", "TipoDiploma": "tipo", "Emissor": "emissor", "Sumario": "sumario",
                            "Texto": "texto", "Numero": "numero", "DataPublicacao": "date"})
    df["date"] = pd.to_datetime(df["date"])
    df["year"] = df["date"].dt.year
    df["label_tipo"] = df["tipo"].map(TIPO_MAP).fillna("Outro")
    df["label_emissor"] = df["emissor"].map(emissor_group)
    df["texto"] = df["texto"].map(strip_html)
    df["sumario"] = df["sumario"].map(strip_html).str.strip()
    df["corpo"] = [strip_header(t, s) for t, s in zip(df["texto"], df["sumario"])]
    df["split"] = df["year"].map({2023: "dev", 2024: "test"})

    # sanity: the model input must not start with the act heading
    leaked = pd.Series([c.lstrip().startswith(f"{t} n.º") or c.lstrip().startswith("Sumário:")
                        for c, t in zip(df["corpo"], df["tipo"])])
    print(f"acts whose body still starts with a heading/summary line: {leaked.sum()}")
    print(f"empty bodies after stripping: {(df['corpo'].str.len() < 20).sum()}")

    cols = ["id", "date", "year", "split", "tipo", "label_tipo", "emissor", "label_emissor", "numero",
            "sumario", "corpo", "texto", "ELI", "URL_PDF", "url"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.unlink(missing_ok=True)
    df[cols].sort_values(["date", "id"]).to_parquet(OUT, index=False)

    # 100 test acts for the information-extraction gold standard, stratified by act type
    test = df[df["split"] == "test"]
    frac = N_ANNOTATE / len(test)
    sample = pd.concat([g.sample(max(1, round(len(g) * frac)), random_state=SEED)
                        for _, g in test.groupby("label_tipo")])
    if len(sample) > N_ANNOTATE:
        sample = sample.sample(N_ANNOTATE, random_state=SEED)
    elif len(sample) < N_ANNOTATE:
        rest = test.drop(sample.index).sample(N_ANNOTATE - len(sample), random_state=SEED)
        sample = pd.concat([sample, rest])
    ANN.parent.mkdir(parents=True, exist_ok=True)
    ann = sample[["id", "date", "label_tipo", "url"]].sort_values("id").assign(
        datas="", montantes="", diplomas_citados="", anotador="", notas="")
    if ANN.exists():   # never overwrite the manual annotations; only check the sample is still the same
        old_ids = set(pd.read_csv(ANN, dtype=str)["id"])
        if old_ids != set(ann["id"]):
            raise SystemExit(f"{ANN} exists but lists different acts than the current sample; not overwriting it")
        ann = pd.read_csv(ANN, dtype=str)
    else:
        ann.to_csv(ANN, index=False)

    print(f"\n{len(df)} acts -> {OUT.relative_to(ROOT)}")
    print(pd.crosstab(df["label_tipo"], df["split"], margins=True).to_string(), "\n")
    print(pd.crosstab(df["label_emissor"], df["split"], margins=True).to_string(), "\n")
    print(f"{len(ann)} acts to annotate -> {ANN.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
