# Exigences – Serveur MCP prise connectée TP-Link Tapo P100

## Introduction

Un serveur MCP qui permet à un assistant de lire l'état d'une prise **TP-Link Tapo P100**, de l'allumer ou l'éteindre, et d'y régler une minuterie, **à travers le nuage TP-Link** (donc aussi bien depuis un téléphone sur le réseau mobile que depuis le même Wi-Fi).

TP-Link ne propose pas d'API publique pour cela. Le serveur utilise l'API que les applications Tapo et Kasa utilisent (voir `api-notes.md`) : elle est non officielle et peut changer ou être fermée sans préavis.

Il reprend le fonctionnement des serveurs Salfeld et Ariston du même dépôt : écriture avec aperçu puis confirmation, journal d'audit, trace des appels sur demande, transport HTTP protégé par jeton, pièces communes dans `mcp_kit`.

Décisions de l'utilisateur :
- Passage **par le nuage TP-Link**.
- Quatre outils : `get_status`, `get_timer`, `set_status(on|off)` et `set_timer(on|off, minutes)`.
- `set_timer(state, minutes)` veut dire « **dans `minutes` minutes, passer à `state`** » ; `minutes = 0` annule la minuterie.
- Passer par le nuage oblige à signer comme l'application Tapo : **accepté par l'utilisateur** (2026-12-09).
- Prise P100, **charge légère** (rien qui chauffe ni qui présente un danger s'il reste allumé).
- Les secrets restent dans `.env` ; pas de conteneur ni de déploiement distant dans cette version.

Choix proposés, à confirmer : voir « Points à confirmer » en fin de document.

## Glossaire

- **Minuterie** : règle de compte à rebours **enregistrée dans la prise** : « dans N minutes, passer à l'état X ». Elle s'exécute même si le serveur est arrêté.
- **Nuage Tapo** : l'API TP-Link utilisée par l'application Tapo, distincte du nuage Kasa (voir `api-notes.md`).
- **Passerelle régionale** : hôte du nuage propre au compte, donné à la connexion.

## Exigences

### Exigence 25 – Lire l'état (`get_status`)

**Récit utilisateur :** En tant qu'utilisateur, je veux savoir si ma prise est allumée, si elle est joignable, et si une minuterie est en cours.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `get_status`, sans argument obligatoire, déclaré en lecture seule (`readOnlyHint=true`).
2. L'outil DOIT renvoyer : le nom de la prise, `online` (booléen), `on` (booléen, ou nul si la prise est hors ligne) et `timer` : nul, ou `{state: "on"|"off", remaining_minutes: <entier>}`.
3. SI la prise est hors ligne, ALORS L'outil DOIT répondre `online: false` avec un message clair, et NE DOIT PAS échouer ni afficher d'identifiant.
4. L'outil NE DOIT PAS renvoyer l'adresse MAC, l'adresse IP, le SSID, la position, ni aucun identifiant de compte ou d'appareil complet.
5. SI un champ attendu manque dans la réponse, ALORS L'outil DOIT renvoyer une erreur qui nomme le champ et la méthode, sans planter.
6. L'outil DOIT limiter ses appels au nuage : une lecture de l'état et, au plus, une lecture de la minuterie, une fois la session ouverte et la prise connue.

### Exigence 25 bis – Lire la minuterie (`get_timer`)

**Récit utilisateur :** En tant qu'utilisateur, je veux savoir à tout moment si une minuterie est en cours sur la prise, et quand elle se déclenchera.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `get_timer`, sans argument, déclaré en lecture seule (`readOnlyHint=true`).
2. L'outil DOIT renvoyer `timer` : nul s'il n'y en a pas, sinon `{state: "on"|"off", remaining_minutes: <entier>, at: <heure locale ISO>}`.
3. L'outil DOIT ne lire que la minuterie (une seule requête au nuage une fois la session ouverte et la prise connue) et NE DOIT PAS lire l'état allumé/éteint.
4. SI la prise est hors ligne, ALORS L'outil DOIT répondre `online: false` avec un message clair, sans échouer.
5. SI la prise a plusieurs règles de minuterie, ALORS L'outil DOIT renvoyer la prochaine à se déclencher et indiquer le nombre total de règles.

### Exigence 26 – Allumer ou éteindre (`set_status`)

**Récit utilisateur :** En tant qu'utilisateur, je veux allumer ou éteindre ma prise en le demandant à l'assistant, sans qu'il se trompe d'état.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `set_status` avec les arguments `state` (`"on"` ou `"off"`, obligatoire) et `confirm` (booléen, faux par défaut), déclaré `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true`.
2. TOUTE valeur de `state` autre que `on` ou `off` DOIT être refusée avant tout appel au nuage, avec les valeurs permises.
3. QUAND `confirm` n'est pas vrai, L'outil NE DOIT RIEN écrire et DOIT renvoyer un aperçu : état actuel, état demandé, et la minuterie en cours s'il y en a une.
4. QUAND `confirm` est vrai, L'outil DOIT envoyer une seule commande, relire l'état et renvoyer l'état avant et après, avec `pending_sync` si la prise n'a pas encore l'état demandé.
5. SI la prise est déjà dans l'état demandé, ALORS L'outil NE DOIT RIEN écrire et DOIT répondre « inchangé ».
6. SI la prise est hors ligne, ALORS L'outil NE DOIT RIEN envoyer et DOIT le dire.
7. L'outil NE DOIT PAS modifier ni supprimer une minuterie existante.
8. CHAQUE écriture exécutée, même en échec, DOIT être ajoutée au journal d'audit (heure, outil, arguments, avant, après, résultat), sans aucun secret.

### Exigence 27 – Minuterie (`set_timer`)

**Récit utilisateur :** En tant qu'utilisateur, je veux dire « éteins (ou allume) la prise dans N minutes » et que cela marche même si mon téléphone ou le serveur s'arrête ensuite.

#### Critères d'acceptation
1. LE serveur DOIT fournir un outil `set_timer` avec les arguments `state` (`"on"` ou `"off"`), `minutes` (entier) et `confirm` (booléen, faux par défaut), déclaré `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true`.
2. LA minuterie DOIT être enregistrée **dans la prise** (règle de compte à rebours), pas dans le serveur : elle DOIT s'exécuter même si le serveur est arrêté ou la conversation fermée.
3. `minutes` DOIT être un entier de 1 à 1439 (23 h 59, limite de l'application Tapo) ; `0` DOIT annuler la minuterie en cours. Toute autre valeur DOIT être refusée avant tout appel, avec la plage permise.
4. UNE nouvelle minuterie DOIT **remplacer** l'ancienne (une seule minuterie à la fois), sans s'y ajouter ; l'aperçu DOIT la montrer si elle existe.
5. QUAND `confirm` n'est pas vrai, L'outil NE DOIT RIEN écrire et DOIT renvoyer un aperçu : état actuel, minuterie actuelle, minuterie voulue et l'heure locale à laquelle elle se déclenchera. Pour `minutes = 0`, l'aperçu DOIT dire quelle minuterie serait annulée, ou « aucune minuterie à annuler » (et rien n'est alors écrit).
6. QUAND `confirm` est vrai, L'outil DOIT enregistrer la minuterie, la relire et renvoyer l'avant et l'après, avec `pending_sync` si elle n'est pas encore visible.
7. L'outil NE DOIT PAS changer l'état actuel de la prise.
8. SI le nuage refuse ou ne relaie pas les commandes de minuterie, ALORS L'outil DOIT le dire clairement et NE DOIT PAS simuler la minuterie par une tâche interne du serveur.
9. CHAQUE écriture exécutée DOIT être auditée comme à l'exigence 26.8.

### Exigence 28 – Connexion, configuration et sécurité

**Récit utilisateur :** En tant qu'utilisateur, je veux que mes identifiants TP-Link restent hors des conversations et des journaux, et que le serveur ne verrouille pas mon compte.

#### Critères d'acceptation
1. LE serveur DOIT lire `TAPO_USER` et `TAPO_PASSWORD` dans l'environnement ou dans `.env`, et échouer au démarrage en nommant la variable manquante, sans afficher aucune valeur.
2. LA prise DOIT pouvoir être désignée par `TAPO_DEVICE` (nom ou identifiant). SINON, LE serveur DOIT prendre l'unique prise Tapo du compte, et DOIT échouer en listant les candidats (noms seulement) quand il y en a plusieurs.
3. LA connexion DOIT être faite au premier appel, gardée **en mémoire** et réutilisée ; sur un jeton expiré (`-20651`), LE serveur DOIT le renouveler **une fois** puis réessayer **une fois**. Le serveur NE DOIT écrire ni jeton ni mot de passe sur le disque.
4. SI le nuage refuse les identifiants ou verrouille le compte (`-20601`, `-20675`), ALORS LE serveur DOIT s'arrêter là, le dire, et NE DOIT PAS réessayer en boucle.
5. SI le compte demande un code de vérification par e-mail (`-20677`), ALORS LE serveur DOIT l'indiquer clairement : cette version ne gère pas la vérification en deux étapes.
6. LE serveur NE DOIT PAS écrire dans les journaux, les erreurs ou les sorties d'outils : le mot de passe, le jeton de session, le jeton de rafraîchissement, l'identifiant d'appareil complet, l'adresse MAC. Ces valeurs DOIVENT être masquées aussi dans la trace.
7. LE serveur DOIT espacer ses requêtes, attendre puis renvoyer une requête qui reçoit une limitation de débit, ne jamais renvoyer automatiquement une écriture après une erreur réseau ou 5xx, utiliser des délais d'expiration (au plus 30 s) et lire les **deux** niveaux d'erreur (celui du nuage et celui de l'appareil).
8. LE serveur DOIT contrôler que chaque adresse reçue du nuage est en `https` et sur un domaine `tplinkcloud.com` avant d'y envoyer le moindre jeton.
9. `TAPO_READ_ONLY=true` DOIT retirer les outils `set_status` et `set_timer`.
10. LE serveur DOIT être écrit en Python pur (pas de compilation sous Termux).

### Exigence 29 – Transport, trace, exploitation et intégration

**Récit utilisateur :** En tant qu'utilisateur, je veux lancer ce serveur comme les deux autres et le voir dans `home-chat`.

#### Critères d'acceptation
1. LE serveur DOIT parler en stdio par défaut et pouvoir parler en Streamable HTTP (`--transport streamable-http`), écouter sur `127.0.0.1` par défaut, refuser de démarrer hors boucle locale sans jeton (`TAPO_MCP_TOKEN`) et exiger `Authorization: Bearer` quand un jeton est défini.
2. LE serveur NE DOIT RIEN afficher sur ses appels au nuage par défaut ; `--trace` DOIT afficher une ligne par requête et le total par outil, sur stderr, sans jamais écrire de secret ni de corps de connexion.
3. `home-mcp` (HTTP, port attribué par `mcp_kit`) et `home-chat` (stdio) DOIVENT découvrir et démarrer aussi ce serveur (nom `tapo_mcp`), et son prompt DOIT être assemblé avec ceux des autres serveurs lancés.
4. LE paquet DOIT livrer un prompt `src/tapo_mcp/prompt.fr.md` qui impose l'aperçu avant toute modification, et explique la minuterie (« dans N minutes »).
5. LE dépôt DOIT fournir un README (`README-tapo.md`) : lancement, variables, trois outils, avertissement « non officiel », usage avec `mcp-chat`.

### Exigence 30 – Tests

#### Critères d'acceptation
1. LES tests unitaires DOIVENT utiliser un faux nuage (HTTP simulé) pour : connexion à deux niveaux d'erreur, signature, jeton expiré, compte verrouillé, MFA demandé, découverte de la prise, lecture, validation, aperçu sans écriture, écriture, « inchangé », relecture et `pending`, minuterie (ajout, remplacement, annulation), appareil hors ligne, absence de secret dans les sorties et dans la trace.
2. UNE suite de lecture en direct (`TAPO_LIVE=1`) DOIT n'effectuer que des lectures.
3. UNE suite d'écriture en direct (`TAPO_LIVE_WRITE=1`) DOIT remettre l'état d'origine et supprimer la minuterie de test dans un bloc `finally`, et NE DOIT être lancée qu'avec l'accord explicite de l'utilisateur.

## Hors périmètre pour cette version

- Mesure de consommation (la P100 n'en a pas), planification horaire, LED, renommage, déplacement dans une pièce, micrologiciel.
- Autres appareils Tapo ou Kasa (ampoules, multiprises, caméras).
- Vérification en deux étapes par e-mail.
- Commande par le réseau local.
- Conteneur, déploiement distant, secrets externes.

## Points à confirmer

1. ~~Sens de `set_timer`~~ **Tranché (2026-12-09) : « dans N minutes, passer à `state` ».** Proposé : « **dans `minutes` minutes, passer à `state`** » (règle de compte à rebours de la prise, comme dans l'application Tapo). L'autre lecture possible est « mettre la prise à `state` **maintenant**, puis la remettre à l'état inverse après `minutes` minutes » (par exemple « allume pour 30 minutes »). Elle se fait déjà en deux appels (`set_status(on)` puis `set_timer(off, 30)`) ; la fusionner dans un outil est possible mais ajoute une écriture double et un cas d'échec partiel.
2. ~~Annuler une minuterie~~ **Tranché : `set_timer(..., minutes=0)` l'annule ; l'utilisateur ajoute un outil `get_timer` (exigence 25 bis).** Plage retenue : 1 à 1439 minutes (limite de l'application Tapo, à confirmer sur la prise).
3. ~~S'identifier comme l'application Tapo.~~ **Accepté par l'utilisateur (2026-12-09).** Rappel du risque : Le nuage exige une signature calculée avec les **clés de l'application Tapo Android** (publiques, extraites de l'APK) et des en-têtes qui imitent cette application. C'est inévitable pour passer par le nuage, mais c'est **se faire passer pour l'application officielle**, ce qui n'est peut-être pas permis par les conditions d'utilisation de TP-Link et expose le compte à un blocage. Le serveur n'en dit pas plus sur lui que nécessaire (pas d'identité d'utilisateur falsifiée), et un agent utilisateur honnête est utilisé : le nuage l'accepte (vérifié 2026-12-09). L'accord vaut pour ce compte personnel, pour un usage personnel.
4. ~~Nom, emplacement et port.~~ **Accepté.** Paquet `tapo_mcp`, commande `tapo-mcp`, dans le même dépôt, port 8002 dans `home-mcp` / `home-chat`, réutilisation de `mcp_kit`.
5. ~~Une seule prise ou plusieurs.~~ **Accepté : une seule.** Proposé : une seule (`TAPO_DEVICE`, ou l'unique P100 du compte). Pas d'argument `device` dans les outils.
6. ~~Confirmation même pour une charge légère.~~ **Accepté : confirmation conservée.** Proposé : oui, même règle que les autres serveurs (aperçu puis `confirm=true`), parce qu'une prise peut aussi couper un appareil qu'on voulait garder allumé, et pour garder `mcp-chat --approval confirm-flag` cohérent.
7. **Compte TP-Link** (`TAPO_USER` et `TAPO_PASSWORD` sont déjà dans `.env`). `TAPO_USER` et `TAPO_PASSWORD` dans `.env`, jamais dans la conversation. Si la vérification par e-mail est active sur ce compte, la v1 ne pourra pas s'y connecter ; il faudrait alors un compte secondaire partagé sans vérification, ou l'ajouter à la spec.
