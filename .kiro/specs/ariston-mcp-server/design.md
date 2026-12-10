# Conception – Serveur MCP chauffe-eau Ariston

Ce document décrit comment satisfaire `requirements.md`. L'API est décrite dans `api-notes.md`.

## 1. Vue d'ensemble

```mermaid
flowchart LR
    A[Assistant / mcp-chat] -- stdio ou HTTP --> S[ariston_mcp<br/>MCPServer]
    S --> T[tools: get_status, set_manual_mode]
    T --> V[service.py: lecture, validation, plan d'écriture]
    V --> C[AristonClient<br/>httpx async]
    C -- HTTPS --> P[(www.ariston-net.remotethermo.com/api/v2)]
    T --> G[WriteGate: aperçu / confirmation / relecture]
    G --> U[(audit.jsonl)]
```

Principes repris du serveur Salfeld :
- Tous les chemins et corps du portail dans un seul module (`endpoints.py`).
- Lecture tolérante (modèles qui gardent les champs inconnus), écriture stricte : validée, confirmée, relue.
- Aucun secret en sortie.

## 2. Réutilisation du code du serveur Salfeld

Pièces déjà écrites et testées, sans rien de propre à Salfeld : masquage des secrets dans les journaux (`logging_setup`), journal d'audit (`safety/audit`), garde d'écriture (`safety/write_gate`), jeton Bearer et règle d'exposition (`http_app`), espacement des requêtes (`portal/pacing`), compteur d'appels (`portal/callcount`), trace des appels (`portal/trace`).

| Option | Coût | Inconvénient |
|---|---|---|
| **A. Importer depuis `salfeld_mcp`** | aucun refactoring | le serveur de chauffe-eau dépend du paquet Salfeld ; les journaux portent le nom `salfeld_mcp` |
| **B. Extraire un paquet commun `mcp_kit`** *(recommandé)* | déplacer ~8 modules et leurs imports, tests existants conservés | un refactoring du code qui marche, à faire avant d'écrire le nouveau serveur |
| **C. Copier** | rapide | deux copies qui divergent ; chaque correction de sécurité est à faire deux fois |

Recommandation : **B**, parce que le jeton, l'audit et la garde d'écriture sont des fonctions de sécurité qu'on ne veut pas maintenir en double. Le risque est limité par les 588 tests existants, qui doivent tous continuer à passer.

## 3. Structure (avec l'option B)

```
src/
├── mcp_kit/                 # (option B) pièces communes extraites de salfeld_mcp
└── ariston_mcp/
    ├── config.py            # ARISTON_USER, ARISTON_PASSWORD, ARISTON_GATEWAY_ID, transport, trace
    ├── endpoints.py         # chemins et corps du portail (seul endroit)
    ├── models.py            # MainData (mode, heatReq, avShw), ShowersData (reqShw, maxReqShw)
    ├── client.py            # AristonClient : connexion, session, 401, 429, espacement, trace
    ├── service.py           # get_status(), plan_manual_mode(), apply, relecture
    ├── tools.py             # get_status, set_manual_mode
    ├── server.py            # MCPServer, arguments (--transport, --trace…), main()
    └── prompt.fr.md         # prompt système pour mcp-chat (livré avec le paquet)
```

## 4. Composants

### 4.1 `AristonClient`
- Connexion au premier appel : `POST accounts/login` → `token` → en-tête `ar.authToken` sur les requêtes suivantes, cookies conservés (comme le script de l'utilisateur).
- Même politique que le client Salfeld : un verrou (une requête à la fois), délais d'expiration, 2 nouveaux essais sur les erreurs réseau et 5xx pour les `GET` seulement, nouvel essai sur 429 y compris pour les écritures (rien n'a été pris en compte), un seul rejeu après reconnexion sur 401, jamais de rejeu d'une écriture après erreur réseau ou 5xx.
- `User-Agent` honnête. Si la lecture de vérification montre que le portail le refuse, on le décide avec l'utilisateur.
- Découverte de la passerelle : `ARISTON_GATEWAY_ID` s'il est donné, sinon `GET velis/plants` une fois par session ; une installation = on la prend, plusieurs = erreur qui les liste, aucune = erreur.

### 4.2 `get_status`
- Une requête : `GET velis/medPlantData/{gw}`.
- Résultat :
```json
{"mode": {"name": "MANUAL", "code": 1}, "heating": false, "showers_ready": 3}
```
- Code de mode inconnu : `{"name": "unknown", "code": 8}`. Champ manquant : erreur `endpoint + champ`.

### 4.3 `set_manual_mode(showers, confirm=False)`
1. Valider `showers` (entier ≥ 1) ; lire `medPlantData` (mode) et `plantData` (`reqShw`, `maxReqShw`) ; refuser si `showers > maxReqShw`, avec la plage.
2. Construire le plan : `before = {mode, showers_requested}`, `after = {mode: MANUAL, showers_requested: n}`, avertissement énergie.
3. Sans `confirm` : aperçu, aucune écriture, aucune ligne d'audit.
4. Avec `confirm` : si le mode n'est pas déjà manuel, `POST …/mode {old, new: 1}` ; puis si `reqShw` diffère, `POST …/showers {old, new: n}`. Rien à écrire = « inchangé ».
5. Relecture (jusqu'à 3 fois, 2 s d'écart) jusqu'à voir mode et douches demandées corrects ; sinon `pending`.
6. Échec de la 2ᵉ écriture après la 1ʳᵉ : l'erreur indique ce qui est déjà appliqué (mode manuel) et l'état relu. L'audit enregistre les deux écritures séparément.

Le plan réutilise la garde d'écriture du serveur Salfeld (aperçu, application, relecture, `pending`, audit).

### 4.4 Sécurité et exposition
Identique au serveur Salfeld : stdio par défaut ; HTTP sur `127.0.0.1` ; jeton obligatoire hors boucle locale ; comparaison en temps constant ; aucun secret dans les journaux ; `--trace` ; `ARISTON_READ_ONLY`.

## 4.5 Serveurs découverts à l'exécution

`mcp_kit.discovery` lit le groupe d'entry points `mcp_kit.servers` : chaque entrée donne un module (`salfeld_mcp.server:main`), le **nom** du serveur est son paquet de premier niveau, sa commande `python -m <module>`, sa description la première ligne de la docstring du paquet, son prompt le fichier `prompt.<langue>.md` du paquet. `mcp_kit.ports.allocate_ports(noms)` attribue `8100 + crc32(nom) % 900` (port stable), saute les ports occupés (test de liaison) et lève `NoFreePortError` s'il n'y en a plus. `home_mcp` (`home-mcp`, `home-chat`, `build_prompt`) ne fait qu'orchestrer ce qui est découvert ; `mcp_chat` résout les conflits de noms d'outils à la connexion (`<serveur>_<outil>` seulement en cas de doublon) et remplace `{{tool:nom}}` / `{{tool:serveur:nom}}` dans les prompts. Rejeté : table `SERVERS`/`PREFIXES` dans `home_mcp`, options `--<serveur>-port`, `prompts/maison.fr.md` figé.

## 5. Risques

| Risque | Mesure |
|---|---|
| API non officielle, champs différents sur votre modèle | Lecture seule d'abord, modèles tolérants, erreurs qui nomment le champ |
| Le portail refuse un `User-Agent` honnête | Lecture de vérification avant de coder le reste ; décision avec l'utilisateur |
| Une écriture sur 2 réussit (mode manuel, mais douches inchangées) | Ordre fixe, erreur explicite, état relu, audit des deux |
| Chauffer trop consomme de l'énergie | Plafond `maxReqShw` du portail, aperçu avec rappel, confirmation |
| Un petit modèle confirme tout seul | Même parade que Salfeld : `mcp-chat --approval confirm-flag` |
| Limitation de débit (429) | Espacement + attente + un seul appel de lecture pour `get_status` |
| Après `set_manual_mode`, personne ne revient en programme | Point à confirmer : outil `set_program_mode` ou automatisation externe |
