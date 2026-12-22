"""Escolhe quais tools mostrar ao planner para cada mensagem.

Mandar o catalogo inteiro (90+ tools com schema, ~8k tokens) em toda mensagem estoura o
limite de payload dos providers gratuitos e deixa tudo lento. Aqui agrupamos as tools
pelo prefixo do nome e so mandamos os grupos cujas palavras-chave aparecem na mensagem
(ou no contexto recente). Sem nenhum grupo, mandamos um indice compacto sem schemas.
"""

from __future__ import annotations

import unicodedata
from typing import Any

# prefixo da tool -> palavras-chave (sem acento, minusculas)
GROUP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "files": ("arquivo", "pasta", "diretorio", "salva", "salvar", "grava", ".md", ".txt", ".py", "ler o", "leia o"),
    "shell": ("comando", "terminal", "rodar", "roda o", "execute", "executa", "git "),
    "system": (
        "volume", "brilho", "notifica", "abre", "abrir", "abra", "abri", "clipboard", "area de transferencia",
        "print", "screenshot", "captura de tela", "que horas", "hora atual", "que dia", "digita", "tecla",
        "atalho", "janela", "vscode", "firefox", "chrome", "terminal", "atividade",
    ),
    "timer": ("timer", "cronometro", "minutos", "temporizador"),
    "reminder": ("lembrete", "lembra", "lembrar", "me avisa", "me avise"),
    "note": ("nota", "notas", "anota", "anote", "anotar", "anotacao"),
    "calendar": (
        "agenda", "calendario", "evento", "reuniao", "compromisso", "horario", "livre", "marcar", "marca",
        "agendar", "amanha", "hoje", "semana",
    ),
    "research": (
        "pesquis", "busca", "busque", "procur", "o que e", "quem e", "quem foi", "como funciona",
        "noticia", "internet", "google", "me explica", "fontes",
    ),
    "codex": ("codex", "projeto", "projetos", "daily"),
    "inbox": ("inbox", "caixa de entrada", "captur", "processa"),
    "day": ("meu dia", "briefing", "resumo do dia", "revisao", "semana", "planejamento", "planejar", "review"),
    "finance": (
        "gastei", "gasto", "gastos", "paguei", "pagar", "recebi", "dinheiro", "financ", "despesa", "receita",
        "reais", "r$", "uber", "mercado", "salario", "orcamento",
    ),
    "learning": ("estud", "aprender", "aprendizado", "curso", "milestone", "plano de estudo"),
    "idea": ("ideia", "ideias"),
    "alarm": ("alarme", "acordar", "acorda", "despertador"),
    "focus": ("foco", "tarefa", "tarefas", "prioridade", "prioridades", "feita", "fiz a"),
    "contact": (
        "contato", "contatos", "conheci", "falei com", "conversei", "follow", "respondeu", "responderam",
        "mandei", "pessoa", "reuniao com",
    ),
    "radar": (
        "edital", "editais", "oportunidade", "bolsa", "fellowship", "inscri", "prazo", "radar", "vigia",
        "programa", "scholarship", "chamada", "newsletter",
    ),
    "answer": (
        "candidatura", "formulario", "resposta pronta", "respostas prontas", "minha historia", "one-liner",
        "essay", "rascunho", "application", "carta de motivacao",
    ),
    "lab": ("experimento", "testei", "teste do", "prototipo", "diario", "post semanal", "linkedin", "atualizacao para"),
    "email": ("email", "e-mail", "gmail", "newsletter", "caixa de email", "mensagem de"),
    "flashcards": (
        "flashcard", "flash card", "cartao", "cartoes", "baralho", "revisar", "revisao de", "estudar", "questoes",
        "questao", "quiz", "simulado", "sat", "enem", "ita", "ime", "vestibular", "exercicio",
    ),
    "pitch": ("pitch", "apresentacao oral", "discurso", "elevator"),
    "mindmap": ("mapa mental", "mapas mentais", "mind map", "mindmap", "esquema visual"),
    "planner": ("planner", "planejador", "agenda impressa", "imprimir a semana", "pdf da semana"),
    "spreadsheet": ("planilha", "excel", "xlsx", "tabela", "exporta", "exportar", "csv"),
    "image": ("imagem", "imagens", "desenha", "desenho", "ilustracao", "foto de", "logo", "icone"),
    "browser": ("youtube", "site", "navegador", "toca", "tocar", "musica", "video", "playlist"),
}

# grupos que andam juntos
GROUP_ALIASES = {"week": "day", "opportunity": "radar"}
COMPANIONS = {"radar": ("email",), "contact": ("email",), "answer": ("radar",)}


def fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn"
    )


def group_of(tool_name: str) -> str:
    prefix = tool_name.split(".", 1)[0]
    return GROUP_ALIASES.get(prefix, prefix)


def matched_groups(text: str) -> set[str]:
    t = fold(text)
    groups = {g for g, kws in GROUP_KEYWORDS.items() if any(k in t for k in kws)}
    for g in list(groups):
        groups.update(COMPANIONS.get(g, ()))
    return groups


def select_tools(catalogue: list[dict[str, Any]], goal: str, context: str = "") -> tuple[list[dict[str, Any]], bool]:
    """Retorna (tools, com_schema). Sem grupo reconhecido, devolve o catalogo todo sem schema."""
    groups = matched_groups(goal)
    if not groups and context:
        # pedido curto que depende da conversa ("e o do Renato?")
        groups = matched_groups(context[-1500:])
    if not groups:
        return catalogue, False
    return [t for t in catalogue if group_of(t["name"]) in groups], True
