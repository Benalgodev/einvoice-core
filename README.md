# einvoice-core

[![CI](https://github.com/Benalgodev/einvoice-core/actions/workflows/ci.yml/badge.svg)](https://github.com/Benalgodev/einvoice-core/actions)

Noyau Python pour la facturation électronique européenne : modèle sémantique **EN 16931**, chaîne de calcul des totaux, ventilation TVA, lecture et écriture **UBL 2.1** et **CII**, lecture **Factur-X**, contrôle par les **Schematron officiels**.

## Pourquoi

En intégration ERP → plateforme agréée, la majorité des rejets ne viennent pas du format mais du **calcul** : TVA arrondie ligne à ligne au lieu de par taux, remise document mal ventilée, catégorie `AE` envoyée avec un taux à 20 %. Cette bibliothèque applique les règles de la norme (BR-CO-10 à BR-CO-16, BR-*-08) pour recalculer une facture et repérer l'écart avant qu'il parte.

## Exemple

```python
from einvoice_core import read_ubl, compute_totals

t = compute_totals(read_ubl("facture.xml"))
print(t.tax_exclusive, t.tax_total, t.payable)
for b in t.breakdown:
    print(b.category.value, b.rate, b.taxable_amount, b.tax_amount)
```

Convertir un UBL en CII, totaux recalculés :

```python
from einvoice_core import read_ubl, write_cii

open("facture_cii.xml", "wb").write(write_cii(read_ubl("facture.xml")))
```

Contrôler les totaux d'un PDF Factur-X (extra `facturx`) :

```python
from einvoice_core import check_totals, read_facturx

for ecart in check_totals(read_facturx("facture.pdf")):
    print(ecart)
```

Appliquer les règles officielles EN 16931 (extra `schematron`) :

```python
from einvoice_core.schematron import validate

for violation in validate("facture.xml"):
    print(violation)      # [BR-CO-15] fatal : …
```

Les règles de la Commission européenne (licence EUPL) sont téléchargées au premier usage, à une version figée dont l'empreinte est vérifiée.

## Ce qui est couvert

- Modèle : BG-4/BG-7 (parties), BG-20/21 (remises et charges document), BG-25 (lignes), BG-22/23 (totaux et ventilation)
- Catégories TVA UNTDID 5305 : S, Z, E, AE, K, G, O
- Calcul TVA par couple (catégorie, taux), arrondi `ROUND_HALF_UP` au centime
- Factures et avoirs (`CreditNote` UBL, type 381), échéance et conditions de paiement

Factur-X : profils BASIC, EN 16931 et EXTENDED. MINIMUM et BASIC WL sont refusés, car sans lignes les totaux ne sont pas vérifiables.

Limite connue : les livraisons intracommunautaires (catégorie K) exigent une date et un pays de livraison (BR-IC-11, BR-IC-12), que le modèle ne porte pas encore.

Feuille de route : [ROADMAP.md](ROADMAP.md). Toutes les factures d'exemple sont fictives.

## Installation

```bash
pip install -e ".[dev]" && pytest
```
