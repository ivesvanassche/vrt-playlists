#!/usr/bin/env python3
"""Maakt je eigen Top 2000 uit de nummers in data/plays.csv, voor top2000.html.

Volgorde: 1. hoogste score, 2. oudste releasejaar (onbekend jaar komt na de gekende jaren),
          3. vroegste eerste keer gedraaid.
De score is het aantal keer gedraaid, maar op een zender die zijn nummers vaak herhaalt telt een keer minder
mee (zie weeg_zenders): anders bepalen een paar zenders met een korte speellijst de hele lijst.

De lijst wordt bij elke run opnieuw berekend tot en met de plays van TOT. Na middernacht wordt ze één
keer definitief bewaard, zodra de laatste playlists van het jaar binnen zijn: van elke zender is er al
een nummer van na middernacht, of 31 december staat voor elke zender als volledig opgehaald in done.json.
Daarna wordt ze nooit meer aangepast, zodat het aftellen niet verschuift.

Er zijn twee lijsten: die van alle zenders, en een alternatieve met enkel de zenders van ALTERNATIEF.

Gebruik:  python top2000.py                                 (bijwerken, of definitief maken als het zover is)
          python top2000.py --opnieuw --lijst alternatief   (een definitieve lijst opnieuw berekenen)
"""
import argparse
import datetime
import json
import os
import re
import statistics
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from genres import Genres
from hitlijsten import EIGEN, LIJSTEN as ALLE_HITLIJSTEN, sleutels
from jaren import Jaren
from vrt_playlists import (_GAST, DONE, GENRES, JAREN, TZ, ZENDERS, hoofdartiest, laad_plays, sleutel, tel,
                           vergelijkbaar, zonder_live)

JAAR = 2026
AANTAL = 2000
TOT = datetime.date(JAAR, 12, 31)   # laatste dag die meetelt
HEROPEND = False                    # True: de lijst blijft voorlopig en wordt bij elke run herberekend, ook al was ze
                                    # definitief. Op False wordt ze vastgelegd zodra alles binnen is.
KERST_MEETELLEN = True              # False: kerstnummers vallen uit de lijst
MAX_WEETJES = 6
HERHALING = 5   # editie 2026: zoveel keer mag een zender zijn nummers gemiddeld draaien voor ze minder gaan tellen
MAATSTAF = "mnm"   # vanaf editie 2027 is de grens hoe vaak deze zender zijn nummers herhaalt: dat groeit mee met de periode

# De alternatieve versie van Gedraaid, ook voor top100.py. Zelfde zenders als ALT_ZENDERS in index.html.
ALTERNATIEF = ("radio1", "studio-brussel", "tijdloze", "willy", "willy-class-x")
ALT_HITLIJSTEN = ("Radio 1", "Studio Brussel", "Willy")   # enkel hun hitlijsten komen dan in de weetjes
# naam -> (bestand, zenders; None = alle)
LIJSTEN = {"alle": (Path(f"data/top2000-{JAAR}.json"), None),
           "alternatief": (Path(f"data/top2000-{JAAR}-alternatief.json"), ALTERNATIEF)}
HITLIJSTEN = Path("data/hitlijsten")
ZELFDE = Path("data/top2000-zelfde.json")
CORRECTIES = Path("data/top2000-jaren.json")   # {"artiest\ttitel" (ruime sleutel): jaar}, gaat voor op MusicBrainz
HARTJES = Path("mijn/playlist.json")

KERST = re.compile(r"christmas|x-?mas|kerst|santa\b|jingle|let it snow|sleigh|mistletoe|navidad|winter wonderland"
                   r"|white christmas|december will be magic|stille nacht|silent night|little drummer boy|mr\.? snow$"
                   r"|^snowman$|vrolijk kerst|rudolph|happy new year", re.I)
# Jaarlijsten voor de weetjes, de bekendste eerst
JAARLIJSTEN = ["vrt-radio-2top-2000", "de-tijdloze-100", "mnm1000", "radio-bene-evergreen1000", "belpop-100",
               "de-lage-landenlijst", "vrt-radio-1-vox-100", "classics-100-1000", "de-zwaarste-lijst",
               "studio-brussel-de-eindafrekening"]
WEEKLIJSTEN = ["vrt-radio-2-top-30", "studio-brussel-de-afrekening", "mnm50"]
MAANDEN = "januari februari maart april mei juni juli augustus september oktober november december".split()
DAGEN = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split()


# Zelfde nummer, maar door de zenders zo anders geschreven dat de gewone regels het niet herkennen.
# Zie data/top2000-zelfde.json: {"artiesten": {variant: naam}, "nummers": {ruime sleutel: ruime sleutel}}
_HAAKJES = re.compile(r"\s*[(\[](?![^)\]]*(?:mix|edit|versi))[^)\]]*[)\]]\s*", re.I)


def ruime_sleutel(a: str, t: str, zelfde: dict) -> str:
    """Zoals sleutel(), maar ook zonder "The" vooraan, zonder tekst tussen haakjes (behalve remixes)
    en zonder spaties ("R.e.m." = "Rem", "Pokerface" = "Poker Face")."""
    art, tit = sleutel(a, t).split("\t")
    kaal = vergelijkbaar(_HAAKJES.sub(" ", zonder_live(t))) or tit
    art = re.sub(r"^the ", "", art).replace(" ", "").replace("ø", "o")
    k = zelfde["artiesten"].get(art, art) + "\t" + kaal.replace(" ", "")
    return zelfde["nummers"].get(k, k)


def dag_tekst(d: datetime.date) -> str:
    return f"{DAGEN[d.weekday()]} {d.day} {MAANDEN[d.month - 1]}"


def duur_tekst(sec: float) -> str:
    u, m = divmod(round(sec / 60), 60)
    return f"{u} uur" + (f" en {m} min" if m else "") if u else f"{m} min"


def moment(iso: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ)


def laad_hitlijsten():
    """Per nummer: Spotify-id en alle noteringen {lijst: [(editie, plaats)]}."""
    ids, plaatsen, namen = {}, defaultdict(dict), {}
    for f in sorted(HITLIJSTEN.glob("*.json")):
        if f.stem in {l[0] for l in EIGEN}:   # onze eigen top 100 zegt niets over het verleden van een nummer
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        namen[f.stem] = d["naam"]
        sl = [sleutels(n[0], n[1]) for n in d["nummers"]]
        for n, ks in zip(d["nummers"], sl):
            if len(n) > 2 and n[2]:
                for i, k in enumerate(dict.fromkeys(ks)):
                    ids.setdefault((i, k), n[2])
        for editie, rijen in d["edities"].items():
            if editie in d.get("lopend", []):
                continue
            for r, rij in enumerate(rijen):
                plaats = rij[3] if len(rij) > 3 else r + 1
                if not plaats:
                    continue
                lijst = plaatsen[sl[rij[0]][0]].setdefault(f.stem, {})
                lijst[editie] = min(plaats, lijst.get(editie, 9999))
    return ids, plaatsen, namen


def gezamenlijk(per: dict) -> set:
    """Uren waarin twee zenders hetzelfde programma uitzonden (minstens 3 nummers gelijktijdig):
    daar is "tegelijk gedraaid" geen toeval en dus geen weetje."""
    tel_uren = Counter()
    for pl in per.values():
        for a, b in zip(pl, pl[1:]):
            if a["zender"] != b["zender"] and (b["t"] - a["t"]).total_seconds() < 90:
                tel_uren[(b["t"].strftime("%F %H"), frozenset((a["zender"], b["zender"])))] += 1
    return {k for k, n in tel_uren.items() if n >= 3}


def jaar_van(jr: Jaren, a: str, t: str, ed: dict) -> int:
    """Releasejaar volgens MusicBrainz, maar nooit later dan de eerste notering in een hitlijst.
    Onbekend: het jaar waarin het in een weeklijst binnenkwam."""
    j = jr.voor(hoofdartiest(a), zonder_live(t)) or 0
    eerste = min((int(e[:4]) for lijst in ed.values() for e in lijst), default=0)
    week = min((int(e[:4]) for slug in WEEKLIJSTEN for e in ed.get(slug, {})), default=0)
    if j:
        return min(j, eerste) if eerste else j
    return week


def weetjes(s: dict, ctx: dict) -> list[str]:
    """Weetjes uit de gegevens zelf. (gewicht, tekst): de opvallendste eerst."""
    w, pl, n = [], s["plays"], s["n"]
    # --- hitlijsten ---
    ed = {k: v for k, v in s["ed"].items() if k in ctx["hitlijsten"]}
    alt = ctx["alternatief"]
    jaar_w = []
    for slug in JAARLIJSTEN:
        if slug in ed:
            laatste = max(ed[slug])
            beste_ed = min(ed[slug], key=lambda e: (ed[slug][e], e))
            tekst = f"{ctx['namen'][slug]}: plaats {ed[slug][laatste]} in {laatste}"
            if ed[slug][beste_ed] < ed[slug][laatste]:
                tekst += f", met plaats {ed[slug][beste_ed]} in {beste_ed} als beste notering"
            jaar_w.append((9 if ed[slug][beste_ed] <= 100 else 6.5, tekst + "."))
    w += sorted(jaar_w, key=lambda x: -x[0])[:2]
    week_w = []
    for slug in WEEKLIJSTEN:
        if slug in ed:
            hoog, weken = min(ed[slug].values()), len(ed[slug])
            keer = f"{weken} {'week' if weken == 1 else 'weken'}"
            week_w.append((9.5 if hoog == 1 else 7 if hoog <= 10 else 5,
                           f"Stond {keer} in {ctx['namen'][slug]}, met plaats {hoog} als hoogste notering "
                           f"(voor het eerst in {min(ed[slug])[:4]})."))
    w += sorted(week_w, key=lambda x: -x[0])[:1]
    # --- op de radio ---
    per_dag = Counter(p["t"].date() for p in pl)
    piek, piek_n = max(per_dag.items(), key=lambda x: (x[1], x[0]))
    if piek_n >= 3:
        w.append((5 + piek_n / 2, f"Topdag: {dag_tekst(piek)}, toen klonk het {piek_n} keer."))
    if len(s["z"]) == 1 and n >= 6:
        w.append((6, f"Alleen op {s['z'].most_common(1)[0][0]} te horen, {'niet op de andere zenders van deze lijst' if alt else 'op geen enkele andere zender'}."))
    elif len(s["z"]) == ctx["aantal_zenders"]:
        w.append((8, f"Een echte allemansvriend: alle {ctx['aantal_zenders']} zenders{' van deze lijst' if alt else ''} draaiden het."))
    prog, pn = Counter(p["programma"] for p in pl).most_common(1)[0]
    if pn >= 3 and pn / n >= .3 and prog not in ctx["zendernamen"]:
        w.append((5.5, f"{pn} van de {n} keer in het programma \"{prog}\"."))
    nacht = sum(p["t"].hour < 6 for p in pl)
    ochtend = sum(6 <= p["t"].hour < 10 for p in pl)
    if nacht / n >= .5:
        w.append((7, f"Een nachtuil: {nacht} van de {n} keer tussen middernacht en 6 uur."))
    if ochtend / n >= .5:
        w.append((6, f"Een ochtendnummer: {ochtend} van de {n} keer tussen 6 en 10 uur."))
    weekend = sum(p["t"].weekday() >= 5 for p in pl)
    if weekend / n >= .65:
        w.append((6, f"Vooral een weekendplaat: {weekend} van de {n} keer op zaterdag of zondag."))
    samen = [(b["t"] - a["t"], a, b) for a, b in zip(pl, pl[1:])
             if a["zender"] != b["zender"] and (b["t"].strftime("%F %H"), frozenset((a["zender"], b["zender"]))) not in ctx["samen_uit"]]
    if samen:
        d, a, b = min(samen, key=lambda x: x[0])
        m = round(d.total_seconds() / 60)
        za, zb = (ZENDERS[x["zender"]]["naam"] for x in (a, b))
        if d.total_seconds() < s["l"]:
            w.append((9, f"Op {dag_tekst(b['t'].date())} rond {b['t']:%H:%M} speelden {za} en {zb} het tegelijk."))
        elif m <= 15:
            w.append((7, f"Zappen helpt niet: op {dag_tekst(b['t'].date())} begon {zb} er {m} min na {za} aan."))
    if len(pl) > 1:
        d, a, b = max(((b["t"] - a["t"], a, b) for a, b in zip(pl, pl[1:])), key=lambda x: x[0])
        if d.days >= 12:
            w.append((4.5, f"Bleef {d.days} dagen stil{' op deze zenders' if alt else ''}, van {a['t'].day}/{a['t'].month} tot {b['t'].day}/{b['t'].month}."))
    eerste = pl[0]
    w.append((2, f"Eerste keer {'op deze zenders' if alt else 'in Gedraaid'}: {dag_tekst(eerste['t'].date())} om {eerste['t']:%H:%M} op "
                 f"{ZENDERS[eerste['zender']]['naam']}."))
    if n >= 20:
        w.append((5, f"Samen goed voor zo'n {duur_tekst(n * s['l'])} zendtijd."))
    # --- plaats in deze lijst ---
    if s["j"]:
        zelfde = ctx["jaren"][s["j"]]
        if zelfde == 1:
            w.append((8, f"Het enige nummer uit {s['j']} in deze lijst."))
        elif s["j"] < JAAR - 1:
            w.append((3.5, f"Uitgebracht in {s['j']}, net als {zelfde - 1} {'ander nummer' if zelfde == 2 else 'andere nummers'} in deze lijst."))
        if s["j"] <= 1965:
            w.append((7.5, f"Al {JAAR - s['j']} jaar oud en nog altijd op de radio."))
    art = ctx["artiesten"][s["ak"]]
    if len(art) > 1:
        i = len(art) - art.index(s["nr"])   # 1 = eerste die je hoort (laagst genoteerd)
        rest = len(art) - i
        w.append((6 if len(art) >= 4 else 4,
                  f"{s['hoofd']} staat {len(art)} keer in de lijst; dit is nummer {i} dat je hoort"
                  + (f", er {'komt' if rest == 1 else 'komen'} er nog {rest}." if rest else " en meteen de hoogste.")))
    titel = ctx["titels"][vergelijkbaar(zonder_live(s["t"]))]
    if len(titel) > 1:
        w.append((8.5, f"Er staan {len(titel)} verschillende nummers met de titel \"{zonder_live(s['t'])}\" in deze lijst."))
    if s["nr"] in ctx["langste"]:
        w.append((7, "Neem je tijd: dit is een van de tien langste nummers in de lijst."))
    if s["nr"] == ctx["oudste"]:
        w.append((10, "Dit is het oudste nummer van de hele lijst."))
    gelijk = ctx["standen"][s["p"]]
    if gelijk > 1:
        score = f"{s['p']:g}".replace(".", ",")
        w.append((1, f"{gelijk} nummers hebben precies dezelfde score ({score}); het releasejaar bepaalde de volgorde."))
    w.sort(key=lambda x: -x[0])
    return [t for _, t in w[:MAX_WEETJES]]


def weeg_zenders(per: dict, jaar: int = JAAR) -> dict:
    """Per zender hoeveel één keer gedraaid telt: 1, of minder als ze elk nummer gemiddeld vaker draait dan de grens.
    De grens is HERHALING voor 2026, en vanaf 2027 het gemiddelde van MAATSTAF (over een heel jaar draait elke
    zender zijn nummers vaker dan 5 keer). Voorbeeld: 30 keer per nummer bij een grens van 5 = 5/30 = 0,17."""
    keer, nummers = Counter(), Counter()
    for pl in per.values():
        z = Counter(p["zender"] for p in pl)
        keer.update(z)
        nummers.update(z.keys())
    grens = keer[MAATSTAF] / nummers[MAATSTAF] if jaar >= 2027 and nummers[MAATSTAF] else HERHALING
    return {z: round(min(1, grens * nummers[z] / keer[z]), 2) for z in keer}


def jaar_binnen(plays: list[dict], telt: dict) -> bool:
    """Zijn de laatste playlists tot en met TOT van elke zender die meetelt binnen?"""
    verder = {p["zender"] for p in plays if p["datum"] > TOT.isoformat()}
    done = json.loads(DONE.read_text(encoding="utf-8")) if DONE.exists() else {}
    return all(z in verder or TOT.isoformat() in done.get(z, []) for z, i in telt.items() if i["actief"])


def maak(keuze: tuple | None = None) -> dict:
    """De Top 2000 van alle zenders op de site, of enkel van de zenders in keuze."""
    telt = {z: i for z, i in ZENDERS.items() if (z in keuze if keuze else i["op_site"])}
    alle_plays = [p for p in laad_plays() if ZENDERS.get(p["zender"], {}).get("op_site", True) or p["zender"] in telt]
    plays = [p for p in alle_plays if p["zender"] in telt]
    binnen = jaar_binnen(plays, telt)
    plays = [p for p in plays if p["datum"] <= TOT.isoformat()]
    plays.sort(key=lambda p: p["start"])
    for p in plays:
        p["t"] = moment(p["start"])
    zelfde = json.loads(ZELFDE.read_text(encoding="utf-8")) if ZELFDE.exists() else {"artiesten": {}, "nummers": {}}
    per, varianten = defaultdict(list), defaultdict(Counter)
    for p in plays:
        k = ruime_sleutel(p["artiest"], p["titel"], zelfde)
        per[k].append(p)
        varianten[k][sleutel(p["artiest"], p["titel"])] += 1
    weging = weeg_zenders(per)
    if keuze:   # zelfde gewichten als in de gewone lijst: MAATSTAF zit misschien niet bij de gekozen zenders
        per_alle = defaultdict(list)
        for p in alle_plays:
            if p["datum"] <= TOT.isoformat():
                per_alle[ruime_sleutel(p["artiest"], p["titel"], zelfde)].append(p)
        weging = weeg_zenders(per_alle)
    info = tel(plays)
    jr, gr = Jaren(JAREN), Genres(GENRES)
    hartjes = json.loads(HARTJES.read_text(encoding="utf-8")).get("pl", {}) if HARTJES.exists() else {}
    correcties = json.loads(CORRECTIES.read_text(encoding="utf-8")) if CORRECTIES.exists() else {}
    ids, plaatsen, namen = laad_hitlijsten()

    alle = []
    for k, pl in per.items():
        # de meest gebruikte schrijfwijze is de naam in de lijst
        namen_k = [v for v, _ in varianten[k].most_common()]
        a, t = info[namen_k[0]]["artiest"], info[namen_k[0]]["titel"]
        ed = {}
        for v in namen_k:
            for slug, lijst in plaatsen.get(v, {}).items():
                for e, plaats in lijst.items():
                    doel = ed.setdefault(slug, {})
                    doel[e] = min(plaats, doel.get(e, 9999))
        j = correcties.get(k) or min((min(x, JAAR) for x in (jaar_van(jr, info[v]["artiest"], info[v]["titel"], ed) for v in namen_k) if x), default=0)
        if not KERST_MEETELLEN and KERST.search(t):
            continue
        alle.append({"k": k, "a": a, "t": t, "plays": pl, "n": len(pl), "j": j,
                     "p": round(sum(weging[p["zender"]] for p in pl), 2),
                     "namen": namen_k, "ed": ed})
    alle.sort(key=lambda s: (-s["p"], s["j"] or 9999, s["plays"][0]["start"], s["k"]))
    top = alle[:AANTAL]

    ctx = {"alternatief": bool(keuze), "hitlijsten": {s for s, _, _, z in ALLE_HITLIJSTEN if not keuze or z in ALT_HITLIJSTEN},
           "namen": namen, "jaren": Counter(s["j"] for s in top),
           "standen": Counter(s["p"] for s in top), "artiesten": defaultdict(list), "titels": defaultdict(list),
           "aantal_zenders": len({p["zender"] for p in plays}), "zendernamen": {z["naam"] for z in ZENDERS.values()},
           "samen_uit": gezamenlijk(per)}
    for nr, s in enumerate(top, 1):
        s["nr"], s["hoofd"] = nr, hoofdartiest(s["a"])
        s["ak"] = s["k"].split("\t")[0]
        s["z"] = Counter(ZENDERS[p["zender"]]["naam"] for p in s["plays"])
        lengtes = [(moment(p["eind"]) - p["t"]).total_seconds() for p in s["plays"] if p["eind"]]
        lengtes = [x for x in lengtes if 60 <= x <= 1200]
        s["l"] = round(statistics.median(lengtes)) if lengtes else 215
        ctx["artiesten"][s["ak"]].append(nr)
        ctx["titels"][vergelijkbaar(zonder_live(s["t"]))].append(nr)
    ctx["oudste"] = min((s for s in top if s["j"]), key=lambda s: (s["j"], s["nr"]))["nr"]

    # Naam van de artiest in weetjes en statistieken: de meest gebruikte volledige naam ("Simon & Garfunkel", niet "Simon")
    volledig = defaultdict(Counter)
    for s in top:
        volledig[s["ak"]][_GAST.sub("", s["a"]).strip()] += 1
    for s in top:
        s["hoofd"] = volledig[s["ak"]].most_common(1)[0][0]
    ctx["langste"] = {s["nr"] for s in sorted(top, key=lambda s: -s["l"])[:10]}

    van = min(p["t"].date() for p in plays)
    laatste = max(p["t"].date() for p in plays)
    zenders = [z["naam"] for z in telt.values()]
    uit = []
    for s in top:
        dagen, uren = [0] * ((laatste - van).days + 1), [0] * 24
        for p in s["plays"]:
            dagen[(p["t"].date() - van).days] += 1
            uren[p["t"].hour] += 1
        ks = [x for v in s["namen"] for x in sleutels(info[v]["artiest"], info[v]["titel"])]
        rij = {"a": s["a"], "t": s["t"], "h": s["hoofd"], "n": s["n"], "p": s["p"], "j": s["j"], "l": s["l"],
               "g": gr.voor(s["a"], s["t"], "nummer")[:2], "z": [s["z"][z] for z in zenders],
               "d": dagen, "u": uren, "w": weetjes(s, ctx),
               "sp": next((ids[(i % 2, k)] for i, k in enumerate(ks) if (i % 2, k) in ids), "")}
        if any(v in hartjes for v in s["namen"]):
            rij["hart"] = 1
        if KERST.search(s["t"]):
            rij["kerst"] = 1
        uit.append(rij)
    return {"jaar": JAAR, "gemaakt": datetime.datetime.now(TZ).isoformat(timespec="minutes"), "definitief": binnen and not HEROPEND, "heropend": HEROPEND,
            "van": van.isoformat(), "tot": laatste.isoformat(),
            "keer": len(plays), "verschillend": len(per), "zenders": zenders,
            "weging": {i["naam"]: weging.get(z, 1) for z, i in telt.items()}, "nummers": uit}


def al_vastgelegd_op_github(uit: Path) -> bytes | None:
    """Werd de lijst vastgelegd terwijl deze run al bezig was? Dan die versie, zodat de run ze niet overschrijft."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True)
        inhoud = subprocess.run(["git", "show", f"FETCH_HEAD:{uit.as_posix()}"], check=True, capture_output=True).stdout
        return inhoud if json.loads(inhoud)["definitief"] else None
    except (subprocess.CalledProcessError, ValueError, KeyError):
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--opnieuw", action="store_true", help="ook een definitieve lijst opnieuw berekenen")
    ap.add_argument("--lijst", choices=LIJSTEN, help="alleen deze lijst")
    args = ap.parse_args()
    for lijst, (uit, keuze) in LIJSTEN.items():
        if args.lijst and lijst != args.lijst:
            continue
        naam = f"Top {AANTAL} van {JAAR} ({lijst})"
        if uit.exists() and not args.opnieuw and not HEROPEND and json.loads(uit.read_text(encoding="utf-8"))["definitief"]:
            print(f"{naam} is definitief en blijft zoals ze is.")
            continue
        vast = None if args.opnieuw or HEROPEND else al_vastgelegd_op_github(uit)
        if vast:
            uit.write_bytes(vast)
            print(f"{naam} is intussen definitief en wordt overgenomen.")
            continue
        d = maak(keuze)
        uit.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{naam}: {len(d['nummers'])} nummers, plays van {d['van']} t/m {d['tot']}, "
              f"{'definitief' if d['definitief'] else 'voorlopig'}.")


if __name__ == "__main__":
    main()
