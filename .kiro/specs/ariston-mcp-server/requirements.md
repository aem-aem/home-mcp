# Exigences – Serveur MCP chauffe-eau Ariston

## Introduction

Un serveur MCP qui permet à un assistant de lire l'état d'un chauffe-eau Ariston Velis (réglé en nombre de douches) et de le passer en mode manuel pour un nombre de douches donné, à travers le portail Ariston NET (`www.ariston-net.remotethermo.com`).

Ariston ne propose pas d'API publique. Le serveur utilise l'API que le portail et l'application utilisent (voir `api-notes.md`) : elle est non officielle et peut changer sans préavis.

Il reprend le fonctionnement du serveur Salfeld du même dépôt : écriture avec aperçu puis confirmation, journal d'audit, trace des appels sur demande, transport HTTP protégé par jeton. Le script de l'utilisateur (connexion, lecture de `medPlantData`, changement de mode) sert de référence au comportement attendu.

Décisions de l'utilisateur :
- Deux outils seulement : `get_status` et `set_manual_mode`.
- `get_status` renvoie le mode, si le chauffe-eau chauffe et le nombre de douches prêtes.
- `set_manual_mode` prend le nombre de douches en paramètre.
- Les secrets restent dans `.env` ; pas de conteneur ni de déploiement distant dans cette version.

Choix proposés, à confirmer : voir « Points à confirmer » en fin de document.

## Glossaire

- **Douches prêtes** (`avShw`) : nombre de douches que l'eau chaude actuelle permet.
- **Douches demandées** (`reqShw`) : nombre de douches que le chauffe-eau doit atteindre en mode manuel.
- **Mode manuel** : valeur `1` de `mode`. **Mode programme** : `5`. **Nuit** : `8`.
- **Passerelle** (`gw`) : identifiant de l'installation sur le portail.

## Exigences

### Exigence 20 – Lire l'état (`get_status`)

**Récit utilisateur :** En tant qu'utilisateur, je veux savoir dans quel mode est mon chauffe-eau, s'il chauffe et combien de douches sont prêtes.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `get_status`, sans argument obligatoire, déclaré en lecture seule (`readOnlyHint=true`).
2. L'outil DOIT renvoyer : le mode (nom et code brut), si le chauffe-eau chauffe (booléen), et le nombre de douches prêtes (entier).
3. POUR un code de mode inconnu, L'outil DOIT renvoyer le code brut avec le libellé « inconnu » et NE DOIT PAS échouer.
4. L'outil DOIT lire ces trois valeurs en **une seule requête** au portail (`medPlantData`), une fois la session ouverte et la passerelle connue.
5. SI un des champs attendus manque dans la réponse, ALORS L'outil DOIT renvoyer une erreur qui nomme le champ et le point d'accès, sans planter.
6. SI le portail ne répond pas ou refuse la connexion, ALORS L'outil DOIT le dire clairement sans afficher d'identifiant.

### Exigence 21 – Passer en mode manuel (`set_manual_mode`)

**Récit utilisateur :** En tant qu'utilisateur, je veux demander à mon chauffe-eau de chauffer pour un nombre de douches, sans me tromper de valeur.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `set_manual_mode` avec les arguments `showers` (entier, obligatoire) et `confirm` (booléen, faux par défaut), déclaré `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true`.
2. LE serveur DOIT valider `showers` avant toute écriture : entier, au moins 1, au plus le maximum `maxReqShw` lu sur le portail. Une valeur refusée NE DOIT déclencher aucune écriture et le message DOIT donner la plage permise.
3. QUAND `confirm` n'est pas vrai, L'outil NE DOIT RIEN écrire et DOIT renvoyer un aperçu : mode actuel, douches demandées actuelles, valeurs cibles, et un rappel que chauffer plus de douches consomme plus d'énergie.
4. QUAND `confirm` est vrai, L'outil DOIT passer le chauffe-eau en mode manuel puis régler les douches demandées, dans cet ordre, chacune par une écriture `{old, new}`, et n'envoyer que ce qui diffère de l'état relu juste avant.
5. SI le mode est déjà manuel et que les douches demandées sont déjà la valeur cible, ALORS L'outil NE DOIT RIEN écrire et DOIT répondre « inchangé ».
6. APRÈS les écritures, L'outil DOIT relire l'état, renvoyer les valeurs avant et après, et signaler `pending` si la valeur relue n'est pas encore la valeur demandée, avec un message expliquant que le chauffe-eau l'applique à sa prochaine synchronisation.
7. L'outil NE DOIT modifier ni la température, ni l'éco, ni la marche/arrêt, ni l'antilégionellose, ni la programmation.
8. SI la première écriture (mode) réussit et que la seconde (douches) échoue, ALORS L'outil DOIT le dire explicitement, indiquer l'état réel relu, et NE DOIT PAS prétendre que tout a réussi.
9. CHAQUE écriture exécutée DOIT être ajoutée au journal d'audit (heure, outil, arguments, avant, après, résultat), sans aucun secret, même en cas d'échec.

### Exigence 22 – Connexion, configuration et sécurité

**Récit utilisateur :** En tant qu'utilisateur, je veux que mes identifiants Ariston restent hors des conversations et des journaux.

#### Critères d'acceptation
1. LE serveur DOIT lire `ARISTON_USER` et `ARISTON_PASSWORD` dans l'environnement ou dans `.env`, et échouer au démarrage en nommant la variable manquante, sans afficher aucune valeur.
2. L'identifiant de la passerelle DOIT pouvoir être donné par `ARISTON_GATEWAY_ID`. SINON, LE serveur DOIT le découvrir par la liste des installations quand il n'y en a qu'une, et DOIT échouer en listant les candidats quand il y en a plusieurs.
3. LA connexion DOIT être faite au premier appel et réutilisée ; sur un refus de session (401), LE serveur DOIT se reconnecter une fois puis réessayer une fois.
4. LE serveur NE DOIT PAS écrire le mot de passe, le jeton de session ni l'identifiant de passerelle complet dans les journaux, les erreurs ou les sorties d'outils.
5. LE serveur DOIT s'identifier par un `User-Agent` clair et NE DOIT PAS se faire passer pour un autre client sans l'accord de l'utilisateur.
6. LE serveur DOIT espacer ses requêtes, attendre puis renvoyer une requête qui reçoit un HTTP 429, ne jamais renvoyer automatiquement une écriture après une erreur réseau ou 5xx, et utiliser des délais d'expiration.
7. `ARISTON_READ_ONLY=true` DOIT retirer l'outil `set_manual_mode` du serveur.

### Exigence 23 – Transport, trace et exploitation

**Récit utilisateur :** En tant qu'utilisateur, je veux lancer ce serveur comme le serveur Salfeld et voir ses appels au portail quand je le demande.

#### Critères d'acceptation
1. LE serveur DOIT parler en stdio par défaut et pouvoir parler en Streamable HTTP (`--transport streamable-http`), écouter sur `127.0.0.1` par défaut, refuser de démarrer hors boucle locale sans jeton (`ARISTON_MCP_TOKEN`) et exiger `Authorization: Bearer` quand un jeton est défini.
2. LE serveur NE DOIT RIEN afficher sur ses appels au portail par défaut ; `--trace` DOIT afficher une ligne par requête et le total par outil, sur stderr, sans jamais écrire identifiants, jeton ni corps de connexion.
3. LE serveur DOIT fournir un README avec le lancement, les variables, les deux outils, l'avertissement « non officiel » et l'usage avec `mcp-chat`.
4. LE dépôt DOIT fournir un prompt système pour `mcp-chat` (`src/ariston_mcp/prompt.fr.md`, livré avec le paquet) qui impose l'aperçu avant toute modification et la demande d'accord.

### Exigence 24 – Tests

#### Critères d'acceptation
1. LES tests unitaires DOIVENT utiliser un faux portail (HTTP simulé) pour : connexion, découverte de la passerelle, lecture, validation, aperçu sans écriture, écriture en deux temps, échec partiel, inchangé, `pending`, 401, 429, absence de secret dans les sorties.
2. UNE suite de lecture en direct (`ARISTON_LIVE=1`) DOIT n'effectuer que des lectures.
3. UNE suite d'écriture en direct (`ARISTON_LIVE_WRITE=1`) DOIT remettre le mode et les douches demandées d'origine dans un bloc `finally`, et NE DOIT être lancée qu'avec l'accord explicite de l'utilisateur.

### Exigence 25 – Serveurs découverts à l'exécution (principe de conception demandé par l'utilisateur)

#### Critères d'acceptation
1. LES paquets `home_mcp`, `mcp_chat` et `mcp_kit` NE DOIVENT PAS connaître à l'avance les serveurs MCP possibles : ni nom, ni prompt, ni préfixe, ni port. Un test DOIT le vérifier (aucune occurrence d'un serveur concret dans leurs sources).
2. LES serveurs DOIVENT être **découverts à l'exécution** par le groupe d'entry points `mcp_kit.servers` (`importlib.metadata`). Le **nom** d'un serveur est simplement celui de son **paquet Python** (paquet de premier niveau de l'entry point) ; la description est la première ligne de la docstring du paquet.
3. CHAQUE serveur DOIT livrer son prompt dans son paquet (`prompt.<langue>.md`, `fr` par défaut : titre `# …`, introduction, sections `## …`) ; ses outils y sont écrits `{{tool:nom}}`. `home_mcp` DOIT assembler le prompt des seuls serveurs lancés ; un serveur sans prompt DOIT être signalé à l'agent sans empêcher le lancement.
4. `mcp_chat` DOIT garder le nom d'un outil sauf si deux serveurs en proposent un de même nom ; ces outils DOIVENT alors devenir `<nom du serveur>_<outil>` (les deux serveurs nommés, sinon erreur claire) ; deux serveurs de même nom DOIVENT être refusés. `NOM=URL` et `NOM=COMMANDE` nomment un serveur. Les marques `{{tool:…}}` des prompts DOIVENT être remplacées par le nom réel.
5. EN Streamable HTTP, `mcp_kit` DOIT décider des ports : un port stable par nom (plage 8100–8999), un autre libre si celui-là est pris, une erreur claire s'il n'y en a plus. `home_mcp` NE DOIT avoir ni table de ports ni option de port par serveur.
6. `home-chat` DOIT proposer les serveurs découverts (numérotés à partir de 1, ordre alphabétique) ; `*` les prend tous ; `--servers` répond d'avance.

## Hors périmètre pour cette version

- Autres modes (programme, nuit), marche/arrêt, température, éco, antilégionellose, programmation horaire, consommation, historique d'erreurs.
- Un outil pour revenir en mode programme (voir points à confirmer).
- Chauffe-eau de la famille « lydos » (réglage en température) et autres marques.
- Conteneur, déploiement distant, secrets externes.

## Points à confirmer

1. **Nom et emplacement :** nouveau paquet `ariston_mcp` dans le même dépôt, commande `ariston-mcp`, spec dans `.kiro/specs/ariston-mcp-server/`.
2. **Code partagé avec le serveur Salfeld :** le journal d'audit, la garde d'écriture, le masquage des secrets, le jeton HTTP, l'espacement, le compteur et la trace sont déjà écrits et testés côté Salfeld. Trois façons de les réutiliser (voir le design, section 2).
3. **Paramètre `confirm` sur `set_manual_mode` :** non demandé par l'utilisateur, ajouté pour suivre la règle « aperçu puis confirmation » du projet. Cela permet aussi `mcp-chat --approval confirm-flag`.
4. **Retour au mode programme :** le script de l'utilisateur remet le mode programme quand le chauffe-eau est en manuel et ne chauffe plus. Aucun outil ne le fait ici ; après `set_manual_mode`, quelque chose d'autre doit y revenir. Un troisième outil `set_program_mode` est possible.
5. **`User-Agent` :** le script se fait passer pour Postman. Le serveur s'identifiera honnêtement, sauf si le portail le refuse (à vérifier par une lecture) ; on en reparlera alors.
