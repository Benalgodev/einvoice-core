from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from einvoice_core import (
    AllowanceCharge,
    DeclaredTotals,
    Invoice,
    InvoiceLine,
    Party,
    VatCategory,
    check_totals,
    read_cii,
    read_ubl,
    write_cii,
    write_ubl,
)

FIX = Path(__file__).parent / "fixtures"
S, AE, E, O = (VatCategory(c) for c in ("S", "AE", "E", "O"))
FORMATS = [(write_ubl, read_ubl), (write_cii, read_cii)]
SELLER = Party("Atelier Fictif SAS", "FR00123456789", "123456789")
BUYER = Party("Client Exemple SARL", "BE0123456789", country="BE")


def complete() -> Invoice:
    return Invoice(
        "FA-2026-0100", date(2026, 12, 1), "380", "EUR", SELLER, BUYER,
        lines=[
            InvoiceLine("1", D("12.5"), D("19.9900"), S, D(20), "Conseil & paramétrage",
                        unit_code="HUR"),
            InvoiceLine("2", D(250), D("84.10"), S, D("5.5"), "Visserie", base_quantity=D(100),
                        line_allowances=D("10.25"), line_charges=D("3.00")),
            InvoiceLine("3", D(1), D(400), AE, D(0), "Sous-traitance"),
        ],
        allowances_charges=[AllowanceCharge(False, D("15.00"), S, D(20), "Remise fidélité"),
                            AllowanceCharge(True, D("8.00"), S, D(20), "Port")],
        exemption_reasons={AE: "Autoliquidation"},
        prepaid_amount=D("100.00"), rounding_amount=D("0.02"),
        due_date=date(2026, 12, 31), payment_terms="30 jours fin de mois")


@pytest.mark.parametrize("write, read", FORMATS)
@pytest.mark.parametrize("type_code", ["380", "381"])
def test_round_trip(write, read, type_code):
    inv = replace(complete(), type_code=type_code)
    back = read(write(inv))
    assert replace(back, declared=DeclaredTotals()) == inv
    assert back.declared.payable is not None and check_totals(back) == []


@pytest.mark.parametrize("write, read", FORMATS)
def test_wrong_declared_totals_are_not_copied(write, read):
    inv = replace(read_ubl(FIX / "facture_fictive.xml"), declared=DeclaredTotals(payable=D(1)))
    assert read(write(inv)).declared.payable == D("319.68")


def test_ubl_to_cii_conversion():
    inv = read_ubl(FIX / "facture_fictive.xml")
    assert read_cii(write_cii(inv)) == read_ubl(write_ubl(inv))


def test_credit_note_uses_its_own_root():
    xml = write_ubl(replace(complete(), type_code="381"))
    assert b"<CreditNote " in xml and b"CreditedQuantity" in xml and b"InvoicedQuantity" not in xml


@pytest.mark.parametrize("write", [write_ubl, write_cii])
def test_missing_exemption_reason_is_refused(write):
    with pytest.raises(ValueError, match="BT-120.*AE"):
        write(replace(complete(), exemption_reasons={}))


def test_ubl_rejects_wrong_root():
    with pytest.raises(ValueError, match="racine"):
        read_ubl(b"<Facture/>")
