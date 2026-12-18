# Sous-ensemble Arazzo

[English version](../international/greenapi/arazzo.md) · [Sommaire](README.md)

Un parcours est un workflow [Arazzo](https://spec.openapis.org/arazzo/latest). `greenapi` le génère à partir du trafic enregistré (étape `model`) ou charge le vôtre (`journeys[].arazzo`), puis le joue avec son runner intégré (étapes `replay` et `simulate`). Cette page liste ce que les deux acceptent ; tout le reste échoue avec le code 5 en nommant la construction.

## Versions

* Lues : Arazzo 1.0.x, et 1.1.0 pour les ajouts d'étape `dependsOn` et `timeout` (millisecondes).
* Écrite : les workflows générés déclarent `arazzo: 1.0.1`.

## Accepté

* `sourceDescriptions` de type `openapi` (un chemin relatif au workflow, ou une URL d'un hôte autorisé).
* Des étapes par `operationId` ou `operationPath`, ou par `workflowId` du même document.
* `parameters` (path, query, header, cookie), `requestBody` avec payload et remplacements, `components` (paramètres, actions de succès et d'échec) et les `$components.parameters.<nom>` réutilisables.
* `successCriteria` de type `simple` et `regex` ; des conditions avec littéraux, `== != < <= > >=`, `&& || !`, parenthèses, `[index]` et `.propriété`.
* Les actions `onSuccess` et `onFailure` `end`, `goto` et `retry` (`retryAfter`, `retryLimit`) ; une étape d'écriture n'est jamais rejouée.
* Les `outputs` des étapes et des workflows ; `dependsOn` de workflow ; `dependsOn` et `timeout` d'étape (1.1).
* Les expressions d'exécution : `$url`, `$method`, `$statusCode`, `$request.header|query|path.<nom>`, `$request.body#/pointeur`, `$response.header.<nom>`, `$response.body#/pointeur`, `$inputs.<nom>`, `$outputs.<nom>`, `$steps.<id>.outputs.<nom>`, `$workflows.<id>.inputs|outputs.<nom>`, `$components.parameters.<nom>`, chacune éventuellement suivie d'un pointeur JSON, et intégrées dans une chaîne sous la forme `{$inputs.id}`.

## Refusé

* Les `sourceDescriptions` de type `arazzo` ou AsyncAPI, et les étapes qui appellent les workflows d'un autre document.
* Les critères JSONPath et XPath.
* Toute autre construction d'expression ou de condition.

## Comportement du runner

* Chaque run de parcours reçoit son propre identifiant de trace W3C ; chaque tentative d'étape envoie un `traceparent` avec son propre identifiant de span, ainsi que `x-greenapi-journey`, `x-greenapi-step`, `x-greenapi-run` et les mêmes clés en `baggage`, que l'agent OpenTelemetry propage aux appels des dépendances.
* Chaque tentative est gardée avec sa durée et son résultat ; aucune valeur capturée n'est stockée.
* Les appels ne vont qu'aux hôtes de `safety.allow_hosts` ; les écritures demandent `safety.allow_writes`, sauf vers le Microcks propre au run.

## Extensions greenapi

| Extension | Où | Sens |
|---|---|---|
| `x-greenapi-repeat` | étape | répétitions consécutives (polling) réunies en une étape : `count`, champs `varying` et `interval_ms` ; le runner répète l'appel `count` fois sauf si les critères de succès l'arrêtent |
| `x-greenapi-stream` | étape | `true` ou `{timeout: ms}` : l'étape lit une réponse `text/event-stream` et réussit au premier événement qui satisfait ses critères de succès ; c'est ainsi qu'un événement remplace le polling dans le plan simulé |
| `x-greenapi` | document | détails de génération : les réglages du lignage et chaque lien inféré avec sa confiance |
| `x-greenapi-confidence`, `x-greenapi-candidate` | paramètre généré | la confiance d'un lien inféré, ou un lien candidat laissé en entrée parce que sa confiance est sous `analysis.min_link_confidence` |
| `x-greenapi-secret` | schéma d'entrée | une entrée masquée à l'enregistrement (en-tête ou champ secret) : aucune valeur n'est écrite dans le fichier d'entrées, à fournir au rejeu |

## Workflows générés

Le générateur transforme les appels externes d'un parcours enregistré en étapes. Une valeur de requête égale à une valeur renvoyée plus tôt devient `$steps.<id>.outputs.<nom>` avec une étiquette de confiance, comparée par empreintes à clé ; les valeurs courtes (`analysis.min_value_length`) ou courantes ne sont jamais reliées. Les autres valeurs deviennent des entrées du workflow ; leurs valeurs synthétiques vont dans un fichier d'entrées séparé : le workflow ne contient que des pointeurs JSON, des noms de paramètres et des expressions d'exécution. Les `sourceDescriptions` du workflow pointent vers la copie du contrat propre au dossier du run (`../contracts/`) : un dossier de run peut être déplacé ou archivé d'un bloc.

La démo garde son workflow généré comme fichier de référence relu : `samples/journey-demo/golden/getQuote.arazzo.yaml`.
