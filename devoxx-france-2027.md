# Devoxx France 2027 — Propositions CFP « Green API, saison 2 » (v1, brouillon)

> **Statut** : version 2 du 6 décembre 2026 (orateurs et règles de la plateforme intégrés), non soumise.
> **Événement** : Devoxx France 2027, du 7 au 9 avril 2027 à Paris. **Clôture du CFP : 10 janvier 2027.**
> Les marqueurs **⚠️** signalent ce qu'il faut confirmer avant de soumettre : limites de caractères des champs, éléments des bios, preuves du spike de faisabilité. Retirez-les tous du texte collé sur la plateforme.

## En trois schémas

Ces schémas sont des SVG animés : ils s'animent dans un navigateur et sur la page du dépôt. Ils illustrent les notes pour le comité et servent de base aux slides. Les chiffres affichés sont des exemples illustratifs.

### 1. Le problème : un endpoint vert ne fait pas un parcours vert

![Vos endpoints sont verts, votre parcours non : à gauche, cinq endpoints mesurés un par un, tous verts ; à droite, le parcours complet avec un N+1, un appel en double, une réponse trop lourde et du polling](diagrams/01-endpoint-vs-parcours.svg)

### 2. La méthode : du trafic au verdict CI, en une commande

![Pipeline en sept étapes réparties en trois temps : observer (enregistrer, mocker), comprendre (modéliser, rejouer, analyser), agir (simuler, bloquer en CI)](diagrams/02-workflow-analyse.svg)

### 3. Sous le capot : tout observer sans toucher au code

![Architecture : le runner Arazzo rejoue le parcours vers l'orchestrateur ; l'enregistreur, l'agent OpenTelemetry et Microcks alimentent l'analyseur, qui produit le rapport et le verdict CI](diagrams/03-architecture.svg)

## Sommaire

1. [Positionnement commun](#1-positionnement-commun)
2. [Proposition 1 — Conférence (45 min)](#2-proposition-1--conférence-45-min)
3. [Proposition 2 — Tools-in-Action (30 min)](#3-proposition-2--tools-in-action-30-min)
4. [Proposition 3 — Hands-on Lab](#4-proposition-3--hands-on-lab)
5. [Orateurs et bios](#5-orateurs-et-bios)
6. [À vérifier avant soumission](#6-à-vérifier-avant-soumission)

---

## 1. Positionnement commun

| Élément | Choix |
|---|---|
| Sujet | Mesurer et réduire l'empreinte des **parcours métier** d'API, pas seulement celle des endpoints |
| Track principal | Architecture (⚠️ libellé exact à vérifier sur devoxxfr2027.cfp.dev) |
| Langue | Français |
| Niveau | Intermédiaire |
| Public | Développeurs et architectes backend, tech leads, équipes plateforme et API |
| Orateurs | Thierno Diallo et Sébastien Degodez (AXA France), sur les trois propositions |
| Propositions | 3, sur 5 autorisées par la plateforme |

**Message central** : le gaspillage d'une API ne se voit pas endpoint par endpoint. Il se cache dans les enchaînements d'appels et dans l'orchestration interne.

**Ce qui change par rapport à 2026.** Notre Tools-in-Action de 2026, « Green Architecture : moins de gras, plus d'impact, plus d'efficacité ! », portait sur le score par endpoint, la compression GZIP, le filtrage des champs, la pagination et les contrôles SonarQube et Spectral. En 2027, on passe au parcours complet :

| 2026 : l'endpoint | 2027 : le parcours |
|---|---|
| Score par endpoint | Mesure par parcours métier complété |
| Appels externes | Appels externes **et** internes (OpenTelemetry) |
| Spécification OpenAPI | Workflows Arazzo **générés à partir du trafic**, puis rejoués |
| Corriger, puis mesurer | **Simuler** la correction sur des mocks Microcks avant de coder |
| Seuil de score en CI | **Budget de parcours** en CI |

**Un angle distinct par format** :

| Format | Angle | Promesse |
|---|---|---|
| Conférence 45 min | Le « pourquoi » et le pipeline complet | Passer de l'endpoint au parcours comme unité de mesure |
| Tools-in-Action 30 min | Démo de l'outil, une seule commande | Du trafic enregistré au rapport vert en 30 minutes |
| Hands-on Lab | Pratique guidée | Les participants trouvent le gaspillage, simulent, corrigent et verrouillent eux-mêmes |

Arc de démo commun, approfondi selon le format : **Enregistrer → Mocker → Modéliser → Rejouer → Analyser → Simuler → Bloquer en CI**.

**Note commune pour le comité (à coller dans chaque proposition)** :

> Nous proposons trois formats sur un même sujet, avec des angles distincts : la Conférence explique le pourquoi et le pipeline complet, le Tools-in-Action montre l'outil en une commande et le Hands-on Lab fait pratiquer. Ces formats se complètent mais restent indépendants : le comité peut n'en retenir qu'un seul. Nos deux orateurs couvrent les deux faces du sujet : l'analyse Green API, présentée par Thierno Diallo à Devoxx France 2026, et le support d'Arazzo dans Microcks, auquel contribue Sébastien Degodez. C'est la suite de notre Tools-in-Action de Devoxx France 2026 (https://m.devoxx.com/events/devoxxfr2026/talks/51626/green-architecture-moins-de-gras-plus-dimpact-plus-defficacit-), sans rien rejouer de son contenu. L'extension « parcours » de l'analyseur est en cours de développement et sa démo est prévue pour mi-mars 2027. Chaque promesse de ces résumés sera suivie dans une matrice de couverture contrôlée par script avant l'événement. Trois schémas animés résument le sujet (⚠️ lien public vers `docs/cfp/diagrams` à ajouter).

**Règles de formulation (pour des promesses honnêtes)** :

- Le choix du parcours complété comme unité fonctionnelle s'appuie sur une guidance du Green Software Foundation **encore à l'état de draft, non endossée**. Il faut toujours le préciser.
- Sur la génération d'Arazzo à partir du trafic, on écrit seulement : « aucun outil open source trouvé lors de recherches ciblées (décembre 2026) ». Cette phrase reste dans les notes au comité et doit être revérifiée la semaine de la soumission.
- Un signal de flux est rattaché à une règle officielle APIGreenScore quand elle existe. Sinon, on le présente comme une **extension de l'analyseur**, car le référentiel n'a pas de règle sur le N+1, le batching ou la parallélisation.
- Le **N+1 SQL** détecté dans les traces n'est promis que si le spike confirme la présence des spans de base de données. Sinon, on le montre avec la règle statique Creedengo GCI72. Le N+1 d'appels HTTP ne dépend pas de ce point.
- On présente d'abord les métriques physiques : appels, octets, millisecondes. L'énergie et le CO₂e sont une **estimation opérationnelle inspirée de SCI**, donnée sous forme de fourchette avec ses coefficients. Elle exclut les émissions embarquées, un écart assumé par rapport à ISO/IEC 21031.
- Les titres officiels APIGreenScore sont cités mot pour mot, avec attribution (licence CC BY-NC-ND) :
  - US05 « Choose the correct API based on use case »
  - US04 « Optimize queries to limit the information returned to - what is strictly necessary »
  - DE08 « Implemented filtering mechanism to limit payload size »
  - DE02 « Use Cache »
  - DE03 « Use the cache efficiently to avoid useless resources consumption »
  - AR01 « Use Event Driven Architecture »
  - Source : référentiel APIGreenScore, API Thinking Collective (https://github.com/API-Green-Score/APIGreenScore). ⚠️ Revérifier le texte exact et la lecture de la licence avant de soumettre.

---

## 2. Proposition 1 — Conférence (45 min)

| Champ | Valeur |
|---|---|
| Format | Conférence, 45 min questions comprises |
| Track | Architecture |
| Niveau | Intermédiaire |
| Langue | Français |
| Tags | green-it, api, architecture, opentelemetry, microcks, arazzo, openapi, ci-cd, sobriété numérique |

### Titre

**Green API, saison 2 : le gaspillage se cache dans vos parcours, pas dans vos endpoints**

Autres titres possibles :

- Votre API est verte. Et votre parcours ?
- Au-delà de l'endpoint : mesurer l'empreinte de vos parcours API avec OpenTelemetry, Microcks et Arazzo

### Résumé (texte à coller)

En 2026, nous avons mis nos API au régime : score par endpoint, compression, filtrage des champs, pagination, contrôles SonarQube et Spectral en CI. Tous nos endpoints sont passés au vert. Mais le parcours métier qui les enchaîne est-il sobre pour autant ?

Le gaspillage ne se voit pas endpoint par endpoint. Il se cache dans les enchaînements d'appels et dans l'orchestration interne : un orchestrateur qui appelle le même service dans une boucle (N+1), des appels en double, des réponses volumineuses dont on ne lit que trois champs, du polling là où un événement suffirait. Pris un par un, chaque endpoint est « vert ». Le parcours, lui, ne l'est pas.

Dans ce talk, nous changeons d'unité de mesure pour adopter le parcours métier complété, comme le recommande une guidance du Green Software Foundation (encore à l'état de draft). Et nous le faisons sans modifier le code des services observés :

- un proxy d'enregistrement et l'agent Java OpenTelemetry révèlent les appels externes et internes, leur taille et les champs réellement utilisés ;
- Microcks remplace les dépendances par des mocks ;
- des workflows Arazzo (la spécification de l'OpenAPI Initiative qui décrit des enchaînements d'appels) sont générés automatiquement à partir du trafic enregistré, puis rejoués ;
- l'analyse détecte les signaux de gaspillage et les rattache aux règles APIGreenScore quand elles existent. Elle les chiffre en appels, en octets et en millisecondes, puis en énergie et en CO₂e (sous forme de fourchette, méthode à l'appui) ;
- avant d'écrire une ligne de code, on simule la version optimisée sur Microcks et on mesure le gain ;
- enfin, un budget de parcours bloque les régressions en CI.

Démo en direct de bout en bout sur un parcours de devis d'assurance, avec un outillage open source.

### Ce que vous allez retenir

1. Pourquoi mesurer le parcours complété révèle un gaspillage qu'un score par endpoint ne voit pas.
2. Comment observer les appels externes et internes sans toucher au code, avec un proxy d'enregistrement, l'agent OpenTelemetry et un Collector local, sans backend de tracing.
3. Comment générer des workflows Arazzo rejouables à partir du trafic réel.
4. Comment simuler une optimisation sur des mocks Microcks avant de la coder, et en chiffrer honnêtement le gain.
5. Comment poser en CI un budget de parcours documenté par un ADR.

### Déroulé (45 min)

| Temps | Séquence | Contenu |
|---|---|---|
| 0–5 min | Le problème | Rappel de 2026 en une diapositive ; un parcours dont tous les endpoints sont verts mais qui gaspille ; le parcours complété comme unité de mesure |
| 5–12 min | Enregistrer | Proxy d'enregistrement (tailles, champs lus, valeurs hachées) ; agent Java OpenTelemetry → Collector → fichiers OTLP JSON ; arbre des appels internes |
| 12–19 min | Mocker et modéliser | Microcks mocke les dépendances ; workflow Arazzo généré à partir du trafic, les dépendances de données exprimées en expressions d'exécution |
| 19–29 min | Rejouer et analyser (démo) | Runner Arazzo intégré (un `traceparent` par étape) ; métriques par parcours ; signaux : N+1, appels en double, over-fetching, polling, appels séquentiels parallélisables, échanges non compressés ou non mis en cache ; rattachement aux règles officielles |
| 29–36 min | Simuler (démo) | Contrat amélioré servi par Microcks comme une version distincte ; rejeu du plan d'appels optimisé ; écarts avant/après |
| 36–40 min | Bloquer en CI (démo) | Budget de parcours, ADR `journey_budget`, pipeline qui échoue puis passe |
| 40–45 min | Limites, perspectives et questions | Passer des octets à l'énergie reste une approximation ; ce qui manque au référentiel (N+1, batching, parallélisation) ; perspective : vérifier une orchestration contre un workflow Arazzo dans Microcks 2.0 (en cours de développement) ; questions |

### Scénario de la démo

Un orchestrateur Spring Boot (⚠️ stack proposée, à confirmer) sert un parcours de devis d'assurance. Il appelle plusieurs dépendances mockées par Microcks et une base de données locale.

1. Point de départ : on joue le parcours une fois en passant par l'enregistreur. Le rapport montre les appels internes, les octets échangés et l'arbre des appels.
2. On affiche le workflow Arazzo généré, puis on le rejoue.
3. Les signaux apparaissent : N+1 d'appels HTTP, appel en double, réponse surdimensionnée, polling d'un statut.
4. Simulation : Microcks sert une version optimisée du contrat (filtrage des champs, endpoint groupé). On rejoue le plan optimisé et l'écart s'affiche.
5. Contrôle CI : la pull request de départ dépasse le budget du parcours et échoue. La version corrigée passe.

Plan B : des rapports générés à l'avance, signalés comme tels à l'écran.

### Notes pour le comité

- Coller la note commune (section 1).
- Ce format porte le « pourquoi » et le pipeline complet.
- Sébastien Degodez contribue au support d'Arazzo dans Microcks 2.0. Si cette version sort avant l'événement, nous montrerons aussi la vérification d'un parcours dans une session Microcks ; sinon, la démo repose entièrement sur Microcks 1.16.
- À notre connaissance, après des recherches ciblées en décembre 2026, aucun outil open source ne génère de workflows Arazzo à partir du trafic. ⚠️ À revérifier la semaine de la soumission.
- Méthode : les métriques physiques d'abord ; énergie et CO₂e en fourchette, selon une estimation opérationnelle inspirée de SCI qui exclut les émissions embarquées.
- Dépôt : ⚠️ lien public à confirmer. Preuves du spike de faisabilité, sans aucune donnée métier : ⚠️ à joindre après le spike.

---

## 3. Proposition 2 — Tools-in-Action (30 min)

| Champ | Valeur |
|---|---|
| Format | Tools-in-Action, 30 min |
| Track | Development Practices (⚠️ libellé exact à vérifier) |
| Niveau | Intermédiaire |
| Langue | Français |
| Tags | green-it, api, arazzo, microcks, opentelemetry, ci-cd, outillage |

### Titre

**Du trafic au rapport vert en 30 minutes : Arazzo, Microcks et APIGreenScore en action**

Autres titres possibles :

- Enregistrer, rejouer, simuler : un budget pour vos parcours API en CI
- Green API Score, saison 2 : une commande, un parcours, un verdict

### Résumé (texte à coller)

Une commande, un parcours métier, un verdict.

En 2026, nous avons présenté ici l'analyseur APIGreenScore endpoint par endpoint. Cette année, nous analysons le parcours complet, en direct et presque sans slides :

1. **Enregistrer** : on joue une fois un parcours sur un orchestrateur. Un proxy et l'agent OpenTelemetry capturent les appels externes et internes sans modifier le code. Seules la structure des échanges et des empreintes (hash) des valeurs sont conservées.
2. **Mocker** : Microcks remplace les dépendances.
3. **Modéliser** : le workflow Arazzo est généré à partir du trafic.
4. **Rejouer et analyser** : N+1, appels en double, over-fetching, polling. Chaque signal est chiffré en appels, en octets et en millisecondes, puis rattaché aux règles APIGreenScore quand elles existent.
5. **Simuler** : Microcks sert une version optimisée du contrat, on rejoue le parcours et le gain s'affiche avant toute modification du code.
6. **Bloquer** : la pull request échoue quand le parcours dépasse son budget.

Vous repartez avec les commandes, le workflow CI et un dépôt prêt à cloner.

### Ce que vous allez retenir

1. Brancher l'analyse de parcours sur un service existant sans toucher à son code.
2. Lire un rapport de parcours : appels, octets, latence, signaux et règles associées.
3. Tester une optimisation sur Microcks avant de la coder.
4. Ajouter un budget de parcours à un pipeline CI.

### Déroulé (30 min)

| Temps | Étape | Ce que voit la salle |
|---|---|---|
| 0–3 min | Contexte | De la saison 1 (l'endpoint) à la saison 2 (le parcours) ; la commande unique |
| 3–8 min | Enregistrer | Orchestrateur lancé avec les URL de ses dépendances redirigées et l'agent OpenTelemetry ; un parcours joué |
| 8–12 min | Mocker et modéliser | Contrats importés dans Microcks ; lecture du YAML Arazzo généré |
| 12–19 min | Rejouer et analyser | Rejeu ; rapport et dashboard du parcours ; signaux détectés |
| 19–24 min | Simuler | Version optimisée du contrat dans Microcks ; rejeu ; écart avant/après |
| 24–27 min | Bloquer | Contrôle CI : échec quand le budget est dépassé, puis succès |
| 27–30 min | Questions | Liens et ressources |

### Notes pour le comité

- Coller la note commune (section 1).
- Même format que notre Tools-in-Action de 2026, mais sur un sujet nouveau : le parcours, l'orchestration interne et la simulation sur mocks. Aucune démo de 2026 n'est rejouée.
- Démo minutée avec des points de reprise et des rapports de secours générés à l'avance, signalés comme tels à l'écran.
- Ce format montre uniquement l'outil. La Conférence couvre le pourquoi, le Lab la pratique.

---

## 4. Proposition 3 — Hands-on Lab

| Champ | Valeur |
|---|---|
| Format | Hands-on Lab, 3 h (une variante de 2 h est prête si le comité préfère un créneau plus court) |
| Track | Architecture (sinon Server-side & Cloud) |
| Niveau | Intermédiaire |
| Langue | Français |
| Animation | Thierno Diallo et Sébastien Degodez (le format impose au moins deux animateurs) |
| Tags | green-it, api, hands-on, opentelemetry, microcks, arazzo, spring-boot, ci-cd |

### Titre

**Chasse au gaspillage dans les parcours API : mesurer, simuler, corriger, verrouiller**

Autres titres possibles :

- Green API Lab : traquez le N+1, l'over-fetching et le polling dans un orchestrateur
- Votre orchestrateur au régime : un lab Green API avec OpenTelemetry, Microcks et Arazzo

### Résumé (texte à coller)

Un orchestrateur qui fonctionne, des endpoints tous verts… et un parcours métier qui fait beaucoup trop d'appels. À vous de le prouver, puis de le corriger.

Vous travaillerez sur une application de démo : un orchestrateur Spring Boot qui sert un parcours de devis d'assurance, avec des dépendances mockées par Microcks. Elle regorge d'anti-patterns de flux. Vous allez :

- mesurer le point de départ du parcours : appels externes et internes, octets, latence, arbre des appels OpenTelemetry ;
- lire et rejouer le workflow Arazzo généré à partir de votre propre trafic ;
- repérer les signaux de gaspillage (N+1, appels en double, over-fetching, polling, appels séquentiels parallélisables) et les rattacher aux règles APIGreenScore ;
- simuler la correction sur Microcks avant de coder, puis l'implémenter : appel groupé, filtrage des champs, cache, événement à la place du polling ;
- comparer la simulation à la réalité ;
- verrouiller le résultat avec un budget de parcours en CI et un ADR.

Chaque étape a son point de contrôle et sa branche de solution : personne ne reste bloqué. Vous repartez avec un pipeline réutilisable sur vos propres API.

### Ce que vous allez retenir

1. Une méthode reproductible : mesurer, simuler, corriger, verrouiller.
2. Repérer dans un arbre d'appels les anti-patterns de flux les plus coûteux.
3. Utiliser Microcks comme banc d'essai pour des contrats optimisés.
4. Mettre en place un budget de parcours en CI sur votre propre projet.

### Prérequis des participants

- Un ordinateur portable avec Docker ou Podman (⚠️ RAM minimale à confirmer, 8 Go visés).
- Python 3.10 ou plus, Git et un IDE.
- Un JDK et Maven, ou le build conteneurisé fourni (⚠️ à confirmer avec l'application de démo).
- Images et dépendances téléchargées à l'avance avec le script fourni. Le lab fonctionne ensuite hors ligne.
- Des bases en REST et OpenAPI, et savoir lire du Java.

### Déroulé (3 h, variante de 2 h)

| Étape | 3 h | 2 h | Point de contrôle |
|---|---|---|---|
| Accueil, objectifs, vérification de l'environnement | 15 min | 10 min | Script de vérification au vert |
| 1. Mesurer le point de départ du parcours (enregistrer, rejouer) | 25 min | 20 min | Premier rapport de parcours généré |
| 2. Lire l'arbre d'appels et les signaux, les rattacher aux règles | 25 min | 15 min | Liste des signaux annotée |
| Pause | 10 min | — | — |
| 3. Simuler la correction sur Microcks (contrat optimisé, rejeu) | 30 min | 20 min | Écart simulé affiché |
| 4. Corriger l'orchestrateur, mesurer à nouveau, comparer à la simulation | 35 min | 30 min | Budget respecté en local |
| 5. Verrouiller avec un budget de parcours en CI et un ADR | 15 min | 10 min | Pipeline qui échoue, puis passe |
| 6. Remplacer le polling par un événement, ou brancher votre propre API | 20 min | — | Signal de polling disparu |
| Conclusion et ressources | 5 min | 5 min | — |
| **Total** | **3 h** | **1 h 50 + 10 min de marge** | |

Dans la variante de 2 h, la pause et l'étape 6 disparaissent ; les branches de solution permettent de rattraper une étape.

### Notes pour le comité

- Coller la note commune (section 1).
- Version pratique du même sujet : les participants font eux-mêmes ce que montrent la Conférence et le Tools-in-Action.
- Animation à deux, comme l'exige le format : Thierno Diallo et Sébastien Degodez.
- Format de 3 h ; une variante de 2 h est prête (même parcours, sans la pause ni l'étape 6).
- Le lab réutilise l'application de démo de la Conférence. Le guide des participants et les branches de solution seront finalisés avant l'événement.
- Environnement utilisable hors ligne pour ne pas dépendre du Wi-Fi de la salle.

---

## 5. Orateurs et bios

Les deux orateurs portent les trois propositions et animent ensemble le Hands-on Lab. Chacun valide sa bio par écrit avant la soumission, et la soumission externe reçoit la validation interne d'AXA France.

### Thierno Diallo — AXA France

Thierno Diallo est ⚠️ [intitulé de poste] chez AXA France, où il travaille sur l'éco-conception des API et l'analyseur Green API Score ⚠️ [périmètre à confirmer]. En 2026, il a co-présenté à Devoxx France le Tools-in-Action « Green Architecture : moins de gras, plus d'impact, plus d'efficacité ! », consacré à la mesure de l'empreinte des API endpoint par endpoint.

### Sébastien Degodez — AXA France

Sébastien Degodez est ⚠️ [intitulé de poste] chez AXA France. Contributeur de Microcks, il y développe le support des workflows Arazzo pour la version 2.0. Il a aussi publié une démo qui rejoue un parcours d'assurance avec Microcks et Arazzo.

---

## 6. À vérifier avant soumission

À faire avant le 10 janvier 2027 :

- [ ] Au moment de coller, relever sur devoxxfr2027.cfp.dev les limites de caractères des champs et les libellés exacts des tracks, puis ajuster si besoin.
- [ ] Compléter les bios (intitulés de poste, éléments marqués ⚠️), ajouter les photos et obtenir l'accord écrit de chaque orateur.
- [ ] Obtenir la validation interne d'AXA France pour la soumission externe.
- [ ] Spike de faisabilité : confirmer les promesses qui en dépendent (N+1 SQL dans les traces, comptages Microcks, capture des en-têtes) et ajuster la formulation en cas d'échec.
- [ ] Choisir la stack de l'application de démo (Spring Boot proposé).
- [ ] Revérifier, la semaine de la soumission, qu'aucun outil open source ne génère d'Arazzo à partir du trafic.
- [ ] Confirmer la lecture de la licence APIGreenScore (CC BY-NC-ND) et le texte exact des titres cités.
- [ ] Confirmer le lien public du dépôt et la licence de l'analyseur.
- [ ] Ajouter chaque promesse à la matrice de couverture des promesses et la faire contrôler.
- [ ] Relire, vérifier les longueurs et retirer tous les marqueurs ⚠️ du texte collé sur la plateforme.



| Étape | 2 h | Point de contrôle |
|---|---|---|
| Accueil, objectifs, vérification de l'environnement | 10 min | Script de vérification au vert |
| 1. Mesurer le point de départ du parcours (enregistrer, rejouer) | 20 min | Premier rapport de parcours généré |
| 2. Lire l'arbre d'appels et les signaux, les rattacher aux règles | 15 min | Liste des signaux annotée |
| Pause | 10 min | — | — |
| 3. Simuler la correction sur Microcks (contrat optimisé, rejeu) | 20 min | Écart simulé affiché |
| 4. Corriger l'orchestrateur, mesurer à nouveau, comparer à la simulation | 30 min | Budget respecté en local |
| 5. Verrouiller avec un budget de parcours en CI et un ADR | 10 min | Pipeline qui échoue, puis passe |
| 6. Remplacer le polling par un événement, ou brancher votre propre API | — | Signal de polling disparu |
| Conclusion et ressources | 5 min | — |
| **Total** |**1 h 50 + 10 min de marge** | |
