#!/usr/bin/env python3
"""Maakt elke vrijdagmorgen de Gedraaid Top 100: de nummers met de hoogste score van de voorbije week.

Een week loopt van vrijdag tot en met donderdag. De score is het aantal keer gedraaid, met per zender hetzelfde
gewicht als in de Top 2000 (weeg_zenders): wie zijn nummers vaak herhaalt, telt minder mee. De gewichten worden
gemeten over de WEEG_DAGEN dagen tot het einde van de week, want over één week herhaalt elke zender te weinig.
Gelijke score: vaakst gedraaid eerst, daarna de hoogste plaats van vorige week.

De lijst komt als gewone hitlijst in data/hitlijsten/gedraaid-top-100.json, met alle vorige edities. Een editie heet naar
de week van de vrijdag waarop ze verschijnt ("2026-53"). Ze wordt op die vrijdag zelf nog bijgewerkt als er
nummers bijkomen, daarna ligt ze vast. Ontbrekende edities worden vanzelf aangevuld.

Er is ook een alternatieve lijst met enkel de zenders van ALTERNATIEF (gedraaid-top-100-alternatief.json).

Gebruik:  python top100.py            (ontbrekende edities en die van vandaag)
          python top100.py --opnieuw  (alle edities opnieuw berekenen)
"""
import argparse
import datetime
import json
from collections import Counter, defaultdict

from hitlijsten import EIGEN, bewaar, laad, sleutels, verwerk
from top2000 import ZELFDE, laad_hitlijsten, ruime_sleutel, weeg_zenders
from vrt_playlists import TZ, ZENDERS, laad_plays, sleutel, tel

AANTAL = 100
# De alternatieve versie van Gedraaid: zelfde zenders als ALT_ZENDERS in index.html
ALTERNATIEF = {"radio1", "studio-brussel", "willy", "willy-class-x"}
WEEG_DAGEN = 37     # even lang als de Top 2000 van 2026, waarvoor de grens in weeg_zenders gekozen is
DAG = datetime.timedelta(days=1)


def vrijdagen(eerste: datetime.date, vandaag: datetime.date) -> list[datetime.date]:
    """Alle verschijningsdagen: elke vrijdag waarvan de week ervoor volledig in het archief zit."""
    d = eerste + DAG * ((4 - eerste.weekday()) % 7) + 7 * DAG
    uit = []
    while d <= vandaag:
        uit.append(d)
        d += 7 * DAG
    return uit


def editie_naam(vrijdag: datetime.date) -> str:
    j, w, _ = vrijdag.isocalendar()
    return f"{j}-{w:02d}"


def groepeer(plays: list[dict]) -> dict:
    per = defaultdict(list)
    for p in plays:
        per[p["k"]].append(p)
    return per


def maak(lijst: tuple, zenders: set | None, plays: list[dict], zelfde: dict, ids: dict, vandaag: datetime.date,
         opnieuw: bool) -> bool:
    """Maakt de ontbrekende edities van één lijst, en die van vandaag. zenders: enkel deze tellen (None = alle)."""
    d = laad(*lijst[:3])
    d.setdefault("score", {})      # editie -> per plaats [score, keer gedraaid]
    if opnieuw:
        d.update(nummers=[], edities={}, score={})
    eerste = datetime.date.fromisoformat(min(p["datum"] for p in plays))
    te_doen = [v for v in vrijdagen(eerste, vandaag) if v == vandaag or editie_naam(v) not in d["edities"]]
    if not te_doen:
        print(f"{lijst[1]}: geen nieuwe editie vandaag.")
        return False
    if zenders:
        plays = [p for p in plays if p["zender"] in zenders]
    for p in plays:
        if "k" not in p:
            p["k"] = ruime_sleutel(p["artiest"], p["titel"], zelfde)
    idx = {ruime_sleutel(n[0], n[1], zelfde): i for i, n in enumerate(d["nummers"])}

    for vrijdag in te_doen:
        naam, van, tot = editie_naam(vrijdag), (vrijdag - 7 * DAG).isoformat(), (vrijdag - DAG).isoformat()
        week = groepeer([p for p in plays if van <= p["datum"] <= tot])
        if not week:
            print(f"{lijst[1]} {naam}: geen nummers, overgeslagen")
            continue
        start = max(eerste, vrijdag - WEEG_DAGEN * DAG)
        einde = start + (WEEG_DAGEN - 1) * DAG
        weging = weeg_zenders(groepeer([p for p in plays if start.isoformat() <= p["datum"] <= einde.isoformat()]), 2026)

        vroeger = sorted(e for e in d["edities"] if e < naam)
        vorige = {}
        if vroeger and vroeger[-1] == editie_naam(vrijdag - 7 * DAG):
            vorige = {r[0]: k + 1 for k, r in enumerate(d["edities"][vroeger[-1]])}
        keren = Counter(r[0] for e in vroeger for r in d["edities"][e])
        rang = sorted(((-round(sum(weging.get(p["zender"], 1) for p in pl), 2), -len(pl), vorige.get(idx.get(k), 999), k)
                       for k, pl in week.items()))[:AANTAL]
        d["edities"][naam], d["score"][naam] = [], []
        for p_, n_, _, k in rang:
            # de meest gebruikte schrijfwijze is de naam in de lijst
            per = tel(week[k])
            s = per[Counter(sleutel(p["artiest"], p["titel"]) for p in week[k]).most_common(1)[0][0]]
            if k not in idx:
                idx[k] = len(d["nummers"])
                ks = sleutels(s["artiest"], s["titel"])
                d["nummers"].append([s["artiest"], s["titel"], next((ids[(i, x)] for i, x in enumerate(ks) if (i, x) in ids), "")])
            i = idx[k]
            d["edities"][naam].append([i, vorige.get(i, 0), keren[i] + 1])
            d["score"][naam].append([-p_, -n_])
        print(f"{lijst[1]} {naam} ({van} t/m {tot}): op 1 {' - '.join(d['nummers'][d['edities'][naam][0][0]][:2])}")
    d["score"] = dict(sorted(d["score"].items()))
    bewaar(lijst[0], d)
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--opnieuw", action="store_true", help="alle edities opnieuw berekenen")
    args = ap.parse_args()
    vandaag = datetime.datetime.now(TZ).date()
    plays = [p for p in laad_plays() if ZENDERS.get(p["zender"], {}).get("op_site", True)]
    zelfde = json.loads(ZELFDE.read_text(encoding="utf-8")) if ZELFDE.exists() else {"artiesten": {}, "nummers": {}}
    ids = laad_hitlijsten()[0]
    nieuw = [maak(lijst, zenders, plays, zelfde, ids, vandaag, args.opnieuw)
             for lijst, zenders in zip(EIGEN, (None, ALTERNATIEF))]
    if any(nieuw):
        verwerk()


if __name__ == "__main__":
    main()
