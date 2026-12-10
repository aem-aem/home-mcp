# Plan de réalisation – Serveur MCP chauffe-eau Ariston

Règles : ne jamais afficher ni consigner mot de passe, jeton ou identifiant complet de passerelle ; toute écriture réelle sur le chauffe-eau est demandée à l'utilisateur au préalable et se fait avec restauration dans un `finally` ; `uv` est à `/kiro/.local/bin/uv`.

## 15. Préparation

- [x] 15.1 **Décision sur le code partagé** (design §2, options A, B ou C). Si B : extraire `mcp_kit` sans rien changer au comportement, les 588 tests existants devant tous passer avant de continuer. _Fait : `src/mcp_kit` (logging, audit, write_gate, http_app, pacing, callcount, trace, tooling, config, cli, errors) ; `salfeld_mcp` en dépend ; 588 tests verts._
  _Exigences : 22, 23_
- [x] 15.2 Créer le paquet `ariston_mcp` (`pyproject.toml`, commande `ariston-mcp`), `config.py` (`ARISTON_*`, transport, trace, lecture seule), messages d'erreur qui nomment la variable manquante sans valeur. Tests.
  _Exigences : 22.1, 22.7_

## 16. Lecture

- [x] 16.1 **Vérification en lecture seule sur le vrai chauffe-eau (identifiants dans `.env`)** : connexion, `velis/plants`, `medPlantData`, `plantData`. Noter dans `api-notes.md` : champs réels, valeurs de `mode`, besoin de `appId` et du `User-Agent`, délais, 429.
  _Exigences : 20, 22_
- [x] 16.2 `endpoints.py`, `models.py`, `client.py` (connexion, `ar.authToken`, 401, 429, espacement, trace, compteur) et découverte de la passerelle. Tests avec un faux portail.
  _Exigences : 22.2–22.6_
- [x] 16.3 `get_status` (une requête) et tests : nominal, mode inconnu, champ manquant, portail muet, aucun secret.
  _Exigences : 20_

## 17. Écriture

- [x] 17.1 `set_manual_mode` : validation, plan, aperçu sans écriture, application en deux temps, « inchangé », relecture et `pending`, échec partiel, audit. Tests avec faux portail, y compris l'ordre des écritures et le corps `{old, new}`.
  _Exigences : 21_
- [x] 17.2 **Essai en direct de l'écriture, avec l'accord explicite de l'utilisateur** : lire l'état d'origine, régler 2 douches (l'état d'origine est 1 : avec 1 on n'écrirait que le mode), relire, puis remettre exactement le mode et les douches d'origine. _Fait le 2026-12-04 avec l'accord de l'utilisateur : PROGRAM/1 douche → MANUAL/2 douches, relu sans `pending`, puis restauré (PROGRAM, 1 douche, vérifié)._
  _Exigences : 21, 24.3_

## 18. Exploitation

- [x] 18.1 Transport HTTP, jeton Bearer, règle d'exposition, `--trace`, journal d'audit, `ARISTON_READ_ONLY`. Tests.
  _Exigences : 23.1, 23.2, 22.7_
- [x] 18.2 Prompt `prompts/ariston.fr.md` pour `mcp-chat`, README du serveur, essai avec `mcp-chat --approval confirm-flag`. _Fait le 2026-12-04 : serveur en HTTP + `mcp-chat` + vrai LLM ; « Comment va le chauffe-eau ? » → 1 appel `get_status` ; « passe en manuel pour 3 douches » → aperçu seulement, l'agent demande l'accord, aucune écriture._
  _Exigences : 23.3, 23.4_
- [x] 18.3 Vérification finale critère par critère, recherche de secrets dans le dépôt, nettoyage des fichiers temporaires.
  _Toutes les exigences_

## 19. Plusieurs serveurs ensemble (demandé par l'utilisateur)

- [x] 19.1 `mcp-chat` se connecte à plusieurs serveurs MCP (`--mcp-url` répétable, `URL,VARIABLE` pour un jeton par serveur, noms d'outils en conflit refusés). Tests contre deux vrais serveurs HTTP.
- [x] 19.2 `home-mcp` (+ `mcp_kit.launcher`) : démarre Salfeld et Ariston en une commande, préfixe leurs lignes, arrêt commun. Tests.
- [x] 19.3 `prompts/maison.fr.md` (Salfeld + Ariston, test anti-dérive), README. Essai réel : `home-mcp` + `mcp-chat` avec les deux `--mcp-url` (20 outils), question sur le chauffe-eau et sur le téléphone, lectures seules.
- [x] 19.4 `home-chat` : une commande qui lance les deux serveurs en arrière-plan (session propre, journal dans un fichier) puis `mcp-chat` au premier plan ; la sortie de l'agent (`/quit`, Ctrl-D, Ctrl-C) arrête les serveurs, et inversement. Correctif de `mcp-chat` : un premier Ctrl-C à l'invite interrompt tout de suite (avant, il ne faisait rien jusqu'à Entrée). Essais réels : question, `/quit`, Ctrl-C (code 130, serveurs arrêtés).
- [x] 19.5 Strands et le client OpenAI deviennent des dépendances normales (plus d'extra `agent`) ; les outils de développement ne sont pas installés sous Android (marqueur `sys_platform != 'android'`). `termux.sh` : `uv sync` sans `--no-dev --extra agent`.
- [x] 19.6 `home-chat` passe en **stdio** (demande de l'utilisateur) : `mcp-chat` sait lancer des serveurs lui-même (`--mcp-command [NOM=]COMMANDE`, `--mcp-log`, démarrage et arrêt en parallèle, un `MCP_URL` de l'environnement est ignoré quand une commande est donnée) ; `home-chat` n'a plus de ports ni de lanceur. **Mesure de la vitesse (hypothèse de l'utilisateur, non confirmée)** : prêt en ≈ 2,6 s (HTTP : ≈ 2,7 s), arrêt ≈ 1,0 s (HTTP : ≈ 0,9 s), appel local ≈ 2,7 ms (HTTP : ≈ 5,2 ms) ; le gain est la simplicité. `home-mcp` (HTTP) reste. `mcp_kit.launcher.run_with_foreground` n'est plus utilisé par `home-chat`.
- [x] 19.7 Lancement plus rapide (demande de l'utilisateur) : (1) `mcp-chat` construit le modèle (import du SDK OpenAI, ≈ 0,3 s) **pendant** que les serveurs démarrent ; (4) `home-chat` demande quels serveurs lancer (menu numéroté des paquets `salfeld_mcp`, `ariston_mcp`, `tapo_mcp` ; numéro(s) ou `*` ; `--servers` répond d'avance ; sans terminal : tous) et le prompt suit le choix (`home_mcp/prompt.py`, `maison.fr.md` en est la version complète, vérifiée par un test) ; (5) `termux.sh` : `uv sync --compile-bytecode` et lancement direct sans `uv run`. Mesure : « Connecté » en ≈ 2,2 à 2,7 s avec les trois serveurs (≈ 2,6 s avant) : le gain attendu (≈ 0,3 s) est de l'ordre du bruit de mesure ; le vrai gain est de ne pas lancer les serveurs inutiles.
- [x] 19.8 **Serveurs découverts à l'exécution** (principe de conception demandé par l'utilisateur) : `mcp_kit.discovery` (entry points `mcp_kit.servers`, nom = paquet Python) et `mcp_kit.ports` (ports décidés par `mcp_kit`, plage 8100–8999) ; prompts livrés dans chaque paquet (`prompt.fr.md`, outils en `{{tool:nom}}`), assemblés par `home_mcp.prompt` ; `mcp_chat` nomme les serveurs (`NOM=`) et ne préfixe les outils qu'en cas de conflit ; `home-mcp` (`--list`, `--only`) et `home-chat` réécrits sans aucun nom de serveur ; `prompts/` supprimé. Tests : `tests/kit/` (dont `test_no_server_awareness.py`), `tests/home/`, `tests/chat/test_multi_server.py`. Essai réel : 3 serveurs découverts, 24 outils, `ariston_mcp_get_status` / `tapo_mcp_get_status`, menu dans un pseudo-terminal, aucun processus restant.
  _Exigences : 25.1 à 25.6_
