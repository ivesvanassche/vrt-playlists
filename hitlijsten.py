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
    # wekelijks
    ("mnm50", "MNM50", "week", "MNM"),
    ("studio-brussel-de-afrekening", "De Afrekening", "week", "Studio Brussel"),
    ("vrt-radio-2-top-30", "Radio 2 Top 30", "week", "Radio 2"),
    ("vrt-radio-1-vox", "Radio 1 Vox", "week", "Radio 1"),
    # Studio Brussel
    ("de-tijdloze-100", "De Tijdloze", "jaar", "Studio Brussel"),
    ("studio-brussel-de-tijdloze-countdown", "De Tijdloze Countdown", "jaar", "Studio Brussel"),
    ("studio-brussel-de-eindafrekening", "De Eindafrekening", "jaar", "Studio Brussel"),
    ("top-30-van-de-afrekening", "Top 30 van De Afrekening", "jaar", "Studio Brussel"),
    ("de-zwaarste-lijst", "De Zwaarste Lijst", "jaar", "Studio Brussel"),
    ("eigen-kweek", "Eigen Kweek", "jaar", "Studio Brussel"),
    ("greatest-switch", "Greatest Switch", "jaar", "Studio Brussel"),
    ("hooray-100", "Hooray 100", "jaar", "Studio Brussel"),
    ("studio-brussel-de-500-van-de-jaren-nul", "De 500 van de jaren nul", "jaar", "Studio Brussel"),
    ("top-100-van-deze-eeuw", "Top 100 van deze eeuw", "jaar", "Studio Brussel"),
    ("studio-brussel-untz-anthems", "Untz Anthems", "jaar", "Studio Brussel"),
    ("de-tijdloze-tijd-voor-80", "Tijd voor 80", "jaar", "Studio Brussel"),
    ("de-tijdloze-tijd-voor-90", "Tijd voor 90", "jaar", "Studio Brussel"),
    ("tijd-voor-bob-dylan", "Tijd voor Bob Dylan", "jaar", "Studio Brussel"),
    ("tijd-voor-prince", "Tijd voor Prince", "jaar", "Studio Brussel"),
    ("tijd-voor-u2", "Tijd voor U2", "jaar", "Studio Brussel"),
    # Radio 1
    ("vrt-radio-1-vox-100", "Radio 1 Vox 100", "jaar", "Radio 1"),
    ("100-op-1", "100 op 1", "jaar", "Radio 1"),
    ("belpop-100", "Belpop 100", "jaar", "Radio 1"),
    ("classics-100-1000", "Classics 100/1000", "jaar", "Radio 1"),
    ("de-lage-landenlijst", "De Lage Landenlijst", "jaar", "Radio 1"),
    ("Slow-top-5", "Slow Top 5", "jaar", "Radio 1"),
    ("studio-france", "Studio France", "jaar", "Radio 1"),
    # MNM, Radio 2, Radio Bene
    ("mnm1000", "MNM1000", "jaar", "MNM"),
    ("vrt-radio-2top-2000", "Radio 2 Top 2000", "jaar", "Radio 2"),
    ("radio-bene-evergreen1000", "Radio Bene Evergreen 1000", "jaar", "Radio Bene"),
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
    slugs = {l[0] for l in LIJSTEN}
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
    for s in slugs:   # de sitemap mist soms edities: ook de pagina van de lijst zelf bekijken
        time.sleep(PAUZE / 2)
        for e in re.findall(rf'href="/hitlijsten/{re.escape(s)}/([^"/?#]+)/?"', haal(f"{BASIS}/hitlijsten/{s}") or ""):
            uit[s].add(e)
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
    d.setdefault("leeg", [])   # edities waarvan de pagina wel bestaat maar geen nummers bevat
    d.setdefault("lopend", [])  # edities die tijdens de uitzending nog aangevuld worden (bv. Tijdloze Countdown)
    d.setdefault("klaar", [])   # jaarlijsten van dit jaar die na de uitzending volledig zijn
    return d


def bewaar(slug: str, d: dict) -> None:
    MAP.mkdir(parents=True, exist_ok=True)
    d["edities"] = dict(sorted(d["edities"].items()))
    for k in ("leeg", "lopend", "klaar"):
        d[k] = sorted(set(d[k]))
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
    lijsten = [laad(s, n, so) for s, n, so, _ in LIJSTEN]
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
    for li, ((slug, _, _, zender), d) in enumerate(zip(LIJSTEN, lijsten)):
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
        meta.append({"slug": slug, "naam": d["naam"], "soort": d["soort"], "zender": zender, "laatste": laatste,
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
    lijsten = {s: laad(s, n, so) for s, n, so, _ in LIJSTEN if not args.lijst or s in args.lijst}
    # nieuwste eerst, zodat de actuele lijsten er meteen zijn en het archief daarna aangevuld wordt
    te_doen = sorted(((e, s) for s in lijsten for e in edities[s]
                      if e not in lijsten[s]["edities"] and e not in lijsten[s]["leeg"]),
                     key=lambda x: (x[0][:4], x[0]), reverse=True)
    if args.max:
        te_doen = te_doen[:args.max]
    # Lijsten die live aangevuld worden opnieuw ophalen tot ze af zijn. Jaarlijsten van dit jaar
    # (of het volgende) die nog niet als klaar gemarkeerd zijn, ook: zo wordt een lopende lijst
    # die al eerder opgehaald werd, toch opgemerkt.
    jaar = datetime.datetime.now(TZ).year
    soort = {l[0]: l[2] for l in LIJSTEN}
    opnieuw = [(e, s) for s, d in lijsten.items() for e in d["edities"]
               if e in d["lopend"] or (soort[s] == "jaar" and e[:4].isdigit() and int(e[:4]) >= jaar
                                       and e not in d["klaar"])]
    te_doen = opnieuw + [x for x in te_doen if x not in opnieuw]
    print(f"Hitlijsten: {len(te_doen)} nieuwe edities ophalen…", flush=True)
    gedaan = mislukt = leeg = later = 0
    for e, s in te_doen:
        time.sleep(args.pauze)
        pagina = haal(f"{BASIS}/hitlijsten/{s}/{e}")
        rijen = lees_editie(pagina) if pagina else []
        bestond = e in lijsten[s]["edities"]
        if rijen and pagina and soort[s] == "jaar":
            d = lijsten[s]
            if "tijdens de uitzending bijgewerkt" in pagina.lower():
                d["lopend"].append(e)
                print(f"  {s} {e}: wordt nog aangevuld ({len(rijen)} nummers)")
            else:
                d["lopend"] = [x for x in d["lopend"] if x != e]
                if e[:4].isdigit() and int(e[:4]) >= jaar:
                    d["klaar"].append(e)
        if bestond and not rijen:
            print(f"  {s} {e}: opnieuw ophalen gaf niets, bestaande gegevens blijven")
            continue
        if not rijen and pagina and '<ol class="chart"' in pagina:
            # De pagina bestaat, maar de lijst is leeg (bv. MNM50 2024-31): onthouden en niet elke dag opnieuw proberen.
            lijsten[s]["leeg"].append(e)
            leeg += 1
            print(f"  {s} {e}: lege lijst op hitnoteringen.be, wordt voortaan overgeslagen")
            continue
        if not rijen and pagina and "volledige lijst verschijnt op deze pagina" in pagina.lower():
            # Aankondiging van een lijst die nog uitgezonden moet worden (bv. De Tijdloze vóór 31/12):
            # geen fout, en niet als leeg onthouden, zodat ze na de uitzending wel opgehaald wordt.
            later += 1
            print(f"  {s} {e}: nog niet uitgezonden, later opnieuw")
            continue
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
    print(f"Hitlijsten: {gedaan} edities opgehaald, {leeg} leeg, {later} nog niet uitgezonden, {mislukt} mislukt.")
    verwerk()
    return 0 if gedaan or leeg or later or not mislukt else 1


if __name__ == "__main__":
    sys.exit(main())
