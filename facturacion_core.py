# -*- coding: utf-8 -*-
"""
Core de facturación desde Google Calendar.

Cambios relevantes:
- Se obtiene la paleta real de colores con service.colors().get() (colorHex por evento).
- Si el evento NO tiene color propio, se usa el color por defecto del calendario (la “tarjeta” de la izquierda en Google Calendar).
- Detección de duplicados por NÚMERO-AÑO a nivel de carpeta 'out' (independiente del paciente).
  Si ya existe cualquier archivo que empiece por "N-AÑO " se considera duplicado.
"""

import os, re, unicodedata
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple, Optional
from collections import Counter

import pandas as pd
from dateutil import tz
from dateutil.relativedelta import relativedelta

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from openpyxl import Workbook, load_workbook

# ---------------------------
# Configuración
# ---------------------------
SCOPES = ['https://www.googleapis.com/auth/calendar.readonly']
TZ_NAME = 'Europe/Madrid'


def _strip_accents(s: str) -> str:
    if not s:
        return ''
    s = str(s)
    nfkd = unicodedata.normalize('NFKD', s)
    return ''.join(c for c in nfkd if not unicodedata.combining(c))


def _normalize_name_for_match(s: str) -> str:
    if not s:
        return ''
    s = _strip_accents(s).upper()
    s = re.sub(r'[^A-Z0-9]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _load_patients(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        raise FileNotFoundError(f"No se encontró el fichero de pacientes: {path}")
    df = pd.read_excel(path)
    if 'NOMBRE' not in df.columns:
        raise ValueError("El Excel de pacientes debe tener la columna 'NOMBRE'")
    if 'DNI' not in df.columns:
        df['DNI'] = ''
    if 'ESTADO' not in df.columns:
        df['ESTADO'] = ''
    return df


def _build_patient_index(df: pd.DataFrame) -> Dict[str, dict]:
    """
    Devuelve {nombre_normalizado -> fila_paciente (dict)}
    """
    idx = {}
    for _, row in df.iterrows():
        name = str(row.get('NOMBRE') or '').strip()
        if not name:
            continue
        key = _normalize_name_for_match(name)
        idx[key] = row.to_dict()
    return idx


def _match_event_to_patient(pindex: Dict[str, dict], event_title: str) -> Optional[dict]:
    """
    Intenta encontrar un paciente a partir del título del evento.
    - Normaliza el título
    - Intenta match directo por nombre completo
    - Si no hay match directo, intenta por palabras significativas (>=3 chars)
    """
    if not event_title:
        return None
    norm = _normalize_name_for_match(event_title)
    if not norm:
        return None

    # Match directo
    if norm in pindex:
        return pindex[norm]

    # Match aproximado por tokens
    tokens = [t for t in norm.split() if len(t) >= 3]
    if not tokens:
        return None

    scores = Counter()
    for key in pindex.keys():
        for t in tokens:
            if t in key:
                scores[key] += 1

    if not scores:
        return None
    best_key, best_score = scores.most_common(1)[0]
    if best_score == 0:
        return None

    # Se podría poner un umbral mínimo si hace falta
    return pindex.get(best_key)


# ---------------------------
# Autenticación Google Calendar
# ---------------------------
def _load_credentials() -> Credentials:
    token_path = 'token.json'
    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    return creds


def _auth_calendar_service():
    creds = _load_credentials()
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            from google.auth.transport.requests import Request
            creds.refresh(Request())
        else:
            if not os.path.exists('credentials.json'):
                raise FileNotFoundError(
                    "No se encontró credentials.json para la API de Google Calendar."
                )
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
            with open('token.json', 'w', encoding='utf-8') as f:
                f.write(creds.to_json())
    return build('calendar', 'v3', credentials=creds)


def _rfc3339(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz.gettz(TZ_NAME))
    return dt.astimezone(timezone.utc).isoformat()


def _month_range(year: int, month: int) -> Tuple[str, str, datetime]:
    start_local = datetime(year, month, 1, 0, 0, 0, tzinfo=tz.gettz(TZ_NAME))
    end_local = (start_local + relativedelta(months=1)) - timedelta(seconds=1)
    return _rfc3339(start_local), _rfc3339(end_local), start_local


def _fetch_events(calendar_id: str, time_min: str, time_max: str) -> List[dict]:
    service = _auth_calendar_service()
    events: List[dict] = []
    page_token = None
    while True:
        resp = service.events().list(
            calendarId=calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy='startTime',
            pageToken=page_token
        ).execute()
        events.extend(resp.get('items', []))
        page_token = resp.get('nextPageToken')
        if not page_token:
            break
    return events


# ---------------------------
# Colores (eventos + calendarios)
# ---------------------------
_palette_cache = None
_calendar_palette = None


def _event_color_palette() -> Dict[str, str]:
    """
    Devuelve {colorId -> HEX_background} usando la paleta real del usuario
    para COLORES DE EVENTO.
    """
    global _palette_cache, _calendar_palette
    if _palette_cache is not None:
        return _palette_cache

    service = _auth_calendar_service()
    data = service.colors().get().execute()

    event_colors = data.get('event', {}) or {}
    calendar_colors = data.get('calendar', {}) or {}

    # Paleta de colores de EVENTO
    _palette_cache = {
        cid: info.get('background')
        for cid, info in event_colors.items()
        if info.get('background')
    }

    # Paleta de colores de CALENDARIO (para las "tarjetas")
    _calendar_palette = {
        cid: info.get('background')
        for cid, info in calendar_colors.items()
        if info.get('background')
    }

    return _palette_cache


def _calendar_color_palette() -> Dict[str, str]:
    """
    Devuelve {colorId -> HEX_background} para COLORES DE CALENDARIO.
    """
    global _calendar_palette
    if _calendar_palette is None:
        # Se inicializa junto a la paleta de eventos
        _event_color_palette()
    return _calendar_palette or {}


def _calendar_default_bg(calendar_id: str) -> Optional[str]:
    """
    Devuelve el color de fondo por defecto del calendario (la tarjeta en Google Calendar).
    Si el evento no tiene colorId propio, usaremos este como fallback.
    """
    service = _auth_calendar_service()
    cal = service.calendarList().get(calendarId=calendar_id).execute()

    # Google suele exponer directamente el color de fondo
    bg = cal.get('backgroundColor')
    if bg:
        return bg

    # O bien un colorId que hay que mapear con la paleta de calendarios
    color_id = (cal.get('colorId') or '').strip()
    if not color_id:
        return None

    cal_palette = _calendar_color_palette()
    return cal_palette.get(color_id)


def _to_local_dt(s: str) -> Optional[datetime]:
    if not s:
        return None
    dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz.gettz(TZ_NAME))


# ---------------------------
# Helpers de parsing
# ---------------------------
def _parse_description(desc: str) -> Tuple[Optional[float], Optional[str]]:
    """
    Intenta extraer PRECIO y MÉTODO de pago de la descripción.

    Reglas:
    - Busca líneas con "Precio", "Importe" o "€".
    - Método: busca palabras tipo: BIZUM, EFECTIVO, TARJETA, TRANSFERENCIA, etc.
    """
    if not desc:
        return None, None

    lines = [l.strip() for l in desc.splitlines() if l.strip()]
    price = None
    method = None

    method_keywords = ['BIZUM', 'EFECTIVO', 'TARJETA', 'TRANSFERENCIA', 'METÁLICO', 'CASH', 'TPV']

    for ln in lines:
        ln_up = ln.upper()

        # Método
        for mk in method_keywords:
            if mk in ln_up:
                method = mk.capitalize()
                break

        # Precio
        if any(k in ln_up for k in ['PRECIO', 'IMPORTE', '€']):
            # Intentamos extraer el primer número con coma o punto
            ln_clean = ln.replace('€', '').replace('EUR', '').replace('eur', '')
            m = re.search(r'(\d+[.,]\d+|\d+)', ln_clean)
            if m:
                num_str = m.group(1).replace(',', '.')
                try:
                    price = float(num_str)
                except ValueError:
                    pass

    return price, method


# ---------------------------
# Funciones de exportación / facturación
# ---------------------------
def get_patient_names(patients_path: str = 'pacientes.xlsx') -> List[str]:
    """
    Para el GUI: devuelve lista de nombres de pacientes.
    """
    df = _load_patients(patients_path)
    nombres = df['NOMBRE'].fillna('').astype(str).str.strip().tolist()
    return sorted({n for n in nombres if n})


def month_events_for_gui_multi(*, months: List[int], year: int, calendar_id: str = 'primary',
                               patients_path: str = 'pacientes.xlsx') -> List[dict]:
    patients = _load_patients(patients_path)
    pindex = _build_patient_index(patients)
    palette = _event_color_palette()  # {colorId -> #HEX}
    default_bg = _calendar_default_bg(calendar_id)  # color de la tarjeta del calendar

    rows: List[dict] = []
    for m in sorted(set(months)):
        time_min, time_max, _ = _month_range(year, m)
        events = _fetch_events(calendar_id, time_min, time_max)
        for e in events:
            title_raw = e.get('summary') or ''
            pat = _match_event_to_patient(pindex, title_raw)
            if not pat:
                continue
            pname = str(pat.get('NOMBRE') or '').strip()
            dni = str(pat.get('DNI') or '').strip()
            estado = str(pat.get('ESTADO') or '').strip()

            desc = e.get('description') or ''
            price, method = _parse_description(desc)

            color_id = (e.get('colorId') or '').strip()
            # Si el evento tiene color propio, lo usamos; si no, el color de la tarjeta del calendar
            color_hex = palette.get(color_id) or default_bg

            start_s = e.get('start', {}).get('dateTime') or e.get('start', {}).get('date')
            start_dt = None
            if start_s:
                if 'T' in start_s:
                    start_dt = _to_local_dt(start_s)
                else:
                    start_dt = datetime.fromisoformat(start_s).replace(
                        tzinfo=tz.gettz(TZ_NAME)
                    )

            rows.append({
                'nombre': pname,
                'dni': dni,
                'estado': estado,
                'fecha': start_dt,
                'price': price,
                'method': method,
                'colorHex': color_hex,
                'eventId': e.get('id'),
                'calendarId': calendar_id,
                'rawTitle': title_raw,
            })

    # Orden por fecha
    rows.sort(key=lambda r: r['fecha'] or datetime(1900, 1, 1))
    return rows


# ---------------------------
# Escritura de facturas en Excel
# ---------------------------
def _load_invoice_template(path: str) -> Workbook:
    if not os.path.exists(path):
        raise FileNotFoundError(f"No se encontró la plantilla de factura: {path}")
    return load_workbook(path)


def _load_invoice_config(wb: Workbook) -> dict:
    """
    Lee una hoja 'Config' opcional con celdas:
    - hoja: nombre de la hoja de factura (por defecto, activa)
    - celda_nombre, celda_dni, celda_fecha, celda_importe, celda_metodo, etc.
    """
    cfg = {
        'hoja': None,
        'celda_nombre': 'B10',
        'celda_dni': 'B11',
        'celda_fecha': 'B12',
        'celda_importe': 'F20',
        'celda_metodo': 'F21',
        'celda_numero': 'D4',
        'celda_texto_fecha_larga': None,
    }
    cfg_sheet_name = next((s for s in wb.sheetnames if s.lower() == 'config'), None)
    if cfg_sheet_name:
        ws = wb[cfg_sheet_name]
        for row in ws.iter_rows(min_row=1, max_col=2, values_only=True):
            k = (str(row[0]).strip() if row and row[0] is not None else '')
            v = (str(row[1]).strip() if row and row[1] is not None else '')
            if not k:
                continue
            kl = k.lower()
            if kl == 'hoja' and v:
                cfg['hoja'] = v
            elif k in cfg and v:
                cfg[k] = v
    return cfg


def _load_or_create_wb(base_path: str, sheet_name: str):
    if base_path and os.path.exists(base_path):
        wb = load_workbook(base_path)
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
    else:
        wb = Workbook()
        ws = wb.active
    if ws.title != sheet_name:
        ws.title = sheet_name
    return wb, ws


def _write_cell(ws, addr: str, value):
    ws[addr] = value


def _write_text(ws, addr: str, value: str):
    c = ws[addr]
    c.number_format = '@'  # TEXTO
    c.value = "" if value is None else str(value)


def _fecha_gijon_texto(dt):
    meses = ["Enero", "Febrero", "Marzo",
             "Abril", "Mayo", "Junio",
             "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
    return f"Gijón a {dt.day} de {meses[dt.month - 1]} de {dt.year}"


# ---------------------------
# Generación de facturas
# ---------------------------
def _find_existing_invoice_numbers(outdir: str, year: int) -> List[int]:
    """
    Busca en 'outdir' ficheros cuyo nombre empiece por 'N-Y ' (N número de factura, Y año)
    y devuelve la lista de N encontrados.
    """
    if not os.path.isdir(outdir):
        return []
    nums = []
    pattern = re.compile(r'^(\d+)-{} '.format(year))
    for name in os.listdir(outdir):
        m = pattern.match(name)
        if m:
            try:
                nums.append(int(m.group(1)))
            except ValueError:
                pass
    return sorted(set(nums))


def _next_invoice_number(start: int, used: List[int]) -> int:
    """
    Dado un número de inicio y una lista de usados, devuelve el siguiente número libre
    (>= start).
    """
    n = start
    used_set = set(used)
    while n in used_set:
        n += 1
    return n


def generate_invoices_from_selection(
    *,
    nstart: int,
    month: int,
    year: int,
    selected_rows: List[dict],
    patients_path: str = 'pacientes.xlsx',
    template_path: str = 'plantilla.xlsx',
    outdir: str = 'out',
    dry_run: bool = True,
    duplicate_mode: str = 'error'  # 'error', 'skip', 'copy'
) -> dict:
    """
    Genera facturas a partir de las filas seleccionadas (las que viene del GUI).

    - nstart: número de factura inicial.
    - month, year: mes/año de referencia (para nombre de fichero).
    - selected_rows: lista de dicts con: nombre, dni, fecha, price, method, ...
    - template_path: plantilla de Excel.
    - outdir: carpeta de salida.
    - dry_run: si True, solo detecta duplicados y calcula cuántas haría.
    - duplicate_mode:
        - 'error': si hay cualquier duplicado, aborta.
        - 'skip': salta facturas con número ya usado.
        - 'copy': crea copias con sufijo '_X'.
    """
    if not selected_rows:
        return {'facturas_generadas': 0, 'duplicates': []}

    if not os.path.exists(template_path):
        raise FileNotFoundError(f"No se encontró la plantilla: {template_path}")

    if not os.path.isdir(outdir):
        os.makedirs(outdir, exist_ok=True)

    # Cargamos la plantilla y la config
    tpl_wb = _load_invoice_template(template_path)
    cfg = _load_invoice_config(tpl_wb)
    sheet_name = cfg.get('hoja') or tpl_wb.sheetnames[0]

    # Buscamos facturas existentes N-Y
    existing_nums = _find_existing_invoice_numbers(outdir, year)

    duplicates = []
    generated = 0
    current_number = _next_invoice_number(nstart, existing_nums)

    for row in selected_rows:
        nombre = row.get('nombre', '')
        dni = row.get('dni', '')
        fecha = row.get('fecha') or datetime(year, month, 1)
        price = row.get('price', 0.0)
        method = row.get('method', '')

        # Si el número actual ya existe, es un duplicado
        if current_number in existing_nums:
            duplicates.append({
                'numero': current_number,
                'archivo': None  # Se completará si hace falta
            })
            if duplicate_mode == 'error':
                # En dry_run: devolvemos los duplicados detectados
                if dry_run:
                    return {'facturas_generadas': 0, 'duplicates': duplicates}
                else:
                    raise RuntimeError(
                        f"Ya existe una factura con número {current_number}-{year}."
                    )
            elif duplicate_mode == 'skip':
                # Saltamos este número y buscamos el siguiente
                current_number = _next_invoice_number(current_number + 1, existing_nums)
                continue
            elif duplicate_mode == 'copy':
                # Seguiremos, pero el fichero tendrá sufijo
                pass

        if dry_run:
            # En dry_run solo evaluamos duplicados / números
            existing_nums.append(current_number)
            existing_nums = sorted(set(existing_nums))
            current_number = _next_invoice_number(current_number + 1, existing_nums)
            continue

        # Clonamos la plantilla en memoria
        wb = load_workbook(template_path)
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active

        # Escribimos campos
        num_factura = current_number
        num_texto = f"{num_factura}-{year}"

        _write_text(ws, cfg['celda_nombre'], nombre)
        _write_text(ws, cfg['celda_dni'], dni)
        _write_cell(ws, cfg['celda_numero'], num_texto)
        _write_cell(ws, cfg['celda_importe'], float(price) if price is not None else 0.0)
        if cfg.get('celda_metodo'):
            _write_text(ws, cfg['celda_metodo'], method or '')

        if cfg.get('celda_fecha'):
            ws[cfg['celda_fecha']] = fecha.replace(tzinfo=None)

        if cfg.get('celda_texto_fecha_larga'):
            ws[cfg['celda_texto_fecha_larga']] = _fecha_gijon_texto(fecha)

        # Determinamos nombre de fichero
        base_name = f"{num_factura}-{year} {nombre}".strip()
        safe_name = "".join(c for c in base_name if c not in r'\/:*?"<>|')
        out_path = os.path.join(outdir, safe_name + '.xlsx')

        # Si hay duplicado y modo 'copy', buscamos un sufijo
        if os.path.exists(out_path):
            if duplicate_mode == 'copy':
                i = 2
                while True:
                    alt_path = os.path.join(outdir, f"{safe_name}_{i}.xlsx")
                    if not os.path.exists(alt_path):
                        out_path = alt_path
                        break
                    i += 1
            elif duplicate_mode == 'skip':
                # Saltamos esta factura
                existing_nums.append(current_number)
                existing_nums = sorted(set(existing_nums))
                current_number = _next_invoice_number(current_number + 1, existing_nums)
                continue
            else:  # 'error'
                raise RuntimeError(f"Ya existe un fichero de factura: {out_path}")

        wb.save(out_path)
        generated += 1

        # Marcamos el número como utilizado
        existing_nums.append(current_number)
        existing_nums = sorted(set(existing_nums))
        current_number = _next_invoice_number(current_number + 1, existing_nums)

    return {
        'facturas_generadas': generated,
        'duplicates': duplicates,
    }


if __name__ == '__main__':
    # Pequeño test manual (ajusta meses / año / calendar_id según necesites)
    meses = [1]
    año = 2025
    rows = month_events_for_gui_multi(months=meses, year=año, calendar_id='primary', patients_path='pacientes.xlsx')
    print(f"Citas encontradas: {len(rows)}")
    for r in rows[:5]:
        print(r['fecha'], r['nombre'], r['price'], r['method'], r['colorHex'])
