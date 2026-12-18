# Guide CI

[English version](../international/greenapi/ci.md) · [Sommaire](README.md)

En CI, `greenapi` utilise le profil `ci` : il démarre son propre Microcks et son propre Collector OpenTelemetry, propres au run et en boucle locale, enregistre et rejoue chaque parcours, évalue les budgets de parcours et fait échouer le job selon le verdict. Le pipeline a besoin d'un moteur de conteneurs (Docker sur les runners Linux hébergés), de Python 3.10+ et de ce qui construit et démarre l'API testée.

```sh
greenapi --profile ci --non-interactive --run-dir "$TMP/greenapi" run --baseline chemin/vers/journeys-report.json
```

Le job ne publie que `dashboard.html`, `journeys-report.json` et `summary.md`, jamais les enregistrements ni les traces bruts.

## Budgets et ADR

Un budget par parcours se déclare dans `greenapi.yaml` et se documente avec le modèle d'ADR `templates/adr/0011-journey-budget.md` :

```yaml
budgets:
  getQuote:
    max_calls: 10          # appels internes par parcours complété
    max_wire_kb: 100
    max_latency_ms: 1500
    forbid: [n_plus_one]   # signaux d'une confiance au moins égale à analysis.min_confidence
    regression:            # par rapport à la référence, en pourcentage
      calls_pct: 0
      wire_bytes_pct: 5
```

`max_carbon_g` est aussi accepté et se compare à la borne haute de la fourchette de CO2e ; `regression` accepte `calls_pct`, `wire_bytes_pct`, `latency_ms_pct`, `carbon_g_pct` et `db_calls_pct`.

* Le temps est bruité sur les runners partagés : dans les profils `ci` et `lab`, les règles de latence et de carbone sont indicatives (signalées, jamais bloquantes) sauf si le budget fixe `enforce_timing: true`. Les appels et les octets comptent toujours.
* Sans référence, les règles de régression passent avec un avis ; en mode strict (profil `ci`), le run est alors incomplet, code 4, sauf si `ci.allow_no_baseline` vaut true.

## Codes de sortie

| Code | Signification |
|---|---|
| 0 | tous les budgets sont respectés |
| 1 | un score d'endpoint sous `endpoints.min_score` |
| 2 | un écart à un ADR |
| 3 | un budget de parcours dépassé, une régression ou un parcours en échec |
| 4 | observation incomplète (stricte dans le profil `ci`) |
| 5 | entrée invalide |
| 6 | problème d'environnement |

## GitHub Actions

Copiez `templates/ci/greenapi-journeys.yml` dans `.github/workflows/` du dépôt de l'API et modifiez ses deux endroits marqués : l'installation d'un `greenapi` épinglé et la construction de l'API. Le modèle :

* s'exécute sur `pull_request` (jamais `pull_request_target`), avec des permissions en lecture seule et aucun secret ;
* épingle chaque action par SHA de commit, version en commentaire, d'après `versions.lock.json` ;
* met en cache les images épinglées et l'agent Java sous forme de bundle hors ligne, avec une clé tirée du fichier de verrouillage ;
* prend la référence dans un fichier commité ou dans le dernier artefact de la branche par défaut ;
* ajoute `summary.md` au résumé du job et échoue selon le verdict.

Le profil `ci` garde `safety.allow_writes` à false : un parcours avec des étapes POST, PUT, PATCH ou DELETE contre l'API démarrée par le job demande `safety: {allow_writes: true}` dans `greenapi.yaml`, une décision du dépôt.

## Azure DevOps

```yaml
# azure-pipelines.yml (extrait)
pool:
  vmImage: ubuntu-24.04
steps:
  - task: UsePythonVersion@0
    inputs: {versionSpec: "3.12"}
  - script: python -m pip install "$(GREENAPI_SPEC)"
    displayName: Installer un greenapi épinglé
  - script: ./mvnw -B -ntp -DskipTests package
    displayName: Construire l'API testée
  - script: |
      set +e
      greenapi --profile ci --non-interactive --run-dir "$(Agent.TempDirectory)/greenapi" run
      echo "##vso[task.setvariable variable=GREENAPI_EXIT]$?"
    displayName: greenapi run --profile ci
  - script: |
      run=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["path"])' "$(Agent.TempDirectory)/greenapi/latest.json")
      mkdir -p "$(Build.ArtifactStagingDirectory)/greenapi"
      cp "$(Agent.TempDirectory)/greenapi/$run"/{dashboard.html,journeys-report.json,summary.md} "$(Build.ArtifactStagingDirectory)/greenapi/"
    condition: always()
    displayName: Rassembler les fichiers de restitution
  - publish: $(Build.ArtifactStagingDirectory)/greenapi
    artifact: greenapi-journeys
    condition: always()
  - script: exit $(GREENAPI_EXIT)
    displayName: Verdict
```

## GitLab CI

```yaml
greenapi-journeys:
  image: python:3.12-slim
  services: [docker:dind]       # ou un runner avec Docker ou Podman
  variables:
    DOCKER_HOST: tcp://docker:2375
  script:
    - python -m pip install "$GREENAPI_SPEC"
    - ./mvnw -B -ntp -DskipTests package
    - greenapi --profile ci --non-interactive --run-dir greenapi-out run || code=$?
    - run=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["path"])' greenapi-out/latest.json)
    - mkdir -p greenapi-artefacts && cp greenapi-out/$run/{dashboard.html,journeys-report.json,summary.md} greenapi-artefacts/
    - exit ${code:-0}
  artifacts:
    when: always
    paths: [greenapi-artefacts/]
```

Avec Docker-in-Docker, les services se joignent par l'hôte `docker` et non en boucle locale : vérifiez cet hôte avec `greenapi doctor` et ne l'ajoutez à `safety.allow_hosts` que si c'est voulu. Un runner avec un Docker ou un Podman local garde tout en boucle locale.

Les extraits Azure DevOps et GitLab sont des points de départ écrits d'après le modèle GitHub ; les tests de ce dépôt ne les exécutent pas.
