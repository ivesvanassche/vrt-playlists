# vrt-playlists

Haalt elke dag de playlists van de VRT-radiozenders op via de gids van VRT MAX
en bewaart elk gedraaid nummer. De VRT toont telkens de laatste 7 dagen;
door dagelijks op te halen groeit hier een volledig archief.

## Bestanden

- `vrt_playlists.py`: haalt per zender en per dag de programma's op, en per programma de playlist.
- `queries/`: de vragen die VRT MAX zelf aan de VRT-dienst stelt.
- `dpg.py`: haalt de nummers van Willy en Joe op (DPG Media). Die lijst gaat jaren terug: een nieuwe zender wordt
  bij de eerste run vanzelf aangevuld vanaf 25 november 2026.
- `data/plays.csv`: elk gedraaid nummer (zender, datum, uur, programma, artiest, titel).
- `data/songs.csv`: per nummer hoeveel keer het gedraaid is, eerste en laatste keer.
- `data/site.json`: compacte versie voor de website.
- `data/genres.json`: genres per titel (van Deezer).
- `data/jaren.json`: releasejaar per nummer (van MusicBrainz).
- `duel.py`, `data/duel.json`, `duel.html`: elke dag 8 duels tussen nummers van gisteren, met nieuws en cijfers van die dag.
  Je keuzes staan in je browser en, met een gekoppelde sleutel, in `mijn/duels.json`.
- `index.html`: de website (GitHub Pages).
- `mijn/playlist.json`: je playlist-vinkjes (aangemaakt door de site zodra je een sleutel koppelt).
- `data/done.json`: welke dagen al volledig opgehaald zijn.
- `update.bat`: hetzelfde ophalen vanaf een pc thuis (alleen nodig als de VRT GitHub blokkeert).

## Zenders

Standaard worden alle VRT-zenders opgehaald: Radio 1, Studio Brussel, MNM, Radio 2, Klara,
De Tijdloze en Radio Bene, plus Willy, Willy Class X, Joe en vijf Joe-zijzenders. Bovenaan `vrt_playlists.py` staat per zender:
- `"actief"`: ophalen en bewaren in `plays.csv` en `songs.csv`.
- `"op_site"`: tonen op de website. Klara staat op `False`: wel bewaard, niet getoond.

## Website

Per nummer staat een hartje: ♥ betekent dat het nummer bij je gelikete nummers in Spotify staat.
Met de knop "♥ Hartjes ophalen uit Spotify" leest de site je gelikete nummers (alleen lezen, er verandert niets in Spotify)
en zet ze een hartje bij elk nummer dat erbij staat. Hartjes die je zelf aanklikt, blijven staan.
Met de filter "Gelikete nummers" zie je alleen de nummers met of zonder hartje.

Met "Sorteren op" kies je tussen keer gedraaid en score. De score volgt dezelfde regel als de Top 2000: op een zender die zijn
nummers vaak herhaalt, telt een keer minder mee. De gewichten worden gemeten over de laatste 37 dagen.

Delen tussen toestellen: klik bovenaan de site op "Vinkjes delen" en koppel een GitHub-sleutel (fine-grained token met
alleen "Contents: Read and write" op deze repo). De hartjes staan dan in `mijn/playlist.json`
en elke pc of gsm die gekoppeld is, ziet dezelfde hartjes. Zonder sleutel blijven ze in de browser.

De Spotify-knop opent de Spotify-app; in het detailvenster staat ook een link naar de webspeler.

## Workflow (tab Actions)

- **VRT radio playlists**: draait vanzelf elke ochtend, of handmatig via Run workflow.
  Eerst komen de nieuwe nummers op de site, daarna worden genres en releasejaren opgezocht en volgt een tweede update.

## Spotify-playlist van je selectie

Knop "Spotify-playlist van deze selectie" naast de teller: maakt van de nummers die je op dat
moment ziet (met je filters) een privé-playlist in je Spotify-account.
Bij "Hoe kiezen" kan je "Willekeurig" nemen: nummers worden gewogen geloot, hoe vaker gedraaid
(binnen je filters), hoe meer kans. Werkt ook met een aantal nummers of een speelduur.

Eenmalig nodig: een eigen Spotify-app (Spotify Premium vereist) op developer.spotify.com/dashboard,
met als Redirect URI `https://ivesvanassche.github.io/vrt-playlists/`, gekozen API "Web API", en je
eigen Spotify-account toegevoegd bij User Management. De Client ID van die app vul je één keer in op de site.
Gevonden nummers worden in je browser onthouden, zodat een volgende playlist sneller gaat.

## Hetzelfde nummer, andere schrijfwijze

Nummers worden samengevoegd als ze enkel verschillen in hoofdletters, accenten of leestekens
("Stop The Wedding!" = "Stop The Wedding", "Beyoncé" = "Beyonce"), in de vermelde gastartiesten
("Justice Feat. Tame Impala & Sza" = "Justice", "Fontaines D.c. & Rosalía" = "Fontaines D.c. Feat. Rosalía"),
in hoe meerdere artiesten geschreven worden ("Kool & The Gang" = "Kool And The Gang", "Dj Licious X Milow" = "Dj Licious & Milow"), of in een label zoals "(voxtip)", "Hottip" of "Big Hit -". De lijst met labels staat bovenaan `vrt_playlists.py` (`LABELS`).
Live-versies en remixes blijven aparte nummers.

## Genres

`genres.py` zoekt genres op bij Deezer (gratis, geen sleutel nodig). Deezer kent genres per album;
een nummer krijgt de genres van het album waarop het staat. Alles wordt onthouden in `data/genres.json`,
zodat elke titel maar één keer opgezocht wordt. Per run worden maximaal 1500 nieuwe titels opgezocht,
de recentste eerst; de rest volgt in de volgende runs.

## Releasejaar

`jaren.py` zoekt per nummer het releasejaar op bij MusicBrainz (gratis, geen sleutel nodig). MusicBrainz kent per opname
de datum van de eerste uitgave; een nummer krijgt het vroegste jaar van alle opnames met dezelfde artiest en titel,
zodat verzamelaars, remasters en live-versies het jaar niet verschuiven. Alles wordt onthouden in `data/jaren.json`.
MusicBrainz laat 1 vraag per seconde toe: per run worden maximaal 1200 nummers opgezocht (ongeveer 25 minuten),
de recentst gedraaide eerst. Niet gevonden: na 60 dagen opnieuw proberen. Alles in één keer: `python vrt_playlists.py --jaren 0`.
Op de site staat het jaar naast het genre, en er is een filter per releasejaar (of "Onbekend").
De filter "Nieuw in de laatste 24 uur" toont enkel nummers die dit jaar uitgebracht zijn of waarvan het jaar onbekend is.

## Top 2000

`top2000.html` telt af van 2000 naar 1, met weetjes, statistieken en een lijst van wat je al hoorde.
`top2000.py` berekent de lijst (`data/top2000-2026.json`) bij elke run van de workflow:
hoogste score eerst, bij een gelijke stand het oudste releasejaar, daarna de vroegste eerste keer gedraaid.
Nummers met een onbekend jaar komen na de gekende jaren.
De score is het aantal keer gedraaid, maar draait een zender elk nummer gemiddeld meer dan 5 keer (`HERHALING`),
dan telt een keer op die zender 5 gedeeld door dat gemiddelde. Vanaf de editie van 2027 is de grens niet 5,
maar het gemiddelde van MNM (`MAATSTAF`), zodat de regel ook over een heel jaar klopt. De weging per zender staat in het bestand bij `weging`. Kerstnummers tellen mee (`KERST_MEETELLEN`).

- Naast de lijst van alle zenders is er een alternatieve (`data/top2000-2026-alternatief.json`, zenders in `ALTERNATIEF`). Op de
  pagina kies je bovenaan, of met `top2000.html#alternatief`; elke lijst onthoudt haar eigen plaats in het aftellen.
- De lijst is voorlopig tot de laatste playlists van 31 december van elke zender binnen zijn (ten vroegste kort na
  middernacht). Dan wordt ze definitief en verandert ze niet meer (tenzij met `python top2000.py --opnieuw --lijst alle` of `alternatief`).
- `HEROPEND = True` in `top2000.py` houdt de lijst open, bv. zolang extra zenders nog aangevuld worden. Op `False` zetten
  legt ze bij de volgende run weer vast.
- `data/top2000-zelfde.json`: nummers en artiesten die de zenders op twee manieren schrijven ("Gorky" en "Gorki").
- `data/top2000-jaren.json`: verbeterde releasejaren, gaan voor op MusicBrainz (dat soms het jaar van een heruitgave geeft).
- Afspelen gebeurt in Spotify zelf (Premium), met dezelfde Client ID als de playlistknop. De pagina maakt één keer een
  playlist van 2000 naar 1 en telt daarna vanzelf mee met wat er speelt.

## Alternatieve versie

De schakelaar **Alle zenders / Alternatief** bovenaan (of `index.html#alternatief`) zet heel Gedraaid op Radio 1, Studio Brussel,
De Tijdloze, Willy en Willy Class X: aantallen, score, filters, hitlijsten, top 100, Top 2000, Spotify en export. De keuze wordt onthouden.
De zenders staan in `ALT_ZENDERS` (index.html) en `ALTERNATIEF` (top2000.py).

## Gedraaid Top 100

`top100.py` maakt elke vrijdagmorgen een top 100 van de voorbije week (vrijdag t/m donderdag), op score:

- score = keer gedraaid, met per zender hetzelfde gewicht als in Gedraaid (grens 5, gemeten over 37 dagen tot het einde van de week);
- bewaard als gewone hitlijst in `data/hitlijsten/gedraaid-top-100.json`, met alle vorige edities en per plaats de score en het aantal keer;
- een editie wordt op haar vrijdag nog bijgewerkt en ligt daarna vast; ontbrekende edities worden aangevuld (`--opnieuw`: alles herberekenen);
- op de site: knop **📈 Top 100** of `index.html#top100`, met stijgers/dalers, hoogste plaats en aantal weken;
- een tweede lijst, `gedraaid-top-100-alternatief.json`, telt enkel de zenders van de alternatieve versie;
- telt niet mee als hitlijst voor de duels, de Top 2000 of de filters "nu/ooit in een hitlijst".

## Hitlijsten

`hitlijsten.py` haalt de VRT-hitlijsten op van [hitnoteringen.be](https://www.hitnoteringen.be) (gewone webpagina's, geen sleutel nodig):
MNM50, De Afrekening, Radio 2 Top 30 en Radio 1 Vox (wekelijks) en De Tijdloze, De Eindafrekening, MNM1000, Radio 2 Top 2000,
Radio 1 Vox 100 en Radio Bene Evergreen 1000 (jaarlijks), plus de lijsten van Joe, Joe Gold en Willy (zonder hun albumlijsten). Welke lijsten, staat bovenaan in `LIJSTEN`.

- Elke editie wordt één keer opgehaald en bewaard in `data/hitlijsten/<lijst>.json` (het archief gaat terug tot 1970).
  Per run maximaal 1500 nieuwe edities, dus het volledige archief komt er in een paar dagen.
- `data/hitlijsten-site.json`: per gedraaid nummer in welke lijsten het stond, plaats nu, hoogste notering en hoe lang.
- Workflow **Hitlijsten** draait elke dag na de VRT-playlists.

Op de website:
- bij elk nummer een label met de wekelijkse lijsten waar het nu in staat (bv. "MNM50 #3"), klik om de lijst te zien;
- filter **Hitlijst**: nu in een hitlijst, ooit in een hitlijst, of per lijst;
- in het detailvenster: tabel "In de hitlijsten" met plaats nu, hoogste notering, hoe lang en wanneer;
- tab **Hitlijsten**: elke lijst en elke editie, met hoe vaak het nummer op de VRT-radio gedraaid werd, stijgers/dalers,
  hartjes en Spotify-playlist (met de Spotify-links van hitnoteringen.be);
- Export naar Excel heeft een kolom met de hoogste hitnoteringen.
