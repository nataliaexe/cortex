"""Tools para detecção de atividade."""

from __future__ import annotations

from cortex.tools.base import BaseTool, ToolResult, ToolContext


class CheckActivity(BaseTool):
    """Verifica se há atividade no PC (mouse, teclado, webcam, microfone)."""

    name = "system.check_activity"
    description = "Verifica se há atividade do usuário nos últimos segundos. Útil para alarmes que precisam confirmar que você está acordado."
    destructive = False
    schema = {
        "type": "object",
        "properties": {
            "timeout_seconds": {"type": "integer", "default": 30, "description": "Segundos para considerar atividade recente"},
        },
    }

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        from cortex.utils.activity import ActivityDetector

        detector = ActivityDetector()
        timeout = args.get("timeout_seconds", 30)

        results = detector.check_all(timeout)

        lines = ["### Atividade Detectada\n"]
        for detector_name, detected in results.items():
            status = "active" if detected else "inactive"
            lines.append(f"{status}: {detector_name}")

        has_any = any(results.values())
        lines.append("\n### Resultado")
        lines.append(f"Atividade detectada: {'Sim' if has_any else 'Nao'}")

        return ToolResult(ok=True, output="\n".join(lines))
