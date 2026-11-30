import base64
import json
import os
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import quote

import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"
DEFAULT_TIMEZONE = os.getenv("GOOGLE_CALENDAR_TIMEZONE", "America/Sao_Paulo")


def _carregar_service_account_info() -> Optional[dict]:
    raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            decoded = base64.b64decode(raw).decode("utf-8")
            return json.loads(decoded)
        except Exception:
            return None


def is_configured() -> bool:
    return bool(os.getenv("GOOGLE_CALENDAR_ID", "").strip() and _carregar_service_account_info())


def _get_headers() -> Optional[dict]:
    info = _carregar_service_account_info()
    if not info:
        return None
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    creds.refresh(Request())
    return {
        "Authorization": f"Bearer {creds.token}",
        "Content-Type": "application/json",
    }


def _montar_datas_evento(data_evento: str, horario: Optional[str]) -> tuple[dict, dict]:
    hora_texto = (horario or "19:00").strip()
    try:
        partes = hora_texto.split(":")
        hh = int(partes[0])
        mm = int(partes[1]) if len(partes) > 1 else 0
        inicio = datetime.strptime(f"{data_evento} {hh:02d}:{mm:02d}", "%Y-%m-%d %H:%M")
        fim = inicio + timedelta(hours=4)
        return (
            {"dateTime": inicio.strftime("%Y-%m-%dT%H:%M:00"), "timeZone": DEFAULT_TIMEZONE},
            {"dateTime": fim.strftime("%Y-%m-%dT%H:%M:00"), "timeZone": DEFAULT_TIMEZONE},
        )
    except Exception:
        return {"date": data_evento}, {"date": data_evento}


def _montar_descricao(ev: dict) -> str:
    linhas = [
        f"Cliente: {ev.get('cliente_nome') or '-'}",
        f"Telefone: {ev.get('cliente_telefone') or '-'}",
        f"Status: {ev.get('status') or 'Orçamento'}",
        f"Convidados: {ev.get('qtd_convidados') or 0} pax",
        f"Pacote: {ev.get('pacote') or ev.get('tipo_evento') or '-'}",
    ]
    for chave, rotulo in [
        ("paleta_cores", "Paleta de cores"),
        ("entradas", "Entradas"),
        ("principal", "Principal"),
        ("finger_food", "Finger Food"),
        ("bebidas", "Bebidas"),
        ("profissionais", "Profissionais"),
        ("cardapio_obs", "Observações"),
    ]:
        val = (ev.get(chave) or "").strip()
        if val:
            linhas.append(f"\n{rotulo}:\n{val}")
    return "\n".join(linhas)


def _montar_payload(ev: dict) -> dict:
    start, end = _montar_datas_evento(str(ev.get("data_evento")), ev.get("horario"))
    status = ev.get("status") or "Orçamento"
    cliente = ev.get("cliente_nome") or ""
    titulo = ev.get("titulo") or "Evento"
    summary = f"[{status}] {titulo}" + (f" — {cliente}" if cliente else "")
    local = (ev.get("local_evento") or ev.get("cliente_endereco") or "").strip()

    return {
        "summary": summary,
        "location": local,
        "description": _montar_descricao(ev),
        "start": start,
        "end": end,
        "status": "tentative" if status == "Orçamento" else "confirmed",
    }


def criar_ou_atualizar_evento(ev: dict) -> dict:
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID", "").strip()
    if not calendar_id or not _carregar_service_account_info():
        return {"synced": False, "reason": "Google Agenda não configurada"}

    try:
        headers = _get_headers()
        payload = _montar_payload(ev)
        cal_enc = quote(calendar_id, safe="")
        google_event_id = (ev.get("google_event_id") or "").strip()

        if google_event_id:
            url = f"{CALENDAR_API_BASE}/calendars/{cal_enc}/events/{quote(google_event_id, safe='')}"
            resp = requests.patch(url, headers=headers, json=payload, timeout=10)
            if resp.status_code in (404, 410):
                google_event_id = ""
            else:
                resp.raise_for_status()
                return {"synced": True, "google_event_id": resp.json().get("id", google_event_id)}

        url = f"{CALENDAR_API_BASE}/calendars/{cal_enc}/events"
        resp = requests.post(url, headers=headers, json=payload, timeout=10)
        resp.raise_for_status()
        return {"synced": True, "google_event_id": resp.json().get("id")}
    except Exception as exc:
        return {"synced": False, "error": str(exc)}


def remover_evento(google_event_id: str) -> dict:
    calendar_id = os.getenv("GOOGLE_CALENDAR_ID", "").strip()
    if not calendar_id or not google_event_id or not _carregar_service_account_info():
        return {"synced": False}

    try:
        headers = _get_headers()
        cal_enc = quote(calendar_id, safe="")
        ev_enc = quote(google_event_id, safe="")
        url = f"{CALENDAR_API_BASE}/calendars/{cal_enc}/events/{ev_enc}"
        resp = requests.delete(url, headers=headers, timeout=10)
        if resp.status_code in (200, 204, 404, 410):
            return {"synced": True}
        resp.raise_for_status()
        return {"synced": True}
    except Exception as exc:
        return {"synced": False, "error": str(exc)}
