# Megafoon op Sanctuary

Elke stap op een server vraagt vooraf akkoord van Marcel. De opdrachten vragen om
het sudo-wachtwoord van Sanctuary, dus Marcel start ze zelf.

## Wat er staat

| Onderdeel | Bereikbaar voor | Grens geheugen |
|---|---|---|
| `web`: voorpagina en app | alleen de proxy | 192 MiB |
| `worker`: plaatst posts | niemand | 128 MiB |
| `render`: tekent beelden, zonder internet | alleen de worker | 550 MiB |

- Adres: `megafoon.tuinstra.dev`. Geen enkele container heeft een hostpoort.
- Bestanden: `/opt/tuinstra/megafoon`. Geheimen: `/etc/tuinstra/megafoon`, alleen
  leesbaar voor root. Database en beelden: `/var/lib/tuinstra/megafoon/data`.
- `/usr/local/sbin/tuinstra-megafoon` zet een versie neer en draait terug.
- De rol verandert niets aan Docker, het systeemlogboek of de andere sites.

### De proxy

Op Sanctuary draait Nginx Proxy Manager. Megafoon en de login hebben daar een
eigen bestand, in `data/nginx/custom/tuinstra/`. **Maak voor deze twee adressen
geen "Proxy Host" in de schermen:** die wint van ons bestand en schrijft van elke
bezoeker het IP-adres op. `verify` en `deploy` keuren dat af.

De proxy zit met elk van de twee in een eigen netwerk: `megafoon-edge` en
`authentik-edge`. De rol regelt dat. Wordt de container van de proxy ooit opnieuw
gemaakt, dan is hij die netwerken kwijt en is geen van beide adressen bereikbaar.
Draai dan `login-proxy` en `deploy` opnieuw. Zo voorkom je het: zet de netwerken in het
Compose-bestand van de proxy, nadat ze zijn gemaakt.

```yaml
services:
  npm:
    networks:
      default: {}
      megafoon-edge: { gw_priority: -1 }
      authentik-edge: { gw_priority: -1 }
networks:
  megafoon-edge: { external: true }
  authentik-edge: { external: true }
```

### Als Megafoon niet antwoordt

Dan laat de proxy zelf een pagina zien: "Megafoon is even stil." Dat gebeurt ook
even bij elke uitrol, en als de proxy het netwerk kwijt is. De pagina kijkt elke 15
seconden of Megafoon er weer is.

- Het is één bestand zonder iets erbuiten:
  `infra/ansible/roles/production_megafoon/files/megafoon-plat.html`. `deploy` zet het
  naast het bestand van de site in de proxy, en `verify` vergelijkt het.
- De status is altijd 503, dus niemand bewaart de pagina of zet hem in een
  zoekmachine. Vraagt de app om gegevens, dan komt er een korte melding in JSON en
  nooit een webpagina.
- Een fout die Megafoon zelf geeft, blijft zoals Megafoon hem geeft.
- De login en alle andere sites houden hun eigen foutpagina.

Verander je iets aan de rol `sanctuary_proxy_site`, draai dan de proef met een
nagebouwde Sanctuary en de echte Nginx Proxy Manager. Die draait helemaal in Docker
op je eigen computer en duurt ongeveer twee minuten:

```bash
python3 scripts/sanctuary-proxy-local-test.py
```

## Voor het eerst neerzetten

1. **DNS.** Laat `login.tuinstra.dev` en `megafoon.tuinstra.dev` naar hetzelfde
   adres wijzen als `sanctuary.tuinstra.dev`.
2. **Certificaten.** Maak in Nginx Proxy Manager, bij SSL Certificates, voor elk
   adres een certificaat van Let's Encrypt. Zet de twee nummers in
   `infra/ansible/sanctuary/inventory.yml`, bijvoorbeeld `npm-59`, in een PR. In de
   schermen lijken ze daarna ongebruikt. Verwijder ze niet: dan werkt dat adres
   niet meer. De andere sites merken er niets van.
3. **De login.** `./scripts/production-megafoon login-proxy` maakt het netwerk en
   opent het adres. Zet daarna authentik neer, zie [authentik](authentik.md), en
   controleer met `./scripts/production-megafoon login-proxy-verify`.
4. **De images.** Ze staan privé bij GitHub. Wil je een nieuwere versie, zie dan
   [hieronder](#een-nieuwe-versie). Op Sanctuary staat al een
   login bij GitHub die ze mag lezen. Zet daar (na stap 5) een kopie van neer die
   alleen root kan lezen:

   ```bash
   sudo install -d -m 0700 /etc/tuinstra/megafoon/docker-config
   sudo install -m 0600 -o root -g root ~/.docker/config.json /etc/tuinstra/megafoon/docker-config/config.json
   ```

   Verloopt het token of krijgt Sanctuary een nieuwe login, doe dit dan opnieuw.
5. **Het gedeelde geheim.** Dit is `MEGAFOON_OIDC_CLIENT_SECRET` van authentik. Zet
   het in `/etc/tuinstra/megafoon/oidc-client-secret`, van root en met rechten
   `0600`. Zo gaat het van het ene bestand naar het andere zonder dat het op het
   scherm komt:

   ```bash
   sudo sh -c 'umask 077; sed -n "s/^MEGAFOON_OIDC_CLIENT_SECRET=//p" /home/mtuinstra/authentik/.env > /etc/tuinstra/megafoon/oidc-client-secret'
   ```

   Toon het niet en zet het niet in een chat. Bestaat de map nog niet,
   draai dan eerst `deploy`: die maakt haar en stopt daarna vanzelf.
6. **Megafoon.**

   ```bash
   ./scripts/production-megafoon deploy
   ./scripts/production-megafoon verify
   ```

7. **Het project inlezen**, één keer, op de server:

   ```bash
   sudo docker compose --project-name megafoon --project-directory /opt/tuinstra/megafoon \
     --file /opt/tuinstra/megafoon/compose.yml run --rm cli project projectdata/<map>
   ```

Zolang de certificaten leeg zijn, weigert de rol. `deploy` mag je
herhalen; is er niets nieuw, dan verandert er niets.

## Een nieuwe versie

Sla de images op vanaf `main` van `megafoon`:

```bash
gh workflow run publish.yml --ref main --repo Tuinstra-DEV/megafoon
```

Zet de twee regels uit de samenvatting van die taak in
`infra/ansible/roles/production_megafoon/defaults/main.yml`, in een PR, en draai
daarna `deploy`. Dan gebeurt dit:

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
Open daarna de app en kies **Nakijken**. Je loopt per post na of hij al op
Instagram staat, en pas als dat klaar is, kan plaatsen weer aan. De vervangen
database blijft nog hoogstens 30 dagen bewaard als `app.db.replaced-…`.

Je kunt één versie terug. Zet daarna ook de digests in deze repository terug,
anders zet de volgende `deploy` de nieuwe versie weer neer.

## Wat de privacypagina belooft

Verander je hier iets, verander dan ook die tekst.

| Belofte | Waar geregeld | Wie het controleert |
|---|---|---|
| Geen bezoekerslogboek, en geen IP-adres in een storingsmelding | De proxy schrijft voor beide adressen niets op, ook geen fouten. Megafoon krijgt het adres van een bezoeker niet te zien | `verify`, `login-proxy-verify` |
| Een kopie van de database is na hoogstens 30 dagen weg | `megafoon-copies.timer`, elke nacht | `verify` |
| Een kopie van de login is na hoogstens 30 dagen weg | met de hand, zie [authentik](authentik.md#kopie-maken-en-terugzetten) | niemand |
| Inlogpogingen zijn na een jaar weg | instelling van authentik | `verify.py` van authentik |

De prijs: laat de proxy zien dat Megafoon stil is, dan staat de reden niet in zijn logs.
Kijk dan bij Megafoon zelf, of vraag het de proxy:

```bash
docker exec nginx-proxy-manager curl -sS http://megafoon:3000/healthz
```

Mislukt een verbinding voordat duidelijk is voor welk adres die was, dan kan nginx
dat nog melden in het algemene logboek van de proxy. Daar staat niet bij dat het om
Megafoon ging.

## Bij een storing

```bash
sudo docker compose --project-name megafoon --project-directory /opt/tuinstra/megafoon ps
sudo docker logs --since 1h megafoon-web-1
```

## Back-up

Er is bewust geen nachtelijke back-up. De kopie bij een update is er om terug te
draaien en staat op dezelfde server.
