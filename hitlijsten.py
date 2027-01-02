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
SPOTIFY_PER_RUN = 100   # zoveel Spotify-links van nieuwe nummers in weeklijsten opzoeken (1 vraag per nummer)
PAUZE = 1.0             # beleefd blijven: één pagina per seconde
MAX_PER_RUN = 1500      # eerste keer: het archief over een paar dagen verdelen

# De lijsten die in Gedraaid komen: (slug op hitnoteringen.be, korte naam, soort)
# soort "week": wekelijkse lijst; "jaar": één editie per jaar (eindejaarslijsten)
# Onze eigen weeklijsten, gemaakt door top100.py (niet van hitnoteringen.be): van alle zenders en van de alternatieve
EIGEN = [("gedraaid-top-100", "Gedraaid Top 100", "week", "Gedraaid"),
         ("gedraaid-top-100-alternatief", "Gedraaid Top 100 alternatief", "week", "Gedraaid")]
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
    # Joe en Willy (zonder hun albumlijsten: daar staan albums in, geen nummers)
    ("joe-top-2000", "Joe Top 2000", "jaar", "Joe"),
    ("joe-kerst-top-50-100", "Joe Kerst Top 100", "jaar", "Joe"),
    ("best-belgium-top-100-150", "Joe Best of Belgium", "jaar", "Joe"),
    ("de-franse-top-100-150", "Joe Franse Top 100", "jaar", "Joe"),
    ("80s-top-1000", "Joe 80s Top 800", "jaar", "Joe"),
    ("joe-90s-top-500", "Joe 90s Top 500", "jaar", "Joe"),
    ("celebrate-70s", "Joe 70s Top 500", "jaar", "Joe"),
    ("celebrate-80s", "Joe Celebrate the 80s", "jaar", "Joe"),
    ("celebrate-70s-top-77", "Joe Celebrate the 70s Top 77", "jaar", "Joe"),
    ("joe-b-soundtrack-top-100", "Joe Soundtrack Top 100", "jaar", "Joe"),
    ("joe-b-tien-om-te-zien-top-30", "Joe Tien om te zien Top 30", "jaar", "Joe"),
    ("hittelijst", "Joe De Hittelijst", "jaar", "Joe"),
    ("joe-singalong-top-100", "Joe Singalong Top 100", "jaar", "Joe"),
    ("singalong-600", "Joe Singalong 600", "jaar", "Joe"),
    ("tricolore-top-100", "Joe Tricolore Top 100", "jaar", "Joe"),
    ("onsterfelijke-top-100150", "Joe Onsterfelijke Top 100", "jaar", "Joe"),
    ("joe-disco-top-100", "Joe Disco Top 100", "jaar", "Joe"),
    ("truck-66", "Joe Truck 66", "jaar", "Joe"),
    ("joe-zomer-top-100-200", "Joe Zomer Top 100", "jaar", "Joe"),
    ("black-beautiful-top-100", "Joe Black Is Beautiful Top 100", "jaar", "Joe"),
    ("de-week-van-de-nummer-1-hits", "Joe Week van de nummer 1-hits", "jaar", "Joe"),
    ("hot-ladies-top-100", "Joe Hot Ladies Top 100", "jaar", "Joe"),
    ("lage-landen-top-100", "Joe Lage Landen Top 100", "jaar", "Joe"),
    ("joe-leading-ladies-top-100", "Joe Leading Ladies Top 100", "jaar", "Joe"),
    ("movie-top-100", "Joe Movie Top 100", "jaar", "Joe"),
    ("one-hit-wonder-top-150", "Joe One Hit Wonder Top 150", "jaar", "Joe"),
    ("regenboog-top-100", "Joe Regenboog Top 100", "jaar", "Joe"),
    ("rock-n-roll-top-100", "Joe Rock 'n Roll Top 100", "jaar", "Joe"),
    ("we-will-rock-you-top-100", "Joe We Will Rock You Top 100", "jaar", "Joe"),
    ("joe-b-clouseau-top-40", "Joe Clouseau Top 40", "jaar", "Joe"),
    ("joe-loves-paul-mccartney-top-40", "Joe Loves Paul McCartney Top 40", "jaar", "Joe"),
    ("amerikaanse-top-120", "Joe Amerikaanse Top 120", "jaar", "Joe"),
    ("de-heilige-broer-en-zus-top-30", "Joe Heilige Broer en Zus Top 30", "jaar", "Joe"),
    ("berg-top-25", "Joe Berg Top 25", "jaar", "Joe"),
    ("lente-top-100", "Joe Lente Top 100", "jaar", "Joe"),
    ("joe-top-600-jaren-60", "Joe Gold 60s Top 500", "jaar", "Joe Gold"),
    ("joe-gold-70s-top-1000", "Joe Gold 70s Top 1000", "jaar", "Joe Gold"),
    ("joe-gold-iconische-album-500", "Joe Gold Iconische Album 500", "jaar", "Joe Gold"),
    ("willy-1000", "Willy 1000", "jaar", "Willy"),
    ("new-wave-100", "Willy New Wave 100", "jaar", "Willy"),
    ("willy-staalhard-100", "Willy Staalhard 100", "jaar", "Willy"),
    ("90-van-de-jaren-90", "Willy Top 500 van de jaren 90", "jaar", "Willy"),
    ("willy-500-van-deze-eeuw", "Willy 500 van deze eeuw", "jaar", "Willy"),
    ("willy-belrock-100", "Willy Belrock 100", "jaar", "Willy"),
    ("willy-rot-op-69", "Willy Rot Op 69", "jaar", "Willy"),
    ("willy-de-slacker-60", "Willy De Slacker 60", "jaar", "Willy"),
    ("riff-top-100", "Willy Riff Top 100", "jaar", "Willy"),
    ("willy-de-festival-100", "Willy De Festival 100", "jaar", "Willy"),
    ("willy-top-100-van-de-jaren-2000", "Willy Top 100 van de jaren 2000", "jaar", "Willy"),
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
    # alleen echte edities ("2026-50", "2025"), geen andere pagina's zoals "records"
    return {s: sorted(x for x in e if x[:4].isdigit()) for s, e in uit.items()}


_ENTRY = re.compile(r'<li class="entry-row"(.*?)</li>', re.S)


def _span(klasse: str, blok: str) -> str:
    m = re.search(rf'<span class="{klasse}"[^>]*>(.*?)</span>', blok, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def lees_editie(pagina: str) -> list[dict]:
    """De nummers van een editie. vw = vorige plaats (0 = nieuw of terug), regel = id voor spotify_van()."""
    rijen = []
    for blok in _ENTRY.findall(pagina):
        pos, regel = _span("pos", blok), re.search(r'data-more="(\d+)"', blok)
        st = re.search(r'data-status="(up|down|same)"><span aria-hidden="true">[^<\d]*(\d*)', blok)
        vw = ""
        if st and pos.isdigit():
            vw = str(int(pos) + {"up": 1, "down": -1, "same": 0}[st[1]] * int(st[2] or 0))
        rijen.append({"pos": pos, "vw": vw, "artiest": _span("entry-row__artist", blok),
                      "titel": _span("entry-row__title", blok), "regel": regel[1] if regel else ""})
    return [r for r in rijen if r["artiest"] and r["titel"]]


def spotify_van(slug: str, editie: str, regel: str) -> str:
    """De Spotify-link staat niet meer op de pagina zelf, maar in een apart stukje per nummer."""
    m = re.search(r"open\.spotify\.com/track/([A-Za-z0-9]+)", haal(f"{BASIS}/hitlijsten/{slug}/{editie}/regel/{regel}", tries=1) or "")
    return m[1] if m else ""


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


def voeg_toe(d: dict, editie: str, rijen: list[dict]) -> list[tuple[int, str]]:
    """Bewaart een editie. Geeft de nummers terug die nog geen Spotify-link hebben: [(nummer, regel), ...]."""
    idx, ruim = {}, {}
    for i, n in enumerate(d["nummers"]):
        idx[(n[0], n[1])] = i
        ruim.setdefault(sleutels(n[0], n[1])[0], i)   # "Flower in a Hurricane" = "Flower In A Hurricane"
    uit, gebruikt, zonder = [], set(), []
    for k, r in enumerate(rijen):
        i = idx.get((r["artiest"], r["titel"]))
        if i is None:
            sl = sleutels(r["artiest"], r["titel"])[0]
            i = ruim.get(sl)
            if i is None or i in gebruikt:
                i = len(d["nummers"])
                d["nummers"].append([r["artiest"], r["titel"], ""])
                ruim.setdefault(sl, i)
            idx[(r["artiest"], r["titel"])] = i
        gebruikt.add(i)
        if not d["nummers"][i][2] and r["regel"]:
            zonder.append((i, r["regel"]))
        rij = [i, getal(r["vw"]), 0]
        if getal(r["pos"]) != k + 1:
            rij.append(getal(r["pos"]))
        uit.append(rij)
    d["edities"][editie] = uit
    return zonder


def tel_keren(d: dict, edities: set) -> None:
    """Vult bij nieuwe edities in hoe vaak elk nummer toen al in de lijst stond (die editie meegeteld)."""
    keer: dict[int, int] = {}
    for e in sorted(d["edities"]):
        for rij in d["edities"][e]:
            keer[rij[0]] = keer.get(rij[0], 0) + 1
            if e in edities:
                rij[2] = keer[rij[0]]


# ---------- Koppelen aan Gedraaid ----------

def zonder_haakjes(t: str) -> str:
    return re.sub(r"\s*[(\[][^)\]]*[)\]]\s*", " ", t).strip() or t


def sleutels(artiest: str, titel: str) -> list[str]:
    """Hoofdsleutel (zelfde als vrt_playlists.sleutel) en reserve zonder haakjes in de titel."""
    a = vergelijkbaar(hoofdartiest(schone_tekst(artiest)))
    t = zonder_live(schone_tekst(titel))
    return [a + "\t" + vergelijkbaar(t), a + "\t" + vergelijkbaar(zonder_haakjes(t))]


def verwerk() -> None:
    soorten = [*(l for l in EIGEN if pad(l[0]).exists()), *LIJSTEN]
    lijsten = [laad(s, n, so) for s, n, so, _ in soorten]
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
    for li, ((slug, _, _, zender), d) in enumerate(zip(soorten, lijsten)):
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
    links = SPOTIFY_PER_RUN
    nieuw: dict[str, set] = {s: set() for s in lijsten}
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
        if not rijen and pagina and 'class="entry-list__rows"' in pagina and e[:4].isdigit() and int(e[:4]) < jaar:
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
        zonder = voeg_toe(lijsten[s], e, rijen)
        nieuw[s].add(e)
        if soort[s] == "week":
            for i, regel in zonder[:links]:
                time.sleep(args.pauze / 2)
                lijsten[s]["nummers"][i][2] = spotify_van(s, e, regel)
                links -= 1
        gedaan += 1
        if gedaan % 100 == 0:
            for slug, d in lijsten.items():
                bewaar(slug, d)
            print(f"  {gedaan} van {len(te_doen)} edities…", flush=True)
    for slug, d in lijsten.items():
        tel_keren(d, nieuw[slug])
        bewaar(slug, d)
    print(f"Hitlijsten: {gedaan} edities opgehaald, {leeg} leeg, {later} nog niet uitgezonden, {mislukt} mislukt.")
    verwerk()
    return 0 if gedaan or leeg or later or not mislukt else 1


if __name__ == "__main__":
    sys.exit(main())
