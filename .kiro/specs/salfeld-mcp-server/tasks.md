# Plan de réalisation – Serveur MCP Salfeld Child Control

Chaque tâche renvoie aux exigences de `requirements.md` et aux sections de `design.md`. Les tâches se font dans l'ordre. Avant de considérer une tâche terminée : `uv run ruff check`, `uv run ruff format --check` et `uv run pytest` doivent passer.

Règles pour tout le plan :
- Ne jamais afficher, journaliser ni consigner le mot de passe, l'e-mail ou l'identifiant de session.
- Le téléphone de test est un vrai appareil. Chaque essai d'écriture en direct est demandé à l'utilisateur au préalable, est réversible et se fait dans un bloc `finally` qui restaure l'état.
- `uv` se trouve à `/kiro/.local/bin/uv`.

## 1. Socle du projet

- [x] 1.1 Initialiser le projet avec `uv` (`pyproject.toml`, layout `src/salfeld_mcp`, Python ≥ 3.11, script d'entrée `salfeld-mcp = salfeld_mcp.server:main`). Dépendances : `mcp`, `httpx`, `pydantic`, `python-dotenv`. Dépendances de développement : `pytest`, `pytest-asyncio`, `respx`, `ruff`. Figer les versions dans `uv.lock`.
  _Exigences : 10.1 · Design : 2, 3_
- [x] 1.2 Créer `.gitignore` (`.env`, `.venv`, `__pycache__`, `audit.jsonl`, `.pytest_cache`, `.ruff_cache`) et `.env.example` sans valeurs réelles. Vérifier que `.env` existant n'est pas suivi.
  _Exigences : 10.3_
- [x] 1.3 Écrire `config.py` : `Settings` (variables du design 4.1), chargement env puis `.env`, erreur nommant la variable manquante sans valeur, `__repr__` masqué. Tests unitaires.
  _Exigences : 1.1, 1.2, 1.6_
- [x] 1.4 Écrire `errors.py` (hiérarchie du design 6) et `logging_setup.py` (stderr uniquement, filtre qui masque e-mail, mot de passe, identifiant de session). Tests : un secret placé dans un message est remplacé par `***`.
  _Exigences : 1.6, 9.6_

## 2. Client du portail

- [x] 2.1 Écrire `portal/endpoints.py` pour les points d'accès déjà vérifiés : login, logout, devices, statusinfo, extension (lecture), totaltimesperiod, bydatesall, getlastusagedates, applist/cb, applist/cb-allowed, weblist. Aucun chemin du portail ailleurs dans le code.
  _Exigences : 9.1 · Design : 4.3_
- [x] 2.2 Écrire `portal/client.py` : connexion paresseuse, en-têtes `X-sessionId`, `X-pcId`, `User-Agent`, verrou de sérialisation, délais 10 s / 30 s, 2 nouvelles tentatives sur GET (erreurs réseau, 429, 5xx), aucune sur POST, gestion 401 (reconnexion unique) et détection `X-Mfa-Required`, `aclose()` avec déconnexion au mieux.
  _Exigences : 1.3, 1.4, 1.5, 1.7, 9.3, 9.4, 9.5_
- [x] 2.3 Tests du client avec `respx` : session réutilisée, 401 puis reconnexion unique puis succès, second 401 → `AuthError`, MFA → `MfaRequiredError` sans boucle, pas de retry sur POST, retries sur GET, temporisation sur 429, corps et en-têtes absents des journaux.
  _Exigences : 1.3–1.7, 9.3, 9.4_
- [x] 2.4 Écrire `portal/models.py` (modèles permissifs `extra="allow"`) pour l'appareil, l'état, les totaux, le rapport d'utilisation, les entrées d'application et de liste web. Une réponse sans champ obligatoire lève `UnexpectedResponseError(endpoint, field)`. Tests avec des réponses réelles anonymisées issues de `api-notes.md`.
  _Exigences : 9.2 · Design : 4.4_
- [x] 2.5 Écrire `format.py` : durées lisibles `{seconds, text}`, sentinelle `2017-01-01 00:00:00` → aucune heure, détection d'obsolescence (> 24 h). Tests.
  _Exigences : 3.2, 3.3, 3.4_

## 3. Appareils et état (premiers outils)

- [x] 3.1 Écrire `services/devices.py` : liste en direct, résolution par id ou nom sans casse, appareil unique par défaut, erreurs d'ambiguïté avec candidats, refus des appareils Windows pour les outils Android. Tests.
  _Exigences : 2.1–2.6_
- [x] 3.2 Écrire `services/status.py` et les outils `list_devices` et `get_device_status` (`readOnlyHint=true`). Tests simulés.
  _Exigences : 2.1, 3.1–3.4_
- [x] 3.3 Écrire `server.py` (MCPServer, cycle de vie du client, enregistrement des outils de lecture, `main()` en stdio). Tester le démarrage et la liste des outils.
  _Exigences : 8.4, 10.1_
- [x] 3.4 **Test en direct (lecture seule)** : `SALFELD_LIVE=1 uv run pytest tests/live -k devices`. Vérifier que `list_devices` et `get_device_status` renvoient l'appareil « Test » et que le mot de passe n'apparaît nulle part.
  _Exigences : 11.2_

## 4. Rapports d'utilisation

- [x] 4.1 Écrire `safety/validation.py` pour les plages de dates (ISO valide, `from ≤ to`, 31 jours maximum). Tests.
  _Exigences : 4.5, 4.6_
- [x] 4.2 **Découverte (lecture seule)** : déterminer la signification du `{n}` dans `cbusage/bydatesall/{from}/{to}/{n}` en comparant plusieurs valeurs, et noter le résultat dans `api-notes.md`.
  _Design : 9_
- [x] 4.3 Écrire `services/reports.py` et les outils `get_usage_totals`, `get_app_usage`, `get_usage_dates`, `get_activity_history`, avec limite de lignes et indicateur `truncated`. Tests.
  _Exigences : 4.1–4.7_
- [x] 4.4 Test en direct (lecture seule) pour les quatre outils sur la date du jour.
  _Exigences : 11.2_

## 5. Règles : applications, Autorisé PLUS, liste web, limites

- [x] 5.1 **Découverte des codes (lecture seule)** : croiser les valeurs `kind` et `optType` de `applist/cb`, `applist/cb-allowed` et `weblist` avec les libellés de l'interface du portail (consultables sur l'appareil de test). Écrire `portal/codes.py` avec repli « inconnu ». Tests des codes connus et inconnus. Documenter dans `api-notes.md`.
  _Exigences : 5.5 · Design : 4.4_
- [x] 5.2 Écrire `services/rules.py` et les outils `list_apps`, `list_allowed_plus`, `list_web_list` avec filtres et limite. Tests.
  _Exigences : 5.1, 5.2, 5.3_
- [x] 5.3 **Découverte des limites (lecture seule)** : repérer dans le client les clés de `cbsettings?key=…` pour la limite de l'appareil (quotidienne, hebdomadaire, mensuelle, par jour, plages bloquées), les lire sur l'appareil de test, documenter dans `api-notes.md`.
  _Exigences : 5.4_
- [x] 5.4 Écrire l'outil `get_device_limits` à partir des clés confirmées. Test simulé et test en direct en lecture seule.
  _Exigences : 5.4, 11.2_

## 6. Demandes et codes temps (REPORTÉ)

Décision de l'utilisateur : cette partie est gardée pour plus tard. Elle n'est pas dans la v1 en cours ; les tâches restent ci-dessous, non cochées, pour une version ultérieure.

- [ ] (reporté) 6.1 **Découverte (lecture seule)** : sonder `notification`, `notification/count`, `notification/extensionRequest` et `allusers/tan` (GET seulement), consigner les formes dans `api-notes.md`. Si un point d'accès n'est pas clairement en lecture seule, ne pas l'appeler et exclure l'outil correspondant.
  _Exigences : 6.1, 6.2_
- [ ] (reporté) 6.2 Écrire `services/requests_.py` et les outils `list_requests` et `list_time_codes` (si 6.1 confirme la lecture seule). Tests.
  _Exigences : 6.1, 6.2_

## 7. Garde d'écriture, validation et audit

- [x] 7.1 Compléter `safety/validation.py` : minutes de prolongation (entier 0–480, multiple de 5, aide `validate_duration_minutes`), heure de fin (multiple de 5 minutes, futur, 7 jours maximum, fuseau `SALFELD_TIMEZONE`), domaine (nom d'hôte valide en minuscules). Tests aux limites.
  _Exigences : 7.4, 7.5_
- [x] 7.2 Écrire `safety/audit.py` : JSONL en ajout seul, droits `0600`, liste blanche de champs, répertoire créé si besoin. Tests : aucun secret dans le fichier, une ligne par écriture, y compris les échecs.
  _Exigences : 7.7_
- [x] 7.3 Écrire `safety/write_gate.py` (décorateur `@write_tool`) : sans `confirm=true`, aperçu sans aucun appel d'écriture ; avec `confirm=true`, application, relecture, avant/après, `pending_sync`, audit. Tests : zéro POST sans confirmation, relecture après POST, audit écrit.
  _Exigences : 7.2, 7.3, 7.6, 7.7, 7.8 · Design : 4.7_
- [x] 7.4 Mettre en place le mode `SALFELD_READ_ONLY` : les outils d'écriture ne sont pas enregistrés. Test de la liste exacte des outils dans chaque mode, et test qu'aucun outil exclu n'existe (suppression de données, appareil ou compte, Self-Control, mot de passe, MFA, licence, captures d'écran, messages, sonnerie).
  _Exigences : 8.1–8.4_

## 8. Outils d'écriture

Pour chaque outil : service d'action, outil MCP avec `confirm`, tests simulés (aperçu, application, validation, audit), puis essai en direct réversible **seulement après l'accord de l'utilisateur**.

- [x] 8.1 (essai en direct fait le 2026-11-28 : écriture acceptée, relecture immédiate à 0 = `pending_sync`, état final remis à 0 ; voir `api-notes.md`) `set_extension` (`cbsync/allusers/extension`, `{extTime}`). Essai en direct : accorder 1 minute, relire, remettre à 0.
  _Exigences : 7.1, 7.3, 11.3_
- [x] 8.2 (essai en direct fait le 2026-11-28 : l'appareil répond en environ 1 s ; l'outil attend jusqu'à ~15 s) `sync_device` (`action/SyncNowAsync`). Essai en direct.
  _Exigences : 7.1_
- [x] 8.3 (essai en direct fait le 2026-11-28 : désactivation, blocage, annulation et fin naturelle du blocage confirmés ; fuseau = heure de Paris ; blocage et écran de blocage constatés sur le téléphone par l'utilisateur) **Vérification du fuseau horaire** puis `block_device_until`, `disable_monitoring_until` et `cancel_block` (`cbsettings`). Essai en direct : blocage de 2 minutes, relire `untilDateTime`, annuler ; consigner dans `api-notes.md` si l'heure est interprétée en heure du navigateur ou de l'appareil, et confirmer la valeur de `untilAction` pour « désactiver jusqu'à ».
  _Exigences : 7.1, 7.5 · Design : 9_
- [x] 8.4 (fait le 2026-11-28, en lecture du code et en lecture seule sur le portail ; voir `api-notes.md`) **Découverte des écritures de la liste web** : lire dans le client la forme exacte de l'ajout, de la modification et de la suppression d'une entrée (sans les appeler). Documenter dans `api-notes.md`. Si la forme reste incertaine, laisser les outils web désactivés et le signaler.
  _Exigences : 7.1_
- [x] 8.5 (essais en direct faits le 2026-11-28 : ajout, passage en « bloqué » (contrôlé par l'utilisateur sur le portail et le téléphone) et suppression de `franceinfo.fr`) `set_web_entry` et `remove_web_entry`.
  _Exigences : 7.1_
- [x] 8.6 (essai en direct fait le 2026-11-28 sur « ACOVA Control » : bloqué puis remis en « autorisé », seul `kind` modifié, état d'origine restauré ; l'effet sur le téléphone n'a pas été observé) **Découverte de l'écriture du niveau d'accès d'une application**, puis `set_app_access_level`.
  _Exigences : 7.1_

## 9. Finition

- [x] 9.1 Écrire le README : avertissement « non officiel », installation, variables d'environnement, catalogue d'outils, exemple de configuration de client MCP, mode lecture seule, avertissement de sécurité (ne jamais coller les identifiants dans une conversation), limites connues.
  _Exigences : 10.2_
- [x] 9.2 (écrite ; le blocage exige aussi `SALFELD_LIVE_BLOCK=1`, tient 30 s par défaut ; exécutée le 2026-11-28, blocage constaté sur le téléphone par l'utilisateur) Compléter la suite en direct : lecture seule avec `SALFELD_LIVE=1` ; écritures avec `SALFELD_LIVE_WRITE=1`, avec restauration dans `finally`.
  _Exigences : 11.2, 11.3_
- [x] 9.3 Vérification finale de bout en bout : démarrer le serveur en stdio, lister les outils, appeler `list_devices` et `get_device_status`, tester un aperçu d'écriture sans confirmation. Parcourir les 11 exigences et contrôler chaque critère ; signaler tout critère non vérifiable.
  _Toutes les exigences_
- [x] 9.4 Nettoyage : supprimer les fichiers temporaires de découverte (`/tmp/salfeld`, `/tmp/tooling`) et vérifier qu'aucun secret ni identifiant de session n'est présent dans le dépôt (`grep` sur le mot de passe sans l'afficher).
  _Exigences : 1.6, 10.3_

## 10. Transport Streamable HTTP du serveur (exigence 12)

- [x] 10.1 Ajouter `--transport`, `--host` et `--port` (et les variables `SALFELD_MCP_*`) à `salfeld-mcp`. Le mode stdio reste le défaut et inchangé. Vérifier l'API de `MCPServer` 2.x pour obtenir l'application ASGI.
  _Exigences : 12.1, 12.2_
- [x] 10.2 Écrire le middleware `BearerAuth` (comparaison en temps constant, 401 sinon), la règle « hôte hors boucle locale sans jeton = refus », l'avertissement sans jeton, et le masquage du jeton dans les journaux. Tests : sans jeton, mauvais jeton, bon jeton, refus de démarrage, jeton absent des journaux.
  _Exigences : 12.3, 12.4, 12.5, 12.6_
- [x] 10.3 (fait avec un vrai Uvicorn et un vrai client MCP dans les tests ; le processus lui-même n'a pas pu être lancé ici, l'outil bloque les commandes qui démarrent un serveur) Test de bout en bout : démarrer le serveur en HTTP sur un port libre, s'y connecter avec le client MCP (avec et sans jeton), lister les outils. Documenter dans le README.
  _Exigences : 12.1–12.7_

## 11. Agent générique `mcp-chat` en ligne de commande (exigences 13 à 16)

- [x] 11.1 **Compatibilité (avec l'accord de l'utilisateur pour installer)** : ajouter l'extra `agent` (`strands-agents[openai]`) et la commande `mcp-chat`, vérifier que `mcp` 2.x et Strands cohabitent et que `MCPClient` atteint un serveur MCP en HTTP, avec et sans jeton. Si ce n'est pas le cas, appliquer le repli décrit dans le design 11.3 après en avoir parlé à l'utilisateur.
  _Exigences : 13.2, 13.4, 13.7_
- [x] 11.2 Écrire `mcp_chat/config.py` : paramètres, variables, `.env`, priorités, nom de la variable du jeton, messages d'erreur qui nomment l'élément manquant, clé uniquement par l'environnement. Tests.
  _Exigences : 13.2, 13.4, 14.1–14.3, 14.8_
- [x] 11.3 Écrire le prompt par défaut générique `mcp_chat/prompts/default.md` et son chargement (date, fuseau injectés ; fichier remplaçable), puis le prompt Salfeld `prompts/salfeld.fr.md` hors du paquet. Tests : le prompt par défaut ne mentionne pas Salfeld.
  _Exigences : 14.4–14.6_
- [x] 11.4 Écrire `approval.py` : politiques `writes`, `confirm-flag` et `none`, interruption avant l'appel, refus par `cancel_tool`, validité pour un seul appel, détection par `readOnlyHint`. Tests avec de faux outils MCP : lecture libre, écriture suspendue, outil sans annotation traité comme une écriture, aperçu libre en `confirm-flag`, refus, approbation, une approbation ne vaut pas deux appels.
  _Exigences : 15.1–15.6_
- [x] 11.5 Écrire `core.py` (`ChatAgent` : création, `ask`, `resolve`, `reset`, `set_prompt`, `--read-only`) sans aucune entrée-sortie. Tests avec un faux modèle. Test d'indépendance : aucun import de `salfeld_mcp` ni mot « salfeld » dans le paquet `mcp_chat`.
  _Exigences : 13.3, 13.5, 14.7, 15.7, 16.1_
- [x] 11.6 Écrire `cli.py` et la commande `mcp-chat` (conversation, question unique, `/prompt`, `/reset`, `/quit`, affichage des approbations). Tests de la boucle avec des entrées simulées.
  _Exigences : 13.1, 13.5, 14.4_
- [ ] 11.7 (**en attente des réglages du LLM de l'utilisateur** : `LLM_BASE_URL`, `LLM_MODEL` et `LLM_API_KEY` ne sont pas encore dans `.env`) **Essai en direct (lecture seule d'abord)** : démarrer le serveur Salfeld en HTTP, lancer `mcp-chat` avec le LLM de l'utilisateur et le prompt Salfeld, poser des questions de lecture, puis un aperçu d'écriture et un refus d'approbation. Les écritures réelles ne se font qu'avec l'accord de l'utilisateur.
  _Exigences : 13, 14, 15_
- [x] 11.8 Compléter le README : lancement du serveur en HTTP, de l'agent avec le serveur Salfeld et avec un autre serveur, variables, changement de prompt, politiques d'approbation, et la section Termux (non vérifié, alternative d'une interface Web ouverte depuis le téléphone).
  _Exigences : 16.4_

- [x] 11.9 Réponse coupée par `max_tokens` : message qui donne la limite et le réglage à changer (au lieu de « Échec de l'appel au LLM ou à un outil (MaxTokensReachedException) »), conversation qui continue, plafond par défaut relevé de 1000 à 4000. Tests contre un vrai serveur MCP avec un faux modèle qui s'arrête sur `max_tokens`, avant et après un appel d'outil.
  _Exigences : 13.9_

- [x] 11.10 Historique à l'invite : `readline` chargé au démarrage de la vraie console (`enable_line_editing`), réponses d'approbation retirées de l'historique, repli sans historique si `readline` manque. Vérifié dans un vrai pseudo-terminal (↑ puis Entrée renvoie le message précédent) et par des tests.
  _Exigences : 13.10_

## 13. Traces (exigences 17 et 18)

- [x] 13.1 Trace des appels au portail : `portal/trace.py` (event hooks `httpx`), modes `off` (défaut), `calls`, `bodies`, options `--trace`, `--trace-bodies` et `--trace-chars` (rien n'est affiché sans option), variables `SALFELD_TRACE_API` et `SALFELD_TRACE_API_CHARS`. Tests : une ligne par appel, nouvelles tentatives, erreur réseau, aucun secret ni corps de `login*` dans aucun mode, corps non consommé, longueurs. Vérifié sur le vrai portail dans les deux modes.
  _Exigences : 17_
- [x] 13.2 Trace des tours de l'agent : `trace.py`, `trace_hook.py`, rappel `ChatAgent.on_event`, options `--trace` et `--trace-chars`. Tests : appel et résultat, numérotation par question, approbation sans ligne en double, refus, cœur silencieux, stderr seulement, masquage des secrets.
  _Exigences : 18_

## 14. Sobriété des appels (exigence 19)

- [x] 14.1 Mesurer les appels par flux (faux portail qui compte), puis : compteur par appel d'outil journalisé, espacement des requêtes, cache de la liste des appareils réservé aux lectures, écritures avec liste fraîche, une lecture en moins dans `set_web_entry` et `remove_web_entry`. Tests : compteur isolé par tâche, espacement, cache (TTL, TTL 0, revérification d'un échec, id changé jamais utilisé par une écriture, les 8 outils d'écriture demandent une liste fraîche).
  _Exigences : 2.5, 19_

## 12. Interface simple pour Termux (REPORTÉ)

Décision de l'utilisateur : plus tard. La séparation du cœur (11.5) la prépare ; aucune interface n'est écrite dans cette version.

- [ ] (reporté) 12.1 Petite application Starlette qui sert une page unique et des points d'accès `ask` et `approvals` au-dessus du cœur de l'agent, utilisable depuis le navigateur d'un téléphone.
