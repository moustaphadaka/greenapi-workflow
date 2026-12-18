# Référence de configuration

Page générée par `python -m greenapi.docgen --write` à partir de `greenapi/resources/greenapi.schema.json` ; ne pas la modifier à la main.

La configuration se lit dans cet ordre, la dernière source l'emportant : valeurs par défaut, profil, `greenapi.yaml`, variables d'environnement `GREENAPI_A__B__C` (par exemple `GREENAPI_REPORT__LANG=en`), options `--set a.b=valeur`, puis les options de la commande.
Une clé inconnue est refusée avec une suggestion. Les chemins relatifs se lisent depuis le dossier du fichier de configuration.
`greenapi.yaml` lance des commandes et charge des plugins : relisez-le comme du code.

## `version`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `version` | entier | `1` | `1` | Version du format de ce fichier ; seule la version 1 existe. |

## `profile`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `profile` | texte | `local` | `local`, `demo`, `ci`, `lab` | Profil appliqué par défaut (voir la page des profils) ; `--profile` le remplace. |

## `project`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `project` | objet | — |  | Le projet observé. |
| `project.name` | texte | `greenapi-project` |  | Nom affiché dans les rapports et le tableau de bord. |

## `target`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `target` | objet | — |  | L'API observée : celle qui orchestre le parcours. |
| `target.url` | texte | `http://127.0.0.1:8081` |  | URL de base de la cible. Son hôte doit figurer dans `safety.allow_hosts`. |
| `target.openapi` | texte \| null | `null` |  | Contrat OpenAPI de la cible (chemin ou URL) : gabarits de chemins, analyse saison 1, génération Arazzo. |
| `target.java_agent` | booléen | `true` |  | Attache l'agent Java OpenTelemetry au démarrage de la cible (`JAVA_TOOL_OPTIONS`), pour l'arbre d'appels internes. |
| `target.auth` | objet | — |  | Authentification envers la cible. |
| `target.auth.bearer_env` | texte \| null | `null` |  | Nom de la variable d'environnement qui contient un jeton bearer ; le jeton n'est jamais écrit ni passé en ligne de commande. |
| `target.start` | objet | — |  | Démarrage de la cible par greenapi ; sans commande, la cible doit déjà tourner. |
| `target.start.command` | texte \| null | `null` |  | Commande de démarrage (exécutée telle quelle : à relire comme du code). |
| `target.start.env` | table de texte | `{}` |  | Variables d'environnement ajoutées au processus de la cible (nom → valeur). |
| `target.start.health` | texte | `/actuator/health` |  | Chemin interrogé jusqu'à une réponse 2xx avant d'enregistrer. |
| `target.start.timeout_s` | nombre | `90` |  | Délai maximal de démarrage, en secondes. |

## `dependencies`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `dependencies` | liste de objet | `[]` |  | Les API appelées par la cible. |
| `dependencies[].name` | texte | — |  | Nom court de la dépendance (route du proxy, service Microcks). |
| `dependencies[].contract` | texte \| null | — |  | Contrat OpenAPI de la dépendance, importé dans Microcks en mode `mock`. |
| `dependencies[].mode` | texte | — | `mock`, `real` | `mock` : servie par Microcks ; `real` : l'API réelle à `url` (hôte autorisé dans `safety.allow_hosts`). |
| `dependencies[].url` | texte \| null | — |  | URL réelle de la dépendance (mode `real`). |
| `dependencies[].env` | texte \| null | — |  | Variable d'environnement par laquelle la cible lit l'URL de base de cette dépendance ; greenapi la redirige vers le proxy d'enregistrement. |

## `journeys`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `journeys` | liste de objet | `[]` |  | Les parcours métier mesurés. |
| `journeys[].id` | texte | — |  | Identifiant du parcours (rapports, budgets, `x-greenapi-journey`). |
| `journeys[].arazzo` | texte \| null | — |  | Workflow Arazzo existant ; sans lui, l'étape model le génère à partir du trafic. |
| `journeys[].inputs` | texte \| null | — |  | Fichier YAML des entrées synthétiques du parcours. |
| `journeys[].repeat` | entier | — |  | Nombre d'exécutions du parcours par étape replay (3 si absent). |

## `record`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `record` | objet | — |  | Comment le trafic du parcours est produit pendant l'enregistrement. |
| `record.source` | texte | `auto` | `auto`, `arazzo`, `command`, `manual`, `har` | `auto` choisit `arazzo` si le parcours a un workflow, puis `command`, sinon `manual` ; `har` importe un fichier sans service vivant. |
| `record.command` | texte \| null | `null` |  | Commande qui joue le parcours (source `command`). |
| `record.har` | texte \| null | `null` |  | Fichier HAR importé (source `har`) ; seules la structure et des empreintes sont gardées. |
| `record.timeout_s` | nombre | `120` |  | Délai maximal de l'enregistrement, en secondes. |

## `stages`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `stages` | objet | — |  | Étapes actives du pipeline, dans l'ordre fixe endpoints, record, mock, model, replay, analyze, simulate, gate. |
| `stages.endpoints` | booléen | `true` |  | Analyse saison 1 des endpoints (analyseur inchangé). |
| `stages.record` | booléen | `true` |  | Enregistrement du parcours à travers le proxy. |
| `stages.mock` | booléen | `true` |  | Import des contrats dans Microcks. |
| `stages.model` | booléen | `true` |  | Génération ou chargement du workflow Arazzo. |
| `stages.replay` | booléen | `true` |  | Rejeu du workflow par le runner intégré, avec traces. |
| `stages.analyze` | booléen | `true` |  | Assemblage, métriques, signaux et empreinte. |
| `stages.simulate` | booléen | `true` |  | Plan optimisé rejoué sur un contrat amélioré servi par Microcks. |
| `stages.gate` | booléen | `true` |  | Verdict des budgets de parcours et des régressions. |

## `endpoints`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `endpoints` | objet | — |  | Réglages de l'étape endpoints (saison 1). |
| `endpoints.min_score` | nombre \| null | `null` |  | Score saison 1 minimal ; en dessous, code de sortie 1. `null` : pas de seuil. |
| `endpoints.repeat` | entier | `3` |  | Mesures par endpoint (option `--repeat` de l'analyseur). |
| `endpoints.spec_only` | booléen | `false` |  | Analyse le contrat sans appeler l'API. |
| `endpoints.adr_dir` | texte \| null | `null` |  | Dossier des ADR vérifiés (code de sortie 2 sur un écart). |

## `services`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `services` | objet | — |  | Services démarrés par greenapi : Microcks et le Collector OpenTelemetry. |
| `services.runtime` | texte | `auto` | `auto`, `docker`, `podman` | Moteur de conteneurs : `auto` essaie Docker puis Podman. |
| `services.microcks` | objet | — |  | Microcks, qui remplace les dépendances par des mocks. |
| `services.microcks.mode` | texte | `auto` | `auto`, `url`, `off` | `auto` : un Microcks propre au run, supprimé ensuite ; `url` : une instance existante ; `off` : aucun. |
| `services.microcks.url` | texte \| null | `null` |  | URL de l'instance existante (mode `url`). |
| `services.microcks.allow_import_on_named` | booléen | `false` |  | Autorise l'import de contrats dans une instance partagée (mode `url`). |
| `services.microcks.flush_delay_s` | nombre | `3` |  | Attente avant de lire les compteurs d'appels de Microcks, en secondes. |
| `services.collector` | objet | — |  | Le Collector OpenTelemetry qui écrit les traces en fichiers OTLP JSON. |
| `services.collector.mode` | texte | `auto` | `auto`, `url`, `off` | `auto` : un Collector propre au run ; `url` : un Collector existant ; `off` : pas de traces. |
| `services.collector.url` | texte \| null | `null` |  | Point d'entrée OTLP du Collector existant (mode `url`). |
| `services.collector.dir` | texte \| null | `null` |  | Dossier où le Collector existant écrit ses fichiers OTLP JSON. |
| `services.ports` | table de entier | `{}` |  | Ports fixes par service (nom → port) ; sinon des ports libres sont choisis. |
| `services.offline` | booléen | `false` |  | N'utilise que le cache et le bundle hors ligne : aucun téléchargement. |
| `services.stage_timeout_s` | nombre ≥ 1 | `900` |  | Délai maximal par étape, en secondes. |

## `analysis`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `analysis` | objet | — |  | Réglages de l'analyse de parcours. |
| `analysis.min_confidence` | texte | `high` | `high`, `medium`, `low` | Confiance minimale d'un signal pour compter dans `forbid` d'un budget ; les autres sont listés à part. |
| `analysis.signals` | table | `{}` |  | Seuils par type de signal (type → seuils), par exemple `n_plus_one: {min_calls: 3}`. |
| `analysis.min_value_length` | entier | `4` |  | Longueur minimale d'une valeur pour relier une réponse à une requête suivante (lignage par empreintes). |
| `analysis.min_link_confidence` | texte | `medium` | `high`, `medium`, `low` | Confiance minimale d'un lien inféré pour devenir une expression d'exécution du workflow généré. |
| `analysis.disabled` | liste de texte | `[]` |  | Types de signaux désactivés. |

## `methodology`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `methodology` | objet | — |  | Coefficients d'énergie et de carbone ; chaque valeur porte `low`, `high`, `source` (et `year` pour le carbone). |
| `methodology.network_kwh_per_gb` | table | `{}` |  | Intensité réseau en kWh par GB décimal ; par défaut 0,059 (SWD v4), plage 0,059 à 0,81 (SWD v3). |
| `methodology.server_power_w` | table | `{}` |  | Puissance d'un composant réel occupé, en W ; par défaut 25 (hypothèse saison 1), plage 12,5 à 37,5. |
| `methodology.carbon_intensity_g_per_kwh` | table | `{}` |  | Intensité carbone en gCO2e par kWh, sans valeur par défaut : sans valeur citée, pas de chiffre carbone. |
| `methodology.mock_wh_per_call` | nombre | `0` |  | Énergie attribuée à chaque appel servi par un mock, en Wh. |

## `budgets`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `budgets` | table | `{}` |  | Budgets par parcours (id → règles) : `max_calls`, `max_wire_kb`, `max_latency_ms`, `max_carbon_g`, `forbid`, `regression` et `enforce_timing` (règles de temps bloquantes en profils `ci` et `lab`). |

## `simulation`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `simulation` | objet | — |  | Réglages de la simulation sur mocks. |
| `simulation.variant_version` | texte | `{version}-optimised` |  | Version Microcks du contrat amélioré ; `{version}` est la version du contrat d'origine. |
| `simulation.apply` | liste de texte | `[batch, fields, dedupe, compression, conditional_get]` |  | Transformations appliquées au plan : `batch`, `fields`, `dedupe`, `compression`, `conditional_get`, `events`. |

## `report`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `report` | objet | — |  | Restitution : rapports, résumé et tableau de bord. |
| `report.dir` | texte | `reports/greenapi` |  | Dossier des runs (`runs/<id>`, `index.json`, `latest.json`). |
| `report.lang` | texte | `fr` | `fr`, `en` | Langue du résumé et du tableau de bord. |
| `report.open` | booléen | `false` |  | Ouvre le tableau de bord à la fin du run. |
| `report.keep_runs` | entier | `20` |  | Nombre de runs conservés ; les runs de secours ne sont jamais supprimés. |

## `safety`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `safety` | objet | — |  | Règles de sécurité appliquées à chaque appel et à chaque donnée. |
| `safety.allow_hosts` | liste de texte | `[127.0.0.1, localhost]` |  | Hôtes que greenapi peut appeler ou relayer (`*.exemple.org` accepté). |
| `safety.allow_writes` | booléen | `false` |  | Autorise POST, PUT, PATCH et DELETE hors du Microcks propre au run. |
| `safety.capture_bodies` | booléen | `false` |  | Ajoute aux mocks des exemples enregistrés ; à réserver au trafic synthétique. |
| `safety.keep_recordings` | booléen | `false` |  | Garde les enregistrements et traces bruts après un run réussi (sinon supprimés ; `greenapi clean` les efface). |
| `safety.bind` | texte | `127.0.0.1` |  | Adresse d'écoute des services locaux ; autre chose que la boucle locale déclenche un avertissement. |
| `safety.secret_headers` | liste de texte | `[]` |  | En-têtes masqués en plus de `Authorization`, `Proxy-Authorization`, `Cookie` et `Set-Cookie`. |
| `safety.secret_fields` | liste de texte | `[]` |  | Champs masqués sans empreinte : nom du champ ou pointeur JSON complet (`/client/iban`). |

## `ci`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `ci` | objet | — |  | Comportement en intégration continue. |
| `ci.strict` | booléen | `false` |  | Une observation incomplète donne le code de sortie 4 au lieu d'un avertissement. |
| `ci.baseline` | texte \| null | `null` |  | `journeys-report.json` de référence pour les règles `regression`. |
| `ci.allow_no_baseline` | booléen | `false` |  | En mode strict, accepte l'absence de référence : les règles `regression` passent avec un avis au lieu du code 4. |

## `plugins`

| Clé | Type | Défaut | Valeurs | Description |
|---|---|---|---|---|
| `plugins` | liste de texte | `[]` |  | Modules Python chargés comme plugins (à relire comme du code). |

## Profils

Chaque profil remplace ces valeurs par défaut (voir aussi [la page des profils](profils.md)) :

* `local` : aucune
* `demo` : `report.lang: fr`, `report.open: true`, `safety.allow_writes: true`, `safety.keep_recordings: true`
* `ci` : `ci.strict: true`, `report.open: false`
* `lab` : `report.open: false`, `safety.allow_writes: true`, `safety.keep_recordings: true`, `services.offline: true`
