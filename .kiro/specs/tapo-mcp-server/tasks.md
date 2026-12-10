# Plan de réalisation – Serveur MCP prise TP-Link Tapo P100

Règles : ne jamais afficher ni consigner mot de passe, jeton, identifiant d'appareil complet ni adresse MAC ; toute écriture réelle sur la prise est demandée à l'utilisateur au préalable et se fait avec restauration dans un `finally` ; `uv` est à `/kiro/.local/bin/uv` ; Python 3.14 uniquement.

Réponses de l'utilisateur reçues le 2026-12-09 : sens « dans N minutes », annulation par `0`, outil `get_timer` ajouté, signature « application Tapo » acceptée, reste accepté. `TAPO_USER` et `TAPO_PASSWORD` sont dans `.env`.

## 20. Préparation

- [x] 20.1 Réponses de l'utilisateur aux points à confirmer. Exigences mises à jour (`get_timer` = exigence 25 bis).
  _Exigences : 27, 28_
- [x] 20.2 Créer le paquet `tapo_mcp` (`pyproject.toml`, commande `tapo-mcp`), `config.py` (`TAPO_*`, transport, trace, lecture seule), messages d'erreur qui nomment la variable manquante sans valeur. Tests.
  _Exigences : 28.1, 28.9, 28.10_

## 21. Lecture

- [~] 21.1 **Vérification en lecture seule sur le vrai compte (identifiants dans `.env`)** : connexion, liste des appareils, `get_device_info`, `get_countdown_rules`. Noter dans `api-notes.md` : méthode de liste, champs réels, nom en base64 ou non, besoin des en-têtes de l'application, minuterie relayée ou non et nombre de règles, délais, limitation de débit, présence de la vérification par e-mail. **Arrêt et discussion si la minuterie n'est pas relayée par le nuage.** _Fait pour la connexion, la liste, le certificat et l'agent utilisateur ; **la prise était hors ligne** : état, minuterie et leurs formes restent à vérifier dès qu'elle est en ligne._
  _Exigences : 25, 27, 28_
- [x] 21.2 `signing.py` (testé sur valeurs fixes), `endpoints.py`, `models.py`, `client.py` (connexion à deux niveaux d'erreur, renouvellement, garde d'adresse, deux niveaux d'`error_code`, espacement, trace, compteur). Tests avec un faux nuage.
  _Exigences : 28.3 à 28.8_
- [x] 21.3 Découverte de la prise, `get_status` (deux requêtes) et `get_timer` (une requête), tests : nominal, hors ligne, minuterie présente, champ manquant, plusieurs prises, aucune prise, MFA demandé, compte verrouillé, aucun secret ni MAC en sortie.
  _Exigences : 25, 28.2, 28.4, 28.5, 28.6_

## 22. Écriture

- [x] 22.1 `set_status` : validation, aperçu sans écriture, « inchangé », hors ligne, écriture unique, relecture et `pending`, lecture de l'erreur de l'appareil, audit. Tests avec faux nuage.
  _Exigences : 26_
- [x] 22.2 `set_timer` : validation, plage, annulation, remplacement, aperçu avec l'heure locale, relecture et `pending`, refus explicite si non relayée, audit. Tests.
  _Exigences : 27_
- [ ] 22.3 (**en attente : prise hors ligne, et accord explicite de l'utilisateur**) **Essai en direct de l'écriture** — prêt dans `tests/live_tapo/test_live_write.py` : lire l'état d'origine, allumer/éteindre, régler une minuterie courte, la relire, la supprimer, puis remettre exactement l'état d'origine.
  _Exigences : 26, 27, 30.3_

## 23. Exploitation et intégration

- [x] 23.1 Transport HTTP, jeton Bearer, règle d'exposition, `--trace`, journal d'audit, `TAPO_READ_ONLY`. Tests.
  _Exigences : 29.1, 29.2, 28.9_
- [x] 23.2 `home-mcp` et `home-chat` démarrent aussi la prise ; son prompt (aujourd'hui `src/tapo_mcp/prompt.fr.md`) ; `README-tapo.md` ; `.env.example`.
  _Exigences : 29.3 à 29.5_
- [x] 23.3 Essai de bout en bout avec `home-chat` (lecture seule) : 24 outils, `tapo_get_status` appelé, prise hors ligne expliquée, serveurs arrêtés ensuite. **Un conflit de noms (`get_status` du chauffe-eau et de la prise) a été trouvé à cet essai** : `mcp-chat` renomme maintenant les outils en conflit (`<serveur>_<outil>`, tâche 19.8 de la spec Ariston) ; les prompts écrivent `{{tool:nom}}`. _Reste : aperçu et refus d'écriture (la prise est hors ligne), vérification finale après l'essai d'écriture réel._
  _Toutes les exigences_
