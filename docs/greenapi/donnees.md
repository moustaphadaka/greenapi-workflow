# Protection des données

[English version](../international/greenapi/data-protection.md) · [Sommaire](README.md)

`greenapi` mesure la forme des échanges, pas leur contenu. Seules la structure des échanges et des empreintes (hash) des valeurs sont conservées, par défaut et toujours dans la démo.

## Ce qu'un run garde

* Pour chaque appel : la méthode, le gabarit de chemin (`/quotes/{id}`), le statut, les tailles sur le réseau et décodées, les durées, les noms d'en-têtes, et les chemins de champs (pointeurs JSON) des corps, des chaînes de requête et des chemins.
* Pour chaque valeur : une empreinte à clé (HMAC-SHA256). La clé est tirée au hasard pour chaque run, gardée en mémoire et jamais écrite : une empreinte ne peut pas être confrontée à des valeurs devinées après le run, ni comparée d'un run à l'autre. À l'intérieur d'un run, les empreintes relient une valeur renvoyée par un appel à son usage par un appel suivant.
* Les en-têtes secrets sont masqués sans empreinte : `Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie` et ceux de `safety.secret_headers`. Les champs de `safety.secret_fields` sont aussi masqués sans empreinte.
* Les autres valeurs d'en-têtes sont hachées, sauf une courte liste gardée en clair parce qu'elle décrit l'échange : `Content-Type`, `Content-Length`, `Content-Encoding`, `Cache-Control`, `Accept-Encoding`.
* Les valeurs synthétiques connues (le fichier d'entrées du parcours, les exemples des contrats) peuvent apparaître en clair, par exemple les identifiants d'un appel groupé ; rien d'autre.

Les rapports, résumés, tableaux de bord, workflows générés et signaux ne contiennent aucune valeur capturée ; un test le vérifie sur la démo.

## Les données brutes et leur cycle de vie

* Les enregistrements bruts (HAR) et les traces (OTLP JSON) s'écrivent dans les dossiers `recordings/` et `traces/` du run pendant qu'il dure. Avec les réglages par défaut, ils contiennent les mêmes données masquées et hachées, aucun corps en clair ; avec `safety.capture_bodies: true`, les enregistrements gardent aussi les corps des réponses des dépendances (voir Mocks ci-dessous).
* Après un run réussi, ils sont supprimés, sauf si `safety.keep_recordings` vaut true (les profils `demo` et `lab` les gardent pour pouvoir reprendre un run). Après un run en échec ou interrompu, ils restent, pour `--resume`.
* `greenapi clean` supprime les données brutes gardées par les runs précédents ; `greenapi clean --all-runs` supprime aussi les dossiers de run.
* `report.keep_runs` borne l'historique (20 runs par défaut) ; les runs de secours préparés pour les talks ne sont jamais supprimés.
* En CI, seuls `dashboard.html`, `journeys-report.json` et `summary.md` sont publiés.

## Mocks

Avec `safety.capture_bodies: false` (par défaut), Microcks répond avec les exemples des contrats, et les enregistrements ne contiennent aucun corps de réponse. `true` garde les corps des réponses des dépendances dans les enregistrements bruts pour les ajouter aux mocks comme exemples : à réserver au trafic synthétique, en gardant `safety.keep_recordings` à false pour qu'ils soient supprimés après le run. Les fichiers de restitution ne contiennent toujours aucune valeur capturée.

## Secrets et réseau

* Un jeton bearer vient de la variable d'environnement nommée par `target.auth.bearer_env` ; il n'est jamais écrit, journalisé ni passé en ligne de commande, et n'est envoyé qu'aux hôtes autorisés.
* `run.json` enregistre la configuration avec les secrets masqués.
* Tout écoute en boucle locale (`safety.bind: 127.0.0.1`) ; une autre adresse affiche un avertissement. Microcks et le Collector sont démarrés pour le run et supprimés ensuite.
* Les appels ne vont qu'aux hôtes de `safety.allow_hosts`, et les écritures demandent `safety.allow_writes`, sauf vers le Microcks propre au run.

## Votre responsabilité

Utilisez des données synthétiques et des environnements hors production. `greenapi.yaml` et les plugins exécutent du code : relisez-les comme du code. L'analyseur de la saison 1 ne vérifie pas les certificats TLS : `greenapi` n'envoie donc un jeton bearer qu'aux hôtes de `safety.allow_hosts`, et l'étape endpoints refuse toute autre cible avant de lancer l'analyseur. Lancé à la main, l'analyseur mesure aussi par défaut toutes les méthodes HTTP : voir [Saison 1](saison-1.md).
