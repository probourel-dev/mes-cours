"""Sonde ponctuelle (validée par Alan le 17/12/2026) : quelles sources publient un cours pour les lignes encore sans cours quotidien."""
import re, urllib.request, sys
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36", "Accept-Language": "fr-FR,fr;q=0.9"}
def get(u):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return 0, str(e)[:120]
for isin in sys.argv[1:]:
    print("=====", isin)
    s, h = get(f"https://live.euronext.com/en/instrumentSearch/searchJSON?q={isin}")
    print("euronext", s, h[:500].replace("\n", " "))
    s, h = get(f"https://www.boursorama.com/recherche/ajax?query={isin}&searchId=")
    print("boursorama", s, sorted(set(re.findall(r'href="(/bourse/[^"]+)"', h)))[:4])
    s, h = get(f"https://www.morningstar.fr/fr/util/SecuritySearch.ashx?q={isin}&limit=3")
    print("morningstar", s, h[:250].replace("\n", " | "))
    s, h = get(f"https://www.zonebourse.com/recherche/?q={isin}")
    print("zonebourse", s, sorted(set(re.findall(r'href="(/cours/[^"]+)"', h)))[:3])
