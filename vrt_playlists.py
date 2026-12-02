#!/usr/bin/env python3
"""Haalt de playlists van de VRT-radiozenders op via de gids van VRT MAX.

Werking:
  1. Per zender en per dag de programmagids opvragen
     (dezelfde vraag als de pagina vrt.be/vrtmax/tv-gids/radio1/<datum>/).
  2. Per uitgezonden aflevering de playlist opvragen.
  3. Alle nummers bewaren in data/plays.csv.

De VRT toont alleen de laatste 7 dagen, dus dit script moet minstens
om de paar dagen draaien. Nummers die er al in staan, worden niet
dubbel bewaard; dagen die volledig binnen zijn, worden overgeslagen.

Gebruik:  python vrt_playlists.py               (alle actieve zenders)
          python vrt_playlists.py --dagen 3     (alleen de laatste 3 dagen)
"""
import argparse
import base64
import csv
import datetime
import json
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

# Zet "actief" op True voor de zenders die je wilt volgen.
ZENDERS = {
    "radio1":                {"naam": "Radio 1",        "actief": True},
    "studio-brussel":        {"naam": "Studio Brussel", "actief": False},
    "mnm":                   {"naam": "MNM",            "actief": False},
    "radio2-vlaams-brabant": {"naam": "Radio 2",        "actief": False},
    "klara":                 {"naam": "Klara",          "actief": False},
    "tijdloze":              {"naam": "De Tijdloze",    "actief": False},
    "radio-bene":            {"naam": "Radio Bene",     "actief": False},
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
VELDEN = ["zender", "datum", "programma", "tijd", "start", "eind", "artiest", "titel", "aflevering"]
PAUZE = 0.5   # seconden tussen verzoeken
DAGEN_TERUG = 8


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

def laad_plays() -> list[dict]:
    if not PLAYS.exists():
        return []
    with PLAYS.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dagen", type=int, default=DAGEN_TERUG, help="hoeveel dagen terug (VRT toont er 7)")
    args = ap.parse_args()

    vandaag = datetime.datetime.now(TZ).date()
    done = json.loads(DONE.read_text(encoding="utf-8")) if DONE.exists() else {}
    plays = laad_plays()
    bekend = {(p["zender"], p["start"]) for p in plays}
    nieuw_totaal = 0
    fouten = 0

    for zender, z in ZENDERS.items():
        if not z["actief"]:
            continue
        print(f"\n=== {z['naam']} ===")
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
                    artiest = (t.get("description") or "").strip()
                    titel = (t.get("title") or "").strip()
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
    print(f"\nKlaar: {nieuw_totaal} nieuwe nummers, {len(plays)} in totaal.")
    if nieuw_totaal == 0 and fouten:
        print("Geen enkele dag kon opgehaald worden.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
