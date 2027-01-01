#!/usr/bin/env python3
"""Haalt de playlists van de VRT-radiozenders op via de gids van VRT MAX, en die van Willy en Joe (zie dpg.py).

Werking:
  1. Per zender en per dag de programmagids opvragen
     (dezelfde vraag als de pagina vrt.be/vrtmax/tv-gids/radio1/<datum>/).
  2. Per uitgezonden aflevering de playlist opvragen.
  3. Alle nummers bewaren in data/plays.csv.
  4. Tellen per nummer: data/songs.csv en data/site.json (voor de website).

De VRT toont alleen de laatste 7 dagen, dus dit script moet minstens
om de paar dagen draaien. Nummers die er al in staan, worden niet
dubbel bewaard; dagen die volledig binnen zijn, worden overgeslagen.

Gebruik:  python vrt_playlists.py               (alle actieve zenders)
          python vrt_playlists.py --dagen 3     (alleen de laatste 3 dagen)
          python vrt_playlists.py --alleen-ophalen   (geen genres en releasejaren opzoeken)
"""
import argparse
import base64
import csv
import datetime
import json
import unicodedata
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

import dpg
from genres import Genres
from jaren import Jaren

# "actief": de zender ophalen en bewaren (in plays.csv en songs.csv).
# "op_site": de zender tonen op de website. Op False: wel bewaard, niet getoond.
ZENDERS = {
    "radio1":                {"naam": "Radio 1",        "actief": True, "op_site": True},
    "studio-brussel":        {"naam": "Studio Brussel", "actief": True, "op_site": True},
    "mnm":                   {"naam": "MNM",            "actief": True, "op_site": True},
    "radio2-vlaams-brabant": {"naam": "Radio 2",        "actief": True, "op_site": True},
    "klara":                 {"naam": "Klara",          "actief": True, "op_site": False},
    "tijdloze":              {"naam": "De Tijdloze",    "actief": True, "op_site": True},
    "radio-bene":            {"naam": "Radio Bene",     "actief": True, "op_site": True},
    # Geen VRT maar DPG Media, zie dpg.py. Nieuwe zenders onderaan: duel.html bewaart het volgnummer van de zender.
    "willy":                 {"naam": "Willy",          "actief": True, "op_site": True, "dpg": ("api.willy.radio", "willy_be")},
    "willy-class-x":         {"naam": "Willy Class X",  "actief": True, "op_site": True, "dpg": ("api.willy.radio", "willy_be_class_x")},
    "joe":                   {"naam": "Joe",            "actief": True, "op_site": True, "dpg": ("api.joe.be", "joe_fm")},
    "joe-top2000":           {"naam": "Joe Top 2000",   "actief": True, "op_site": True, "dpg": ("api.joe.be", "top2000")},
    "joe-80s-90s":           {"naam": "Joe 80s & 90s",  "actief": True, "op_site": True, "dpg": ("api.joe.be", "joe_80s_90s")},
    "joe-easy":              {"naam": "Joe Easy",       "actief": True, "op_site": True, "dpg": ("api.joe.be", "joe_easy")},
    "joe-lage-landen":       {"naam": "Joe Lage Landen","actief": True, "op_site": True, "dpg": ("api.joe.be", "joe_lage_landen")},
    "joe-gold":              {"naam": "Joe Gold",       "actief": True, "op_site": True, "dpg": ("api.joe.be", "joe_gold")},
}

API = "https://www.vrt.be/vrtnu-api/graphql/public/v1"
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/graphql-response+json, application/json",
    "Accept-Language": "nl-BE,nl;q=0.9",
    "Origin": "https://www.vrt.be",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "x-vrt-client-name": "WEB",
    "x-vrt-client-version": "1.5.19",
    "x-vrt-zone": "default",
}
TZ = ZoneInfo("Europe/Brussels")
HIER = Path(__file__).resolve().parent


def lees_query(naam: str) -> str:
    """Zoekt het query-bestand in de map queries/ of in de hoofdmap."""
    for pad in (HIER / "queries" / naam, HIER / naam):
        if pad.exists():
            return pad.read_text(encoding="utf-8")
    raise SystemExit(f"Bestand {naam} niet gevonden. Upload het naar de repo "
                     f"(in de hoofdmap of in de map queries).")


QUERY_GIDS = lees_query("ProgramGuidePage.graphql")
QUERY_COMPONENT = lees_query("component.graphql")

DATA = Path("data")
PLAYS = DATA / "plays.csv"
DONE = DATA / "done.json"
SONGS = DATA / "songs.csv"
SITE = DATA / "site.json"
GENRES = DATA / "genres.json"
JAREN = DATA / "jaren.json"
JAREN_PER_RUN = 1200    # zoveel nummers per run opzoeken bij MusicBrainz (1 per seconde)
GENRES_PER_RUN = 1500   # zoveel nieuwe nummers per run opzoeken bij Deezer (de rest volgt bij de volgende runs)
VELDEN = ["zender", "datum", "programma", "tijd", "start", "eind", "artiest", "titel", "aflevering"]
PAUZE = 0.5   # seconden tussen verzoeken
DAGEN_TERUG = 7   # de VRT toont vandaag + de 7 dagen ervoor


_sessie = requests.Session()
_sessie.headers.update(HEADERS)


def vraag(operation: str, query: str, variables: dict, referer: str, tries: int = 4) -> dict | None:
    """Eén GraphQL-vraag, met een paar nieuwe pogingen bij fouten."""
    body = {"operationName": operation, "variables": variables, "query": query}
    for i in range(tries):
        wacht = 10 * (i + 1)
        try:
            r = _sessie.post(API, json=body, headers={"Referer": "https://www.vrt.be" + referer}, timeout=45)
            if r.status_code == 200:
                data = r.json()
                if data.get("errors") and not data.get("data"):
                    print(f"    VRT meldt een fout: {data['errors'][0].get('message', '?')}")
                    return None
                return data.get("data")
            if r.status_code in (403, 429):
                wacht = 60 * (i + 1)
            print(f"    status {r.status_code}, over {wacht}s opnieuw...")
        except (requests.RequestException, ValueError) as e:
            print(f"    fout: {type(e).__name__}, over {wacht}s opnieuw...")
        time.sleep(wacht)
    return None


def zoek(obj, typename: str):
    """Alle objecten van een bepaald __typename, in volgorde, op elke diepte."""
    if isinstance(obj, dict):
        if obj.get("__typename") == typename:
            yield obj
        for v in obj.values():
            yield from zoek(v, typename)
    elif isinstance(obj, list):
        for v in obj:
            yield from zoek(v, typename)


# ---------- Stap 1: de gids van één dag ----------

def afleveringen(zender: str, datum: str) -> list[dict]:
    page_id = f"/vrtmax/tv-gids/{zender}/{datum}/"
    data = vraag("ProgramGuidePage", QUERY_GIDS, {"pageId": page_id}, page_id)
    page = (data or {}).get("page") or {}
    if not page:
        return []
    uit, gezien = [], set()
    # "previous" = al uitgezonden, "current" = nu bezig; "next" heeft nog geen playlist
    for deel in (page.get("previous"), page.get("current")):
        for tile in zoek(deel, "RadioEpisodeTile"):
            link = ((tile.get("action") or {}).get("link")) or ""
            if link.startswith("/vrtmax/luister/radio/") and link not in gezien:
                gezien.add(link)
                uit.append({"programma": tile.get("title") or "", "link": link})
    return uit


# ---------- Stap 2: de playlist van één aflevering ----------

def playlist_id(link: str) -> str:
    """Bouwt het interne nummer van de playlist zoals VRT MAX het doet."""
    pad = link.replace("/vrtmax", "", 1)
    return "$" + base64.b64encode(f"o%10|playlist|t%RadioEpisodePage%{pad}%".encode()).decode()


def nummers(link: str) -> list[dict]:
    data = vraag("component", QUERY_COMPONENT,
                 {"componentId": playlist_id(link), "lazyItemCount": 100}, link + "?tab=playlist")
    tiles = list(zoek(data, "SongTile"))
    # Lange programma's: volgende pagina's ophalen
    for _ in range(20):
        lijst = next((l for l in zoek(data, "PaginatedTileList") if l.get("tileContentType") == "song"), None)
        info = ((lijst or {}).get("paginatedItems") or {}).get("pageInfo") or {}
        if not info.get("hasNextPage") or not lijst.get("listId"):
            break
        time.sleep(PAUZE)
        data = vraag("component", QUERY_COMPONENT,
                     {"componentId": lijst["listId"], "lazyItemCount": 100, "after": info["endCursor"]},
                     link + "?tab=playlist")
        meer = list(zoek(data, "SongTile"))
        if not meer:
            break
        tiles += meer
    return tiles


# ---------- Opslaan ----------

# Labels die de VRT soms aan een artiest of titel toevoegt, maar die niet bij het nummer horen.
# Ze vallen weg als ze vooraan staan ("Big Hit - Go Easy", "Hottip Groep A"), tussen haakjes staan
# ("Titel (Hottip)"), of achteraan na een scheidingsteken ("Titel - Tip van de week").
# Voeg hier gerust labels toe; gebruik volledige termen, geen losse woorden als "tip" of "week".
LABELS = [
    "voxtip", "hottip", "hot tip", "big hit", "tip van de week", "plaat van de week", "hit van de week",
    "album van de week", "cd van de week", "ontdekking van de week",
]
_LABEL = "|".join(re.escape(l).replace(r"\ ", r"\s+") for l in sorted(LABELS, key=len, reverse=True))
_LABEL_HAAKJES = re.compile(rf"\s*[(\[]\s*(?:{_LABEL})\s*[)\]]\s*", re.I)
# Vooraan: met een scheidingsteken ("Big Hit - Go Easy"); deze merknamen ook zonder ("Hottip Groep A")
ZONDER_SCHEIDINGSTEKEN = ["voxtip", "hottip"]
_LABEL_VOOR = re.compile(rf"^\s*(?:(?:{_LABEL})\s*[:\-–|]\s*|(?:{'|'.join(ZONDER_SCHEIDINGSTEKEN)})\b\s*[:\-–|]?\s*)", re.I)
_LABEL_ACHTER = re.compile(rf"\s*[:\-–|]\s*\b(?:{_LABEL})\s*$", re.I)


def schone_tekst(tekst: str) -> str:
    """Haalt labels als "(voxtip)" of "Hottip" uit een artiest of titel."""
    t = _LABEL_HAAKJES.sub(" ", tekst or "")
    for _ in range(2):
        t = _LABEL_VOOR.sub("", t)
        t = _LABEL_ACHTER.sub("", t)
    return re.sub(r"\s+", " ", t).strip(" -–|:")


schone_titel = schone_tekst   # oude naam


def laad_plays() -> list[dict]:
    if not PLAYS.exists():
        return []
    with PLAYS.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:   # ook oudere rijen opschonen
        r["artiest"] = schone_tekst(r["artiest"])
        r["titel"] = schone_tekst(r["titel"])
    return rows


def bewaar_plays(rows: list[dict]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r["start"], r["zender"]))
    with PLAYS.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=VELDEN)
        w.writeheader()
        w.writerows(rows)


def lokaal(iso: str, fmt: str) -> str:
    try:
        return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ).strftime(fmt)
    except ValueError:
        return ""


# ---------- Verwerking: tellen per nummer ----------

def vergelijkbaar(x: str) -> str:
    """Tekst om nummers te vergelijken: zonder hoofdletters, accenten en leestekens.
    "Hoe Is Het Zover Kunnen Komen?" en "hoe is het zover kunnen komen" worden gelijk."""
    x = unicodedata.normalize("NFKD", x or "")
    x = "".join(c for c in x if not unicodedata.combining(c)).casefold()
    x = re.sub(r"['’‘`´]", "", x)            # don't = dont
    x = re.sub(r"[^\w\s]|_", " ", x)         # overige leestekens worden een spatie
    return re.sub(r"\s+", " ", x).strip()


_GAST = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|with)\s+.*$", re.I)


# Meerdere artiesten: "Fontaines D.c. & Rosalía", "Anyma x Ellie Goulding", "Olivia Rodrigo, Chappell Roan"
_SAMEN = re.compile(r"(?:\s*,\s*|\s+(?:&|\+|x|and|en|vs\.?|met)\s+).*$", re.I)


def hoofdartiest(artiest: str) -> str:
    """Alleen de eerste artiest, om nummers te vergelijken:
    "Justice Feat. Tame Impala & Sza" -> "Justice", "Fontaines D.c. & Rosalía" -> "Fontaines D.c.".
    Ook duo's en groepen worden zo ingekort ("Simon & Garfunkel" -> "Simon"), maar omdat de titel
    ook moet overeenkomen, valt een nummer daardoor alleen samen met hetzelfde nummer."""
    a = _GAST.sub("", artiest or "").strip()
    return _SAMEN.sub("", a).strip() or a


# Live-versies tellen mee met het gewone nummer: "I Found You (live)",
# "Pas Als Het Over Is (live Bij De Mnm Ochtendshow Op 30/11/2026)", "Messy - Live"
_LIVE = re.compile(r"\s*(?:[(\[]\s*live\b[^)\]]*[)\]]|\s-\s*live\b.*)\s*$", re.I)


def zonder_live(titel: str) -> str:
    return _LIVE.sub("", titel or "").strip() or (titel or "")


def sleutel(artiest: str, titel: str) -> str:
    """Zelfde nummer herkennen, ook als hoofdletters, accenten, leestekens, labels,
    de vermelde gastartiesten of "(live)" verschillen."""
    return vergelijkbaar(hoofdartiest(schone_tekst(artiest))) + "\t" + vergelijkbaar(zonder_live(schone_tekst(titel)))


def tel(plays: list[dict]) -> dict:
    """Per nummer: hoe vaak, eerste en laatste keer, op welke zenders (plays op tijd gesorteerd)."""
    songs: dict = {}
    for p in plays:
        k = sleutel(p["artiest"], p["titel"])
        s = songs.setdefault(k, {"artiest": p["artiest"], "titel": p["titel"], "keer": 0,
                                 "eerste": p["start"], "laatste": p["start"], "zenders": set()})
        # laatst gebruikte schrijfwijze, maar de gewone versie gaat voor op een live-versie
        if zonder_live(p["titel"]) == p["titel"] or zonder_live(s["titel"]) != s["titel"]:
            s["artiest"], s["titel"] = p["artiest"], p["titel"]
        s["keer"] += 1
        s["laatste"] = p["start"]
        s["zenders"].add(p["zender"])
    return songs


def verwerk(plays: list[dict]) -> None:
    """Maakt songs.csv (telling per nummer, alle zenders) en site.json (voor de website)."""
    plays = sorted(plays, key=lambda r: r["start"])
    songs = tel(plays)

    DATA.mkdir(parents=True, exist_ok=True)
    with SONGS.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["keer", "artiest", "titel", "eerste", "laatste", "zenders"])
        # meest gedraaid eerst; bij gelijke telling wint het laatst gedraaide nummer
        for s in sorted(songs.values(), key=lambda s: (s["keer"], s["laatste"]), reverse=True):
            w.writerow([s["keer"], s["artiest"], s["titel"], lokaal(s["eerste"], "%Y-%m-%d %H:%M"),
                        lokaal(s["laatste"], "%Y-%m-%d %H:%M"), ",".join(sorted(s["zenders"]))])

    # Compact formaat voor de website: kolommen met indexen i.p.v. herhaalde tekst.
    # Zenders met "op_site": False blijven bewaard, maar komen niet op de website.
    plays = [p for p in plays if ZENDERS.get(p["zender"], {}).get("op_site", True)]
    songs = tel(plays)
    song_idx = {k: i for i, k in enumerate(songs)}
    zenders = sorted({p["zender"] for p in plays})
    programmas = sorted({p["programma"] for p in plays})
    z_idx = {z: i for i, z in enumerate(zenders)}
    p_idx = {q: i for i, q in enumerate(programmas)}
    kol = {"s": [], "t": [], "z": [], "p": []}
    for p in plays:
        try:
            t = int(datetime.datetime.fromisoformat(p["start"].replace("Z", "+00:00")).timestamp() // 60)
        except ValueError:
            continue
        kol["s"].append(song_idx[sleutel(p["artiest"], p["titel"])])
        kol["t"].append(t)
        kol["z"].append(z_idx[p["zender"]])
        kol["p"].append(p_idx[p["programma"]])
    # genres (uit data/genres.json): per nummer een lijst indexen in "genres"
    g = Genres(GENRES)
    genre_namen: list = []
    def g_idx(naam):
        if naam not in genre_namen:
            genre_namen.append(naam)
        return genre_namen.index(naam)
    # releasejaar (uit data/jaren.json): 4de veld, na de genres
    jr = Jaren(JAREN)
    songs_uit = []
    for s in songs.values():
        gl = [g_idx(n) for n in g.voor(s["artiest"], s["titel"], "nummer")]
        jaar = jr.voor(hoofdartiest(s["artiest"]), zonder_live(s["titel"]))
        songs_uit.append([s["artiest"], s["titel"], gl, jaar] if jaar else [s["artiest"], s["titel"], gl] if gl else [s["artiest"], s["titel"]])
    site = {
        "generated": datetime.datetime.now(TZ).isoformat(timespec="minutes"),
        "songs": songs_uit,
        "genres": genre_namen,
        "zenders": [[z, ZENDERS.get(z, {}).get("naam", z)] for z in zenders],
        "programmas": programmas,
        "plays": kol,   # per keer gedraaid: nummer, tijd (minuten sinds 1970, UTC), zender, programma
    }
    SITE.write_text(json.dumps(site, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Verwerkt: {len(songs)} verschillende nummers, {len(kol['s'])} keer gedraaid.")


def vul_genres(plays: list[dict], max_nieuw: int = GENRES_PER_RUN) -> None:
    """Genres opzoeken voor de nummers op de website, de recentst gedraaide eerst."""
    zichtbaar = [p for p in plays if ZENDERS.get(p["zender"], {}).get("op_site", True)]
    zichtbaar.sort(key=lambda p: p["start"], reverse=True)
    try:
        Genres(GENRES).vul([(p["artiest"], p["titel"], "nummer") for p in zichtbaar], max_nieuw=max_nieuw)
    except Exception as e:   # genres zijn extra: een probleem bij Deezer mag de rest niet tegenhouden
        print(f"Genres ophalen lukte niet ({type(e).__name__}); volgende keer opnieuw.")


def vul_jaren(plays: list[dict], max_nieuw: int = JAREN_PER_RUN) -> None:
    """Releasejaren opzoeken voor de nummers op de website, de recentst gedraaide eerst."""
    zichtbaar = [p for p in plays if ZENDERS.get(p["zender"], {}).get("op_site", True)]
    zichtbaar.sort(key=lambda p: p["start"], reverse=True)
    try:
        Jaren(JAREN).vul([(hoofdartiest(p["artiest"]), zonder_live(p["titel"])) for p in zichtbaar], max_nieuw=max_nieuw)
    except Exception as e:   # jaren zijn extra: een probleem bij MusicBrainz mag de rest niet tegenhouden
        print(f"Releasejaren ophalen lukte niet ({type(e).__name__}); volgende keer opnieuw.")


def haal_dpg(zender: str, plays: list[dict]) -> int:
    """Nieuwe nummers van een DPG-zender toevoegen aan plays; geeft het aantal terug. De eerste keer: alles vanaf het begin."""
    eigen = [p["start"] for p in plays if p["zender"] == zender]
    vanaf = dpg.moment(max(eigen)) - datetime.timedelta(days=1) if eigen else dpg.BEGIN
    bekend, schrijf, nieuw = set(eigen), dpg.Schrijfwijze(plays, vergelijkbaar, sleutel, {z for z, i in ZENDERS.items() if "dpg" in i}), 0
    for d, t in dpg.haal(*ZENDERS[zender]["dpg"], vanaf):
        artiest, titel = schrijf.nummer(schone_tekst((t.get("artist") or {}).get("name") or ""), schone_titel(t.get("title") or ""))
        start = dpg.iso(d)
        if not artiest or not titel or start in bekend:
            continue
        bekend.add(start)
        duur = t.get("duration")
        eind = dpg.iso(d + datetime.timedelta(seconds=duur)) if isinstance(duur, (int, float)) and duur > 0 else ""
        plays.append({
            "zender": zender, "datum": lokaal(start, "%Y-%m-%d"), "programma": ZENDERS[zender]["naam"],
            "tijd": lokaal(start, "%H:%M"), "start": start, "eind": eind,
            "artiest": artiest, "titel": titel, "aflevering": "",
        })
        nieuw += 1
    print(f"  vanaf {vanaf.astimezone(TZ):%Y-%m-%d %H:%M}: {nieuw} nieuwe nummers")
    return nieuw


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dagen", type=int, default=DAGEN_TERUG, help="hoeveel dagen terug (VRT toont er 7)")
    ap.add_argument("--alleen-verwerken", action="store_true", help="niets ophalen, enkel songs.csv en site.json maken")
    ap.add_argument("--alleen-ophalen", action="store_true", help="playlists ophalen en verwerken, zonder genres en releasejaren op te zoeken")
    ap.add_argument("--genres", type=int, nargs="?", const=GENRES_PER_RUN, metavar="N",
                    help=f"alleen genres opzoeken (N titels, 0 = alles, standaard {GENRES_PER_RUN}) en verwerken")
    ap.add_argument("--jaren", type=int, nargs="?", const=JAREN_PER_RUN, metavar="N",
                    help=f"alleen releasejaren opzoeken (N nummers, 0 = alles, standaard {JAREN_PER_RUN}) en verwerken")
    args = ap.parse_args()
    if args.alleen_verwerken:
        verwerk(laad_plays())
        return 0
    if args.genres is not None:
        plays = laad_plays()
        vul_genres(plays, args.genres)
        verwerk(plays)
        return 0
    if args.jaren is not None:
        plays = laad_plays()
        vul_jaren(plays, args.jaren)
        verwerk(plays)
        return 0

    vandaag = datetime.datetime.now(TZ).date()
    done = json.loads(DONE.read_text(encoding="utf-8")) if DONE.exists() else {}
    plays = laad_plays()
    bekend = {(p["zender"], p["start"]) for p in plays}
    nieuw_totaal = 0
    fouten = 0
    gelukt = 0

    for zender, z in ZENDERS.items():
        if not z["actief"]:
            continue
        print(f"\n=== {z['naam']} ===")
        if "dpg" in z:
            try:
                nieuw_totaal += haal_dpg(zender, plays)
                gelukt += 1
                # alles tot nu is binnen: de voorbije dagen zijn volledig
                done[zender] = [(vandaag - datetime.timedelta(days=i)).isoformat() for i in range(args.dagen + 7, 0, -1)]
            except Exception as e:   # een probleem bij DPG mag de VRT-zenders niet tegenhouden
                print(f"  mislukt, volgende run opnieuw: {e}")
                fouten += 1
            continue
        klaar = set(done.get(zender, []))
        for terug in range(args.dagen, -1, -1):
            datum = (vandaag - datetime.timedelta(days=terug)).isoformat()
            if datum in klaar:
                continue
            time.sleep(PAUZE)
            afl = afleveringen(zender, datum)
            if not afl:
                print(f"  {datum}: geen programma's gevonden")
                fouten += 1
                continue
            nieuw = 0
            for a in afl:
                time.sleep(PAUZE)
                for t in nummers(a["link"]):
                    artiest = schone_tekst(t.get("description") or "")
                    titel = schone_titel(t.get("title") or "")
                    start = t.get("startDate") or ""
                    if not artiest or not titel or not start:
                        continue  # nieuws, jingles, ...
                    if (zender, start) in bekend:
                        continue
                    bekend.add((zender, start))
                    plays.append({
                        "zender": zender, "datum": lokaal(start, "%Y-%m-%d") or datum,
                        "programma": a["programma"], "tijd": lokaal(start, "%H:%M"), "start": start, "eind": t.get("endDate") or "",
                        "artiest": artiest, "titel": titel, "aflevering": a["link"],
                    })
                    nieuw += 1
            print(f"  {datum}: {len(afl)} programma's, {nieuw} nieuwe nummers")
            gelukt += 1
            nieuw_totaal += nieuw
            # Dagen van eergisteren en vroeger zijn volledig: niet opnieuw ophalen
            if datum <= (vandaag - datetime.timedelta(days=2)).isoformat():
                klaar.add(datum)
            bewaar_plays(plays)  # tussentijds opslaan
        # alleen recente "klaar"-datums onthouden
        grens = (vandaag - datetime.timedelta(days=args.dagen + 7)).isoformat()
        done[zender] = sorted(d for d in klaar if d >= grens)

    DATA.mkdir(parents=True, exist_ok=True)
    bewaar_plays(plays)
    DONE.write_text(json.dumps(done, indent=1), encoding="utf-8")
    if not args.alleen_ophalen:
        vul_genres(plays)
        vul_jaren(plays)
    verwerk(plays)
    print(f"\nKlaar: {nieuw_totaal} nieuwe nummers, {len(plays)} in totaal.")
    if fouten and not gelukt:
        print("Geen enkele dag kon opgehaald worden.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
