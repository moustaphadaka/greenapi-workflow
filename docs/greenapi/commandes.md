# Commandes

[English version](../international/greenapi/commands.md) · [Sommaire](README.md)

`greenapi` est une seule ligne de commande : `python -m greenapi` depuis un clone, avec les lanceurs `greenapi.sh` et `greenapi.cmd`.

## Options globales

Ces options se placent avant ou après le nom de la commande : `greenapi --profile ci run` et `greenapi run --profile ci` sont équivalents. Écrite après la commande, une option remplace la même option écrite avant, et les valeurs `--set` des deux côtés s'appliquent toutes, les dernières en dernier. `--only`, `--skip`, `--from` et `--to` sont acceptées après `run`, `--resume` et `--baseline` après `run` et les commandes d'étape.

| Option | Effet |
|---|---|
| `--config FICHIER` | fichier de configuration (par défaut `greenapi.yaml` du dossier courant ; les profils `demo` et `lab` se rabattent sur la démo fournie) |
| `--profile NOM` | `local`, `demo`, `ci` ou `lab` (voir [Profils](profils.md)) |
| `--set clé=valeur` | remplace une clé de configuration, répétable (`--set report.lang=en`) |
| `--run-dir DOSSIER` | dossier des rapports pour cette commande (par défaut `report.dir`) |
| `--lang fr\|en` | langue du résumé, du tableau de bord et des messages |
| `--json` | sortie lisible par une machine sur stdout |
| `--verbose` | plus de détails sur stderr |
| `--non-interactive` | ni question ni pause |
| `--no-open` | n'ouvre pas le tableau de bord |
| `--only a,b` / `--skip a,b` | n'exécute que ces étapes, ou les saute |
| `--from ÉTAPE` / `--to ÉTAPE` | exécute les étapes à partir de, ou jusqu'à, celle-ci |
| `--resume DOSSIER_RUN` | reprend ce run à sa première étape inachevée |
| `--baseline FICHIER` | `journeys-report.json` de référence pour les règles de régression (remplace `ci.baseline`) |

## Le pipeline

| Commande | Ce qu'elle fait |
|---|---|
| `greenapi run` | les étapes dans leur ordre fixe : `endpoints > record > mock > model > replay > analyze > simulate > gate`, puis le rapport |
| `greenapi endpoints` | l'analyseur de la saison 1, inchangé, sur les endpoints de la cible ([Saison 1](saison-1.md)) |
| `greenapi record` | démarre la cible et ses services, joue le parcours à travers le proxy d'enregistrement |
| `greenapi mock` | importe les contrats des dépendances dans Microcks |
| `greenapi model` | charge ou génère le workflow Arazzo de chaque parcours |
| `greenapi replay` | rejoue chaque workflow avec le runner intégré, un `traceparent` par étape |
| `greenapi analyze` | assemble appels et traces, calcule les métriques, les signaux et l'empreinte |
| `greenapi simulate` | rejoue un plan optimisé sur un contrat amélioré servi par Microcks |
| `greenapi gate` | évalue les budgets de parcours et les régressions |

Une étape seule après `record` reprend le dernier run (`greenapi analyze` réutilise ses enregistrements et ses rejeux) ; `--resume DOSSIER_RUN` en désigne un autre.

Chaque run écrit un dossier `reports/greenapi/runs/<AAAAMMJJ-HHMMSS>-<profil>/` avec `run.json` (manifeste), `journeys-report.json`, `summary.md`, `dashboard.html` et les dossiers `endpoints/`, `arazzo/`, `plans/`, `contracts/` et `logs/` ; `reports/greenapi/index.json` liste les runs et `latest.json` désigne le dernier. Les enregistrements et traces bruts sont supprimés après un run réussi, sauf si `safety.keep_recordings` vaut true.

## Autres commandes

| Commande | Ce qu'elle fait |
|---|---|
| `greenapi version` | version installée |
| `greenapi init [--dir DOSSIER] [--force]` | écrit un `greenapi.yaml` d'après le projet (Maven ou Gradle, propriétés Spring, services compose, fichiers OpenAPI) et affiche les lignes d'environnement pour PowerShell et les shells POSIX ; un fichier existant est gardé sauf avec `--force` |
| `greenapi doctor [--lab]` | vérifie Python, PyYAML, l'analyseur de la saison 1, la configuration, les réglages de sécurité, le moteur de conteneurs et sa mémoire, la mémoire de la machine, le disque, les ports, les images, l'agent Java, le JDK et Maven, Spectral ; `--lab` ajoute les vérifications du Lab (exemple, bundle hors ligne, branches de solution, build de l'orchestrateur) |
| `greenapi prefetch` | met en cache les images épinglées (par digest), l'agent Java (par somme de contrôle) et les wheels ; `--export FICHIER` écrit un bundle hors ligne, `--import FICHIER` le restaure sur une machine sans réseau, `--include CHEMIN` ajoute des fichiers au bundle, `--skip-images` et `--skip-wheels` en retirent des parties |
| `greenapi demo` | joue le parcours de devis fourni avec la coupe d'un talk : `--cut conf\|tia\|lab`, `--from ÉTAPE` reprend le dernier run de démo, `--fallback` montre les runs pré-générés (signalés comme tels), `--make-fallback` les produit, `--lab-duration 3h\|2h`, `--twin` utilise le jumeau Python, `--cue-sheet` affiche la fiche de conduite |
| `greenapi lab check ÉTAPE [--file FICHIER]` | point de contrôle d'une étape du Lab, de 0 (environnement) à 6 ; `--file` désigne la liste de signaux annotée de l'étape 2 (par défaut `signals.md`) |
| `greenapi report [DOSSIER_RUN] [--open]` | régénère le tableau de bord et le résumé d'un run depuis son JSON (par défaut le dernier run) |
| `greenapi compare RUN_A RUN_B` | compare deux runs (A est la référence) : dossiers de run, fichiers de rapport ou identifiants |
| `greenapi serve [--port N] [--bind ADRESSE] [--root DOSSIER]` | sert l'historique des runs en boucle locale (port 8000 par défaut), avec une page de comparaison |
| `greenapi clean [--all-runs]` | supprime les enregistrements et traces bruts gardés par les runs précédents ; `--all-runs` supprime aussi les dossiers de run |
| `greenapi config validate` / `greenapi config show` | valide la configuration / l'affiche fusionnée, secrets masqués |
| `greenapi plugins list` | liste les plugins enregistrés et leur origine |

## Codes de sortie

| Code | Signification |
|---|---|
| 0 | tout est passé |
| 1 | un score d'endpoint sous `endpoints.min_score` |
| 2 | un écart à un ADR |
| 3 | un budget de parcours dépassé, une régression ou un parcours en échec |
| 4 | une observation incomplète en mode strict (`ci.strict`, actif dans le profil `ci`) |
| 5 | une entrée invalide (configuration, contrat, workflow, arguments) |
| 6 | un problème d'environnement (moteur de conteneurs, port, mémoire, outil manquant) |
| 130 | interruption |

Quand plusieurs s'appliquent, le code le plus élevé l'emporte ; 130 l'emporte toujours. Chaque erreur indique sa cause et une correction.
