import csv

import pytest

from scraper import validar_exportacion
from _ftr_runtime.worker import retain_chassis_metadata


def test_new_export_checks_company_and_result_count(tmp_path):
    csv_path = tmp_path / 'export.csv'
    csv_path.write_text('dominio;empresaNro;linea;anioModelo\nAB123CD;2003;95;2023\n',
                        encoding='utf-8-sig')
    assert validar_exportacion(csv_path, 2003, 1) == 1
    with pytest.raises(ValueError, match='distinto del total'):
        validar_exportacion(csv_path, 2003, 2)
    with pytest.raises(ValueError, match='empresa incorrecta'):
        validar_exportacion(csv_path, 2005, 1)
    with csv_path.open('a', encoding='utf-8') as stream:
        stream.write('AB123CD;2003;95;2023\n')
    with pytest.raises(ValueError, match='duplicado'):
        validar_exportacion(csv_path, 2003, 2)


def test_carries_only_known_chassis_of_the_same_vehicle(tmp_path):
    old = tmp_path / 'old.csv'
    new = tmp_path / 'new.csv'
    old.write_text('dominio,empresaNro,anioModelo,chasisMarca,chasisModelo,interno\n'
                   'AB123CD,2003,2023,Marca,Modelo,47\n'
                   'AC123CD,2003,2022,Otra,Otro,50\n', encoding='utf-8-sig')
    new.write_text('dominio,empresaNro,anioModelo,interno\n'
                   'AB123CD,2003,2023,52\n'
                   'AC123CD,2003,2024,101\n'
                   'AD123CD,2003,2025,102\n', encoding='utf-8-sig')
    retain_chassis_metadata(old, new)
    with new.open(encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    assert [(r['chasisMarca'], r['chasisModelo']) for r in rows] == [
        ('Marca', 'Modelo'), ('', ''), ('', '')
    ]
    assert [r['interno'] for r in rows] == ['52', '101', '102']
