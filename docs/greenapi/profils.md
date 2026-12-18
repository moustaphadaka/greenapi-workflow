# Profils

[English version](../international/greenapi/profiles.md) · [Sommaire](README.md)

Un profil est un jeu de valeurs par défaut choisi avec `--profile NOM` ou la clé `profile`. Il s'applique avant `greenapi.yaml` : le fichier, l'environnement et `--set` peuvent encore changer chaque valeur (voir la [référence de configuration](configuration.md)).

| Profil | Pour | Ce qu'il change |
|---|---|---|
| `local` | le poste d'un développeur (par défaut) | rien : les valeurs par défaut refusent les écritures, suppriment les données brutes après un run réussi et n'ouvrent pas le tableau de bord |
| `demo` | les talks et une première découverte | rapport en français ouvert à la fin (`report.lang: fr`, `report.open: true`) ; écritures autorisées (`safety.allow_writes: true`) car les données de la démo sont synthétiques et tous les hôtes sont en boucle locale ; enregistrements bruts gardés (`safety.keep_recordings: true`) pour pouvoir reprendre un run |
| `ci` | les pipelines | observation stricte (`ci.strict: true` : une observation incomplète donne le code 4) ; pas de navigateur. Les écritures restent refusées : un parcours avec des étapes POST, PUT, PATCH ou DELETE contre l'API démarrée par le job demande `safety: {allow_writes: true}` dans `greenapi.yaml`, une décision du dépôt |
| `lab` | le Hands-on Lab | comme `demo` sans ouvrir le navigateur, et hors ligne (`services.offline: true`) : images et dépendances viennent du cache ou du bundle restauré par `greenapi prefetch --import` |

Sans `greenapi.yaml` dans le dossier courant, les profils `demo` et `lab` utilisent la configuration de démo fournie `samples/journey-demo/greenapi.yaml` ; les autres profils signalent le fichier manquant avec le code 5.

Chaque run enregistre son profil dans `run.json` et dans le nom de son dossier (`<AAAAMMJJ-HHMMSS>-<profil>`).
