"""Write contracts/documents.openapi.yaml with its ~200 KB synthetic example.

The example is deterministic (fixed seed), so the committed file never
changes unless this script changes. Run from anywhere:

    python samples/journey-demo/tools/build_documents_contract.py
"""

from __future__ import annotations

import hashlib
import random
from pathlib import Path

import yaml

WORDS = (
    "contrat garantie assure sinistre declaration franchise prime echeance avenant bonus malus "
    "vehicule habitation sante adherent beneficiaire justificatif expertise indemnisation plafond "
    "resiliation souscription cotisation conditions particulieres generales attestation dossier "
    "piece releve quittance mandat prelevement option exclusion territoire valeur estimation"
).split()
TYPES = ("ATTESTATION", "RELEVE", "QUITTANCE", "AVENANT", "JUSTIFICATIF")
TARGET = Path(__file__).resolve().parents[1] / "contracts" / "documents.openapi.yaml"


def sentence(rng: random.Random, words: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(words)).capitalize() + "."


def example() -> dict:
    rng = random.Random(2027)
    pieces = []
    for index in range(1, 189):
        pieces.append(
            {
                "id": f"PIECE-{index:04d}",
                "type": TYPES[index % len(TYPES)],
                "titre": f"Pièce justificative {index}",
                "dateDepot": f"2026-{1 + index % 12:02d}-{1 + index % 28:02d}",
                "taille": 1000 + index * 7,
                "empreinte": hashlib.sha256(f"piece-{index}".encode()).hexdigest(),
                "contenu": " ".join(sentence(rng, 12) for _ in range(7)),
            }
        )
    return {
        "dossierId": "DOS-4242",
        "titulaire": "C-1001",
        "statut": "ACTIF",
        "niveauRisque": "MODERE",
        "bonusMalus": 0.85,
        "dateOuverture": "2019-09-01",
        "conditionsGenerales": " ".join(sentence(rng, 14) for _ in range(40)),
        "historique": [
            {"date": f"20{19 + i}-01-15", "evenement": "RENOUVELLEMENT", "commentaire": sentence(rng, 10)} for i in range(7)
        ],
        "pieces": pieces,
    }


FIELDS = ("statut", "niveauRisque", "bonusMalus")


def contract() -> dict:
    full = example()
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "documents-api",
            "version": "1.0",
            "description": (
                "Documents du dossier client — dépendance de l'orchestrateur de devis (démo greenapi). "
                "Données synthétiques générées par tools/build_documents_contract.py ; la réponse pèse environ "
                "200 Ko alors que l'orchestrateur n'en lit que trois champs."
            ),
        },
        "servers": [{"url": "http://documents.demo.invalid"}],
        "paths": {
            "/documents/{dossierId}": {
                "get": {
                    "operationId": "getDossierDocuments",
                    "summary": "Documents d'un dossier",
                    "x-microcks-operation": {"delay": 40},
                    "parameters": [
                        {
                            "name": "dossierId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                            "examples": {"DOS-4242": {"value": "DOS-4242"}, "DOS-4242-fields": {"value": "DOS-4242"}},
                        },
                        {
                            "name": "fields",
                            "in": "query",
                            "required": False,
                            "description": "Champs à retourner, séparés par des virgules (DE08).",
                            "schema": {"type": "string"},
                            "examples": {"DOS-4242-fields": {"value": ",".join(FIELDS)}},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Dossier et pièces (ou les seuls champs demandés)",
                            "headers": {
                                "ETag": {"schema": {"type": "string"}, "examples": {
                                    "DOS-4242": {"value": '"dossier-DOS-4242-v12"'},
                                    "DOS-4242-fields": {"value": '"dossier-DOS-4242-v12-fields"'},
                                }},
                                "Cache-Control": {"schema": {"type": "string"}, "examples": {
                                    "DOS-4242": {"value": "max-age=120"},
                                    "DOS-4242-fields": {"value": "max-age=120"},
                                }},
                            },
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Dossier"},
                                    "examples": {
                                        "DOS-4242": {"value": full},
                                        "DOS-4242-fields": {"value": {name: full[name] for name in FIELDS}},
                                    },
                                }
                            },
                        },
                        "404": {"description": "Dossier inconnu"},
                    },
                }
            }
        },
        "components": {
            "schemas": {
                "Dossier": {
                    "type": "object",
                    "required": ["statut"],
                    "properties": {
                        "dossierId": {"type": "string"},
                        "titulaire": {"type": "string"},
                        "statut": {"type": "string"},
                        "niveauRisque": {"type": "string"},
                        "bonusMalus": {"type": "number"},
                        "dateOuverture": {"type": "string", "format": "date"},
                        "conditionsGenerales": {"type": "string"},
                        "historique": {"type": "array", "items": {"type": "object"}},
                        "pieces": {"type": "array", "items": {"type": "object"}},
                    },
                }
            }
        },
    }


def main() -> None:
    TARGET.write_text(
        "# Generated by tools/build_documents_contract.py: do not edit by hand.\n"
        + yaml.safe_dump(contract(), sort_keys=False, allow_unicode=True, width=4096),
        encoding="utf-8",
    )
    print(f"wrote {TARGET} ({TARGET.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
