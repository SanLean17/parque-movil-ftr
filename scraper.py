"""Download CNRT's public vehicle CSV by company, without publishing anything."""

import csv
import os
from pathlib import Path
import re


from configuracion_lineas import EMPRESAS_CNRT

URL_CNRT = "https://consultapme.cnrt.gob.ar/i/vehiculos_habilitados"
CARPETA_SALIDA = Path("cnrt")
TIMEOUT = 30_000
RESULTADOS = re.compile(r"^Resultados\s+[\d.,\s]+\s+registros?$", re.IGNORECASE)


def validar_exportacion(archivo, empresa, total):
    """Reject truncated exports, malformed rows and results for another company."""
    with archivo.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";", strict=True)
        fields = ("dominio", "empresaNro", "linea", "anioModelo")
        if not reader.fieldnames or not set(fields) <= set(reader.fieldnames):
            raise ValueError("CSV CNRT sin columnas requeridas.")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV CNRT con encabezados duplicados.")
        dominios = set()
        cantidad = 0
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("CSV CNRT con una fila incompleta.")
            dominio = row["dominio"].strip().upper()
            if row["empresaNro"].strip() != str(empresa) or not dominio or dominio in dominios:
                raise ValueError("CSV CNRT con empresa incorrecta o dominio vacío o duplicado.")
            dominios.add(dominio)
            cantidad += 1
        if not cantidad or cantidad != total:
            raise ValueError("CSV CNRT vacío o distinto del total de la consulta.")
    return cantidad


def descargar_empresa(page, codigo_empresa):
    return _descargar_empresa(page, codigo_empresa, lambda estado: print(
        f"FTR_CNRT_ETAPA {codigo_empresa} {estado}", flush=True))


def _descargar_empresa(page, codigo_empresa, informar):
    informar("navegacion")
    response = page.goto(URL_CNRT, wait_until="domcontentloaded", timeout=35_000)
    if response is None:
        raise RuntimeError("FTR_CNRT_NO_RESPONSE")
    if response.status >= 400:
        raise RuntimeError(f"FTR_CNRT_HTTP_{response.status}")

    informar("formulario")
    tipo = page.get_by_role("combobox", name="Tipo de transporte", exact=True)
    tipo.wait_for(state="visible", timeout=TIMEOUT)
    if "Pasajeros nacionales" not in tipo.inner_text(timeout=TIMEOUT):
        tipo.click(timeout=TIMEOUT)
        page.get_by_role("option", name="Pasajeros nacionales", exact=True).click(timeout=TIMEOUT)

    page.get_by_role("textbox", name="N° de empresa", exact=True).fill(str(codigo_empresa), timeout=TIMEOUT)
    page.get_by_role("button", name="Consultar", exact=True).click(timeout=TIMEOUT)
    informar("resultados")
    encabezado = page.get_by_role("heading", name=RESULTADOS)
    encabezado.wait_for(state="visible", timeout=TIMEOUT)
    escrito = encabezado.inner_text(timeout=TIMEOUT).strip()
    total = int(re.sub(r"[^0-9]", "", escrito))

    CARPETA_SALIDA.mkdir(parents=True, exist_ok=True)
    destino = CARPETA_SALIDA / f"empresa_{codigo_empresa}.csv"
    informar("exportacion")
    incompleto = destino.with_suffix(".part")
    try:
        with page.expect_download(timeout=TIMEOUT) as evento:
            page.get_by_role("button", name="Exportar CSV", exact=True).click(timeout=TIMEOUT)
        evento.value.save_as(str(incompleto))
        informar("validacion_csv")
        cantidad = validar_exportacion(incompleto, codigo_empresa, total)
        incompleto.replace(destino)
    finally:
        incompleto.unlink(missing_ok=True)
    print(f"CNRT empresa {codigo_empresa}: {cantidad} vehículos verificados.", flush=True)


def main():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        options = {"headless": True}
        # Local smoke tests can use an installed Chromium; CI uses Playwright's.
        if executable := os.environ.get("FTR_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = executable
        browser = playwright.chromium.launch(**options)
        try:
            page = browser.new_context(accept_downloads=True, locale="es-AR").new_page()
            for empresa in EMPRESAS_CNRT:
                descargar_empresa(page, empresa)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
