#!/usr/bin/env python3
"""Taux de référence des produits structurés : Euribor 3 et 12 mois, CMS EUR 10 ans, TEC 10.

Sorties : donnees/taux.json             dernier niveau connu de chaque taux {valeur (%), date, source}
          donnees/taux-historique.csv   date;taux;valeur;source (une ligne par date et par taux, jamais en double)
Sources : Euribor  -> Banque de Finlande (fixings officiels EMMI, publiés avec 24 h de retard), secours euribor-rates.eu
          TEC 10   -> Banque de France (fichier Webstat des taux de l'échéance constante, série quotidienne)
          CMS 10 ans -> bluegamma.io (clôtures du swap EUR 10 ans ; le fixing officiel ICE de 11 h peut différer de quelques centièmes)
Un taux introuvable garde sa dernière valeur et est signalé dans taux.json (« manquants »).
"""
import csv
import datetime
import html
import json
import pathlib
import re
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
D = ROOT / "donnees"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
      "Accept": "text/html,application/json;q=0.9,*/*;q=0.8", "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"}
DEBUG = "--debug" in sys.argv
MOIS_EN = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def get(url, tries=2):
    err = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            err = e
            time.sleep(2 + 3 * k)
    raise err


def texte(h):
    """Page HTML -> texte à plat (balises retirées, espaces réduits)."""
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def montrer(nom, t, mots):
    if DEBUG:
        for m in mots:
            i = t.find(m)
            print(f"[debug {nom}] « {m} » ->", t[max(0, i - 200):i + 600] if i >= 0 else "absent")


def nombre(s):
    return float(s.replace("+", "").replace(",", "."))


def euribor_finlande():
    """Tableau « Euribor rates, daily values » : date, 1 sem., 1 mois, 3 mois, 6 mois, 12 mois."""
    t = texte(get("https://www.suomenpankki.fi/en/statistics/interest-rates-and-exchange-rates/euribor-rates/"))
    montrer("finlande", t, ["daily values"])
    num = r"([+-]?\d+\.\d{3})"
    out = []
    for m in re.finditer(r"(\d{1,2}) ([A-Z][a-z]{2}) (20\d\d)\s+" + r"\s+".join([num] * 5), t):
        j, mo, a = int(m.group(1)), MOIS_EN.get(m.group(2)), int(m.group(3))
        if not mo:
            continue
        d = datetime.date(a, mo, j).isoformat()
        out.append((d, "euribor3m", nombre(m.group(6)), "Banque de Finlande"))
        out.append((d, "euribor12m", nombre(m.group(8)), "Banque de Finlande"))
    return out


def euribor_rates_eu():
    """Secours : tableau des taux actuels d'euribor-rates.eu (5 dernières dates)."""
    t = texte(get("https://www.euribor-rates.eu/fr/taux-euribor-actuels/"))
    montrer("euribor-rates", t, ["Euribor 3 mois", "Euribor 12 mois"])
    out = []
    for cle, lib in (("euribor3m", "Euribor 3 mois"), ("euribor12m", "Euribor 12 mois")):
        m = re.search(re.escape(lib) + r"((?:\s*-?\d+,\d+\s*%){5})", t)
        if not m:
            continue
        dates = re.findall(r"(\d{2})/(\d{2})/(20\d\d)", t[max(0, m.start() - 1500):m.start()])[-5:]
        if len(dates) != 5:
            continue
        vals = re.findall(r"-?\d+,\d+", m.group(1))
        for (j, mo, a), v in zip(dates, vals):
            out.append((f"{a}-{mo}-{j}", cle, nombre(v), "euribor-rates.eu"))
    return out


WEBSTAT_TEC = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"


def tec10():
    """Fichier Webstat de la Banque de France (export public des taux TEC quotidiens, lien de la page « Indices
    obligataires ») : colonne « Taux de l'Echéance Constante - 10 ans », une ligne par jour."""
    c = get(WEBSTAT_TEC)
    lignes = [l.split(";") for l in c.lstrip("\ufeff").splitlines()]
    col = next((i for i, x in enumerate(lignes[0]) if "Constante - 10 ans" in x), None)
    if col is None:
        raise ValueError("colonne TEC 10 absente du fichier Webstat")
    out = []
    for l in lignes[1:]:
        if len(l) <= col:
            continue
        m = re.match(r"(\d{2})/(\d{2})/(20\d\d)$|(20\d\d)-(\d{2})-(\d{2})$", l[0].strip())
        v = l[col].strip().replace(",", ".")
        if not m or not re.match(r"^-?\d+(\.\d+)?$", v):
            continue
        d = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m.group(1) else f"{m.group(4)}-{m.group(5)}-{m.group(6)}"
        out.append((d, "tec10", float(v), "Banque de France"))
    if DEBUG:
        print("[debug webstat] lignes", len(lignes), "| exemples", lignes[1:6], "| derniers", out[-3:] if out else None)
    return out


def cms10():
    """bluegamma.io : série quotidienne du CMS EUR 10 ans embarquée dans le graphique de la page (clôtures depuis 2024),
    complétée par le tableau « aujourd'hui / il y a 1 semaine / 1 mois / 1 an » pour le jour même."""
    h = get("https://www.bluegamma.io/swap-rates/taux-cms-10-ans")
    t = texte(h)
    out, vus = [], set()
    i = h.find("initialData")
    if i >= 0:
        brut = h[i:i + 120000].replace("\\\\", "").replace('\\"', '"')
        m = re.match(r'initialData"\s*:\s*\[\[([^\]]*)\],\s*\[([^\]]*)\]', brut)
        if m:
            dates = re.findall(r'"(20\d\d-\d\d-\d\d)T', m.group(1))
            vals = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(2))]
            if len(dates) == len(vals):
                for d, v in zip(dates, vals):
                    if datetime.date.fromisoformat(d).weekday() < 5 and d not in vus:
                        vus.add(d)
                        out.append((d, "cms10", v, "bluegamma (clôture)"))
    mois = {"janv.": 1, "févr.": 2, "mars": 3, "avr.": 4, "mai": 5, "juin": 6, "juil.": 7, "août": 8, "sept.": 9, "oct.": 10, "nov.": 11, "déc.": 12}
    k = t.find("Aujourd'hui")
    ds = re.findall(r"(\d{1,2}) (janv\.|févr\.|mars|avr\.|mai|juin|juil\.|août|sept\.|oct\.|nov\.|déc\.) (20\d\d)", t[k:k + 200])[:4]
    m = re.search(r"10 ans Débloquer → ((?:\s*\d+,\d+ %){4})", t)
    if m and len(ds) == 4:
        for (j, mo, a), v in zip(ds, re.findall(r"\d+,\d+", m.group(1))):
            d = datetime.date(int(a), mois[mo], int(j)).isoformat()
            if d not in vus:
                vus.add(d)
                out.append((d, "cms10", nombre(v), "bluegamma"))
    if DEBUG:
        print("[debug bluegamma] valeurs", len(out), "| exemples", [x for x in out if x[0] in ("2025-11-11", "2026-02-11", "2026-05-11", "2026-08-11", "2026-11-11", "2026-12-10", "2026-11-17")])
    return out


def main():
    hist = D / "taux-historique.csv"
    lignes = {}
    if hist.exists():
        with hist.open() as f:
            for r in csv.reader(f, delimiter=";"):
                if len(r) == 4 and r[0] != "date":
                    lignes[(r[0], r[1])] = (float(r[2]), r[3])
    nouveaux, sources_ko = [], []
    for nom, f in (("euribor (Banque de Finlande)", euribor_finlande), ("euribor (euribor-rates.eu)", euribor_rates_eu),
                   ("TEC 10", tec10), ("CMS 10 ans", cms10)):
        try:
            r = f()
        except Exception as e:
            r = []
            print(f"{nom} : erreur {e}")
        print(f"{nom} : {len(r)} valeurs")
        if not r:
            sources_ko.append(nom)
        for d, cle, v, src in r:
            if (d, cle) not in lignes or lignes[(d, cle)][1] not in ("Banque de Finlande", "Banque de France") or src == lignes[(d, cle)][1]:
                if (d, cle) not in lignes:
                    nouveaux.append((d, cle))
                lignes[(d, cle)] = (round(v, 4), src)
    with hist.open("w", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["date", "taux", "valeur", "source"])
        for (d, cle), (v, src) in sorted(lignes.items()):
            w.writerow([d, cle, v, src])
    derniers, manquants = {}, []
    for cle in ("euribor3m", "euribor12m", "cms10", "tec10"):
        ds = sorted(d for (d, c) in lignes if c == cle)
        if ds:
            v, src = lignes[(ds[-1], cle)]
            derniers[cle] = {"valeur": v, "date": ds[-1], "source": src}
            if (datetime.date.today() - datetime.date.fromisoformat(ds[-1])).days > 7:
                manquants.append(cle)
        else:
            manquants.append(cle)
    (D / "taux.json").write_text(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "taux": derniers,
                                             "manquants": manquants, "sourcesEnPanne": sources_ko}, ensure_ascii=False, indent=1))
    print("Derniers :", json.dumps(derniers, ensure_ascii=False), "| nouveaux :", len(nouveaux), "| manquants :", manquants)


if __name__ == "__main__":
    main()
