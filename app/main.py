from __future__ import annotations

import base64
import hashlib
import hmac
import json
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from .config import load_settings
from .db import Database
from .hermes import HermesClientFactory
from .models import (
    CandidateCreate,
    ChatRequest,
    ConsentRequest,
    CreateRoomRequest,
    EvaluationEnvelope,
    PreferenceContract,
)
from .service import PrivateCouncilService, ServiceError


BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _encode_session(secret: bytes, payload: dict[str, str]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(secret, raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{signature}"


def _decode_session(secret: bytes, value: str | None) -> dict[str, str] | None:
    if not value or "." not in value:
        return None
    raw, signature = value.rsplit(".", 1)
    expected = hmac.new(secret, raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        return payload if isinstance(payload, dict) else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def create_app(service: PrivateCouncilService | None = None) -> FastAPI:
    if service is None:
        settings = load_settings()
        db = Database(settings.database_path)
        db.init()
        service = PrivateCouncilService(db, settings, HermesClientFactory(settings))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service.db.init()
        yield

    app = FastAPI(title="Private Council", version="0.1.0", lifespan=lifespan)
    app.state.service = service
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    def svc(request: Request) -> PrivateCouncilService:
        return request.app.state.service

    def json_error(error: ServiceError) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"error": {"code": error.code, "message": error.detail}})

    @app.exception_handler(ServiceError)
    async def service_error_handler(_request: Request, exc: ServiceError):
        return json_error(exc)

    @app.get("/health")
    async def app_health(request: Request):
        return {"ok": True, "service": "private-council"}

    @app.post("/api/rooms")
    async def create_room(body: CreateRoomRequest, request: Request):
        return svc(request).create_room(
            question=body.question,
            start_date=body.start_date,
            end_date=body.end_date,
            departure_city=body.departure_city,
        )

    @app.get("/api/rooms/{room_id}/public")
    async def public_room(room_id: str, request: Request):
        return svc(request).public_result(room_id)

    @app.get("/api/rooms/{room_id}/organizer")
    async def organizer_room(room_id: str, request: Request):
        service = svc(request)
        service.require_organizer(room_id, request.headers.get("X-Organizer-Token"))
        return service.organizer_snapshot(room_id)

    @app.get("/api/rooms/{room_id}/audit")
    async def audit(room_id: str, request: Request):
        service = svc(request)
        service.require_organizer(room_id, request.headers.get("X-Organizer-Token"))
        return {"events": service.db.list_audit(room_id)}

    @app.post("/api/rooms/{room_id}/evaluate")
    async def evaluate(room_id: str, request: Request):
        service = svc(request)
        service.require_organizer(room_id, request.headers.get("X-Organizer-Token"))
        report = await service.run_evaluation(room_id)
        return {
            "room_id": report.room_id,
            "round": report.round_number,
            "received_participants": list(report.received),
            "manual_required": list(report.manual_required),
            "public_result": report.public_result,
        }

    @app.post("/api/rooms/{room_id}/candidates")
    async def add_candidate(room_id: str, body: CandidateCreate, request: Request):
        service = svc(request)
        service.require_organizer(room_id, request.headers.get("X-Organizer-Token"))
        return service.add_candidate(room_id, body.candidate)

    @app.delete("/api/rooms/{room_id}")
    async def delete_room(room_id: str, request: Request):
        service = svc(request)
        service.require_organizer(room_id, request.headers.get("X-Organizer-Token"))
        service.delete_room(room_id)
        return {"deleted": True, "room_id": room_id}

    @app.get("/api/rooms/{room_id}/participants/{participant_id}/contract")
    async def participant_contract(room_id: str, participant_id: str, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        view = service.participant_private_view(room_id, participant_id)
        return {"contract": view["participant"]["contract"], "confirmed": view["participant"]["contract_confirmed"]}

    @app.get("/api/rooms/{room_id}/participants/{participant_id}/private")
    async def participant_private(room_id: str, participant_id: str, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        return service.participant_private_view(room_id, participant_id)

    @app.put("/api/rooms/{room_id}/participants/{participant_id}/contract")
    async def update_contract(room_id: str, participant_id: str, body: PreferenceContract, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        return service.update_contract(room_id, participant_id, body)

    @app.post("/api/rooms/{room_id}/participants/{participant_id}/contract/confirm")
    async def confirm_contract(room_id: str, participant_id: str, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        return service.confirm_contract(room_id, participant_id)

    @app.post("/api/rooms/{room_id}/participants/{participant_id}/evaluation-review")
    async def review_rejection(room_id: str, participant_id: str, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        try:
            body = await request.json()
            candidate_id = str(body["candidate_id"])
            confirmed = bool(body.get("confirmed", True))
        except (ValueError, KeyError, TypeError):
            raise ServiceError("invalid_review", "candidate_id is required", 422)
        return service.confirm_rejection(room_id, participant_id, candidate_id, confirmed)

    @app.post("/api/rooms/{room_id}/participants/{participant_id}/manual-evaluation")
    async def manual_evaluation(room_id: str, participant_id: str, body: EvaluationEnvelope, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        return service.save_manual_evaluation(room_id, participant_id, body)

    @app.post("/api/rooms/{room_id}/participants/{participant_id}/consent")
    async def consent(room_id: str, participant_id: str, body: ConsentRequest, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        return service.set_consent(room_id, participant_id, body)

    @app.post("/api/rooms/{room_id}/participants/{participant_id}/chat")
    async def private_chat(room_id: str, participant_id: str, body: ChatRequest, request: Request):
        service = svc(request)
        service.require_participant(room_id, participant_id, request.headers.get("X-Participant-Token"))
        response = await service.chat(room_id, participant_id, body.message, body.requested_profile)
        return {"participant_id": participant_id, "message": response}

    # Minimal browser surface. It deliberately uses a signed, HttpOnly UI
    # session cookie so invite tokens do not need to be placed in URLs.
    @app.get("/", response_class=HTMLResponse)
    async def ui_home(request: Request):
        return templates.TemplateResponse(request, "index.html", {})

    @app.post("/ui/create", response_class=HTMLResponse)
    async def ui_create(request: Request):
        form = await request.form()
        service = svc(request)
        created = service.create_room(
            question=str(form.get("question") or "2026 国庆四人从深圳去哪里"),
            start_date="2026-10-01",
            end_date="2026-10-07",
            departure_city="深圳",
        )
        response = templates.TemplateResponse(request, "created.html", {"created": created})
        response.set_cookie("private_council_session", _encode_session(service.settings.ui_session_secret, {"role": "organizer", "room_id": created["room_id"], "token": created["organizer_token"]}), httponly=True, samesite="lax")
        return response

    @app.get("/ui/organizer-login", response_class=HTMLResponse)
    async def ui_organizer_login(request: Request):
        return templates.TemplateResponse(request, "organizer_login.html", {})

    @app.post("/ui/organizer-login")
    async def ui_organizer_login_post(request: Request):
        form = await request.form()
        room_id, token = str(form.get("room_id") or ""), str(form.get("token") or "")
        service = svc(request)
        service.require_organizer(room_id, token)
        response = RedirectResponse(f"/ui/rooms/{room_id}/organizer", status_code=303)
        response.set_cookie("private_council_session", _encode_session(service.settings.ui_session_secret, {"role": "organizer", "room_id": room_id, "token": token}), httponly=True, samesite="lax")
        return response

    @app.get("/ui/join/{room_id}", response_class=HTMLResponse)
    async def ui_join(request: Request, room_id: str):
        service = svc(request)
        service._room_or_error(room_id)
        participants = service.db.list_participants(room_id)
        return templates.TemplateResponse(request, "join.html", {"room_id": room_id, "participants": participants})

    @app.post("/ui/join")
    async def ui_join_post(request: Request):
        form = await request.form()
        room_id, participant_id, token = str(form.get("room_id") or ""), str(form.get("participant_id") or ""), str(form.get("token") or "")
        service = svc(request)
        service.require_participant(room_id, participant_id, token)
        response = RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}", status_code=303)
        response.set_cookie("private_council_session", _encode_session(service.settings.ui_session_secret, {"role": "participant", "room_id": room_id, "participant_id": participant_id, "token": token}), httponly=True, samesite="lax")
        return response

    def ui_session(request: Request) -> dict[str, str] | None:
        service = svc(request)
        return _decode_session(service.settings.ui_session_secret, request.cookies.get("private_council_session"))

    @app.get("/ui/rooms/{room_id}/organizer", response_class=HTMLResponse)
    async def ui_organizer(request: Request, room_id: str):
        session = ui_session(request)
        service = svc(request)
        if not session or session.get("role") != "organizer" or session.get("room_id") != room_id:
            return RedirectResponse("/ui/organizer-login", status_code=303)
        service.require_organizer(room_id, session.get("token"))
        return templates.TemplateResponse(request, "organizer.html", {"snapshot": service.organizer_snapshot(room_id)})

    @app.post("/ui/rooms/{room_id}/evaluate")
    async def ui_evaluate(request: Request, room_id: str):
        session = ui_session(request)
        service = svc(request)
        if not session or session.get("role") != "organizer" or session.get("room_id") != room_id:
            return RedirectResponse("/ui/organizer-login", status_code=303)
        service.require_organizer(room_id, session.get("token"))
        await service.run_evaluation(room_id)
        return RedirectResponse(f"/ui/rooms/{room_id}/organizer", status_code=303)

    @app.post("/ui/rooms/{room_id}/delete")
    async def ui_delete(request: Request, room_id: str):
        session = ui_session(request)
        service = svc(request)
        if not session or session.get("role") != "organizer" or session.get("room_id") != room_id:
            return RedirectResponse("/", status_code=303)
        service.require_organizer(room_id, session.get("token"))
        service.delete_room(room_id)
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie("private_council_session")
        return response

    def participant_session_or_redirect(request: Request, room_id: str, participant_id: str) -> dict[str, str] | RedirectResponse:
        session = ui_session(request)
        if not session or session.get("role") != "participant" or session.get("room_id") != room_id or session.get("participant_id") != participant_id:
            return RedirectResponse(f"/ui/join/{room_id}", status_code=303)
        svc(request).require_participant(room_id, participant_id, session.get("token"))
        return session

    @app.get("/ui/rooms/{room_id}/participants/{participant_id}", response_class=HTMLResponse)
    async def ui_participant(request: Request, room_id: str, participant_id: str, chat_response: str | None = None, error: str | None = None):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        return templates.TemplateResponse(request, "participant.html", {"view": svc(request).participant_private_view(room_id, participant_id), "chat_response": chat_response, "error": error})

    @app.post("/ui/rooms/{room_id}/participants/{participant_id}/contract")
    async def ui_contract(request: Request, room_id: str, participant_id: str):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        form = await request.form()
        try:
            contract = PreferenceContract.model_validate(json.loads(str(form.get("contract_json") or "{}")))
            svc(request).update_contract(room_id, participant_id, contract)
        except (json.JSONDecodeError, ValidationError, ServiceError) as exc:
            return RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}?error={str(exc)[:120]}", status_code=303)
        return RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}", status_code=303)

    @app.post("/ui/rooms/{room_id}/participants/{participant_id}/contract/confirm")
    async def ui_contract_confirm(request: Request, room_id: str, participant_id: str):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        svc(request).confirm_contract(room_id, participant_id)
        return RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}", status_code=303)

    @app.post("/ui/rooms/{room_id}/participants/{participant_id}/review")
    async def ui_review(request: Request, room_id: str, participant_id: str):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        form = await request.form()
        svc(request).confirm_rejection(room_id, participant_id, str(form.get("candidate_id") or ""))
        return RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}", status_code=303)

    @app.post("/ui/rooms/{room_id}/participants/{participant_id}/consent")
    async def ui_consent(request: Request, room_id: str, participant_id: str):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        form = await request.form()
        consent = ConsentRequest(candidate_id=str(form.get("candidate_id") or ""), choice=str(form.get("choice") or "reject"), public_condition=str(form.get("public_condition") or "") or None)
        svc(request).set_consent(room_id, participant_id, consent)
        return RedirectResponse(f"/ui/rooms/{room_id}/participants/{participant_id}", status_code=303)

    @app.post("/ui/rooms/{room_id}/participants/{participant_id}/chat")
    async def ui_chat(request: Request, room_id: str, participant_id: str):
        session = participant_session_or_redirect(request, room_id, participant_id)
        if isinstance(session, RedirectResponse):
            return session
        form = await request.form()
        try:
            response = await svc(request).chat(room_id, participant_id, str(form.get("message") or ""))
            return templates.TemplateResponse(
                request,
                "participant.html",
                {
                    "view": svc(request).participant_private_view(room_id, participant_id),
                    "chat_response": response,
                    "error": None,
                },
            )
        except ServiceError as exc:
            return templates.TemplateResponse(
                request,
                "participant.html",
                {
                    "view": svc(request).participant_private_view(room_id, participant_id),
                    "chat_response": None,
                    "error": exc.detail,
                },
                status_code=503 if exc.status_code >= 500 else 400,
            )

    return app


app = create_app()
