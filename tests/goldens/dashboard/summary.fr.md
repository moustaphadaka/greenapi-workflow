# Tableau de bord greenapi · quote-orchestrator

Exécution : `20261218-090000-demo` · Profil : demo

## Verdict

**✖ échec — Code de sortie 3 (budget, régression ou parcours en échec)**

Raisons :

- ADR 11 (0011-journey-budget.md) failed (journey check).
- ADR 12 (0012-batch-calls-us05.md) failed (journey check).
- Journey getQuote: max_calls failed (calls 12 > 10).
- Journey getQuote: max_wire_kb failed (wire_kb 208.045 > 100).
- Journey getQuote: forbid failed (forbidden signal(s): n_plus_one).

Remarques :

- No baseline report (missing): regression rules pass with a notice.

| Étape | Statut | Message |
|---|---|---|
| `endpoints` | ✔ ok | season-1 score 57/123 (grade D, spectral skipped) |
| `record` | ✔ ok | getQuote via command: 5 external calls, 7 internal calls |
| `mock` | ✔ ok | 3 mocked dependencies in Microcks (run-scoped); recorded examples not added (safety.capture_bodies is false): mocks answer with contract examples |
| `model` | ✔ ok | getQuote: generated, 3 steps, 2 links (lint: skipped) |
| `replay` | ✔ ok | getQuote: 3/3 runs ok, 36 recorded calls |
| `analyze` | ✔ ok | getQuote: completed, 12 calls, 12 signals (traces skipped, Microcks cross-check match) |
| `simulate` | ✔ ok | getQuote: -3 calls, -202327 bytes on mocks (-98.7 %) — simulated on mocks |
| `gate` | ✔ ok | verdict failed (exit 3); budgets: failed — ADR 11 (0011-journey-budget.md) failed (journey check). |

## Endpoints contre parcours

- Score saison 1 : **57 / 123** (Note D, spécification seule) — 9 endpoint(s) vert(s) sur 11
- [Ouvrir le rapport des endpoints (saison 1)](endpoints/index.html)
- Parcours getQuote : ✔ terminé, 12 appels, 208 Ko transférés, budget ✖ échec

## Parcours getQuote — ✔ terminé

### Mesures physiques

| Mesure | Valeur |
|---|---|
| Appels externes | 5 |
| Appels aux dépendances | 7 |
| Requêtes SQL | 0 |
| Éventail (appels aux dépendances par appel externe) | 1,40 |
| Octets transférés | 208 045 octets |
| Octets décodés | 202 534 octets |
| Latence du parcours | 238,1 ms |
| Temps propre des composants réels | 28,24 ms |

par parcours terminé (moyenne de 3 exécution(s))

### Énergie et CO₂e

Énergie : **0,0125 Wh** (plage basse – haute 0,0124 – 0,169 Wh) · CO₂e : **0,000514 g CO₂e** (plage basse – haute 0,000499 – 0,0133 g CO₂e)

Les appels, octets et millisecondes viennent d'abord ; l'énergie et le CO₂e en sont dérivés, avec une plage basse – haute. Voir la méthodologie.

### Signaux

| Signaux | Confiance | Règle de référence | Économie estimée | Recommandation |
|---|---|---|---|---|
| Appels N+1 (`n_plus_one-1`) | élevée | US05 “Choose the correct API based on use case” (apparentée) — extension de l'analyseur | 2 appel(s), 927 octets, 53,70 ms | Remplacer les 3 appels à GET /tarifs/{produitId} sur tarification par un appel groupé (POST /tarifs/batch). |
| Appel en double (`duplicate_call-1`) | élevée | DE02 “Use Cache” (couverte) | 1 appel(s), 892 octets, 31,70 ms | Réutiliser la première réponse de GET /clients/{clientId} sur clients au lieu de l'appeler 2 fois. |
| Données récupérées en trop (`over_fetching-1`) | moyenne | US04 “Optimize queries to limit the information returned to - what is strictly necessary” (couverte); DE08 “Implemented filtering mechanism to limit payload size” (couverte) | 0 appel(s), 534 octets, 0 ms | Ne demander à clients que les 4 champs utilisés de GET /clients/{clientId} (paramètre fields). |
| Données récupérées en trop (`over_fetching-2`) | moyenne | US04 “Optimize queries to limit the information returned to - what is strictly necessary” (couverte); DE08 “Implemented filtering mechanism to limit payload size” (couverte) | 0 appel(s), 193 773 octets, 0 ms | Ne demander à documents que les 4 champs utilisés de GET /documents/{dossierId} (paramètre fields). |
| Échange sans cache (`uncached_exchange-1`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 292 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /clients/{clientId} sur clients est relu. |
| Échange sans cache (`uncached_exchange-2`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 69 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /clients/{clientId}/preferences sur clients est relu. |
| Échange sans cache (`uncached_exchange-3`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 133 469 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /documents/{dossierId} sur documents est relu. |
| Échange sans cache (`uncached_exchange-4`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 137 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /tarifs/{produitId} sur tarification est relu. |
| Échange sans cache (`uncached_exchange-5`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 122 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /tarifs/{produitId} sur tarification est relu. |
| Échange sans cache (`uncached_exchange-6`) | élevée | DE03 “Use the cache efficiently to avoid useless resources consumption” (couverte) | 0 appel(s), 119 octets, 0 ms | Envoyer If-None-Match avec l'ETag mémorisé quand GET /tarifs/{produitId} sur tarification est relu. |
| Interrogation répétée (polling) (`polling-1`) | élevée | AR01 “Use Event Driven Architecture” (couverte) | 2 appel(s), 973 octets, 6,20 ms | Remplacer les 3 interrogations de GET /devis/{devisId}/statut par un flux d'événements ou un webhook. |
| Échange non compressé (`uncompressed_exchange-1`) | élevée | USXX “Compressed Payload” (listée, sans score) | 0 appel(s), 162 564 octets, 0 ms | Envoyer Accept-Encoding: gzip sur les appels à GET /documents/{dossierId} sur documents. |

Titres de règles cités textuellement, en anglais, depuis le dépôt APIGreenScore (CC BY-NC-ND 4.0).

### Simulation avant / après (simulé sur les mocks)

| Mesure | Avant | Après | Écart |
|---|---|---|---|
| Appels | 7 | 4 | −3 |
| Octets transférés | 205 014 octets | 2 687 octets | −202 327 octets |
| Latence du parcours | 211,9 ms | 132,7 ms | −79,16 ms |

- 3 requête(s) conditionnelle(s) comptée(s) comme 304 Not Modified (en-têtes seuls) : les mocks Microcks n'évaluent pas If-None-Match.
- Non modélisé : CPU de l'orchestrateur, base de données réelle, topologie réseau
- Budget projeté (projeté à partir de la simulation) : ✔ passerait

### Budgets et régressions

Statut du budget : **✖ échec**

| Règle | Limite | Mesuré | Statut |
|---|---|---|---|
| Appels au maximum | 10 | 12 | ✖ échec |
| Ko transférés au maximum | 100 | 208,0 | ✖ échec |
| Latence maximale (ms) | 1 500 | 238,1 | ✔ réussi |
| Signaux interdits | n_plus_one | n_plus_one | ✖ échec |

Aucune référence : les règles de régression passent avec une remarque.

## Décisions d'architecture (ADR)

| ADR | Titre | Origine | Résultat |
|---|---|---|---|
| 11 (`0011-journey-budget.md`) | Journey budget verified by greenapi (calls, bytes, forbidden signals) | parcours | ✖ échec |
| 12 (`0012-batch-calls-us05.md`) | Batch dependency calls instead of calling once per item (US05) | parcours | ✖ échec |

## Méthodologie et provenance

- Unité fonctionnelle : parcours terminé. L'unité « parcours terminé » suit une recommandation de la Green Software Foundation encore à l'état de brouillon, non adoptée.
- Intensité énergétique du réseau : 0,0590 (0,0590 – 0,810) kWh per decimal GB. value and low: Sustainable Web Design model v4, networks, operational energy intensity 0.059 kWh/GB (https://sustainablewebdesign.org/estimating-digital-emissions/); high: Sustainable Web Design model v3 (legacy), whole-system intensity 0.81 kWh/GB (https://sustainablewebdesign.org/estimating-digital-emissions-version-3); read on 2026-12-18. Unit convention: decimal GB (the v3 figure is derived from TWh per EB with SI prefixes; the v4 page states no convention, so decimal GB is assumed: a GiB reading would raise figures by about 7 %).
- Puissance serveur : 25 (12,50 – 37,50) W per busy real component. value: season-1 analyzer assumption DEFAULT_SERVER_POWER_W = 25 W; low and high are an explicit assumption of plus or minus 50 %, since no published spread is attached to that value.
- Intensité carbone de l'électricité : 41,22 (40,34 – 78,55) gCO2e per kWh. Ember, Yearly electricity data, France, emissions intensity of total generation (gCO2e per kWh): 2025 value; low and high are the lowest and highest yearly values from 2019 to 2025. CC BY 4.0. <https://ember-energy.org/data/yearly-electricity-data/>
- Exclusions : émissions intrinsèques (fabrication du matériel); terminaux des clients; travail interne des dépendances mockées (seulement mock_wh_per_call); consommation au repos et de base de l'infrastructure
- Observateurs : Exécuteur Arazzo ✔ ok, Proxy enregistreur ✔ ok, Traces OpenTelemetry – ignoré, Microcks ✔ ok
- Recoupement Microcks : ✔ concordant

Attributions : The "API Green Score Repository (AGSR)" is published by the API Thinking Collective (CC BY-NC-ND 4.0, <https://github.com/API-Green-Score/APIGreenScore>).

_Rapport généré par greenapi 0.1.0_
