# Démo « parcours devis » (saison 2)

Un orchestrateur de devis dont **chaque endpoint, pris isolément, est vert**
(gzip, `ETag`, `Cache-Control`, `fields`, pagination), mais dont le
**parcours complet gaspille** : c'est l'exemple des talks Devoxx France 2027
et du Hands-on Lab. Toutes les données sont synthétiques ; tous les hôtes sont
en boucle locale.

```text
client (play_journey.py) ──► quote-orchestrator :8095 ──► Clients       ┐
                                  │                 ──► Tarification  ├─ mockés par Microcks
                                  └─ H2 en mémoire  ──► Documents     ┘  depuis contracts/
```

| Dossier / fichier | Contenu |
|---|---|
| [`greenapi.yaml`](greenapi.yaml) | configuration de la démo (`greenapi run --profile demo` l'utilise sans argument) |
| [`orchestrator/`](orchestrator/) | l'orchestrateur Spring Boot 3.5 (Java 17), sans aucune ligne de code de traçage |
| [`twin/quote_twin.py`](twin/quote_twin.py) | le jumeau Python (bibliothèque standard) : même parcours, mêmes variantes, quand il n'y a pas de JDK |
| [`play_journey.py`](play_journey.py) | le pilote du parcours : crée un devis, attend qu'il soit prêt, lit sa synthèse |
| [`contracts/`](contracts/) | contrats OpenAPI de l'orchestrateur et des trois dépendances, avec exemples, `ETag` et `Cache-Control` |
| [`journeys/getQuote.inputs.yaml`](journeys/getQuote.inputs.yaml) | les entrées synthétiques du parcours |
| [`adr/`](adr/) | l'ADR `journey_budget` lu par l'étape `gate` |
| [`golden/`](golden/) | le workflow Arazzo généré attendu (test de non-régression) |
| [`cue-sheets/`](cue-sheets/) | fiches de conduite des coupes `conf`, `tia` et `lab` (générées) |
| [`tools/`](tools/) | générateur du contrat Documents (~200 Ko par réponse) |

## Les anti-patterns du point de départ

| Anti-pattern | Où | Signal greenapi |
|---|---|---|
| Tarification appelée une fois par ligne de devis | `POST /devis` | `n_plus_one` |
| Clients appelé deux fois avec la même requête | `POST /devis` | `duplicate_call` |
| Documents renvoie ~200 Ko dont trois champs sont lus | `GET /devis/{id}/synthese` | `over_fetching` |
| Le client interroge `GET /devis/{id}/statut` jusqu'à « PRET » | client | `polling` |
| Deux appels indépendants faits l'un après l'autre | `GET /devis/{id}/synthese` | `parallelisable_sequential` |
| Pas d'`Accept-Encoding`, pas de réutilisation de l'`ETag` | appels sortants | `uncompressed_exchange`, `uncached_exchange` |
| Une requête SQL par ligne (H2) | catalogue produits | `sql_n_plus_one` (seulement si l'agent trace JDBC : spike P01) |

Le polling est déterministe : un devis devient prêt après trois lectures du
statut (un compteur, pas une horloge).

## Variantes corrigées

Les variantes se choisissent par configuration, jamais en modifiant le code sur
scène : `QUOTE_VARIANT=baseline` (par défaut), `optimise` (tous les remèdes) ou
une liste parmi `dedupe`, `batch`, `fields`, `cache`, `compression`,
`parallel`. Le client lit le flux d'événements `GET /devis/{id}/evenements`
(`text/event-stream`) au lieu d'interroger `/statut` avec
`python play_journey.py --events`.

## Lancer

```bash
# Une fois : construire l'orchestrateur (JDK 17 ou plus récent, Maven)
mvn -q -f samples/journey-demo/orchestrator/pom.xml package

greenapi run --profile demo              # tout le parcours, une seule commande
greenapi demo --cut conf                 # coupe minutée de la conférence (tia, lab : les autres)
greenapi demo --cut conf --from replay   # reprise après un incident
greenapi demo --cut conf --fallback      # Plan B : rapports pré-générés, signalés comme tels
greenapi demo --twin                     # le jumeau Python, sans JDK
```

`greenapi demo` choisit seul le jumeau quand le jar ou le JDK manque. Les
fiches de conduite se régénèrent avec
`greenapi demo --cut conf --cue-sheet > samples/journey-demo/cue-sheets/conf.md`.

## Rapports pré-générés (Plan B)

`greenapi demo --cut conf --make-fallback` joue chaque run de la coupe sans
interaction et garde ses fichiers de restitution (jamais les enregistrements
bruts) dans `fallback/conf/`, avec `fallback.json`. Ils doivent être produits
sur une machine avec Docker ou Podman et le vrai Microcks, puis relus et
commités : ceux des tests utilisent un faux Microcks et ne sont jamais commités.
`greenapi prefetch --export` les ajoute au bundle hors ligne.

## Image de démo (non vérifiée)

[`orchestrator/Dockerfile`](orchestrator/Dockerfile) et
[`orchestrator/build-image.sh`](orchestrator/build-image.sh) construisent
`greenapi/journey-demo:<version>` pour un poste sans JDK. Le réseau entre le
conteneur et l'enregistreur de greenapi dépend du runtime (spike P01) ; sous
Linux, une commande de lancement possible est :

```bash
greenapi run --profile demo --set target.java_agent=false --set 'target.start.command=docker run --rm --network host -e SERVER_ADDRESS=127.0.0.1 -e SERVER_PORT -e QUOTE_VARIANT -e CLIENTS_API_URL -e TARIFICATION_API_URL -e DOCUMENTS_API_URL greenapi/journey-demo:0.1.0'
```

Avec `--network host`, le conteneur partage les interfaces de l'hôte :
`SERVER_ADDRESS=127.0.0.1` garde l'écoute en boucle locale (NFR-008). Tant que
le spike ne l'a pas validée, JDK et Maven restent le chemin documenté.

## Golden

`golden/getQuote.arazzo.yaml` est le workflow Arazzo que l'étape `model`
génère à partir du parcours (identique avec l'orchestrateur et le jumeau). Après
relecture d'un changement voulu :
`GREENAPI_UPDATE_GOLDENS=1 python -m pytest tests/greenapi/test_pipeline_e2e.py`.
Le rapport de parcours de référence (comptes d'appels exacts, octets à ±1 %)
sera produit avec le JDK épinglé et le vrai Microcks (P11-T02) ; la CI de la
démo l'utilise comme baseline (`ci.baseline`).
