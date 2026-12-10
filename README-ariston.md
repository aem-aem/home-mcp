# ariston-mcp

Serveur MCP **non officiel** qui permet à un assistant IA de lire l'état d'un chauffe-eau
**Ariston Velis** (réglé en nombre de douches) et de le passer en mode manuel, à travers le portail
Ariston NET (`www.ariston-net.remotethermo.com`).

> **Avertissement.** Ariston ne propose pas d'API publique. Ce serveur utilise l'API que le portail
> et l'application utilisent, sans documentation ni garantie : elle peut changer à tout moment et
> casser le serveur. Ce projet n'est ni développé, ni approuvé, ni soutenu par Ariston. Utilisez-le
> avec votre propre compte, pour un usage personnel. Chauffer plus de douches consomme plus
> d'énergie : les modifications demandent une confirmation explicite.

Il vit dans le même dépôt que `salfeld-mcp` et en partage les pièces de sécurité (paquet `mcp_kit` :
masquage des secrets, journal d'audit, garde d'écriture, jeton HTTP, espacement des requêtes, trace).

## Les deux outils

| Outil | Rôle |
|---|---|
| `get_status` | Lecture seule. Renvoie `mode` (`{name, code}` : `MANUAL`, `PROGRAM`, `NIGHT` ou `unknown` avec le code brut), `heating` (il chauffe en ce moment) et `showers_ready` (douches prêtes). **Une seule requête** au portail une fois la session ouverte. |
| `set_manual_mode(showers, confirm=false)` | Passe en mode manuel et règle le nombre de douches demandées (de 1 au maximum du chauffe-eau, lu sur le portail). Sans `confirm=true` : aperçu, rien n'est écrit. N'écrit que ce qui diffère de l'état actuel (mode, puis douches) ; si tout est déjà réglé, répond `unchanged`. Relit ensuite l'état et signale `pending_sync` si le portail ne le montre pas encore. |

Exemple de réponse de `get_status` :

```json
{"mode": {"name": "PROGRAM", "code": 5}, "heating": false, "showers_ready": 1}
```

Le chauffe-eau **reste en mode manuel** après `set_manual_mode` : aucun outil ne remet le mode
programme (ni la température, l'éco, la marche/arrêt, la programmation). Faites-le depuis
l'application Ariston.

## Installation et configuration

```bash
uv sync
cp .env.example .env     # puis renseignez les variables ARISTON_*
```

Dans `.env` (ne jamais les coller dans une conversation) :

| Variable | Rôle |
|---|---|
| `ARISTON_USER`, `ARISTON_PASSWORD` | Compte Ariston NET. Obligatoires. |
| `ARISTON_GATEWAY_ID` | Identifiant de la passerelle. Facultatif s'il n'y a qu'une installation : le serveur la découvre (`velis/plants`). |
| `ARISTON_READ_ONLY=true` | Retire `set_manual_mode` : seul `get_status` reste. |
| `ARISTON_AUDIT_LOG` | Journal d'audit (défaut `~/.local/state/ariston-mcp/audit.jsonl`, droits 0600). |
| `ARISTON_TRACE_API`, `ARISTON_TRACE_API_CHARS` | Voir « Tracer les appels ». |
| `ARISTON_MIN_REQUEST_INTERVAL_MS` | Délai minimum entre deux requêtes (défaut 250). |
| `ARISTON_MCP_TRANSPORT`, `_HOST`, `_PORT`, `_TOKEN`, `_ALLOWED_HOSTS` | Mode HTTP (voir plus bas). |
| `ARISTON_LOG_LEVEL`, `ARISTON_ENV_FILE`, `ARISTON_BASE_URL` | Niveau de journal ; chemin du `.env` ; adresse du portail. |

## Lancement

```bash
uv run ariston-mcp                        # stdio, pour un client MCP
uv run ariston-mcp --trace                # avec une ligne par appel au portail, sur stderr
```

Déclaration dans un client MCP (`mcp.json`) :

```json
{
  "mcpServers": {
    "ariston": {
      "command": "uv",
      "args": ["run", "--directory", "/chemin/du/depot", "ariston-mcp"],
      "env": { "ARISTON_ENV_FILE": "/chemin/du/depot/.env" }
    }
  }
}
```

### Mode HTTP

```bash
uv run ariston-mcp --transport streamable-http --port 8001
```

Il écoute sur `127.0.0.1` par défaut, à l'adresse `/mcp`. Hors boucle locale, `ARISTON_MCP_TOKEN`
(au moins 16 caractères) est **obligatoire** et les clients doivent envoyer
`Authorization: Bearer <jeton>` (comparaison en temps constant, 401 sinon). Sans jeton sur la boucle
locale, un avertissement rappelle que tout programme de la machine peut appeler le serveur.

### Tracer les appels

Rien n'est affiché par défaut. `--trace` (ou `ARISTON_TRACE_API=calls`) écrit sur stderr une ligne par
requête (méthode, chemin, statut, durée, taille) et le total par outil ; `--trace-bodies` ajoute les
corps (`--trace-chars N` pour leur longueur). Jamais écrits : mot de passe, jeton de session, corps de
la connexion, identifiant de passerelle (affiché `***`).

## Utilisation avec `mcp-chat`

```bash
uv run ariston-mcp --transport streamable-http --port 8001     # premier terminal
uv run mcp-chat --mcp-url http://127.0.0.1:8001/mcp \
  --base-url https://votre-llm.example/v1 --model nom-du-modele \
  --system-prompt-file src/ariston_mcp/prompt.fr.md --approval confirm-flag    # second terminal
```

Pour utiliser le chauffe-eau **et** les autres serveurs dans la même conversation, `uv run home-chat`
les découvre, les lance et assemble leurs prompts ; `home-mcp` les sert en HTTP et `mcp-chat` accepte
plusieurs `--mcp-url` (voir le README principal, « Plusieurs serveurs MCP à la fois »). Le serveur
s'appelle `ariston_mcp`, comme son paquet.

Avec `--approval confirm-flag`, l'agent demande votre accord avant tout appel qui porte
`confirm=true`. Le prompt `src/ariston_mcp/prompt.fr.md` (livré avec le paquet) impose en plus l'aperçu avant toute modification.

## Sécurité et comportements à connaître

- Les identifiants restent dans `.env` et l'environnement ; ils ne sont ni dans les journaux, ni dans
  les erreurs, ni dans les réponses des outils. L'identifiant de passerelle n'apparaît jamais en
  entier.
- Une écriture n'est jamais rejouée automatiquement après une erreur réseau ou 5xx (une attente puis
  un nouvel essai ne se fait que sur un HTTP 429, où le portail n'a rien pris en compte).
- Chaque écriture exécutée, même en échec, est ajoutée au journal d'audit. Si le passage en mode
  manuel réussit mais que le réglage des douches échoue, l'erreur le dit et donne l'état relu.
- Le portail est lent (de l'ordre de 3 s par lecture) : un `set_manual_mode` confirmé prend une
  vingtaine de secondes avec la relecture.
- Le serveur s'identifie par un `User-Agent` clair (`ariston-mcp/x.y`) ; le portail l'accepte.
- Un jeton de session invalide fait répondre le portail **405** (et non 401) à une lecture : le
  client s'en sert comme signal pour se reconnecter une fois.

## Tests

```bash
uv run pytest tests/ariston                          # faux portail, sans réseau
ARISTON_LIVE=1 uv run pytest tests/live_ariston      # lectures seules sur le vrai chauffe-eau
# Écriture réelle, avec restauration, seulement avec votre accord :
ARISTON_LIVE=1 ARISTON_LIVE_WRITE=1 uv run pytest tests/live_ariston/test_live_write.py
```
