"""Gmail somente leitura: buscar e ler emails (newsletters, editais, respostas).

Usa o mesmo cliente OAuth do Google Calendar (data/google_credentials.json), mas
com um token por conta (data/gmail_tokens/<email>.json) e escopo gmail.readonly:
nao consegue enviar, apagar nem alterar. Cada `cortex email auth` adiciona uma conta.
"""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path
from typing import Any

from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.google_calendar import CREDENTIALS_PATH
from cortex.utils.logging import get_logger

log = get_logger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
TOKENS_DIR = CREDENTIALS_PATH.parent / "gmail_tokens"
MAX_BODY_CHARS = 8000


class GmailNotAuthorized(Exception):
    pass


def _token_path(account: str) -> Path:
    return TOKENS_DIR / f"{account.lower()}.json"


def accounts() -> list[str]:
    """Contas autorizadas, em ordem alfabetica."""
    if not TOKENS_DIR.is_dir():
        return []
    return sorted(p.stem for p in TOKENS_DIR.glob("*.json"))


def _service(account: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    path = _token_path(account)
    if not path.exists():
        raise GmailNotAuthorized(f"conta {account} nao autorizada. Rode `cortex email auth`.")
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        path.write_text(creds.to_json(), encoding="utf-8")
    if not creds.valid:
        raise GmailNotAuthorized(f"token de {account} invalido. Rode `cortex email auth` de novo.")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def authorize() -> str:
    """Fluxo OAuth no navegador; salva o token com o nome do email autorizado."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CREDENTIALS_PATH.exists():
        raise GmailNotAuthorized(f"credenciais nao encontradas em {CREDENTIALS_PATH}")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
    # select_account: deixa escolher outra conta a cada execucao
    creds = flow.run_local_server(port=0, prompt="select_account")
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    account = svc.users().getProfile(userId="me").execute()["emailAddress"].lower()
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    _token_path(account).write_text(creds.to_json(), encoding="utf-8")
    log.info("gmail_account_authorized", account=account)
    return account


def remove(account: str) -> bool:
    path = _token_path(account)
    if not path.exists():
        return False
    path.unlink()
    return True


def _target_accounts(account: str | None) -> list[str]:
    known = accounts()
    if not known:
        raise GmailNotAuthorized("nenhuma conta de email autorizada. Rode `cortex email auth`.")
    # o planner as vezes manda um placeholder ("CONTA_DO_EMAIL"): trata como "todas"
    if account and "@" in account:
        if account.lower() not in known:
            raise GmailNotAuthorized(f"conta {account} nao autorizada. Contas: {', '.join(known)}")
        return [account.lower()]
    return known


_INVISIBLE = re.compile("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]")


def _clean(text: str) -> str:
    """Remove o enchimento invisivel que newsletters colocam no preheader."""
    text = _INVISIBLE.sub("", html.unescape(text)).replace("\xa0", " ")
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _header(msg: dict[str, Any], name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", raw)
    raw = re.sub(r"(?i)<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"\2 (\1)", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    return re.sub(r"\n\s*\n+", "\n\n", html.unescape(raw)).strip()


def extract_body(payload: dict[str, Any]) -> str:
    """Prefere text/plain; cai para text/html convertido em texto."""
    plain: list[str] = []
    rich: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            rich.append(_html_to_text(_decode(data)))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    return _clean("\n".join(plain) or "\n".join(rich))


ACCOUNT_SCHEMA = {
    "type": "string",
    "description": "email da conta; omita para usar todas as contas autorizadas",
}


class EmailSearch(BaseTool):
    name = "email.search"
    description = (
        "Busca emails no Gmail (somente leitura) em todas as contas autorizadas ou em uma. "
        "Aceita a sintaxe de busca do Gmail, ex: 'from:foundersinc newer_than:7d', "
        "'is:unread', 'subject:edital'. Retorna conta, id, remetente, assunto, data e trecho; "
        "use email.read (com id e conta) para o conteudo."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "busca no formato do Gmail", "default": "is:unread"},
            "max_results": {"type": "integer", "default": 10, "description": "por conta"},
            "account": ACCOUNT_SCHEMA,
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            targets = _target_accounts(args.get("account"))
        except GmailNotAuthorized as e:
            return ToolResult(ok=False, error=str(e))
        query = args.get("query") or "is:unread"
        limit = min(int(args.get("max_results", 10)), 25)
        sections, errors, total = [], [], 0
        for account in targets:
            try:
                svc = _service(account)
                listing = svc.users().messages().list(userId="me", q=query, maxResults=limit).execute()
                lines = []
                for ref in listing.get("messages", []):
                    msg = svc.users().messages().get(
                        userId="me", id=ref["id"], format="metadata",
                        metadataHeaders=["From", "Subject", "Date"],
                    ).execute()
                    lines.append(
                        f"- [{ref['id']}] {_header(msg, 'Date')}\n"
                        f"  de: {_header(msg, 'From')}\n"
                        f"  assunto: {_header(msg, 'Subject')}\n"
                        f"  {_clean(msg.get('snippet', ''))[:200]}"
                    )
            except Exception as e:
                errors.append(f"{account}: {type(e).__name__}: {e}")
                continue
            total += len(lines)
            sections.append(f"## {account}\n" + ("\n".join(lines) or "(nada encontrado)"))
        if not sections:
            return ToolResult(ok=False, error="; ".join(errors))
        output = "\n\n".join(sections)
        if errors:
            output += "\n\nfalhas: " + "; ".join(errors)
        return ToolResult(ok=True, output=output, meta={"count": total})


class EmailRead(BaseTool):
    name = "email.read"
    description = (
        "Le o conteudo completo de um email do Gmail pelo id (obtido com email.search). "
        "Informe a conta mostrada na busca. Use para extrair prazos, requisitos e links."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "id do email"},
            "account": ACCOUNT_SCHEMA,
        },
        "required": ["id"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            targets = _target_accounts(args.get("account"))
        except GmailNotAuthorized as e:
            return ToolResult(ok=False, error=str(e))
        msg, account, last_error = None, None, "email nao encontrado"
        # sem conta informada, procura o id em cada conta
        for candidate in targets:
            try:
                msg = _service(candidate).users().messages().get(
                    userId="me", id=args["id"], format="full"
                ).execute()
                account = candidate
                break
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
        if msg is None:
            return ToolResult(ok=False, error=f"erro no Gmail: {last_error}")
        body = extract_body(msg.get("payload", {}))
        if len(body) > MAX_BODY_CHARS:
            body = body[:MAX_BODY_CHARS] + "\n...(truncado)"
        return ToolResult(
            ok=True,
            output=(
                f"conta: {account}\nde: {_header(msg, 'From')}\nassunto: {_header(msg, 'Subject')}\n"
                f"data: {_header(msg, 'Date')}\n\n{body}"
            ),
        )
