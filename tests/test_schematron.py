import os
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from urllib.error import URLError

import pytest

from einvoice_core import Invoice, InvoiceLine, Party, VatCategory, schematron, write_cii, write_ubl

pytest.importorskip("saxonche")
WRITERS = [write_ubl, write_cii]
S, Z, E, AE, G, O, K = (VatCategory(c) for c in ("S", "Z", "E", "AE", "G", "O", "K"))


@pytest.fixture(scope="module", autouse=True)
def rules():
    """Hors ligne, les tests sont ignorés en local ; en CI, l'absence des règles est un échec."""
    try:
        for syntax in ("ubl", "cii"):
            schematron._rules_file(syntax)
    except URLError as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"règles officielles inaccessibles : {exc}")


def invoice(category=S, rate=D(20), **changes) -> Invoice:
    out = category is O       # hors champ : pas de n° de TVA (BR-O-02)
    inv = Invoice(
        "FA-2026-0200", date(2026, 12, 1), "380", "EUR",
        Party("Atelier Fictif SAS", None if out else "FR00123456789", "123456789"),
        Party("Client Exemple SARL", None if out else "BE0123456789", country="BE"),
        lines=[InvoiceLine("1", D(3), D("33.33"), category, rate, "Article")],
        due_date=date(2026, 12, 31))
    if category.requires_exemption_reason:
        inv.exemption_reasons = {category: "Motif fictif"}
    return replace(inv, **changes)


@pytest.mark.parametrize("write", WRITERS)
@pytest.mark.parametrize("category", [S, Z, E, AE, G, O])
def test_written_invoices_pass_official_rules(write, category):
    inv = invoice(category, D(20) if category is S else D(0))
    assert schematron.validate(write(inv)) == []


def test_credit_note_passes_official_rules():
    assert schematron.validate(write_ubl(invoice(type_code="381"))) == []


@pytest.mark.parametrize("write", WRITERS)
def test_wrong_total_is_reported(write):
    xml = write(invoice()).replace(b">119.99<", b">120.00<")
    found = {v.rule: v for v in schematron.validate(xml)}
    assert "BR-CO-15" in found
    assert found["BR-CO-15"].severity == "fatal" and found["BR-CO-15"].location


def test_intra_community_supply_needs_delivery_data():
    """Limite connue du modèle : ni date ni pays de livraison (BR-IC-11, BR-IC-12)."""
    assert {v.rule for v in schematron.validate(write_ubl(invoice(K, D(0))))} == {
        "BR-IC-11", "BR-IC-12"}


def test_tampered_rules_are_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("EINVOICE_RULES_DIR", str(tmp_path))
    monkeypatch.setitem(schematron._RULES, "ubl", (schematron._RULES["ubl"][0], "0" * 64))
    with pytest.raises(ValueError, match="empreinte"):
        schematron.validate(write_ubl(invoice()))
    assert not list(tmp_path.rglob("*.xslt"))


def test_unknown_root():
    with pytest.raises(ValueError, match="racine"):
        schematron.validate(b"<Facture/>")
