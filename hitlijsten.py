#!/usr/bin/env python3
"""Hitlijsten van hitnoteringen.be ophalen en koppelen aan de nummers van Gedraaid.

1. Welke edities er zijn, staat in de sitemap van hitnoteringen.be (sitemap-episodes.xml).
2. Elke editie die we nog niet hebben, wordt één keer opgehaald (gewone HTML, geen sleutel nodig)
   en bewaard in data/hitlijsten/<lijst>.json. Een editie verandert niet meer, dus nooit opnieuw.
3. data/hitlijsten-site.json: per nummer uit Gedraaid (data/songs.csv) in welke lijsten het stond,
   de plaats in de laatste editie, de hoogste notering en hoe vaak. De website leest dat bestand.

Gebruik:
    python hitlijsten.py              # nieuwe edities ophalen (max. MAX_PER_RUN) en verwerken
    python hitlijsten.py --max 0      # alles ophalen wat ontbreekt, zonder maximum
    python hitlijsten.py --alleen-verwerken
"""
import argparse
import csv
import datetime
import html
import json
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from vrt_playlists import sleutel, vergelijkbaar, hoofdartiest, zonder_live, schone_tekst

BASIS = "https://www.hitnoteringen.be"
DATA = Path("data")
MAP = DATA / "hitlijsten"
SITE = DATA / "hitlijsten-site.json"
SONGS = DATA / "songs.csv"
TZ = ZoneInfo("Europe/Brussels")
PAUZE = 1.0             # beleefd blijven: één pagina per seconde
MAX_PER_RUN = 1500      # eerste keer: het archief over een paar dagen verdelen

# De lijsten die in Gedraaid komen: (slug op hitnoteringen.be, korte naam, soort)
# soort "week": wekelijkse lijst; "jaar": één editie per jaar (eindejaarslijsten)
LIJSTEN = [
    ("mnm50", "MNM50", "week"),
    ("studio-brussel-de-afrekening", "De Afrekening", "week"),
    ("vrt-radio-2-top-30", "Radio 2 Top 30", "week"),
    ("vrt-radio-1-vox", "Radio 1 Vox", "week"),
    ("de-tijdloze-100", "De Tijdloze", "jaar"),
    ("studio-brussel-de-eindafrekening", "De Eindafrekening", "jaar"),
    ("mnm1000", "MNM1000", "jaar"),
    ("vrt-radio-2top-2000", "Radio 2 Top 2000", "jaar"),
    ("vrt-radio-1-vox-100", "Radio 1 Vox 100", "jaar"),
    ("radio-bene-evergreen1000", "Radio Bene Evergreen 1000", "jaar"),
]

sessie = requests.Session()
sessie.headers["User-Agent"] = "gedraaid-hitlijsten/1.0 (persoonlijk project; https://github.com/ivesvanassche/vrt-playlists)"


def haal(url: str, tries: int = 4) -> str | None:
    for poging in range(tries):
        try:
            r = sessie.get(url, timeout=60)
            if r.status_code == 200:
                return r.text
            if r.status_code == 404:
                return None
        except requests.RequestException:
            pass
        time.sleep(5 * (poging + 1))
    return None


# ---------- Edities en pagina's ----------

def alle_edities() -> dict[str, list[str]]:
    """Per lijst de edities ("2026-50", "2025", ...) volgens de sitemap."""
    slugs = {s for s, _, _ in LIJSTEN}
    uit: dict[str, set] = {s: set() for s in slugs}
    xml = haal(f"{BASIS}/sitemap.xml") or ""
    paginas = [html.unescape(u) for u in re.findall(r"<loc>([^<]*sitemap-episodes[^<]*)</loc>", xml)]
    if not paginas:
        raise RuntimeError("sitemap van hitnoteringen.be niet gevonden of geblokkeerd")
    for p in paginas:
        time.sleep(PAUZE / 2)
        for url in re.findall(r"<loc>([^<]*)</loc>", haal(p) or ""):
            m = re.search(r"/hitlijsten/([^/]+)/([^/?#]+)/?$", url)
            if m and m.group(1) in slugs:
                uit[m.group(1)].add(m.group(2))
    return {s: sorted(e) for s, e in uit.items()}


_ENTRY = re.compile(r'<li class="entry">(.*?)</li>', re.S)


def _span(klasse: str, blok: str) -> str:
    m = re.search(rf'<span class="{klasse}"[^>]*>(.*?)</span>', blok, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def lees_editie(pagina: str) -> list[dict]:
    rijen = []
    for blok in _ENTRY.findall(pagina):
        sp = re.search(r'open\.spotify\.com/track/([A-Za-z0-9]+)', blok)
        rijen.append({
            "pos": _span("position", blok), "vw": _span("vw", blok), "aw": _span("aw", blok),
            "artiest": _span("artiest", blok), "titel": _span("titel", blok), "sp": sp.group(1) if sp else "",
        })
    return [r for r in rijen if r["artiest"] and r["titel"]]


# ---------- Opslag per lijst ----------
# {"naam":..., "soort":..., "nummers": [[artiest, titel, spotify-id], ...],
#  "edities": {"2026-50": [[nummer, vorige, aantal], ...]}}   (plaats = volgorde, tenzij 4de veld)

def pad(slug: str) -> Path:
    return MAP / f"{slug}.json"


def laad(slug: str, naam: str, soort: str) -> dict:
    p = pad(slug)
    d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    d.update(naam=naam, soort=soort)
    d.setdefault("nummers", [])
    d.setdefault("edities", {})
    return d


def bewaar(slug: str, d: dict) -> None:
    MAP.mkdir(parents=True, exist_ok=True)
    d["edities"] = dict(sorted(d["edities"].items()))
    pad(slug).write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def getal(x: str) -> int:
    return int(x) if x.isdigit() else 0


def voeg_toe(d: dict, editie: str, rijen: list[dict]) -> None:
    idx = {(n[0], n[1]): i for i, n in enumerate(d["nummers"])}
    uit = []
    for k, r in enumerate(rijen):
        i = idx.get((r["artiest"], r["titel"]))
        if i is None:
            i = idx[(r["artiest"], r["titel"])] = len(d["nummers"])
            d["nummers"].append([r["artiest"], r["titel"], r["sp"]])
        elif r["sp"] and not d["nummers"][i][2]:
            d["nummers"][i][2] = r["sp"]
        rij = [i, getal(r["vw"]), getal(r["aw"])]
        if getal(r["pos"]) != k + 1:
            rij.append(getal(r["pos"]))
        uit.append(rij)
    d["edities"][editie] = uit


# ---------- Koppelen aan Gedraaid ----------

def zonder_haakjes(t: str) -> str:
    return re.sub(r"\s*[(\[][^)\]]*[)\]]\s*", " ", t).strip() or t


def sleutels(artiest: str, titel: str) -> list[str]:
    """Hoofdsleutel (zelfde als vrt_playlists.sleutel) en reserve zonder haakjes in de titel."""
    a = vergelijkbaar(hoofdartiest(schone_tekst(artiest)))
    t = zonder_live(schone_tekst(titel))
    return [a + "\t" + vergelijkbaar(t), a + "\t" + vergelijkbaar(zonder_haakjes(t))]


def verwerk() -> None:
    lijsten = [laad(s, n, so) for s, n, so in LIJSTEN]
    # Gedraaide nummers: hun sleutel zoals de website die berekent
    gedraaid: dict[str, str] = {}
    reserve: dict[str, str] = {}
    if SONGS.exists():
        with SONGS.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                k = sleutel(r["artiest"], r["titel"])
                hk, rk = sleutels(r["artiest"], r["titel"])
                gedraaid[hk] = k
                reserve.setdefault(rk, k)
    stats: dict[str, list] = {}
    meta = []
    for li, ((slug, _, _), d) in enumerate(zip(LIJSTEN, lijsten)):
        edities = list(d["edities"])
        laatste = edities[-1] if edities else ""
        per: dict[int, list] = {}      # nummer -> [nu, hoogste, aantal, eerste, laatste]
        for e in edities:
            for k, rij in enumerate(d["edities"][e]):
                pos = rij[3] if len(rij) > 3 else k + 1
                s = per.get(rij[0])
                if not s:
                    per[rij[0]] = s = [0, pos, 0, e, e]
                s[1] = min(s[1], pos) if pos else s[1]
                s[2] += 1
                s[4] = e
                if e == laatste:
                    s[0] = pos
        for i, s in per.items():
            art, tit = d["nummers"][i][:2]
            hk, rk = sleutels(art, tit)
            k = gedraaid.get(hk) or gedraaid.get(rk) or reserve.get(rk)
            if k:
                stats.setdefault(k, []).append([li, *s])
        meta.append({"slug": slug, "naam": d["naam"], "soort": d["soort"], "laatste": laatste,
                     "edities": len(edities), "eerste": edities[0] if edities else ""})
    for v in stats.values():   # beste notering eerst
        v.sort(key=lambda x: (x[1] == 0, x[2]))
    site = {"generated": datetime.datetime.now(TZ).isoformat(timespec="minutes"),
            "lijsten": meta,
            "s": stats}   # sleutel -> [[lijst, nu (0 = niet), hoogste, aantal edities, eerste, laatste], ...]
    SITE.write_text(json.dumps(site, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Hitlijsten verwerkt: {len(stats)} nummers uit Gedraaid stonden in een hitlijst.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=MAX_PER_RUN, help="maximum aantal nieuwe edities (0 = alles)")
    ap.add_argument("--alleen-verwerken", action="store_true")
    ap.add_argument("--lijst", action="append", help="alleen deze lijst(en) ophalen (slug)")
    ap.add_argument("--pauze", type=float, default=PAUZE)
    args = ap.parse_args()
    if args.alleen_verwerken:
        verwerk()
        return 0
    try:
        edities = alle_edities()
    except RuntimeError as e:
        print(f"Hitlijsten: {e}")
        verwerk()
        return 1
    lijsten = {s: laad(s, n, so) for s, n, so in LIJSTEN if not args.lijst or s in args.lijst}
    # nieuwste eerst, zodat de actuele lijsten er meteen zijn en het archief daarna aangevuld wordt
    te_doen = sorted(((e, s) for s in lijsten for e in edities[s] if e not in lijsten[s]["edities"]),
                     key=lambda x: (x[0][:4], x[0]), reverse=True)
    if args.max:
        te_doen = te_doen[:args.max]
    print(f"Hitlijsten: {len(te_doen)} nieuwe edities ophalen…", flush=True)
    gedaan = mislukt = 0
    for e, s in te_doen:
        time.sleep(args.pauze)
        pagina = haal(f"{BASIS}/hitlijsten/{s}/{e}")
        rijen = lees_editie(pagina) if pagina else []
        if not rijen:
            mislukt += 1
            print(f"  {s} {e}: niets gevonden")
            if mislukt >= 20 and not gedaan:
                break
            continue
        voeg_toe(lijsten[s], e, rijen)
        gedaan += 1
        if gedaan % 100 == 0:
            for slug, d in lijsten.items():
                bewaar(slug, d)
            print(f"  {gedaan} van {len(te_doen)} edities…", flush=True)
    for slug, d in lijsten.items():
        bewaar(slug, d)
    print(f"Hitlijsten: {gedaan} edities opgehaald, {mislukt} mislukt.")
    verwerk()
    return 0 if gedaan or not te_doen else 1


if __name__ == "__main__":
    sys.exit(main())
