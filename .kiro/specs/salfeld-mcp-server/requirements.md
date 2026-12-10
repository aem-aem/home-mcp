# Exigences – Serveur MCP Salfeld Child Control

## Introduction

Un serveur MCP (Model Context Protocol) qui permet à un assistant IA de consulter et de gérer le compte parent Salfeld Child Control via le portail web (`https://portal.salfeld.net`). Le téléphone Android de l'enfant exécute l'application Child Control. Le portail est le seul endroit où l'on modifie les limites et les filtres.

Salfeld ne propose aucune API publique. Le serveur utilise la même API REST que le client web du portail (voir `api-notes.md`). Cette approche est non officielle et peut cesser de fonctionner si Salfeld modifie le portail.

Décisions prises avec l'utilisateur :
- Intégration : appels HTTP directs à l'API du portail (pas d'automatisation de navigateur).
- Langage : Python 3.11, géré avec `uv`.
- Périmètre : outils en lecture seule et outils d'écriture à faible risque. Toute écriture exige une confirmation explicite.
- Appareils ciblés : Android (« CB ») en v1. Windows (« CC ») est hors périmètre en v1.
- Les identifiants viennent des variables d'environnement ou d'un fichier `.env`. Le compte de test n'a pas de 2FA.
- Pas de saisie : tout se règle par pas de 5 minutes (prolongations, limites par application, heures de fin de blocage ou de désactivation), sauf les « horaires bloqués » (Blocked Times) des limites de l'appareil (Device limit), qui se règlent par pas de 15 minutes.
- Prolongation : une nouvelle valeur remplace la précédente, elle ne s'y ajoute pas (confirmé sur le portail web).
- Langue : les documents du spec sont en français. Les noms d'outils MCP, variables d'environnement et le code restent en anglais.

## Glossaire

- **Portail** : le portail web Salfeld et son API REST.
- **Appareil** : un téléphone d'enfant enregistré dans le compte, identifié par `deviceId`.
- **Outil d'écriture** : tout outil MCP qui modifie un état dans le portail ou sur un appareil.
- **Prolongation** (extension) : minutes supplémentaires accordées en plus des limites du jour.
- **Bloquer jusqu'à / Désactiver jusqu'à** : bloquer temporairement l'appareil, ou désactiver Child Control, jusqu'à une heure donnée.

## Exigences

### Exigence 1 – Authentification et session

**Récit utilisateur :** En tant que parent, je veux que l'assistant se connecte à mon compte sans que je tape mes identifiants dans la conversation, afin que mon mot de passe reste hors des échanges et des journaux.

#### Critères d'acceptation
1. QUAND le serveur démarre, LE serveur DOIT lire `SALFELD_EMAIL` et `SALFELD_PASSWORD` dans l'environnement du processus, ou dans un fichier `.env` si les variables ne sont pas définies.
2. SI l'une des variables est absente, ALORS LE serveur DOIT échouer au démarrage avec une erreur qui nomme la variable manquante sans afficher aucune valeur.
3. QUAND le premier appel d'outil nécessite le portail, LE serveur DOIT se connecter une fois et réutiliser l'identifiant de session pour les appels suivants.
4. SI un appel renvoie HTTP 401 sans l'en-tête `X-Mfa-Required`, ALORS LE serveur DOIT se reconnecter une fois et rejouer cet appel une seule fois.
5. SI le portail indique que la MFA est requise, ALORS LE serveur DOIT renvoyer une erreur claire disant que les comptes avec MFA ne sont pas pris en charge dans cette version, et NE DOIT PAS réessayer en boucle.
6. LE serveur NE DOIT PAS écrire le mot de passe, l'identifiant de session ni l'adresse e-mail dans les journaux, les sorties d'outils ou les messages d'erreur.
7. QUAND le serveur s'arrête, LE serveur DOIT appeler la déconnexion au mieux de ses moyens.

### Exigence 2 – Découverte et sélection des appareils

**Récit utilisateur :** En tant que parent avec un ou plusieurs téléphones d'enfants, je veux désigner les appareils par leur nom, afin de ne pas manipuler d'identifiants techniques.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil qui liste tous les appareils avec identifiant, nom, type (Android ou Windows), fabricant, version de l'OS ou de l'application, et heure de dernière synchronisation.
2. QUAND un outil prend un argument `device`, LE serveur DOIT accepter soit l'identifiant, soit le nom de l'appareil sans tenir compte de la casse.
3. SI un nom correspond à plusieurs appareils, ALORS LE serveur DOIT renvoyer une erreur listant les candidats et NE DOIT PAS deviner.
4. QUAND le compte contient exactement un appareil et que `device` est omis, LE serveur DOIT utiliser cet appareil. S'il y en a plusieurs, ALORS LE serveur DOIT renvoyer une erreur demandant `device`.
5. LE serveur DOIT résoudre les appareils à partir de la liste en direct et NE DOIT PAS s'appuyer sur des identifiants stockés dans la configuration. Les outils de lecture PEUVENT réutiliser la liste pendant une durée courte et réglable (60 s par défaut, `SALFELD_DEVICE_CACHE_SECONDS`, 0 pour la couper) ; les outils d'écriture DOIVENT toujours relire la liste en direct, et un appareil introuvable ou ambigu DOIT être revérifié sur une liste fraîche avant d'échouer.
6. SI un appareil Windows est sélectionné pour un outil réservé à Android, ALORS LE serveur DOIT renvoyer une erreur claire « non pris en charge dans cette version ».

### Exigence 3 – État de l'appareil (lecture seule)

**Récit utilisateur :** En tant que parent, je veux demander combien de temps mon enfant a utilisé et ce qui est autorisé en ce moment.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil qui renvoie, pour un appareil : le temps utilisé aujourd'hui, le temps restant aujourd'hui, les minutes de prolongation actives, l'état de blocage ou de désactivation avec son heure de fin, la dernière application utilisée, si l'appareil est en cours d'utilisation, le niveau de batterie, l'heure de dernière synchronisation, et l'état de la licence avec les jours restants.
2. LE serveur DOIT renvoyer les durées en secondes accompagnées d'une chaîne lisible.
3. QUAND le portail utilise la date sentinelle `2017-01-01 00:00:00` pour « pas d'heure de fin », LE serveur DOIT indiquer l'état « aucun » et non une date.
4. SI la dernière synchronisation date de plus de 24 heures, ALORS LE serveur DOIT signaler que les données sont peut-être obsolètes.

### Exigence 4 – Rapports d'utilisation

**Récit utilisateur :** En tant que parent, je veux voir ce que mon enfant a utilisé et pendant combien de temps, pour un jour ou une période.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil qui renvoie le temps total de l'appareil pour une plage de dates (`from`, `to`, dates ISO).
2. LE serveur DOIT fournir un outil qui renvoie la liste d'utilisation par application pour une plage de dates, avec nom de l'application, package, durée et pourcentage relatif à l'entrée la plus utilisée (le portail ne donne pas la part du total).
3. LE serveur DOIT fournir un outil qui liste les dates pour lesquelles il existe des données d'utilisation.
4. LE serveur DOIT fournir un outil qui renvoie l'historique d'activité pour une plage, couvrant l'historique des applications, des sites web, des blocages et du portail, lorsque le portail indique que des données existent pour chacun.
5. SI `from` est postérieur à `to`, ou si une date n'est pas une date ISO valide, ALORS LE serveur DOIT renvoyer une erreur de validation sans appeler le portail.
6. LE serveur DOIT limiter la plage à 31 jours par appel et renvoyer une erreur de validation au-delà.
7. LE serveur DOIT limiter le nombre de lignes renvoyées par appel et signaler toute troncature.

### Exigence 5 – Limites, applications et filtre web (lecture)

**Récit utilisateur :** En tant que parent, je veux que l'assistant m'explique quelles règles sont actives.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil qui liste les applications avec leur niveau d'accès (Autorisé, Autorisé PLUS, Bloqué, Limite de temps, Groupe) et leur date d'installation, avec filtres facultatifs par niveau d'accès et par texte du nom.
2. LE serveur DOIT fournir un outil qui liste les applications et sites web Autorisé PLUS.
3. LE serveur DOIT fournir un outil qui liste les entrées de la liste web avec leur niveau d'accès.
4. LE serveur DOIT fournir un outil qui renvoie la configuration de la limite de l'appareil (limites quotidienne, hebdomadaire, mensuelle, par jour de la semaine, et plages bloquées) dès que les clés de paramètres auront été confirmées pendant l'implémentation.
   L'outil DOIT distinguer l'interrupteur des limites de durée de celui des plages bloquées, et NE DOIT PAS présenter les plages bloquées comme inactives lorsque seul l'interrupteur des limites de durée est désactivé.
5. LE serveur DOIT convertir les codes numériques de type et d'option du portail en noms lisibles, et pour les codes inconnus DOIT renvoyer le code brut avec le libellé « inconnu » sans échouer.

### Exigence 6 – Demandes et notifications (lecture) – REPORTÉE

> Reportée à une version ultérieure sur décision de l'utilisateur. Elle ne fait pas partie de la v1 en cours.

**Récit utilisateur :** En tant que parent, je veux savoir si mon enfant a demandé plus de temps ou le déblocage d'un site.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil qui liste les demandes de prolongation et de déblocage ouvertes pour le compte ou l'appareil.
2. LE serveur DOIT fournir un outil qui liste les codes temps (TAN) actuels d'un appareil, si le point d'accès est confirmé comme étant en lecture seule.

### Exigence 7 – Outils d'écriture (faible risque, avec confirmation)

**Récit utilisateur :** En tant que parent, je veux que l'assistant applique de petites modifications à ma place, mais seulement quand j'ai clairement donné mon accord.

#### Critères d'acceptation
1. LE serveur DOIT fournir ces outils d'écriture en v1 :
   - fixer la prolongation du jour (la nouvelle valeur remplace l'ancienne ; 0 la retire)
   - bloquer un appareil jusqu'à une heure donnée
   - désactiver Child Control jusqu'à une heure donnée (par exemple pendant les vacances)
   - annuler un blocage ou une désactivation en cours
   - déclencher une synchronisation manuelle
   - ajouter, modifier ou supprimer une entrée de la liste web (domaine et niveau d'accès)
   - modifier le niveau d'accès d'une application
2. QUAND un outil d'écriture est appelé sans `confirm=true`, LE serveur NE DOIT RIEN modifier et DOIT renvoyer un aperçu indiquant l'appareil, la modification, la valeur actuelle et la manière de confirmer.
3. QUAND un outil d'écriture est appelé avec `confirm=true`, LE serveur DOIT appliquer la modification, relire l'état concerné, puis renvoyer les valeurs avant et après.
4. LE serveur DOIT valider les entrées avant tout appel. Les minutes de prolongation DOIVENT être un entier de 0 à 480, multiple de 5. Toute durée de limite par application DOIT aussi être un multiple de 5 minutes. Les heures de fin DOIVENT tomber sur un multiple de 5 minutes, être dans le futur et au plus 7 jours à l'avance. Les horaires bloqués des limites de l'appareil se règlent par pas de 15 minutes (aucun outil ne les écrit en v1). Les domaines DOIVENT être des noms d'hôte valides.
5. LE serveur DOIT interpréter les heures de fin dans le fuseau horaire configuré (`SALFELD_TIMEZONE`, par défaut l'heure locale du serveur) et DOIT répéter l'heure absolue résolue dans l'aperçu.
6. LE serveur DOIT marquer les outils de lecture avec `readOnlyHint=true` et les outils d'écriture avec `readOnlyHint=false`, afin que les clients puissent appliquer leurs propres règles d'approbation.
7. LE serveur DOIT enregistrer chaque écriture exécutée (heure, outil, identifiant de l'appareil, arguments, résultat) dans un journal d'audit local en ajout seul, sans aucun secret.
8. SI l'appareil est hors ligne ou si la modification n'a pas encore atteint l'appareil, ALORS LE serveur DOIT l'indiquer dans le résultat, car le portail applique les changements à la synchronisation suivante.

### Exigence 8 – Actions exclues

**Récit utilisateur :** En tant que parent, je veux des garanties fermes que l'assistant ne peut pas causer de dégâts irréversibles.

#### Critères d'acceptation
1. LE serveur NE DOIT PAS exposer d'outil qui supprime des données d'utilisation, des appareils ou le compte.
2. LE serveur NE DOIT PAS exposer d'outil pour le verrouillage Self-Control, le changement de mot de passe, l'activation ou la désactivation de la MFA, les changements de licence, l'import de profils ou la capture d'écran.
3. LE serveur NE DOIT PAS exposer en v1 d'outil qui envoie des messages à l'appareil de l'enfant ou qui fait sonner l'appareil.
4. LE serveur DOIT fournir un mode lecture seule (`SALFELD_READ_ONLY=true`) dans lequel les outils d'écriture ne sont pas enregistrés du tout.

### Exigence 9 – Fiabilité et tolérance aux changements d'API

**Récit utilisateur :** En tant que mainteneur, je veux que les pannes soient compréhensibles et circonscrites.

#### Critères d'acceptation
1. LE serveur DOIT isoler chaque point d'accès, chemin et charge utile du portail dans un seul module client, de sorte qu'un changement du portail ne touche que ce module.
2. LE serveur DOIT valider les réponses du portail et, QUAND une réponse n'a pas la forme attendue, DOIT renvoyer une erreur qui nomme le point d'accès et le champ manquant, sans planter.
3. LE serveur DOIT utiliser des délais d'expiration (10 s pour la connexion, 30 s pour la lecture) et au plus 2 nouvelles tentatives avec temporisation pour les appels GET idempotents, et aucune pour les écritures.
4. LE serveur DOIT envoyer les requêtes une par une par session et DOIT temporiser en cas de HTTP 429 ou 5xx.
5. LE serveur DOIT s'identifier par une chaîne `User-Agent` claire.
6. LE serveur DOIT écrire ses journaux sur stderr uniquement, car stdout porte le protocole MCP.

### Exigence 10 – Packaging et exploitation

**Récit utilisateur :** En tant qu'utilisateur, je veux installer et déclarer rapidement le serveur dans mon client MCP.

#### Critères d'acceptation
1. LE serveur DOIT fonctionner en stdio et démarrer avec `uv run salfeld-mcp` (ou `uvx` après publication).
2. LE projet DOIT inclure un README avec les étapes d'installation, les variables d'environnement, le catalogue des outils, un exemple de configuration de client MCP et un avertissement clair indiquant que l'intégration est non officielle.
3. LE dépôt DOIT contenir un `.gitignore` qui exclut `.env`, le journal d'audit et les environnements virtuels, ainsi qu'un `.env.example` sans valeurs réelles.

### Exigence 11 – Tests

**Récit utilisateur :** En tant que mainteneur, je veux détecter tôt les changements du portail et les bogues de logique.

#### Critères d'acceptation
1. LE projet DOIT inclure des tests unitaires avec HTTP simulé pour le client, la résolution des appareils, la validation, le verrou de confirmation et le journal d'audit.
2. LE projet DOIT inclure une suite de tests en direct à activer explicitement (`SALFELD_LIVE=1`) qui effectue des appels en lecture seule sur le compte de test.
3. LA suite en direct NE DOIT PAS exécuter d'outils d'écriture sauf si `SALFELD_LIVE_WRITE=1` est aussi défini, et ses tests d'écriture DOIVENT restaurer l'état d'origine ensuite (par exemple remettre la prolongation à 0).

### Exigence 12 – Serveur MCP en Streamable HTTP

**Récit utilisateur :** En tant qu'utilisateur, je veux démarrer le serveur MCP en Streamable HTTP, afin qu'un agent puisse s'y connecter par une URL.

#### Critères d'acceptation
1. LE serveur DOIT accepter le choix du transport au démarrage (`stdio` par défaut, ou `streamable-http`), ainsi que l'hôte et le port pour HTTP. Le comportement actuel en stdio NE DOIT PAS changer.
2. QUAND le transport HTTP est choisi, LE serveur DOIT écouter par défaut sur `127.0.0.1` uniquement, sur le chemin `/mcp`.
3. SI l'hôte demandé n'est pas une adresse de boucle locale, ALORS LE serveur DOIT refuser de démarrer tant qu'un jeton d'accès (`SALFELD_MCP_TOKEN`) n'est pas défini.
4. QUAND un jeton d'accès est défini, LE serveur DOIT refuser, avec le code HTTP 401, toute requête qui ne porte pas l'en-tête `Authorization: Bearer <jeton>` valide, et DOIT comparer le jeton en temps constant.
5. LE serveur NE DOIT PAS écrire le jeton d'accès dans les journaux ni dans les erreurs.
6. LE serveur DOIT afficher au démarrage, sur stderr, l'adresse d'écoute et un avertissement si aucun jeton n'est défini.
7. Les identifiants Salfeld restent lus depuis `.env` et le journal d'audit reste un fichier local : ni secrets externes ni conteneur dans cette version.

### Exigence 13 – Agent générique Strands en ligne de commande

**Récit utilisateur :** En tant qu'utilisateur, je veux un agent en ligne de commande qui pilote n'importe quel serveur MCP, et dont je change l'usage en changeant le prompt système.

> Nom retenu pour le paquet et la commande : `mcp-chat` (module `mcp_chat`). L'agent n'est pas propre à Salfeld : il ne connaît ni ce serveur, ni ses outils.

#### Critères d'acceptation
1. LE projet DOIT fournir une commande `mcp-chat` qui ouvre une conversation interactive en ligne de commande et peut aussi répondre à une seule question passée en argument.
2. L'agent DOIT être construit avec le SDK Strands Agents et utiliser les outils d'un ou de plusieurs serveurs MCP désignés par leur URL Streamable HTTP (`--mcp-url`, répétable, ou `MCP_URL`) ; chaque serveur peut avoir son propre jeton (`URL,VARIABLE`) et un nom (`NOM=URL`), qui préfixe ses outils (`NOM_outil`) seulement quand deux serveurs nomment un outil de la même façon. L'agent peut aussi lancer lui-même un serveur et lui parler en stdio (`--mcp-command [NOM=]COMMANDE`, `--mcp-log`) ; une commande donnée sur la ligne de commande remplace l'`MCP_URL` de l'environnement. Il NE DOIT PAS avoir de valeur par défaut propre à un serveur particulier.
3. LE paquet `mcp_chat` NE DOIT importer aucun module de `salfeld_mcp`, ni contenir de mot, d'outil ou de réglage propre à Salfeld, de sorte qu'on puisse l'extraire dans un autre projet sans modification.
4. SI le serveur demande un jeton, ALORS L'agent DOIT l'envoyer en `Authorization: Bearer`, lu dans la variable d'environnement dont le nom est donné par `--mcp-token-env` (par défaut `MCP_TOKEN`), afin de pouvoir garder plusieurs jetons dans un même `.env`.
5. L'agent DOIT conserver l'historique de la conversation jusqu'à la fin de la session, et la commande `/reset` DOIT l'effacer.
6. SI le serveur MCP est injoignable, ALORS L'agent DOIT échouer au démarrage avec un message clair indiquant l'URL, sans afficher de secret.
7. ~~Les dépendances de l'agent sont optionnelles (extra `agent`).~~ Remplacé à la demande de l'utilisateur : Strands et le client OpenAI sont des dépendances normales du projet (`uv sync` suffit) ; les outils de développement ne sont pas installés sous Android.
8. L'agent NE DOIT envoyer aucune télémétrie, métrique ou trace à un tiers : les seules communications réseau sont celles vers le serveur MCP et le LLM configurés. Le code DOIT désactiver OpenTelemetry avant de charger Strands, et un test DOIT le vérifier.
9. SI la réponse du modèle est interrompue parce qu'elle atteint la longueur maximale (`max_tokens`), ALORS L'agent DOIT afficher un message qui le dit, donne la limite en vigueur et indique le réglage à changer (`--max-tokens`, `LLM_MAX_TOKENS`), sans le confondre avec une panne du LLM ou d'un outil ; la conversation DOIT pouvoir continuer. La limite par défaut DOIT laisser la place d'un récapitulatif de plusieurs appareils et du raisonnement d'un modèle qui raisonne : 4000 tokens.
10. À l'invite de la conversation, la flèche haut DOIT rappeler les messages précédents de la session et les flèches gauche et droite DOIVENT permettre de corriger la ligne. Les réponses d'approbation (« o », « n ») NE DOIVENT PAS entrer dans cet historique. Si le module `readline` manque, l'invite DOIT fonctionner sans historique.

### Exigence 14 – LLM compatible OpenAI et prompt système

**Récit utilisateur :** En tant qu'utilisateur, je veux choisir le LLM et le prompt système sans modifier le code, pour réutiliser l'agent avec d'autres serveurs.

#### Critères d'acceptation
1. L'agent DOIT appeler un LLM par l'API compatible OpenAI, avec l'URL de base donnée en paramètre (`--base-url`, ou `LLM_BASE_URL`) et le nom du modèle donné en paramètre (`--model`, ou `LLM_MODEL`).
2. La clé d'API DOIT être lue depuis `LLM_API_KEY` dans l'environnement ou dans `.env`, et NE DOIT PAS pouvoir être passée en argument de ligne de commande, afin de ne pas apparaître dans l'historique du shell.
3. SI l'URL du serveur MCP, l'URL du LLM, le modèle ou la clé manque, ALORS L'agent DOIT échouer au démarrage avec un message qui nomme l'élément manquant, sans afficher la clé.
4. LE prompt système DOIT pouvoir être changé : par un fichier (`--system-prompt-file`), par la variable `AGENT_PROMPT_FILE`, et pendant la conversation par la commande `/prompt <fichier>`. La commande `/prompt` seule DOIT afficher le prompt actuel.
5. Sans fichier indiqué, L'agent DOIT utiliser un prompt par défaut **générique**, fourni dans le paquet : il fixe la langue de réponse, la date du jour et le fuseau, et demande de ne jamais inventer de valeurs ni d'identifiants. Il NE DOIT mentionner aucun serveur particulier.
6. LE paquet `salfeld_mcp` DOIT livrer un prompt prêt à l'emploi (`src/salfeld_mcp/prompt.fr.md`), hors du paquet `mcp_chat`, que l'on passe avec `--system-prompt-file` et que `home-chat` assemble avec ceux des autres serveurs.
7. QUAND le prompt change pendant la conversation, L'agent DOIT repartir d'un historique vide, et le dire.
8. L'agent DOIT permettre de régler la température et le nombre maximal de tokens de la réponse par paramètre, avec des valeurs par défaut prudentes.

### Exigence 15 – Approbation humaine des appels d'outils

**Récit utilisateur :** En tant qu'utilisateur, je veux qu'un LLM, même petit, ne puisse jamais faire une action qui modifie quelque chose sans mon accord explicite, quel que soit le serveur MCP.

#### Critères d'acceptation
1. L'agent DOIT proposer trois politiques d'approbation, choisies par `--approval` :
   - `writes` (**défaut**) : tout outil qui n'est pas déclaré en lecture seule (`readOnlyHint=true` dans ses annotations MCP) demande l'approbation, y compris un outil sans annotation ;
   - `confirm-flag` : un outil qui a un argument booléen `confirm` ne demande l'approbation que lorsque `confirm` est vrai, sous toutes les écritures que le serveur accepterait (`true`, `"true"`, `1`…), ce qui laisse passer librement les aperçus des serveurs qui suivent cette convention (c'est celle du serveur Salfeld) ; un outil d'écriture sans argument `confirm` ne peut pas faire d'aperçu et demande donc toujours l'approbation ;
   - `none` : aucune approbation, réservée aux outils sans effet, avec un avertissement affiché au démarrage.
2. QUAND une approbation est requise, L'agent DOIT suspendre l'appel et demander à l'utilisateur d'approuver ou de refuser, en affichant l'outil et ses arguments, avant tout envoi au serveur MCP.
3. SI l'utilisateur refuse, ALORS L'agent NE DOIT PAS envoyer l'appel et DOIT renvoyer au LLM un message disant que l'utilisateur a refusé.
4. L'approbation DOIT rester valable pour un seul appel : une approbation ne vaut jamais pour les appels suivants.
5. La détection des outils en lecture seule DOIT venir des annotations MCP, et non d'une liste de noms écrite en dur.
6. La demande d'approbation DOIT passer par le mécanisme d'interruption de Strands, de sorte qu'une interface graphique puisse l'afficher et reprendre l'agent.
7. L'option `--read-only` DOIT n'exposer à l'agent que les outils déclarés en lecture seule.

### Exigence 16 – Préparation d'une interface simple (Termux)

**Récit utilisateur :** En tant qu'utilisateur, je veux pouvoir ajouter plus tard une interface très simple, utilisable depuis un téléphone Android.

#### Critères d'acceptation
1. LE cœur de l'agent DOIT n'avoir aucune dépendance à la ligne de commande, et exposer une interface asynchrone simple : envoyer un message, recevoir la réponse, lister et résoudre les approbations en attente.
2. L'interface future NE DOIT PAS nécessiter de nouvelle dépendance lourde : elle pourra reposer sur Starlette et Uvicorn, déjà installés avec le SDK MCP.
3. Cette version NE DOIT PAS contenir d'interface graphique ; seule la séparation du cœur est exigée.
4. La documentation DOIT indiquer que l'installation de l'agent et du serveur sous Termux n'est pas vérifiée, et décrire l'alternative : faire tourner serveur et agent sur un autre appareil et n'ouvrir que l'interface depuis le téléphone.

### Exigence 17 – Trace des appels au portail Salfeld

**Récit utilisateur :** En tant qu'utilisateur, je veux voir chaque appel que le serveur MCP fait au portail Salfeld, afin de comprendre ce qu'il fait et de diagnostiquer un problème.

#### Critères d'acceptation
1. LE serveur DOIT écrire une ligne de journal pour chaque requête HTTP envoyée au portail (connexion, vérification MFA, lectures, écritures, déconnexion), y compris chaque nouvelle tentative, avec la méthode, le chemin relatif, le statut, la durée et la taille de la réponse.
2. QUAND une requête échoue sans réponse (erreur réseau), LE serveur DOIT l'indiquer dans la trace avec le seul type de l'exception, sans son message.
3. LA trace DOIT être écrite sur stderr uniquement, et être **désactivée par défaut** : le serveur NE DOIT RIEN afficher sur ses appels au portail sans l'option `--trace` (une ligne par appel, et le total de chaque outil), ou `--trace-bodies` (avec les corps) ; la variable `SALFELD_TRACE_API` (`off`, `calls`, `bodies`) donne le même réglage, et l'option l'emporte sur la variable.
4. EN mode `bodies`, LE serveur DOIT ajouter le corps envoyé et le début de la réponse, limités à `SALFELD_TRACE_API_CHARS` caractères (500 par défaut, 0 pour tout).
5. LA trace NE DOIT JAMAIS contenir le mot de passe, l'adresse e-mail, l'identifiant de session ni le corps d'un appel `login*`, quel que soit le mode.
6. LE serveur DOIT afficher l'appareil sous forme raccourcie plutôt que complète.
7. Lire le corps d'une réponse pour la trace NE DOIT PAS empêcher le serveur de l'utiliser.

### Exigence 18 – Trace des tours de l'agent

**Récit utilisateur :** En tant qu'utilisateur, je veux voir ce que fait l'agent à chaque tour, pour comprendre ses décisions.

#### Critères d'acceptation
1. QUAND `--trace` est donné, L'agent DOIT écrire sur stderr, pour chaque appel d'outil, une ligne avec le numéro du tour, le nom de l'outil et ses arguments, puis une ligne avec le résultat (statut, durée, taille, début du texte).
2. L'agent DOIT tracer chaque demande d'approbation et la réponse de l'utilisateur, et NE DOIT PAS répéter la ligne d'un appel qui reprend après une approbation.
3. Un « tour » DOIT être un passage par le modèle pendant une même question ; la numérotation DOIT repartir de 1 à chaque nouvelle question.
4. `--trace-chars` DOIT régler la longueur affichée (300 par défaut, 0 pour tout), et les secrets connus DOIVENT être masqués.
5. Le cœur de l'agent NE DOIT rien écrire lui-même : il DOIT émettre des événements vers une fonction facultative, que la ligne de commande transforme en lignes de texte.
6. La réflexion des modèles qui raisonnent NE DOIT PAS être affichée.

### Exigence 19 – Sobriété des appels au portail

**Récit utilisateur :** En tant qu'utilisateur, je veux que le serveur fasse le moins d'appels possible au portail, afin de ne pas déclencher sa limitation de débit.

#### Critères d'acceptation
1. LE serveur DOIT espacer deux requêtes consécutives d'au moins `SALFELD_MIN_REQUEST_INTERVAL_MS` millisecondes (250 par défaut, 0 pour couper), y compris la connexion, la vérification MFA, la déconnexion et les nouvelles tentatives.
2. QUAND la trace est activée, LE serveur DOIT journaliser, pour chaque appel d'outil, le nombre de requêtes faites au portail et la durée, y compris quand l'outil échoue, sans mélanger les compteurs de deux appels simultanés. Sans la trace, cette ligne NE DOIT PAS être affichée.
3. Dans un appel d'écriture confirmé, LE serveur NE DOIT PAS relire une donnée qu'il vient de lire pour construire l'aperçu de ce même appel, hors vérification finale.
4. Un outil de lecture d'état ou de rapport DOIT faire une seule requête au portail quand la liste des appareils est en cache.

## Hors périmètre pour la v1

- Appareils Windows (CC) et paramètres par utilisateur.
- Comptes avec MFA activée.
- Demandes de l'enfant et codes temps (exigence 6), reportés à une version ultérieure.
- Itinérance (roaming), profils, localisation GPS, captures d'écran, historique YouTube, paramètres de sécurité Samsung ou Knox, mots-clés de sécurité avancée.
- Édition des limites de temps et des groupes pour une application (lecture seule en v1 ; l'écriture est candidate pour la v2).
- Publication sur PyPI.
- Conteneur, déploiement AWS (AgentCore), secrets externes et audit distant : pas dans cette version (décision de l'utilisateur).
- Interface graphique de l'agent (seule la préparation est prévue, exigence 16).
