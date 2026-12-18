# greenapi : mesurer le parcours complet, pas seulement l'endpoint

`greenapi` enregistre un parcours métier à travers une API et ses dépendances, le rejoue avec des mocks Microcks et un workflow Arazzo, mesure les appels, les octets et le temps par parcours complété, signale le gaspillage de flux (N+1, appels en double, over-fetching, polling, appels séquentiels parallélisables, échanges non compressés ou non mis en cache), simule un contrat amélioré avant toute modification du code et bloque les régressions en CI avec un budget de parcours.

Une commande, un parcours métier, un verdict.

[English version](../international/greenapi/README.md)

## Démarrage rapide : la démo en une commande

Prérequis : Python 3.10 ou plus, Docker ou Podman (pour Microcks et le Collector OpenTelemetry) et, pour l'orchestrateur Spring Boot, un JDK 17+ avec Maven (sans eux, la démo joue le même parcours avec un jumeau Python).

```sh
python -m pip install -e .
greenapi doctor            # vérifie Python, le moteur de conteneurs, la mémoire, les ports, les images
greenapi demo              # le parcours de devis d'assurance : un run en échec, puis le run corrigé
```

`greenapi demo` utilise la configuration fournie `samples/journey-demo/greenapi.yaml`. Dans un terminal, il marque une pause entre les segments ; `greenapi --non-interactive demo` enchaîne sans pause. Le tableau de bord de chaque run s'ouvre depuis `reports/greenapi/latest.json`.

Sur votre propre API :

```sh
greenapi init              # écrit un greenapi.yaml d'après le projet (Maven, Gradle, compose, OpenAPI)
greenapi doctor
greenapi run               # endpoints > record > mock > model > replay > analyze > simulate > gate
```

## Pages

| Page | Contenu |
|---|---|
| [Commandes](commandes.md) | chaque commande, ses options et les codes de sortie |
| [Référence de configuration](configuration.md) | chaque clé de `greenapi.yaml`, générée depuis le schéma |
| [Profils](profils.md) | `local`, `demo`, `ci`, `lab` |
| [Plugins](plugins.md) | étapes, sources de trafic, détecteurs de signaux, rendus |
| [Méthodologie](methodologie.md) | le calcul de chaque chiffre, les plages, les sources, les limites |
| [Sous-ensemble Arazzo](arazzo.md) | ce que le générateur écrit et ce que le runner joue |
| [Guide CI](ci.md) | GitHub Actions, Azure DevOps et GitLab |
| [Saison 1](saison-1.md) | l'étape endpoints et l'analyseur de la saison 1 |
| [Dépannage](depannage.md) | problèmes courants et leur correction |
| [Protection des données](donnees.md) | ce qui est gardé, haché, masqué et supprimé |

## Ce que l'outil ne fait pas

* Pas de score composite : le verdict du parcours est un budget (appels, octets, latence, borne haute du CO2e en option, signaux interdits, régressions).
* Pas de trafic de production : il tourne en local ou en CI, en boucle locale, avec des données synthétiques.
* Pas de backend de tracing : les traces sont des fichiers écrits par un Collector OpenTelemetry local.
* Aucune modification du code du service observé : des URL de base et un flag JVM.

## Attribution

Les signaux de flux sont rattachés aux règles de la grille APIGreenScore quand elles existent ; les titres sont cités sans modification. The "API Green Score Repository (AGSR)" is published by the API Thinking Collective (https://github.com/API-Green-Score/APIGreenScore). Un signal sans règle officielle est étiqueté « analyzer extension ».
