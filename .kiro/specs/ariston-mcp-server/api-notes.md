# Notes sur l'API Ariston NET (remotethermo) – chauffe-eau Velis

Source : le script de l'utilisateur et l'intégration Home Assistant `chomupashchuk/ariston-aqua-remotethermo-home-assistant` (fichier `aristonaqua.py`, version citée par l'utilisateur), lus le 2026-12-04.

**Lecture seule vérifiée le 2026-12-04 sur le chauffe-eau de l'utilisateur (voir « Constats de la lecture en direct ») ; aucune écriture n'a encore été essayée.** L'API n'est ni officielle ni documentée par Ariston ; elle peut changer sans préavis. Les sections « à vérifier » le sont par un appel en lecture seule avant toute écriture.

Aucun identifiant, mot de passe, jeton ni identifiant de passerelle n'est consigné ici.

## Modèle de chauffe-eau

L'intégration distingue deux familles de Velis. Celle du script de l'utilisateur est « **velis** » : l'application règle un **nombre de douches**. L'autre (« lydos ») règle une température. Le chemin `medPlantData` du script est celui de la première.

## Base et session

- Base : `https://www.ariston-net.remotethermo.com/api/v2`
- Connexion : `POST accounts/login`, corps `{"usr": <e-mail>, "pwd": <mot de passe>}`. La réponse contient `token`.
- Le script envoie ensuite l'en-tête **`ar.authToken: <token>`** et reprend les cookies de la réponse.
- L'intégration ajoute `?appId=com.remotethermo.velis` aux URL de données ; le script de l'utilisateur ne le fait pas et fonctionne. À vérifier : est-il nécessaire ?
- Le script envoie `User-Agent: PostmanRuntime/7.29.2` et un en-tête `Host`. À vérifier : le portail refuse-t-il un autre `User-Agent` ? Le serveur s'identifiera honnêtement tant que ce n'est pas nécessaire.

## Passerelle (gateway)

- Identifiant de la passerelle (`gw`) : `GET velis/plants` renvoie la liste des installations ; l'élément 0 contient `gw` (code commenté dans le script).
- Le script a l'identifiant en dur. Le serveur le prendra dans `ARISTON_GATEWAY_ID`, ou le découvrira par `velis/plants` s'il n'y a qu'une installation.

## Lecture

| Donnée | Appel | Champs utiles |
|---|---|---|
| État principal | `GET velis/medPlantData/{gw}` | `mode` (entier), `heatReq` (bool : chauffe en cours), `avShw` (douches disponibles), `on`, `temp`, `reqTemp`, `eco`, `antiLeg`, `rmTm` |
| Douches demandées | `GET velis/plantData/{gw}` | `reqShw` (demandées), `maxReqShw` (maximum) |

Le script de l'utilisateur ne lit que le premier. `get_status` n'a besoin que de lui : mode, chauffe en cours et douches prêtes (`avShw`) en **une seule** requête.

## Modes (`mode`)

`1` = MANUAL, `5` = PROGRAM, `8` = NIGHT. Le script de l'utilisateur ne connaît que 1 et 5 ; un autre code doit être renvoyé tel quel avec le libellé « inconnu ».

## Écriture

| Action | Appel | Corps |
|---|---|---|
| Changer de mode | `POST velis/medPlantData/{gw}/mode` | `{"old": <mode actuel>, "new": <mode voulu>}` (le script de l'utilisateur n'envoie que `new`, et fonctionne) |
| Régler les douches demandées | `POST velis/plantData/{gw}/showers` | `{"old": <reqShw actuel>, "new": <n>}` |

- Minimum de douches pour un Velis : **1**. Maximum : `maxReqShw` (lu sur le portail).
- L'intégration envoie une écriture à la fois, mode d'abord, douches ensuite, et laisse passer du temps avant de relire (elle bloque les lectures environ 20 s après une écriture).
- Le portail répond `200` quand la demande est acceptée ; l'appareil l'applique ensuite, comme pour Salfeld : une relecture immédiate peut encore montrer l'ancienne valeur.

## Pas pris en charge par ce serveur

Autres modes (PROGRAM, NIGHT), marche/arrêt (`switch`), température, éco (`switchEco`), antilégionellose (`plantSettings`), programmation horaire, consommation, erreurs, modèles « lydos » et « lydos hybride ».

## Constats de la lecture en direct (2026-12-04, lecture seule)

- Connexion `POST accounts/login` → 200, corps `{token, act}`. L'en-tête `ar.authToken` suffit ensuite.
- **Un `User-Agent` honnête (`ariston-mcp/0.1 …`) est accepté**, sans `appId` ni cookies : question 1 résolue, on ne se fait pas passer pour Postman.
- `GET velis/plants` → liste d'une installation (champs : `gw`, `sn`, `name`, `loc`, `wheType`, `isOffline48H`, `lnk`, `utcOft`, …). `isOffline48H` indique un appareil hors ligne depuis 48 h.
- `GET velis/medPlantData/{gw}` → 200 : `mode` (entier, vu : 5 = PROGRAM), `heatReq` (bool), `avShw`, `on`, `temp`, `reqTemp`, `rmTm`, etc.
- `GET velis/plantData/{gw}` → 200 : `reqShw`, `maxReqShw` (vu : 4), `maxAvShw`, `avShw`, `mode`, `procReqShw`, `state`. Pas de `minReqShw` : le minimum de 1 reste une règle du serveur.
- **Un jeton invalide sur un `GET` donne HTTP 405, pas 401.** Le client doit donc traiter 401, 403 et 405 comme « session refusée » (une reconnexion, un seul nouvel essai).
- Aucun 429 observé sur 6 requêtes espacées de 0,5 s.
- **Le portail est lent : environ 3 s par lecture** (0,5 s pour la connexion). Les délais d'expiration (30 s) restent suffisants, et la relecture après écriture coûte donc 2 lectures par tour.

## Constats de l'écriture en direct (2026-12-04)

- `POST velis/medPlantData/{gw}/mode {old: 5, new: 1}` puis `POST velis/plantData/{gw}/showers {old: 1, new: 2}` : acceptés, relus à jour (mode 1 = MANUAL, `reqShw` 2) dans la fenêtre de relecture, sans `pending`.
- Restauration par les mêmes appels (`showers` d'abord, puis `mode` à 5) : état d'origine retrouvé.
- Le test complet (aperçu, écriture, restauration) dure environ 60 s à cause de la lenteur du portail.

## Questions ouvertes

1. ~~Le `User-Agent` et `appId` sont-ils nécessaires ?~~ Non (vérifié).
2. ~~Valeurs de `mode`~~ : 5 (PROGRAM) et 1 (MANUAL) vus.
3. Y a-t-il une limitation de débit (429) comme sur Salfeld ?
4. Délai entre l'écriture et la relecture d'une valeur à jour.
5. Retour en PROGRAM après `set_manual_mode` : décidé par l'utilisateur, pas de troisième outil ; on repasse par l'application Ariston.
