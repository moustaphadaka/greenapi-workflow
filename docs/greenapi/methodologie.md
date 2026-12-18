# Méthodologie

[English version](../international/greenapi/methodology.md) · [Sommaire](README.md)

## L'unité : un parcours complété

Chaque chiffre est donné par parcours métier complété, pas par requête. L'unité fonctionnelle « parcours complété » suit une guidance du Green Software Foundation encore à l'état de draft, non endossée : `greenapi` produit une estimation opérationnelle inspirée de SCI, pas un score SCI.

Un parcours s'exécute `journeys[].repeat` fois (3 par défaut) ; chaque métrique est la médiane de ses runs complétés. Un run en échec est signalé, jamais moyenné avec les autres.

## Les métriques physiques d'abord

Le rapport et le tableau de bord les montrent avant tout chiffre d'énergie :

| Métrique | Définition |
|---|---|
| `external_calls` | appels du client vers la cible (un par tentative d'étape) |
| `internal_calls` | appels HTTP de la cible vers ses dépendances, vus par le proxy d'enregistrement et les traces |
| `db_calls` | appels de base de données vus dans les traces (quand l'agent Java produit des spans de base de données) |
| `fan_out` | `internal_calls / external_calls` |
| `wire_bytes` | octets sur le réseau, requêtes et réponses, après compression |
| `decoded_bytes` | les mêmes échanges décompressés |
| `latency_ms` | durée du parcours vue par le client |
| `exclusive_ms` | temps passé dans les composants réels mesurés, sans double compte des appels imbriqués |

Les compteurs d'appels de Microcks recoupent les appels vus par le proxy et les traces ; un désaccord est signalé comme tel.

## Énergie et CO2e, en fourchettes

L'énergie se déduit des métriques physiques, avec une valeur, une borne basse et une borne haute pour chaque coefficient, et chaque coefficient cite sa source :

* énergie réseau (Wh) = `wire_bytes` / 10^9 × `network_kwh_per_gb` × 1000 ;
* énergie serveur (Wh) = temps dans les composants réels (ms) / 3 600 000 × `server_power_w` ;
* les dépendances mockées n'ajoutent de l'énergie que par `mock_wh_per_call` (0 par défaut) ;
* CO2e (g) = énergie (Wh) / 1000 × `carbon_intensity_g_per_kwh`.

| Coefficient | Valeur | Basse | Haute | Source |
|---|---|---|---|---|
| `network_kwh_per_gb` | 0,059 | 0,059 | 0,81 | modèle Sustainable Web Design v4 (réseaux, opérationnel) ; borne haute : modèle SWD v3, système complet |
| `server_power_w` | 25 W | 12,5 W | 37,5 W | hypothèse de l'analyseur saison 1 ; l'écart de plus ou moins 50 % est une hypothèse explicite |
| `carbon_intensity_g_per_kwh` | aucune | aucune | aucune | pas de valeur par défaut : sans valeur citée, pas de chiffre carbone, et le rapport dit pourquoi |

La configuration de la démo fixe l'intensité carbone de la France d'après les données électriques annuelles d'Ember (valeur 2025 : 41,224 gCO2e/kWh, plage 40,337 à 78,553 sur 2019 à 2025, CC BY 4.0).

### Conventions et limites

* Les octets se comptent en GB décimaux (10^9 octets). Le modèle à 123 points de la saison 1 divise par 1024^3 (GiB) : pour un même coefficient, ses chiffres sont environ 6,9 % plus bas ; les deux conventions sont indiquées partout où un chiffre apparaît.
* L'énergie réseau calculée sur les octets est une approximation reconnue comme faible : à la marge, l'énergie du réseau ne varie pas linéairement avec les octets.
* L'énergie serveur n'utilise que le temps exclusif des composants réels mesurés (la cible, les dépendances réelles, les appels de base de données) : rien n'est compté deux fois.
* Exclus : les émissions intrinsèques (fabrication du matériel), les terminaux clients, le travail à l'intérieur des dépendances mockées (seulement `mock_wh_per_call`), la consommation au repos de l'infrastructure. Exclure les émissions intrinsèques est un écart à l'ISO/IEC 21031 (SCI), qui les exige.
* Pas de score composite : le verdict est un budget, et un budget de CO2e (`max_carbon_g`) se compare à la borne haute.

## Les signaux et les règles officielles

Chaque signal de flux est rattaché à une règle de la grille APIGreenScore quand elle existe, avec son titre officiel cité sans modification ; un signal sans règle officielle est étiqueté « analyzer extension ».

| Signal | Règle et titre officiel | Lien | Modèle d'ADR |
|---|---|---|---|
| `n_plus_one` | US05 "Choose the correct API based on use case" | apparenté (extension) | `0012-batch-calls-us05.md` |
| `sql_n_plus_one` | Creedengo GCI72 "Avoid SQL request in loop" | apparenté (extension) | aucun : corriger la boucle de requêtes dans le code |
| `duplicate_call` | DE02 "Use Cache" | couvert | `0003-etag-caching-strategy.md` |
| `over_fetching` | US04 "Optimize queries to limit the information returned to - what is strictly necessary" ; DE08 "Implemented filtering mechanism to limit payload size" | couvert | `0005-fields-filtering-de08.md` |
| `uncached_exchange` | DE03 "Use the cache efficiently to avoid useless resources consumption" | couvert | `0003-etag-caching-strategy.md` |
| `polling` | AR01 "Use Event Driven Architecture" | couvert | `0007-events-over-polling-ar01.md` |
| `parallelisable_sequential` | aucune | analyzer extension | aucun : gain de latence seulement |
| `uncompressed_exchange` | USXX "Compressed Payload" | listé | `0004-gzip-compression-middleware.md` |

Chaque signal porte une confiance (`high`, `medium`, `low`), ses preuves (comptes, opérations, chemins de champs, noms de paramètres, jamais une valeur capturée) et l'économie estimée en appels, octets et millisecondes. Un champ est utilisé quand sa valeur atteint une requête suivante ou la réponse du parcours ; un champ utilisé seulement à l'intérieur de l'orchestrateur paraît inutilisé : l'over-fetching sur un tel champ est un faux positif connu, signalé avec une confiance moyenne.

Le détecteur de N+1 SQL a besoin des spans de base de données de l'agent Java ; sans eux, il indique que le signal n'a pas pu être évalué au lieu de ne rien signaler.

## Simuler avant de coder

L'étape `simulate` construit un plan optimisé à partir des signaux (`simulation.apply` : appel groupé, filtrage des champs, dédoublonnage, compression, GET conditionnel, et événement à la place du polling), enregistre dans Microcks un contrat amélioré comme une version distincte et rejoue le plan contre lui. Le rapport montre les écarts, signalés « simulé sur mocks », et le budget que le plan respecterait. Après la correction, `greenapi compare` confronte la simulation au run réel.

## Les étiquettes historiques de l'analyseur saison 1

L'analyseur de la saison 1, lancé sans modification par l'étape `endpoints`, utilise certaines étiquettes avec un autre sens que la grille officielle :

* `DE01_compression` mesure la compression, alors que la DE01 officielle est "Prefer smallest format for exchange (JSON instead of XML)" ; la compression est la règle officielle "USXX : Compressed Payload".
* `US07_rate_limit`, `LO01_observability` et `DE06_delta` utilisent les identifiants US07, LO01 et DE06 avec un autre sens que l'officiel.
* Les règles affichées 206 (clé `range_206`, contenu partiel) et BIN01 (clé `AR02_format_cbor`, format binaire) n'ont pas d'identifiant officiel.

Les rapports de parcours ne reprennent jamais ces étiquettes : ils citent les identifiants officiels ci-dessus.

## Attribution

The "API Green Score Repository (AGSR)" is published by the API Thinking Collective : https://github.com/API-Green-Score/APIGreenScore. Son badge README indique GPL v3 et son LICENCE.md CC BY-NC-ND 4.0 ; tant que cette lecture n'est pas confirmée, `greenapi` ne cite que les titres officiels et ne redistribue aucun texte de règle. Règle Creedengo GCI72 : https://github.com/green-code-initiative/creedengo-rules-specifications.
