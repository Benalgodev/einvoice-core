"""Contrôle d'une facture avec les règles officielles EN 16931 (Schematron compilé en XSLT).

Les XSLT publiés par la Commission européenne (licence EUPL) ne sont pas redistribués ici :
ils sont téléchargés au premier usage dans un cache local, à une version figée et avec
vérification de l'empreinte SHA-256. Nécessite l'extra ``schematron`` (SaxonC-HE).
"""
from __future__ import annotations

import hashlib
import os
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

RULES_VERSION = "1.3.17"
_URL = ("https://raw.githubusercontent.com/ConnectingEurope/eInvoicing-EN16931/"
        f"validation-{RULES_VERSION}/{{}}")
# syntaxe → (chemin dans le dépôt officiel, SHA-256)
_RULES = {
    "ubl": ("ubl/xslt/EN16931-UBL-validation.xslt",
            "60341f616c6e716dd43a1c5270d26bb2e532e4fe56b073162cca7477780993b6"),
    "cii": ("cii/xslt/EN16931-CII-validation.xslt",
            "0757f07909938b1b297b8356ab7b66406c89f1b342325385d6a2def998c817f0"),
}
_ROOTS = {"Invoice": "ubl", "CreditNote": "ubl", "CrossIndustryInvoice": "cii"}
_SVRL = "{http://purl.oclc.org/dsdl/svrl}"


@dataclass(frozen=True)
class Violation:
    """Règle non respectée : identifiant, gravité (``fatal`` ou ``warning``), message, XPath."""
    rule: str
    severity: str
    message: str
    location: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.severity} : {self.message}"


def cache_dir() -> Path:
    """Dossier des règles : ``EINVOICE_RULES_DIR`` ou ``~/.cache/einvoice-core``."""
    base = os.environ.get("EINVOICE_RULES_DIR")
    return (Path(base) if base else Path.home() / ".cache" / "einvoice-core") / RULES_VERSION


def _rules_file(syntax: str) -> Path:
    remote, expected = _RULES[syntax]
    path = cache_dir() / Path(remote).name
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
        return path
    with urllib.request.urlopen(_URL.format(remote), timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"empreinte inattendue pour {remote} : règles non utilisées")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def validate(source: str | Path | bytes) -> list[Violation]:
    """Applique les règles officielles à un XML UBL ou CII ; liste vide = conforme."""
    xml = source if isinstance(source, bytes) else Path(source).read_bytes()
    root = ET.fromstring(xml).tag.rpartition("}")[2]
    if root not in _ROOTS:
        raise ValueError(f"racine inattendue : {root} (attendu UBL ou CII)")
    try:
        from saxonche import PySaxonProcessor
    except ImportError as exc:
        raise ImportError('SaxonC est requis : pip install "einvoice-core[schematron]"') from exc
    stylesheet = _rules_file(_ROOTS[root])
    with PySaxonProcessor(license=False) as saxon:
        executable = saxon.new_xslt30_processor().compile_stylesheet(
            stylesheet_file=str(stylesheet))
        # Réencodage via ElementTree : Saxon reçoit du texte, quel que soit l'encodage d'origine.
        node = saxon.parse_xml(xml_text=ET.tostring(ET.fromstring(xml), encoding="unicode"))
        report = executable.transform_to_string(xdm_node=node)
    return [
        Violation(a.get("id", ""), a.get("flag", "fatal"),
                  " ".join("".join(a.itertext()).split()), a.get("location", ""))
        for a in ET.fromstring(report.encode("utf-8")).iter(f"{_SVRL}failed-assert")
    ]
