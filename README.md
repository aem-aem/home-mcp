# salfeld-mcp

Serveur MCP **non officiel** qui permet à un assistant IA de consulter et de gérer un compte parent
[Salfeld Child Control](https://docs.salfeld.net/en/) (appareils Android) à travers le portail web
`portal.salfeld.net`.

> **Avertissement.** Salfeld ne propose pas d'API publique. Ce serveur utilise la même API que le
> portail web, sans documentation ni garantie : elle peut changer à tout moment et casser le serveur.
> Ce projet n'est ni développé, ni approuvé, ni soutenu par Salfeld. Utilisez-le avec votre propre
> compte, pour un usage personnel, et vérifiez les conditions d'utilisation du service.
> Il pilote un contrôle parental : une erreur peut bloquer l'appareil d'un enfant ou lever une
> protection. Les modifications demandent une confirmation explicite (voir « Sécurité »).

> Le même dépôt contient deux autres serveurs MCP : un chauffe-eau Ariston Velis
> ([`README-ariston.md`](README-ariston.md)) et une prise connectée TP-Link Tapo P100
> ([`README-tapo.md`](README-tapo.md)), **désactivée pour l'instant** (non découverte par `home-mcp` / `home-chat`).

## Ce qu'il fait

- **Lire** : état d'un appareil, temps utilisé, usage par application et par site, applications et
  liste web avec leur niveau d'accès, limites de l'appareil et horaires bloqués.
- **Modifier**, avec confirmation : prolongation du jour, blocage ou désactivation jusqu'à une
  heure, annulation, synchronisation, entrées de la liste web, niveau d'accès d'une application.

Périmètre de la v1 : appareils **Android** uniquement, comptes **sans** double authentification (2FA).

## Prérequis

- Python 3.11 ou plus récent et [`uv`](https://docs.astral.sh/uv/).
- Un compte Salfeld avec au moins un appareil Android, sans 2FA.

## Installation

```bash
git clone <ce dépôt> && cd salfeld-mcp
uv sync
cp .env.example .env      # puis remplissez-le (voir ci-dessous)
```

Ne collez **jamais** votre mot de passe dans une conversation avec l'assistant : il se lit dans
`.env` ou dans l'environnement. `.env` est ignoré par git.

## Configuration

Variables d'environnement, ou fichier `.env` (l'environnement l'emporte) :

| Variable | Défaut | Rôle |
|---|---|---|
| `SALFELD_EMAIL` | obligatoire | Adresse e-mail du compte |
| `SALFELD_PASSWORD` | obligatoire | Mot de passe du compte |
| `SALFELD_TIMEZONE` | fuseau du serveur | Fuseau des heures saisies et affichées. **À régler** (ex. `Europe/Paris`) : le portail renvoie des heures locales du parent, sans fuseau |
| `SALFELD_READ_ONLY` | `false` | Si `true`, les outils d'écriture ne sont pas enregistrés du tout |
| `SALFELD_ENV_FILE` | `.env` | Chemin du fichier `.env` si le client MCP ne démarre pas dans le dossier du projet |
| `SALFELD_AUDIT_LOG` | `~/.local/state/salfeld-mcp/audit.jsonl` | Journal des écritures |
| `SALFELD_LOG_LEVEL` | `INFO` | Niveau des journaux (écrits sur stderr) |
| `SALFELD_BASE_URL` | `https://portal.salfeld.net/api/` | Pour les tests uniquement |

## Déclarer le serveur dans un client MCP

Le serveur parle en stdio. Exemple (`.kiro/settings/mcp.json`, ou la configuration équivalente de
votre client) :

```json
{
  "mcpServers": {
    "salfeld": {
      "command": "uv",
      "args": ["run", "--directory", "/chemin/vers/salfeld-mcp", "salfeld-mcp"],
      "env": {
        "SALFELD_ENV_FILE": "/chemin/vers/salfeld-mcp/.env",
        "SALFELD_TIMEZONE": "Europe/Paris"
      }
    }
  }
}
```

Pour un assistant en lecture seule, ajoutez `"SALFELD_READ_ONLY": "true"` dans `env`.

## Mode HTTP (Streamable HTTP)

Par défaut le serveur parle en stdio. Pour qu'un agent s'y connecte par une URL :

```bash
uv run salfeld-mcp --transport streamable-http          # http://127.0.0.1:8000/mcp
uv run salfeld-mcp --transport streamable-http --host 0.0.0.0 --port 8000
```

Les mêmes réglages existent en variables : `SALFELD_MCP_TRANSPORT`, `SALFELD_MCP_HOST`,
`SALFELD_MCP_PORT`. L'option de ligne de commande l'emporte sur la variable.

- **Écoute locale par défaut** (`127.0.0.1`). Sans jeton, seuls les programmes de la machine peuvent
  s'y connecter, et le serveur affiche un avertissement.
- **Jeton obligatoire hors boucle locale.** Pour écouter sur une autre adresse (`0.0.0.0`, une IP du
  réseau), définissez `SALFELD_MCP_TOKEN` (16 caractères au moins). Sans lui, le serveur refuse de
  démarrer : il pilote le téléphone d'un enfant et ne doit pas être ouvert sans authentification.
- **Authentification.** Quand le jeton est défini, chaque requête doit porter
  `Authorization: Bearer <jeton>`, sinon la réponse est 401. Le jeton est comparé en temps constant
  et masqué dans les journaux.
- `SALFELD_MCP_ALLOWED_HOSTS` (facultatif) limite les valeurs d'en-tête `Host` acceptées hors boucle
  locale, contre les attaques par rebond DNS.
- Le trafic n'est **pas chiffré** : en dehors de la machine, placez le serveur derrière un tunnel ou
  un proxy HTTPS (le jeton circule en clair sinon).
- Les identifiants Salfeld restent dans `.env` et le journal d'audit reste un fichier local.

## Tracer les appels au portail Salfeld

**Par défaut, le serveur n'affiche rien sur ses appels au portail.** Avec `--trace`, il écrit sur
**stderr** (jamais sur stdout, qui porte le protocole MCP) une ligne par requête : connexion,
vérification MFA, lectures, écritures, déconnexion, et chaque nouvelle tentative après un 429 ou une
erreur réseau. Il ajoute, à la fin de chaque outil, le nombre de requêtes que cet outil a faites.

```bash
uv run salfeld-mcp --transport streamable-http --trace
```

```
api POST login -> 200 in 590 ms (181 B)
api GET service/devices -> 200 in 57 ms (199 B)
api POST cbsync/v2/statusinfo [dev df5447…] -> 200 in 251 ms (705 B)
tool get_device_status: 3 portal call(s) in 1171 ms
api GET service/devices -> ERROR ConnectError
```

| Option | Variable | Effet |
|---|---|---|
| (aucune) | `SALFELD_TRACE_API=off` | rien n'est affiché sur les appels (défaut) |
| `--trace` | `SALFELD_TRACE_API=calls` | une ligne par appel : méthode, chemin, appareil raccourci, statut, durée, taille ; et le total par outil |
| `--trace-bodies` | `SALFELD_TRACE_API=bodies` | comme `--trace`, plus le corps envoyé et le début de la réponse |
| `--trace-chars N` | `SALFELD_TRACE_API_CHARS` | longueur des corps affichés (500 par défaut, `0` = tout) |

L'option de la ligne de commande l'emporte sur la variable. Ce que le serveur écrit par ailleurs (démarrage,
connexion réussie, avertissements) n'est pas concerné.

Ce qui n'est **jamais** écrit, quel que soit le mode : le mot de passe, l'e-mail, l'identifiant de session,
et le contenu de tout appel `login*`. En mode `--trace-bodies`, les corps peuvent contenir les données de
l'enfant (applications, sites visités) : à n'activer que pour diagnostiquer. Les erreurs réseau n'affichent
que le type de l'exception, pas son message.

## Nombre d'appels au portail

Le portail répond HTTP 429 quand les appels arrivent en rafale (observé avec une dizaine d'appels en
quelques secondes). Le serveur limite donc ses appels :

- **Un appel d'outil = 1 à 2 requêtes en lecture.** La liste des appareils n'est relue qu'au bout de
  `SALFELD_DEVICE_CACHE_SECONDS` (60 s par défaut). Un nom d'appareil introuvable est revérifié une fois
  sur une liste fraîche avant d'échouer.
- **Une écriture relit toujours la liste en direct** : elle ne doit jamais viser un appareil dont
  l'identifiant a changé (cela est arrivé quand le téléphone de test a été remplacé).
- **Un délai minimum de 250 ms entre deux requêtes** (`SALFELD_MIN_REQUEST_INTERVAL_MS`, `0` pour le
  couper), pour rester sous la limite du portail sans avoir à réessayer.
- **Avec `--trace`, chaque appel d'outil affiche son total** sur stderr : `tool get_device_status: 1
  portal call(s) in 210 ms`, en plus de chaque requête.

Ordres de grandeur mesurés : lire l'état = 1 requête ; un aperçu d'écriture = 2 ; un cycle aperçu puis
confirmation = 6 à 7 requêtes, dont une seule modifie quelque chose (les autres lisent l'état avant et
après, pour l'aperçu et pour vérifier que le changement est visible). Quand l'appareil ne répond pas,
la vérification refait jusqu'à 5 lectures espacées de 2 à 3 s avant de répondre `pending_sync`.

## Outils

Tous prennent `device` (nom ou identifiant, facultatif s'il n'y a qu'un appareil). Les durées sont
renvoyées sous la forme `{seconds, text}`. Les dates sont au format `AAAA-MM-JJ`.

### Lecture (aucune modification)

| Outil | Rôle |
|---|---|
| `list_devices()` | Appareils du compte |
| `get_device_status(device?)` | Temps utilisé et restant, prolongation, blocage, dernière application, batterie, licence |
| `get_usage_totals(date_from, date_to, device?)` | Temps total sur une période (31 jours au plus) |
| `get_app_usage(date_from, date_to, device?, limit?)` | Usage par application et par site |
| `get_usage_dates(device?)` | Jours qui ont des données |
| `get_activity_history(date_from, date_to, device?, limit?)` | Historique d'activité tel que le portail l'envoie |
| `list_apps(device?, access_level?, name_contains?, limit?)` | Applications et niveau d'accès |
| `list_allowed_plus(device?)` | Applications et sites « Autorisé PLUS » |
| `list_web_list(device?, access_level?, name_contains?, limit?)` | Liste web |
| `get_device_limits(device?)` | Limite de l'appareil : quotidienne, hebdomadaire, mensuelle, par jour, horaires bloqués |

### Écriture (confirmation obligatoire)

| Outil | Rôle |
|---|---|
| `set_extension(minutes, device?, confirm?)` | Fixe la prolongation du jour (0 à 480, pas de 5 min ; remplace la valeur précédente ; 0 la retire) |
| `block_device_until(until, device?, allow_plus_apps?, confirm?)` | Bloque l'appareil jusqu'à une heure (pas de 5 min, dans les 7 jours) |
| `disable_monitoring_until(until, device?, confirm?)` | Désactive Child Control jusqu'à une heure |
| `cancel_block(device?, confirm?)` | Lève un blocage ou une désactivation |
| `sync_device(device?, confirm?)` | Demande à l'appareil de se synchroniser |
| `set_web_entry(domain, access_level, device?, confirm?)` | Ajoute un site à la liste web ou change son niveau |
| `remove_web_entry(domain, device?, confirm?)` | Retire un site de la liste web |
| `set_app_access_level(app_name, access_level, device?, confirm?)` | Change le niveau d'une application |

Niveaux écrivables : `allowed`, `allowed_plus`, `blocked`. Les limites de temps par application et
les groupes se **lisent** mais ne s'écrivent pas encore.

## Sécurité

- **Confirmation.** Sans `confirm=true`, un outil d'écriture ne modifie rien : il renvoie un aperçu
  (appareil, valeur actuelle, valeur demandée, heure absolue et fuseau). Le client MCP peut aussi
  appliquer ses propres règles d'approbation, car les outils d'écriture sont déclarés
  `readOnlyHint=false`.
- **Relecture.** Après une écriture, le serveur relit l'état pendant quelques secondes. Si le portail
  ne reflète pas encore le changement, le résultat porte `pending_sync: true` : l'appareil
  l'appliquera à sa prochaine synchronisation. `pending_sync: true` est une mise en garde prudente :
  l'appareil peut avoir déjà appliqué la commande (observé : un blocage reçu en quelques secondes).
- **Journal d'audit.** Chaque écriture exécutée (même en échec) est ajoutée à `SALFELD_AUDIT_LOG`
  (JSONL, droits `0600`), sans mot de passe ni identifiant de session.
- **Mode lecture seule.** `SALFELD_READ_ONLY=true` ne déclare aucun outil d'écriture.
- **Actions volontairement absentes.** Aucun outil ne supprime des données, un appareil ou le compte,
  ne règle le verrouillage Self-Control, le mot de passe, la 2FA ou la licence, ne prend de capture
  d'écran, ni n'envoie de message ou de sonnerie à l'enfant. Child Control lui-même ne peut pas être
  bloqué par `set_app_access_level`.
- **Pas de secret en sortie.** L'e-mail, le mot de passe et l'identifiant de session sont masqués
  dans les journaux et les erreurs.

## Comportements à connaître

- **Heures.** Le portail utilise l'heure locale du parent. Réglez `SALFELD_TIMEZONE`.
- **Pas de saisie.** Tout se règle par pas de 5 minutes (prolongation, heures de fin), sauf les
  horaires bloqués de la limite de l'appareil, qui sont par quarts d'heure (lecture seule en v1).
- **Limitation de débit.** Le portail répond HTTP 429 si les appels s'enchaînent. Le serveur patiente
  puis renvoie la requête (jusqu'à 3 fois). Les écritures ne sont jamais renvoyées après une erreur
  réseau ou 5xx, car elles ont pu être appliquées.
- **Limites de durée et plages bloquées.** `get_device_limits` indique `time_limits_active` : c'est
  l'interrupteur des limites de **durée** (jour, semaine, mois). Les plages bloquées sont un réglage
  séparé, qui s'applique même quand cet interrupteur est désactivé.
- **Appareils.** Les identifiants d'appareil changent si le matériel change : désignez-les par leur nom.

## Limites connues

- Android seulement ; pas de compte 2FA ; pas de Windows.
- Les demandes de l'enfant et les codes temps ne sont pas encore pris en charge.
- Pas d'écriture des limites de temps par application, des groupes ni des horaires bloqués.
- La forme des entrées de `get_activity_history` n'a été vue que sur un appareil sans historique.
- L'API du portail n'étant pas documentée, tout peut changer sans préavis.

## Développement

```bash
uv run pytest                 # tests unitaires (HTTP simulé)
uv run ruff check . && uv run ruff format --check .
SALFELD_LIVE=1 uv run pytest tests/live   # lecture seule, contre le vrai portail
```

Tous les chemins et corps de requête du portail sont dans `src/salfeld_mcp/portal/endpoints.py`.
Les notes de découverte de l'API et le spec complet sont dans `.kiro/specs/salfeld-mcp-server/`.
Les tests en direct n'écrivent jamais sans `SALFELD_LIVE_WRITE=1`. Le test de blocage exige en plus `SALFELD_LIVE_BLOCK=1` ; il bloque le téléphone `SALFELD_LIVE_BLOCK_SECONDS` secondes (30 par défaut), puis annule.

## Agent `mcp-chat` (conversation en ligne de commande)

`mcp-chat` est un petit agent **générique** : il se connecte à n'importe quel serveur MCP par son URL
Streamable HTTP et à un LLM compatible OpenAI. Il ne connaît pas Salfeld : ce que l'on en fait dépend
du **prompt système**. Il est construit avec [Strands Agents](https://strandsagents.com) et vit dans
le paquet `mcp_chat`, qui n'importe rien de `salfeld_mcp` (on peut le déplacer dans un autre projet).

### Installation

Les dépendances de l'agent (Strands, client OpenAI) font partie du projet : `uv sync` suffit, il n'y a
plus d'extra à demander. Sous Android/Termux, les outils de développement (`pytest`, `ruff`…) ne sont
pas installés.

Aucune télémétrie : OpenTelemetry est désactivé dès l'import, et les seules communications sont
celles vers le serveur MCP et le LLM que vous indiquez.

### Utilisation avec le serveur Salfeld

Dans un premier terminal, démarrez le serveur en HTTP (voir « Mode HTTP » plus haut). Dans `.env` :

```bash
LLM_API_KEY=...                       # la clé : uniquement ici, jamais en option de commande
SALFELD_MCP_TOKEN=un-jeton-d-au-moins-16-caracteres
```

Puis, dans un second terminal :

```bash
uv run mcp-chat \
  --mcp-url http://127.0.0.1:8000/mcp --mcp-token-env SALFELD_MCP_TOKEN \
  --base-url https://votre-llm.example/v1 --model nom-du-modele \
  --system-prompt-file src/salfeld_mcp/prompt.fr.md --approval confirm-flag
```

Sans argument, `mcp-chat` ouvre une conversation ; avec une question (`mcp-chat "…"`), il répond une
fois et quitte. À l'invite, la flèche ↑ rappelle les messages précédents de la session (↓ pour redescendre, ←/→ pour corriger la ligne). En conversation : `/prompt` (affiche le prompt), `/prompt <fichier>` (en charge un
autre, la conversation repart de zéro), `/tools`, `/reset`, `/help`, `/quit`.

### Plusieurs serveurs MCP à la fois

`--mcp-url` se répète : l'agent se connecte à chaque serveur et voit tous leurs outils ensemble.
`URL,VARIABLE` donne à un serveur son propre jeton, lu dans `VARIABLE` (sinon `--mcp-token-env`, puis
`MCP_TOKEN`). Dans `MCP_URL` (variable ou `.env`), les serveurs sont séparés par des espaces.

```bash
uv run mcp-chat \
  --mcp-url http://127.0.0.1:8121/mcp,SALFELD_MCP_TOKEN \
  --mcp-url http://127.0.0.1:8201/mcp,ARISTON_MCP_TOKEN \
  --approval confirm-flag
```

Les serveurs sont **découverts et nommés au lancement** : `mcp-chat` ne connaît aucun serveur à l'avance.
Un outil garde son nom, sauf si deux serveurs proposent le même : ces outils-là deviennent
`<nom du serveur>_<outil>` (par exemple `ariston_mcp_get_status` et `tapo_mcp_get_status`). Pour cela, les
deux serveurs doivent avoir un nom : `NOM=URL` (ou `NOM=COMMANDE`) nomme un serveur, sinon l'agent s'arrête
en le demandant. Deux serveurs ne peuvent pas porter le même nom. La politique d'approbation, `--read-only`
et les traces s'appliquent aux outils de tous les serveurs.

Dans un prompt, un outil s'écrit `{{tool:get_status}}` (ou `{{tool:NOM:get_status}}` pour un serveur précis) :
la marque est remplacée par le nom que l'outil porte vraiment dans la conversation.

### Démarrer les serveurs en une commande

```bash
uv run home-mcp            # tous les serveurs installés, chacun sur son port
uv run home-mcp --list     # les serveurs découverts et leur adresse, sans rien lancer
uv run home-mcp --only salfeld_mcp --trace    # un seul serveur, avec la trace de ses appels
```

`home-mcp` ne connaît aucun serveur à l'avance : il **découvre** ceux qui sont installés (voir
« Ajouter un serveur MCP ») et chacun s'appelle comme son **paquet Python** (`salfeld_mcp`, `ariston_mcp`,
`tapo_mcp`). C'est `mcp_kit` qui **attribue les ports** : un port stable par nom, calculé dans la plage
8100–8999, et un autre libre si celui-là est déjà pris. `home-mcp` affiche à la fin la commande
`mcp-chat --mcp-url NOM=URL …` correspondante.

Chaque serveur reste un processus à part (ses identifiants, sa session, son audit) ; leurs lignes sont
préfixées de leur nom. `Ctrl-C` les arrête tous, et si l'un s'arrête, les autres aussi.
Ils écoutent sur la boucle locale, sans jeton obligatoire ; pour les exposer sur le réseau, lancez
chaque serveur vous-même avec `--host`, `--port` et son jeton (voir « Mode HTTP »).

### Lancer l'agent en une commande

```bash
uv run home-chat                            # propose les serveurs, puis ouvre la conversation
uv run home-chat --servers '*'              # tous les serveurs, sans poser la question
uv run home-chat --servers 2 "Comment va le chauffe-eau ?"   # une question, puis quitte
uv run home-chat --trace --read-only        # les autres options vont à mcp-chat
```

Dans un terminal, `home-chat` demande d'abord **quels serveurs lancer** (chacun coûte ≈ 1 s de démarrage et
≈ 90 Mo). La liste est celle des serveurs découverts, par ordre alphabétique, avec leur titre :

```
Serveurs MCP disponibles :
  1. ariston_mcp  Chauffe-eau : Ariston Velis
  2. salfeld_mcp  Enfant : Salfeld Child Control
  3. tapo_mcp     Prise connectée : TP-Link Tapo
Numéro du serveur à lancer (plusieurs : 1 3), * pour tous :
```

On tape un numéro, plusieurs (`1 3` ou `1,3`) ou `*` pour tous ; un nom de paquet marche aussi
(`tapo_mcp`). Une réponse incomprise est redemandée. `--servers CHOIX` répond d'avance (même syntaxe) ;
sans terminal (script, redirection) tous les serveurs sont lancés sans rien demander. Le prompt système
est **assemblé au lancement** à partir du prompt que chaque serveur choisi fournit : il ne parle que des
serveurs lancés (fichier généré dans `~/.local/state/home-mcp/prompt.md`, droits 0600).

`home-chat` ouvre `mcp-chat` avec les serveurs choisis, que **l'agent lance lui-même** et auquel
il parle sur l'entrée et la sortie standard (**stdio**) : pas de port, pas d'adresse, pas de jeton, rien à
attendre ni à arrêter. Il ajoute le prompt assemblé et `--approval confirm-flag`. Quand vous quittez
(`/quit`, Ctrl-D ou Ctrl-C), les serveurs s'arrêtent avec l'agent. Ce que les serveurs écrivent va dans
`~/.local/state/home-mcp/servers.log` (droits 0600, réécrit à chaque lancement) pour ne pas se mélanger à la
conversation ; `--show-server-logs` l'affiche dans le terminal. Si un serveur ne démarre pas (un réglage
manquant dans `.env`, par exemple), la commande le dit et affiche les dernières lignes du fichier.

Une option que vous donnez (`--approval`, `--system-prompt-file`, `--mcp-url`, `--mcp-command`) remplace la
valeur par défaut (et, pour `--mcp-url` et `--mcp-command`, supprime le menu). Les serveurs reçoivent
l'environnement de l'agent et lisent leur `.env` dans le dossier courant. Pour les servir en HTTP (autre
machine, plusieurs clients), utilisez `home-mcp` plus `mcp-chat --mcp-url`, décrits plus haut.

### Ajouter un serveur MCP

`home_mcp`, `mcp_chat` et `mcp_kit` ne contiennent aucun nom de serveur, aucun prompt de serveur et aucune
table de ports : un test le vérifie. Un paquet Python devient un serveur de la maison en déclarant un
*entry point* dans son `pyproject.toml` :

```toml
[project.entry-points."mcp_kit.servers"]
mon_paquet_mcp = "mon_paquet_mcp.server:main"
```

- **Nom** : le paquet de premier niveau de la valeur (`mon_paquet_mcp`), pas le nom de l'entry point.
- **Lancement** : `python -m mon_paquet_mcp.server` ; le serveur doit accepter `--transport` et, en HTTP,
  `--host` et `--port` (comme ceux de ce dépôt, via `mcp_kit`).
- **Description** : la première ligne de la docstring du paquet.
- **Prompt** : un fichier `prompt.fr.md` dans le paquet (`prompt.<langue>.md`). Première ligne `# Titre`
  (affiché dans le menu), puis une introduction, puis des sections `## …`. Les outils s'y écrivent
  `{{tool:nom_de_l_outil}}` ; sans prompt, le serveur est lancé quand même et l'agent est prévenu.

Les entry points sont enregistrés à l'installation : après avoir ajouté ou mis à jour un serveur,
relancez `uv sync`.

**Sous Termux.** `termux.sh` installe avec `uv sync --compile-bytecode` (le code est compilé une fois pour
toutes, et non au premier lancement) ; lancez ensuite `.venv/bin/home-chat` ou `uv run --no-sync home-chat`
pour éviter la vérification du projet que fait `uv run`.

**Plus rapide qu'en HTTP ?** Mesuré ici sur les trois serveurs : le démarrage est le même (≈ 2,6 s jusqu'à
« Connecté », qui est surtout le temps de démarrage de Python), l'arrêt est un peu plus lent (≈ 1 s contre
≈ 0,9 s), et un appel qui ne sort pas de la machine coûte ≈ 2,7 ms en stdio contre ≈ 5,2 ms en HTTP.
L'écart est invisible à côté d'un appel au portail (0,1 à 3 s) ou au LLM : le gain est la simplicité, pas la
vitesse.

### Serveurs lancés par l'agent (`--mcp-command`)

`mcp-chat` sait aussi lancer ses serveurs lui-même, sans `home-chat` :

```bash
uv run mcp-chat --mcp-command salfeld-mcp --mcp-command "tapo_mcp=tapo-mcp --trace" \
  --mcp-log /tmp/serveurs.log
```

`--mcp-command` se répète ; `NOM=COMMANDE` nomme le serveur (comme `NOM=URL`), nom qui sert à préfixer ses outils en cas de conflit ; les guillemets
protègent les chemins avec espaces. `--mcp-log` reçoit ce que les serveurs écrivent (par défaut le terminal,
sur stderr). Les serveurs démarrent tous en même temps. Donnée sur la ligne de commande, une commande
remplace l'`MCP_URL` de l'environnement ; avec `--mcp-url` en plus, les deux sortes de serveurs sont gardées.

### Réglages

Le paramètre l'emporte sur la variable, qui l'emporte sur le fichier `.env`.

| Réglage | Paramètre | Variable | Défaut |
|---|---|---|---|
| URL du serveur MCP | `--mcp-url` | `MCP_URL` | obligatoire |
| Variable du jeton MCP | `--mcp-token-env NOM` | — | `MCP_TOKEN` |
| URL du LLM | `--base-url` | `LLM_BASE_URL` | obligatoire |
| Modèle | `--model` | `LLM_MODEL` | obligatoire |
| Clé d'API | **aucun paramètre** | `LLM_API_KEY` | obligatoire |
| Prompt système | `--system-prompt-file` | `AGENT_PROMPT_FILE` | prompt générique du paquet |
| Approbation | `--approval` | `AGENT_APPROVAL` | `writes` |
| Température | `--temperature` | `LLM_TEMPERATURE` | `0.2` |
| Réponse maximale (en tokens) | `--max-tokens` | `LLM_MAX_TOKENS` | `4000` |
| Fuseau des dates du prompt | `--timezone` | `AGENT_TIMEZONE` | fuseau local |
| Outils en lecture seule | `--read-only` | — | non |
| Journaux détaillés | `--verbose`, `-v` | — | non |
| Trace des tours | `--trace` | — | non |
| Longueur de la trace | `--trace-chars N` | — | `300` (0 = tout) |

Le **jeton** du serveur MCP n'est jamais une option : on donne le *nom* de la variable qui le
contient, ce qui permet de garder plusieurs jetons dans un même `.env`.

### Journaux et avertissements

Les journaux de Strands vont sur **stderr** et ne se mélangent jamais à la réponse (stdout). Un avertissement
revient à chaque tour avec un modèle qui « raisonne » : `reasoningContent is not supported in multi-turn
conversations with the Chat Completions API`. Il est **sans conséquence** : le modèle renvoie sa réflexion,
l'API Chat Completions ne peut pas la recevoir au tour suivant, Strands la retire donc de la requête.
Rien n'est perdu et la réponse n'est pas affectée. Il est masqué par défaut ; `--verbose` le rétablit, avec
les messages d'information. Tout autre avertissement reste affiché.

### Voir les tours de l'agent

`--trace` affiche sur stderr, tour par tour, chaque appel d'outil, son résultat et les approbations. La
réponse finale reste seule sur stdout, et les secrets connus sont masqués.

```
[tour 1] → outil get_device_status {}
[tour 1] ← get_device_status [ok, 0.3 s] (412 car.) {"device": {"id": "df5447…
[tour 2] → outil set_extension {"confirm": true, "minutes": 10}
[tour 2] ✋ accord demandé : set_extension {"confirm": true, "minutes": 10}
[tour 2] ✔ accordé : set_extension
[tour 2] ← set_extension [ok, 1.2 s] (230 car.) {"status": "applied", ...
```

Un « tour » est un passage par le modèle pendant une même question. `--trace-chars N` règle la longueur
des arguments et des résultats affichés (300 par défaut, `0` pour tout voir). Les arguments et résultats
peuvent contenir vos données : faites attention si vous collez une trace ailleurs. `--verbose` est autre
chose : il concerne les journaux internes de Strands, pas les tours de l'agent. La réflexion des modèles
qui raisonnent n'est pas affichée.

### Changer le prompt système

Le prompt est un simple fichier texte. Pour un autre serveur MCP, écrivez un autre fichier et passez-le
avec `--system-prompt-file`. Ces marques y sont remplacées au démarrage : `{{date}}`, `{{time}}`,
`{{weekday}}`, `{{timezone}}`. Le prompt du paquet est générique (`src/mcp_chat/prompts/default.md`) ; chaque serveur de
ce dépôt fournit le sien dans son paquet (`src/<paquet>/prompt.fr.md`), assemblé par `home-chat`.

### Approbation humaine

Même un petit modèle ne doit pas pouvoir modifier quelque chose sans votre accord. Avant tout appel
qui l'exige, l'agent s'arrête, affiche l'outil et ses arguments, et demande `Autoriser ? [o/N]` :
seule une réponse claire (`o`, `oui`, `y`, `yes`) vaut accord, tout le reste est un refus. Un accord
ne vaut que pour **un** appel.

| `--approval` | Demande l'accord pour | À utiliser avec |
|---|---|---|
| `writes` (défaut) | tout outil qui n'est pas déclaré en lecture seule (`readOnlyHint`), y compris un outil sans annotation | n'importe quel serveur |
| `confirm-flag` | un appel qui applique vraiment une modification (argument `confirm` vrai) ; les aperçus passent librement ; un outil d'écriture sans argument `confirm` demande toujours l'accord | le serveur Salfeld |
| `none` | rien (avertissement affiché) | des outils sans effet |

Avec `--read-only`, l'agent ne reçoit que les outils déclarés en lecture seule.

### Prévu plus tard : une interface pour Termux

Le cœur de l'agent (`mcp_chat.core.ChatAgent`) ne contient aucune entrée-sortie : un message en entrée,
une réponse ou des approbations en attente en sortie. Une petite interface Web ou Termux pourra donc
s'y brancher sans le modifier. **L'installation de Strands et de `mcp` sous Termux n'est pas vérifiée**
(certaines dépendances sont compilées). L'alternative sûre est de faire tourner le serveur et l'agent
sur un autre appareil, et de n'ouvrir que l'interface depuis le téléphone.
