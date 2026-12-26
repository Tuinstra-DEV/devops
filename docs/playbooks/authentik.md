# authentik: de login voor interne tools

Eén gedeelde login op `login.tuinstra.dev`. De bestanden staan in
[`infra/authentik`](../../infra/authentik); het besluit staat in
[het ADR](../adr/2026-12-authentik-internal-tools.md).

Elke stap op een server vraagt vooraf akkoord van Marcel. Alle opdrachten
hieronder draai je in de map `infra/authentik`. Op Sanctuary is dat een kopie van
die map in `/home/mtuinstra/authentik`; `sudo` is daar niet nodig.

## Hoe het in elkaar zit

| Onderdeel | Bereikbaar voor | Grens geheugen |
|---|---|---|
| `server`: inlogscherm en beheer | alleen de proxy | 1536 MB |
| `worker`: achtergrondwerk, meldt uitloggen aan de tools | niemand | 1536 MB |
| `db`: PostgreSQL 16 | alleen `server` en `worker` | 512 MB |

Vlak na de start gebruiken ze lokaal samen ongeveer 450 MB. Geen enkele
container ziet de Docker-socket of draait als root.

- `blueprints/login.yaml`: inloggen met alleen een passkey, wachtwoorden dicht.
- `blueprints/megafoon.yaml`: groep, toepassing, koppeling en eigen inlogpagina
  van Megafoon.
- `blueprints/login.css` en `assets/`: hoe de inlogpagina's eruitzien.
- `verify.py`: controleert een draaiende installatie. Draai hem na elke start.

## Lokaal testen

```bash
python3 scripts/authentik-local-test.py   # vanuit de hoofdmap van de repo
```

Dit start een lege installatie met willekeurige geheimen, test inloggen,
buitensluiten, uitloggen en blokkeren, en ruimt alles op.

Zelf rondkijken, bijvoorbeeld om Megafoon te koppelen: kopieer `.env.example`
naar `.env`, vul drie eigen geheimen en het geheim van Megafoon in, en zet:

```dotenv
AUTHENTIK_URL=http://localhost:9000
AUTHENTIK_EDGE_NETWORK=unused
AUTHENTIK_TRUSTED_PROXY_CIDRS=127.0.0.0/8
MEGAFOON_URL=http://localhost:3000
MEGAFOON_BACKCHANNEL_URL=http://host.docker.internal:3000
```

```bash
docker compose -f compose.yml -f compose.local.yml up -d --wait
```

## Voor het eerst neerzetten

1. **Proxy, DNS en netwerk.** Volg stap 1 tot en met 3 van het
   [draaiboek van Megafoon](megafoon-production.md). `login-proxy` maakt het
   netwerk `authentik-edge`, waar alleen de proxy en authentik in zitten. Zet die
   naam in `AUTHENTIK_EDGE_NETWORK` en het subnet in
   `AUTHENTIK_TRUSTED_PROXY_CIDRS`. Dit laat het subnet zien:

   ```bash
   docker network inspect authentik-edge --format '{{(index .IPAM.Config 0).Subnet}}'
   ```

   Wie in dat subnet zit, kan het adres van een bezoeker vervalsen. Zet er dus
   niets anders in.
2. **Geheimen.** Maak ze op de server zelf, met `openssl rand -hex 32`, in
   `.env` met rechten `0600`. Toon ze niet en zet ze niet in een chat.
3. **Starten en controleren.**

   ```bash
   docker compose up -d --wait
   docker compose exec -T worker ak shell -c "$(cat verify.py)"
   ```

   Ga pas verder bij `VERIFY OK`. Bij een eerste start kunnen twee bestanden
   elkaar blokkeren; `verify.py` past ze dan opnieuw toe. Tot die tijd blijft
   een toepassing dicht.
4. **Van buiten controleren.** `./scripts/production-megafoon login-proxy-verify`,
   vanaf de Mac.
5. **Account.** Marcel doet dit zelf, zie hieronder.

## Een account maken, of opnieuw binnenkomen zonder passkey

Een nieuw account en kwijtgeraakte passkeys werken hetzelfde: een link die één
keer werkt. **Wie de link heeft, is ingelogd als die persoon.** Deel hem dus
niet via chat of e-mail.

1. Maak het account. Deze opdracht mag vaker draaien. Hij zet Marcel in de
   groepen `authentik Admins` en `megafoon`. Bestaat het account al, sla deze
   stap dan over.

   ```bash
   ssh mtuinstra@sanctuary.tuinstra.dev 'cd ~/authentik && docker compose exec -T worker ak shell -c "from authentik.core.models import Group, User; u, nieuw = User.objects.get_or_create(username=\"marcel\", defaults={\"name\": \"Marcel\"}); [g.users.add(u) for g in Group.objects.filter(name__in=[\"authentik Admins\", \"megafoon\"])]; print(\"ACCOUNT\", u.username, sorted(g.name for g in u.groups.all()))"' 2>/dev/null | grep ACCOUNT
   ```

2. Open de link. Deze opdracht draait op de Mac en opent hem meteen in de
   browser, zonder hem te tonen. De link werkt 15 minuten.

   ```bash
   ssh mtuinstra@sanctuary.tuinstra.dev 'cd ~/authentik && docker compose exec -T worker ak create_recovery_key 15 marcel' 2>/dev/null | sed -n 's#^/recovery#https://login.tuinstra.dev/recovery#p' | xargs open
   ```

3. Kies in de browser het tandwiel, Credentials, Inschrijven, Passkey. Doe dat
   twee keer, op twee plekken. De tweede is je reserve.
4. Bij verlies: verwijder daar ook de oude passkeys.
5. Log uit en log in met de passkey.

Het account `akadmin` maakt authentik zelf. Het krijgt geen passkey, zit niet in
de groep `megafoon` en is alleen via de server te gebruiken.

`verify.py` zet plaatjes van Gravatar uit. Het keurt af dat gebeurtenissen,
waarin het adres van een bezoeker staat, langer dan een jaar blijven. In de logs
staan alleen waarschuwingen en fouten, geen bezoeken.

## Iemand toegang geven of weghalen

| Wat je doet in authentik | Wat Megafoon merkt |
|---|---|
| In de groep `megafoon` zetten | Kan meteen inloggen |
| Account blokkeren | Krijgt direct bericht en sluit de sessie |
| Uitloggen, of een sessie verwijderen | Krijgt direct bericht en sluit de sessie |
| Uit de groep halen | **Geen bericht.** Nieuw inloggen kan niet meer, maar een open sessie merkt het pas als Megafoon het token ververst |

Moet iemand er meteen uit, haal hem dan uit de groep én verwijder zijn sessies.

## Een tool toevoegen

1. Kopieer `blueprints/megafoon.yaml` en verander naam, groep en adressen.
2. Geef het geheim en het adres door aan de `worker` in `compose.yml`.
3. Laat de koppeling tussen toepassing en groep staan. Zonder die koppeling mag
   elk account erin. `verify.py` keurt dat af.
4. Verwijs met `!KeyOf` naar het doel van een koppeling, niet met `!Find`.
   Met `!Find` werkt een bestand maar één keer.

## Hoe de inlogpagina eruitziet

Standaard is alles op `login.tuinstra.dev` van Tuinstra.DEV: donker, met het
gele blokje. Een tool hoeft daar niets voor te doen.

Een tool met een eigen gezicht heeft twee dingen nodig:

1. Een eigen inlogstroom in zijn blueprint, met dezelfde twee stappen als
   `passkey-login`, en `authentication_flow` bij de koppeling. Zie
   `megafoon-login`. `verify.py` controleert dat Megafoon hetzelfde vraagt als
   de standaard; zet een nieuwe tool daarbij.
2. Een blok in `login.css` met wat er anders is: naam, logo, kleuren, letters en
   beeld. Zet nieuwe bestanden in `assets/`. Die map is openbaar.

Goed om te weten:

- Na een wijziging in `login.css` draai je `verify.py`. Die zet hem erin.
- Wie al bij een andere tool is ingelogd, ziet de inlogpagina niet.
- De pagina "Je hebt geen toegang" is altijd die van Tuinstra.DEV. "Ander
  account gebruiken" logt uit en laat je opnieuw inloggen. Je komt dan op je
  overzicht uit, en niet meteen in de tool.
- Na een link om opnieuw binnen te komen zet authentik het stijlblad zelf uit,
  tot je weer met je passkey inlogt. Het logo en de achtergrond blijven.
- `login.css` leunt op namen binnen authentik. Bekijk de inlogpagina na elke
  update van authentik; gaat er iets mis, dan blijft inloggen gewoon werken.
- Een paar zinnen staan in `login.css`, omdat authentik daar geen Nederlands
  voor heeft.
- Het beeld van Megafoon is gemaakt van het inlogscherm in de repo `megafoon`.

## Updaten

Kijk minstens elke maand, en meteen bij een beveiligingsmelding op
<https://github.com/goauthentik/authentik/security/advisories>. Sla geen
hoofdversie over.

1. Lees de release notes. Zet de nieuwe versie én digest in `compose.yml`.
2. Draai de lokale test, bekijk de inlogpagina's en maak een PR.
3. Maak op de server eerst een kopie, zie hieronder. **Authentik kan niet terug
   naar een oudere versie zonder die kopie.**
4. `docker compose pull`, `docker compose up -d --wait` en daarna `verify.py`.

Een nieuwe hoofdversie van PostgreSQL is apart werk: de bestanden zijn niet
uitwisselbaar. Dat gaat via kopie en terugzetten.

## Kopie maken en terugzetten

De kopie bevat alle accounts, sleutels en inlogpogingen. Bewaar hem met rechten
`0600` en gooi hem weg als hij niet meer nodig is, **uiterlijk na 30 dagen**. Dat
belooft de privacypagina van Megafoon, en niets doet het vanzelf.

```bash
umask 077
docker compose stop server worker
docker compose exec -T db pg_dump -U authentik -Fc authentik > authentik.dump
docker compose run --rm --no-deps -T --entrypoint tar worker -C /data -cf - . > data.tar
docker compose up -d --wait
```

Terugzetten kan alleen in een **lege** installatie, met dezelfde `.env` en de
versie van toen:

```bash
docker compose up -d --wait db
docker compose exec -T db pg_restore -U authentik -d authentik --exit-on-error < authentik.dump
docker compose run --rm --no-deps -T --entrypoint tar worker -C /data -xf - < data.tar
docker compose up -d --wait
docker compose exec -T worker ak shell -c "$(cat verify.py)"
```

**Terugdraaien na een mislukte update:** controleer eerst dat `authentik.dump`
niet leeg is. Stop alles, verwijder de volumes met `docker compose down
--volumes`, zet de vorige versie in `compose.yml` en zet de kopie terug. Het
verwijderen is definitief, dus vraag vooraf akkoord.

## Verhuizen naar een andere server

1. Maak een kopie en laat `server` en `worker` daarna uit staan.
2. Breng de bestanden, de kopie en `.env` veilig over. `AUTHENTIK_SECRET_KEY`
   moet gelijk blijven. Pas alleen het netwerk en het subnet aan.
3. Zet terug, wacht op `VERIFY OK` en zet dan DNS om.
4. Ruim de oude installatie pas op als inloggen op het nieuwe adres werkt.

Het adres `login.tuinstra.dev` blijft gelijk. Passkeys horen bij dat adres.

## Storing

Niemand kan opnieuw inloggen; wie al binnen is in een tool, blijft binnen.

```bash
docker compose ps
docker compose logs --tail=100 server worker
```

## Back-up

Er is bewust nog geen automatische back-up, zolang er één gebruiker is. Gaat de
server verloren, dan maakt die een nieuw account met nieuwe passkeys. Tools
herkennen mensen aan een nummer uit deze database en zien dan een nieuw persoon.
Komt er een tweede gebruiker bij, regel dan eerst een dagelijkse kopie buiten de
server. Voor een update maak je altijd een kopie, zie hierboven.
