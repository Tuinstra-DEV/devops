# Megafoon op tuinstra-prod-01

> **Niet gebruiken.** Megafoon komt op Sanctuary (besluit Marcel, 25 december
> 2026). De rol hieronder is nog voor `prod01` gemaakt en weigert daar nu te
> draaien. Hij wordt omgebouwd; daarna wordt dit draaiboek herschreven.

Elke stap op een server vraagt vooraf akkoord van Marcel. Dit draaiboek volgt
dat van [Umami](umami-production.md).

## Wat er staat

| Onderdeel | Bereikbaar voor | Grens geheugen |
|---|---|---|
| `web`: voorpagina en app | alleen Caddy | 192 MiB |
| `worker`: plaatst posts | niemand | 128 MiB |
| `render`: tekent beelden, zonder internet | alleen de worker | 550 MiB |

- Adres: `megafoon.tuinstra.dev`. Geen enkele container heeft een hostpoort.
- Bestanden: `/var/www/megafoon`. Geheimen: `/etc/tuinstra/megafoon`, alleen
  leesbaar voor root. Database en beelden: `/var/lib/tuinstra/megafoon/data`.
- `/usr/local/sbin/tuinstra-megafoon` zet een versie neer en draait terug.

## Wat er vooraf moet zijn

1. **Beide images zijn gepubliceerd.** Zet ze met hun `sha256`-digest in
   `infra/ansible/roles/production_megafoon/defaults/main.yml`, in een PR.
   Zolang die leeg zijn, weigert de rol.
2. **Zijn de images privé?** Zet dan op de server een Docker-login die alleen
   images mag lezen, in `/etc/tuinstra/megafoon/docker-config/config.json`, van
   root en met rechten `0600`.
3. **De login draait** op `login.tuinstra.dev`, zie [authentik](authentik.md).
4. **Het gedeelde geheim staat klaar.** Dit is `MEGAFOON_OIDC_CLIENT_SECRET` van
   authentik. Zet het in `/etc/tuinstra/megafoon/oidc-client-secret`, van root en
   met rechten `0600`. Toon het niet en zet het niet in een chat. Bestaat de map
   nog niet, draai dan eerst `deploy`: die maakt haar en stopt daarna vanzelf.
5. **DNS** van `megafoon.tuinstra.dev` wijst naar deze server.

## Installeren en controleren

```bash
./scripts/production-megafoon deploy
./scripts/production-megafoon verify
```

`deploy` mag je herhalen; is er niets nieuw, dan verandert er niets. Het adres
gaat pas open als Megafoon gezond draait.

De eerste keer lees je daarna op de server het project in:

```bash
sudo docker compose --project-name megafoon --project-directory /var/www/megafoon \
  --file /var/www/megafoon/compose.yml run --rm cli project projectdata/<map>
```

**De eerste keer verandert er ook iets voor de rest van deze server.** Dit
gebeurt bij de eerstvolgende uitrol, ook als dat die van Umami is:

- Caddy start één keer opnieuw. Alle sites zijn dan een paar seconden weg, en de
  oude logs van Caddy verdwijnen.
- Het systeemlogboek gooit alles weg wat ouder is dan 29 dagen. Dat is
  definitief. Wil je iets bewaren, kopieer het dan vooraf.

## Een nieuwe versie

Zet de twee nieuwe digests in de defaults van de rol, en draai `deploy`. Dan
gebeurt dit:

1. De images worden opgehaald. Lukt dat niet, dan verandert er niets.
2. Web en worker stoppen. De worker krijgt 50 seconden om af te maken waar hij
   mee bezig is.
3. De database wordt bijgewerkt. Megafoon maakt eerst zelf een kopie.
4. De nieuwe versie start en moet even gezond blijven.

Gaat het mis, dan komt de vorige versie vanzelf terug en eindigt de opdracht met
`result=reverted`. Bij `result=down` ligt Megafoon stil, omdat de vorige versie de
gewijzigde database niet meer kan lezen. Zet dan de kopie terug, zie hieronder.

## Terugdraaien

Op de server:

```bash
sudo tuinstra-megafoon rollback
```

Weigert hij omdat de database te nieuw is, dan helpt alleen de kopie van vóór de
update:

```bash
sudo tuinstra-megafoon rollback --restore-copy
```

**Alles wat na die kopie is gemaakt, is daarna weg uit de app.** Ook staat
plaatsen uit en zijn alle akkoorden weg, zodat er nooit iets dubbel online gaat.
Kijk eerst op de kanalen wat er al staat, en zet plaatsen daarna in de app weer
aan. De vervangen database blijft nog hoogstens 30 dagen bewaard als
`app.db.replaced-…`.

Je kunt één versie terug. Zet daarna ook de digests in deze repository terug,
anders zet de volgende `deploy` de nieuwe versie weer neer.

## Wat we hoe lang bewaren

De privacypagina belooft dit. Verander je hier iets, verander dan ook die tekst.

| Wat | Hoelang | Waar geregeld |
|---|---|---|
| Storingsmeldingen, zonder gegevens over de bezoeker | hoogstens 30 dagen | `production_log_max_days`, `production_caddy_log_visitors` |
| Kopie van de database rond een update | hoogstens 30 dagen | `megafoon-copies.timer`, elke nacht |

`verify` keurt af als een van beide niet meer klopt.

## Bij een storing

```bash
sudo tuinstra-compose-deploy status megafoon
sudo journalctl CONTAINER_NAME=megafoon-web-1 --since -1h
```

## Back-up

Er is bewust nog geen nachtelijke back-up. De kopie bij een update is er om
terug te draaien en staat op dezelfde server.
