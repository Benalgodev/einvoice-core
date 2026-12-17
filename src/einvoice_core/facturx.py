"""Extraction du XML CII embarqué dans un PDF Factur-X / ZUGFeRD (PDF/A-3).

Nécessite l'extra ``facturx`` (pypdf) : ``pip install "einvoice-core[facturx]"``.
"""
from __future__ import annotations

import io
import xml.etree.ElementTree as ET
from pathlib import Path

from .cii import NS, read_cii
from .model import Invoice

# Noms réservés, par priorité : Factur-X 1.x / ZUGFeRD 2.1+, XRechnung, ZUGFeRD 2.0.
XML_NAMES = ("factur-x.xml", "xrechnung.xml", "zugferd-invoice.xml")
# Profils sans lignes de facture (BG-25) : les totaux ne peuvent pas être recalculés.
_NO_LINES = {"minimum": "MINIMUM", "basicwl": "BASIC WL"}


def extract_facturx(source: str | Path | bytes) -> bytes:
    """Retourne le XML de facture attaché au PDF ; ValueError s'il n'y en a pas."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as exc:
        raise ImportError('pypdf est requis : pip install "einvoice-core[facturx]"') from exc
    try:
        reader = PdfReader(io.BytesIO(source) if isinstance(source, bytes) else str(source))
        attachments = {name.lower(): files for name, files in reader.attachments.items()}
    except PyPdfError as exc:
        raise ValueError(f"PDF illisible : {exc}") from exc
    for name in XML_NAMES:
        if files := attachments.get(name):
            return files[0]
    found = ", ".join(sorted(attachments)) or "aucune pièce jointe"
    raise ValueError(f"pas de XML Factur-X dans ce PDF ({found})")


def facturx_profile(xml: bytes) -> str:
    """BT-24 : identifiant de profil déclaré (``urn:cen.eu:en16931:2017``, ``…:minimum``)."""
    node = ET.fromstring(xml).find(
        "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", NS)
    return (node.text or "").strip() if node is not None else ""


def read_facturx(source: str | Path | bytes) -> Invoice:
    """Lit un PDF Factur-X ; refuse les profils sans lignes (MINIMUM, BASIC WL)."""
    xml = extract_facturx(source)
    label = _NO_LINES.get(facturx_profile(xml).rpartition(":")[2].lower())
    if label:
        raise ValueError(f"profil {label} : pas de lignes de facture, totaux non vérifiables")
    return read_cii(xml)
