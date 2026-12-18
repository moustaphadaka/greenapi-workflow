# Plugins

[English version](../international/greenapi/plugins.md) · [Sommaire](README.md)

Un plugin est un module Python qui déclare la version de l'API de plugins pour laquelle il est écrit et enregistre des objets dans le registre de `greenapi`. Les plugins exécutent du code : relisez-les comme du code.

```python
# mes_signaux.py
PLUGIN_API = 1


class ChattyRetryDetector:
    name = "chatty_retry"

    def detect(self, data):
        findings = []
        for run in data.runs():
            ...  # compter, jamais copier de valeur
        return findings


def register(registry):
    registry.register("signal_detector", "chatty_retry", ChattyRetryDetector())
```

On le charge depuis `greenapi.yaml` (le module doit être importable, par exemple à côté de la configuration ou installé) :

```yaml
plugins:
  - mes_signaux
```

ou par le point d'entrée d'un paquet, dans le groupe `greenapi.plugins`. `greenapi plugins list` affiche chaque plugin enregistré et son origine.

## Règles

* `PLUGIN_API` doit être égal à celui de l'outil (1 dans cette version) ; un plugin qui déclare une autre version est refusé avec un message clair, avant toute exécution.
* `register(registry)` appelle `registry.register(type, nom, plugin)` ; les noms sont uniques par type : un plugin ne peut pas remplacer en silence un élément intégré.
* Un plugin ne doit garder aucune valeur capturée : ses résultats ne contiennent que des comptes, des opérations, des chemins de champs et des noms de paramètres (voir [Protection des données](donnees.md)).

## Types

| Type | Interface | Utilisé par |
|---|---|---|
| `signal_detector` | `name` ; `detect(data) -> liste de constats` | l'étape `analyze`, après les détecteurs intégrés |
| `traffic_source` | `name` ; `run(context)` | l'étape `record`, choisie par `record.source` |
| `renderer` | `name` ; `render(context) -> Path ou None` | chaque run et `greenapi report` : peut écrire d'autres fichiers dans le dossier du run |
| `stage` | `name` ; `run(context) -> StageResult` | enregistré et listé ; l'ordre de `greenapi run` est fixe (`endpoints > record > mock > model > replay > analyze > simulate > gate`) : une étape sous un nouveau nom n'est pas exécutée par la ligne de commande dans cette version |
| `observer` | `name` ; `start(context)`, `stop()` | enregistré et listé ; réservé aux versions suivantes |

### Détecteurs de signaux

`detect` reçoit les runs assemblés du parcours (`data.runs()`, chacun avec ses appels et ses durées), les seuils de `analysis.signals` (`data.threshold(type, nom)`) et les contrats. Chaque constat est un dictionnaire :

```python
{
    "kind": "chatty_retry",
    "confidence": "medium",            # high, medium ou low
    "assessable": True,
    "evidence": {"operation": "GET /prices/{id}", "calls": 6},
    "savings": {"calls": 4, "bytes": 0, "ms": 120},
    "recommendation": {"action": "review", "parameters": {}, "priority": "medium", "summary": "..."},
}
```

Le cadre ajoute l'identifiant du signal et ses ancrages : un type hors de la liste intégrée n'a pas de règle officielle et reçoit l'étiquette « analyzer extension ». `analysis.disabled` désactive un type ; `analysis.min_confidence` fixe la confiance qui compte dans le `forbid` d'un budget.

### Rendus

`render(context)` reçoit le dossier du run (`context.run_dir`), le rapport (`context.report`), le manifeste du run (`context.manifest`), la langue (`context.lang`) et le nom du projet ; un rendu en échec est signalé sans faire échouer le run.
