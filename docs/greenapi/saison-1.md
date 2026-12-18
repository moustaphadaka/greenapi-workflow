# Saison 1 : l'étape endpoints

[English version](../international/greenapi/season-1.md) · [Sommaire](README.md)

La première étape de `greenapi run`, `endpoints`, lance l'analyseur de la saison 1 (`scripts/green-api-auto-discover.py`, son modèle à 123 points et ses règles) sans modification : la vue par endpoint de l'outil de 2026 reste disponible à côté de la vue par parcours. Ses résultats forment un panneau du tableau de bord et le bloc `endpoints` de `journeys-report.json` ; ses propres fichiers restent dans le dossier `endpoints/` du run.

## Comment greenapi le lance

* En sous-processus, avec `--methods get` : uniquement des appels sûrs.
* Son tableau de bord désactivé : il écrirait `dashboard/index.html` à la racine du dépôt.
* Avec `--skip-spectral` sauf si un exécutable `spectral` est dans le PATH : jamais d'installation `npx` ou `npm` ; jamais avec `--enable-geoip`.
* Un jeton bearer est lu dans le processus enfant depuis la variable d'environnement nommée par `target.auth.bearer_env` : aucune ligne de commande ne le porte.
* Son code de sortie 1 signifie « sous son fichier de seuil » ou « erreur » : l'étape lit le rapport écrit au lieu de se fier au code.
* La cible doit figurer dans `safety.allow_hosts`, sinon l'étape refuse de l'appeler.

## Avertissements si vous lancez l'analyseur vous-même

* **Il mesure par défaut toutes les méthodes HTTP** : son option `--methods` vaut par défaut `get,post,put,patch,delete` (son aide indique `get`). Contre un environnement partagé ou réel, passez toujours `--methods get`.
* **Il ne vérifie pas les certificats TLS** : un jeton bearer qu'on lui confie pourrait atteindre un imposteur. `greenapi` n'envoie un jeton qu'aux hôtes de `safety.allow_hosts` ; faites de même à la main.
* Il peut écrire `dashboard/index.html` à la racine du dépôt, et son étape Spectral peut installer des paquets par `npx`.

## Ce que « vert » veut dire pour un endpoint

Vert : le total saison 1 atteint au moins `endpoints.min_score`, et chaque endpoint mesuré passe les règles saison 1 par endpoint qui s'appliquent à lui (pagination DE11 sur les collections, champs DE08, cache ETag DE02/DE03, compression DE01). Les règles de niveau API (DE06, range 206, format binaire, LO01, US07) comptent dans le total ; les règles d'architecture AR01 à AR05 ne font pas partie de la définition.

C'est tout le propos des talks : chaque endpoint peut être vert alors que le parcours qui les enchaîne ne l'est pas.

## Étiquettes et unités

* Certaines étiquettes saison 1 reprennent des identifiants officiels avec un autre sens, et deux règles n'ont pas d'identifiant officiel : voir [les étiquettes historiques](methodologie.md#les-étiquettes-historiques-de-lanalyseur-saison-1). Les rapports de parcours citent les identifiants officiels.
* Le modèle à 123 points convertit les octets en 1024^3 (GiB) ; les chiffres de parcours utilisent des GB décimaux, environ 6,9 % plus hauts pour un même coefficient.

## Vérification des ADR

Avec `endpoints.adr_dir`, le vérificateur d'ADR de la saison 1 (`scripts/adr_rules.py`) contrôle les décisions enregistrées dans ce dossier, et `greenapi` y ajoute la décision `journey_budget` (`templates/adr/0011-journey-budget.md`) : un ADR que les mesures contredisent donne le code de sortie 2.
