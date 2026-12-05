#!/usr/bin/env python3
"""Download a corpus of Diário da República (Série I) acts from diariodarepublica.pt.

Uses the public JSON endpoints that the diariodarepublica.pt web app itself calls
(no login). For each day in the date range it lists the Série I acts, then
fetches each act's detail record (type, issuing entity, summary, full text, ELI,
PDF URL).

Output (JSON Lines, one act per line):
    data/raw/dre_serie1/acts.jsonl
    data/raw/dre_serie1/manifest.json

The download is resumable: acts already in acts.jsonl and days already listed
are skipped. Requests are spaced by --delay seconds.

Usage:
    python scripts/download_corpus.py --start 2023-01-01 --end 2024-12-31
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://diariodarepublica.pt"
# Anonymous CSRF token that the OutSystems front-end sends for unauthenticated visitors.
CSRF = "T6C+9iB49TLra4jEsMeSckDMNhQ="
UA = "Mozilla/5.0 (academic text-mining project; IIA UMinho)"

LIST_SCREEN = ("Home", "WB_Serie1_List", "DataActionGetDataAndApplicationSettings", "Home.home")
DETAIL_SCREEN = ("Legislacao_Conteudos", "Conteudo_Detalhe", "DataActionGetAllConteudoDetalheData",
                 "Legislacao_Conteudos.Conteudo_Detalhe")

DETAIL_FIELDS = ["Id", "Titulo", "Numero", "TipoDiploma", "TipoDiplomaAcronimo", "Emissor",
                 "DataPublicacao", "Publicacao", "Serie", "Sumario", "Texto", "ELI", "URL_PDF", "Pagina"]


def http(url: str, body: dict | None = None, retries: int = 5) -> bytes:
    headers = {"User-Agent": UA}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({"Content-Type": "application/json; charset=UTF-8",
                        "X-CSRFToken": CSRF, "OutSystems-locale": "pt-PT"})
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            wait = 2 ** attempt * 5
            print(f"  ! {e} — retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"failed after {retries} retries: {url}")


class Api:
    """Discovers the current module/api version tokens, so the script survives site redeploys."""

    def __init__(self):
        self.module_version = json.loads(http(f"{BASE}/dr/moduleservices/moduleversioninfo"))["versionToken"]
        self.url_versions = json.loads(http(f"{BASE}/dr/moduleservices/moduleinfo"))["manifest"]["urlVersions"]
        self.api_versions: dict[str, str] = {}

    def api_version(self, module: str, screen: str, action: str) -> str:
        key = f"{module}/{screen}/{action}"
        if key not in self.api_versions:
            js = f"/dr/scripts/dr.{module}.{screen}.mvc.js"
            src = http(BASE + js + self.url_versions[js]).decode()
            m = re.search(rf'"screenservices/dr/{re.escape(key)}", "([^"]+)"', src)
            if not m:
                raise RuntimeError(f"apiVersion not found for {key}")
            self.api_versions[key] = m.group(1)
        return self.api_versions[key]

    def call(self, screen_def, variables: dict) -> dict:
        module, screen, action, view = screen_def
        body = {"versionInfo": {"moduleVersion": self.module_version,
                                "apiVersion": self.api_version(module, screen, action)},
                "viewName": view, "screenData": {"variables": variables}, "clientVariables": {}}
        out = json.loads(http(f"{BASE}/dr/screenservices/dr/{module}/{screen}/{action}", body))
        vi = out.get("versionInfo", {})
        if vi.get("hasModuleVersionChanged") or vi.get("hasApiVersionChanged"):
            raise RuntimeError("site was redeployed during the download; re-run the script to resume")
        if "exception" in out:
            raise RuntimeError(out["exception"])
        return out["data"]

    def list_day(self, day: str) -> list[dict]:
        data = self.call(LIST_SCREEN, {
            "DataSelecionada": day, "_dataSelecionadaInDataFetchStatus": 1,
            "IsSumarioCompleto": True, "_isSumarioCompletoInDataFetchStatus": 1,
            "IsPageTracked": False, "_isPageTrackedInDataFetchStatus": 1})
        acts = []
        for diario in data["DiarioByDiaList"]["List"]:
            for a in diario["DiplomaLegiList"]["List"]:
                if a.get("LinkSitemap"):
                    acts.append({"diario": diario["Title"], "diario_id": diario["DiarioRepublicaId"],
                                 "tipo": a["Tipo"], "emissor": a["Emissor"], "link": a["LinkSitemap"],
                                 "id": a["DbId"]})
        return acts

    def detail(self, link: str) -> dict:
        _, _, tipo, key = link.strip("/").split("/", 3)  # /dr/detalhe/<tipo>/<key>
        data = self.call(DETAIL_SCREEN, {
            "Tipo": tipo, "_tipoInDataFetchStatus": 1, "Key": key, "_keyInDataFetchStatus": 1,
            "ParteId": "", "_parteIdInDataFetchStatus": 1})
        d = data["DetalheConteudo"]
        return {k: d.get(k, "") for k in DETAIL_FIELDS}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2024-12-31")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data/raw/dre_serie1"))
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    acts_path, days_path = out / "acts.jsonl", out / "days_done.txt"
    done_ids = set()
    if acts_path.exists():
        with acts_path.open() as f:
            done_ids = {json.loads(line)["Id"] for line in f if line.strip()}
    days_done = set(days_path.read_text().split()) if days_path.exists() else set()

    api = Api()
    start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    day, n_new = start, 0
    with acts_path.open("a") as fa, days_path.open("a") as fd:
        while day <= end:
            ds = day.isoformat()
            day += dt.timedelta(days=1)
            if ds in days_done:
                continue
            acts = api.list_day(ds)
            time.sleep(args.delay)
            for a in acts:
                if a["id"] in done_ids:
                    continue
                rec = api.detail(a["link"])
                rec.update({"tipo_lista": a["tipo"], "emissor_lista": a["emissor"], "diario": a["diario"],
                            "diario_id": a["diario_id"], "url": BASE + a["link"],
                            "retrieved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
                fa.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done_ids.add(rec["Id"] or a["id"])
                n_new += 1
                time.sleep(args.delay)
            fa.flush()
            fd.write(ds + "\n")
            fd.flush()
            print(f"{ds}: {len(acts)} acts (total {len(done_ids)})", flush=True)

    (out / "manifest.json").write_text(json.dumps({
        "source": BASE, "series": "I", "start": args.start, "end": args.end,
        "n_acts": len(done_ids), "module_version": api.module_version,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }, indent=2, ensure_ascii=False))
    print(f"done: {n_new} new, {len(done_ids)} total -> {acts_path}")


if __name__ == "__main__":
    main()
