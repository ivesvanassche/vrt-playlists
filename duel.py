#!/usr/bin/env python3
"""Maakt data/duel.json voor duel.html: de nummers van gisteren waaruit de dagelijkse duels gekozen worden,
met weetjes, en het nieuws en de cijfers van die dag.

De duels zelf, je ranglijst en je smaak rekent de pagina uit met je eigen keuzes (mijn/duels.json).

Gebruik:  python duel.py                   (laatste volledig opgehaalde dag)
          python duel.py --dag 2026-12-29  (een bepaalde dag)
"""
import argparse
import datetime
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from genres import Genres
from hitlijsten import sleutels
from jaren import Jaren
from top2000 import (CORRECTIES, DAGEN, HARTJES, HITLIJSTEN, JAARLIJSTEN, KERST, WEEKLIJSTEN, ZELFDE, dag_tekst, gezamenlijk,
                     jaar_van, laad_hitlijsten, moment, ruime_sleutel)
from vrt_playlists import GENRES, JAREN, TZ, ZENDERS, laad_plays, sleutel, vergelijkbaar, zonder_live

UIT = Path("data/duel.json")
MAX_POOL = 700       # zoveel nummers gaan mee naar de pagina
STIL = 14            # vanaf zoveel dagen stilte is een nummer "terug"
STOPWOORDEN = set("""the and you your for with that this from all are not but was her his she him our out can't don't what
    een het de van ik je jij mijn niet met voor als dat die zijn maar wat naar aan ook over les des une pas que pour
    feat live remix edit version part""".split())


def laatste_dag(plays: list[dict]) -> str:
    """De laatste voorbije dag waarvan elke zender op de site nummers tot minstens 18 uur heeft (MNM stopt soms voor 19 uur).
    (done.json loopt enkele dagen achter: daar komt een dag pas in als alles ervan bevestigd is.)"""
    vandaag = datetime.datetime.now(TZ).date().isoformat()
    laatste = defaultdict(dict)
    for p in plays:
        if p["datum"] < vandaag:
            laatste[p["datum"]][p["zender"]] = max(p["tijd"], laatste[p["datum"]].get(p["zender"], ""))
    # zonder DPG-zenders: loopt er daar één vast, dan mogen de duels niet blijven staan
    actief = [z for z, i in ZENDERS.items() if i["actief"] and i["op_site"] and "dpg" not in i]
    vol = [d for d, z in laatste.items() if all(z.get(x, "") >= "18:00" for x in actief)]
    return max(vol or laatste)


def keer(n: int) -> str:
    return f"{n} keer"


def smaak_vooraf(songs: list[dict]) -> dict:
    """Wat je hartjes al over je smaak zeggen: per kenmerk hoeveel vaker (+) of minder vaak (-) dan gemiddeld
    een nummer een hartje heeft. Op een log-schaal en voorzichtig bij weinig nummers."""
    n, h = Counter(), Counter()
    for s in songs:
        for f in kenmerken(s):
            n[f] += 1
            h[f] += s["hart"]
    p = sum(s["hart"] for s in songs) / max(1, len(songs))
    if not p:
        return {}
    uit = {}
    for f in n:
        m = 4 if f[0] == "a" else 25
        w = math.log((h[f] + m * p) / (n[f] + m) / p)
        w = max(-1.2, min(1.2, w * .6))
        if abs(w) >= .08 and (f[0] != "a" or h[f]):
            uit[f] = round(w, 2)
    return uit


def kenmerken(s: dict) -> list[str]:
    """Zelfde kenmerken als kenmerken() in duel.html: decennium, genre, zender en artiest."""
    uit = [f"g:{g}" for g in s["g"]] + [f"z:{s['z']}", f"a:{s['k'].split(chr(9))[0]}"]
    return uit + ([f"d:{s['j'] // 10 * 10}"] if s["j"] else [])


def weetjes(s: dict, dag: datetime.date, namen: dict, samen_uit: set) -> list[str]:
    """Hoogstens drie weetjes, de opvallendste eerst."""
    w, pl, ed = [], s["plays"], s["ed"]
    van_dag, ervoor, dn = s["van_dag"], s["ervoor"], DAGEN[dag.weekday()]   # geen "gisteren": 's ochtends vroeg staat de vorige editie er nog
    if s["stil"] >= STIL:
        vorige = ervoor[-1]["t"].date()
        w.append((9 + s["stil"] / 30, f"Terug na {s['stil']} dagen: de vorige keer was {dag_tekst(vorige)}."))
    elif not ervoor:
        w.append((8, f"Dook {dn} voor het eerst op sinds Gedraaid telt (25 november 2026)."
                  if dag.year < 2028 else f"Dook {dn} voor het eerst op in Gedraaid."))
    if len(van_dag) >= 3 and len(van_dag) >= 2.5 * s["gem"]:
        gem = f"{s['gem']:.1f}".replace(".", ",")
        w.append((8.5, f"{dn.capitalize()} {keer(len(van_dag))} gedraaid, anders gemiddeld {gem} keer per dag."))
    for slug in WEEKLIJSTEN:
        if slug in ed:
            hoog = min(ed[slug].values())
            jaar = min(e for e, p in ed[slug].items() if p == hoog)[:4]
            weken = len(ed[slug])
            w.append((8.8 if hoog == 1 else 7 if hoog <= 10 else 4,
                      f"{'Nummer 1' if hoog == 1 else f'Plaats {hoog}'} in {namen[slug]} in {jaar}, "
                      f"{weken} {'week' if weken == 1 else 'weken'} in de lijst."))
            break
    for slug in JAARLIJSTEN:
        if slug in ed:
            laatste = max(ed[slug])
            plaats = ed[slug][laatste]
            w.append((7.5 if plaats <= 100 else 5, f"Plaats {plaats} in {namen[slug]} van {laatste[:4]}."))
            break
    for a, b in zip(van_dag, van_dag[1:]):
        paar = frozenset((a["zender"], b["zender"]))
        if a["zender"] != b["zender"] and (b["t"] - a["t"]).total_seconds() < 600 \
                and (b["t"].strftime("%F %H"), paar) not in samen_uit:
            za, zb = ZENDERS[a["zender"]]["naam"], ZENDERS[b["zender"]]["naam"]
            w.append((8, f"{dn.capitalize()} rond {b['t']:%H:%M} bijna tegelijk op {za} en {zb}."))
            break
    if s["j"] and dag.year - s["j"] >= 55:
        w.append((6.5, f"Al {dag.year - s['j']} jaar oud."))
    p = van_dag[0]
    w.append((3, f"{dn.capitalize()} om {p['t']:%H:%M} op {ZENDERS[p['zender']]['naam']}, in {p['programma']}."
              if p["programma"] and p["programma"] != ZENDERS[p["zender"]]["naam"] else f"{dn.capitalize()} om {p['t']:%H:%M} op {ZENDERS[p['zender']]['naam']}."))
    if len(pl) > 1:
        w.append((2, f"Al {keer(len(pl))} gedraaid sinds Gedraaid telt."))
    w.sort(key=lambda x: -x[0])
    return [t for _, t in w[:3]]


def nieuws(pool: list[dict], plays: list[dict], dag: datetime.date, dagen: int, samen_uit: set) -> list[dict]:
    """Berichten over de dag: kop, tekst en de nummers waarover het gaat."""
    uit = []
    noem = lambda s: f"{s['a']} met {s['t']}"
    sinds = [s for s in pool if s["stil"] >= STIL]
    if sinds:
        s = max(sinds, key=lambda s: (s["stil"], s["roem"], s["k"]))
        uit.append({"kop": f"{s['a']} is terug", "k": [s["k"]],
                    "tekst": f"{s['t']} was {s['stil']} dagen niet te horen. In totaal keerden er {len(sinds)} nummers terug "
                             f"die minstens {STIL} dagen stil waren."})
    # Artiest die plots veel meer klinkt
    nu, toen, naam = Counter(), Counter(), defaultdict(Counter)
    for p in plays:
        a = p["k"].split("\t")[0]
        naam[a][p["artiest"]] += 1
        (nu if p["datum"] == dag.isoformat() else toen)[a] += 1
    if dagen > 7 and nu:
        a = max(nu, key=lambda a: ((nu[a] - toen[a] / dagen) / math.sqrt(toen[a] / dagen + .5), a))
        gem = toen[a] / dagen
        if nu[a] >= 4 and nu[a] >= 2 * gem:
            uit.append({"kop": f"Veel {naam[a].most_common(1)[0][0]}", "k": [s["k"] for s in pool if s["k"].split("\t")[0] == a][:6],
                        "tekst": f"{nu[a]} keer gedraaid op één dag, anders gemiddeld {f'{gem:.1f}'.replace('.', ',')} keer."})
    vers = [s for s in pool if s["j"] == dag.year and not s["ervoor"] and not s["kerst"]]
    if vers:
        s = max(vers, key=lambda s: (len(s["van_dag"]), s["hart"], s["k"]))
        uit.append({"kop": "Vers op de radio", "k": [s["k"]],
                    "tekst": f"{noem(s)} klonk voor het eerst{f", meteen {len(s['van_dag'])} keer" if len(s['van_dag']) > 1 else ""}. "
                             f"{len(vers)} {'nummer' if len(vers) == 1 else 'nummers'} uit {dag.year} {'dook' if len(vers) == 1 else 'doken'} die dag voor het eerst op."})
    oud1 = [s for s in pool if not s["ervoor"] and s["top"] == 1 and s["j"] and s["j"] < dag.year - 5]
    if oud1:
        s = min(oud1, key=lambda s: (s["j"], s["k"]))
        uit.append({"kop": "Vergeten nummer 1", "k": [x["k"] for x in sorted(oud1, key=lambda x: x["j"])][:6],
                    "tekst": f"{noem(s)} stond ooit op 1 in de Radio 2 Top 30 en dook nu pas op in Gedraaid."})
    # Woord van de dag: in meer titels dan je zou verwachten
    titels = {}
    for p in plays:
        titels[p["k"]] = p["titel"]
    woorden = lambda t: {x for x in re.findall(r"[^\W\d_]{4,}", t.lower()) if x not in STOPWOORDEN}
    totaal = Counter(x for t in titels.values() for x in woorden(t))
    vandaag = defaultdict(list)
    for s in pool:
        for x in woorden(s["t"]):
            vandaag[x].append(s)
    deel = len(pool) / max(1, len(titels))
    kans = {x: (len(v) - totaal[x] * deel) / math.sqrt(totaal[x] * deel) for x, v in vandaag.items()
            if len(v) >= 4 and len({s["k"].split("\t")[0] for s in v}) >= 4}
    if kans:
        x = max(kans, key=lambda x: (kans[x], x))
        uit.append({"kop": f"Woord van de dag: {x}", "k": [s["k"] for s in sorted(vandaag[x], key=lambda s: -s["roem"])][:6],
                    "tekst": f"Het zat in de titel van {len(vandaag[x])} verschillende nummers."})
    # Bijna tegelijk op twee zenders
    samen = []
    for s in pool:
        for a, b in zip(s["van_dag"], s["van_dag"][1:]):
            if a["zender"] != b["zender"] and (b["t"].strftime("%F %H"), frozenset((a["zender"], b["zender"]))) not in samen_uit:
                samen.append(((b["t"] - a["t"]).total_seconds(), s["k"], s, a, b))
    if samen:
        sec, _, s, a, b = min(samen, key=lambda x: x[:2])
        if sec < 600:
            uit.append({"kop": "Toeval op de radio", "k": [s["k"]],
                        "tekst": f"{ZENDERS[a['zender']]['naam']} en {ZENDERS[b['zender']]['naam']} draaiden {s['t']} van {s['a']} "
                                 f"bijna tegelijk: rond {a['t']:%H:%M}."})
    return uit


def hitlijst_nu() -> list[dict]:
    """De nummer 1 en de hoogste nieuwe binnenkomer van elke weeklijst."""
    uit = []
    for slug in WEEKLIJSTEN:
        f = HITLIJSTEN / f"{slug}.json"
        if not f.exists():
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        eds = sorted(e for e in d["edities"] if e not in d.get("lopend", []) and d["edities"][e])
        if len(eds) < 2:
            continue
        plaats = lambda i, r: (r[3] if len(r) > 3 else 0) or i + 1
        rijen = sorted((plaats(i, r), r[0]) for i, r in enumerate(d["edities"][eds[-1]]))
        eerder = {r[0] for e in eds[:-1] for r in d["edities"][e]}
        nieuw = next(((p, x) for p, x in rijen if x not in eerder), None)
        een = d["nummers"][rijen[0][1]]
        rij = {"naam": d["naam"], "week": int(eds[-1][5:]), "jaar": int(eds[-1][:4]), "een": een[:2]}
        if nieuw:
            rij["nieuw"] = [nieuw[0], *d["nummers"][nieuw[1]][:2]]
        uit.append(rij)
    return uit


def maak(dag_iso: str | None = None) -> dict:
    plays = [p for p in laad_plays() if ZENDERS.get(p["zender"], {}).get("op_site", True)]
    dag_iso = dag_iso or laatste_dag(plays)
    dag = datetime.date.fromisoformat(dag_iso)
    plays = sorted((p for p in plays if p["datum"] <= dag_iso), key=lambda p: p["start"])
    zelfde = json.loads(ZELFDE.read_text(encoding="utf-8")) if ZELFDE.exists() else {"artiesten": {}, "nummers": {}}
    correcties = json.loads(CORRECTIES.read_text(encoding="utf-8")) if CORRECTIES.exists() else {}
    hartjes = json.loads(HARTJES.read_text(encoding="utf-8")).get("pl", {}) if HARTJES.exists() else {}
    jr, gr = Jaren(JAREN), Genres(GENRES)
    ids, plaatsen, namen = laad_hitlijsten()
    zenders = [z for z, i in ZENDERS.items() if i["op_site"]]

    per = defaultdict(list)
    for p in plays:
        p["t"] = moment(p["start"])
        p["k"] = ruime_sleutel(p["artiest"], p["titel"], zelfde)
        per[p["k"]].append(p)
    samen_uit = gezamenlijk(per)
    alle_plays, dubbel = plays, set()
    for k, pl in per.items():   # hetzelfde programma op twee zenders: elk nummer telt dan maar één keer
        for x, y in zip(pl, pl[1:]):
            if x["zender"] != y["zender"] and (y["t"] - x["t"]).total_seconds() < 90 \
                    and (y["t"].strftime("%F %H"), frozenset((x["zender"], y["zender"]))) in samen_uit:
                dubbel.add(id(y))
        per[k] = [p for p in pl if id(p) not in dubbel]
    plays = [p for p in plays if id(p) not in dubbel]
    dagen = (dag - datetime.date.fromisoformat(plays[0]["datum"])).days

    alle = []
    for k, pl in per.items():
        if not k.strip() or not k.split("\t")[0]:
            continue
        a, t = Counter((p["artiest"], p["titel"]) for p in pl).most_common(1)[0][0]
        varianten = {sleutel(p["artiest"], p["titel"]): (p["artiest"], p["titel"]) for p in pl}
        ed = {}
        for v in varianten:
            for slug, lijst in plaatsen.get(v, {}).items():
                for e, plaats in lijst.items():
                    doel = ed.setdefault(slug, {})
                    doel[e] = min(plaats, doel.get(e, 9999))
        j = correcties.get(k) or min((x for x in (jaar_van(jr, *n, ed) for n in varianten.values()) if x), default=0)
        ks = [x for n in varianten.values() for x in sleutels(*n)]
        van_dag = [p for p in pl if p["datum"] == dag_iso]
        ervoor = [p for p in pl if p["datum"] < dag_iso]
        top = min(ed.get("vrt-radio-2-top-30", {}).values(), default=0)
        alle.append({
            "k": k, "a": a, "t": zonder_live(t), "j": min(j, dag.year), "g": gr.voor(a, t, "nummer")[:2], "ed": ed, "plays": pl,
            "z": zenders.index(Counter(p["zender"] for p in pl).most_common(1)[0][0]),
            "hart": int(any(v in hartjes for v in varianten)), "kerst": bool(KERST.search(t)),
            "sp": next((ids[(i % 2, x)] for i, x in enumerate(ks) if (i % 2, x) in ids), ""),
            "van_dag": van_dag, "ervoor": ervoor, "top": top, "gem": len(ervoor) / max(1, dagen),
            "stil": (dag - ervoor[-1]["t"].date()).days if van_dag and ervoor else 0,
            "roem": sum(len(x) for x in ed.values()) ** .5 + (5 if top == 1 else 3 if 0 < top <= 10 else 0)})

    van_dag = [s for s in alle if s["van_dag"]]
    # Naar de pagina: nummers waarover iets te vertellen valt. Heel lange titels zijn meestal klassieke stukken of fragmenten.
    bruikbaar = [s for s in van_dag if len(s["t"]) <= 70 and len(s["a"]) <= 80]
    titel = Counter(vergelijkbaar(zonder_live(s["t"])) for s in bruikbaar)
    for s in bruikbaar:
        s["score"] = (min(s["roem"], 12) + 4 * s["hart"] + (4 if s["stil"] >= STIL else 0) + (3 if s["j"] else 0)
                      + (2 if s["g"] else 0) + (3 if not s["ervoor"] else 0) + (6 if titel[vergelijkbaar(zonder_live(s["t"]))] > 1 else 0))
    pool = sorted(bruikbaar, key=lambda s: (-s["score"], s["k"]))[:MAX_POOL]
    berichten = nieuws(bruikbaar, plays, dag, dagen, samen_uit)
    nodig = {k for b in berichten for k in b["k"]} - {s["k"] for s in pool}
    pool += [s for s in bruikbaar if s["k"] in nodig]

    uit = []
    for s in pool:
        rij = {"k": s["k"], "a": s["a"], "t": s["t"], "j": s["j"], "g": s["g"], "z": s["z"],
               "w": weetjes(s, dag, namen, samen_uit)}
        for veld in ("hart", "sp", "top"):
            if s[veld]:
                rij[veld] = s[veld]
        if s["kerst"]:
            rij["kerst"] = 1
        if s["stil"] >= STIL:
            rij["stil"] = s["stil"]
        if not s["ervoor"]:
            rij["eerst"] = 1
        uit.append(rij)

    pdag = [p for p in alle_plays if p["datum"] == dag_iso]
    deca = Counter(s["j"] // 10 * 10 for s in van_dag if s["j"])
    meest = sorted(van_dag, key=lambda s: (-len(s["van_dag"]), s["k"]))[:5]
    per_zender = Counter(p["zender"] for p in pdag)
    return {"dag": dag_iso, "gemaakt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes"),
            "zenders": [ZENDERS[z]["naam"] for z in zenders], "nummers": uit, "vooraf": smaak_vooraf(alle),
            "nieuws": berichten, "hitlijsten": hitlijst_nu(),
            "cijfers": {"keer": len(pdag), "verschillend": len(van_dag),
                        "eerst": sum(not s["ervoor"] for s in van_dag), "terug": sum(s["stil"] >= STIL for s in van_dag),
                        "hart": sum(s["hart"] for s in van_dag),
                        "decennia": sorted(deca.items()), "zenders": [per_zender[z] for z in zenders],
                        "meest": [[s["a"], s["t"], len(s["van_dag"])] for s in meest]}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dag", help="JJJJ-MM-DD, standaard de laatste volledig opgehaalde dag")
    d = maak(ap.parse_args().dag)
    UIT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Duels van {d['dag']}: {len(d['nummers'])} nummers, {len(d['nieuws'])} berichten.")


if __name__ == "__main__":
    main()
