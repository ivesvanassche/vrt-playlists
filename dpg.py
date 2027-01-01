"""Haalt de gedraaide nummers op van zenders van DPG Media (Willy en Joe), via de niet officieel gedocumenteerde
lijst achter hun websites.

Een zender toevoegen: een regel in ZENDERS in vrt_playlists.py, met "dpg": (server, zender-id).
Willy: api.willy.radio met willy_be of willy_be_class_x. Joe: api.joe.be met joe_fm, joe_gold, joe_easy, ...

Anders dan de VRT gaat die lijst jaren terug. Een eerste run haalt alles op vanaf BEGIN; daarna
enkel wat er sinds de vorige run bijkwam, met een dag overlap.
"""
import datetime
import re
import time
from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Europe/Brussels")
UTC = datetime.timezone.utc
BEGIN = datetime.datetime(2026, 11, 25, tzinfo=TZ)   # eerste dag van Gedraaid
PER_VRAAG = 200   # 500 kan ook, maar loopt bij sommige Joe-zenders vast
MAX_VRAGEN = 200
PAUZE = 1.0   # seconden tussen verzoeken


def moment(waarde) -> datetime.datetime:
    """Tijdstip van de API ("2027-01-01 14:05:10 +0100", ISO of seconden sinds 1970) in UTC.
    Zonder tijdzone is het Belgische tijd."""
    if isinstance(waarde, (int, float)):
        return datetime.datetime.fromtimestamp(waarde, UTC)
    d = datetime.datetime.fromisoformat(re.sub(r"\s+([+-]\d\d):?(\d\d)$", r"\1:\2", waarde.strip()).replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=TZ)).astimezone(UTC)


def iso(d: datetime.datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")   # zelfde vorm als bij de VRT


def vraag(server: str, station: str, tot: datetime.datetime, tries: int = 4) -> list[dict]:
    for i in range(tries):   # grote vragen lopen soms vast op de server: na een fout telkens de helft vragen
        try:
            r = requests.get(f"https://{server}/2.0/tracks/plays", timeout=90, params={
                "limit": PER_VRAAG >> i, "_station_id": station,
                "upto": tot.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S %z")})
            if r.status_code == 200:
                return r.json()["played_tracks"]
            fout = f"status {r.status_code}"
        except (requests.RequestException, ValueError, KeyError) as e:
            fout = type(e).__name__
        if i < tries - 1:
            print(f"    {fout}, over {10 * (i + 1)}s opnieuw...")
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"{station} ophalen lukte niet: {fout}")


def haal(server: str, station: str, vanaf: datetime.datetime) -> list[dict]:
    """Alle nummers vanaf een tijdstip, oudste eerst. Mislukt één vraag, dan mislukt alles:
    zo ontstaat er nooit een gat dat later niet meer opgemerkt wordt."""
    tot = datetime.datetime.now(UTC) + datetime.timedelta(minutes=1)
    uit = {}
    for _ in range(MAX_VRAGEN):
        rijen = [(moment(t["played_at"]), t) for t in vraag(server, station, tot)]
        if not rijen:
            raise RuntimeError(f"{station} gaf geen nummers voor {tot:%F %H:%M}")
        for d, t in rijen:
            uit[d] = t
        oudste = min(d for d, _ in rijen)
        if oudste <= vanaf:
            return [(d, uit[d]) for d in sorted(uit) if d >= vanaf]
        if oudste >= tot:
            raise RuntimeError(f"{station} geeft niets ouder dan {oudste:%F %H:%M}")
        tot = oudste
        time.sleep(PAUZE)
    raise RuntimeError(f"{station}: te veel vragen nodig")


# ---------- Schrijfwijze: DPG geeft artiesten in hoofdletters ----------

# Gastartiest in de titel: "Dollar Store (Feat. Waxahatchee)", "Where Is Gone? (With Rosalía)". De VRT zet die bij de artiest.
_GAST_IN_TITEL = re.compile(r"\s*[(\[]\s*(?:feat\.?|ft\.?|featuring|with(?=\s+[A-Z]))\s+([^)\]]+)[)\]]", re.I)
_FT_ACHTERAAN = re.compile(r"\s+ft\.?\s+([^()]+)$", re.I)   # "Through Fire & Ashes Ft. S10"
# Soms blijft de bestandsnaam staan: "FAKE INDIANS - NO HOUSE NO DOOR - 48K-24B", "07 - GORKI"
_BESTAND = re.compile(r"\s+-\s.*\b\d\dK\b.*$|^\d\d\s+-\s+", re.I)

# "(long version)", "(original version)": zelfde nummer. Geen remixes of live-versies.
_VERSIE = re.compile(r"\s*[(\[](?![^)\]]*(?:\bmix|remix|live))[^)\]]*(?<!-)\bversion[)\]]", re.I)
ARTIESTEN = {"miley": "mileycyrus", "urbanus": "urbanusvananus"}   # kortere naam bij DPG


def gewone_letters(tekst: str) -> str:
    """"FLEETWOOD MAC" -> "Fleetwood Mac", "QUEEN and DAVID BOWIE" -> "Queen & David Bowie"."""
    tekst = re.sub(r"\s(?:and|en)\s", " & ", tekst)   # kleine letters tussen hoofdletters: twee artiesten
    return re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*",
                  lambda m: m[0].capitalize() if m[0] == m[0].upper() else m[0], tekst)


class Schrijfwijze:
    """Schrijft een nummer zoals de andere zenders, zodat het als hetzelfde nummer telt."""

    def __init__(self, plays: list[dict], vergelijkbaar, sleutel, overslaan: set):
        self.v, self.sleutel = vergelijkbaar, sleutel
        tel, nummers = defaultdict(Counter), defaultdict(Counter)
        for p in plays:
            if p["zender"] not in overslaan:
                tel[self.kaal(p["artiest"])][p["artiest"]] += 1
                nummers[sleutel(p["artiest"], p["titel"])][p["artiest"], p["titel"]] += 1
        self.naam = {k: c.most_common(1)[0][0] for k, c in tel.items() if k}
        self.nummers = {k: c.most_common(1)[0][0] for k, c in nummers.items()}
        los = defaultdict(set)
        for n in self.nummers.values():
            los[self.los(*n)].add(n)
        self.losse = {k: n.pop() for k, n in los.items() if len(n) == 1}   # enkel als er geen twijfel is

    def kaal(self, a: str) -> str:
        """Zonder lidwoord en spaties: "KREUNERS" = "De Kreuners", "FONTAINES DC" = "Fontaines D.c."."""
        return re.sub(r"^(?:the|de|het) | the$", "", self.v(a)).replace(" ", "")

    def los(self, a: str, t: str) -> tuple[str, str]:
        """Ruimer vergelijken: "Runnin'" = "Running", "A Town Called Malice" = "Town Called Malice", "&" = "And"."""
        t = re.sub(r"(\w)in['’](?!\w)", r"\1ing", _VERSIE.sub("", t)).replace("&", " and ")
        return self.kaal(a), re.sub(r"^(?:the|an?) ", "", self.v(t)).replace(" ", "")

    def artiest(self, a: str) -> str:
        a = _BESTAND.sub("", a)
        k = ARTIESTEN.get(self.kaal(a))
        if k in self.naam:
            return self.naam[k]
        return self.naam.get(self.kaal(a)) or gewone_letters(a)

    def nummer(self, artiest: str, titel: str) -> tuple[str, str]:
        a = self.artiest(artiest)
        patroon = next((x for x in (_GAST_IN_TITEL, _FT_ACHTERAAN) if x.search(titel)), None)
        if patroon:
            gast = patroon.search(titel)
            titel = re.sub(r"\s+", " ", patroon.sub("", titel)).strip() or titel
            if not re.search(r"\bfeat\b", a, re.I):
                a += f" Feat. {gast[1].strip()}"
        if re.search(r"\blive\b", titel, re.I):   # een live-versie houdt haar eigen titel
            return a, titel
        gevonden = self.nummers.get(self.sleutel(a, titel)) or self.losse.get(self.los(a, titel)) or (a, titel)
        if re.search(r"\blive\b", gevonden[1], re.I):   # de VRT draaide enkel de live-versie
            return gevonden[0], titel
        return gevonden
