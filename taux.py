#!/usr/bin/env python3
"""Taux de référence des produits structurés : Euribor 3 et 12 mois, CMS EUR 10 ans, TEC 10.

Sorties : donnees/taux.json             dernier niveau connu de chaque taux {valeur (%), date, source}
          donnees/taux-historique.csv   date;taux;valeur;source (une ligne par date et par taux, jamais en double)
Sources : Euribor  -> Banque de Finlande (fixings officiels EMMI, publiés avec 24 h de retard), secours euribor-rates.eu
          TEC 10   -> Banque de France (indices obligataires CNO-TEC, page datée de chaque publication)
          CMS 10 ans -> bluegamma.io (niveau de marché du swap EUR 10 ans ; le fixing officiel ICE peut différer de quelques centièmes)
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


_dernier_html = [""]
_vu = [0]


def tec10_page(jour):
    """Page « Indices obligataires » de la Banque de France publiée ce jour-là : 5 dates et leur TEC 10."""
    try:
        _dernier_html[0] = get(f"https://www.banque-france.fr/fr/statistiques/taux-et-cours/indices-obligataires-{jour.isoformat()}", tries=1)
        t = texte(_dernier_html[0])
    except Exception as e:
        if DEBUG:
            print(f"[debug bdf {jour}] {e}")
        return []
    montrer(f"bdf {jour}", t, ["TEC10"])
    if DEBUG and not _vu[0]:
        _vu[0] = 1
        for u in sorted(set(re.findall(r'https://webstat\.banque-france\.fr/export/[^"]+', _dernier_html[0]))):
            try:
                c = get(u, tries=1)
                print(f"[debug webstat] {u} ->", c[:700].replace("\n", " ¶ "))
            except Exception as e:
                print(f"[debug webstat] {u} -> {e}")
    if False:
        print(f"[debug bdf liens {jour}]", sorted(set(re.findall(r'href="([^"]+)"', h_page := _dernier_html[0])) & set(x for x in re.findall(r'href="([^"]+)"', _dernier_html[0]) if re.search(r"(?i)xls|csv|histor|telecharg|download|zip|webstat", x)))[:15])
    i = t.find("TEC10")
    if i < 0:
        return []
    dates = re.findall(r"(\d{2})/(\d{2})/(20\d\d)", t[max(0, i - 900):i])[-5:]
    m = re.search(r"TEC10\s*((?:\|?\s*(?:-?\d+,\d+|-)\s*){5})", t[i:i + 200])
    if not m or len(dates) != 5:
        return []
    vals = re.findall(r"-?\d+,\d+|(?<![\d,])-(?![\d])", m.group(1))
    return [(f"{a}-{mo}-{j}", "tec10", nombre(v), "Banque de France")
            for (j, mo, a), v in zip(dates, vals) if v != "-"]


def tec10(jours_voulus=()):
    """Dernière publication (en remontant jusqu'à 25 jours), plus les pages couvrant les dates demandées."""
    out, aujourd = [], datetime.date.today()
    for k in range(25):
        r = tec10_page(aujourd - datetime.timedelta(days=k))
        if r:
            out += r
            break
    for d in jours_voulus:
        for k in range(0, 7):  # la page du jour, ou l'une des suivantes, porte cette date
            r = tec10_page(d + datetime.timedelta(days=k))
            if any(x[0] == d.isoformat() for x in r):
                out += r
                break
    return out


def cms10():
    """bluegamma.io : série quotidienne du CMS EUR 10 ans embarquée dans la page (graphique), sinon le tableau
    « aujourd'hui / il y a 1 semaine / 1 mois / 1 an »."""
    h = get("https://www.bluegamma.io/swap-rates/taux-cms-10-ans")
    t = texte(h)
    out = []
    i = h.find("initialData")
    if DEBUG:
        brut = h[i:i + 80000].replace('\\\\', '').replace('\\"', '"') if i >= 0 else "absent"
        k = brut.find('"],')
        print("[debug bluegamma] nb dates", brut[:k].count("Z"), "| apres dates ->", brut[k:k + 700])
    mois = {"janv.": 1, "févr.": 2, "mars": 3, "avr.": 4, "mai": 5, "juin": 6, "juil.": 7, "août": 8, "sept.": 9, "oct.": 10, "nov.": 11, "déc.": 12}
    ds = re.findall(r"(\d{1,2}) (janv\.|févr\.|mars|avr\.|mai|juin|juil\.|août|sept\.|oct\.|nov\.|déc\.) (20\d\d)", t[t.find("Aujourd'hui"):t.find("Aujourd'hui") + 200])[:4]
    m = re.search(r"10 ans Débloquer → ((?:\s*\d+,\d+ %){4})", t)
    if m and len(ds) == 4:
        for (j, mo, a), v in zip(ds, re.findall(r"\d+,\d+", m.group(1))):
            out.append((datetime.date(int(a), mois[mo], int(j)).isoformat(), "cms10", nombre(v), "bluegamma"))
    return out


def main():
    hist = D / "taux-historique.csv"
    lignes = {}
    if hist.exists():
        with hist.open() as f:
            for r in csv.reader(f, delimiter=";"):
                if len(r) == 4 and r[0] != "date":
                    lignes[(r[0], r[1])] = (float(r[2]), r[3])
    voulus = []
    obs = ROOT / "structures.json"
    if obs.exists():  # dates de constatation passées sur le TEC 10, à relever si absentes
        for p in json.loads(obs.read_text()).get("produits", []):
            if p.get("sousJacent") == "tec10":
                for d in p.get("constatations", []):
                    dd = datetime.date.fromisoformat(d)
                    if dd <= datetime.date.today() and (d, "tec10") not in lignes:
                        voulus.append(dd)
    nouveaux, sources_ko = [], []
    for nom, f in (("euribor (Banque de Finlande)", euribor_finlande), ("euribor (euribor-rates.eu)", euribor_rates_eu),
                   ("TEC 10", lambda: tec10(voulus)), ("CMS 10 ans", cms10)):
        try:
            r = f()
        except Exception as e:
            r = []
            print(f"{nom} : erreur {e}")
        print(f"{nom} : {len(r)} valeurs")
        if not r:
            sources_ko.append(nom)
        for d, cle, v, src in r:
            if (d, cle) not in lignes or lignes[(d, cle)][1] != "Banque de Finlande":  # le fixing officiel prime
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
    (D / "taux.json").write_text(json.dumps({"at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "taux": derniers,
                                             "manquants": manquants, "sourcesEnPanne": sources_ko}, ensure_ascii=False, indent=1))
    print("Derniers :", json.dumps(derniers, ensure_ascii=False), "| nouveaux :", len(nouveaux), "| manquants :", manquants)


if __name__ == "__main__":
    main()
