# tapo-mcp

Serveur MCP **non officiel** qui permet à un assistant IA de lire l'état d'une prise connectée
**TP-Link Tapo P100**, de l'allumer ou l'éteindre et d'y régler une minuterie, **à travers le nuage
TP-Link** (donc aussi bien depuis le Wi-Fi de la maison que depuis l'extérieur).

> **Avertissement.** TP-Link ne propose pas d'API publique pour cela. Ce serveur utilise l'API que
> l'application Tapo utilise, sans documentation ni garantie : elle peut changer ou être fermée à
> tout moment. Ce projet n'est ni développé, ni approuvé, ni soutenu par TP-Link. Pour passer par le
> nuage, il **signe ses requêtes comme l'application Tapo Android** (clés publiques de l'application,
> en-têtes de la même famille) : cela peut aller contre les conditions d'utilisation de TP-Link et
> exposer votre compte à un blocage. Utilisez-le avec votre propre compte, pour un usage personnel.

Il vit dans le même dépôt que `salfeld-mcp` et `ariston-mcp` et en partage les pièces de sécurité
(`mcp_kit` : masquage des secrets, journal d'audit, garde d'écriture, jeton HTTP, espacement, trace).

## Les quatre outils

| Outil | Rôle |
|---|---|
| `get_status` | Lecture seule. `name`, `online` (la prise est joignable), `on` (allumée) et `timer` (la minuterie en cours, ou `null`). Deux requêtes une fois la session ouverte. Prise hors ligne : `online: false` et un message, sans erreur. |
| `get_timer` | Lecture seule. La minuterie en cours : `state` (`on` ou `off`, l'état vers lequel la prise ira), `remaining_minutes` et `at` (heure locale de déclenchement), ou `null`. **Une seule requête** : ne lit pas l'état allumé/éteint. |
| `set_status(state, confirm=false)` | Allume (`on`) ou éteint (`off`) la prise **maintenant**. Sans `confirm=true` : aperçu, rien n'est écrit. Rien n'est envoyé si la prise est déjà dans cet état (`unchanged`) ou hors ligne. Une minuterie en cours n'est pas touchée. |
| `set_timer(state, minutes, confirm=false)` | **Dans `minutes` minutes, la prise passera à `state`.** La minuterie est enregistrée **dans la prise** : elle marche même si le serveur est arrêté. Elle remplace la minuterie en cours (il n'y en a qu'une) et ne change pas l'état actuel. `minutes` : de 1 à 1439 (23 h 59) ; **`0` annule** la minuterie. Même règle d'aperçu et de confirmation. |

Exemple de réponse de `get_status` :

```json
{"name": "Prise salon", "online": true, "on": true,
 "timer": {"state": "off", "remaining_minutes": 25, "at": "2026-12-09T20:25:00+01:00"}}
```

« Allume la prise pour 30 minutes » se fait en deux réglages : `set_status(on)` puis `set_timer(off, 30)`.

Jamais renvoyés : adresse MAC, adresse IP, nom du réseau Wi-Fi, position, identifiant complet de la
prise (affiché `…` + 4 caractères), jeton, mot de passe.

## Installation et configuration

```bash
uv sync
```

Dans `.env` (ne jamais les coller dans une conversation) :

| Variable | Rôle |
|---|---|
| `TAPO_USER`, `TAPO_PASSWORD` | Compte TP-Link (celui de l'application Tapo). Obligatoires. |
| `TAPO_DEVICE` | Nom ou identifiant de la prise. Facultatif s'il n'y a qu'une prise Tapo sur le compte. |
| `TAPO_READ_ONLY=true` | Retire `set_status` et `set_timer` : seuls `get_status` et `get_timer` restent. |
| `TAPO_TIMEZONE` | Fuseau des heures affichées (défaut : fuseau local). |
| `TAPO_AUDIT_LOG` | Journal d'audit (défaut `~/.local/state/tapo-mcp/audit.jsonl`, droits 0600). |
| `TAPO_TRACE_API`, `TAPO_TRACE_API_CHARS` | Voir « Tracer les appels ». |
| `TAPO_MIN_REQUEST_INTERVAL_MS` | Délai minimum entre deux requêtes (défaut 250). |
| `TAPO_MCP_TRANSPORT`, `_HOST`, `_PORT`, `_TOKEN`, `_ALLOWED_HOSTS` | Mode HTTP. |
| `TAPO_LOG_LEVEL`, `TAPO_ENV_FILE`, `TAPO_BASE_URL` | Niveau de journal ; chemin du `.env` ; adresse d'entrée du nuage. |

> **Désactivé pour l'instant** : le nuage TP-Link voit la prise hors ligne alors que l'application la pilote
> (constat du 10/12/2026 : `status = 0` et erreur -20571 sur `get_device_info`, firmware 1.3.7, compte et région corrects). Le serveur n'est plus déclaré dans `pyproject.toml`
> (groupe `mcp_kit.servers`) : `home-mcp` et `home-chat` ne le découvrent plus. `uv run tapo-mcp`
> fonctionne toujours. Pour le réactiver, décommentez `tapo_mcp = …` dans `[project.entry-points."mcp_kit.servers"]`
> puis lancez `uv sync`.

## Lancement

```bash
uv run tapo-mcp                         # stdio, pour un client MCP
uv run tapo-mcp --trace                 # une ligne par appel au nuage, sur stderr
uv run home-chat                        # les trois serveurs de la maison + l'agent
```

Déclaration dans un client MCP (`mcp.json`) :

```json
{
  "mcpServers": {
    "tapo": {
      "command": "uv",
      "args": ["run", "--directory", "/chemin/du/depot", "tapo-mcp"],
      "env": { "TAPO_ENV_FILE": "/chemin/du/depot/.env" }
    }
  }
}
```

En HTTP : `uv run tapo-mcp --transport streamable-http --port 8002`. Il écoute sur `127.0.0.1` ;
hors boucle locale, `TAPO_MCP_TOKEN` (16 caractères au moins) est **obligatoire** et les clients
envoient `Authorization: Bearer <jeton>`.

`home-mcp` (HTTP, port attribué par `mcp_kit`) et `home-chat` (stdio) découvrent ce serveur comme les
autres : son nom est celui de son paquet, `tapo_mcp`. Ses outils portent les mêmes noms que ceux du
chauffe-eau (`get_status`…) : quand les deux serveurs sont lancés ensemble, l'agent les voit sous
**`tapo_mcp_get_status`, `tapo_mcp_get_timer`, `tapo_mcp_set_status`, `tapo_mcp_set_timer`** (et
`ariston_mcp_get_status` pour l'autre), sans réglage. Seul le serveur de la prise est choisi : ses
outils gardent leur nom.
Son prompt est `src/tapo_mcp/prompt.fr.md`, livré avec le paquet : `home-chat` l'assemble avec ceux des
autres serveurs choisis, et `mcp-chat --system-prompt-file src/tapo_mcp/prompt.fr.md` l'utilise seul.

## Tracer les appels

Rien n'est affiché par défaut. `--trace` écrit sur stderr une ligne par requête (méthode, chemin,
statut, durée, taille) et le total par outil ; `--trace-bodies` ajoute les corps (`--trace-chars N`).
Jamais écrits : mot de passe, jetons (même dans l'adresse des requêtes), corps de la connexion,
identifiants de la prise. Même en `--trace-bodies`, l'adresse MAC, l'adresse IP, le nom du réseau et
la position que la prise renvoie sont remplacés par `***`.

## Sécurité et comportements à connaître

- **Pas de compilation** : le serveur est en Python pur, il s'installe tel quel sous Termux.
- **Le certificat du nuage.** Les serveurs de TP-Link présentent une chaîne signée par leurs propres
  autorités, absentes des listes du système. Le paquet embarque ces trois certificats d'autorité
  (`src/tapo_mcp/certs/tplink-ca.pem`, repris du dépôt `piekstra/tplink-cloud-api`) et les ajoute
  **uniquement** à la vérification de ce client. La vérification reste active. Derrière un proxy
  HTTPS qui inspecte le trafic et ne connaît pas ces autorités, la connexion échoue : excluez le
  domaine du proxy (`NO_PROXY=tplinkcloud.com`).
- **Aucune requête vers un autre domaine.** Chaque adresse reçue du nuage doit être en `https` sur
  `tplinkcloud.com`, sinon rien n'est envoyé (le jeton ne part pas ailleurs).
- **La session reste en mémoire.** Aucun jeton n'est écrit sur disque. Une connexion par lancement du
  serveur, un renouvellement du jeton sur expiration. Un identifiant refusé ou un compte verrouillé
  n'est **jamais** retenté en boucle (le compte se verrouille après trop d'essais).
- **Vérification par e-mail non gérée.** Si votre compte TP-Link demande un code envoyé par e-mail à la
  connexion, le serveur le dit et s'arrête là.
- Une écriture n'est jamais rejouée après une erreur réseau ou 5xx. Chaque écriture exécutée, même en
  échec, est ajoutée au journal d'audit.
- Le nuage répond parfois « succès » alors que la prise refuse : le serveur lit aussi l'erreur de la
  prise et **relit l'état** après chaque écriture (`pending_sync` si elle n'est pas encore visible).
- Prise **hors ligne** (débranchée, plus de Wi-Fi) : le nuage la garde dans la liste mais ne peut pas
  lui parler. `get_status` et `get_timer` répondent `online: false` ; les écritures sont refusées.

## Tests

```bash
uv run pytest tests/tapo                            # faux nuage, sans réseau
TAPO_LIVE=1 uv run pytest tests/live_tapo           # lectures seules sur le vrai compte
# Écriture réelle (la prise bascule quelques secondes, puis est remise), avec votre accord :
TAPO_LIVE=1 TAPO_LIVE_WRITE=1 uv run pytest tests/live_tapo/test_live_write.py
```
