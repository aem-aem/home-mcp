# Notes sur l'API du portail Salfeld – Découverte

Source : lecture du client Angular public (`https://portal.salfeld.net/appv2/`, bundle `v421/main.js` et ses chunks chargés à la demande) et appels en lecture seule sur le compte de test le 2026-11-28.
L'API est **non documentée et non officielle**. Elle peut changer sans préavis. Tout son usage doit rester derrière un seul module client.

Aucun identifiant, identifiant de session ni adresse e-mail n'est consigné ici.

## Base et session

- URL de base : `https://portal.salfeld.net/api/`
- Connexion : `POST login`, corps JSON `{browsertime: "YYYY-MM-DD HH:mm:ss", language: "en", username, password}`
  - Réponse : `{sessionID, customerId, pcId, user, role, deviceType, isLocked}`. `role` vaut `null` pour le rôle parent normal. La valeur `"report"` signifie lecture seule.
  - `pcId` dans la réponse de connexion n'est que l'appareil « initial ». Ne pas le traiter comme le seul appareil.
- En-tête de session sur chaque appel : `X-sessionId: <sessionID>`
- En-tête de sélection d'appareil : `X-pcId: <deviceId>` (fonction `withDevice` du client)
- Les utilisateurs Windows s'adressent avec un préfixe de chemin `<username>/` (fonction `withUsername`). Hors périmètre en v1.
- Déconnexion : `POST login/logout` avec le corps `{session: <sessionID>}` et l'en-tête `X-sessionId` (un `GET` renvoie 401 : erreur de ma première version)
- Renouvellement : `GET login/renewsession/<token>`
- MFA : `GET login/mfa/status` renvoie `{enabled, activatedAt}`. Quand la MFA est active, un 401 porte l'en-tête `X-Mfa-Required: 1`. Vérification avec `POST login/mfa/verify {code}`. Compte de test : MFA **désactivée**.

## Familles d'appareils

- `deviceType < 10` est « CC » (Windows, d'après le client). `deviceType >= 10` est « CB » (Android). L'appareil de test est de type 30.
- Les identifiants d'appareil ne sont pas stables en cas de changement de matériel. L'appareil du compte de test a été remplacé pendant la découverte (Samsung → Huawei, nouveau `deviceId`). Toujours résoudre les appareils en les listant. Ne jamais coder d'identifiant en dur.

## Points d'accès en lecture vérifiés (Android / CB)

| Usage | Appel | Remarques |
|---|---|---|
| Lister les appareils | `GET service/devices` | `[{deviceId, deviceType, deviceName, versionInfo, manufacturer, lastHistory, lastUser, users[]}]` |
| État de l'appareil | `POST cbsync/v2/statusinfo` + `X-pcId` | corps `{browsertime}`. Renvoie `totalSecondsToday`, `totalDayRemaining`, `extTime`, `untilAction`, `untilDateTime`, `lastAppName`, `lastPkgName`, `isInUse`, `battery`, `licDays`, `licTrial`, `licenceIssue`, `hasRoaming`, `lastAzDateTime` (dernière synchro). Un `untilDateTime` égal à `2017-01-01 00:00:00` signifie « non défini ». |
| Jours avec données | `GET cbusage/getlastusagedates` | `["YYYY-MM-DD", ...]` |
| Totaux sur une période | `GET cbusage/totaltimesperiod/{from}/{to}` | dates `YYYY-MM-DD`. Renvoie `totalDevice` (secondes), `totalAllowedPlus`, `totalRoaming`... |
| Rapport d'utilisation | `GET cbusage/bydatesall/{from}/{to}/{n}` | `n` = 0 a fonctionné. Signification non confirmée. Renvoie `logs[]` (`Entry`, `pkgName`, `Period`, `percent`, `listKind`, `optBonusType`), des indicateurs `has*History` et `history[]`. |
| Liste des applications | `GET applist/cb[?kind=]` | `[{entry, details(pkg), installDate, kind, optType}]` |
| Autorisé PLUS | `GET applist/cb-allowed` | `[{entry, details, optType, isWeb}]` |
| Liste web | `GET weblist` | même forme que la liste d'applications. `kind` semble encoder le niveau d'accès. |
| Prolongation active | `GET cbsync/allusers/extension` | `{extTime}` (minutes) |
| Indicateur de changement | `GET cbsettings?key=hasChanged` | `{hasChanged}`. `cbsettings?key=<nom>` lit chaque paramètre. Les noms de clés restent à cataloguer. |

## Codes découverts (tâches 4.2 et 5.1)

Source : énumérations du client web, recoupées avec les réponses du compte de test.

- **`{n}` de `bydatesall`** : le client web envoie 500 (`howMany`). C'est très probablement le nombre maximal de lignes d'historique. Sur le compte de test, n = 0, 1, 5 et 50 donnent le même résultat, car l'appareil n'a pas d'historique. Le serveur envoie 500. Hypothèse non vérifiée avec de vraies données d'historique.
- **`Kind` des lignes de `logs`** : 4 = application, 15 et 22 = site web. `Kind` 98 (`Entry` = `totallocal`) est le total de l'appareil, pas une application. Le champ `percent` est relatif à l'entrée la plus utilisée (la première vaut 100), pas à la somme. Une ligne dont `Entry` est une date et sans `pkgName` est le total du jour (observé avec `Kind` = 2).
- **`kind` des entrées de `applist/cb` et `weblist`** : 0 AllowedBasic, 1 AllowedOptions (Autorisé PLUS), 2 Timelimited, 3 Blocked, 4 GroupSystem, 5 BlockedDomain, 6 BlockedKw, 7 AllowedDomainOptions, 8 TimelimitedDomain, 9 GroupWinapps, 10 GroupInternet, 11 à 15 CustomGroup1 à 5, 25 BonusInternet, 26 Bonus, 71 AllowedDomainBasic. Le domaine `antolin.de` observé a bien `kind` = 71.
- **`optType`** (valeurs de l'API, **différentes de l'énumération interne du client web**, qui sert d'intermédiaire) : 0 aucun, 2 toujours autorisé et arrêt du compteur, 3 toujours autorisé (le compteur continue), 4 toujours autorisé avec bonus, -5 exclure de la prolongation. Vérifié sur les vraies données : Contacts et Téléphone ont `optType` 3. Une première version de ce tableau reprenait par erreur les numéros internes du client (1, 2, 3).
- **`untilAction`** : 0 aucun, 1 désactivé jusqu'à, 2 bloqué jusqu'à. **Vérifié en direct** le 2026-11-28 : `untilAction=1` puis `2` sont relus comme posés ; `{untilaction: 0}` remet l'état à « aucun ».
- **Heure de fin (`untilDateTime`)** : envoyée au format `YYYY-MM-DD HH:mm:ss` en heure locale du parent (Paris). **Vérifié** : un blocage posé jusqu'à 19:25 a pris fin tout seul à 19:25 (heure de Paris), `untilDateTime` étant alors réécrit à l'heure réelle de fin (19:25:22). Le portail applique donc l'heure envoyée dans le même fuseau que l'heure locale du parent.
- **Après une annulation ou une fin**, le portail garde l'ancienne heure de fin avec `untilAction=0` : elle ne doit pas être lue comme une restriction active. Le serveur ne la renvoie que si une restriction est active.
- **Effet sur le téléphone** : confirmé par l'utilisateur le 2026-11-28 pour le blocage : le téléphone s'est bien bloqué et l'écran de blocage s'est affiché. Confirmé de nouveau avec le test de blocage de 30 secondes (blocage, attente, annulation) : le téléphone s'est bloqué environ 30 secondes, soit pendant la fenêtre voulue, alors que la synchronisation demandée juste après avait été signalée `pending_sync: true` (pas de nouvelle heure de synchro vue en 15 s). `pending_sync` peut donc être trop prudent : l'appareil peut appliquer une commande avant que `lastAzDateTime` n'avance. L'effet de « désactiver jusqu'à » sur l'appareil n'a pas été observé.
- **Heures** : les horodatages du portail (`lastAzDateTime`, `lastHistory`) sont en heure locale du parent (observé : UTC+1 en novembre), pas en UTC. Le serveur les interprète dans `SALFELD_TIMEZONE`.
- **`totalDayRemaining`** : sans limite configurée, vaut le temps restant jusqu'à la fin de la journée (86 340 s tôt le matin), pas « illimité ».

## Limite de l'appareil : `GET cbsettings?key=<k1>&key=<k2>...` (tâche 5.3, vérifié en lecture)

Les clés sont les noms de l'énumération du client web (285 clés au total). Pour un appareil Android :

- `IsTimeLimitActiveDevice` (bool) : interrupteur des limites de **durée** (jour, semaine, mois) uniquement. Sur le compte de test : `false` alors que les valeurs sont renseignées (le temps restant du jour est celui de la journée entière, donc la limite ne s'applique pas). **Il ne commande pas les plages bloquées** : l'utilisateur a constaté qu'une plage bloquée met le téléphone en blocage alors que cet interrupteur est désactivé, et le client du portail ne relie pas les deux. (Une première version de cet outil et de ses notes disait à tort que les plages ne s'appliquaient pas quand il était désactivé.) Les deux orthographes de la clé (`IsTimeLimitActiveDevice`, `isTimeLimitActiveDevice`) renvoient la même valeur. `infoblocktimesdevice` (vrai ici) n'est référencé nulle part dans le client : sa signification est inconnue.
- `IsWeekDayLimitActiveDevice` (bool) : limites par jour de la semaine au lieu de la limite quotidienne.
- `TimeLimitDayDevice`, `TimeLimitWeekDevice`, `TimeLimitMonthDevice` : format `"HH:MM"`, les heures peuvent dépasser 24 (`"80:00"`).
- `TimeLimit{Monday..Sunday}Device` : même format.
- `blockTimesDevice` : 168 caractères = 7 jours × 24 heures, un caractère par heure. Chaque caractère code les 4 quarts d'heure (1 = bloqué) avec l'alphabet du portail : `0`=0000, `2`=0001, `3`=0010 ... `F`=1110, `1`=1111 (hexadécimal de « bits + 1 », sauf 0 et 15). Le premier jour de la chaîne est le **dimanche** : le client convertit l'indice `y` en `(y + 6) % 7` d'un tableau commençant le lundi. **Vérifié** le 2026-11-28 : avec tous les lundis bloqués toute la journée sur l'appareil de test, seul le deuxième bloc de 24 caractères est rempli (24 fois `1`).
- `noExtensionInBlockTime`, `noAppsInBlockTime` (bool), `neverBlockAlwaysAllowed` (bool, Autorisé PLUS pendant un blocage manuel), `untilAction`, `untilDateTime`.
- Écriture : `POST cbsettings` avec les mêmes clés (non appelé).

## Autres points d'accès en lecture vus dans le client, pas encore testés

`cbusage/chartday/{d}`, `cbusage/chartstats/{from}/{to}`, `cbusage/timesbyhour/..`, `cbusage/historybyhour/..`, `cbusage/audiostats`, `cbusage/tanhistory/`, `cbusage/timecards`, `notification`, `notification/count`, `notification/countall`, `notification/extensionRequest`, `allusers/tan` (codes temps), `cbsync/allusers/tanlist`, `cbsync/allusers/alwaysallowedapps`, `applist/cbitem/{id}`, `weblist/cbitem/{id}`, `weblist/keywords`, `applist/keywords`, `cblists/groupdefaults/`, `cbsettings/groupnames`, `profiles/list`, `info/getlastsync/{id}`, `sse/isonline`, `account/coaccount`, `licence/*`, `eventlog` (POST `{id}`).

## Points d'accès en écriture vus dans le client (NON appelés pendant la découverte)

| Usage | Appel | Corps |
|---|---|---|
| Accorder ou retirer une prolongation | `POST cbsync/allusers/extension` + `X-pcId` | `{extTime: <minutes>}` (≤ 0 retire) |
| Bloquer ou désactiver jusqu'à | `POST cbsettings` + `X-pcId` | `{untilAction, untilDateTime: "YYYY-MM-DD HH:mm:ss", neverBlockAlwaysAllowed}`. Dans l'interface, « bloquer jusqu'à » utilise `untilAction=2`. « Désactiver jusqu'à » envoie `untilAction=1` (lu dans le code du client, bouton « Off until »). Le corps complet du client web : `{neverBlockAlwaysAllowed, untilAction, untilDateTime, customBlockMsg}`. |
| Annuler blocage ou désactivation | `POST cbsettings` | `{untilaction: 0}` |
| Synchroniser maintenant | `GET action/SyncNowAsync` + `X-pcId` | aucun. Vérifié en direct : réponse acceptée (corps non JSON toléré) ; l'appareil de test se synchronise environ 1 s plus tard, et `lastAzDateTime` avance alors. |
| Créer un code temps | `POST allusers/tan`, `POST tan/status` | forme à confirmer |
| Lire une entrée web | `GET weblist/cbitem/{entry}` + `X-pcId` | **Vérifié en lecture.** Renvoie l'objet complet : `id`, `entry`, `kind`, `applicationID`, `isTimeLimitActive`, `timeLimitDay/Week/Month`, `isWeekdayLimitActive`, `timeLimit{Monday..Sunday}`, `blockedTimesCB`, `isOptCountOnlyForeground`, `isOptStopCountForeground`, `isOptIsBonusEntry`, `isDeleted`, `blocktype`, `optBonusType`, `optBonusValue` (`"00:05\|00:10"`), `optBlocktimes`. `GET applist/cbitem/<package>` répond 404 : **une application est identifiée par son nom affiché** (`entry`, ex. `Chrome`), le nom de paquet est dans `description`. Vérifié en lecture : `GET applist/cbitem/Chrome` renvoie l'objet complet (même forme que pour le web, avec `InstallDate` en majuscule et `description` = paquet). Écriture : `POST applist/cb` avec un tableau. **Vérifié en direct le 2026-11-28** sur « ACOVA Control » : renvoyer l'objet relu avec `kind` 3 le fait passer à « bloqué », seul `kind` change, et `kind` 0 le remet en « autorisé » (26 applications avant et après). Deux applications de même nom ne se distinguent pas par ce point d'accès : le serveur vérifie que `description` correspond au paquet attendu avant d'écrire. |
| Ajouter ou modifier des entrées web | `POST weblist` + `X-pcId` | Corps : **tableau** d'objets. Lu dans le client (non appelé) : chaque objet reprend `entry`, `description` (= `details`, vide pour un domaine), `installDate`, `kind`, `optBonusType`, puis les champs de limites de l'objet lu (`isTimeLimitActive`, `timeLimitDay`..., `blockedTimesCB`, `optBlocktimes`), `optBonusValue`, et pour une entrée existante `id`, `applicationID` et les indicateurs `isOpt...`. Stratégie sûre : lire l'entrée (`GET weblist/cbitem/{entry}`), ne changer que `kind` et `optBonusType`, renvoyer le tout. Pour une nouvelle entrée, partir des valeurs par défaut du client (limites `02:30` / `20:00` / `80:00`, `optBonusValue` `00:05\|00:10`) : **Vérifié en direct le 2026-11-28** : la forme de `new_web_entry` (voir `endpoints.py`) est acceptée pour créer `franceinfo.fr` (id 73, kind 71), puis renvoyer l'objet relu avec `kind` 5 et `optBonusType` 0 le fait passer à « bloqué » sans doublon ni perte de champ. L'utilisateur a contrôlé le résultat sur le portail et sur le téléphone. |
| Supprimer des entrées web | `DELETE weblist` + `X-pcId` | Corps JSON : tableau des noms (`["domaine.exemple"]`). **Vérifié en direct le 2026-11-28** : la suppression de `franceinfo.fr` est prise en compte immédiatement, la liste passe de 29 à 28 entrées et seule cette entrée disparaît. L'utilisateur a confirmé que `franceinfo.fr` n'est plus bloqué sur le téléphone. |
| Niveaux d'accès à écrire pour une entrée web | `kind` | allowed = 71, allowed_plus = 7 (avec `optBonusType` 3), blocked = 5. |
| Mots-clés de la liste web | `POST weblist/keywords`, `POST weblist/keywords/delete` | tableau d'entrées de mots-clés |
| Niveau d'accès d'application ou de site | `POST cbsettings` / points d'accès par élément | forme à confirmer pendant l'implémentation. À découvrir à partir du client sans l'appeler. |

## Exclus volontairement (jamais exposés comme outils)

`cbusage/delete`, `action/deletedevice`, `action/deleteaccount`, `action/lockdays/*` (Self-Control), `login/mfa/*` activation ou désactivation, changement de mot de passe (`login/PWChangeRequestGetToken`), écritures `licence/*`, écritures `account/*`, `service/import/*`, `profiles/delete`, `cbscreenshot*` et `screenshots*`.

## Questions ouvertes pour l'implémentation

1. Confirmer le rôle de `{n}` dans `bydatesall` avec un appareil qui a de l'historique, et la forme des entrées de `history[]` (vide sur le compte de test).
2. Clés `cbsettings` pour la limite par application (hors périmètre v1).
3. `POST cbsync/allusers/extension {extTime}` (essais en direct du 2026-11-28, plusieurs séries) :
   - La réponse du POST renvoie `{"extTime": N}`, la valeur envoyée.
   - **La valeur est remplacée, pas additionnée** : confirmé par l'utilisateur sur le portail web, et par les essais (5 puis 5 donne 5 ; 10 puis 4 donne 4).
   - **Valeurs 1 et 2 min non retenues** : après POST 1 et POST 2, le `GET` reste à 0, alors que 3, 4, 5 et 10 sont relus tout de suite. Sans objet pour le serveur, qui n'accepte que des multiples de 5 minutes.
   - **Le `GET` n'est pas fiable à court terme** : après un POST 0 confirmé (GET = 0), une lecture suivante est revenue à 3. Hypothèse : l'appareil renvoie sa propre valeur à sa synchronisation et écrase celle du portail. Non confirmé.
   - **Limitation de débit** : le portail répond HTTP 429 quand on enchaîne les appels (environ une dizaine en quelques secondes). Un 429 en écriture signifie que la demande n'a pas été prise en compte ; elle peut être renvoyée après une pause.
   - Fait : `set_extension` envoie un seul POST de la valeur cible, puis relit jusqu'à 3 fois (2 s d'écart) pour attendre que la valeur apparaisse ; sinon `pending_sync`. Le client attend puis renvoie la requête sur un 429 (2 s, 5 s, 10 s, ou `Retry-After` plafonné à 30 s), y compris pour un POST. Non traité : un 429 sur la connexion elle-même.
4. Durée de vie de la session et comportement sur un 401 sans MFA.
5. Existence éventuelle d'une limitation de débit sur le portail. Rester poli : une requête à la fois, avec une petite temporisation.
