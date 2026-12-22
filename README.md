# Cortex

Assistente pessoal hibrido, governado e offline-first.

O Cortex combina chat, ferramentas locais, memoria SQLite, calendario, voz e uma interface web. O roteador suporta providers remotos compativeis com a API OpenAI e modelo local via Ollama. Dados sensiveis podem ser direcionados para o provider local pelas regras de privacidade.

## Requisitos e instalacao

- Python 3.12 ou superior
- Node.js 20 ou superior para a interface web
- Ollama opcional para inferencia local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[server,dev]"
```

O arquivo `config/cortex.yaml` define banco, modelo local e providers. Configure as chaves como variaveis de ambiente (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, conforme os providers habilitados). Nunca grave chaves nesse arquivo.

Para a interface web:

```bash
cd web
npm ci
npm run build
```

Inicie a API com `cortex serve` e a interface em desenvolvimento com `npm run dev`. A API FastAPI publica o schema interativo em `http://127.0.0.1:8765/docs`.

## Arquitetura

```mermaid
flowchart LR
  UI[Web UI] --> API[FastAPI]
  CLI[CLI e voz] --> Loop[Loop cognitivo]
  API --> Loop
  Loop --> Router[Router e privacidade]
  Router --> Providers[Providers remotos ou Ollama]
  Loop --> Tools[Tools e governanca]
  Tools --> SQLite[(SQLite e RAG local)]
  API --> SQLite
```

## Exemplos

```bash
cortex ask "Que compromissos tenho hoje?"
cortex inbox add "Ligar para a equipe"
cortex commitments add "Revisar proposta" --due "2026-11-10"
cortex backup
cortex usage --month 2026-11
cortex doctor
```

Na web, o chat compartilha a API com as views Hoje, Inbox, Compromissos, Ideias, Aprendizado, Financas e Alarmes. A aplicacao tambem tem calendario, notas, memoria, auditoria, contexto de sessao e entrada por voz.

## Estado atual

- As ferramentas, persistencia local, revisoes agendadas, API pessoal e views pessoais foram cobertas por testes automatizados locais.
- `pytest` cobre repositories, rotas pessoais e de sync, ferramentas, scheduler, roteamento, privacidade, backup, restore e fallback de voz.
- O build de producao da web e `npm run build`.
- O app mobile separado em `~/cortex-mobile` tem a base offline da Fase 1; o APK ainda depende de uma conta EAS.
- Email OAuth, sync autenticado do mobile e treinamento de wake word ainda dependem de credenciais, ambiente ou trabalho adicional.
- Ainda nao ha screenshots publicados neste README.

O workflow em `.github/workflows/ci.yml` roda os testes Python e o build web em push e pull request.

## Uso

### REPL interativo
```bash
cortex repl
```

### Pergunta única
```bash
cortex ask "qual a previsão do tempo?"
```

### Servidor HTTP
```bash
cortex serve --host 127.0.0.1 --port 8765
```

### Voz

**Modo low-RAM (Whisper primeiro, Vosk sob demanda):**
```bash
cortex voice
```

O daemon tenta Whisper primeiro. Com o fallback padrao, Vosk e seu modelo so sao carregados se Whisper falhar. Para desativar o fallback:
```bash
cortex voice --no-vosk
```

**Parâmetros:**
- `--threshold <float>`: Wake word threshold (default: 0.5)
- `--language <str>`: Idioma (default: pt)

### Inbox

Captura universal de ideias, tarefas e referências:
```bash
cortex inbox add "Preciso implementar integração com Codex"
cortex inbox list --status pending
```

### Commitments

Gerencie compromissos com deadlines:
```bash
cortex commitments add "Terminar documentação" --due "2026-11-10"
cortex commitments list
```

### Ideias

Organize suas ideias com estágios:
```bash
cortex ideas add "Criar app de captura de voz rápida" --stage seed
cortex ideas list --stage seed
cortex ideas search "voz"
```

### Learning Plans

Crie planos de estudo:
```bash
cortex learning create "Aprender Rust" --objective "Criar projetos em Rust" --minutes 3000
cortex learning list
```

### Finanças

Registre transações financeiras:
```bash
cortex finance add 50 expense --description "Mercado" --category "alimentação"
cortex finance report --month 2026-11
```

### Diagnóstico
```bash
cortex doctor
```

### Calendário
```bash
cortex calendar auth    # Autenticar no Google
cortex calendar sync    # Sincronizar eventos
cortex calendar status  # Ver status
```

### Scheduler
```bash
cortex scheduler
```

## Funcionalidades

### Inbox
- Captura universal (texto, voz, link, imagem)
- Classificação automática (idea, tarefa, referência, descartável)
- Linkamento de ideias relacionadas

### Revisões Diárias
- `day.briefing`: Briefing matinal (eventos, tarefas due, blocos de foco)
- `day.review`: Review noturno (feito, pendente, sugestão amanhã)
- `week.planning`: Planning semanal (domingo)

### Commitments
- Marque compromissos com deadlines
- Track overdue
- Complete ou skip com razão

### Ideias
- Organize por estágio (seed/validating/executing/archived)
- Link com projetos Codex
- Busca por texto

### Learning Plans
- Crie planos de estudo com milestones
- Track progresso em minutos
- Gerencie etapas

### Finanças
- Registre renda e despesas
- Categorização automática
- Relatórios mensais por categoria

### Integração Codex
- `codex.list_projects`: Lista projetos ativos
- `codex.project_status`: Status de projeto específico
- `codex.read_daily`: Lê DAILY.md de projeto

### Alarmes Persistentes
- `alarm.persistent_set`: Cria alarme que insiste até você confirmar
- `alarm.persistent_complete`: Marca alarme como completado
- `alarm.persistent_list`: Lista alarmes

### Atividade
- `system.check_activity`: Verifica atividade (mouse, teclado, webcam, microfone)

## App Móvel (Pré-produção)

O Cortex terá um app móvel React Native + Expo com:

- **Sync bidirecional** com o PC via HTTP
- **Dados locais** em SQLite (funciona 100% offline)
- **Auth via QR code** (seguro)
- **Push notifications** via FCM
- **Alarmes nativos** com expo-notifications

### Rotas de Sync (PC)
- `POST /sync/push` - Celular envia ops pendentes
- `GET /sync/pull?since=TIMESTAMP` - PC retorna mudanças
- `GET /sync/status` - Status do sync

### Documentação
Veja `/docs/mobile-app.md` para detalhes completos da arquitetura e roadmap.
