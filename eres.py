#!/usr/bin/env python3
"""Valeurs liquidatives des FCPE Eres (épargne salariale), par leur code AMF (990000…).

Eres ne publie ces valeurs que dans un module de sa fiche fonds (www.eres-group.com/eres/new_fiche_fonds.php?id=<code>),
qui ne s'affiche que dans un vrai navigateur : on l'ouvre avec Chromium sans fenêtre (Playwright) et on lit la carte du
fonds (« <valeur> € Au JJ/MM/AAAA »). Comme pour recuperer.py, un cours n'est gardé que s'il vient d'une carte qui porte
le code cherché et date de moins de 10 jours ; sinon le code reste « manquant », jamais un mauvais cours.

Entrée  : fcpe.txt (un code AMF par ligne ; « # » commente).
Sorties : ajoutées à celles de recuperer.py (derniers.json, historique-AAAA.csv, rapport.json), source « eres ».
          --essai : seulement donnees/eres-essai.json, sans rien toucher d'autre.
"""
import csv
import datetime
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent
D = ROOT / "donnees"
CODE = re.compile(r"^\d{12}$")
URL = "https://www.eres-group.com/eres/new_fiche_fonds.php?id={}"


def lire_carte(page, code):
    page.goto(URL.format(code), wait_until="domcontentloaded", timeout=60000)
    page.wait_for_function(
        "c => { const e = document.querySelector('fund-card'); const t = e && e.shadowRoot ? e.shadowRoot.textContent : '';"
        " return t.includes(c) && /Au\\s*\\d{2}\\/\\d{2}\\/\\d{4}/.test(t); }",
        arg=code, timeout=45000)
    texte = page.evaluate("() => document.querySelector('fund-card').shadowRoot.textContent")
    texte = re.sub(r"\s+", " ", texte.replace("\u00a0", " ").replace("\u202f", " "))
    m = re.search(re.escape(code) + r"\s*([\d ]+,\d+)\s*€\s*Au\s*(\d{2})/(\d{2})/(\d{4})", texte)
    if not m:
        return None, texte[:200]
    cours = float(m.group(1).replace(" ", "").replace(",", "."))
    date = f"{m.group(4)}-{m.group(3)}-{m.group(2)}"
    return {"cours": cours, "devise": "EUR", "date": date, "source": "eres", "symbole": code}, None


def main():
    essai = "--essai" in sys.argv
    codes = [l.split("#")[0].strip() for l in (ROOT / "fcpe.txt").read_text().splitlines()]
    codes = sorted({c for c in codes if CODE.match(c)})
    if essai:
        codes = codes[:2]
    from playwright.sync_api import sync_playwright
    limite = (datetime.date.today() - datetime.timedelta(days=10)).isoformat()
    res, manquants, notes, diag, reseau = {}, [], {}, None, []
    with sync_playwright() as p:
        nav = p.chromium.launch()
        page = nav.new_page(locale="fr-FR")
        page.on("response", lambda r: reseau.append(f"{r.status} {r.url.split('?')[0][:90]}") if "eres-group.com" not in r.url else None)
        page.on("console", lambda m: reseau.append(f"console {m.type}: {m.text[:120]}") if m.type in ("error", "warning") else None)
        for code in codes:
            try:
                r, note = lire_carte(page, code)
            except Exception as e:
                r, note = None, f"{type(e).__name__}: {str(e)[:150]}"
                if essai and not diag:
                    diag = page.evaluate("""() => {
                        const fc = document.querySelector('fund-card');
                        const btns = [...document.querySelectorAll('button,a')].map(b => b.innerText.trim()).filter(t => t && t.length < 40 && /accept|refus|cookie|consent|continuer|param/i.test(t));
                        const scripts = [...document.scripts].map(s => s.src).filter(s => s && !s.includes('eres-group.com')).map(s => s.split('?')[0]);
                        return {title: document.title, fundCard: !!fc, shadow: fc && fc.shadowRoot ? fc.shadowRoot.textContent.slice(0, 200) : null,
                                defined: !!customElements.get('fund-card'), boutons: btns.slice(0, 10), scripts: scripts.slice(0, 15),
                                debut: document.body.innerText.slice(0, 400)};
                    }""")
                    diag["reseau"] = reseau[-15:]
            if r and r["date"] < limite:
                r, note = None, f"valeur trop ancienne ({r['date']})"
            if r:
                res[code] = r
            else:
                manquants.append(code)
                notes[code] = note
        nav.close()
    at = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    print(f"{len(res)}/{len(codes)} valeurs Eres trouvées ; manquants : {', '.join(manquants) or 'aucun'}")
    if essai:
        (D / "eres-essai.json").write_text(json.dumps({"at": at, "trouves": res, "manquants": manquants, "notes": notes, "diag": diag},
                                                      ensure_ascii=False, indent=1))
        return 0
    derniers = json.loads((D / "derniers.json").read_text()) if (D / "derniers.json").exists() else {}
    derniers.update(res)
    (D / "derniers.json").write_text(json.dumps(derniers, ensure_ascii=False, indent=1, sort_keys=True))
    hist = D / f"historique-{datetime.date.today().year}.csv"
    deja = set()
    if hist.exists():
        with hist.open() as f:
            deja = {(row[0], row[1]) for row in csv.reader(f, delimiter=";") if len(row) > 1}
    with hist.open("a", newline="") as f:
        w = csv.writer(f, delimiter=";")
        if not deja:
            w.writerow(["date", "isin", "cours", "devise", "source"])
        for code, c in res.items():
            if (c["date"], code) not in deja:
                w.writerow([c["date"], code, c["cours"], c["devise"], c["source"]])
    rp = D / "rapport.json"
    rap = json.loads(rp.read_text()) if rp.exists() else {"suivis": 0, "trouves": 0, "manquants": []}
    rap["suivis"] = rap.get("suivis", 0) + len(codes)
    rap["trouves"] = rap.get("trouves", 0) + len(res)
    rap["manquants"] = sorted(set(rap.get("manquants", [])) | set(manquants))
    rp.write_text(json.dumps(rap, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
