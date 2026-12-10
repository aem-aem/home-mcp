# Notes sur l'API cloud TP-Link / Tapo – prise P100

Sources, lues le 2026-12-09 : `piekstra/tplink-cloud-api` (bibliothèque Python), `piekstra/tplink-cloud-cli` (`tplc`, Rust, fichier `docs/api.md`), le ticket `tplink-cloud-api#115` (P100 par le cloud), la présentation de `mihai-dinculescu/tapo` (serveur MCP local, pour comparaison).

**Lecture seule vérifiée le 2026-12-09 sur le compte de l'utilisateur (voir « Constats de la lecture en direct »). La prise était HORS LIGNE : les commandes envoyées à la prise (état, minuterie) n'ont donc pas pu être vérifiées ; aucune écriture n'a été faite.** TP-Link ne publie aucune API : tout vient de l'analyse des applications Android Kasa et Tapo et peut changer sans préavis. Les points « à vérifier » le sont par un appel en lecture seule avant toute écriture.

Aucun identifiant, mot de passe, jeton, identifiant d'appareil complet ni adresse MAC n'est consigné ici.

## Ce que l'utilisateur a choisi

Passage par le **cloud TP-Link** (pas le réseau local), trois outils : `get_status`, `set_status(on|off)`, `set_timer(on|off, minutes)`. La prise est une **P100** (prise simple, sans mesure de consommation) avec une charge légère.

## Les nuages derrière un compte TP-Link

Un compte TP-Link ouvre plusieurs nuages. Pour une P100 on n'utilise que le **nuage v2 « Tapo »** :

| Élément | Valeur (d'après `tplc`) |
|---|---|
| Hôte d'entrée Tapo | `https://n-wap.i.tplinkcloud.com`, puis un hôte **régional** donné par le compte (`appServerUrl`) |
| Type d'application | `TP-Link_Tapo_Android` |
| Signature | HMAC-SHA1 de chaque requête, avec des clés **propres à l'application** (constantes extraites de l'APK, publiques selon `tplc`) |
| Réponses | HTTP 200 avec `{"error_code": <int>, "result": {...}, "msg": ...}` |

Le **nuage Kasa** (`n-wap.tplinkcloud.com`) liste parfois aussi les appareils Tapo, mais **n'y envoie pas** les commandes d'une P100 : le ticket #115 montre qu'envoyer une commande de format Kasa à une P100 donne « appareil hors ligne » (`-20571`) alors qu'elle est en ligne. Le serveur doit donc passer par le nuage **Tapo**, avec le format de commande **Tapo**.

## Connexion (à reproduire, d'après `tplc`)

1. `POST {hôte}/api/v2/account/getAccountStatusAndUrl` `{appType, cloudUserName}` → `result.appServerUrl` (hôte régional du compte).
2. `POST {régional}/api/v2/account/login` `{cloudUserName, cloudPassword, terminalUUID, refreshTokenNeeded: true, platform: "Android", …}` → `result.token`, `result.refreshToken`. Le jeton dure environ 4 heures.
3. Chaque requête porte les en-têtes `Content-MD5` et `X-Authorization` (signature) et, dans l'adresse, les paramètres d'identité de l'application (`appName`, `appVer`, `termID`, `ospf`, `brand`, `locale`, `model`, `termName`, `termMeta`) et le `token`.
4. `-20651` = jeton expiré : `POST {régional}/api/v2/account/refreshToken` puis un seul nouvel essai. `-20655` = jeton de rafraîchissement expiré : reconnexion.
5. `-20677` = **code de vérification (MFA) demandé par e-mail**. Le code est lié au `terminalUUID` qui l'a provoqué. Non pris en charge en v1 (voir exigence 28).
6. `-20601` mauvais identifiants ; `-20675` **compte verrouillé après trop d'essais** : ne jamais boucler sur une connexion refusée.
7. Piège : `login` peut répondre `error_code: 0` avec l'échec **dans** `result` (`errorCode` en chaîne ou en entier). Les deux niveaux se vérifient.

## Liste des appareils (à vérifier)

`getDeviceList` renvoie `result.deviceList[]` avec `deviceId`, `alias`, `deviceModel`, `deviceType` (`SMART.TAPOPLUG` pour une P100), `status` (1 = en ligne), `appServerUrl`, `deviceMac`… Sur le nuage Tapo la forme est annoncée identique ; la méthode exacte à utiliser côté Tapo reste **à vérifier**.

Piège : l'`alias` d'un appareil Tapo est renvoyé **encodé en base64** par le nuage. Il se décode une seule fois, à l'entrée.

## Commande d'un appareil : « passthrough » Tapo

`POST {régional}/api/v2/common/passthrough` avec `{"deviceId": "...", "requestData": "<JSON en chaîne>"}`. Le nuage relaie `requestData` à l'appareil et renvoie sa réponse dans `result.responseData` (même double encodage). Les P100 parlent le protocole « SMART » :

| Action | `requestData` (à vérifier sur la prise) |
|---|---|
| Lire l'état | `{"method": "get_device_info"}` → `result.device_on` (bool), `nickname`, `overheated`, `signal_level`… |
| Allumer / éteindre | `{"method": "set_device_info", "params": {"device_on": true}}` |
| Minuterie | méthodes `get_countdown_rules`, `add_countdown_rule`, `edit_countdown_rule`, `remove_countdown_rules` d'après les bibliothèques locales (`delay` en secondes, `desired_states: {on: bool}`, `enable`, `remain`) ; **si le nuage les relaie, et combien de règles la P100 accepte, est à vérifier** |

Le nuage peut répondre « succès » alors que l'appareil a refusé : l'`error_code` **de la réponse de l'appareil** se lit aussi, et une écriture se **relit** (comme sur Salfeld et Ariston). Une réponse perdue ne prouve pas que la commande n'a pas été prise en compte.

L'appareil injoignable : `-20571` « Device is offline ». Le nuage « réveille » parfois l'appareil et peut retenir la requête longtemps (jusqu'à 600 s côté `tplc`) ; ce serveur attend 30 s au plus.

## Données à ne jamais renvoyer

`get_device_info` contient l'adresse MAC, l'adresse IP, le SSID, la latitude et la longitude de l'appareil. Les outils ne renvoient que des champs nommés (nom, allumée, en ligne, minuterie).

## Comparaison avec ce qui existe

- `mihai-dinculescu/tapo` : bibliothèque Rust/Python **locale** + serveur MCP (`list_devices`, `check_device`, `set_device_state`), réseau local seulement, marche/arrêt seulement. Pas de nuage.
- `tplc mcp` (`piekstra/tplink-cloud-cli`, GPL-3.0, Rust) : serveur MCP par le **nuage** (Kasa et Tapo), outils `tplink_devices`, `tplink_device_state`, `tplink_energy`, `tplink_power`, `tplink_light`. **Pas de minuterie**, et une session stockée dans le trousseau du système d'exploitation (pas de `.env`). Il n'a pas la garde `confirm` ni l'audit du présent projet.
- `piekstra/tplink-cloud-api` (Python) : bibliothèque du même nuage ; **ne gère pas correctement la P100** (ticket #115) ; dépend d'`aiohttp`.

## Choix de réalisation proposé

Écrire un petit client `httpx` propre à ce dépôt (Python pur : pas de compilation sous Termux), d'après la documentation de `tplc`, plutôt que d'importer `tplink-cloud-api` (bogue P100) ou d'embarquer `tplc` (GPL-3.0, Rust). Aucun code n'est copié : seuls les formats et les constantes d'application publiques sont repris.

## Constats de la lecture en direct (2026-12-09, lecture seule)

- **Certificat.** Le nuage présente des chaînes signées par les autorités privées de TP-Link (« tp-link-CA » / « TP-LINK CA P1 » pour l'hôte Kasa, « TP-Link Cloud Root CA » pour l'hôte Tapo `n-wap.i.tplinkcloud.com`). Elles ne sont pas dans les listes du système : sans elles, `httpx` échoue à la vérification. Le paquet embarque les trois certificats d'autorité (`src/tapo_mcp/certs/tplink-ca.pem`, repris de `piekstra/tplink-cloud-api` ; auto-signatures vérifiées) et les ajoute à la vérification de ce client seul. Avec eux, la connexion directe fonctionne, vérification active.
- **Proxy.** Depuis l'environnement de développement (proxy HTTPS qui inspecte le trafic), il faut `NO_PROXY=tplinkcloud.com` : le proxy ne connaît pas ces autorités et répond 502.
- **Agent utilisateur honnête accepté** (`tapo-mcp/x.y (unofficial; personal use)`) : connexion, liste et passthrough répondent 200. Les paramètres d'identité de l'application (`appName`, `appVer`, `termID`…) et la signature restent nécessaires.
- **Connexion.** `getAccountStatusAndUrl` → hôte régional ; `login` → `token` et `refreshToken` ; la réponse contient aussi `lockedMinutes`, `failedAttempts`, `remainAttempts`, `supportedMFATypes` (utiles pour un message de verrouillage). Pas de vérification par e-mail sur ce compte.
- **Liste des appareils.** `POST {régional}/` avec `{"method": "getDeviceList"}` (signé avec le chemin `/`) → `result.deviceList`. Une seule entrée : `deviceType` `SMART.TAPOPLUG`, `deviceModel` `P100`, **`status: 0`** (hors ligne), `alias` **en base64** (« Prise connectée » une fois décodé). Son `appServerUrl` est celui du compte.
- **Commande.** `POST {régional}/api/v2/common/passthrough` répond HTTP 200 avec `error_code: -20571` « Device is offline » pour `get_device_info` comme pour `get_countdown_rules` : la prise est connue du nuage mais injoignable (débranchée, ou plus de Wi-Fi).
- **Rien de plus n'a pu être vérifié** : champs réels de `get_device_info`, forme de `get_countdown_rules`, noms et paramètres des commandes de minuterie, nombre de règles acceptées, limitation de débit.
- **Durée maximale d'une minuterie** : l'application Tapo annonce jusqu'à 23 h 59 min 59 s (forum TP-Link). La borne retenue est donc **1439 minutes**.

## Questions ouvertes (réponses attendues de la lecture en direct)

1. Quelle méthode liste les appareils sur le nuage Tapo, et la P100 y est-elle ?
2. `get_device_info` répond-il par le nuage, avec quels champs réels ? Le nom (`nickname`) est-il aussi en base64 ?
3. Le nuage relaie-t-il `get_countdown_rules` / `add_countdown_rule` ? Combien de règles la P100 accepte-t-elle ? Unité du délai ? Plage permise ?
4. Limitation de débit, durée d'une requête, durée de vie du jeton, fréquence de connexion tolérée avant verrouillage.
5. Le compte a-t-il la vérification par e-mail (MFA) ?
6. ~~Les en-têtes de l'application sont-ils exigés ?~~ L'agent utilisateur honnête est accepté ; seuls la signature et les paramètres d'identité sont nécessaires (vérifié).
7. **Les commandes de minuterie (`get_countdown_rules`, `add_countdown_rule`, `edit_countdown_rule`, `remove_countdown_rules`) sont-elles relayées par le nuage, avec quels paramètres ?** Les noms et formes utilisés dans `endpoints.py` viennent du protocole « SMART » des bibliothèques locales, **pas d'un essai** : à vérifier prise en ligne avant tout usage réel.
8. Aucune limitation de débit observée sur 4 requêtes.
