#!/usr/bin/env python3
"""État des produits structurés suivis : conditions (structures.json) confrontées aux taux relevés (donnees/taux-historique.csv).

Sortie : donnees/structures-etat.json  {at, produits: {isin: {etat, texte, niveau, constatations, ...}}}
etat : « rembourse » (remboursement anticipé déclenché), « ok » (condition de coupon remplie au dernier niveau connu),
       « limite » (à 0,25 point ou moins du seuil), « ko » (condition non remplie), « fixe » (gain sans condition),
       « inconnu » (conditions non lues).
Une constatation passée se lit au taux du jour même, sinon du premier jour publié dans les 4 jours qui suivent.
Une valeur de marché (CMS, bluegamma) à moins de 0,05 point du seuil est marquée « à confirmer » : seul le fixing officiel
de l'émetteur fait foi.
"""
import csv
import datetime
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
D = ROOT / "donnees"
LIB = {"euribor3m": "Euribor 3 mois", "euribor12m": "Euribor 12 mois", "cms10": "CMS 10 ans", "tec10": "TEC 10"}
MARGE = 0.05


def pc(x, n=2):
    return f"{x:.{n}f}".replace(".", ",") + " %"


def pg(x):
    """Pourcentage sans zéros inutiles : 6 %, 5,25 %, 1,875 %."""
    return (f"{x:.3f}".rstrip("0").rstrip(".")).replace(".", ",") + " %"


def pts(x):
    return f"{abs(x):.2f}".replace(".", ",") + (" point" if abs(x) < 2 else " points")


def jj(d):
    return datetime.date.fromisoformat(d).strftime("%d/%m/%Y")


def charger_taux():
    serie = {}
    with (D / "taux-historique.csv").open() as f:
        for r in csv.DictReader(f, delimiter=";"):
            serie.setdefault(r["taux"], {})[r["date"]] = (float(r["valeur"]), r["source"])
    return serie


def fixing(serie, d):
    """Taux du jour d, sinon du premier jour publié dans les 4 jours suivants."""
    d0 = datetime.date.fromisoformat(d)
    for k in range(5):
        x = serie.get((d0 + datetime.timedelta(days=k)).isoformat())
        if x:
            return (d0 + datetime.timedelta(days=k)).isoformat(), x[0], x[1]
    return None


def dernier(serie):
    d = max(serie)
    return d, serie[d][0], serie[d][1]


def coupon_conditionnel(p, serie, auj):
    sj, sc, sr, cp = p["sousJacent"], p["seuilCoupon"], p["seuilRappel"], p["coupon"]
    nd, niv, src = dernier(serie)
    passees = [d for d in p["constatations"] if d <= auj]
    futures = [d for d in p["constatations"] if d > auj]
    cons, nb_ok, nb_ko, nb_inc, rembourse = [], 0, 0, 0, None
    for d in passees:
        f = fixing(serie, d)
        rappel_possible = p["rappelDes"] <= d <= p["rappelJusqua"]
        if not f or f[0] > auj:
            cons.append({"date": d, "niveau": None, "coupon": None, "rappel": None})
            nb_inc += 1
            continue
        _, v, s = f
        incertain = "bluegamma" in s and abs(v - sc) < MARGE
        c = v <= sc
        r = rappel_possible and v <= sr
        cons.append({"date": d, "niveau": v, "source": s, "coupon": c, "rappel": r if rappel_possible else None, "aConfirmer": incertain})
        if incertain:
            nb_inc += 1
        elif c:
            nb_ok += 1
        else:
            nb_ko += 1
        if r and not (incertain or ("bluegamma" in s and abs(v - sr) < MARGE)):
            rembourse = d
            break
    gain = round(nb_ok * cp, 3)
    lib = LIB[sj]
    ecart = round(niv - sc, 4)
    o = {"niveau": niv, "niveauDate": nd, "niveauSource": src, "seuilCoupon": sc, "seuilRappel": sr, "coupon": cp,
         "couponPeriode": p.get("couponPeriode"), "constatations": cons, "couponsEnregistres": nb_ok, "couponsManques": nb_ko,
         "couponsInconnus": nb_inc, "gainEnregistre": gain, "ecartCoupon": ecart, "ecartRappel": round(niv - sr, 4)}
    if rembourse:
        o["etat"], o["rembourse"] = "rembourse", rembourse
        o["texte"] = (f"Remboursement anticipé déclenché le {jj(rembourse)} : {lib} à {pc(next(c['niveau'] for c in cons if c['date'] == rembourse), 3)}, "
                      f"sous le seuil de {pc(sr)}. Le capital est rendu avec {pg(gain)} de coupons.")
        return o
    o["etat"] = "ok" if niv <= sc else ("limite" if ecart <= 0.25 else "ko")
    t = f"{lib} à {pc(niv, 3)} le {jj(nd)}, seuil du coupon à {pc(sc)} : "
    t += "condition remplie" if niv <= sc else f"condition non remplie, il manque {pts(ecart)}"
    t += f". Coupons enregistrés : {nb_ok} sur {len(passees)}"
    if nb_inc:
        t += f" ({nb_inc} à vérifier)"
    if nb_ok:
        t += f", soit {pg(gain)} du capital"
    t += "."
    if futures:
        prochaine = futures[0]
        o["prochaine"] = prochaine
        t += f" Prochaine constatation le {jj(prochaine)}"
        if prochaine >= p["rappelDes"]:
            t += f" ; remboursement anticipé si le taux est à {pc(sr)} ou moins"
        else:
            t += f" ; remboursement anticipé possible à partir du {jj(p['rappelDes'])} si le taux est à {pc(sr)} ou moins"
        t += "."
    o["texte"] = t
    return o


def euribor_inverse(p, serie, auj):
    nd, niv, src = dernier(serie)
    cpn = max(p["plancher"], min(p["plafond"], p["plafond"] - niv))
    cons = []
    for d in [d for d in p["constatations"] if d <= auj]:
        f = fixing(serie, d)
        cons.append({"date": d, "niveau": f[1] if f else None,
                     "coupon": round(max(p["plancher"], min(p["plafond"], p["plafond"] - f[1])), 3) if f else None})
    acquis = p["couponAn1"] + sum(c["coupon"] or 0 for c in cons)
    futurs = [d for d in p["rappelEmetteur"] if d > auj]
    t = (f"Coupon de {pg(p['couponAn1'])} acquis pour la 1re année. Avec l'Euribor 3 mois à {pc(niv, 3)} le {jj(nd)}, "
         f"le coupon des années suivantes serait de {pc(cpn)} par an (8 % moins l'Euribor 3 mois), versé au remboursement.")
    if futurs:
        t += f" Remboursement possible au gré de SG chaque année, prochaine date le {jj(futurs[0])}."
    return {"etat": "ok" if cpn > 0 else "ko", "niveau": niv, "niveauDate": nd, "niveauSource": src, "couponIndicatif": round(cpn, 3),
            "gainEnregistre": acquis, "constatations": cons, "prochaine": futurs[0] if futurs else None, "texte": t}


def main():
    taux = charger_taux()
    auj = datetime.date.today().isoformat()
    produits = json.loads((ROOT / "structures.json").read_text())["produits"]
    out = {}
    for p in produits:
        base = {"nom": p["nom"], "emetteur": p.get("emetteur"), "type": p["type"], "sousJacent": p.get("sousJacent"), "source": p.get("source")}
        serie = taux.get(p.get("sousJacent"), {})
        if p["type"] == "fixe":
            base.update(etat="fixe", texte=(f"Gain sans condition de {pg(p['gain'])} {p['gainPeriode']}, versé au remboursement "
                                            f"(au gré de SG dès le {jj(p['rappelEmetteurDes'])}, sinon à l'échéance du {jj(p['echeance'])}). "
                                            f"Émise le {jj(p['emission'])}."))
        elif p["type"] == "inconnu" or not serie:
            t = "Conditions à compléter : le DIC n'a pas pu être lu."
            if serie:
                nd, niv, _ = dernier(serie)
                t += f" {LIB[p['sousJacent']]} à {pc(niv, 3)} le {jj(nd)}."
            base.update(etat="inconnu", texte=t)
        elif p["type"] == "coupon_conditionnel":
            base.update(coupon_conditionnel(p, serie, auj))
        elif p["type"] == "euribor_inverse":
            base.update(euribor_inverse(p, serie, auj))
        out[p["isin"]] = base
        print(p["isin"], "|", base["etat"], "|", base["texte"])
    (D / "structures-etat.json").write_text(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                         "produits": out}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
