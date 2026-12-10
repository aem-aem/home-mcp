# Conception – Serveur MCP prise TP-Link Tapo P100

Ce document décrit comment satisfaire `requirements.md`. L'API est décrite dans `api-notes.md`.

## 1. Vue d'ensemble

```mermaid
flowchart LR
    A[Assistant / mcp-chat] -- stdio ou HTTP --> S[tapo_mcp<br/>MCPServer]
    S --> T[tools: get_status, get_timer, set_status, set_timer]
    T --> V[service.py: lecture, validation, plan d'écriture]
    V --> C[TapoClient<br/>httpx async, signature HMAC-SHA1]
    C -- HTTPS --> R[(nuage TP-Link v2 Tapo<br/>hôte régional du compte)]
    R -- passthrough --> P[prise P100]
    T --> G[WriteGate: aperçu / confirmation / relecture]
    G --> U[(audit.jsonl)]
```

Principes repris d'Ariston : tous les chemins et corps dans `endpoints.py`, modèles tolérants, écriture validée, confirmée, relue, aucun secret en sortie. Pièces communes dans `mcp_kit` (masquage des secrets, audit, garde d'écriture, jeton HTTP, espacement, compteur, trace, lanceur).

## 2. Structure

```
src/tapo_mcp/
├── config.py       # TAPO_USER, TAPO_PASSWORD, TAPO_DEVICE, transport, trace, lecture seule
├── endpoints.py    # chemins, corps, constantes de l'application Tapo (seul endroit)
├── signing.py      # Content-MD5 et X-Authorization (HMAC-SHA1)
├── models.py       # DeviceEntry, DeviceInfo (device_on, nickname…), CountdownRule
├── client.py       # TapoClient : connexion, renouvellement, 2 niveaux d'erreur, passthrough
├── service.py      # découverte de la prise, get_status, plans set_status / set_timer
├── tools.py        # get_status, get_timer, set_status, set_timer
└── server.py       # MCPServer, arguments, main()
prompt.fr.md   (dans le paquet)
README-tapo.md
```

La prise est **découverte** comme les autres serveurs (entry point `mcp_kit.servers`, nom `tapo_mcp`, port attribué par `mcp_kit` : voir la spec Ariston, 4.5). **Ses outils ont les mêmes noms que ceux d'Ariston** (`get_status`) : `mcp-chat` les renomme à l'exécution en `tapo_mcp_get_status`… (et `ariston_mcp_get_status`) quand les deux serveurs sont lancés ensemble, et le prompt de la prise écrit `{{tool:get_status}}`. `home_mcp`, `mcp_chat` et `mcp_kit` ne doivent contenir **aucun** mot « tapo » (test `tests/kit/test_no_server_awareness.py`).

## 3. Composants

### 3.1 Signature (`signing.py`)
Pour chaque requête : `Content-MD5 = base64(md5(corps))` ; `X-Authorization: Timestamp=…, Nonce=<uuid4>, AccessKey=<clé d'application>, Signature=<hmac-sha1 hex>` calculée sur `"<content_md5>\n<timestamp>\n<nonce>\n<chemin>"`. Les clés d'application et le format exact sont repris de la documentation de `tplc` ; la tâche 21.1 les confirme par une lecture réelle avant d'écrire le client. Le module est pur (sans réseau) et testé avec des valeurs fixes.

### 3.2 `TapoClient`
- **Session en mémoire** : `token`, `refreshToken`, hôte régional, `terminalUUID` (généré une fois par processus). Rien n'est écrit sur disque.
- **Connexion paresseuse** : `getAccountStatusAndUrl` puis `login`. Contrôle `error_code` **et** l'échec interne de `result` (piège documenté).
- **Garde d'adresse** : tout hôte reçu doit être `https` et sur `tplinkcloud.com` ; sinon erreur et rien n'est envoyé.
- **Erreurs** : `-20651` → renouvellement une fois puis un seul rejeu ; `-20655` → reconnexion une fois ; `-20601`, `-20675`, `-20677` → erreur claire sans nouvel essai (on ne tape pas dans un compte qui se verrouille) ; `-20571` → appareil hors ligne (pas une panne).
- **Réseau** : un verrou (une requête à la fois), espacement des requêtes, 2 nouveaux essais sur erreur réseau/5xx pour les lectures seulement, attente puis nouvel essai sur limitation de débit, jamais de rejeu d'une écriture après erreur réseau ou 5xx, délai de 30 s.
- **Passthrough** : `passthrough(device_id, method, params)` construit `requestData`, double-encode, décode `responseData`, et vérifie l'`error_code` **de l'appareil**.
- **Trace** : `mcp_kit.trace.ApiTrace` avec corps de connexion jamais écrits ; l'identifiant d'appareil, les jetons et l'adresse MAC sont enregistrés comme secrets (masqués par le filtre des journaux).

### 3.3 Découverte de la prise
`TAPO_DEVICE` s'il est donné (nom ou identifiant), sinon la liste des appareils du compte une seule fois par session : une `SMART.TAPOPLUG` → on la prend ; plusieurs → erreur qui liste les **noms** ; aucune → erreur. Le nom est décodé du base64 à l'entrée. Le résultat est gardé pour la session.

### 3.4 `get_status`
1. `get_device_info` (une requête) → `device_on`, nom ; `-20571` → `online: false`.
2. `get_countdown_rules` (une requête) → `timer` (état voulu, minutes restantes) ou nul.
Soit **deux requêtes** une fois la session ouverte et la prise connue. Résultat :
```json
{"name": "Prise salon", "online": true, "on": true,
 "timer": {"state": "off", "remaining_minutes": 25}}
```

### 3.4 bis `get_timer`
Une requête : `get_countdown_rules` → règle suivante (état voulu, minutes restantes, heure locale de déclenchement = maintenant + restant), nombre de règles. Hors ligne (`-20571`) → `online: false`. Ne lit pas l'état de la prise.

### 3.5 `set_status(state, confirm=False)`
1. Valider `state` ; lire l'état ; refuser si hors ligne.
2. Plan : `before = {on, timer}`, `after = {on: voulu, timer: inchangée}`.
3. Sans `confirm` : aperçu, aucune écriture, aucune ligne d'audit. Déjà dans l'état : « inchangé ».
4. Avec `confirm` : `set_device_info {device_on}` ; relecture jusqu'à 3 fois à 2 s d'écart ; `pending_sync` sinon ; audit.

### 3.6 `set_timer(state, minutes, confirm=False)`
1. Valider `state` et `minutes` (1 à 1440, ou 0 pour annuler) ; lire l'état et les règles ; refuser si hors ligne.
2. Plan : `before = {timer actuelle}`, `after = {timer voulue}` ; l'aperçu donne l'heure locale de déclenchement.
3. Avec `confirm` : s'il existe une règle, la modifier (`edit_countdown_rule`) ou la supprimer puis en ajouter une (`remove_countdown_rules` + `add_countdown_rule`) selon ce que la prise accepte (tâche 21.1) ; `minutes = 0` supprime. Une seule règle à la fois (le reste des règles, s'il y en a, est signalé et laissé).
4. L'état de la prise n'est jamais touché. Relecture des règles ; `pending_sync` sinon ; audit.
5. Si l'appareil ou le nuage refuse les commandes de minuterie : erreur explicite, **pas de repli sur une tâche du serveur** (elle mourrait avec lui).

### 3.7 Sécurité et exposition
Identique aux autres serveurs : stdio par défaut ; HTTP sur `127.0.0.1` ; jeton obligatoire hors boucle locale (`TAPO_MCP_TOKEN`) ; comparaison en temps constant ; `TAPO_READ_ONLY` retire les outils d'écriture ; secrets masqués partout.

## 4. Risques

| Risque | Mesure |
|---|---|
| API non officielle, qui change ou se ferme | Lecture seule d'abord, modèles tolérants, erreurs qui nomment la méthode et le champ |
| On imite l'application Tapo (clés de signature) | Décision de l'utilisateur ; agent utilisateur honnête essayé d'abord ; rien de plus que nécessaire |
| Compte verrouillé par trop de connexions | Session en mémoire, un renouvellement, aucun rejeu après `-20601` / `-20675` ; `home-chat` ne lance le serveur qu'une fois par session |
| Vérification par e-mail sur le compte | Erreur claire ; v1 ne la gère pas |
| P100 traitée comme un appareil Kasa (ticket #115) | Client propre qui n'utilise que le nuage et le format Tapo |
| Le nuage dit « succès » mais l'appareil refuse | Lecture de l'`error_code` de l'appareil et relecture de l'état |
| Le nuage ne relaie pas les minuteries | Vérification en lecture avant d'écrire du code (21.1) ; erreur explicite sinon |
| Commande lente (appareil à réveiller) | Délai de 30 s ; message clair ; pas de rejeu |
| Petit modèle qui confirme tout seul | Comme les autres : `mcp-chat --approval confirm-flag` |
