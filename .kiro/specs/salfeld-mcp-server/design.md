# Conception – Serveur MCP Salfeld Child Control

Ce document décrit comment satisfaire `requirements.md`. Les détails du protocole du portail sont dans `api-notes.md`.

## 1. Vue d'ensemble

Le serveur est un processus Python local, lancé par le client MCP en stdio. Il se connecte au portail avec les identifiants du parent, puis expose des outils MCP qui traduisent chaque appel en requêtes HTTP vers `https://portal.salfeld.net/api/`.

```mermaid
flowchart LR
    A[Assistant IA / client MCP] -- stdio, JSON-RPC --> S[salfeld_mcp<br/>MCPServer]
    S --> T[tools/ lecture et écriture]
    T --> V[services/ logique métier]
    V --> C[PortalClient<br/>httpx async]
    C -- HTTPS --> P[(portal.salfeld.net/api)]
    T --> G[WriteGate<br/>aperçu / confirmation]
    G --> U[(audit.jsonl)]
```

Principes directeurs :
- **Un seul point de contact avec le portail** : `PortalClient` et le module `endpoints.py`. Si Salfeld change l'API, seuls ces deux modules et les modèles de réponse changent (exigence 9.1).
- **Tolérant à la lecture, strict à l'écriture** : les réponses du portail sont lues avec des modèles permissifs, tandis que toute écriture est validée avant l'appel, confirmée, puis relue.
- **Aucun secret en sortie** : les identifiants ne quittent jamais `config.py` et `PortalClient`.

## 2. Pile technique

| Besoin | Choix | Raison |
|---|---|---|
| Langage et outillage | Python 3.11, `uv` (`/kiro/.local/bin/uv`) | Décision utilisateur |
| Serveur MCP | SDK officiel `mcp` 2.x (classe `MCPServer`, ex-`FastMCP`, import `mcp.server.mcpserver`) | Définition d'outils par annotations de type, annotations `readOnlyHint`. Constaté à l'installation : en 2.x, `mcp.server.fastmcp` n'existe plus. |
| HTTP | `httpx` (async) | Délais d'expiration, tests simulables |
| Modèles | `pydantic` v2 | Validation des entrées d'outils et des réponses |
| `.env` | `python-dotenv` | Exigence 1.1 |
| Tests | `pytest`, `pytest-asyncio`, `respx` | HTTP simulé (exigence 11.1) |
| Qualité | `ruff` | Lint et formatage |

Les versions exactes sont figées dans `uv.lock` ; `pyproject.toml` utilise des bornes serrées. Aucune dépendance au-delà de cette liste sans raison documentée.

## 3. Structure du projet

```
/workspace
├── pyproject.toml            # script d'entrée: salfeld-mcp = salfeld_mcp.server:main
├── uv.lock
├── README.md
├── .env.example
├── .gitignore                # .env, .venv, audit.jsonl, __pycache__
├── src/salfeld_mcp/
│   ├── __init__.py
│   ├── server.py             # création MCPServer, enregistrement des outils, main()
│   ├── config.py             # Settings (env + .env), validation, masquage
│   ├── errors.py             # hiérarchie d'erreurs
│   ├── logging_setup.py      # journaux sur stderr, filtre de secrets
│   ├── portal/
│   │   ├── client.py         # PortalClient: session, retries, 401, sérialisation
│   │   ├── endpoints.py      # chemins et fabriques de charges utiles (seul endroit)
│   │   ├── models.py         # modèles pydantic des réponses (extra="allow")
│   │   └── codes.py          # kind / optType -> AccessLevel, avec repli « inconnu »
│   ├── services/
│   │   ├── devices.py        # liste, résolution nom/id
│   │   ├── status.py         # état d'un appareil
│   │   ├── reports.py        # totaux, usage par app, historique
│   │   ├── rules.py          # apps, Autorisé PLUS, liste web, limites
│   │   ├── requests_.py      # demandes de l'enfant, codes temps
│   │   └── actions.py        # opérations d'écriture (sans confirmation, pures)
│   ├── safety/
│   │   ├── write_gate.py     # aperçu / confirmation / relecture
│   │   ├── validation.py     # minutes, dates, domaines, fuseau horaire
│   │   └── audit.py          # journal JSONL en ajout seul
│   ├── format.py             # durées lisibles, sentinelle 2017-01-01
│   └── tools/
│       ├── read_tools.py     # outils en lecture
│       └── write_tools.py    # outils d'écriture (non enregistrés en mode lecture seule)
└── tests/
    ├── unit/
    └── live/                 # SALFELD_LIVE=1
```

## 4. Composants

### 4.1 `config.py`

`Settings` est construit une fois au démarrage :

| Variable | Défaut | Rôle |
|---|---|---|
| `SALFELD_EMAIL` | obligatoire | Identifiant de connexion |
| `SALFELD_PASSWORD` | obligatoire | Mot de passe |
| `SALFELD_BASE_URL` | `https://portal.salfeld.net/api/` | Surchargeable pour les tests |
| `SALFELD_TIMEZONE` | fuseau local du serveur | Interprétation des heures de fin (exigence 7.5) |
| `SALFELD_READ_ONLY` | `false` | Si `true`, `write_tools` n'est pas enregistré (exigence 8.4) |
| `SALFELD_AUDIT_LOG` | `~/.local/state/salfeld-mcp/audit.jsonl` | Chemin du journal d'audit |
| `SALFELD_LOG_LEVEL` | `INFO` | Niveau des journaux (stderr) |

Chargement : variables d'environnement d'abord, puis `.env` dans le répertoire courant pour les valeurs manquantes. L'absence d'une variable obligatoire lève `ConfigError("SALFELD_PASSWORD manquant")` sans afficher de valeur (1.2). `Settings.__repr__` masque l'e-mail et le mot de passe.

### 4.2 `portal/client.py` – `PortalClient`

Responsabilités : session, requêtes, tolérance aux pannes.

- **Connexion paresseuse** : la première requête déclenche `POST login` avec `browsertime` calculé dans le fuseau configuré. `sessionID` est conservé en mémoire, jamais journalisé (1.3, 1.6).
- **Sérialisation** : un `asyncio.Lock` garantit une requête à la fois (9.4).
- **En-têtes** : `X-sessionId` toujours ; `X-pcId` quand un appareil est fourni ; `User-Agent: salfeld-mcp/<version> (unofficial)` (9.5).
- **Délais** : connexion 10 s, lecture 30 s (9.3).
- **Nouvelles tentatives** : GET idempotents, 2 essais (0,5 s puis 1,5 s) sur erreurs réseau et 5xx. Aucune sur erreur réseau ou 5xx pour les POST (9.3), car l'écriture a pu être appliquée. **HTTP 429**, pour GET comme POST : jusqu'à 3 nouveaux essais après 2 s, 5 s, 10 s (ou `Retry-After`, plafonné à 30 s), car le portail n'a pas pris la demande en compte.
- **401** : si l'en-tête `X-Mfa-Required: 1` est présent, lever `MfaRequiredError` (1.5). Sinon : se reconnecter une fois et rejouer la requête une fois (1.4). Un second 401 lève `AuthError`.
- **Arrêt** : `aclose()` appelle `POST login/logout` au mieux et ne lève jamais d'exception (1.7).
- **Formes inattendues** : les méthodes typées valident via les modèles ; un champ manquant lève `UnexpectedResponseError(endpoint, field)` (9.2).

Interface publique (exemple) :

```python
class PortalClient:
    async def get(self, path: str, *, device_id: str | None = None, params: dict | None = None) -> Any
    async def post(self, path: str, body: dict, *, device_id: str | None = None) -> Any
    async def aclose(self) -> None
```

### 4.3 `portal/endpoints.py`

Contient uniquement des chemins et des fonctions qui fabriquent les corps de requête. Exemple :

```python
LOGIN = "login"
DEVICES = "service/devices"
STATUS_INFO = "cbsync/v2/statusinfo"


def total_period(d_from: date, d_to: date) -> str: ...
def usage_by_dates(d_from: date, d_to: date, n: int = 0) -> str: ...
def extension_body(minutes: int) -> dict:
    return {"extTime": minutes}


def until_body(action: UntilAction, until: datetime, keep_allowed_plus: bool) -> dict: ...
```

Aucune autre partie du code ne contient de chaîne de chemin du portail.

### 4.4 `portal/models.py` et `portal/codes.py`

- Modèles pydantic avec `model_config = ConfigDict(extra="allow")` pour tolérer les champs nouveaux. Seuls les champs que nous utilisons sont obligatoires.
- `codes.py` convertit les codes numériques (`kind`, `optType`, `listKind`, `untilAction`) en énumérations. Un code non répertorié devient `AccessLevel.UNKNOWN` avec la valeur brute conservée (5.5).
- Les tables de correspondance seront remplies pendant la tâche de découverte des codes (section 9) et couvertes par des tests.

### 4.5 `services/devices.py` – résolution des appareils

`resolve(device: str | None) -> Device` :
1. Charger la liste en direct (mise en cache pour la durée d'un appel d'outil seulement, pas de cache entre appels, 2.5).
2. `device` absent : un seul appareil → le retenir ; sinon `AmbiguousDeviceError` avec la liste (2.4).
3. Correspondance exacte sur l'identifiant, sinon sur le nom sans casse. Plusieurs noms identiques → `AmbiguousDeviceError` (2.3). Aucune correspondance → `DeviceNotFoundError` avec les noms disponibles.
4. Type Windows et outil réservé à Android → `UnsupportedDeviceError` (2.6).

### 4.6 `format.py`

- `humanize(seconds) -> "1 h 05 min"` ; chaque durée est renvoyée sous la forme `{"seconds": n, "text": "..."}` (3.2).
- `normalize_until(raw) -> None | datetime` : `2017-01-01 00:00:00` devient `None` (3.3).
- `is_stale(last_sync, now)` : vrai si plus de 24 h (3.4).

### 4.7 Sécurité des écritures

#### `safety/validation.py`
- `validate_extension(minutes)` : entier de 0 à 480, multiple de 5 (7.4). Règle de conception : tout se règle par pas de 5 minutes (aide commune `validate_duration_minutes`, réutilisée plus tard pour les limites par application), sauf les horaires bloqués des limites de l'appareil, par pas de 15 minutes (`BLOCKED_TIMES_STEP_MINUTES`, pour un futur outil d'écriture).
- `validate_until(dt, now)` : multiple de 5 minutes (secondes à 0), dans le futur et au plus 7 jours à l'avance (7.4). Les heures naïves sont interprétées dans `SALFELD_TIMEZONE` ; l'heure absolue résolue est répétée dans l'aperçu (7.5).
- `validate_domain(s)` : nom d'hôte valide (RFC 1123), minuscules, sans schéma ni chemin.
- `validate_range(d_from, d_to)` : dates ISO, `from ≤ to`, 31 jours au plus (4.5, 4.6).

#### `safety/write_gate.py`
Chaque outil d'écriture déclare trois fonctions : `read_current()`, `plan(args) -> Plan`, `apply(plan)`. Le décorateur `@write_tool` orchestre :

```mermaid
sequenceDiagram
    participant A as Assistant
    participant W as WriteGate
    participant S as services/actions
    participant P as Portail
    A->>W: set_extension(device, minutes, confirm=false)
    W->>S: validation + read_current()
    S->>P: GET état
    W-->>A: aperçu {appareil, avant, après, heure absolue, "relancer avec confirm=true"}
    A->>W: set_extension(device, minutes, confirm=true)
    W->>S: validation + apply(plan)
    S->>P: POST modification
    W->>S: relecture
    S->>P: GET/POST état
    W->>W: audit.append(...)
    W-->>A: {avant, après, synchronisé: oui/non}
```

Règles :
- Sans `confirm=true` : **aucun appel d'écriture**, seulement la lecture de l'état courant (7.2).
- Avec `confirm=true` : appliquer, relire, renvoyer avant et après (7.3).
- Si l'appareil est hors ligne ou si la relecture ne reflète pas encore le changement, le résultat contient `pending_sync: true` et un message explicatif (7.8). Les POST ne sont pas rejoués automatiquement.
- Chaque écriture exécutée est ajoutée à l'audit, même en cas d'échec (7.7).

#### `safety/audit.py`
Fichier JSONL en ajout seul, créé avec les droits `0600`, un enregistrement par ligne :
`{"ts", "tool", "device_id", "args", "result": "ok|error", "before", "after"}`. Une liste blanche de champs empêche toute fuite de secret (aucun en-tête, aucun corps de connexion).

### 4.8 Enregistrement des outils et mode lecture seule

`server.py` crée `MCPServer("salfeld")`, enregistre `read_tools` toujours, et `write_tools` seulement si `SALFELD_READ_ONLY` n'est pas vrai (8.4). Chaque outil porte des annotations : `readOnlyHint=True` en lecture ; `readOnlyHint=False, destructiveHint=False, idempotentHint=…` en écriture (7.6). Le client du portail est créé dans le cycle de vie (lifespan) du serveur et fermé à l'arrêt.

Aucun outil n'est défini pour les actions exclues de l'exigence 8 ; un test vérifie la liste exacte des outils enregistrés.

## 5. Catalogue des outils

Tous les outils prennent `device` (facultatif, voir 2.2 et 2.4). Les dates sont des chaînes ISO `YYYY-MM-DD`. Les arguments de plage s'appellent `date_from` et `date_to` (`from` est un mot réservé de Python). Les heures sont celles du fuseau `SALFELD_TIMEZONE`.

### Lecture (`readOnlyHint=true`)

| Outil | Arguments | Résultat | Exigence |
|---|---|---|---|
| `list_devices` | — | liste des appareils | 2.1 |
| `get_device_status` | `device?` | temps utilisé et restant, prolongation, blocage, dernière app, batterie, licence, dernière synchro, `stale` | 3 |
| `get_usage_totals` | `device?`, `date_from`, `date_to` | total appareil, Autorisé PLUS, itinérance | 4.1 |
| `get_app_usage` | `device?`, `date_from`, `date_to`, `limit?` | lignes `{name, package, time, relative_to_top_percent}` + `truncated` | 4.2, 4.7 |
| `get_usage_dates` | `device?` | dates avec données | 4.3 |
| `get_activity_history` | `device?`, `date_from`, `date_to`, `limit?` | entrées d'historique telles que le portail les envoie, plus `available` (apps, websites, blocked, portal). Pas de filtre `kind` tant que la forme des entrées n'est pas vérifiée avec de vraies données | 4.4 |
| `list_apps` | `device?`, `access_level?`, `name_contains?`, `limit?` | applications et niveaux d'accès | 5.1 |
| `list_allowed_plus` | `device?` | applications et sites Autorisé PLUS | 5.2 |
| `list_web_list` | `device?`, `access_level?`, `limit?` | entrées de la liste web | 5.3 |
| `get_device_limits` | `device?` | limites de durée (jour, semaine, mois, par jour) avec leur interrupteur `time_limits_active`, et plages bloquées, qui sont un réglage séparé non soumis à cet interrupteur | 5.4 |
| `list_requests` (reporté) | `device?` | demandes de prolongation et de déblocage ouvertes | 6.1 |
| `list_time_codes` (reporté) | `device?` | codes temps (TAN) | 6.2 |

### Écriture (`readOnlyHint=false`, toutes avec `confirm: bool = false`)

| Outil | Arguments | Effet | Idempotent |
|---|---|---|---|
| `set_extension` | `device?`, `minutes` (0–480), `confirm` | fixe la prolongation du jour par pas de 5 minutes (0 la retire). La valeur **remplace** l'ancienne (confirmé) : un seul `POST`. Elle est toujours envoyée sur confirmation, car la valeur lue peut retarder sur celle du portail | oui |
| `block_device_until` | `device?`, `until` (pas de 5 min), `allow_plus_apps?` | bloque jusqu'à l'heure donnée | oui |
| `disable_monitoring_until` | `device?`, `until` (pas de 5 min) | désactive Child Control jusqu'à l'heure donnée | oui |
| `cancel_block` | `device?`, `confirm` | annule un blocage ou une désactivation (`POST cbsettings {untilaction: 0}`, clé en minuscules comme le client web). Toujours envoyé sur confirmation, même si la lecture dit qu'il n'y a rien d'actif | oui |
| `sync_device` | `device?`, `confirm` | demande à l'appareil de se synchroniser maintenant (`action/SyncNowAsync`). Le résultat dit si une synchro plus récente est déjà visible, sinon `pending_sync` | oui |
| `set_web_entry` | `device?`, `domain`, `access_level` (`allowed`, `allowed_plus`, `blocked`), `confirm` | ajoute une entrée ou change son niveau. Une entrée existante est relue (`GET weblist/cbitem/{domaine}`), seul son niveau change, le reste est renvoyé tel quel. Aperçu avec avertissement si l'entrée a une limite de temps ou un groupe | oui |
| `remove_web_entry` | `device?`, `domain`, `confirm` | supprime une entrée (`DELETE weblist` avec le tableau des noms). Échoue sans rien écrire si le domaine n'est pas dans la liste | oui |
| `set_app_access_level` | `device?`, `app_name` (nom ou paquet), `access_level` (`allowed`, `allowed_plus`, `blocked`), `confirm` | modifie le niveau d'accès d'une application : relit l'objet (`GET applist/cbitem/{nom}`), ne change que le niveau, renvoie le tout (`POST applist/cb`). Refuse Child Control lui-même, les noms ambigus et toute discordance de paquet | oui |

Niveaux d'accès écrivables en v1 : `allowed`, `allowed_plus`, `blocked`. Les niveaux `time_limit` et `group` sont lisibles mais non écrivables (hors périmètre v1). Si le niveau Autorisé PLUS exige une sous-option, l'outil utilise l'option « toujours autorisé » par défaut et le dit dans l'aperçu.

## 6. Modèle d'erreurs

| Erreur | Cause | Message à l'assistant |
|---|---|---|
| `ConfigError` | variable manquante | nom de la variable, sans valeur |
| `AuthError` | identifiants refusés | « Connexion refusée », sans détail secret |
| `MfaRequiredError` | `X-Mfa-Required: 1` | « Compte avec MFA non pris en charge » |
| `DeviceNotFoundError` / `AmbiguousDeviceError` | résolution | liste des noms candidats |
| `UnsupportedDeviceError` | appareil Windows | « non pris en charge dans cette version » |
| `ValidationError` | entrée invalide | champ et règle violée, sans appel réseau |
| `UnexpectedResponseError` | forme inattendue | point d'accès et champ manquant |
| `PortalUnavailableError` | réseau, 5xx persistants | « portail indisponible, réessayez plus tard » |

Les erreurs sont converties en réponses d'outil avec `isError=true` et un texte court en français. Aucune trace d'appel avec des en-têtes n'est renvoyée.

## 7. Journalisation et confidentialité

- Journaux sur stderr uniquement (9.6). Format : horodatage, niveau, composant, message.
- Un filtre de journalisation remplace toute occurrence de l'e-mail, du mot de passe et de l'identifiant de session par `***` (1.6).
- Le niveau `DEBUG` n'imprime jamais les corps de requête de connexion ni les en-têtes.
- `.env` est exclu par `.gitignore` ; le README rappelle de ne jamais coller les identifiants dans une conversation.

## 8. Stratégie de test

### Tests unitaires (HTTP simulé avec `respx`)
- Client : connexion paresseuse, réutilisation de session, 401 puis reconnexion unique, MFA détectée, absence de nouvelle tentative sur POST, nouvelles tentatives sur GET, temporisation sur 429.
- Résolution des appareils : id, nom sans casse, ambiguïtés, appareil unique, Windows refusé.
- Validation : bornes de prolongation, heures de fin, domaines, plages de dates.
- `WriteGate` : aucun POST sans `confirm`, avant/après avec `confirm`, `pending_sync`, audit écrit, audit sans secret.
- Formatage : durées, sentinelle `2017-01-01`, obsolescence.
- Enregistrement : liste exacte des outils ; en mode lecture seule, aucun outil d'écriture ; aucun outil exclu.
- Codes : codes connus et inconnus.
- Journalisation : un secret placé dans un message est masqué.

### Tests en direct (`SALFELD_LIVE=1`)
- Lecture seule sur le compte de test : liste des appareils, état, totaux du jour, listes d'applications et de sites.
- Écritures seulement avec `SALFELD_LIVE_WRITE=1`, avec restauration (prolongation remise à 0, blocage annulé, entrée web retirée) et dans un bloc `finally`.
- Le test en direct d'écriture n'est lancé qu'après accord explicite de l'utilisateur, puisque l'appareil de test est un vrai téléphone.

### Qualité
`ruff check`, `ruff format --check` et `pytest` doivent passer avant chaque étape terminée.

## 9. Risques et points à confirmer

| Risque ou inconnue | Mesure |
|---|---|
| API non documentée, changeable à tout moment | Module unique, tests en direct réguliers, erreurs explicites (9.1, 9.2) |
| Fuseau horaire de `untilDateTime` (heure du navigateur ou de l'appareil ?) | Vérifier avec un blocage de courte durée sur l'appareil de test, après accord ; documenter le résultat |
| Clés `cbsettings` des limites | Tâche de découverte : lire le client, puis `GET cbsettings?key=…` en lecture seule |
| Codes `kind` / `optType` | Croiser les valeurs observées avec les libellés de l'interface sur l'appareil de test |
| Forme des écritures de niveau d'accès et de liste web | Lire le client ; essai réversible sur l'appareil de test avec accord explicite ; l'outil reste désactivé tant que la forme n'est pas confirmée |
| Signification de `{n}` dans `bydatesall` | Comparer des résultats avec différentes valeurs, en lecture seule |
| Durée de vie de la session | Mesurer ; la reconnexion automatique couvre le cas |
| Limitation de débit | Une requête à la fois, temporisation sur 429 |
| Conditions d'utilisation de Salfeld pour un accès automatisé | Mentionné dans le README ; usage personnel avec son propre compte |

## 10. Ordre de livraison

1. Socle : projet `uv`, configuration, journaux, `.gitignore`, `.env.example`.
2. Client du portail et modèles, avec tests simulés.
3. Appareils et état (premiers outils de lecture, test en direct).
4. Rapports d'utilisation.
5. Règles : applications, Autorisé PLUS, liste web, limites (après la découverte des clés et des codes).
6. Demandes et codes temps (reporté à une version ultérieure).
7. Garde d'écriture, validation, audit.
8. Outils d'écriture, un par un, avec essai en direct réversible.
9. README, exemple de configuration MCP, vérifications finales.


## 11. Extension : transport HTTP et agent Strands

### 11.1 Transport Streamable HTTP (exigence 12)

- `salfeld-mcp` reçoit `--transport {stdio,streamable-http}` (défaut `stdio`), `--host` (défaut `127.0.0.1`) et `--port` (défaut `8000`). Les variables `SALFELD_MCP_TRANSPORT`, `SALFELD_MCP_HOST` et `SALFELD_MCP_PORT` donnent les mêmes réglages.
- En HTTP, `main()` construit l'application Starlette du serveur (`MCPServer.streamable_http_app()`), l'entoure d'un middleware `BearerAuth`, puis la sert avec Uvicorn. Le chemin est `/mcp`. Le mode sans état convient : le client Salfeld garde sa session en mémoire du processus.
- `BearerAuth` est un middleware ASGI : il compare l'en-tête `Authorization` au jeton avec `hmac.compare_digest` et répond 401 sinon. Il est actif dès que `SALFELD_MCP_TOKEN` est défini.
- Règle de démarrage : hôte hors boucle locale (`127.0.0.1`, `::1`, `localhost`) sans jeton = refus avec un message clair. Hôte en boucle locale sans jeton = démarrage autorisé avec un avertissement, puisque seuls les processus de la machine peuvent s'y connecter.
- Le jeton rejoint la liste des secrets masqués par le filtre de journalisation.
- À vérifier à l'implémentation : l'API exacte de `MCPServer` en 2.x pour obtenir l'application ASGI et régler la protection contre le rebond DNS (`TransportSecuritySettings`) selon l'hôte.

### 11.2 Agent générique `mcp-chat` (exigences 13 à 16)

Nouveau paquet `mcp_chat`, à côté de `salfeld_mcp`, dans `src/`. Il n'importe rien de `salfeld_mcp` et ne contient aucune mention de Salfeld : on peut le déplacer dans un autre dépôt tel quel. Ses dépendances (`strands-agents[openai]`) sont des dépendances normales du projet, sans extra (décision de l'utilisateur).

```
src/mcp_chat/
├── __init__.py        # coupe OpenTelemetry avant tout import de Strands
├── config.py          # ChatSettings: URL MCP, jeton, URL LLM, modèle, clé, prompt, approbation
├── errors.py          # ChatError (module léger, sans Strands)
├── answers.py         # is_yes(): seule une réponse claire vaut accord (sans Strands)
├── policy.py          # needs_approval(), is_read_only(): politique pure (sans Strands)
├── prompt.py          # lecture du prompt et remplissage des marques {{date}}...
├── prompts/
│   └── default.md     # prompt système générique (aucun serveur particulier)
├── approval.py        # hook Strands: interruption selon la politique
├── core.py            # ChatAgent: construction, ask(), resolve(), reset(), set_prompt()
└── cli.py             # boucle interactive et commandes /prompt, /reset, /tools, /quit
src/salfeld_mcp/prompt.fr.md   # prompt prêt à l'emploi pour le serveur Salfeld (livré avec son paquet)
```

- **Cœur (`core.py`).** `ChatAgent.create(settings)` construit l'`OpenAIModel` (`client_args={"api_key", "base_url"}`, `model_id`, `params`) et le `MCPClient` pointé sur l'URL, avec l'en-tête `Authorization` si un jeton est défini. `await agent.ask(text)` renvoie soit une réponse, soit des approbations en attente ; `await agent.resolve(approvals)` reprend l'agent. Aucun `print` ni `input` dans ce module : c'est ce qui permet une interface Web ou Termux plus tard.
- **Approbation (`approval.py`).** Un `HookProvider` écoute `BeforeToolCallEvent` et appelle `event.interrupt(...)` selon la politique ; la réponse de l'utilisateur est un oui ou un non. Un refus fixe `event.cancel_tool` avec un message pour le LLM.

| Politique | Demande l'approbation pour | Usage |
|---|---|---|
| `writes` (défaut) | tout outil dont les annotations MCP ne disent pas `readOnlyHint=true`, outil sans annotation compris | n'importe quel serveur |
| `confirm-flag` | un appel dont l'outil a un argument booléen `confirm` passé à vrai | serveurs qui font un aperçu puis une confirmation, dont Salfeld |
| `none` | rien (avertissement au démarrage) | outils sans effet |

  Avec `writes`, le serveur Salfeld demanderait aussi l'approbation pour un simple aperçu : pour lui, on utilise `--approval confirm-flag`. C'est la vraie protection contre un petit modèle qui passerait `confirm=true` d'emblée.
- **Configuration (`config.py`).**

| Réglage | Paramètre | Variable | Défaut |
|---|---|---|---|
| URL du serveur MCP | `--mcp-url` | `MCP_URL` | obligatoire |
| Nom de la variable du jeton MCP | `--mcp-token-env` | — | `MCP_TOKEN` |
| URL du LLM | `--base-url` | `LLM_BASE_URL` | obligatoire |
| Modèle | `--model` | `LLM_MODEL` | obligatoire |
| Clé d'API | **aucun paramètre** | `LLM_API_KEY` (`.env`) | obligatoire |
| Prompt système | `--system-prompt-file` | `AGENT_PROMPT_FILE` | `prompts/default.md` du paquet |
| Politique d'approbation | `--approval` | `AGENT_APPROVAL` | `writes` |
| Température | `--temperature` | `LLM_TEMPERATURE` | `0.2` |
| Tokens max | `--max-tokens` | `LLM_MAX_TOKENS` | `4000` |
| Lecture seule | `--read-only` | — | non |

  Le paramètre est prioritaire sur la variable, qui l'est sur la valeur par défaut. La clé ne se passe que par l'environnement. Le jeton MCP n'est jamais un paramètre : on donne le **nom** de la variable qui le contient.
- **Prompts.** Le prompt par défaut du paquet est générique : langue de réponse, date du jour et fuseau (injectés au démarrage), ne jamais inventer de valeur. Le prompt Salfeld (`src/salfeld_mcp/prompt.fr.md`) est livré avec le paquet du serveur, pas avec `mcp_chat` : il décrit l'usage du téléphone de l'enfant, la règle « aperçu avant toute modification », les pas de 5 minutes et la lecture des durées. Les deux sont de simples fichiers modifiables.
- **CLI (`cli.py`).** `mcp-chat` ouvre la conversation ; `mcp-chat "question"` répond une fois. Commandes : `/prompt` (affiche), `/prompt <fichier>` (change et efface l'historique), `/reset`, `/quit`. Les approbations s'affichent avec l'outil et ses arguments, et attendent `o` ou `n`. Exemple pour ce projet :

```bash
mcp-chat --mcp-url http://127.0.0.1:8000/mcp --mcp-token-env SALFELD_MCP_TOKEN \
         --base-url https://llm.example/v1 --model mon-modele \
         --system-prompt-file src/salfeld_mcp/prompt.fr.md --approval confirm-flag
```

### 11.3 Risques et points à vérifier

| Risque | Mesure |
|---|---|
| Strands accepte `mcp>=1.23,<2.4`, mais ses exemples utilisent `streamablehttp_client`, supprimé en `mcp` 2.x | Utiliser `MCPClient(url=...)` si Strands gère lui-même le transport, sinon fournir `streamable_http_client` avec un client `httpx2` ; vérifier à l'installation. Repli : épingler `mcp<2` et repasser le serveur sur `FastMCP` (petit changement d'imports) |
| Strands apporte de nombreuses dépendances (boto3, OpenTelemetry, watchdog) | Extra optionnel `agent` ; ne rien changer à l'installation du serveur seul |
| Installation sous Termux non vérifiée (extensions compilées comme `pydantic-core`) | Non garanti : voir exigence 16.4 ; l'alternative est de n'ouvrir qu'une interface Web depuis le téléphone |
| Serveur exposé sur le réseau | Boucle locale par défaut, jeton obligatoire hors boucle locale (exigence 12) |
| Un petit modèle appelle un outil d'écriture avec `confirm=true` d'emblée | Approbation humaine par interruption côté agent (exigence 15), avec `--approval confirm-flag` pour Salfeld |
| Un autre serveur MCP sans annotations `readOnlyHint` | La politique par défaut `writes` traite tout outil sans annotation comme une écriture : prudent, quitte à demander souvent |
| Le LLM compatible OpenAI choisi gère mal les appels d'outils | Pas de garantie ; mesurer avec le banc d'essai proposé plus tôt |

### 11.4 Écarts constatés à la réalisation

- `MCPClient(url=..., headers=...)` de Strands construit lui-même le transport Streamable HTTP : aucune adaptation à `httpx2` n'est nécessaire, et `mcp` 2.3 cohabite avec Strands 1.69. Vérifié par des tests contre un vrai serveur MCP en HTTP, avec et sans jeton. Le repli sur `mcp<2` n'est donc pas nécessaire.
- La politique d'approbation (`policy.py`) est séparée du hook Strands (`approval.py`) et la ligne de commande n'importe pas Strands : si Strands manque, `mcp-chat` affiche « Lancez : uv sync » au lieu d'une trace.
- Le jeton du serveur MCP n'est jamais une option de ligne de commande : on donne le nom de la variable (`--mcp-token-env`), comme pour la clé d'API qui ne se lit que dans l'environnement ou `.env`.
- Télémétrie : Strands n'envoie rien par défaut (OpenTelemetry est opt-in et l'exportateur n'est pas installé). `mcp_chat/__init__.py` force quand même `OTEL_SDK_DISABLED=true` et les exportateurs à `none`, même si l'environnement dit le contraire.
- Aucun serveur ne peut être démarré par l'outil de commande de cet environnement : le lancement du processus `salfeld-mcp --transport streamable-http` lui-même n'a donc pas été essayé ; les tests utilisent un vrai Uvicorn dans le processus de test.

### 11.5 Traces (exigences 17 et 18)

- **Serveur (`salfeld_mcp/portal/trace.py`).** `ApiTrace` s'accroche au client HTTP par les « event hooks » de `httpx` (`request` et `response`), ce qui couvre sans exception chaque requête : appels normaux, connexion, MFA, déconnexion et nouvelles tentatives, sans toucher aux quatre points d'appel du client. Les erreurs réseau, qui ne produisent pas de réponse, sont tracées par le client à l'endroit où il les attrape, avec le seul type de l'exception. Les lignes vont au logger `salfeld_mcp.portal.api` (stderr) et passent par le filtre de secrets existant.
- **Ce qui n'est jamais écrit.** Les corps de tout chemin `login*`, que ce soit en mode `calls` ou `bodies` ; l'en-tête `X-sessionId` n'est jamais lu par la trace ; l'appareil est raccourci à 6 caractères.
- **Réponse lue deux fois.** En mode `bodies`, la trace lit le corps (`await response.aread()`) ; `httpx` met le contenu en cache, donc le client le relit sans problème (test dédié).
- **Agent (`mcp_chat/trace.py`, `trace_hook.py`).** Le cœur expose `ChatAgent.on_event`, un rappel facultatif. Un `TraceHook` Strands (`BeforeModelCallEvent`, `BeforeToolCallEvent`, `AfterToolCallEvent`) compte les tours et émet des `TraceEvent` ; les approbations sont émises par le cœur, qui les connaît. Un appel suspendu pour approbation redéclenche `BeforeToolCallEvent` à la reprise : un ensemble d'identifiants d'appels déjà montrés évite la ligne en double. La mise en forme (troncature, masquage) est dans `format_event`, sans Strands, et la ligne de commande n'affiche que des lignes de texte.

### 11.6 Sobriété des appels (exigence 19)

Mesure faite avec un faux portail qui compte chaque requête (hors connexion) :

| Flux | Avant | Après |
|---|---|---|
| `get_device_status` | 2 | **1** |
| `list_devices` puis `get_device_status` | 3 | **1** |
| `get_device_status` deux fois de suite | 4 | **2** |
| aperçu d'écriture | 2 | 2 |
| `set_extension` : aperçu puis confirmation (visible tout de suite) | 6 | 6 |
| `set_web_entry` : aperçu puis confirmation | 7 | **6** |
| `sync_device` : appareil muet (attente maximale) | 9 | 9 |

- **Cache de la liste des appareils** (60 s) pour les lectures seulement : une écriture demande toujours une liste fraîche, car l'identifiant d'un appareil a déjà changé (matériel remplacé). Un échec de résolution est revérifié une fois sur liste fraîche, pour qu'un appareil ajouté à l'instant ne soit pas déclaré introuvable.
- **Espacement** (`portal/pacing.py`) : un crochet de requête `httpx` attend le délai minimum, ce qui couvre toutes les requêtes sans toucher aux points d'appel.
- **Compteur** (`portal/callcount.py`) : une `ContextVar` suit la tâche asynchrone, donc deux appels d'outil simultanés ne mélangent pas leurs totaux ; `safe_tool` journalise le total à la fin de chaque outil.
- **Relecture évitée** dans `set_web_entry` et `remove_web_entry` : l'entrée lue pour l'aperçu est réutilisée par l'écriture.
- **Ce qui ne change pas, volontairement** : un cycle aperçu puis confirmation relit l'état deux fois (avant, pour l'aperçu et l'audit ; après, pour vérifier), et l'attente d'une appareil muet refait jusqu'à 5 lectures. Les réduire rendrait la confirmation moins sûre ou la réponse `pending_sync` moins fiable.

### 11.7 La trace n'est affichée qu'avec `--trace`

- Les lignes d'appels et le total par outil sont écrits par un seul logger, `salfeld_mcp.portal.api`. `setup_logging(..., trace_api=...)` le règle sur INFO seulement quand la trace est active, et sur WARNING sinon : sans option, il ne laisse passer que les avertissements, quel que soit `SALFELD_LOG_LEVEL`. Les journaux ordinaires (démarrage, connexion réussie) ne sont pas concernés.
- Hors trace, les crochets `httpx` de la trace ne sont même pas installés : aucun coût.
- Options : `--trace` (mode `calls`), `--trace-bodies` (mode `bodies`, prioritaire), `--trace-chars N`. L'option `--trace-api` d'une version intermédiaire est supprimée au profit de ces trois-là.
