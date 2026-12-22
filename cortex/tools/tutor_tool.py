"""Tools do tutor: flashcards com repeticao espacada e treino de pitch."""

from __future__ import annotations

import json
import re
from datetime import date

from cortex.memory.flashcards import GRADES
from cortex.tools.base import BaseTool, ToolContext, ToolResult
from cortex.tools.llm import LLMUnavailable, generate

EXAM_STYLES = {
    "sat": "SAT (Math e Reading/Writing), em ingles, multipla escolha A-D como no Digital SAT",
    "enem": "ENEM, em portugues, multipla escolha A-E com texto-base curto quando fizer sentido",
    "ita": "vestibular do ITA/IME, em portugues, nivel alto, multipla escolha A-E ou questao curta com calculo",
}

GENERATE_PROMPT = """Crie {count} flashcards sobre: {topic}.
{style}
{mistakes}
Regras:
- "front": a pergunta (com as alternativas, se for multipla escolha).
- "back": a resposta correta + explicacao curta (2-4 linhas) do raciocinio.
- Varie a dificuldade e cubra pontos diferentes do tema. Nada de pergunta repetida.
Responda APENAS com JSON: lista de objetos {{"front": "...", "back": "..."}}."""


def parse_cards(text: str) -> list[dict[str, str]]:
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [
        {"front": str(c["front"]).strip(), "back": str(c["back"]).strip()}
        for c in data
        if isinstance(c, dict) and str(c.get("front") or "").strip() and str(c.get("back") or "").strip()
    ]


class FlashcardsGenerate(BaseTool):
    name = "flashcards.generate"
    description = (
        "Gera flashcards/questoes com o LLM e salva num baralho. exam='sat'|'enem'|'ita' gera "
        "questoes no estilo da prova. from_mistakes=true gera questoes parecidas com as que a "
        "usuaria mais erra no baralho."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "tema (ex: 'funcoes do 2o grau', 'SAT reading inference')"},
            "deck": {"type": "string", "description": "baralho (padrao: o exam ou o tema)"},
            "count": {"type": "integer", "default": 8},
            "exam": {"type": "string", "enum": list(EXAM_STYLES)},
            "from_mistakes": {"type": "boolean", "default": False},
        },
        "required": ["topic"],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        exam = (args.get("exam") or "").lower() or None
        deck = args.get("deck") or (exam.upper() if exam else args["topic"])
        count = max(1, min(int(args.get("count") or 8), 20))
        mistakes = ""
        if args.get("from_mistakes"):
            weak = ctx.memory.flashcards.weak_cards(deck)
            if weak:
                mistakes = "A estudante errou estas; crie questoes NOVAS que treinem os mesmos pontos fracos:\n" + "\n".join(
                    f"- {c['front'][:200]}" for c in weak
                )
        prompt = GENERATE_PROMPT.format(
            count=count,
            topic=args["topic"],
            style=f"Estilo: {EXAM_STYLES[exam]}." if exam else "Idioma: portugues, salvo se o tema for de ingles.",
            mistakes=mistakes,
        )
        try:
            cards = parse_cards(await generate(ctx, prompt))
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")
        if not cards:
            return ToolResult(ok=False, error="o modelo nao devolveu flashcards validos; tente de novo")
        for c in cards[:count]:
            ctx.memory.flashcards.add(deck, c["front"], c["back"], topic=args["topic"])
        sample = cards[0]["front"][:200]
        return ToolResult(
            ok=True,
            output=f"{len(cards[:count])} cartoes criados no baralho '{deck}'. Exemplo:\n{sample}\n\n"
            "Para estudar: /estudar no Telegram, ou a tela Flashcards na web.",
        )


class FlashcardsAdd(BaseTool):
    name = "flashcards.add"
    description = "Cria um flashcard manualmente (frente = pergunta, verso = resposta)."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "deck": {"type": "string"},
            "front": {"type": "string"},
            "back": {"type": "string"},
        },
        "required": ["deck", "front", "back"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        card = ctx.memory.flashcards.add(args["deck"], args["front"], args["back"])
        return ToolResult(ok=True, output=f"Cartao criado no baralho '{card['deck']}'.")


class FlashcardsDue(BaseTool):
    name = "flashcards.due"
    description = (
        "Lista os flashcards para revisar hoje (com id, pergunta e resposta) para fazer um quiz "
        "na conversa: mostre so a pergunta, espere a resposta da usuaria, depois registre com flashcards.review."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {"deck": {"type": "string"}, "limit": {"type": "integer", "default": 5}},
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        cards = ctx.memory.flashcards.due(date.today(), args.get("deck"), int(args.get("limit") or 5))
        if not cards:
            return ToolResult(ok=True, output="Nada para revisar hoje. 🎉")
        return ToolResult(ok=True, output="\n\n".join(
            f"[{c['id']}] ({c['deck']})\nP: {c['front']}\nR: {c['back']}" for c in cards
        ))


class FlashcardsReview(BaseTool):
    name = "flashcards.review"
    description = "Registra a revisao de um flashcard: grade 1=errei, 2=dificil, 3=bom, 4=facil."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "card_id": {"type": "string"},
            "grade": {"type": "integer", "enum": list(GRADES)},
        },
        "required": ["card_id", "grade"],
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            card = ctx.memory.flashcards.review(args["card_id"], int(args["grade"]))
        except (LookupError, ValueError) as e:
            return ToolResult(ok=False, error=str(e))
        return ToolResult(ok=True, output=f"Registrado ({GRADES[int(args['grade'])]}). Proxima revisao: {card['due_date']}.")


class FlashcardsStats(BaseTool):
    name = "flashcards.stats"
    description = "Mostra os baralhos: total de cartoes, quantos vencem hoje, novos e erros acumulados."
    destructive = False
    schema = {"type": "object", "properties": {}}

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        decks = ctx.memory.flashcards.decks(date.today())
        if not decks:
            return ToolResult(ok=True, output="Nenhum baralho ainda. Peca: 'gera 10 questoes de ENEM sobre funcoes'.")
        return ToolResult(ok=True, output="\n".join(
            f"- {d['deck']}: {d['total']} cartoes, {d['due']} para hoje, {d['new']} novos, {d['lapses']} erros"
            for d in decks
        ))


FILLERS = {
    "en": ("um", "uh", "like", "you know", "basically", "actually", "so yeah", "i mean", "kind of", "sort of"),
    "pt": ("tipo", "ne", "né", "entao", "então", "assim", "eh", "ahn", "basicamente", "sabe"),
}

PITCH_PROMPT = """Voce e um coach de pitch para uma estudante brasileira. Avalie o pitch abaixo
(transcricao de audio, idioma: {language}).

Dados medidos: duracao {duration}, alvo {target}, {wpm} palavras/minuto, muletas: {fillers}.

Responda em portugues, curto e direto:
1. Nota de 0 a 10 para: clareza, estrutura (problema > solucao > por que voce > pedido), impacto da abertura{english}.
2. O que funcionou (2 pontos).
3. O que mudar (3 pontos, concretos, com exemplo de frase reescrita).
4. Uma versao melhorada da primeira frase.

PITCH:
{transcript}"""


def pitch_metrics(transcript: str, duration_seconds: float | None, language: str) -> dict:
    words = len(transcript.split())
    low = " " + re.sub(r"[^\w\s]", " ", transcript.lower()) + " "
    fillers = {f: low.count(f" {f} ") for f in FILLERS.get(language, FILLERS["en"])}
    fillers = {f: n for f, n in fillers.items() if n}
    wpm = round(words / (duration_seconds / 60)) if duration_seconds else None
    return {"words": words, "wpm": wpm, "fillers": fillers}


class PitchEvaluate(BaseTool):
    name = "pitch.evaluate"
    description = (
        "Avalia um pitch (texto ou transcricao de audio): clareza, estrutura, tempo, ritmo, "
        "muletas e, em ingles, a gramatica. Da nota e sugestoes concretas."
    )
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "transcript": {"type": "string"},
            "duration_seconds": {"type": "number", "description": "duracao do audio, se houver"},
            "target_seconds": {"type": "integer", "default": 60},
            "language": {"type": "string", "default": "en", "description": "en ou pt"},
        },
        "required": ["transcript"],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        language = args.get("language") or "en"
        duration = args.get("duration_seconds")
        target = int(args.get("target_seconds") or 60)
        m = pitch_metrics(args["transcript"], duration, language)
        prompt = PITCH_PROMPT.format(
            language=language,
            duration=f"{duration:.0f}s" if duration else "desconhecida",
            target=f"{target}s",
            wpm=m["wpm"] or "?",
            fillers=", ".join(f"{f} ({n}x)" for f, n in m["fillers"].items()) or "nenhuma",
            english=", gramatica e vocabulario em ingles" if language == "en" else "",
            transcript=args["transcript"],
        )
        try:
            feedback = await generate(ctx, prompt)
        except LLMUnavailable as e:
            return ToolResult(ok=False, error=str(e))
        except Exception as e:
            return ToolResult(ok=False, error=f"falha ao consultar o modelo: {e}")
        header = f"⏱ {duration:.0f}s de {target}s alvo" if duration else f"{m['words']} palavras"
        if duration and duration > target * 1.1:
            header += f" (passou {duration - target:.0f}s)"
        if m["wpm"]:
            header += f" | {m['wpm']} palavras/min" + (" (rapido demais)" if m["wpm"] > 170 else "")
        return ToolResult(ok=True, output=f"{header}\n\n{feedback}")
