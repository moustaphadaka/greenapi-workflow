# Dépannage

[English version](../international/greenapi/troubleshooting.md) · [Sommaire](README.md)

Commencez par `greenapi doctor` (`greenapi doctor --lab` pour le Lab) : chaque vérification affiche son statut et, en cas d'échec, la correction. Chaque erreur des autres commandes indique sa cause, une correction et le code de sortie.

| Symptôme | Cause et correction |
|---|---|
| code 6, « no container runtime » | Docker ou Podman manque ou est arrêté. Démarrez Docker Desktop, ou `podman machine start` ; choisissez-en un avec `services.runtime`. |
| code 6 sur la mémoire | Microcks (limite de 1 Go) et le Collector (256 Mo) ont besoin de place : la cible est 8 Go de mémoire sur la machine. Avec Podman, donnez plus de mémoire à la machine (`podman machine set --memory 4096`). |
| code 6, un port est pris | un autre processus écoute sur un port du run. Arrêtez-le, ou fixez les ports avec `services.ports`. Un run à la fois par jeu de ports : un second run est refusé tant que le premier tient le verrou (un verrou abandonné est récupéré). |
| code 6 hors ligne, une image manque | `services.offline` est actif (profil `lab`) et le cache n'a pas une image épinglée. Sur une machine connectée : `greenapi prefetch`, puis `greenapi prefetch --export bundle.tar` ; sur la machine hors ligne : `greenapi prefetch --import bundle.tar`. |
| la cible ne démarre pas | vérifiez `target.start.command`, `target.start.health` et `target.start.timeout_s` ; sa sortie est dans le dossier `logs/` du run. Construisez d'abord l'orchestrateur de la démo (`mvn -q -f samples/journey-demo/orchestrator/pom.xml package`) ou utilisez `greenapi demo --twin`. |
| pas de traces, ou code 4 en CI | l'agent Java ne s'est pas attaché : la cible doit être une JVM démarrée par `target.start.command` avec `target.java_agent: true` (l'agent passe par `JAVA_TOOL_OPTIONS`). Pour une cible hors JVM, mettez `target.java_agent: false` : le proxy enregistre toujours les appels. |
| « host … is not in safety.allow_hosts » | `greenapi` n'appelle que les hôtes autorisés. N'ajoutez l'hôte à `safety.allow_hosts` que s'il peut être appelé sans risque. |
| « … is a write and safety.allow_writes is false » | le parcours a des étapes POST, PUT, PATCH ou DELETE. N'autorisez les écritures que contre une cible jetable avec des données synthétiques. |
| import refusé dans un Microcks partagé | `services.microcks.mode: url` désigne une instance nommée ; mettez `services.microcks.allow_import_on_named: true` si l'import y est voulu, ou utilisez `mode: auto`. |
| l'analyseur saison 1, lancé à la main, a envoyé des POST ou des DELETE | il mesure par défaut toutes les méthodes HTTP : passez `--methods get` contre les environnements partagés (voir [Saison 1](saison-1.md)). Il ne vérifie pas non plus les certificats TLS : c'est pourquoi `greenapi` n'envoie un jeton bearer qu'aux hôtes de `safety.allow_hosts` ; lancé à la main, ne lui confiez un jeton que pour ces hôtes. |
| un run a été interrompu | les enregistrements bruts restent après un run en échec ou interrompu : `greenapi run --resume DOSSIER_RUN` le reprend, et une étape seule comme `greenapi analyze` reprend le dernier run. |
| « Run directory already exists » | deux runs ont démarré dans la même seconde (les identifiants de run sont à la seconde) ; relancez. |
| chaque endpoint est vert, le parcours dépasse son budget | attendu : le parcours est l'unité. Lisez les signaux du rapport de parcours ; chacun renvoie à sa règle et à son modèle d'ADR. |
| pas de chiffre carbone | `methodology.carbon_intensity_g_per_kwh` n'a pas de valeur par défaut ; fixez une valeur citée avec `low`, `high`, `source` et `year`. |
| Windows | utilisez `greenapi.cmd` ou `python -m greenapi` ; `greenapi init` affiche les lignes PowerShell des variables d'environnement ; mettez `PYTHONUTF8=1` si la console abîme les accents. |

Pour signaler un problème, joignez la sortie de `greenapi --json doctor`, le `run.json` et le dossier `logs/` du run : ils ne contiennent aucune valeur capturée.
